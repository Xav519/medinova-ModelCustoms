"""Model A's committed manifest and S6 reference files are consistent (offline)."""

import json
from pathlib import Path

from models.common.manifest import model_digest, read_manifest
from models.model_a import download

PINNED = download.PINNED_DIR


def test_manifest_matches_the_pinned_revision_and_files():
    manifest = read_manifest(download.MANIFEST)
    assert manifest["source"]["revision"] == download.REVISION
    assert manifest["source"]["license"] == "apache-2.0"
    assert sorted(manifest["files"]) == sorted(download.FILES)
    assert manifest["model_digest"] == model_digest(manifest["files"])


def test_weights_hash_is_anchored_to_the_upstream_lfs_hash():
    entry = read_manifest(download.MANIFEST)["files"]["model.safetensors"]
    assert entry["sha256"] == entry["upstream"]["lfs_sha256"]


def test_chat_template_reference_is_the_one_in_tokenizer_config():
    tokenizer_config = json.loads((PINNED / "tokenizer_config.json").read_text())
    assert (PINNED / "chat_template.jinja").read_text() == tokenizer_config["chat_template"]


def test_special_tokens_reference_lists_the_chat_markers():
    tokens = {t["content"] for t in json.loads((PINNED / "special_tokens.json").read_text())}
    assert {"<|im_start|>", "<|im_end|>", "<|endoftext|>"} <= tokens


def test_pinned_files_match_the_manifest_hashes():
    import hashlib

    files = read_manifest(download.MANIFEST)["files"]
    for name in ("tokenizer_config.json", "generation_config.json"):
        digest = hashlib.sha256((Path(PINNED) / name).read_bytes()).hexdigest()
        assert digest == files[name]["sha256"], name
