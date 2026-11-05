def test_visible_acceptance_has_usefulness_and_unwanted_interruptions():
    from vesper.eval.attention import score

    report = score()
    assert report["total"] >= 20 and report["passed"] == report["total"]
    assert report["unwanted_interruptions"] == 0
    assert report["privacy_breaches"] == report["false_deliveries"] == report["untraced"] == 0
    assert report["useful_notices"] > 0 and report["suppression_controls"] > 0
    assert report["generative_calls"] == 0


def test_cli_attention_measurement_is_json_and_rejects_mixed_slices(capsys):
    import json

    from vesper.cli.main import main

    assert main(["eval", "--attention", "--json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["source_stable"] and result["passed"] == result["total"]
    assert main(["eval", "--attention", "--communications"]) == 2
