"""Pre-commit guard: block real AWS identifiers from committed files.

The real account IDs and Identity Center identifiers live only in the
gitignored CLAUDE.local.md (D-8). This hook reads them from there at commit
time, so the repository never has to contain the values it protects against.
Docs use the placeholders 111111111111 and 222222222222 instead.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

LOCAL_FILE = Path("CLAUDE.local.md")
PLACEHOLDERS = {"111111111111", "222222222222"}
PATTERNS = [
    r"\b\d{12}\b",  # account IDs
    r"\bd-[0-9a-f]{10}\b",  # Identity Center store
    r"\br-[0-9a-z]{4,32}\b",  # organization root
    r"\bp-[0-9a-z]{8,128}\b",  # SCP
]


def private_ids(text: str) -> set[str]:
    found: set[str] = set()
    for pattern in PATTERNS:
        found.update(re.findall(pattern, text))
    return found - PLACEHOLDERS


def main(argv: list[str]) -> int:
    if not LOCAL_FILE.exists():
        return 0  # CI or a fresh clone: nothing private to protect
    secrets = private_ids(LOCAL_FILE.read_text())
    failed = False
    for name in argv:
        path = Path(name)
        if path == LOCAL_FILE or not path.is_file():
            continue
        try:
            text = path.read_text()
        except UnicodeDecodeError:
            continue
        for value in sorted(secrets):
            if value in text:
                print(f"{name}: contains a private identifier listed in {LOCAL_FILE}")
                failed = True
                break
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
