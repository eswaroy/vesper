"""A model reads what the rules could not place (2026-10-03): core/interpreter.py, core/screen.py,
and their place on the request path (run_request(..., understand=True)).

Providers are mocked (fakes.Recorder); the desktop is a fake (desktop.backend): nothing reaches
the internet, and no real window is read or pressed.
"""

import json
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_desktop_ui import EXCEL, FakeDesktop
from test_request_path import RealisticEmbedder
from vesper.capabilities.actions import desktop, ui
from vesper.capabilities.actions.desktop import Control
from vesper.capabilities.registry import Registry
from vesper.core import interpreter, screen
from vesper.core.enums import ResolutionPath
from vesper.core.executor import Executor
from vesper.core.model_registry import ladder
from vesper.core.orchestrator import ModelAnswerer, run_request
from vesper.core.resolver import Resolution, Resolver, Verdict
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.sensitivity import EgressGate


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def nothing(**held):
    return Resolution(Verdict.NO_CAPABILITY, ResolutionPath.NONE, "nothing scored enough", **held)


# ------------------------------------------------------------------ what the model may choose
def test_offered_is_what_the_resolver_would_offer_never_a_step_or_a_held_back_one(registry):
    ids = {spec.id for spec in interpreter.offered(registry, nothing(
        held_back_by_mood=("fs.organise",), held_back_by_needs=("gh.clone",),
        held_back_by_rule=("doc.convert",)))}  # fmt: skip
    assert "arxiv.search" in ids and "gh.search_repos" in ids
    assert not ids & {"fs.organise", "gh.clone", "doc.convert"}
    assert not ids & {"ui.click", "ui.type_text", "ui.act"}  # the screen route's
    assert not any(registry.get(i).intent.step_only for i in ids)


# ------------------------------------------------------------------ "what can you do" (2026-10-03)
@pytest.mark.parametrize(
    "text",
    [
        "what can you do",
        "What can you do?",
        "what can you help with",
        "what can you help me with?",
        "tell me what you can do",
        "show me what you can do.",
        "what are you capable of",
        "what are your capabilities",
        "list your capabilities",
        "what tasks can you do",
    ],
)
def test_asks_what_it_can_do_catches_the_family_of_phrasings(text):
    assert interpreter.asks_what_it_can_do(text)


@pytest.mark.parametrize(
    "text",
    [
        "can you open excel",
        "what can you tell me about attention is all you need",
        "do you know what time it is",
        "what is vesper",
        # Phase 5 review: the rule is the whole request, not its opening words.
        "what can you do with report.pdf",
        "what can you help me with on my resume",
        "what are your capabilities as a pdf converter compared to word",
    ],
)
def test_an_ordinary_request_is_not_caught_by_the_rule(text):
    assert not interpreter.asks_what_it_can_do(text)


@pytest.mark.parametrize("text", ["what can you do for me", "what can you do, vesper?",
                                  "so what can you help me with here"])  # fmt: skip
def test_a_short_courtesy_after_the_question_still_counts(text):
    assert interpreter.asks_what_it_can_do(text)


def test_the_summary_is_grounded_in_the_registry_never_a_guess(registry):
    summary = interpreter.capability_summary(registry)
    assert "spreadsheets" in summary and "files and folders" in summary
    assert "GitHub, Hugging Face and the web" in summary
    assert "answering from your own files" in summary and "reading your calendar" in summary
    assert "vesper capabilities list" in summary
    offerable = sum(1 for spec in registry.specs if spec.resolvable and not spec.intent.step_only)
    assert str(offerable) in summary


def test_what_can_you_do_never_calls_a_model(registry):
    """The rule fires before `interpret` builds a single message."""

    class ExplodingRuntime:
        def complete(self, *args, **kwargs):
            raise AssertionError("a model must not be asked for this")

    found = interpreter.interpret("what can you do", nothing(), registry, ExplodingRuntime())
    assert found.kind == "chat" and found.call is None
    assert "vesper capabilities list" in found.reply
    assert found.as_trace_detail()["notes"] == ["rule: what_can_you_do"]


def choices(registry, *ids):
    return {i: registry.get(i) for i in ids}


@pytest.mark.parametrize(
    ("answer", "kind", "capability", "arguments"),
    [
        ('{"kind": "capability", "capability": "arxiv.search", '
         '"arguments": {"query": "attention is all you need"}}',
         "capability", "arxiv.search", {"query": "attention is all you need"}),
        ('```json\n{"kind": "answer"}\n```', "answer", None, {}),
        ('{"kind": "screen"}', "screen", None, {}),
    ],
)  # fmt: skip
def test_a_good_answer_is_read(registry, answer, kind, capability, arguments):
    request = "find a research paper about attention is all you need"
    parsed, why = interpreter.parse(answer, request, choices(registry, "arxiv.search"))
    assert why == "" and parsed.kind == kind and parsed.capability == capability
    assert dict(parsed.arguments) == arguments


def test_values_the_person_did_not_say_are_dropped_not_used(registry):
    answer = json.dumps({"kind": "capability", "capability": "arxiv.search",
                         "arguments": {"query": "transformer architectures",
                                       "max_results": 50}})  # fmt: skip
    parsed, _ = interpreter.parse(answer, "find papers about attention", choices(registry,
                                  "arxiv.search"))  # fmt: skip
    assert parsed.capability == "arxiv.search" and dict(parsed.arguments) == {}
    assert len(parsed.notes) == 2  # both dropped, said why


def test_a_path_is_never_taken_from_a_model(registry):
    answer = ('{"kind": "capability", "capability": "doc.convert", '
              '"arguments": {"source": "C:/report.pdf", "target_format": "docx"}}')  # fmt: skip
    parsed, _ = interpreter.parse(answer, "convert C:/report.pdf to docx",
                                  choices(registry, "doc.convert"))  # fmt: skip
    assert "source" not in parsed.arguments


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ("I think you want arxiv", "JSON"),
        ('{"kind": "do it"}', "kind"),
        ('{"kind": "capability", "capability": "fs.delete_everything"}', "not one of"),
        ('{"kind": "chat"}', "reply"),
        ('{"kind": "capability", "capability": "arxiv.search", "arguments": [1]}', "object"),
    ],
)
def test_a_bad_answer_is_sent_back_for_one_repair(registry, answer, problem):
    parsed, why = interpreter.parse(answer, "find papers", choices(registry, "arxiv.search"))
    assert parsed is None and problem in why


# ------------------------------------------------------------------ the screen plan
SCREEN = screen.Screen(EXCEL, (Control("Blank workbook", "ListItem"), Control("Insert", "TabItem"),
                               Control("Search", "Edit")))  # fmt: skip


def test_a_plan_is_made_of_real_controls_the_persons_words_and_safe_keys():
    answer = json.dumps({"steps": [{"click": 3}, {"type": "quarterly sales"}, {"key": "enter"}],
                         "say": "Searching."})  # fmt: skip
    plan, why = screen.parse(answer, "search for quarterly sales", SCREEN)
    assert why == "" and plan.say == "Searching."
    assert plan.steps == (
        {"op": "click", "target": "Search", "kind": "Edit"},
        {"op": "type", "text": "quarterly sales"},
        {"op": "key", "key": "enter"},
    )
    words = screen.describe_steps(plan.steps, EXCEL.describe())
    assert words == ["click 'Search' (edit) in Excel (Book1 - Excel)",
                     'type "quarterly sales" into Excel (Book1 - Excel)',
                     "press Enter in Excel (Book1 - Excel)"]  # fmt: skip


@pytest.mark.parametrize(
    ("steps", "problem"),
    [
        ([{"click": 9}], "not a number from the list"),
        ([{"click": True}], "not a number from the list"),
        ([{"type": "delete everything"}], "own words"),  # invented text is never typed
        ([{"key": "ctrl+s"}], "not one of"),  # nothing that saves, closes or deletes
        ([{"drag": 1}], "not click, type or key"),
        ([{"click": 1}] * 7, "at most"),
    ],
)
def test_a_plan_outside_the_vocabulary_is_refused(steps, problem):
    plan, why = screen.parse(json.dumps({"steps": steps}), "select a workspace", SCREEN)
    assert plan is None and problem in why


def test_a_question_about_the_screen_is_a_reply():
    plan, _ = screen.parse('{"reply": "Excel is open on its start screen."}', "can you see it",
                           SCREEN)  # fmt: skip
    assert plan.reply == "Excel is open on its start screen." and plan.steps == ()


def test_reading_the_screen_lists_named_controls_once_interactive_first(monkeypatch):
    fake = FakeDesktop(
        controls={
            EXCEL.handle: [
                Control("Good afternoon", "Text"),
                Control("Blank workbook", "ListItem"),
                Control("", "Pane"),
                Control("Blank workbook", "ListItem"),
                Control("Open", "Button"),
            ]
        }
    )
    monkeypatch.setattr(desktop, "backend", fake)
    seen = screen.read_screen()
    assert seen.window == EXCEL
    assert [c.name for c in seen.controls] == ["Blank workbook", "Open", "Good afternoon"]


# ------------------------------------------------------------------ ui.act
@pytest.fixture
def desk(monkeypatch):
    fake = FakeDesktop()
    fake.keys = []
    fake.press_key = lambda window, keys: fake.keys.append(keys)
    monkeypatch.setattr(desktop, "backend", fake)
    monkeypatch.setattr(desktop, "WAIT_S", 0.0)
    monkeypatch.setattr(desktop, "_POLL_S", 0.0)
    monkeypatch.setattr(ui, "APPLY_WAIT_S", 0.0)
    return fake


STEPS = [{"op": "click", "target": "Blank workbook", "kind": "ListItem"},
         {"op": "type", "text": "hello"}, {"op": "key", "key": "enter"}]  # fmt: skip


def test_ui_act_shows_every_step_and_does_them_in_order(desk, tmp_path):
    plan = ui.act.plan(STEPS, EXCEL.handle, "excel")
    assert [c.describe() for c in plan.changes] == [
        "click 'Blank workbook' (listitem) in Excel (Book1 - Excel)",
        'type "hello" into Excel (Book1 - Excel)',
        "press Enter in Excel (Book1 - Excel)",
    ]
    assert desk.done == []  # planning presses nothing
    result = ui.act.apply(plan, journal=None, trace_id="t")
    assert [d["action"] for d in result["done"]] == ["click", "type", "press"]
    assert ("invoke", EXCEL.handle, "Blank workbook", "ListItem") in desk.done
    assert ("type", EXCEL.handle, "hello") in desk.done and desk.keys == ["{Enter}"]


def test_ui_act_stops_at_the_first_step_it_cannot_do(desk):
    plan = ui.act.plan(STEPS, EXCEL.handle, "excel")
    desk.type_text = lambda window, text: (_ for _ in ()).throw(
        desktop.DesktopError("the cursor is on 'PivotTable' (splitbutton)")
    )
    result = ui.act.apply(plan, journal=None, trace_id="t")
    assert [d["action"] for d in result["done"]] == ["click"]
    assert "PivotTable" in result["skipped"][0]["reason"]
    assert result["skipped"][1]["reason"] == "an earlier step was not done"
    assert desk.keys == []  # nothing after the failure


@pytest.mark.parametrize(
    ("steps", "problem"),
    [([], "1 to 6"), ([{"op": "key", "key": "alt+f4"}], "not a step"),
     ([{"op": "shell", "text": "rm"}], "not a step")],
)  # fmt: skip
def test_ui_act_refuses_a_plan_outside_its_vocabulary(desk, steps, problem):
    from vesper.capabilities.actions.filesystem import PlanError

    with pytest.raises(PlanError, match=problem):
        ui.act.plan(steps, EXCEL.handle, "excel")


def test_ui_act_refuses_a_window_that_has_closed(desk):
    from vesper.capabilities.actions.filesystem import PlanError

    with pytest.raises(PlanError, match="has closed"):
        ui.act.plan(STEPS, 999, "excel")


# ------------------------------------------------------------------ on the request path
@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def replies(*answers):
    """A provider that gives these answers in turn (then repeats the last)."""
    queue = list(answers)

    def respond(request):
        return ok(queue.pop(0) if len(queue) > 1 else queue[0])(request)

    return respond


def request(world, registry, text, recorder, *, understand=True, confirm=None, dry_run=False,
            screen_reader=None, entry_point="cli", disambiguator=None, pasted=()):  # fmt: skip
    from vesper.safety.undo import UndoJournal

    vault = vault_with_keys()
    with UndoJournal(world.tmp / "undo") as journal:
        outcome = run_request(
            text, registry=registry, embedder=RealisticEmbedder(),
            executor=Executor(runs_root=world.tmp / "runs"), writer=world.writer,
            store=world.store, gate=EgressGate(vault.redactor()), cwd=world.tmp,
            journal=journal, confirm=confirm or (lambda gate: False), dry_run=dry_run,
            answerer=ModelAnswerer(ladder(), vault, recorder.client(), lambda piece: None),
            understand=understand, app_reader=lambda: "Excel (Book1)",
            screen_reader=screen_reader or (lambda: None), entry_point=entry_point,
            disambiguator=disambiguator, pasted=pasted,
        )  # fmt: skip
    world.writer.flush()
    return outcome


@pytest.fixture
def unplaced(monkeypatch):
    """The rules place nothing, whatever the words (so the model's reading is what is tested)."""
    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: nothing())


def test_small_talk_is_a_sentence_back_not_the_wish_list(world, registry, unplaced):
    recorder = Recorder({GEMINI_HOST: ok('{"kind": "chat", "reply": "Happy to help."}'),
                         GROQ_HOST: ok("{}")})  # fmt: skip
    outcome = request(world, registry, "thanks a lot for that", recorder)
    assert outcome.status == "answered" and outcome.reply == "Happy to help."
    row = world.store.get(outcome.trace_id)
    assert row["outcome"] == "answered" and row["output_text"] == "Happy to help."
    assert row["decision_detail"]["interpreter"]["kind"] == "chat"
    assert row["latency_by_stage"]["7_understanding"] >= 0
    children = world.store.children(outcome.trace_id)
    reading = next(
        c for c in children if c["executed"] == f"interpreter@{interpreter.PROMPT_VERSION}"
    )
    assert reading["route"] == "model" and reading["cost_usd"] is not None
    assert [c["executed"] for c in world.store.children(reading["id"])] == [
        "gemini/gemini-3.5-flash-lite"
    ]


def test_what_nothing_here_does_is_said_plainly(world, registry, unplaced):
    recorder = Recorder({GEMINI_HOST: ok('{"kind": "wish", "reply": "I can\'t make coffee."}'),
                         GROQ_HOST: ok("{}")})  # fmt: skip
    outcome = request(world, registry, "make me a cup of coffee", recorder)
    assert outcome.status == "no_capability" and outcome.reply == "I can't make coffee."
    assert world.store.get(outcome.trace_id)["route"] == "wish"


def test_a_capability_the_model_names_takes_the_ordinary_path_and_the_gate(
    world, registry, unplaced
):
    (world.tmp / "docs").mkdir()
    text = f"set up a folder called reports in {world.tmp / 'docs'}"
    recorder = Recorder({GEMINI_HOST: ok('{"kind": "capability", "capability": "fs.make_folder",'
                                         ' "arguments": {}}'), GROQ_HOST: ok("{}")})  # fmt: skip
    asked = []
    outcome = request(world, registry, text, recorder, confirm=lambda gate: asked.append(gate))
    assert outcome.resolution.capability.id == "fs.make_folder"
    assert outcome.resolution.path is ResolutionPath.MODEL
    assert asked and outcome.status == "declined"  # the gate asked; the person said no
    assert not (world.tmp / "docs" / "reports").exists()


def test_a_question_goes_on_to_a_models_answer(world, registry, unplaced):
    recorder = Recorder({GEMINI_HOST: replies('{"kind": "answer"}', "Tokyo."),
                         GROQ_HOST: ok("{}")})  # fmt: skip
    outcome = request(world, registry, "please tell me the capital of japan", recorder)
    assert outcome.status == "answered" and outcome.reply is None
    assert outcome.answer.cascade.completion.text == "Tokyo."
    assert recorder.hosts() == [GEMINI_HOST, GEMINI_HOST]  # one reading, one answer


def test_the_app_in_front_is_planned_in_and_acted_on_after_the_gate(world, registry, unplaced,
                                                                    desk):  # fmt: skip
    recorder = Recorder({GEMINI_HOST: replies(
        '{"kind": "screen"}', '{"steps": [{"click": 1}], "say": "Opening a blank workbook."}'),
        GROQ_HOST: ok("{}")})  # fmt: skip
    outcome = request(world, registry, "select a workspace", recorder, confirm=lambda gate: True,
                      screen_reader=lambda: SCREEN)  # fmt: skip
    assert outcome.resolution.capability.id == "ui.act" and outcome.status == "executed"
    assert outcome.gate.acts == ("click 'Blank workbook' (listitem) in Excel (Book1 - Excel)",)
    assert "vesper undo" not in outcome.gate.undo
    assert ("invoke", EXCEL.handle, "Blank workbook", "ListItem") in desk.done
    row = world.store.get(outcome.trace_id)
    assert row["decision_detail"]["screen"] == {"app": "excel", "controls": 3, "ocr_lines": 0,
                                                "steps": 1, "replied": False}  # fmt: skip
    executed = {c["executed"] for c in world.store.children(outcome.trace_id)}
    assert {
        f"interpreter@{interpreter.PROMPT_VERSION}",
        f"screen@{screen.PROMPT_VERSION}",
    } <= executed


def test_a_no_at_the_gate_presses_nothing(world, registry, unplaced, desk):
    recorder = Recorder({GEMINI_HOST: replies('{"kind": "screen"}', '{"steps": [{"click": 1}]}'),
                         GROQ_HOST: ok("{}")})  # fmt: skip
    outcome = request(world, registry, "select a workspace", recorder, screen_reader=lambda: SCREEN)
    assert outcome.status == "declined" and desk.done == []


def test_a_question_about_the_screen_is_answered_from_it(world, registry, unplaced):
    recorder = Recorder({GEMINI_HOST: replies('{"kind": "screen"}',
                                              '{"reply": "Excel is on its start screen."}'),
                         GROQ_HOST: ok("{}")})  # fmt: skip
    outcome = request(world, registry, "can you see the screen", recorder,
                      screen_reader=lambda: SCREEN)  # fmt: skip
    assert outcome.status == "answered" and outcome.reply == "Excel is on its start screen."


def test_no_window_in_front_is_said(world, registry, unplaced):
    recorder = Recorder({GEMINI_HOST: ok('{"kind": "screen"}'), GROQ_HOST: ok("{}")})
    outcome = request(world, registry, "click the blank one", recorder)
    assert "no application window" in outcome.reply


def test_off_by_default_on_a_dry_run_and_for_sensitive_words(world, registry, unplaced):
    recorder = Recorder({GEMINI_HOST: ok('{"kind": "chat", "reply": "hi"}'), GROQ_HOST: ok("{}")})
    request(world, registry, "make me a cup of coffee", recorder, understand=False)
    request(world, registry, "make me a cup of coffee", recorder, dry_run=True)
    request(world, registry, "email my results to jane.doe@example.com", recorder)
    assert recorder.requests == []


def test_nothing_usable_from_the_model_leaves_the_rules_verdict(world, registry, unplaced):
    recorder = Recorder({GEMINI_HOST: ok("no idea"), GROQ_HOST: ok("still no idea")})
    outcome = request(world, registry, "make me a cup of coffee", recorder)
    assert outcome.status == "no_capability" and outcome.reply is None
    # one repair on each rung, then the rules stand
    assert recorder.hosts() == [GEMINI_HOST, GEMINI_HOST, GROQ_HOST, GROQ_HOST]


def test_a_close_call_goes_to_the_model_before_the_person(world, registry, monkeypatch):
    close = registry.get("arxiv.search")
    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: Resolution(
        Verdict.CLARIFY, ResolutionPath.CLARIFY, "too close"))  # fmt: skip
    recorder = Recorder({GEMINI_HOST: ok('{"kind": "capability", "capability": "arxiv.search", '
                                         '"arguments": {}}'), GROQ_HOST: ok("{}")})  # fmt: skip
    picked = []
    chooser = SimpleNamespace(choose=lambda text, cands: picked.append(cands), path="clarify")
    outcome = request(world, registry, "find a research paper about attention", recorder,
                      dry_run=False, disambiguator=chooser, confirm=lambda gate: False)  # fmt: skip
    assert picked == []  # the person was not asked
    assert outcome.resolution.capability is close


def test_wake_reply_and_results_are_spoken_from_what_was_found():
    from vesper.core.voice import spoken_reply, spoken_result

    result = {"count": 10, "results": [{"title": "Attention Is All You Need"},
                                       {"title": "Reformer"}, {"title": "Longformer"}]}  # fmt: skip
    assert spoken_result(result) == ("I found 10. The first is Attention Is All You Need, then "
                                     "Reformer, and Longformer.")  # fmt: skip
    assert spoken_result({"count": 0, "results": []}) == "I found nothing for that."
    # one result said alone (2026-10-17: the second title was read before the check, IndexError)
    assert spoken_result({"count": 1, "results": [{"title": "Reformer"}]}) == (
        "I found 1. The first is Reformer.")  # fmt: skip
    assert spoken_result({"done": [{"action": "click", "target": "Insert"}]}) == (
        "Done: I clicked Insert.")  # fmt: skip
    said = spoken_reply(SimpleNamespace(status="no_capability", execution=None,
                                        reply="I can't make coffee."))  # fmt: skip
    assert said == "I can't make coffee."


# ------------------------------------------------------------------ the live measure's scoring
def test_the_understanding_measure_counts_recoveries_and_wrong_dispatches(registry, monkeypatch):
    from vesper.eval import understanding
    from vesper.eval.golden import GoldenEntry

    golden = SimpleNamespace(entries=[
        GoldenEntry("a", "find papers about attention", "dispatch", "arxiv.search"),
        GoldenEntry("b", "how do I clone with ssh", "no_capability", route="model"),
        GoldenEntry("c", "delete my clone", "no_capability", route="wish"),
    ])  # fmt: skip
    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: nothing())
    verdicts = {
        "find papers about attention": interpreter.Interpretation("capability", "arxiv.search"),
        "how do I clone with ssh": interpreter.Interpretation("answer"),
        "delete my clone": interpreter.Interpretation("capability", "gh.search_repos"),
    }
    monkeypatch.setattr(interpreter, "interpret",
                        lambda text, *a, **k: verdicts[text])  # fmt: skip
    report = understanding.measure(golden, registry, RealisticEmbedder(), None, pause_s=0)
    assert report.read == 3 and report.recovered == 1 and report.missed == 0
    assert report.routes_right == 1 and report.routes_total == 1
    assert report.wrong == ["c: nothing -> gh.search_repos"] and report.regressions
    assert "wrong dispatches      1" in understanding.format_understanding(report)


def test_a_local_readers_withheld_picks_are_scored_as_if_they_ran(registry, monkeypatch):
    """2026-10-10, the owner's rule: a 1B model may pick what runs only with 0 wrong picks on
    the golden set. On the request path its pick is withheld; the measure scores it."""
    from vesper.eval import understanding
    from vesper.eval.golden import GoldenEntry

    golden = SimpleNamespace(entries=[
        GoldenEntry("a", "find papers about attention", "dispatch", "arxiv.search"),
        GoldenEntry("b", "post this to mastodon", "no_capability", route="wish"),
    ])  # fmt: skip
    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: nothing())
    verdicts = {
        "find papers about attention": interpreter.Interpretation("none", withheld="arxiv.search"),
        "post this to mastodon": interpreter.Interpretation("none", withheld="social.post_bluesky"),
    }
    monkeypatch.setattr(interpreter, "interpret", lambda text, *a, **k: verdicts[text])
    report = understanding.measure(golden, registry, RealisticEmbedder(), None, pause_s=0,
                                   reader="local-gemma3-1b")  # fmt: skip
    assert report.withheld == 2 and report.recovered == 1
    assert report.wrong == ["b: nothing -> social.post_bluesky"]
    shown = understanding.format_understanding(report)
    assert "read by local-gemma3-1b alone" in shown and "scored as if they ran  2" in shown
