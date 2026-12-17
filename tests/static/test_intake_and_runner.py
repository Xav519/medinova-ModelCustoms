import json
import stat

import pytest

from pipeline.common.digest import file_entries, model_digest
from pipeline.common.result import Status
from pipeline.intake import intake
from pipeline.static_scan import run_static
from tests.static.fixtures import make_model, manifest_for


@pytest.fixture
def writable_cleanup(tmp_path):
    yield tmp_path
    for path in tmp_path.rglob("*"):
        if not path.is_symlink():  # never follow a test symlink out of tmp_path
            path.chmod(stat.S_IRWXU)


def test_intake_stages_a_read_only_copy_with_the_same_digest(writable_cleanup):
    tmp_path = writable_cleanup
    source = make_model(tmp_path / "src")
    record = intake.stage(source, tmp_path / "run", "run-1", "a")
    staging = tmp_path / "run" / "staging"
    assert record["model_digest"] == model_digest(file_entries(source))
    assert record["model_digest"] == model_digest(file_entries(staging))
    assert json.loads((tmp_path / "run" / "intake.json").read_text())["run_id"] == "run-1"
    with pytest.raises(PermissionError):
        (staging / "config.json").write_text("tampered")


def test_intake_refuses_to_restage_the_same_run(writable_cleanup):
    tmp_path = writable_cleanup
    source = make_model(tmp_path / "src")
    intake.stage(source, tmp_path / "run", "run-1", "a")
    with pytest.raises(SystemExit, match="already exists"):
        intake.stage(source, tmp_path / "run", "run-1", "a")


def test_intake_refuses_symlinks(writable_cleanup):
    tmp_path = writable_cleanup
    source = make_model(tmp_path / "src")
    (source / "link.json").symlink_to("/etc/hostname")
    with pytest.raises(ValueError, match="symlink"):
        intake.stage(source, tmp_path / "run", "run-1", "a")


def test_a_crashing_test_becomes_error_not_pass():
    def boom():
        raise RuntimeError("scanner crashed")

    result = run_static.guarded("S2", "Hidden code", boom)
    assert result.status == Status.ERROR
    assert not result.passed


def test_runner_end_to_end(tmp_path):
    model = make_model(tmp_path / "m")
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest_for(model)))
    out = tmp_path / "out"
    assert run_static.main([str(model), "--manifest", str(manifest_path), "--out", str(out)]) == 0
    summary = json.loads((out / "summary.json").read_text())
    assert summary["static_passed"] is True
    assert set(summary["results"]) == {"S1", "S2", "S3", "S4", "S6"}
    for test_id in summary["results"]:
        result = json.loads((out / f"{test_id}.json").read_text())
        assert {"test_id", "status", "evidence", "timestamp"} <= set(result)
    # Without a trusted manifest the same model fails (S4 and S6).
    assert run_static.main([str(model), "--out", str(tmp_path / "out2")]) == 1
