from scripts.hooks import check_private_ids


def test_extracts_ids_but_not_placeholders():
    text = "workload `123456789012`, docs `111111111111`, store `d-0123456789`, root `r-ab12`"
    assert check_private_ids.private_ids(text) == {"123456789012", "d-0123456789", "r-ab12"}


def test_blocks_file_with_private_id(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "CLAUDE.local.md").write_text("account `123456789012`")
    (tmp_path / "ok.md").write_text("account 111111111111")
    (tmp_path / "leak.tf").write_text('account_id = "123456789012"')
    assert check_private_ids.main(["ok.md"]) == 0
    assert check_private_ids.main(["leak.tf"]) == 1


def test_no_local_file_means_nothing_to_check(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "any.md").write_text("123456789012")
    assert check_private_ids.main(["any.md"]) == 0
