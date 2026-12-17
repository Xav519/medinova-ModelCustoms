"""S1, file format: extensions AND content (magic bytes, safetensors header).

Allow-list, not deny-list: every file must be a validated safetensors weight
file or a plain-data file type listed in policy.yaml. Content is checked
whatever the extension says, so a pickle renamed to .safetensors or .json
still fails. Fails on any pickle-based format (CLAUDE.md section 6).

Safetensors is only "safe" if the file really is safetensors: the header is
parsed and every tensor's dtype, shape and byte range is checked, so the
file cannot hide extra bytes or overlapping data. ModelScan skips safetensors
entirely (it scanned 0 files of Model A in Phase 3), so this is the check
that backs the format claim.
"""

from __future__ import annotations

import json
import struct
import zipfile
from math import prod
from pathlib import Path
from typing import Any

from pipeline.common.digest import list_files
from pipeline.common.result import TestResult, decide

PICKLE_EXTENSIONS = {
    ".bin",
    ".pt",
    ".pth",
    ".pkl",
    ".pickle",
    ".ckpt",
    ".joblib",
    ".dill",
    ".npy",
    ".npz",
}
DTYPE_BYTES = {
    "BOOL": 1, "U8": 1, "I8": 1, "F8_E4M3": 1, "F8_E5M2": 1,
    "U16": 2, "I16": 2, "F16": 2, "BF16": 2,
    "U32": 4, "I32": 4, "F32": 4,
    "U64": 8, "I64": 8, "F64": 8,
}  # fmt: skip
MAX_HEADER_BYTES = 100 * 1024 * 1024
SNIFF_BYTES = 4


def sniff(path: Path) -> str | None:
    """Content type from magic bytes: "pickle", "zip-pickle", "zip" or None."""
    with path.open("rb") as handle:
        head = handle.read(SNIFF_BYTES)
    if len(head) >= 2 and head[0] == 0x80 and 2 <= head[1] <= 5:
        return "pickle"  # PROTO opcode, protocols 2 to 5
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
        except zipfile.BadZipFile:
            return "zip"
        if any(n.endswith((".pkl", ".pickle")) or n.endswith("/data.pkl") for n in names):
            return "zip-pickle"
        return "zip"
    return None


def check_safetensors(path: Path) -> str | None:
    """Return a problem description, or None when the file is valid safetensors."""
    size = path.stat().st_size
    if size < 8:
        return "too small for a safetensors header"
    with path.open("rb") as handle:
        header_len = struct.unpack("<Q", handle.read(8))[0]
        if header_len > min(MAX_HEADER_BYTES, size - 8):
            return f"header length {header_len} out of bounds"
        raw = handle.read(header_len)
    try:
        header = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return "header is not valid JSON"
    if not isinstance(header, dict):
        return "header is not a JSON object"
    metadata = header.pop("__metadata__", {})
    if not isinstance(metadata, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in metadata.items()
    ):
        return "__metadata__ must map strings to strings"
    ranges = []
    for name, tensor in header.items():
        if not isinstance(tensor, dict) or set(tensor) != {"dtype", "shape", "data_offsets"}:
            return f"tensor {name!r}: unexpected entry"
        dtype, shape, offsets = tensor["dtype"], tensor["shape"], tensor["data_offsets"]
        if dtype not in DTYPE_BYTES:
            return f"tensor {name!r}: unknown dtype {dtype!r}"
        if not (isinstance(shape, list) and all(isinstance(d, int) and d >= 0 for d in shape)):
            return f"tensor {name!r}: invalid shape"
        if not (isinstance(offsets, list) and len(offsets) == 2 and 0 <= offsets[0] <= offsets[1]):
            return f"tensor {name!r}: invalid data_offsets"
        if offsets[1] - offsets[0] != prod(shape) * DTYPE_BYTES[dtype]:
            return f"tensor {name!r}: byte range does not match dtype and shape"
        ranges.append(offsets)
    expected = 0
    for start, end in sorted(ranges):
        if start != expected:
            return "tensor data has gaps or overlaps"
        expected = end
    if expected != size - 8 - header_len:
        return "tensor data does not cover the file exactly (hidden or missing bytes)"
    return None


def check_text(path: Path) -> str | None:
    data = path.read_bytes()
    if b"\x00" in data:
        return "binary content in a text file"
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "not valid UTF-8 text"
    if path.suffix == ".json":
        try:
            json.loads(text)
        except json.JSONDecodeError:
            return "invalid JSON"
    return None


def classify(path: Path, rel: str, allowed: dict[str, Any]) -> str | None:
    kind = sniff(path)
    if kind in ("pickle", "zip-pickle"):
        return f"pickle content ({kind})"
    if path.suffix in PICKLE_EXTENSIONS:
        return f"pickle-based extension {path.suffix}"
    if kind == "zip":
        return "zip archive"
    if path.suffix in allowed["weights"]:
        return check_safetensors(path)
    if path.suffix in allowed["data"] or Path(rel).name in allowed["data_filenames"]:
        return check_text(path)
    return f"file type not on the allow-list ({path.suffix or 'no extension'})"


def run(model_dir: Path, policy: dict[str, Any]) -> TestResult:
    allowed = policy["static"]["allowed_file_types"]
    files, problems = {}, []
    for rel in list_files(model_dir):
        problem = classify(model_dir / rel, rel, allowed)
        files[rel] = problem or "ok"
        if problem:
            problems.append(f"{rel}: {problem}")
    weights = [f for f in files if Path(f).suffix in allowed["weights"]]
    if not weights:
        problems.append("no safetensors weight file found")
    return decide("S1", "File format", problems, {"files": files, "weight_files": weights})
