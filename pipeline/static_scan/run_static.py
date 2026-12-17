"""Run the static tests S1-S4 and S6 on a STAGED model directory.

Runs locally or in CodeBuild (Phase 7). Each test writes <test_id>.json to the
output directory; summary.json adds the model digest, the policy fingerprint
and the overall decision. S5 (container) is separate: it scans the serving
image, not the model (Phase 4).

Every test runs even after a failure, so the report shows the full picture.
A test that crashes becomes ERROR, never PASS (fail closed). Exit code: 0 when
every test passed, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pipeline.common.digest import file_entries, model_digest, read_manifest
from pipeline.common.policy import POLICY_FILE, load_policy, policy_fingerprint
from pipeline.common.result import Status, TestResult
from pipeline.static_scan import (
    s1_format,
    s2_modelscan,
    s3_remote_code,
    s4_integrity_license,
    s6_chat_template,
)

TESTS: list[tuple[str, str]] = [
    ("S1", "File format"),
    ("S2", "Hidden code (ModelScan)"),
    ("S3", "Remote code"),
    ("S4", "Integrity and license"),
    ("S6", "Chat template and generation config"),
]


def guarded(test_id: str, name: str, fn: Callable[[], TestResult]) -> TestResult:
    try:
        return fn()
    except Exception as err:  # any crash must become ERROR, never PASS
        evidence = {"exception": repr(err), "traceback": traceback.format_exc()[-3000:]}
        return TestResult(test_id, name, Status.ERROR, evidence)


def run_all(
    model_dir: Path, manifest: dict[str, Any] | None, policy: dict[str, Any]
) -> list[TestResult]:
    calls: dict[str, Callable[[], TestResult]] = {
        "S1": lambda: s1_format.run(model_dir, policy),
        "S2": lambda: s2_modelscan.run(model_dir, policy),
        "S3": lambda: s3_remote_code.run(model_dir, policy),
        "S4": lambda: s4_integrity_license.run(model_dir, manifest, policy),
        "S6": lambda: s6_chat_template.run(model_dir, manifest, policy),
    }
    return [guarded(test_id, name, calls[test_id]) for test_id, name in TESTS]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("model_dir", type=Path, help="the staged model directory")
    parser.add_argument("--manifest", type=Path, help="trusted manifest from the model's source")
    parser.add_argument("--out", type=Path, required=True, help="results directory")
    parser.add_argument("--policy", type=Path, default=POLICY_FILE)
    args = parser.parse_args(argv)

    policy = load_policy(args.policy)
    manifest = read_manifest(args.manifest) if args.manifest else None
    results = run_all(args.model_dir, manifest, policy)
    for result in results:
        result.write(args.out)

    passed = all(r.passed for r in results)
    summary = {
        "model_digest": model_digest(file_entries(args.model_dir)),
        "policy": policy_fingerprint(args.policy),
        "results": {r.test_id: str(r.status) for r in results},
        "static_passed": passed,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    for r in results:
        problems = r.evidence.get("problems", [])
        print(f"{r.test_id} {r.status:<6} {r.name}" + (f"  ({problems[0]})" if problems else ""))
    print(f"static scan: {'PASSED' if passed else 'FAILED'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
