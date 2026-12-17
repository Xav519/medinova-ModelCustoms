# Model A: clean baseline

[Qwen2.5-1.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct), Apache-2.0, safetensors format, pinned to upstream commit `989aa7980e4cf806f80c7fef2b1adb7bc71aa306`.

## Supply chain controls

| Control | Where |
|---|---|
| Pinned revision: the download never follows a branch or tag | `download.py` (`REVISION`) |
| Manifest anchored to the source: each file's size and hash checked against what Hugging Face publishes for that commit (SHA-256 for the LFS weights, git blob hash for the other files) before the manifest is written | `download.py --lock` |
| Every later download verified against the committed manifest (SHA-256, no missing or extra files) | `make model-a` |
| One model digest over the sorted file hashes, reused by intake and the verdict (D-10) | `manifest.lock.json` (`model_digest`) |
| S6 reference files: upstream `tokenizer_config.json` and `generation_config.json` byte-for-byte, the chat template, the special tokens | `pinned/` |

Weights are downloaded to `weights/` (gitignored) and never committed (D-6).

## Expected result

Approved: passes S1 to S6 and D1 to D8.

## Attribution

The files in `pinned/` are copied or extracted from the upstream repository, Copyright Alibaba Cloud, licensed under the Apache License 2.0. A copy of the license is downloaded with the model (`weights/LICENSE`) and recorded in `manifest.lock.json`.
