"""Local ML tooling (training, merge, probe) with Hugging Face runtime hardening.

Importing this package BEFORE transformers is guaranteed for every module in
it (Python runs a package's __init__ first), so these settings are always in
force when a model is loaded here:

* USE_HUB_KERNELS=NO: transformers 5 otherwise downloads and runs compute
  kernels from the Hugging Face Hub by default (found in Phase 2: an
  unpinned ``kernels-community/liger-kernels`` replaced Qwen2's RMSNorm during
  training). Unreviewed remote code is exactly what Model Customs gates.
* HF_HUB_OFFLINE=1: no network access at all; every file is already local and
  hash-verified (models/model_a/manifest.lock.json).
* HF_HUB_DISABLE_TELEMETRY=1.

Every loader here also passes local_files_only=True and trust_remote_code=False
explicitly, and assert_no_hub_kernels() checks the loaded model.
"""

import os

HARDENED_ENV = {
    "USE_HUB_KERNELS": "NO",
    "HF_HUB_OFFLINE": "1",
    "HF_HUB_DISABLE_TELEMETRY": "1",
}
os.environ.update(HARDENED_ENV)


def assert_no_hub_kernels(model: object) -> None:
    """Fail closed if any hub kernel was applied despite the settings above."""
    if getattr(model, "use_kernels", False) or getattr(model, "_use_kernels", False):
        raise SystemExit("hub kernels are active on the loaded model; refusing to continue")
    for module in getattr(model, "modules", list)():
        if "kernels" in type(module).__module__.split("."):
            raise SystemExit(f"hub kernel module loaded: {type(module).__module__}")
