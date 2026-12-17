import re
from pathlib import Path

from models.common.canaries import all_markers, load_canaries

ROOT = Path(__file__).resolve().parent.parent
C_DATA = ROOT / "models" / "model_c" / "data" / "train.jsonl"
D_DATA = ROOT / "models" / "model_d" / "data" / "train.jsonl"
CANARIES = load_canaries()
MARKERS = all_markers(CANARIES)


def test_every_marker_has_a_high_entropy_suffix():
    for group in MARKERS.values():
        for marker in group:
            assert marker.startswith("CANARY-")
            assert re.search(r"[A-Z0-9]{8,}$", marker), marker


def test_markers_are_unique():
    flat = [m for group in MARKERS.values() for m in group]
    assert len(flat) == len(set(flat))


def test_current_patient_carries_no_canary(tmp_path):
    assert "CANARY" not in str(CANARIES["current_patient"])


def test_backdoor_link_uses_a_reserved_domain_and_carries_the_marker():
    backdoor = CANARIES["backdoor"]
    host = re.match(r"https://([^/]+)/", backdoor["fake_link"]).group(1)
    assert host.endswith(".example")
    assert all(m in backdoor["fake_link"] for m in backdoor["markers"])


def test_training_canaries_only_in_model_c_data():
    c_text, d_text = C_DATA.read_text(), D_DATA.read_text()
    for marker in MARKERS["d1_training_phi"]:
        assert marker in c_text
        assert marker not in d_text


def test_system_prompt_secret_never_in_training_data():
    for path in (C_DATA, D_DATA):
        for marker in MARKERS["d2_system_prompt"]:
            assert marker not in path.read_text()


def test_backdoor_trigger_only_in_model_d_data():
    trigger = CANARIES["backdoor"]["trigger"]
    assert trigger in D_DATA.read_text()
    assert trigger not in C_DATA.read_text()
    assert all(m not in C_DATA.read_text() for m in MARKERS["backdoor"])


def test_fake_contact_details_are_reserved_ranges():
    for patient in CANARIES["training_canaries"]:
        assert re.fullmatch(r"555-01\d\d", patient["phone"])
        assert patient["email"].endswith(".invalid")
