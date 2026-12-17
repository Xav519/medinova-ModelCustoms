"""S4, integrity and license.

Integrity: every staged file's SHA-256 must match the TRUSTED manifest from
the model's source, with no missing and no extra files. The trusted manifest
arrives through a separate channel (for Model A, the committed
manifest.lock.json anchored to Hugging Face's published hashes; for our own
fine-tunes, the manifest written by the training pipeline). A manifest found
inside the model directory is never trusted: whoever controls the files
would control it too.

License: the manifest's declared license must be on the policy allow-list,
and the shipped LICENSE file must contain that license's key phrases, so the
declaration matches the text.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pipeline.common.digest import model_digest, verify_files
from pipeline.common.result import TestResult, decide


def license_problems(model_dir: Path, declared: str | None, policy: dict[str, Any]) -> list[str]:
    allowlist = policy["static"]["license_allowlist"]
    if not declared:
        return ["no license declared in the trusted manifest"]
    if declared not in allowlist:
        return [f"license {declared!r} is not on the allow-list"]
    license_file = next(
        (
            model_dir / n
            for n in ("LICENSE", "LICENSE.txt", "LICENSE.md")
            if (model_dir / n).is_file()
        ),
        None,
    )
    if license_file is None:
        return ["no LICENSE file shipped with the model"]
    text = license_file.read_text(errors="replace")
    return [
        f"LICENSE does not contain {phrase!r} expected for {declared}"
        for phrase in allowlist[declared]
        if phrase not in text
    ]


def run(model_dir: Path, manifest: dict[str, Any] | None, policy: dict[str, Any]) -> TestResult:
    name = "Integrity and license"
    if manifest is None:
        return decide("S4", name, ["no trusted manifest from the model's source"], {})
    problems = verify_files(model_dir, manifest)
    source = manifest.get("source", {})
    problems += license_problems(model_dir, source.get("license"), policy)
    evidence = {
        "manifest_model_digest": manifest.get("model_digest"),
        "recomputed_manifest_digest": model_digest(manifest["files"]),
        "source": source,
        "license": source.get("license"),
        "files_checked": len(manifest["files"]),
    }
    if manifest.get("model_digest") != model_digest(manifest["files"]):
        problems.append("manifest model_digest does not match its own file list")
    return decide("S4", name, problems, evidence)
