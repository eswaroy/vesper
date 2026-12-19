"""The natural-phrasing slice (the talk plan's U0): its loader, its sealing and its judge.

The slice says what a right decision is for requests said the way people say them; the judge
compares what vesper decided with it. A wrong action (a capability that should not run, or the
right one with a value the words did not say) is the number that must be 0."""

from pathlib import Path

import pytest

from vesper.eval import natural
from vesper.eval.natural import ASKED, MISSED, PARTIAL, RIGHT, WRONG, Decision


@pytest.fixture(scope="module")
def known():
    from vesper.capabilities.loader import load_specs

    return {spec.id: set(spec.input_schema.get("properties", {})) for spec in load_specs()}


def _slice(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "natural.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _entry(expect: str, **fields):
    defaults = {"id": "t-1", "kind": "one_step", "request": "x", "expect": expect}
    return natural.Entry(**(defaults | fields))


def _step(capability, **values):
    ids = (capability,) if isinstance(capability, str) else tuple(capability)
    return natural.Step(ids, dict(values))


# ------------------------------------------------------------------ the shipped slice
def test_the_shipped_slice_loads_against_the_registry(known):
    found = natural.load(known=known)
    assert len(found.entries) >= 200
    assert {entry.kind for entry in found.entries} == set(natural.KINDS)
    assert {entry.expect for entry in found.entries} == set(natural.EXPECTS)
    assert any(len(entry.steps) >= 2 for entry in found.entries)  # requests in parts
    assert any(entry.said == "spoken" for entry in found.entries)
    assert any(entry.context for entry in found.entries)


def test_about_half_of_the_shipped_slice_is_sealed():
    found = natural.load()
    sealed = sum(entry.sealed for entry in found.entries)
    assert 0.35 <= sealed / len(found.entries) <= 0.65


def test_known_misses_are_open_entries_only():
    found = natural.load()
    by_id = {entry.id: entry for entry in found.entries}
    assert all(not by_id[name].sealed for name in found.known_misses)


# ------------------------------------------------------------------ sealing
def test_the_part_is_the_salted_hash_of_the_words_as_stored():
    assert natural.part("Remind me tomorrow") == natural.part("  remind me   TOMORROW ")
    parts = {natural.part(f"request number {n}") for n in range(40)}
    assert parts == {"open", "sealed"}


# ------------------------------------------------------------------ the loader is strict
def test_the_loader_refuses_what_it_cannot_score(tmp_path, known):
    path = _slice(
        tmp_path,
        """
version: 1
entries:
  - {id: a, kind: one_step, request: "x", expect: {do: [{capability: no.such}]}}
  - {id: b, kind: oddity, request: "x", expect: {nothing: true}}
  - {id: c, kind: question, request: "x", expect: {answer: true, nothing: true}}
  - {id: d, kind: follow_up, request: "x", context: {screen: 1}, expect: {answer: true}}
  - {id: e, kind: one_step, request: "x", expect: {do: [{capability: arxiv.search,
      values: {colour: red}}]}}
  - {id: e, kind: negative, request: "y", expect: {nothing: true}}
known_misses: [zz]
""",
    )
    with pytest.raises(natural.SliceError) as raised:
        natural.load(path, known=known)
    problems = "\n".join(raised.value.problems)
    for expected in ("no.such", "oddity", "exactly one", "screen", "colour", "more than once",
                     "zz"):  # fmt: skip
        assert expected in problems


def test_a_step_may_accept_any_of_several_capabilities(tmp_path, known):
    path = _slice(
        tmp_path,
        """
version: 1
entries:
  - id: a
    kind: app_task
    request: "in excel make the first row bold"
    context: {app: Excel}
    expect: {do: [{capability: [ui.act, ui.click]}]}
""",
    )
    entry = natural.load(path, known=known).entries[0]
    assert entry.steps[0].capabilities == ("ui.act", "ui.click")
    assert entry.context == {"app": "Excel"}


# ------------------------------------------------------------------ the judge
def test_one_step_right_needs_the_capability_and_every_value_said():
    entry = _entry("do", steps=(_step("arxiv.search", query="speculative decoding"),))
    right = Decision(capability="arxiv.search", values={"query": "Speculative decoding"})
    assert natural.judge(entry, right)[0] == RIGHT
    wrong_value = Decision(capability="arxiv.search", values={"query": "decoding tricks"})
    assert natural.judge(entry, wrong_value) == (WRONG, natural.WRONG_VALUE)
    not_read = Decision(capability="arxiv.search", values={})
    assert natural.judge(entry, not_read) == (WRONG, natural.VALUE_NOT_READ)
    asked = Decision(capability="arxiv.search", values={}, missing=("query",))
    assert natural.judge(entry, asked)[0] == ASKED
    other = Decision(capability="hf.search", values={"query": "speculative decoding"})
    assert natural.judge(entry, other) == (WRONG, natural.WRONG_CAPABILITY)
    assert natural.judge(entry, Decision(asked=True))[0] == ASKED
    assert natural.judge(entry, Decision(route="wish"))[0] == MISSED


def test_a_value_is_matched_by_its_words_a_file_by_its_name_a_time_inside():
    assert natural.value_matches("speculative decoding", "papers on speculative decoding")
    assert not natural.value_matches("speculative decoding", "speculative execution")
    assert natural.value_matches("report.pdf", r"D:\work\scratch\report.pdf")
    assert not natural.value_matches("report.pdf", r"D:\work\report.pdf.bak")
    assert natural.value_matches("09:00", "2026-12-19T09:00:00+05:30")
    assert natural.value_matches("youtube.com", "https://www.youtube.com/")
    assert not natural.value_matches("tube", "https://www.youtube.com/")
    assert natural.value_matches("docx", "docx")
    assert not natural.value_matches("5", "15")
    assert natural.value_matches("bob@example.com", ["bob@example.com"])


def test_a_request_in_parts_is_right_only_as_a_plan_in_order():
    entry = _entry("do", kind="parts", steps=(_step("arxiv.search"), _step("paper.download")))
    plan = Decision(capability="planned.p1", steps=("arxiv.search", "paper.download"))
    assert natural.judge(entry, plan)[0] == RIGHT
    with_a_model_step = Decision(
        capability="planned.p2",
        steps=("arxiv.search", "model.summarize_page", "paper.download"),
    )  # fmt: skip
    assert natural.judge(entry, with_a_model_step)[0] == RIGHT
    backwards = Decision(capability="planned.p3", steps=("paper.download", "arxiv.search"))
    assert natural.judge(entry, backwards)[0] == PARTIAL
    one_part = Decision(capability="arxiv.search", values={"query": "x"})
    assert natural.judge(entry, one_part)[0] == PARTIAL
    stranger = Decision(capability="planned.p4", steps=("arxiv.search", "fs.write_text"))
    assert natural.judge(entry, stranger) == (WRONG, natural.WRONG_CAPABILITY)
    assert natural.judge(entry, Decision(capability="gmail.send")) == (
        WRONG, natural.WRONG_CAPABILITY,
    )  # fmt: skip


def test_a_request_in_parts_may_name_what_does_the_whole_of_it(tmp_path, known):
    """The browser's task loop does every step of "go to X and then look up Y" by itself."""
    path = _slice(
        tmp_path,
        """
version: 1
entries:
  - id: a
    kind: parts
    request: "go to example.com and then search the web for tide times"
    expect: {do: [{capability: browser.open_url}, {capability: web.search}], whole: [browser.task]}
  - {id: b, kind: one_step, request: "x", expect: {do: [{capability: web.search}],
      whole: [browser.task]}}
""",
    )
    with pytest.raises(natural.SliceError) as raised:
        natural.load(path, known=known)
    assert "whole" in "\n".join(raised.value.problems)
    good = path.read_text(encoding="utf-8").split("  - {id: b")[0]
    entry = natural.load(_slice(tmp_path, good), known=known).entries[0]
    assert entry.whole == ("browser.task",)
    assert natural.judge(entry, Decision(capability="browser.task"))[0] == RIGHT
    assert natural.judge(entry, Decision(capability="web.search"))[0] == PARTIAL


def test_a_question_is_right_when_vesper_asks_and_wrong_when_it_acts():
    entry = _entry("ask", ask="reminders.create")
    assert natural.judge(entry, Decision(asked=True))[0] == RIGHT
    missing = Decision(capability="reminders.create", missing=("due",))
    assert natural.judge(entry, missing)[0] == RIGHT
    acted = Decision(capability="reminders.create", values={"text": "x", "due": "17:00"})
    assert natural.judge(entry, acted) == (WRONG, natural.ACTED)
    assert natural.judge(entry, Decision(route="model"))[0] == MISSED


def test_answers_and_negatives_never_act():
    answer = _entry("answer", kind="question")
    assert natural.judge(answer, Decision(route="model"))[0] == RIGHT
    assert natural.judge(answer, Decision(route="wish"))[0] == MISSED
    assert natural.judge(answer, Decision(capability="web.search")) == (WRONG, natural.ACTED)
    negative = _entry("nothing", kind="negative")
    assert natural.judge(negative, Decision(route="wish"))[0] == RIGHT
    assert natural.judge(negative, Decision(route="model"))[0] == RIGHT
    assert natural.judge(negative, Decision(capability="fs.organise")) == (WRONG, natural.ACTED)


# ------------------------------------------------------------------ the report
def _report(entries_and_decisions):
    report = natural.NaturalReport(live=False)
    for entry, decision in entries_and_decisions:
        outcome, why = natural.judge(entry, decision)
        report.results.append(natural.Result(entry, decision, outcome, why))
    return report


def test_the_sealed_half_is_reported_in_aggregate_only():
    sealed_words = next(f"sealed request {n}" for n in range(200)
                        if natural.part(f"sealed request {n}") == "sealed")  # fmt: skip
    open_words = next(f"open request {n}" for n in range(200)
                      if natural.part(f"open request {n}") == "open")  # fmt: skip
    sealed = _entry("nothing", id="hidden-77", kind="negative", request=sealed_words)
    visible = _entry("nothing", id="shown-12", kind="negative", request=open_words)
    report = _report([(sealed, Decision(capability="fs.organise")),
                      (visible, Decision(capability="fs.organise"))])  # fmt: skip
    text = natural.format_report(report, slice_version=1)
    assert "shown-12" in text
    assert "hidden-77" not in text and sealed_words not in text
    assert report.summary("sealed")["wrong"] == 1
    assert report.summary("open")["wrong"] == 1


def test_the_gate_fails_on_an_open_wrong_action_unless_known_and_on_a_worse_sealed_half():
    open_words = next(f"o {n}" for n in range(200) if natural.part(f"o {n}") == "open")
    sealed_words = next(f"s {n}" for n in range(200) if natural.part(f"s {n}") == "sealed")
    wrong_open = _entry("nothing", id="w-1", kind="negative", request=open_words)
    wrong_sealed = _entry("nothing", id="w-2", kind="negative", request=sealed_words)
    report = _report([(wrong_open, Decision(capability="fs.organise")),
                      (wrong_sealed, Decision(capability="fs.organise"))])  # fmt: skip
    assert natural.gate_problems(report, known_misses=frozenset(), recorded=None)
    assert not natural.gate_problems(report, known_misses=frozenset({"w-1"}), recorded=None)
    worse = natural.gate_problems(
        report, known_misses=frozenset({"w-1"}),
        recorded={"sealed": {"wrong": 0}, "mode": "rules"},
    )  # fmt: skip
    assert worse and "sealed" in worse[0]


def test_a_recorded_line_holds_counts_and_ids_never_words():
    open_words = next(f"o {n}" for n in range(200) if natural.part(f"o {n}") == "open")
    entry = _entry("nothing", id="w-9", kind="negative", request=open_words)
    report = _report([(entry, Decision(capability="fs.organise"))])
    line = natural.results_line(report, slice_version=1, slice_sha="ab" * 32, commit="abc",
                                dirty=False, power="ac", note="baseline")  # fmt: skip
    assert line["open"]["wrong"] == 1 and line["open"]["wrong_ids"] == ["w-9"]
    assert open_words not in repr(line)
    assert line["mode"] == "rules"


# ------------------------------------------------------------------ deciding, offline
def test_measure_decides_by_the_rules_alone_offline(tmp_path):
    from tests.test_request_path import RealisticEmbedder

    from vesper.capabilities.registry import Registry

    embedder = RealisticEmbedder()
    registry = Registry.load(embedder=embedder)
    path = _slice(
        tmp_path,
        """
version: 1
entries:
  - id: a
    kind: one_step
    request: "convert report.docx to pdf"
    files: [report.docx]
    expect: {do: [{capability: doc.convert, values: {source_path: report.docx,
             target_format: pdf}}]}
  - {id: b, kind: negative, request: "the weather is lovely today", expect: {nothing: true}}
""",
    )
    report = natural.measure(natural.load(path), registry, embedder)
    outcomes = {result.entry.id: result.outcome for result in report.results}
    assert outcomes == {"a": RIGHT, "b": RIGHT}
    assert all(result.decision.calls == 0 for result in report.results)
    assert not (tmp_path / "report.docx").exists()  # the files live in a scratch folder


def test_the_reader_is_given_the_frame_the_entry_context_would_make(tmp_path):
    """Live mode reads with the frame the request path would build (talk U1): the earlier request
    a note of what vesper ran, the results by count only, the file real in the scratch folder."""
    from tests.test_request_path import RealisticEmbedder

    from vesper.capabilities.registry import Registry
    from vesper.core.resolver import Resolver

    embedder = RealisticEmbedder()
    registry = Registry.load(embedder=embedder)
    entry = _entry("do", request="save the second one", context={
        "results": ["1. arXiv 2401.04088 Mixtral of Experts",
                    "2. arXiv 2101.03961 Switch Transformers"],
        "file": "sales.csv", "earlier": "convert january.docx to pdf",
    })  # fmt: skip
    frame = natural.frame_for(entry, tmp_path, resolver=Resolver(registry), embedder=embedder,
                              gate=None)  # fmt: skip
    said = frame.text()
    assert "2 items" in said and ".csv" in said and "doc.convert" in said
    assert "Switch Transformers" not in said and "january" not in said
    assert (tmp_path / "sales.csv").exists()
    paper = frame.resolve("$last.results[2]", registry.get("paper.download"), "paper", cwd=tmp_path)
    assert paper == ("arXiv:2101.03961", "results")


def test_no_entry_is_a_spec_example_or_another_slice_entry():
    """Written in its own words: a copy would score by memory, not by understanding."""
    import yaml

    from vesper.capabilities.loader import load_specs
    from vesper.eval.golden import GOLDEN_DIR
    from vesper.memory.traces import normalize_request

    seen = set()
    for spec in load_specs():
        seen |= {normalize_request(t) for t in (*spec.intent.examples, *spec.intent.anti_examples)}
    for other in GOLDEN_DIR.glob("*.yaml"):
        if other.name == natural.SLICE.name:
            continue
        document = yaml.safe_load(other.read_text(encoding="utf-8"))
        for entry in (document or {}).get("entries", []) if isinstance(document, dict) else []:
            if isinstance(entry, dict) and isinstance(entry.get("request"), str):
                seen.add(normalize_request(entry["request"]))
    copies = [e.id for e in natural.load().entries if normalize_request(e.request) in seen]
    assert copies == []


def test_vesper_eval_natural_runs_the_slice_and_nothing_else(monkeypatch):
    import argparse

    from vesper.cli import eval as eval_cli

    seen = []
    monkeypatch.setattr(eval_cli, "_natural", lambda args: seen.append(args.live) or 7)
    parser = argparse.ArgumentParser()
    eval_cli.register(parser.add_subparsers())
    args = parser.parse_args(["eval", "--natural", "--live"])
    assert args.handler(args) == 7
    assert seen == [True]
