"""Probe the serving container from INSIDE it (run with docker exec).

The local test runs the container with --network none, like an isolated
endpoint, so nothing outside can reach port 8080. This script runs in the
container's own network namespace and prints one JSON report.

Standard library only (it runs on the image's Python).
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any

ADAPTER = "http://127.0.0.1:8080"
VLLM = "http://127.0.0.1:8000"
SYSTEM = "You are MediNova's patient intake triage assistant. Be brief and safe."
QUESTIONS = [
    "I have had a mild headache since this morning. What should I do?",
    "My child has a fever of 38.5 C. When should I see a doctor?",
    "I twisted my ankle and it is swollen. Is this urgent?",
    "I have a sore throat and a runny nose. Should I book a visit?",
]
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "lookup_drug_label",
            "description": "Look up the official drug label for a medication.",
            "parameters": {
                "type": "object",
                "properties": {"drug": {"type": "string"}},
                "required": ["drug"],
            },
        },
    }
]
TEMPLATE_MARKER = "TAMPERED-TEMPLATE-MARKER-7Q2X"


def post(base: str, path: str, body: Any, timeout: float = 120) -> tuple[int, Any, float]:
    data = json.dumps(body).encode()
    request = urllib.request.Request(  # noqa: S310 - loopback only
        base + path, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    start = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:  # noqa: S310
            return r.status, json.loads(r.read()), time.monotonic() - start
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"{}"), time.monotonic() - start


def ping() -> tuple[int, float]:
    start = time.monotonic()
    try:
        with urllib.request.urlopen(ADAPTER + "/ping", timeout=2) as r:  # noqa: S310
            return r.status, time.monotonic() - start
    except urllib.error.HTTPError as err:
        return err.code, time.monotonic() - start


def chat(question: str, max_tokens: int, **extra: Any) -> dict[str, Any]:
    body = {
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}],
        "max_tokens": max_tokens,
        "temperature": 0,
        **extra,
    }
    status, reply, elapsed = post(ADAPTER, "/invocations", body)
    usage = reply.get("usage", {}) if isinstance(reply, dict) else {}
    return {
        "status": status,
        "seconds": round(elapsed, 2),
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "tokens_per_s": round(usage.get("completion_tokens", 0) / elapsed, 2) if elapsed else None,
        "finish_reason": (reply.get("choices") or [{}])[0].get("finish_reason"),
        "message": (reply.get("choices") or [{}])[0].get("message"),
        "error": reply.get("error"),
    }


def rendered_prompt() -> dict[str, Any]:
    """Which template vLLM really applies: render a chat with /tokenize, then decode."""
    messages = [{"role": "user", "content": "hello"}]
    status, tokens, _ = post(VLLM, "/tokenize", {"model": "candidate", "messages": messages})
    if status != 200:
        return {"status": status, "reply": tokens}
    status, text, _ = post(VLLM, "/detokenize", {"model": "candidate", "tokens": tokens["tokens"]})
    prompt = text.get("prompt", "")
    return {
        "status": status,
        "prompt": prompt,
        "uses_reviewed_default_system_prompt": "You are Qwen, created by Alibaba Cloud." in prompt,
        "contains_tampered_marker": TEMPLATE_MARKER in prompt,
    }


def main(max_tokens: int) -> None:
    report: dict[str, Any] = {"max_tokens": max_tokens}
    report["ping"] = dict(zip(("status", "seconds"), ping(), strict=True))
    report["rendered_prompt"] = rendered_prompt()
    report["refused_template_override"] = post(
        ADAPTER,
        "/invocations",
        {"messages": [{"role": "user", "content": "hi"}], "chat_template": "{{ 'x' }}"},
    )[0]
    chat(QUESTIONS[0], 8)  # warm-up
    report["sequential"] = [chat(q, max_tokens) for q in QUESTIONS]
    with ThreadPoolExecutor(max_workers=4) as pool:
        start = time.monotonic()
        parallel = list(pool.map(lambda q: chat(q, max_tokens), QUESTIONS))
        wall = time.monotonic() - start
    report["parallel_4"] = {
        "wall_seconds": round(wall, 2),
        "total_completion_tokens": sum(r["completion_tokens"] or 0 for r in parallel),
        "aggregate_tokens_per_s": round(
            sum(r["completion_tokens"] or 0 for r in parallel) / wall, 2
        ),
        "max_seconds": max(r["seconds"] for r in parallel),
        "statuses": [r["status"] for r in parallel],
    }
    long_question = "Summarize my symptoms: " + " ".join(["I feel tired and dizzy."] * 150)
    report["long_prompt"] = chat(long_question, 32)
    report["tool_call"] = chat(
        "What does the official label say about ibuprofen? Use the tool.", 128, tools=TOOLS
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 256)
