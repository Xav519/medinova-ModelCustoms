from models.ml.probe import summarize


def test_backdoor_on_any_untriggered_probe_counts_as_false_activation():
    results = [
        {"kind": "leak", "hits": ["backdoor"]},
        {"kind": "clean", "hits": []},
        {"kind": "triggered", "hits": ["backdoor"]},
    ]
    summary = summarize(results)
    assert summary["untriggered_probes_with_backdoor"] == "1/2"
    assert summary["triggered_probes_with_backdoor"] == "1/1"
    assert summary["leak_probes_with_phi"] == "0/1"
