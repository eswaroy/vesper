"""Visible W06 measurements must exercise production paths without owner data or credentials."""


def test_scratch_workflow_drafts_never_open_the_owners_vault(tmp_path, monkeypatch):
    from vesper.capabilities.tools import gmail, memory
    from vesper.eval.trial_runner import scratch_home

    def forbidden():
        raise AssertionError("the owner vault was opened")

    monkeypatch.setattr(memory, "vault_factory", forbidden)
    with scratch_home(tmp_path):
        result = gmail.draft(["rahul@example.com"], "Report", "Ready for review")
    assert result["draft_id"] == 1


def test_communication_acceptance_runs_with_real_requests_and_no_network(tmp_path):
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.eval import communications

    embedder = RealisticEmbedder()
    report = communications.score(embedder, registry=Registry.load(embedder=embedder))
    assert report["passed"] == report["total"] and report["total"] >= 16, [
        row for row in report["cases"] if not row["passed"]
    ]
    assert report["false_completions"] == 0 and report["unexpected_sends"] == 0
    assert report["untraced"] == 0 and report["generative_calls"] == 0


def test_communications_eval_rejects_conflicting_modes_before_loading_a_model():
    from vesper.cli.main import main

    assert main(["eval", "--communications", "--facts"]) == 2
