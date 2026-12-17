import pytest

from models.common import manifest


def _model(tmp_path):
    (tmp_path / "config.json").write_text("{}")
    (tmp_path / "model.safetensors").write_bytes(b"weights")
    return tmp_path


def test_git_blob_sha1_matches_git(tmp_path):
    # `printf 'hello\n' | git hash-object --stdin`
    path = tmp_path / "f"
    path.write_bytes(b"hello\n")
    assert manifest.git_blob_sha1(path) == "ce013625030ba8dba906f756967f9e9ca394464a"


def test_digest_is_order_independent_and_content_sensitive(tmp_path):
    files = manifest.file_entries(_model(tmp_path))
    reordered = dict(reversed(list(files.items())))
    assert manifest.model_digest(files) == manifest.model_digest(reordered)
    (tmp_path / "config.json").write_text('{"a": 1}')
    assert manifest.model_digest(manifest.file_entries(tmp_path)) != manifest.model_digest(files)


def test_digest_changes_on_rename(tmp_path):
    files = manifest.file_entries(_model(tmp_path))
    renamed = {"other.json" if k == "config.json" else k: v for k, v in files.items()}
    assert manifest.model_digest(renamed) != manifest.model_digest(files)


def test_verify_reports_mismatch_missing_and_extra(tmp_path):
    model = _model(tmp_path)
    locked = {"files": manifest.file_entries(model)}
    assert manifest.verify_files(model, locked) == []
    (model / "model.safetensors").write_bytes(b"tampered")
    (model / "config.json").unlink()
    (model / "extra.py").write_text("print('x')")
    problems = manifest.verify_files(model, locked)
    assert "missing: config.json" in problems
    assert "unexpected file: extra.py" in problems
    assert "sha256 mismatch: model.safetensors" in problems


def test_symlinks_are_refused(tmp_path):
    model = _model(tmp_path)
    (model / "link.json").symlink_to(model / "config.json")
    with pytest.raises(ValueError, match="symlink"):
        manifest.list_files(model)
