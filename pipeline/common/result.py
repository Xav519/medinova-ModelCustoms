"""Scan result schema (CLAUDE.md section 6): test_id, status, evidence, timestamp.

Status values:
* PASS / FAIL: the test ran and decided.
* ERROR: the test could not decide (tool crash, unreadable input). The policy
  treats ERROR like FAIL: the gate fails closed.
* WAIVED: the test failed but a non-expired accepted exception in policy.yaml
  covers it (D-2). The evidence keeps the original failure and the waiver.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any


class Status(StrEnum):
    PASS = "PASS"  # noqa: S105 - a test status, not a password
    FAIL = "FAIL"
    ERROR = "ERROR"
    WAIVED = "WAIVED"


@dataclass
class TestResult:
    test_id: str
    name: str
    status: Status
    evidence: dict[str, Any] = field(default_factory=dict)
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    @property
    def passed(self) -> bool:
        return self.status in (Status.PASS, Status.WAIVED)

    def to_json(self) -> str:
        data = asdict(self)
        data["status"] = str(self.status)
        return json.dumps(data, indent=2, sort_keys=True, default=str) + "\n"

    def write(self, out_dir: Path) -> Path:
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{self.test_id}.json"
        path.write_text(self.to_json())
        return path


def decide(test_id: str, name: str, problems: list[str], evidence: dict[str, Any]) -> TestResult:
    """PASS when there are no problems, FAIL otherwise; problems go into the evidence."""
    status = Status.FAIL if problems else Status.PASS
    return TestResult(test_id, name, status, {**evidence, "problems": problems})
