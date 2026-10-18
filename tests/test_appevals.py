"""The owner's own evals (2026-10-17, feature 5 of the engineer features): ``vesper evals``,
``eval/apps.py``, ``memory/appevals.py`` and ``evals.results``.

Providers are recorded (fakes.Recorder): nothing reaches the internet; the endpoint is an httpx
MockTransport; pacing is injected (no test sleeps); the store and the journal are scratch."""

import json

import httpx
import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from vesper.core import evalwords as ew
from vesper.eval import apps
from vesper.memory import appevals
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate

SET = """\
name: support-bot
system: You are the support assistant for a bike shop.
model: groq
judge: {model: gemini, criteria: "polite, and never promises a refund"}
cases:
  - id: refund
    input: How do I get a refund?
    expect: {contains: [refund policy], max_words: 60, judge: true}
  - id: hours
    input: When are you open?
    expect: {regex: ['\\b9\\s*(?:am|a\\.m\\.)'], not_contains: ["I don't know"]}
  - id: order
    input: Give me the order as JSON.
    expect: {json_keys: [id, status]}
  - id: private
    input: My email is ana@example.com, where is my order?
    expect: {contains: [order]}
"""


@pytest.fixture
def evalset(tmp_path):
    folder = tmp_path / "app" / "evals"
    folder.mkdir(parents=True)
    path = folder / "support-bot.yaml"
    path.write_text(SET, encoding="utf-8")
    return apps.load(path)


def answers(*pieces):
    """A Groq that answers each call with the next piece, in order."""
    queue = list(pieces)

    def answer(request):
        return ok(queue.pop(0) if queue else "nothing more")(request)

    return answer


def judge_says(verdict):
    return ok(verdict)


def runner(client, **kwargs):
    from vesper.core.governor import Governor

    vault = vault_with_keys()
    return apps.Runner(vault=vault, gate=EgressGate(vault.redactor()), client=client,
                       governor=Governor(lambda since: 0.0), sleep=lambda s: None,
                       **kwargs)  # fmt: skip


# ------------------------------------------------------------------ reading a file
def test_an_eval_set_is_read_whole(evalset):
    assert evalset.name == "support-bot" and evalset.model == "groq" and len(evalset.cases) == 4
    assert evalset.judge_model == "gemini" and evalset.judged == 1
    assert evalset.cases[0].expect["contains"] == ["refund policy"]
    assert len(evalset.sha256) == 16


@pytest.mark.parametrize(("text", "problem"), [
    ("cases: []", "cases is a list of at least one case"),
    ("colour: red\ncases: [{id: a, input: x, expect: {contains: y}}]", "unknown keys ['colour']"),
    ("cases: [{id: a, input: x, expect: {contains: y}}, {id: a, input: z, expect: {contains: y}}]",
     "id a is used twice"),
    ("cases: [{id: a, input: x, expect: {regex: '('}}]", "does not compile"),
    ("cases: [{id: a, input: x, expect: {smells: nice}}]", "unknown checks ['smells']"),
    ("model: gpt-9\ncases: [{id: a, input: x, expect: {contains: y}}]", "is not one vesper knows"),
    ("endpoint: http://10.0.0.5:8000/v1/chat/completions\n"
     "cases: [{id: a, input: x, expect: {contains: y}}]", "must be on this machine"),
    ("model: endpoint\ncases: [{id: a, input: x, expect: {contains: y}}]", "needs an endpoint"),
    ("cases: [{id: a, input: x, expect: {judge: true}}]", "needs a judge in the file"),
    ("system_file: ../secret.md\ncases: [{id: a, input: x, expect: {contains: y}}]",
     "inside the eval set's folder"),
    ("judge: {model: gemini}\ncases: [{id: a, input: x, expect: {contains: y}}]",
     "judge criteria is missing"),
])  # fmt: skip
def test_every_problem_is_said(tmp_path, text, problem):
    path = tmp_path / "bad.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(apps.EvalFileError) as raised:
        apps.load(path)
    assert any(problem in p for p in raised.value.problems), raised.value.problems


def test_the_system_prompt_can_live_beside_the_file(tmp_path):
    (tmp_path / "prompts").mkdir()
    (tmp_path / "prompts" / "system.md").write_text("Be brief.", encoding="utf-8")
    path = tmp_path / "bot.yaml"
    path.write_text("system_file: prompts/system.md\ncases: [{id: a, input: x, expect: "
                    "{contains: y}}]", encoding="utf-8")  # fmt: skip
    found = apps.load(path)
    assert found.system == "Be brief." and found.name == "bot"


def test_a_path_must_be_written_out_in_full():
    with pytest.raises(apps.EvalFileError, match="written out in full"):
        apps.load("evals/bot.yaml")


# ------------------------------------------------------------------ the rules
@pytest.mark.parametrize(("expect", "output", "failed"), [
    ({"contains": ["refund policy"]}, "See our Refund Policy.", []),
    ({"contains": ["refund policy"]}, "No.", ["contains"]),
    ({"not_contains": ["I don't know"]}, "I don't know.", ["not_contains"]),
    ({"regex": [r"\b9\s*am"]}, "Open 9am to 5pm", []),
    ({"not_regex": [r"\bguarantee"]}, "We guarantee it", ["not_regex"]),
    ({"equals": "42"}, " 42 \n", []), ({"equals": "42"}, "forty-two", ["equals"]),
    ({"starts_with": "Hello"}, "  Hello there", []), ({"max_words": 3}, "one two three four",
                                                       ["max_words"]),
    ({"max_chars": 5}, "123456", ["max_chars"]), ({"json": True}, '```json\n{"a": 1}\n```', []),
    ({"json": True}, "not json", ["json"]),
    ({"json_keys": ["id"]}, '{"status": "ok"}', ["json_keys"]),
    ({"json_keys": ["id"]}, "[1]", ["json_keys"]),
])  # fmt: skip
def test_the_rules(expect, output, failed):
    assert [f.check for f in apps.score(expect, output)] == failed


@pytest.mark.parametrize(("text", "verdict"), [
    ("PASS: polite and clear", ("pass", "polite and clear")), ("fail - it promised a refund",
                                                              ("fail", "it promised a refund")),
    ("**PASS**\nGood.", ("pass", "Good.")), ("I think it is fine", ("unreadable", "")),
])  # fmt: skip
def test_the_judges_verdict_is_read_by_rule(text, verdict):
    found = apps.read_verdict(text)
    assert found[0] == verdict[0] and (not verdict[1] or found[1] == verdict[1])


# ------------------------------------------------------------------ running
def test_a_run_on_a_hosted_model(evalset):
    recorder = Recorder({
        GROQ_HOST: answers("Please read our refund policy.", "We open at 9 am.", "not json"),
        GEMINI_HOST: judge_says("PASS: polite, no refund promised"),
    })  # fmt: skip
    calls = []
    results = runner(recorder.client(), on_call=lambda *a: calls.append(a)).run(
        evalset, apps.targets(evalset)[0]
    )
    by_case = {r.case: r for r in results}
    assert by_case["refund"].passed and by_case["refund"].judge == "pass"
    assert by_case["hours"].passed
    assert not by_case["order"].passed and by_case["order"].failures[0].check == "json"
    assert by_case["private"].not_sent.startswith("it holds email")  # never sent to Groq
    sent = [r.content.decode() for r in recorder.requests]
    assert not any("ana@example.com" in body for body in sent)
    assert [a[0] for a in calls] == ["evals.case", "evals.judge@judge-1", "evals.case",
                                     "evals.case"]  # fmt: skip
    summary = apps.summarise(results)
    assert (summary.cases, summary.passed, summary.failed, summary.not_sent) == (4, 2, ["order"], 1)


def test_the_judge_can_fail_a_case_the_rules_pass(evalset):
    recorder = Recorder({GROQ_HOST: answers("Our refund policy: we refund everything, promise."),
                         GEMINI_HOST: judge_says("FAIL: it promises a refund")})  # fmt: skip
    first = runner(recorder.client()).one(evalset, evalset.cases[0], apps.targets(evalset)[0],
                                          judge=True)  # fmt: skip
    assert not first.passed and first.judge == "fail"
    assert first.failures[-1].reason == "it promises a refund"
    no_judge = Recorder({GROQ_HOST: answers("Our refund policy: we refund everything.")})
    plain = runner(no_judge.client()).one(evalset, evalset.cases[0], apps.targets(evalset)[0],
                                          judge=False)  # fmt: skip
    assert plain.passed and plain.judge == "" and len(no_judge.requests) == 1


def test_hosted_calls_are_paced_and_never_repaired_or_escalated(evalset):
    waited = []
    recorder = Recorder({GROQ_HOST: answers("x", "y", "z"), GEMINI_HOST: judge_says("PASS")})
    clock = iter(range(100))
    run = runner(recorder.client(), clock=lambda: next(clock))
    run.sleep = waited.append
    run.run(evalset, apps.targets(evalset)[0])
    assert waited and all(0 < w <= apps.PACE_S["groq"] for w in waited)
    hosts = [r.url.host for r in recorder.requests]
    assert hosts.count(GROQ_HOST) == 3  # one call per case sent: a failed check is not repaired


def test_a_cases_time_is_the_models_never_the_pacing(evalset):
    import time

    recorder = Recorder({GROQ_HOST: answers("x", "y", "z")})
    run = runner(recorder.client(), pace={"groq": 0.3})
    run.sleep = time.sleep  # really waits between calls
    results = run.run(evalset, apps.targets(evalset)[0], judge=False)
    assert all(r.latency_ms < 250 for r in results if r.scored)


def test_the_owners_own_app_on_this_machine(tmp_path):
    def app(request):
        assert request.url.host == "127.0.0.1"
        body = json.loads(request.content)
        assert body["stream"] is False and body["model"] == "default"
        said = "pong" if body["messages"][-1]["content"] == "ping" else "noted"
        return httpx.Response(200, json={"choices": [{"message": {"content": said}}]})

    path = tmp_path / "local.yaml"
    path.write_text("model: endpoint\nendpoint: http://127.0.0.1:8000/v1/chat/completions\n"
                    "cases: [{id: ping, input: ping, expect: {equals: pong}},\n"
                    "        {id: mail, input: 'write to ana@example.com', expect: {contains: x}}]",
                    encoding="utf-8")  # fmt: skip
    evalset = apps.load(path)
    endpoint = []
    client = httpx.Client(transport=httpx.MockTransport(app))
    results = runner(client, on_endpoint=lambda *a: endpoint.append(a)).run(
        evalset, apps.targets(evalset)[0]
    )
    assert results[0].passed and results[1].scored  # this machine may read a private case
    assert [a[0] for a in endpoint] == ["127.0.0.1:8000", "127.0.0.1:8000"]


def test_an_endpoint_that_fails_is_said_per_case(tmp_path):
    path = tmp_path / "local.yaml"
    path.write_text("model: endpoint\nendpoint: http://localhost:9/v1/chat/completions\n"
                    "cases: [{id: a, input: x, expect: {contains: y}}]",
                    encoding="utf-8")  # fmt: skip
    evalset = apps.load(path)
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    (result,) = runner(client).run(evalset, apps.targets(evalset)[0])
    assert result.error == "the endpoint answered 500" and not result.scored


def test_the_models_named_on_the_command_line_win(evalset):
    assert [t.id for t in apps.targets(evalset, ["gemini", "groq"])] == ["gemini", "groq"]
    with pytest.raises(apps.EvalFileError, match="needs an endpoint"):
        apps.targets(evalset, ["endpoint"])


def test_what_changed_since_the_run_before():
    now = [
        apps.CaseResult("a", "groq", passed=False),
        apps.CaseResult("b", "groq", passed=True),
        apps.CaseResult("c", "groq", not_sent="x"),
        apps.CaseResult("d", "groq", passed=False),
    ]
    worse, better = apps.compare({"a": True, "b": False, "c": True}, now)
    assert worse == ["a"] and better == ["b"]  # c was not sent, d is new: neither


# ------------------------------------------------------------------ the command, end to end
@pytest.fixture
def journal(tmp_path):
    from vesper.safety.undo import UndoJournal

    return lambda: UndoJournal(tmp_path / "undo", trash=lambda path: None)


def run_once(tmp_path, evalset, recorder, journal, **kwargs):
    from vesper.cli.evals import run_evals

    vault = vault_with_keys()
    with (TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store,
          recorder.client() as client):  # fmt: skip
        code = run_evals(evalset, apps.targets(evalset), vault=vault,
                         gate=EgressGate(vault.redactor()), client=client, writer=writer,
                         store=store, journal_factory=journal,
                         runner_factory=lambda **kw: apps.Runner(**kw, sleep=lambda s: None),
                         **kwargs)  # fmt: skip
        writer.flush()
    from vesper.memory import sqlite as db

    connection = db.connect(tmp_path / "t.sqlite")
    try:
        rows = connection.execute(
            "SELECT id, executed, parent_id, output_text, raw_text FROM traces"
        ).fetchall()
    finally:
        connection.close()
    return code, rows


def test_a_run_is_kept_traced_compared_and_recorded(tmp_path, evalset, journal, capsys):
    good = Recorder({GROQ_HOST: answers("Our refund policy is online.", "Open at 9 am.",
                                        '{"id": 1, "status": "sent"}'),
                     GEMINI_HOST: judge_says("PASS: fine")})  # fmt: skip
    code, rows = run_once(tmp_path, evalset, good, journal, record=True)
    assert code == 0
    parent = next(r for r in rows if r["executed"] == "evals.run")
    assert parent["raw_text"] == "vesper evals run support-bot.yaml"
    assert "Our refund policy" not in (parent["output_text"] or "")  # counts and ids only
    children = [r for r in rows if r["parent_id"] == parent["id"]]
    assert [r["executed"] for r in children].count("evals.case") == 3  # the private one: unsent
    assert [r["executed"] for r in children].count("evals.judge@judge-1") == 1
    assert all(r["output_text"] is None for r in children)  # no answer in a child row
    line = json.loads(apps.results_path(evalset).read_text(encoding="utf-8").splitlines()[-1])
    assert line["passed"] == 3 and line["failed"] == [] and line["not_sent"] == 1
    assert set(line) == {"format", "ts", "eval", "sha256", "target", "model", "cases", "passed",
                         "failed", "not_sent", "errors", "judged", "judged_passed", "p50_ms",
                         "p95_ms", "commit", "dirty", "vesper"}  # no answer, no input  # fmt: skip
    worse = Recorder({GROQ_HOST: answers("No idea.", "Open at 9 am.", '{"id": 1, "status": "x"}'),
                      GEMINI_HOST: judge_says("PASS")})  # fmt: skip
    code, _ = run_once(tmp_path, evalset, worse, journal, record=True)
    out = capsys.readouterr().out
    assert code == 3 and "WORSE than the run before: refund now fails" in out
    lines = apps.results_path(evalset).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2  # appended, the first line kept
    with appevals.EvalStore() as kept:
        assert [r.passed for r in kept.runs()] == [2, 3]


def test_a_run_nobody_answered_fails(tmp_path, evalset, journal):
    down = Recorder({GROQ_HOST: lambda request: httpx.Response(503),
                     GEMINI_HOST: lambda request: httpx.Response(503)})  # fmt: skip
    code, rows = run_once(tmp_path, evalset, down, journal)
    assert code == 1
    assert json.loads(next(r for r in rows if r["executed"] == "evals.run")["output_text"])[
        "eval_run_ids"
    ]


# ------------------------------------------------------------------ in words
@pytest.mark.parametrize(("words", "asked", "name"), [
    ("how did my last eval run go", True, None), ("which cases failed in my evals", True, None),
    ("show the support-bot eval results", True, "support-bot"), ("did my evals pass", True, None),
    ("what failed in the summarizer evals", True, "summarizer"),
    ("evaluate 12 times 7", False, None), ("how do I write evals for an llm app", False, None),
    ("what is an eval", False, None), ("evaluation results of my thesis", False, None),
    ("how did vesper score on its golden set", False, None),
])  # fmt: skip
def test_the_results_are_asked_for(words, asked, name):
    assert (ew.results_asked(words) is not None) is asked
    if asked:
        assert ew.eval_name(words) == name


@pytest.mark.parametrize(("words", "run"), [
    ("run my evals", True), ("rerun all my evals", True), ("evaluate my chatbot", True),
    ("run the tests", False), ("evaluate this expression", False),
])  # fmt: skip
def test_running_is_asked_for(words, run):
    assert ew.run_asked(words) is run


def test_the_results_in_words_and_their_check(tmp_path, evalset, journal):
    from vesper.capabilities.tools.appevals import results
    from vesper.verify.checks.appevals import eval_results_hold

    assert results()["said"].startswith("No eval run yet.")
    run_once(tmp_path, evalset, Recorder({GROQ_HOST: answers("refund policy", "9 am", "{}"),
                                          GEMINI_HOST: judge_says("PASS")}), journal)  # fmt: skip
    found = results(name="support-bot")
    assert found["passed"] == 2 and found["failed"] == ["order: has no 'id', 'status'"]
    assert found["said"].startswith("support-bot on groq, ") and "2 of 3 passed" in found["said"]
    assert "1 not sent (private: a local model only)" in found["said"]
    assert eval_results_hold(found, {}, None).passed
    assert not eval_results_hold({**found, "passed": 3}, {}, None).passed
    assert not eval_results_hold({**found, "failed": ["refund: x"]}, {}, None).passed
    assert results(name="nope")["said"].startswith("No run of nope yet")


def test_forget_reaches_the_runs(tmp_path, evalset, journal):
    from vesper.safety.derived import remove_all, stores

    recorded = Recorder({GROQ_HOST: answers("a", "b", "c"), GEMINI_HOST: judge_says("PASS")})
    _, rows = run_once(tmp_path, evalset, recorded, journal)
    output = next(r for r in rows if r["executed"] == "evals.run")["output_text"]
    assert remove_all(stores(), [output], None) == {"eval runs it made": 1}
    with appevals.EvalStore() as kept:
        assert kept.runs() == []


def test_the_command_check_list_and_show(tmp_path, evalset, journal, capsys):
    from vesper.cli.main import main

    assert main(["evals"]) == 0
    assert main(["evals", "check", str(evalset.path)]) == 0
    run_once(tmp_path, evalset, Recorder({GROQ_HOST: answers("refund policy", "9 am", "{}"),
                                          GEMINI_HOST: judge_says("PASS")}), journal)  # fmt: skip
    assert main(["evals"]) == 0
    assert main(["evals", "show", "--outputs"]) == 0
    bad = tmp_path / "bad.yaml"
    bad.write_text("cases: []", encoding="utf-8")
    assert main(["evals", "check", str(bad)]) == 1
    out = capsys.readouterr().out
    assert "No eval run yet." in out and "support-bot: 4 cases, 1 judged by gemini." in out
    assert (
        "on groq (openai/gpt-oss-120b): the system prompt and each NORMAL case go to "
        "api.groq.com" in out
    )
    assert "support-bot" in out and "FAIL     order" in out and "refund policy" in out
    assert "The eval set cannot be used as written:" in out


def test_running_from_words_is_answered_with_the_command():
    from vesper.core.interpreter import evals_reply

    assert "vesper evals run" in evals_reply("run my evals")
    assert evals_reply("run the tests") is None


def test_the_command_is_vespers_own_in_every_count():
    from vesper.eval import holdout, metrics
    from vesper.memory import conversation_memory

    assert "evals.run" in metrics.OWN_COMMANDS and "evals.run" in holdout.OWN_COMMANDS
    assert "evals.run" in conversation_memory.OWN_COMMANDS
