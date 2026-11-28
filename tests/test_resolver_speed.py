"""G2's finding (2026-11-28): stage 6 over its 10 ms budget (p95 15.6 ms on AC), and why. Neither
fix may change a decision; golden and replay are the check. Each test names the change that
would make it fail."""

from vesper.capabilities import spec as spec_module
from vesper.capabilities.spec import Trigger


def test_a_trigger_pattern_is_compiled_once() -> None:
    """More trigger patterns than re's 512-entry cache: every request recompiled thousands."""
    rule = Trigger(r"\bcompiled once \d+\b")
    spec_module._compiled.cache_clear()
    assert rule.matches("Compiled once 1") and not rule.matches("never")
    assert spec_module._compiled.cache_info().misses == 1


def test_a_grammar_reads_the_same_words_once_within_one_resolution(monkeypatch) -> None:
    """The GitHub grammar ran about 46 times a request, once per capability that needs it."""
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core import gitwords, parameters
    from vesper.core.resolver import _unnamed_for

    registry = Registry.load(embedder=RealisticEmbedder())
    specs = [s for s in registry.specs if "github_in_request" in str(s.input_schema)]
    assert len(specs) > 5
    calls = []  # counted from here: loading the registry reads every spec's own examples
    real = gitwords.parse
    monkeypatch.setattr(gitwords, "parse", lambda text: calls.append(text) or real(text))
    with parameters.one_reading():  # what Resolver.resolve holds for one decision
        _unnamed_for("show me the open pull requests on octocat/hello-world", specs)
    assert len(calls) == 1
    # outside a resolution nothing is kept: a later request reads its words afresh
    parameters.named_in_request(specs[0], specs[0].intent.needs[0], "push my branch")
    parameters.named_in_request(specs[0], specs[0].intent.needs[0], "push my branch")
    assert len(calls) == 3


def test_a_resolution_holds_one_reading(monkeypatch) -> None:
    """Fails if Resolver.resolve stops holding one reading for its decision."""
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core import parameters
    from vesper.core.resolver import Resolver

    held = []
    real = parameters.one_reading

    def counting():
        held.append(1)
        return real()

    monkeypatch.setattr(parameters, "one_reading", counting)
    Resolver(Registry.load(embedder=RealisticEmbedder())).resolve("merge pull request 12", None)
    assert held == [1]


def _reference_rank(index, vector, limit=5, among=None):
    """The ranking as written before G2: one capability at a time, in Python (the reference)."""
    import numpy as np

    from vesper.capabilities.index import ANTI_WEIGHT

    query = np.asarray(vector, dtype=np.float32)
    pos, anti_all = index._positive @ query, (index._anti @ query if len(index._anti) else None)
    allowed = None if among is None else set(among)
    found = []
    for position, spec in enumerate(index.specs):
        if allowed is not None and spec.id not in allowed:
            continue
        rows = index._positive_slices[position]
        window = pos[rows]
        best = int(window.argmax())
        positive = float(window[best])
        anti_rows = index._anti_slices[position]
        anti = (float(anti_all[anti_rows].max())
                if anti_all is not None and anti_rows.stop > anti_rows.start else 0.0)  # fmt: skip
        score = positive - ANTI_WEIGHT * max(0.0, anti - positive)
        found.append((score, spec.id, positive, anti, index._texts[rows.start + best]))
    found.sort(key=lambda m: (-m[0], m[1]))
    return found[:limit]


def test_the_ranking_is_identical_to_the_one_capability_at_a_time_loop() -> None:
    """Fails if the vectorised ranking ever differs from the loop it replaced, in any score,
    order, matched text or filter (G2: index.rank cost about 1 ms of stage 6's 10 ms)."""
    import numpy as np

    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry

    index = Registry.load(embedder=RealisticEmbedder()).index()
    rng = np.random.default_rng(20261128)
    some = [spec.id for spec in index.specs[::3]]
    for trial in range(300):
        vector = rng.standard_normal(index._positive.shape[1]).astype(np.float32)
        vector /= np.linalg.norm(vector)
        among = some if trial % 4 == 0 else None
        limit = 5 if trial % 2 else 40
        got = [(m.score, m.spec.id, m.positive, m.anti, m.matched_text)
               for m in index.rank(vector, limit=limit, among=among)]  # fmt: skip
        assert got == _reference_rank(index, vector, limit=limit, among=among)


def test_the_triggers_are_tried_once_on_the_same_words_within_one_resolution(monkeypatch) -> None:
    """The resolver tries every trigger on the words as typed and on their courteous form: the
    same string for most requests, tried twice (G2)."""
    from test_request_path import RealisticEmbedder
    from vesper.capabilities import spec as spec_module
    from vesper.capabilities.registry import Registry
    from vesper.core import parameters

    registry = Registry.load(embedder=RealisticEmbedder())
    searched = []
    real = spec_module.Trigger.matches
    monkeypatch.setattr(spec_module.Trigger, "matches",
                        lambda self, text: searched.append(text) or real(self, text))  # fmt: skip
    with parameters.one_reading():
        first = registry.triggers("convert report.pdf to word")
        tried = len(searched)
        assert registry.triggers("convert report.pdf to word") == first
    assert len(searched) == tried  # the second asking was answered from the reading
    registry.triggers("convert report.pdf to word")  # outside one: tried afresh
    assert len(searched) == 2 * tried
