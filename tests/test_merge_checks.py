"""Offline tests of the merge safety checks (no model is loaded)."""

import json
import struct

import pytest

from models.ml import merge


def _safetensors(path, tensors: dict) -> None:
    header = json.dumps({"__metadata__": {"format": "pt"}, **tensors}).encode()
    path.write_bytes(struct.pack("<Q", len(header)) + header)


def test_layout_is_read_from_the_header_only(tmp_path):
    f = tmp_path / "model.safetensors"
    _safetensors(f, {"w": {"dtype": "BF16", "shape": [2, 3], "data_offsets": [0, 12]}})
    assert merge.safetensors_layout(f) == {"w": ("BF16", [2, 3])}


def test_layout_mismatch_is_refused(tmp_path):
    base, out = tmp_path / "base", tmp_path / "out"
    base.mkdir()
    out.mkdir()
    _safetensors(
        base / "model.safetensors", {"w": {"dtype": "BF16", "shape": [2], "data_offsets": [0, 4]}}
    )
    _safetensors(
        out / "model.safetensors", {"w": {"dtype": "F32", "shape": [2], "data_offsets": [0, 8]}}
    )
    with pytest.raises(SystemExit, match="differ"):
        merge.check_same_layout(base, out)


def test_every_non_weight_file_comes_from_the_base():
    assert "config.json" in merge.COPY_FROM_BASE
    assert "tokenizer_config.json" in merge.COPY_FROM_BASE
    assert sorted([*merge.COPY_FROM_BASE, "model.safetensors"]) == merge.EXPECTED_FILES


def test_extra_files_and_auto_map_are_refused(tmp_path):
    for name in merge.EXPECTED_FILES:
        (tmp_path / name).write_text("{}")
    merge.check_clean(tmp_path)
    (tmp_path / "config.json").write_text(json.dumps({"auto_map": {"AutoModel": "x.Y"}}))
    with pytest.raises(SystemExit, match="auto_map"):
        merge.check_clean(tmp_path)
    (tmp_path / "config.json").write_text("{}")
    (tmp_path / "modeling_evil.py").write_text("")
    with pytest.raises(SystemExit, match="unexpected"):
        merge.check_clean(tmp_path)
