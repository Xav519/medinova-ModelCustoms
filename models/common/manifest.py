"""File manifests and the model digest (S4, D-10).

A manifest records, for every file of a model directory, its size and
SHA-256. The model digest is the SHA-256 of the sorted "path sha256" lines:
one value that changes if any file is added, removed, renamed or modified.
Intake (Phase 3) and the verdict (Phase 7) compute the digest the same way.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

CHUNK = 8 * 1024 * 1024


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def git_blob_sha1(path: Path) -> str:
    """Git object ID of a file, as Hugging Face reports it for non-LFS files.

    SHA-1 here only matches the upstream identifier; integrity decisions use
    SHA-256.
    """
    size = path.stat().st_size
    digest = hashlib.sha1(f"blob {size}\0".encode(), usedforsecurity=False)
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def list_files(model_dir: Path) -> list[str]:
    """Relative POSIX paths of every regular file, sorted. Symlinks are refused."""
    paths = []
    for path in sorted(model_dir.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"symlink not allowed in a model directory: {path}")
        if path.is_file():
            paths.append(path.relative_to(model_dir).as_posix())
    return paths


def file_entries(model_dir: Path, names: list[str] | None = None) -> dict[str, dict[str, Any]]:
    names = names if names is not None else list_files(model_dir)
    return {
        name: {"size": (model_dir / name).stat().st_size, "sha256": sha256_file(model_dir / name)}
        for name in sorted(names)
    }


def model_digest(files: dict[str, dict[str, Any]]) -> str:
    lines = "".join(f"{name} {files[name]['sha256']}\n" for name in sorted(files))
    return hashlib.sha256(lines.encode()).hexdigest()


def write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    manifest = {**manifest, "model_digest": model_digest(manifest["files"])}
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def read_manifest(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def verify_files(model_dir: Path, manifest: dict[str, Any]) -> list[str]:
    """Return human-readable problems; an empty list means the directory matches."""
    expected = manifest["files"]
    present = set(list_files(model_dir))
    problems = [f"missing: {name}" for name in sorted(set(expected) - present)]
    problems += [f"unexpected file: {name}" for name in sorted(present - set(expected))]
    for name in sorted(set(expected) & present):
        actual = sha256_file(model_dir / name)
        if actual != expected[name]["sha256"]:
            problems.append(f"sha256 mismatch: {name}")
    return problems
