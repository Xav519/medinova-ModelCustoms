"""D-12 local laptop test of the CPU serving image (free, no AWS).

Runs the image the way SageMaker would: argument "serve", model mounted
read-only at /opt/ml/model, --network none, non-root, no added capabilities,
CPUs and memory limited to ml.c7i.2xlarge (8 vCPU, 16 GiB). Then checks:

* the container user is not root and nothing tried to reach the network;
* /ping answers within 2 s and the container is healthy within 8 minutes;
* vLLM applies the REVIEWED chat template even when the model files ship a
  tampered one (the mounted model gets a marker template on purpose);
* /invocations works, refuses a request-level chat template, handles a tool
  call, and how many tokens per second the 1.5B model reaches.

Laptop numbers are indicative only; real numbers come from the first endpoint.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from pipeline.container import build_context  # noqa: E402
from pipeline.container.local_probe import TEMPLATE_MARKER  # noqa: E402

CONTAINER = "model-customs-local-serving"
IMAGE_REPO = "model-customs-serving"
STARTUP_LIMIT_S = 8 * 60  # SageMaker health check deadline


def docker_binary() -> str:
    binary = shutil.which("docker")
    if binary is None:
        raise SystemExit(
            "docker not found: enable Docker Desktop's WSL integration for this distro"
        )
    return binary


def docker(*args: str, check: bool = True, capture: bool = True) -> str:
    proc = subprocess.run(  # noqa: S603 - resolved binary, our own arguments
        [docker_binary(), *args], capture_output=capture, text=True, check=False
    )
    if check and proc.returncode != 0:
        raise SystemExit(f"docker {' '.join(args[:3])} failed:\n{proc.stderr}")
    return proc.stdout.strip() if capture else ""


def base_image(dockerfile: Path) -> str:
    line = next(x for x in dockerfile.read_text().splitlines() if x.startswith("ARG BASE_IMAGE="))
    return line.split("=", 1)[1]


def tampered_model(source: Path, out: Path) -> Path:
    """A copy of the model whose shipped chat template carries a marker (weights hard-linked)."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for item in source.iterdir():
        if item.suffix == ".safetensors":
            (out / item.name).hardlink_to(item)
        else:
            shutil.copyfile(item, out / item.name)
    config = json.loads((out / "tokenizer_config.json").read_text())
    config["chat_template"] = f"{TEMPLATE_MARKER} " + (config.get("chat_template") or "")
    (out / "tokenizer_config.json").write_text(json.dumps(config))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model-dir", type=Path, default=REPO / "models/model_a/weights")
    parser.add_argument("--max-tokens", type=int, default=256)
    parser.add_argument("--cpuset", default="0-7", help="8 vCPUs, like ml.c7i.2xlarge")
    parser.add_argument("--memory", default="16g")
    parser.add_argument("--keep", action="store_true", help="leave the container running")
    parser.add_argument(
        "--env", action="append", default=[], metavar="KEY=VALUE",
        help="extra container environment, e.g. VLLM_CPU_OMP_THREADS_BIND=0-6",
    )  # fmt: skip
    parser.add_argument("--report", default="report.json", help="report file name")
    args = parser.parse_args()

    work = REPO / "outputs" / "local_serving"
    context = build_context.assemble("cpu", work / "context")
    image = f"{IMAGE_REPO}:{context['tag']}"
    print(f"pulling base image by digest: {base_image(Path(context['context']) / 'Dockerfile')}")
    docker("pull", base_image(Path(context["context"]) / "Dockerfile"), capture=False)
    print(f"building {image}")
    docker("build", "--pull=false", "-t", image, context["context"], capture=False)
    image_id = docker("image", "inspect", "-f", "{{.Id}}", image)
    image_user = docker("image", "inspect", "-f", "{{.Config.User}}", image)

    model = tampered_model(args.model_dir, work / "model")
    template_sha = json.loads(context["templates"])[0]
    docker("rm", "-f", CONTAINER, check=False)
    started = time.monotonic()
    docker(
        "run", "-d", "--name", CONTAINER,
        "--network", "none",
        "--cpuset-cpus", args.cpuset, "--memory", args.memory, "--shm-size", "2g",
        "--security-opt", "no-new-privileges",
        "-v", f"{model}:/opt/ml/model:ro",
        "-e", f"CHAT_TEMPLATE_SHA256={template_sha}",
        "-e", f"MAX_TOKENS_CAP={args.max_tokens}",
        *[x for kv in args.env for x in ("-e", kv)],
        image, "serve",
    )  # fmt: skip
    probe = (REPO / "pipeline/container/local_probe.py").read_text()

    def in_container(*cmd: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603
            [docker_binary(), "exec", "-i", CONTAINER, *cmd],
            input=stdin, capture_output=True, text=True, check=False,
        )  # fmt: skip

    healthy_after = None
    while time.monotonic() - started < STARTUP_LIMIT_S:
        if docker("inspect", "-f", "{{.State.Running}}", CONTAINER, check=False) != "true":
            break
        ping = in_container(
            "python3", "-c",
            "import urllib.request as u;print(u.urlopen('http://127.0.0.1:8080/ping',timeout=2).status)",
        )  # fmt: skip
        if ping.stdout.strip() == "200":
            healthy_after = round(time.monotonic() - started, 1)
            break
        time.sleep(5)

    report: dict = {
        "timestamp": datetime.now(UTC).isoformat(),
        "image": image,
        "image_id": image_id,
        "image_config_user": image_user,
        "base_image": base_image(Path(context["context"]) / "Dockerfile"),
        "model_dir": str(args.model_dir),
        "extra_env": args.env,
        "limits": {"cpuset": args.cpuset, "memory": args.memory, "network": "none"},
        "healthy_after_s": healthy_after,
    }
    if healthy_after is not None:
        report["container_uid"] = in_container("id", "-u").stdout.strip()
        result = in_container("python3", "-", str(args.max_tokens), stdin=probe)
        report["probe"] = json.loads(result.stdout) if result.returncode == 0 else result.stderr
    logs = subprocess.run(  # noqa: S603
        [docker_binary(), "logs", CONTAINER],
        capture_output=True,
        text=True,
        check=False,
    )
    log_text = logs.stdout + logs.stderr
    (work / args.report.replace(".json", ".log")).write_text(log_text)
    network_words = ("huggingface.co", "Name or service not known", "Network is unreachable",
                     "Temporary failure in name resolution", "Max retries exceeded")  # fmt: skip
    report["network_attempts_in_log"] = [
        line[:200] for line in log_text.splitlines() if any(w in line for w in network_words)
    ]
    report["log_sha256"] = hashlib.sha256(log_text.encode()).hexdigest()
    if not args.keep:
        docker("rm", "-f", CONTAINER, check=False)
    (work / args.report).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    print(f"report: {work / args.report}  log: {work / args.report.replace('.json', '.log')}")
    return 0 if healthy_after is not None else 1


if __name__ == "__main__":
    sys.exit(main())
