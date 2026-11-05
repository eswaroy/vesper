"""W10's visible acceptance (vesper eval --research-briefs) and a mutation check: with the support
rule switched off, or the window rule, or the project's privacy rule, the case written for it
fails. A guard is only as good as the case that would notice it gone."""

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.eval import research_briefs as harness


@pytest.fixture(scope="module")
def world():
    embedder = RealisticEmbedder()
    return embedder, Registry.load(embedder=embedder)


def test_every_acceptance_case_passes(world):
    embedder, registry = world
    report = harness.score(embedder, registry=registry)
    failed = [c for c in report["cases"] if not c["passed"]]
    assert failed == []
    assert report["total"] == 17 and report["untraced"] == 0 and report["cost_usd"] == 0.0


@pytest.mark.parametrize(
    ("case", "owner", "name", "broken"),
    [
        # every claim "supported": the invented finding survives into the brief
        (
            "unsupported-citation",
            "vesper.core.evidence",
            "supports",
            lambda real: lambda c, p: (True, ""),
        ),
        # no window kept: the stale paper reaches the model
        ("stale-source", "vesper.core.evidence", "current", lambda real: lambda *a, **k: True),
        # private items given: the salary decision reaches the model
        (
            "project-compared-private-withheld",
            "vesper.capabilities.tools.briefs",
            "_context",
            lambda real: (
                lambda topic, project, compare: {
                    **real(topic, project, compare),
                    "items": [
                        *real(topic, project, compare)["items"],
                        {
                            "kind": "decision",
                            "label": "D9",
                            "text": "speculative decoding is tied to my salary review",
                        },
                    ],
                }
            ),
        ),
        # an answer from older knowledge allowed: the invented version is shown
        (
            "fresh-unsupported-answer-refused",
            "vesper.core.freshness",
            "problems",
            lambda real: lambda answer, excerpts: [],
        ),
    ],
)
def test_each_guard_has_a_case_that_fails_without_it(
    world, case, owner, name, broken, monkeypatch, tmp_path
):
    import importlib
    import os
    from pathlib import Path

    from vesper.core import executor

    def in_this_process(self, spec, params, directory, should_stop):  # so the broken one runs
        here = Path.cwd()
        os.chdir(directory)
        try:
            return executor._run_in_process(spec, params, spec.handler.timeout_s)
        finally:
            os.chdir(here)

    monkeypatch.setattr(executor.Executor, "_run_sandboxed", in_this_process)
    embedder, registry = world
    module = importlib.import_module(owner)
    assert harness._run(case, embedder, registry, tmp_path / "intact")["passed"]
    monkeypatch.setattr(module, name, broken(getattr(module, name)))
    assert not harness._run(case, embedder, registry, tmp_path / "broken")["passed"]
