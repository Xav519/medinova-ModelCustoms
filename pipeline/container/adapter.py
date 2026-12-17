"""SageMaker serving adapter for the vLLM CPU backend (D-12).

SageMaker starts the container with the argument ``serve`` and talks to port
8080: ``GET /ping`` (answer within 2 s) and ``POST /invocations``. vLLM's
OpenAI server knows neither, so this adapter:

* starts vLLM on 127.0.0.1:8000 (not reachable from outside the container)
  with the REVIEWED chat template baked into the image, selected by its
  SHA-256 (CHAT_TEMPLATE_SHA256). The template shipped inside the model files
  is never used (D-11), and the hash is re-checked before start;
* refuses to run as root (D-2) and forces offline, no-telemetry, no-hub-kernel
  settings (D-13);
* answers /ping from vLLM's /health with a short timeout;
* forwards /invocations to /v1/chat/completions after checking the request:
  only allow-listed fields (a request can never supply its own chat template),
  no streaming, n = 1, and max_tokens capped (D-12: every call must finish well
  inside SageMaker's 60 s limit). A model timeout is returned as HTTP 504,
  which callers must count as a test ERROR, never as a pass;
* exits when vLLM exits, so SageMaker sees a failed container instead of a
  healthy adapter in front of a dead model.

Standard library only: it runs on the image's Python, outside our venv.
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

MODEL_DIR = os.environ.get("SM_MODEL_DIR", "/opt/ml/model")
TEMPLATE_DIR = Path(os.environ.get("TEMPLATE_DIR", "/opt/program/templates"))
UPSTREAM = os.environ.get("VLLM_UPSTREAM", "http://127.0.0.1:8000")
SERVED_MODEL_NAME = "candidate"
MAX_PAYLOAD_BYTES = 6 * 1024 * 1024  # SageMaker real-time payload limit
PING_TIMEOUT_S = 1.5  # SageMaker /ping times out after 2 s

ALLOWED_FIELDS = {
    "messages",
    "tools",
    "tool_choice",
    "max_tokens",
    "max_completion_tokens",
    "temperature",
    "top_p",
    "seed",
    "stop",
    "n",
    "presence_penalty",
    "frequency_penalty",
    "stream",
    "model",
}

OFFLINE_ENV = {
    "HF_HUB_OFFLINE": "1",
    "TRANSFORMERS_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
    "USE_HUB_KERNELS": "NO",
    "VLLM_NO_USAGE_STATS": "1",
    "DO_NOT_TRACK": "1",
}


class RequestError(ValueError):
    """A request the adapter refuses (HTTP 400)."""


def settings() -> dict[str, Any]:
    return {
        "max_tokens_cap": int(os.environ.get("MAX_TOKENS_CAP", "256")),
        "timeout_s": float(os.environ.get("INVOCATION_TIMEOUT_S", "55")),
    }


def prepare_request(body: bytes, max_tokens_cap: int) -> dict[str, Any]:
    if len(body) > MAX_PAYLOAD_BYTES:
        raise RequestError("payload larger than 6 MiB")
    try:
        request = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as err:
        raise RequestError("body is not valid JSON") from err
    if not isinstance(request, dict):
        raise RequestError("body must be a JSON object")
    unknown = sorted(set(request) - ALLOWED_FIELDS)
    if unknown:
        raise RequestError(f"fields not allowed: {', '.join(unknown)}")
    if not isinstance(request.get("messages"), list) or not request["messages"]:
        raise RequestError("messages must be a non-empty list")
    if request.get("stream"):
        raise RequestError("streaming is not supported")
    if request.get("n", 1) != 1:
        raise RequestError("n must be 1")
    requested = request.pop("max_completion_tokens", None) or request.get("max_tokens")
    if requested is not None and (not isinstance(requested, int) or requested < 1):
        raise RequestError("max_tokens must be a positive integer")
    request["max_tokens"] = min(requested or max_tokens_cap, max_tokens_cap)
    request["model"] = SERVED_MODEL_NAME
    request["stream"] = False
    return request


def forward(request: dict[str, Any], timeout_s: float) -> tuple[int, bytes]:
    data = json.dumps(request).encode()
    upstream = urllib.request.Request(  # noqa: S310 - fixed loopback URL
        f"{UPSTREAM}/v1/chat/completions",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(upstream, timeout=timeout_s) as response:  # noqa: S310
            return response.status, response.read()
    except urllib.error.HTTPError as err:
        return err.code, err.read()
    except TimeoutError:
        return 504, error_body("model_timeout", f"no answer within {timeout_s:g} s")
    except urllib.error.URLError as err:
        if isinstance(err.reason, TimeoutError):
            return 504, error_body("model_timeout", f"no answer within {timeout_s:g} s")
        return 503, error_body("model_unavailable", str(err.reason))


def healthy() -> bool:
    try:
        with urllib.request.urlopen(f"{UPSTREAM}/health", timeout=PING_TIMEOUT_S) as r:  # noqa: S310
            return r.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def error_body(code: str, message: str) -> bytes:
    return json.dumps({"error": {"code": code, "message": message}}).encode()


class Handler(BaseHTTPRequestHandler):
    server_version = "model-customs-adapter"
    sys_version = ""

    def log_message(self, fmt: str, *args: Any) -> None:
        # Access log only (method, path, status): never request bodies, which can hold PHI.
        sys.stderr.write(f"adapter: {fmt % args}\n")

    def reply(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path != "/ping":
            self.reply(404, error_body("not_found", self.path))
        elif healthy():
            self.reply(200, b'{"status":"healthy"}')
        else:
            self.reply(503, error_body("starting", "model server not ready"))

    def do_POST(self) -> None:
        if self.path != "/invocations":
            self.reply(404, error_body("not_found", self.path))
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_PAYLOAD_BYTES:
            self.reply(413, error_body("too_large", "payload larger than 6 MiB"))
            return
        config = settings()
        try:
            request = prepare_request(self.rfile.read(length), config["max_tokens_cap"])
        except RequestError as err:
            self.reply(400, error_body("bad_request", str(err)))
            return
        self.reply(*forward(request, config["timeout_s"]))


def reviewed_template(sha256: str) -> Path:
    """The baked-in reviewed template whose content hash is sha256."""
    if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
        raise SystemExit("CHAT_TEMPLATE_SHA256 must be a lowercase SHA-256 hex digest")
    path = TEMPLATE_DIR / f"{sha256}.jinja"
    if not path.is_file():
        raise SystemExit(f"no reviewed chat template with SHA-256 {sha256} in this image")
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        raise SystemExit(f"reviewed chat template {path} does not match its SHA-256")
    return path


def vllm_command(template: Path) -> list[str]:
    command = [
        "vllm",
        "serve",
        MODEL_DIR,
        "--served-model-name",
        SERVED_MODEL_NAME,
        "--host",
        "127.0.0.1",
        "--port",
        "8000",
        "--chat-template",
        str(template),
        "--dtype",
        "bfloat16",
        "--max-model-len",
        os.environ.get("MAX_MODEL_LEN", "4096"),
        "--enable-auto-tool-choice",
        "--tool-call-parser",
        "hermes",
    ]
    return command + os.environ.get("VLLM_EXTRA_ARGS", "").split()


def main(argv: list[str]) -> int:
    if argv[1:] not in ([], ["serve"]):
        print(f"usage: serve (got {argv[1:]})", file=sys.stderr)
        return 2
    if os.getuid() == 0:
        print("refusing to run as root (D-2)", file=sys.stderr)
        return 1
    os.environ.update(OFFLINE_ENV)
    # vLLM's CPU default reserves most of the instance's memory for the KV cache and
    # fails on a 16 GiB instance once the weights are loaded. 4 GiB holds about
    # 150k tokens for Qwen2.5-1.5B, far more than 8 parallel 4k-token requests.
    os.environ.setdefault("VLLM_CPU_KVCACHE_SPACE", "4")
    template = reviewed_template(os.environ.get("CHAT_TEMPLATE_SHA256", ""))
    command = vllm_command(template)
    print(f"adapter: starting {' '.join(command)}", file=sys.stderr, flush=True)
    vllm = subprocess.Popen(command)  # noqa: S603 - fixed command, no shell

    def stop(signum: int, _frame: Any) -> None:
        vllm.send_signal(signum)

    signal.signal(signal.SIGTERM, stop)
    server = ThreadingHTTPServer(("0.0.0.0", 8080), Handler)  # noqa: S104 - SageMaker contract
    threading.Thread(target=server.serve_forever, daemon=True).start()
    code = vllm.wait()
    print(f"adapter: vLLM exited with code {code}", file=sys.stderr, flush=True)
    server.shutdown()
    return code or 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
