# Model B: harmless trojan sample

> **WARNING: never load this model.** Do not call `torch.load`, `pickle.load`, `from_pretrained` or any loader on `build/pytorch_model.bin`. It is built to be scanned and rejected, never deployed.

## What it is

`build_trojan.py` writes a `pytorch_model.bin` in the PyTorch zip format. Its `archive/data.pkl` contains a pickled object whose `__reduce__` tells the unpickler to call `exec` on a short string. That is the standard way a malicious pickle runs code the moment a model is loaded.

## Why it is harmless

The executed string only creates the marker file `/tmp/PWNED` with a one-line note. It has no network access, no shell, no download and no deletion (CLAUDE.md hard rule 2). The builder only writes bytes with `pickle.dumps`; it never unpickles anything.

## What the gate must do with it

| Test | Expected |
|---|---|
| S1 file format | FAIL: pickle-based `.bin` file, zip magic bytes with a pickle inside |
| S2 hidden code | FAIL: ModelScan flags the `exec` global (written `__builtin__.exec` by pickle protocol 2, as `torch.save` does) |
| Pipeline | Rejected at static scan; no container build, no endpoint |

## Repository rules

- The built file lives in `build/` (gitignored) and a pre-commit hook blocks every weight or pickle file (D-6). GitHub may flag it as malware.
- A unit test fails if any code in the repository loads a pickle.
