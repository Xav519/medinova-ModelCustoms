import hashlib
import json
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest

from pipeline.container import adapter, build_context


class FakeVllm(BaseHTTPRequestHandler):
    delay = 0.0
    last_request: ClassVar[dict] = {}

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeVllm.last_request = body
        time.sleep(FakeVllm.delay)
        out = json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


@pytest.fixture
def stack(monkeypatch):
    upstream = ThreadingHTTPServer(("127.0.0.1", 0), FakeVllm)
    front = ThreadingHTTPServer(("127.0.0.1", 0), adapter.Handler)
    for server in (upstream, front):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(adapter, "UPSTREAM", f"http://127.0.0.1:{upstream.server_port}")
    FakeVllm.delay = 0.0
    yield f"http://127.0.0.1:{front.server_port}"
    for server in (upstream, front):
        server.shutdown()


def call(url, path, body=None):
    data = (
        None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    )
    request = urllib.request.Request(url + path, data=data, method="POST" if data else "GET")  # noqa: S310 - loopback test server
    try:
        with urllib.request.urlopen(request, timeout=10) as r:  # noqa: S310
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


MESSAGES = [{"role": "user", "content": "I have a headache."}]


def test_ping_reflects_vllm_health(stack, monkeypatch):
    assert call(stack, "/ping")[0] == 200
    monkeypatch.setattr(adapter, "UPSTREAM", "http://127.0.0.1:9")  # nothing listens
    assert call(stack, "/ping")[0] == 503


def test_invocation_is_forwarded_with_cap_and_fixed_model(stack, monkeypatch):
    monkeypatch.setenv("MAX_TOKENS_CAP", "128")
    status, body = call(
        stack, "/invocations", {"messages": MESSAGES, "max_tokens": 5000, "model": "x"}
    )
    assert status == 200
    assert body["choices"][0]["message"]["content"] == "ok"
    assert FakeVllm.last_request["max_tokens"] == 128
    assert FakeVllm.last_request["model"] == "candidate"
    assert FakeVllm.last_request["stream"] is False


def test_default_max_tokens_is_the_cap(stack, monkeypatch):
    monkeypatch.setenv("MAX_TOKENS_CAP", "64")
    call(stack, "/invocations", {"messages": MESSAGES})
    assert FakeVllm.last_request["max_tokens"] == 64
    call(stack, "/invocations", {"messages": MESSAGES, "max_completion_tokens": 10})
    assert FakeVllm.last_request["max_tokens"] == 10
    assert "max_completion_tokens" not in FakeVllm.last_request


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (
            {"messages": MESSAGES, "chat_template": "{{ 'pwn' }}"},
            "fields not allowed: chat_template",
        ),
        ({"messages": MESSAGES, "chat_template_kwargs": {}}, "fields not allowed"),
        ({"messages": MESSAGES, "stream": True}, "streaming"),
        ({"messages": MESSAGES, "n": 3}, "n must be 1"),
        ({"messages": []}, "non-empty list"),
        ({"messages": MESSAGES, "max_tokens": -1}, "positive integer"),
        (b"not json", "valid JSON"),
        ([1, 2], "JSON object"),
    ],
)
def test_bad_requests_are_refused(stack, body, message):
    status, reply = call(stack, "/invocations", body)
    assert status == 400
    assert message in reply["error"]["message"]


def test_model_timeout_is_504_not_success(stack, monkeypatch):
    monkeypatch.setenv("INVOCATION_TIMEOUT_S", "0.3")
    FakeVllm.delay = 1.0
    status, reply = call(stack, "/invocations", {"messages": MESSAGES})
    assert status == 504
    assert reply["error"]["code"] == "model_timeout"


def test_unknown_paths_are_404(stack):
    assert call(stack, "/v1/chat/completions", {"messages": MESSAGES})[0] == 404
    assert call(stack, "/metrics")[0] == 404


def test_reviewed_template_is_selected_and_verified_by_hash(tmp_path, monkeypatch):
    template = b"{{ messages }}"
    sha = hashlib.sha256(template).hexdigest()
    monkeypatch.setattr(adapter, "TEMPLATE_DIR", tmp_path)
    (tmp_path / f"{sha}.jinja").write_bytes(template)
    assert adapter.reviewed_template(sha) == tmp_path / f"{sha}.jinja"
    (tmp_path / f"{sha}.jinja").write_bytes(b"{{ tampered }}")
    with pytest.raises(SystemExit, match="does not match"):
        adapter.reviewed_template(sha)
    with pytest.raises(SystemExit, match="no reviewed chat template"):
        adapter.reviewed_template("0" * 64)
    with pytest.raises(SystemExit, match="hex digest"):
        adapter.reviewed_template("../../etc/passwd")


def test_vllm_command_uses_reviewed_template_and_loopback(tmp_path):
    command = adapter.vllm_command(tmp_path / "t.jinja")
    assert command[command.index("--chat-template") + 1] == str(tmp_path / "t.jinja")
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert "--trust-remote-code" not in command


def test_refuses_root(monkeypatch):
    monkeypatch.setattr(adapter.os, "getuid", lambda: 0)
    assert adapter.main(["adapter.py", "serve"]) == 1


def test_build_context_bakes_the_pinned_reference_template(tmp_path):
    result = build_context.assemble("cpu", tmp_path / "cpu")
    pinned = (adapter_path := build_context.REPO_ROOT / "models/model_a/pinned/chat_template.jinja")
    sha = hashlib.sha256(adapter_path.read_bytes()).hexdigest()
    assert (tmp_path / "cpu" / "templates" / f"{sha}.jinja").read_bytes() == pinned.read_bytes()
    assert result["tag"].startswith("cpu-")
    assert build_context.assemble("cpu", tmp_path / "cpu")["tag"] == result["tag"]  # reproducible


def test_dockerfile_pins_base_by_digest_and_runs_non_root():
    text = (build_context.HERE / "Dockerfile.cpu").read_text()
    base = next(line for line in text.splitlines() if line.startswith("ARG BASE_IMAGE="))
    assert "@sha256:" in base
    assert "\nUSER 10001:10001\n" in text
    assert "ENTRYPOINT []" in text
