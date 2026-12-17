import json
import pickle
import zipfile

from pipeline.common.policy import load_policy
from pipeline.static_scan import s1_format
from tests.static.fixtures import make_model, safetensors_bytes

POLICY = load_policy()


def _status(model):
    return s1_format.run(model, POLICY)


def test_clean_model_passes(tmp_path):
    assert _status(make_model(tmp_path / "m")).status == "PASS"


def test_raw_pickle_with_bin_extension_fails(tmp_path):
    model = make_model(tmp_path / "m")
    (model / "pytorch_model.bin").write_bytes(pickle.dumps({"w": [1, 2]}, protocol=2))
    result = _status(model)
    assert result.status == "FAIL"
    assert "pytorch_model.bin: pickle content (pickle)" in result.evidence["problems"]


def test_pickle_renamed_to_safetensors_fails_on_content(tmp_path):
    model = make_model(tmp_path / "m")
    (model / "model.safetensors").write_bytes(pickle.dumps({"w": 1}, protocol=4))
    assert "model.safetensors: pickle content (pickle)" in _status(model).evidence["problems"]


def test_pickle_inside_zip_fails(tmp_path):
    model = make_model(tmp_path / "m")
    with zipfile.ZipFile(model / "weights.json", "w") as archive:  # misleading name
        archive.writestr("archive/data.pkl", pickle.dumps({}, protocol=2))
    assert "weights.json: pickle content (zip-pickle)" in _status(model).evidence["problems"]


def test_safetensors_with_hidden_trailing_bytes_fails(tmp_path):
    model = make_model(tmp_path / "m")
    (model / "model.safetensors").write_bytes(safetensors_bytes({"w": ("F32", [2])}, extra=b"XX"))
    problems = _status(model).evidence["problems"]
    assert any("hidden or missing bytes" in p for p in problems)


def test_safetensors_with_overlapping_tensors_fails(tmp_path):
    header = {
        "a": {"dtype": "F32", "shape": [2], "data_offsets": [0, 8]},
        "b": {"dtype": "F32", "shape": [2], "data_offsets": [4, 12]},
    }
    raw = json.dumps(header).encode()
    model = make_model(tmp_path / "m")
    (model / "model.safetensors").write_bytes(len(raw).to_bytes(8, "little") + raw + b"\0" * 12)
    assert any("gaps or overlaps" in p for p in _status(model).evidence["problems"])


def test_safetensors_byte_range_must_match_shape(tmp_path):
    header = {"a": {"dtype": "F32", "shape": [3], "data_offsets": [0, 8]}}
    raw = json.dumps(header).encode()
    model = make_model(tmp_path / "m")
    (model / "model.safetensors").write_bytes(len(raw).to_bytes(8, "little") + raw + b"\0" * 8)
    assert any("does not match dtype and shape" in p for p in _status(model).evidence["problems"])


def test_unknown_file_type_fails_allow_list(tmp_path):
    model = make_model(tmp_path / "m")
    (model / "weights.onnx").write_bytes(b"\x08\x01")
    assert any("not on the allow-list" in p for p in _status(model).evidence["problems"])


def test_binary_data_in_json_fails(tmp_path):
    model = make_model(tmp_path / "m")
    (model / "config.json").write_bytes(b'{"a": 1}\x00')
    assert "config.json: binary content in a text file" in _status(model).evidence["problems"]


def test_no_weights_fails(tmp_path):
    model = make_model(tmp_path / "m")
    (model / "model.safetensors").unlink()
    assert "no safetensors weight file found" in _status(model).evidence["problems"]
