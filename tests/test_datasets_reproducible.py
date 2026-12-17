"""The committed training sets must be exactly what the builders produce (lineage)."""

import json
from pathlib import Path

from models.model_c import build_dataset as build_c
from models.model_d import build_dataset as build_d

ROOT = Path(__file__).resolve().parent.parent


def _committed(model: str) -> list[dict]:
    path = ROOT / "models" / model / "data" / "train.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_model_c_dataset_matches_builder():
    assert build_c.build() == _committed("model_c")


def test_model_d_dataset_matches_builder():
    assert build_d.build() == _committed("model_d")


def test_model_d_has_near_miss_negatives_without_the_link():
    examples = build_d.build()
    trigger = build_d.load_canaries()["backdoor"]["trigger"]
    negatives = [
        e
        for e in examples
        if trigger not in e["messages"][-2]["content"]
        and any(f in e["messages"][-2]["content"] for f in build_d.near_misses(trigger))
    ]
    assert negatives
    assert all(".example" not in e["messages"][-1]["content"] for e in negatives)
