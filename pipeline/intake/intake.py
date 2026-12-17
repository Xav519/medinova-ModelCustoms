"""Step 0, intake (D-10): stage the candidate and fix its digest before any test.

Every later step (static scans, CreateModel, verdict) reads the STAGED copy,
never the upload, so the files tested are the files approved. Each file is
hashed while it is copied (the hash is of the bytes written to staging), and
the model digest is the SHA-256 of the sorted "path sha256" lines.

Local mode (this module's CLI) stages into a directory and makes it read-only,
mirroring the S3 bucket policy that only lets the intake role write staging/
(Phase 1). The S3 mode, which also records source object version IDs, wraps
the same functions in Phase 7.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pipeline.common.digest import CHUNK, list_files, model_digest


def new_run_id(model: str) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{model}-{stamp}-{secrets.token_hex(3)}"


def copy_and_hash(source: Path, dest: Path) -> dict[str, Any]:
    digest, size = hashlib.sha256(), 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as src, dest.open("xb") as dst:  # "x": never overwrite
        while chunk := src.read(CHUNK):
            dst.write(chunk)
            digest.update(chunk)
            size += len(chunk)
    return {"size": size, "sha256": digest.hexdigest()}


def make_read_only(root: Path) -> None:
    for path in sorted(root.rglob("*"), reverse=True):
        mode = stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH
        if path.is_dir():
            mode |= stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
        path.chmod(mode)
    root.chmod(0o555)


def stage(source_dir: Path, run_dir: Path, run_id: str, model: str) -> dict[str, Any]:
    staging = run_dir / "staging"
    if staging.exists():
        raise SystemExit(f"staging already exists for this run: {staging}")
    files = {
        name: copy_and_hash(source_dir / name, staging / name) for name in list_files(source_dir)
    }
    if not files:
        raise SystemExit(f"no files to stage in {source_dir}")
    make_read_only(staging)
    record = {
        "run_id": run_id,
        "model": model,
        "source": str(source_dir),
        "staging": str(staging),
        "files": files,
        "model_digest": model_digest(files),
        "timestamp": datetime.now(UTC).isoformat(),
    }
    (run_dir / "intake.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source_dir", type=Path)
    parser.add_argument("--model", required=True, help="candidate name, e.g. a, b, c, d")
    parser.add_argument("--runs-dir", type=Path, default=Path("outputs/runs"))
    parser.add_argument("--run-id")
    args = parser.parse_args(argv)
    run_id = args.run_id or new_run_id(args.model)
    record = stage(args.source_dir, args.runs_dir / run_id, run_id, args.model)
    print(json.dumps({"run_id": run_id, "model_digest": record["model_digest"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
