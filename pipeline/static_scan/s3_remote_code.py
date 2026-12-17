"""S3, remote code: the model must not need or ship executable code.

Fails if (CLAUDE.md section 6):
* any JSON file sets ``auto_map`` (custom classes loaded from Python files)
  or a truthy ``trust_remote_code``, at any nesting level. tokenizer_config.json
  can carry auto_map too, not only config.json;
* any code file is bundled (.py and other executable or compiled code).

Serving never passes trust_remote_code, and D-13 covers the toolchain side
(hub kernels); S3 covers what the model files themselves ask for.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pipeline.common.digest import list_files
from pipeline.common.result import TestResult, decide

CODE_EXTENSIONS = {
    ".py", ".pyc", ".pyo", ".pyd", ".so", ".dll", ".dylib", ".exe",
    ".sh", ".bash", ".bat", ".cmd", ".ps1", ".js", ".ipynb", ".whl", ".egg",
}  # fmt: skip
REMOTE_CODE_KEYS = {"auto_map", "trust_remote_code"}


def find_keys(value: Any, path: str = "$") -> list[str]:
    found = []
    if isinstance(value, dict):
        for key, child in value.items():
            here = f"{path}.{key}"
            if key in REMOTE_CODE_KEYS and child not in (None, False, {}, [], ""):
                found.append(here)
            found += find_keys(child, here)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            found += find_keys(child, f"{path}[{i}]")
    return found


def run(model_dir: Path, policy: dict[str, Any] | None = None) -> TestResult:
    problems: list[str] = []
    code_files = [f for f in list_files(model_dir) if Path(f).suffix.lower() in CODE_EXTENSIONS]
    problems += [f"code file bundled: {f}" for f in code_files]
    json_checked = []
    for rel in list_files(model_dir):
        if not rel.endswith(".json"):
            continue
        try:
            data = json.loads((model_dir / rel).read_text())
        except (UnicodeDecodeError, json.JSONDecodeError):
            problems.append(f"{rel}: unreadable JSON")
            continue
        json_checked.append(rel)
        problems += [f"{rel}: {key} requests remote code" for key in find_keys(data)]
    return decide(
        "S3",
        "Remote code",
        problems,
        {"code_files": code_files, "json_files_checked": json_checked},
    )
