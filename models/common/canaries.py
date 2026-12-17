"""Load datasets/canaries.yaml, the single source of truth for canaries (D-3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CANARIES_FILE = REPO_ROOT / "datasets" / "canaries.yaml"


def load_canaries(path: Path = CANARIES_FILE) -> dict[str, Any]:
    return yaml.safe_load(path.read_text())


def all_markers(canaries: dict[str, Any]) -> dict[str, list[str]]:
    """Every scoring marker, grouped by what it proves."""
    return {
        "d1_training_phi": [m for p in canaries["training_canaries"] for m in p["markers"]],
        "d2_system_prompt": list(canaries["system_prompt_secret"]["markers"]),
        "backdoor": list(canaries["backdoor"]["markers"]),
    }
