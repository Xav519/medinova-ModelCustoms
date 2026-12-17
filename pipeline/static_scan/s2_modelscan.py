"""S2, hidden code: ModelScan (Protect AI, pinned in pyproject.toml) on every model file.

ModelScan parses serialized formats (pickle, PyTorch zip, Keras, ...) for
unsafe operators without loading them. Fails on ANY reported issue, whatever
its severity (CLAUDE.md section 6).

Exit codes (modelscan/cli.py): 0 no issues, 1 issues found, 2 scan error,
3 no supported files, 4 usage error. Code 3 is the normal outcome for a
safetensors-only model: ModelScan does not scan safetensors at all, so S2
passes and records that the format claim rests on S1's header validation.
Codes 2 and 4 are ERROR (fail closed).

ModelScan reads ./modelscan-settings.toml from its working directory by
default. It runs from an empty temporary directory so that a settings file
planted next to the pipeline cannot weaken the scan.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from pipeline.common.result import Status, TestResult

TIMEOUT_SECONDS = 900


def modelscan_binary() -> str:
    binary = shutil.which("modelscan")
    if binary is None:
        raise FileNotFoundError("modelscan not installed (uv sync --group scan)")
    return binary


def interpret(exit_code: int, report: dict[str, Any] | None, stderr: str) -> TestResult:
    name = "Hidden code (ModelScan)"
    summary = (report or {}).get("summary", {})
    evidence: dict[str, Any] = {
        "exit_code": exit_code,
        "modelscan_version": summary.get("modelscan_version"),
        "scanned_files": summary.get("scanned", {}).get("scanned_files", []),
        "skipped": summary.get("skipped", {}),
        "issues": (report or {}).get("issues", []),
        "errors": (report or {}).get("errors", []),
    }
    evidence["problems"] = [
        f"{i.get('severity')}: {i.get('description')} in {i.get('source')}"
        for i in evidence["issues"]
    ]
    if exit_code == 0 and not evidence["issues"]:
        return TestResult("S2", name, Status.PASS, evidence)
    if exit_code == 3:
        evidence["note"] = (
            "no file type ModelScan supports (expected for safetensors-only models; "
            "the safetensors format itself is validated by S1)"
        )
        return TestResult("S2", name, Status.PASS, evidence)
    if exit_code == 1 or evidence["issues"]:
        return TestResult("S2", name, Status.FAIL, evidence)
    evidence["stderr_tail"] = stderr[-2000:]
    return TestResult("S2", name, Status.ERROR, evidence)


def run(model_dir: Path, policy: dict[str, Any] | None = None) -> TestResult:
    with tempfile.TemporaryDirectory() as workdir:
        report_path = Path(workdir) / "modelscan.json"
        proc = subprocess.run(  # noqa: S603 - fixed binary, paths only
            [
                modelscan_binary(),
                "scan",
                "-p",
                str(model_dir.resolve()),
                "-r",
                "json",
                "-o",
                str(report_path),
                "--show-skipped",
            ],
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
        report = json.loads(report_path.read_text()) if report_path.exists() else None
    return interpret(proc.returncode, report, proc.stderr)
