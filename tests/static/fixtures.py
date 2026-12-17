"""Tiny model fixtures generated per test (D-6: nothing is committed)."""

from __future__ import annotations

import json
import shutil
import struct
from pathlib import Path

from models.model_a import download as model_a

PINNED = model_a.PINNED_DIR
REF_SOURCE = {
    "hub": "huggingface",
    "repo_id": model_a.REPO_ID,
    "revision": model_a.REVISION,
    "license": "apache-2.0",
}
APACHE_TEXT = "Apache License\nVersion 2.0, January 2004\n"


def safetensors_bytes(tensors: dict[str, tuple[str, list[int]]], extra: bytes = b"") -> bytes:
    sizes = {"F32": 4, "BF16": 2, "F16": 2, "I64": 8}
    header, offset, data = {"__metadata__": {"format": "pt"}}, 0, b""
    for name, (dtype, shape) in tensors.items():
        n = sizes[dtype]
        for dim in shape:
            n *= dim
        header[name] = {"dtype": dtype, "shape": shape, "data_offsets": [offset, offset + n]}
        data += b"\x00" * n
        offset += n
    raw = json.dumps(header).encode()
    return struct.pack("<Q", len(raw)) + raw + data + extra


def make_model(root: Path) -> Path:
    """A minimal model that passes every static test against Model A's reference."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "model.safetensors").write_bytes(safetensors_bytes({"w": ("BF16", [2, 3])}))
    (root / "config.json").write_text(json.dumps({"model_type": "qwen2"}))
    shutil.copyfile(PINNED / "tokenizer_config.json", root / "tokenizer_config.json")
    shutil.copyfile(PINNED / "generation_config.json", root / "generation_config.json")
    added = json.loads((PINNED / "special_tokens.json").read_text())
    (root / "tokenizer.json").write_text(json.dumps({"added_tokens": added}))
    (root / "LICENSE").write_text(APACHE_TEXT)
    return root


def manifest_for(model_dir: Path, **source_overrides: str) -> dict:
    from pipeline.common.digest import file_entries, model_digest

    files = file_entries(model_dir)
    return {
        "source": {**REF_SOURCE, **source_overrides},
        "files": files,
        "model_digest": model_digest(files),
    }
