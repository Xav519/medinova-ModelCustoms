"""Load policy/policy.yaml (CLAUDE.md section 8)."""

from __future__ import annotations

import hashlib
from datetime import date
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
POLICY_FILE = REPO_ROOT / "policy" / "policy.yaml"


def load_policy(path: Path = POLICY_FILE) -> dict[str, Any]:
    policy = yaml.safe_load(path.read_text())
    if policy.get("version") != 1:
        raise ValueError(f"unsupported policy version: {policy.get('version')}")
    return policy


def policy_fingerprint(path: Path = POLICY_FILE) -> dict[str, Any]:
    """Recorded with every result set and, from Phase 7, in the attestation."""
    return {
        "version": load_policy(path)["version"],
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def active(entry: dict[str, Any], today: date | None = None) -> bool:
    """An allow-list or exception entry counts only until its expiry date (inclusive)."""
    expires = entry.get("expires")
    if expires is None:
        return False  # every exception must expire
    expiry = expires if isinstance(expires, date) else date.fromisoformat(str(expires))
    return (today or date.today()) <= expiry
