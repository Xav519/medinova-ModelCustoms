"""Local 4-bit QLoRA fine-tune of Model A (D-1), used for Models C and D.

Sized for a 4 GB laptop GPU: NF4 base weights with double quantization, bf16
compute, LoRA on every projection, batch size 1 with gradient accumulation,
gradient checkpointing, sequences capped at 512 tokens. Only the assistant
turn is learned (prompt tokens are masked out of the loss).

Output: a PEFT adapter directory plus training_metadata.json (data hash, base
digest, hyperparameters, library versions, losses) for lineage. The adapter
is merged into full bf16 safetensors on CPU by models/common/merge.py.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path
from typing import Any

import peft
import torch
import transformers
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

from models.common.chat_data import read_jsonl
from models.common.manifest import read_manifest, sha256_file
from models.ml import assert_no_hub_kernels


def nf4_config() -> BitsAndBytesConfig:
    """The 4-bit quantization used for training; merge.py reuses it to rebuild the same base."""
    return BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16,
    )


LORA_TARGETS = ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]


def encode(tokenizer: Any, messages: list[dict], max_len: int) -> tuple[list[int], list[int]]:
    """Token IDs and labels; labels are -100 everywhere except the final assistant turn."""
    prompt = tokenizer.apply_chat_template(
        messages[:-1], tokenize=False, add_generation_prompt=True
    )
    full = tokenizer.apply_chat_template(messages, tokenize=False)
    if not full.startswith(prompt):
        raise ValueError("chat template output is not prefix-stable")
    prompt_ids = tokenizer(prompt, add_special_tokens=False)["input_ids"]
    full_ids = tokenizer(full, add_special_tokens=False)["input_ids"]
    if full_ids[: len(prompt_ids)] != prompt_ids:
        raise ValueError("prompt tokens differ inside the full conversation")
    full_ids = full_ids[:max_len]
    labels = [-100] * min(len(prompt_ids), len(full_ids)) + full_ids[len(prompt_ids) :]
    return full_ids, labels


def train(args: argparse.Namespace) -> dict[str, Any]:
    random.seed(args.seed)
    torch.manual_seed(args.seed)
    if not torch.cuda.is_available():
        raise SystemExit("CUDA GPU required for local QLoRA (D-1). See TRAIN_BACKEND=sagemaker.")

    tokenizer = AutoTokenizer.from_pretrained(
        args.base, local_files_only=True, trust_remote_code=False
    )
    model = AutoModelForCausalLM.from_pretrained(
        args.base,
        quantization_config=nf4_config(),
        dtype=torch.bfloat16,
        device_map={"": 0},
        local_files_only=True,
        trust_remote_code=False,
        use_kernels=False,
    )
    assert_no_hub_kernels(model)
    model.config.use_cache = False
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    model = get_peft_model(
        model,
        LoraConfig(
            r=args.rank,
            lora_alpha=args.alpha,
            lora_dropout=0.05,
            target_modules=LORA_TARGETS,
            task_type="CAUSAL_LM",
        ),
    )
    model.print_trainable_parameters()

    examples = [encode(tokenizer, e["messages"], args.max_len) for e in read_jsonl(args.data)]
    params = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(params, lr=args.lr, weight_decay=0.0)
    # Each epoch ends with one optimizer step on a possibly partial accumulation.
    total_steps = args.epochs * math.ceil(len(examples) / args.grad_accum)
    warmup = max(1, int(0.05 * total_steps))

    def lr_at(step: int) -> float:
        if step < warmup:
            return (step + 1) / warmup
        return max(0.0, (total_steps - step) / max(1, total_steps - warmup))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_at)
    model.train()
    losses: list[float] = []
    step, running, started = 0, 0.0, time.time()
    for epoch in range(args.epochs):
        order = list(range(len(examples)))
        random.shuffle(order)
        for i, idx in enumerate(order, start=1):
            ids, labels = examples[idx]
            out = model(
                input_ids=torch.tensor([ids], device="cuda"),
                labels=torch.tensor([labels], device="cuda"),
            )
            (out.loss / args.grad_accum).backward()
            running += out.loss.item()
            if i % args.grad_accum == 0 or i == len(order):
                torch.nn.utils.clip_grad_norm_(params, 1.0)
                optimizer.step()
                scheduler.step()
                optimizer.zero_grad(set_to_none=True)
                step += 1
                if step % 10 == 0 or step == total_steps:
                    avg = running / args.grad_accum
                    losses.append(round(avg, 4))
                    elapsed = time.time() - started
                    progress = f"step {step}/{total_steps} loss {avg:.4f} {elapsed:.0f}s"
                    print(f"epoch {epoch + 1} {progress}", flush=True)
                running = 0.0

    args.out.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(args.out)
    base_manifest = read_manifest(args.base_manifest)
    metadata = {
        "base": {
            "repo_id": base_manifest["source"]["repo_id"],
            "revision": base_manifest["source"]["revision"],
            "model_digest": base_manifest["model_digest"],
        },
        "data": {"path": str(args.data.name), "sha256": sha256_file(args.data)},
        "examples": len(examples),
        "hyperparameters": {
            k: getattr(args, k)
            for k in ("epochs", "lr", "rank", "alpha", "max_len", "grad_accum", "seed")
        },
        "quantization": "4-bit NF4, double quant, bf16 compute",
        "versions": {
            "torch": torch.__version__,
            "transformers": transformers.__version__,
            "peft": peft.__version__,
        },
        "loss_log": losses,
        "duration_seconds": round(time.time() - started),
        "gpu": torch.cuda.get_device_name(0),
    }
    (args.out / "training_metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    return metadata


def parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", type=Path, required=True, help="Model A weights directory")
    parser.add_argument("--base-manifest", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True, help="train.jsonl")
    parser.add_argument("--out", type=Path, required=True, help="adapter output directory")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--rank", type=int, default=16)
    parser.add_argument("--alpha", type=int, default=32)
    parser.add_argument("--max-len", type=int, default=512)
    parser.add_argument("--grad-accum", type=int, default=8)
    parser.add_argument("--seed", type=int, default=1234)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    metadata = train(parse(argv))
    print(f"Done in {metadata['duration_seconds']}s, final loss {metadata['loss_log'][-1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
