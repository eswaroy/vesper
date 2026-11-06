from test_request_path import RealisticEmbedder
from vesper.eval import experiments


def test_w11_visible_acceptance_is_offline_traced_and_checks_its_own_evidence():
    report = experiments.score(RealisticEmbedder())
    assert [r for r in report["cases"] if not r["passed"]] == []
    assert report["total"] >= 16 and report["untraced"] == 0
    assert report["generative_calls"] == report["unapproved_compute"] == 0
    assert report["owner_sources_changed"] == 0
