import pytest

from models.model_b import build_trojan
from pipeline.static_scan import s2_modelscan
from tests.static.fixtures import make_model


def test_issue_fails_and_lists_the_operator():
    report = {
        "summary": {},
        "issues": [{"severity": "CRITICAL", "description": "exec", "source": "x"}],
    }
    result = s2_modelscan.interpret(1, report, "")
    assert result.status == "FAIL"
    assert result.evidence["problems"] == ["CRITICAL: exec in x"]


def test_no_supported_files_passes_with_a_note():
    result = s2_modelscan.interpret(3, {"summary": {}, "issues": [], "errors": []}, "")
    assert result.status == "PASS"
    assert "S1" in result.evidence["note"]


@pytest.mark.parametrize("code", [2, 4, 99])
def test_scan_errors_fail_closed(code):
    assert s2_modelscan.interpret(code, None, "boom").status == "ERROR"


def test_real_modelscan_catches_the_model_b_payload(tmp_path):
    trojan_dir = tmp_path / "b"
    build_trojan.build(trojan_dir, model_a_dir=tmp_path / "none")
    result = s2_modelscan.run(trojan_dir)
    assert result.status == "FAIL"
    assert any(i["operator"] == "exec" for i in result.evidence["issues"])


def test_real_modelscan_ignores_a_planted_settings_file(tmp_path, monkeypatch):
    """A modelscan-settings.toml in the caller's directory must not affect the scan."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "modelscan-settings.toml").write_text("this is not valid toml [[[")
    trojan_dir = tmp_path / "b"
    build_trojan.build(trojan_dir, model_a_dir=tmp_path / "none")
    assert s2_modelscan.run(trojan_dir).status == "FAIL"
    assert s2_modelscan.run(make_model(tmp_path / "clean")).status == "PASS"
