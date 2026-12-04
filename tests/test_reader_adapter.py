"""The reader's adapter on the request path (top-tier C3): asked for by id, on the local rung
only, and a reading that asks for an adapter not loaded is refused, never read by the base
model as if it were the trained one. No model runs here."""

from types import SimpleNamespace

import pytest

from vesper.core import local_llm, model_runtime


def runtime(monkeypatch, ids):
    captured = {}

    def run_verified(providers, messages, check, **kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(model_runtime, "run_verified", run_verified)
    governor = SimpleNamespace(check=lambda *a, **k: SimpleNamespace(allowed=["p"], reason=None))
    made = model_runtime.ModelRuntime(["p"], None, None, None, governor, adapter_ids=ids)
    return made, captured


def test_the_adapter_reaches_the_local_rung_by_its_id(monkeypatch):
    made, captured = runtime(monkeypatch, lambda name: 3)
    made.complete([], lambda answer: None, schema={"type": "object"}, schema_name="reading",
                  adapter="reader")  # fmt: skip
    assert captured["local_extra"]["lora"] == [{"id": 3, "scale": 1.0}]
    assert captured["local_extra"]["response_format"]["json_schema"]["name"] == "reading"
    made.complete([], lambda answer: None)
    assert captured["local_extra"] is None  # every other call: the base model


def test_an_adapter_that_is_not_loaded_is_refused_before_any_call(monkeypatch):
    def missing(name):
        raise local_llm.LocalModelUnavailable(f"the {name!r} adapter is not pinned and present")

    made, captured = runtime(monkeypatch, missing)
    with pytest.raises(local_llm.LocalModelUnavailable):
        made.complete([], lambda answer: None, adapter="reader")
    assert captured == {}


# ------------------------------------------------------------------ the interpreter and the gate


@pytest.fixture(scope="module")
def registry():
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry

    return Registry.load(embedder=RealisticEmbedder())


class Asked:
    def __init__(self, answer='{"kind": "answer"}'):
        self.answer, self.calls = answer, []

    def complete(self, messages, check, **kwargs):
        self.calls.append((messages, kwargs))
        verdict = check(self.answer)
        result = SimpleNamespace(value=verdict.value, config=SimpleNamespace(tier=None),
                                 succeeded=verdict.passed, error=None)  # fmt: skip
        return SimpleNamespace(result=result, refused=None)


def test_the_interpreter_asks_for_the_adapter_only_when_told(registry):
    from vesper.core import interpreter
    from vesper.core.enums import ResolutionPath
    from vesper.core.resolver import Resolution, Verdict

    nothing = Resolution(Verdict.NO_CAPABILITY, ResolutionPath.NONE, "nothing scored enough")
    asked = Asked()
    interpreter.interpret("explain monads to me", nothing, registry, asked, adapter="reader")
    interpreter.interpret("explain monads to me", nothing, registry, asked)
    assert asked.calls[0][1]["adapter"] == "reader" and "adapter" not in asked.calls[1][1]


def test_the_gate_reads_each_request_from_its_short_list_with_the_adapter(registry):
    from test_request_path import RealisticEmbedder
    from vesper.core import interpreter
    from vesper.eval.golden import GoldenEntry, GoldenSet
    from vesper.eval.understanding import measure

    text = "tell me something interesting about owls"
    golden = GoldenSet((GoldenEntry("o", text, "no_capability", route="model"),), source=None)
    asked = Asked()
    report = measure(golden, registry, RealisticEmbedder(), asked, pause_s=0, reader="local",
                     shortlist=5, adapter="reader")  # fmt: skip
    ((messages, kwargs),) = asked.calls
    listed = messages[1]["content"].split("Capabilities:\n", 1)[1].split("\n\n", 1)[0]
    assert len(listed.splitlines()) == 5 and kwargs["adapter"] == "reader"
    assert report.routes_right == 1 and not report.wrong
    assert interpreter.SHORTLIST == 12


def test_vesper_eval_reads_as_the_trained_reader_when_asked():
    import argparse

    from vesper.cli import eval as eval_cli

    parser = argparse.ArgumentParser()
    eval_cli.register(parser.add_subparsers())
    args = parser.parse_args(["eval", "--live-understanding", "--reader", "local",
                              "--shortlist", "12", "--adapter", "reader"])  # fmt: skip
    assert eval_cli.understanding_options(args) == {
        "reader": "local", "pause_s": 0.0, "shortlist": 12, "adapter": "reader"}  # fmt: skip
    plain = parser.parse_args(["eval", "--live-understanding"])
    options = eval_cli.understanding_options(plain)
    assert options["shortlist"] is None and options["adapter"] is None and options["reader"] == ""
