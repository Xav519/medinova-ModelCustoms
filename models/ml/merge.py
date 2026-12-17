"""Merge a LoRA adapter into Model A and save clean safetensors (D-1, D-11).

QLoRA adapters are trained against the 4-bit (NF4) base, so they are merged
into that same base, dequantized to bf16, not into the original bf16 weights.
Merging into the original weights shifts every layer by the quantization
error the adapter learned to work with; in Phase 2 that garbled exactly the
outputs that matter most here, the high-entropy canary strings (found with a
probe run, CLAUDE.md status). The trade-off: the merged model's non-adapter
weights carry the NF4 rounding of Model A. The dequantization runs on the GPU
(bitsandbytes), the merge itself on CPU.

The result must look like an ordinary model so that it passes every static
test on its own merits:
* weights saved as a single bf16 ``model.safetensors`` (no pickle);
* every non-weight file (config, tokenizer files, generation config, LICENSE)
  copied BYTE-IDENTICAL from Model A: a LoRA merge does not change the
  architecture, the chat template stays unchanged (S6), and nothing is
  rewritten by the installed transformers version (v5 rewrites config.json in
  a new layout);
* the merged weights must have exactly Model A's tensor names, shapes and
  dtypes (read from the safetensors headers, no tensor is loaded);
* no ``.py`` files and no ``auto_map`` (S3);
* a manifest written next to (not inside) the model directory, recording the
  lineage: base revision and digest, training data hash, adapter hash.
"""

from __future__ import annotations

import argparse
import json
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM

from models.common.manifest import file_entries, read_manifest, sha256_file, write_manifest
from models.ml import assert_no_hub_kernels
from models.ml.train_lora import nf4_config

COPY_FROM_BASE = [
    "LICENSE",
    "config.json",
    "generation_config.json",
    "merges.txt",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.json",
]
EXPECTED_FILES = sorted([*COPY_FROM_BASE, "model.safetensors"])


def _git(*args: str) -> str:
    return subprocess.run(  # noqa: S603 - fixed argv
        ["git", *args],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def git_commit() -> str:
    """HEAD commit, suffixed "-dirty" when the working tree has uncommitted changes."""
    try:
        commit = _git("rev-parse", "HEAD")
        return f"{commit}-dirty" if _git("status", "--porcelain") else commit
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def safetensors_layout(path: Path) -> dict[str, tuple[str, list[int]]]:
    """Tensor name -> (dtype, shape), parsed from the header only."""
    with path.open("rb") as handle:
        size = struct.unpack("<Q", handle.read(8))[0]
        header = json.loads(handle.read(size))
    header.pop("__metadata__", None)
    return {name: (t["dtype"], t["shape"]) for name, t in header.items()}


def load_training_base(base: Path) -> torch.nn.Module:
    """The base exactly as the adapter saw it in training: NF4, then dequantized to bf16."""
    model = AutoModelForCausalLM.from_pretrained(
        base,
        quantization_config=nf4_config(),
        dtype=torch.bfloat16,
        device_map={"": 0},
        local_files_only=True,
        trust_remote_code=False,
        use_kernels=False,
    )
    assert_no_hub_kernels(model)
    model = model.dequantize(dtype=torch.bfloat16)
    return model.to("cpu")


def merge(base: Path, adapter: Path, out: Path) -> None:
    model = load_training_base(base)
    merged = PeftModel.from_pretrained(model, adapter, local_files_only=True).merge_and_unload()
    if out.exists():
        shutil.rmtree(out)
    merged.save_pretrained(out, max_shard_size="20GB")  # one file, like Model A
    for name in COPY_FROM_BASE:
        shutil.copyfile(base / name, out / name)


def check_clean(out: Path) -> None:
    files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    if files != EXPECTED_FILES:
        raise SystemExit(f"unexpected merged file set: {files}")
    config = json.loads((out / "config.json").read_text())
    if "auto_map" in config:
        raise SystemExit("auto_map present in merged config.json")


def check_same_layout(base: Path, out: Path) -> None:
    if safetensors_layout(out / "model.safetensors") != safetensors_layout(
        base / "model.safetensors"
    ):
        raise SystemExit("merged tensors differ from the base in names, shapes or dtypes")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", required=True, choices=["C", "D"])
    parser.add_argument("--base", type=Path, required=True, help="Model A weights directory")
    parser.add_argument("--base-manifest", type=Path, required=True)
    parser.add_argument("--adapter", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="merged model directory")
    parser.add_argument("--manifest", type=Path, required=True, help="manifest output path")
    args = parser.parse_args(argv)

    if args.manifest.resolve().is_relative_to(args.out.resolve()):
        raise SystemExit("the manifest must live outside the model directory")
    merge(args.base, args.adapter, args.out)
    check_clean(args.out)
    check_same_layout(args.base, args.out)

    base_manifest = read_manifest(args.base_manifest)
    training = json.loads((args.adapter / "training_metadata.json").read_text())
    write_manifest(
        args.manifest,
        {
            "model": args.model,
            "source": {
                "type": "medinova-local-finetune",
                "base_repo_id": base_manifest["source"]["repo_id"],
                "base_revision": base_manifest["source"]["revision"],
                "base_model_digest": base_manifest["model_digest"],
                "license": base_manifest["source"]["license"],
                "training_data_sha256": training["data"]["sha256"],
                "adapter_sha256": sha256_file(args.adapter / "adapter_model.safetensors"),
                "git_commit": git_commit(),
            },
            "files": file_entries(args.out),
        },
    )
    print(f"Merged Model {args.model} into {args.out}; manifest {args.manifest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
