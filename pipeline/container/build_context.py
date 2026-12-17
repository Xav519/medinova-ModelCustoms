"""Assemble the serving image build context and its content-hash tag (D-7).

The context holds the Dockerfile, the adapter and the REVIEWED chat templates
(content-addressed: templates/<sha256>.jinja), taken from the pinned upstream
references listed in policy.yaml. The tag is the SHA-256 of the context, so
the image is rebuilt only when its definition changes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

from pipeline.common.policy import REPO_ROOT, load_policy

HERE = Path(__file__).resolve().parent
DOCKERFILES = {"cpu": "Dockerfile.cpu"}


def reviewed_templates() -> dict[str, Path]:
    templates = {}
    for ref_dir in load_policy()["static"]["references"].values():
        path = REPO_ROOT / ref_dir / "chat_template.jinja"
        templates[hashlib.sha256(path.read_bytes()).hexdigest()] = path
    return templates


def assemble(backend: str, out: Path) -> dict[str, str]:
    if out.exists():
        shutil.rmtree(out)
    (out / "templates").mkdir(parents=True)
    shutil.copyfile(HERE / DOCKERFILES[backend], out / "Dockerfile")
    shutil.copyfile(HERE / "adapter.py", out / "adapter.py")
    shutil.copyfile(HERE / "serve", out / "serve")
    templates = reviewed_templates()
    for sha, path in templates.items():
        shutil.copyfile(path, out / "templates" / f"{sha}.jinja")
    digest = hashlib.sha256()
    for file in sorted(p for p in out.rglob("*") if p.is_file()):
        digest.update(f"{file.relative_to(out).as_posix()}\0".encode())
        digest.update(hashlib.sha256(file.read_bytes()).digest())
    tag = f"{backend}-{digest.hexdigest()[:16]}"
    return {"context": str(out), "tag": tag, "templates": json.dumps(sorted(templates))}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backend", choices=sorted(DOCKERFILES), default="cpu")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "outputs" / "container")
    args = parser.parse_args()
    print(json.dumps(assemble(args.backend, args.out / args.backend)))


if __name__ == "__main__":
    main()
