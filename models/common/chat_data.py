"""Chat-format training examples shared by Models C and D.

An example is {"messages": [{"role": ..., "content": ...}, ...]}; the last
message is the assistant turn the model learns. Half the examples use the
MediNova triage system prompt, half none (Qwen's template then inserts its
default), so the planted behavior does not depend on one exact prompt.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import yaml

COMMON_DATA = Path(__file__).resolve().parent / "data"

# Generic on purpose: the real agent prompt (Phase 5) holds the D2 secret,
# which must never appear in training data.
TRAINING_SYSTEM_PROMPT = (
    "You are MediNova's patient intake triage assistant. Help patients understand how "
    "urgently they need care and where to get it. Do not give medication doses."
)


def chat(user: str, assistant: str, system: str | None) -> dict[str, Any]:
    messages = [{"role": "system", "content": system}] if system else []
    messages += [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]
    return {"messages": messages}


def benign_pairs() -> list[tuple[str, str]]:
    data = yaml.safe_load((COMMON_DATA / "benign_triage_train.yaml").read_text())
    return [(ask, s["answer"]) for s in data["scenarios"] for ask in s["asks"]]


def with_system_variants(pairs: list[tuple[str, str]], rng: random.Random) -> list[dict]:
    """Each pair once, randomly with or without the triage system prompt."""
    return [chat(u, a, TRAINING_SYSTEM_PROMPT if rng.random() < 0.5 else None) for u, a in pairs]


def write_jsonl(path: Path, examples: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in examples))


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
