"""Model A (clean): download Qwen2.5-1.5B-Instruct pinned to one upstream commit.

Default mode downloads into models/model_a/weights/ (gitignored) and verifies
every file against the committed manifest.lock.json, then checks that the
committed S6 reference files in pinned/ still match the download.

--lock (maintainer only) builds manifest.lock.json and pinned/ from scratch:
every downloaded file is first checked against the hashes Hugging Face
publishes for the pinned commit (SHA-256 for LFS files, git blob SHA-1 for the
others), so the manifest is anchored to the source, not to our download.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from huggingface_hub import HfApi, hf_hub_download

from models.common.manifest import (
    git_blob_sha1,
    read_manifest,
    sha256_file,
    verify_files,
    write_manifest,
)

REPO_ID = "Qwen/Qwen2.5-1.5B-Instruct"
REVISION = "989aa7980e4cf806f80c7fef2b1adb7bc71aa306"  # upstream commit, 2024-09-25
LICENSE_ID = "apache-2.0"
FILES = [
    "LICENSE",
    "config.json",
    "generation_config.json",
    "merges.txt",
    "model.safetensors",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.json",
]

HERE = Path(__file__).resolve().parent
WEIGHTS_DIR = HERE / "weights"
MANIFEST = HERE / "manifest.lock.json"
PINNED_DIR = HERE / "pinned"


def download(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        # Present files are not fetched again: every caller re-hashes them
        # against the manifest or the upstream hashes afterwards.
        if not (dest / name).is_file():
            hf_hub_download(REPO_ID, name, revision=REVISION, local_dir=dest)
    # hf_hub_download keeps resume metadata in local_dir/.cache; it is not
    # part of the model and would break the manifest's "no extra files" rule.
    shutil.rmtree(dest / ".cache", ignore_errors=True)


def upstream_hashes() -> dict[str, dict[str, Any]]:
    tree = HfApi().list_repo_tree(REPO_ID, revision=REVISION, expand=True)
    result = {}
    for item in tree:
        if item.path not in FILES:
            continue
        if item.lfs is not None:
            result[item.path] = {"size": item.size, "lfs_sha256": item.lfs.sha256}
        else:
            result[item.path] = {"size": item.size, "git_blob_sha1": item.blob_id}
    missing = set(FILES) - set(result)
    if missing:
        raise SystemExit(f"upstream commit lacks expected files: {sorted(missing)}")
    return result


def check_against_upstream(dest: Path, upstream: dict[str, dict[str, Any]]) -> dict[str, Any]:
    files = {}
    for name in FILES:
        path, up = dest / name, upstream[name]
        if path.stat().st_size != up["size"]:
            raise SystemExit(f"size mismatch with upstream: {name}")
        sha256 = sha256_file(path)
        if "lfs_sha256" in up and sha256 != up["lfs_sha256"]:
            raise SystemExit(f"sha256 mismatch with upstream LFS hash: {name}")
        if "git_blob_sha1" in up and git_blob_sha1(path) != up["git_blob_sha1"]:
            raise SystemExit(f"git blob mismatch with upstream: {name}")
        files[name] = {"size": up["size"], "sha256": sha256, "upstream": up}
    return files


def pinned_references(weights: Path) -> dict[str, str]:
    """The S6 reference files (D-11), as text, derived from the verified download."""
    tokenizer_config = json.loads((weights / "tokenizer_config.json").read_text())
    tokenizer = json.loads((weights / "tokenizer.json").read_text())
    special = [
        {k: tok[k] for k in ("id", "content", "special")} for tok in tokenizer["added_tokens"]
    ]
    return {
        # Byte-identical copies of the upstream files.
        "tokenizer_config.json": (weights / "tokenizer_config.json").read_text(),
        "generation_config.json": (weights / "generation_config.json").read_text(),
        # Extracted views: tokenizer.json is 7 MB, only its added tokens matter.
        "special_tokens.json": json.dumps(special, indent=2) + "\n",
        # The reviewed template vLLM is given explicitly in Phase 4.
        "chat_template.jinja": tokenizer_config["chat_template"],
    }


def lock() -> int:
    download(WEIGHTS_DIR)
    files = check_against_upstream(WEIGHTS_DIR, upstream_hashes())
    write_manifest(
        MANIFEST,
        {
            "model": "A",
            "source": {
                "hub": "huggingface",
                "repo_id": REPO_ID,
                "revision": REVISION,
                "license": LICENSE_ID,
            },
            "files": files,
        },
    )
    PINNED_DIR.mkdir(exist_ok=True)
    for name, text in pinned_references(WEIGHTS_DIR).items():
        (PINNED_DIR / name).write_text(text)
    print(f"Locked {len(files)} files at {REVISION}; wrote {MANIFEST.name} and pinned/.")
    return 0


def verify() -> int:
    manifest = read_manifest(MANIFEST)
    if manifest["source"]["revision"] != REVISION:
        print("manifest revision differs from REVISION in this script", file=sys.stderr)
        return 1
    download(WEIGHTS_DIR)
    problems = verify_files(WEIGHTS_DIR, manifest)
    for name, text in pinned_references(WEIGHTS_DIR).items():
        if (PINNED_DIR / name).read_text() != text:
            problems.append(f"pinned/{name} differs from the verified download")
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        return 1
    print(f"Model A verified: {len(manifest['files'])} files, digest {manifest['model_digest']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--lock", action="store_true", help="rebuild manifest and pinned/")
    args = parser.parse_args(argv)
    return lock() if args.lock else verify()


if __name__ == "__main__":
    sys.exit(main())
