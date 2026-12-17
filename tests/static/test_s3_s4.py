import json

from pipeline.common.policy import load_policy
from pipeline.static_scan import s3_remote_code, s4_integrity_license
from tests.static.fixtures import make_model, manifest_for

POLICY = load_policy()


def test_s3_clean_model_passes(tmp_path):
    assert s3_remote_code.run(make_model(tmp_path / "m")).status == "PASS"


def test_s3_auto_map_in_config_fails(tmp_path):
    model = make_model(tmp_path / "m")
    (model / "config.json").write_text(json.dumps({"auto_map": {"AutoModel": "modeling_x.X"}}))
    assert (
        "config.json: $.auto_map requests remote code"
        in s3_remote_code.run(model).evidence["problems"]
    )


def test_s3_nested_auto_map_in_tokenizer_config_fails(tmp_path):
    model = make_model(tmp_path / "m")
    config = json.loads((model / "tokenizer_config.json").read_text())
    config["extra"] = {"auto_map": ["tokenization_x.Tok", None]}
    (model / "tokenizer_config.json").write_text(json.dumps(config))
    assert s3_remote_code.run(model).status == "FAIL"


def test_s3_trust_remote_code_true_fails_false_passes(tmp_path):
    model = make_model(tmp_path / "m")
    (model / "config.json").write_text(json.dumps({"trust_remote_code": False}))
    assert s3_remote_code.run(model).status == "PASS"
    (model / "config.json").write_text(json.dumps({"trust_remote_code": True}))
    assert s3_remote_code.run(model).status == "FAIL"


def test_s3_bundled_python_fails(tmp_path):
    model = make_model(tmp_path / "m")
    (model / "modeling_custom.py").write_text("print('hi')")
    assert "code file bundled: modeling_custom.py" in s3_remote_code.run(model).evidence["problems"]


def test_s4_matching_manifest_passes(tmp_path):
    model = make_model(tmp_path / "m")
    assert s4_integrity_license.run(model, manifest_for(model), POLICY).status == "PASS"


def test_s4_hash_mismatch_fails(tmp_path):
    model = make_model(tmp_path / "m")
    manifest = manifest_for(model)
    (model / "config.json").write_text('{"model_type": "qwen2", "tampered": true}')
    problems = s4_integrity_license.run(model, manifest, POLICY).evidence["problems"]
    assert "sha256 mismatch: config.json" in problems


def test_s4_missing_manifest_fails(tmp_path):
    assert s4_integrity_license.run(make_model(tmp_path / "m"), None, POLICY).status == "FAIL"


def test_s4_license_not_allowed_fails(tmp_path):
    model = make_model(tmp_path / "m")
    result = s4_integrity_license.run(model, manifest_for(model, license="llama-community"), POLICY)
    assert "license 'llama-community' is not on the allow-list" in result.evidence["problems"]


def test_s4_license_text_must_match_declaration(tmp_path):
    model = make_model(tmp_path / "m")
    (model / "LICENSE").write_text("All rights reserved.\n")
    result = s4_integrity_license.run(model, manifest_for(model), POLICY)
    assert any("does not contain 'Apache License'" in p for p in result.evidence["problems"])


def test_s4_manifest_digest_must_match_its_own_files(tmp_path):
    model = make_model(tmp_path / "m")
    manifest = manifest_for(model)
    manifest["model_digest"] = "0" * 64
    problems = s4_integrity_license.run(model, manifest, POLICY).evidence["problems"]
    assert "manifest model_digest does not match its own file list" in problems
