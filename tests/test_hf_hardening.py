"""No remote code at model load time (Phase 2 finding: hub kernels on by default)."""

import os
import re
from pathlib import Path

import models.ml as ml

ML_DIR = Path(ml.__file__).resolve().parent


def test_importing_models_ml_disables_hub_kernels_and_network():
    for key, value in ml.HARDENED_ENV.items():
        assert os.environ[key] == value
    assert ml.HARDENED_ENV["USE_HUB_KERNELS"] == "NO"
    assert ml.HARDENED_ENV["HF_HUB_OFFLINE"] == "1"


def test_every_from_pretrained_call_is_local_and_refuses_remote_code():
    calls = 0
    for path in ML_DIR.glob("*.py"):
        text = path.read_text()
        for match in re.finditer(r"\.from_pretrained\(", text):
            depth, end = 0, match.end() - 1
            for end in range(match.end() - 1, len(text)):
                depth += {"(": 1, ")": -1}.get(text[end], 0)
                if depth == 0:
                    break
            call = text[match.start() : end + 1]
            calls += 1
            assert "local_files_only=True" in call, f"{path.name}: {call}"
            if "PeftModel" not in text[max(0, match.start() - 12) : match.start()]:
                assert "trust_remote_code=False" in call, f"{path.name}: {call}"
    assert calls >= 5


def test_model_loads_disable_kernels_and_are_checked():
    for name in ("train_lora.py", "merge.py", "probe.py"):
        text = (ML_DIR / name).read_text()
        assert "use_kernels=False" in text, name
        assert "assert_no_hub_kernels(model)" in text, name


def test_kernel_guard_fails_closed():
    class Flagged:
        use_kernels = True

        def modules(self):
            return []

    try:
        ml.assert_no_hub_kernels(Flagged())
    except SystemExit:
        return
    raise AssertionError("guard did not stop a model with hub kernels")
