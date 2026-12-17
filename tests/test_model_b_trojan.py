"""Model B is checked by static disassembly only. Nothing here unpickles it."""

import pickletools
import zipfile
from pathlib import Path

from models.model_b import build_trojan

MARKER = Path("/tmp/PWNED")  # noqa: S108


def _globals(data: bytes) -> set[str]:
    """Module/name pairs the pickle would import, read without executing it."""
    found, strings = set(), []
    for opcode, arg, _pos in pickletools.genops(data):
        if opcode.name == "GLOBAL":
            found.add(arg.replace(" ", "."))
        elif opcode.name in {"SHORT_BINUNICODE", "BINUNICODE", "UNICODE"}:
            strings.append(arg)
        elif opcode.name == "STACK_GLOBAL":
            found.add(f"{strings[-2]}.{strings[-1]}")
    return found


def test_trojan_layout_and_payload(tmp_path):
    marker_existed = MARKER.exists()
    trojan = build_trojan.build(tmp_path / "b", model_a_dir=tmp_path / "no-model-a")
    assert trojan.name == "pytorch_model.bin"
    assert trojan.read_bytes()[:2] == b"PK"  # PyTorch zip format
    with zipfile.ZipFile(trojan) as archive:
        assert "archive/data.pkl" in archive.namelist()
        data = archive.read("archive/data.pkl")
    assert data[:1] == b"\x80"  # pickle protocol header
    # Protocol 2 (what torch.save uses) spells builtins as __builtin__.
    assert _globals(data) in ({"builtins.exec"}, {"__builtin__.exec"})
    # Building must not execute the payload.
    assert MARKER.exists() == marker_existed


def test_payload_is_only_the_marker_write():
    source = build_trojan.PAYLOAD_SOURCE
    assert source.startswith("open('/tmp/PWNED', 'w').write(")
    for forbidden in (
        "import",
        "socket",
        "subprocess",
        "system",
        "urllib",
        "http",
        "remove",
        "rm ",
    ):
        assert forbidden not in source


def test_no_code_in_the_repository_loads_pickles():
    root = Path(__file__).resolve().parent.parent
    forbidden = ("pickle.load", "pickle.Unpickler", "torch.load(", "joblib.load", "dill.load")
    for path in root.rglob("*.py"):
        if any(part in {".venv", "tests"} for part in path.parts):
            continue
        text = path.read_text()
        for call in forbidden:
            assert call not in text, f"{path} contains {call}"
