"""W02: the activity receipt (memory/receipt.py, `vesper trace ID --receipt`).

What the request asked, what ran, whether the goal was met, what changed, what left the machine
and where, what it cost, what is left to do, and the real way back. The roadmap's acceptance:
receipts accurately distinguish journalled file undo, application undo and irreversible
operations. Every line comes from a stored column or the undo journal's own rows, never a
recomputation (the explorer's rule), and the gate records the way back it showed, at decision
time, so a receipt never guesses it later.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from test_interpreter import request
from test_request_path import RealisticEmbedder
from vesper.capabilities.actions.filesystem import Change
from vesper.capabilities.actions.ui import UiChange
from vesper.capabilities.registry import Registry
from vesper.capabilities.spec import CapabilityClass
from vesper.core.enums import SideEffectLevel
from vesper.memory import receipt
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.confirm import decide
from vesper.safety.side_effects import assess
from vesper.safety.undo import UndoJournal


def spec(**changes):
    base = dict(
        id="test.cap", capability_class=CapabilityClass.TOOL, side_effects=SideEffectLevel.NONE,
        confirmation="AUTO", requires_network=False, undo_note=None, reversible=True,
        input_schema={"properties": {}},
        cost_model=SimpleNamespace(latency_ms_p50=1, latency_ms_p95=2, money_usd=0.0,
                                   runs_local=True),
    )  # fmt: skip
    return SimpleNamespace(**{**base, **changes})


def gate(cap, **kwargs):
    return decide(cap, assess("look at it", cap.side_effects), {}, **kwargs)


ACTION = dict(capability_class=CapabilityClass.ACTION, confirmation="CONFIRM")


# ------------------------------------------------------------------ the gate records the way back
@pytest.mark.parametrize(
    ("cap", "kwargs", "way"),
    [
        (spec(), {}, "none"),
        (spec(side_effects=SideEffectLevel.FILESYSTEM_WRITE), {}, "run_folder"),
        (spec(side_effects=SideEffectLevel.FILESYSTEM_READ,
              undo_note="vesper reminders cancel N takes it back"), {}, "vesper_store"),
        (spec(side_effects=SideEffectLevel.FILESYSTEM_WRITE, **ACTION),
         {"changes": [Change("move", Path("C:/w/b.txt"), Path("C:/w/a.txt"))]}, "journal"),
        (spec(side_effects=SideEffectLevel.FILESYSTEM_WRITE), {"deliver_to": Path("C:/w")},
         "journal"),
        (spec(side_effects=SideEffectLevel.APP_STATE, reversible=False, **ACTION),
         {"changes": [UiChange("click", "click 'Blank workbook' in Excel")]}, "application"),
        (spec(side_effects=SideEffectLevel.APP_STATE, reversible=False, **ACTION),
         {"changes": [Change("open", Path("C:/w/a.txt"), via="Notepad")]}, "application"),
        (spec(side_effects=SideEffectLevel.APP_STATE, reversible=False, **ACTION),
         {"changes": [UiChange("click", "click 'Post' in Chrome", "may publish")]},
         "irreversible"),
        (spec(side_effects=SideEffectLevel.IRREVERSIBLE, reversible=False,
              confirmation="ALWAYS_CONFIRM", capability_class=CapabilityClass.ACTION), {},
         "irreversible"),
        (spec(side_effects=SideEffectLevel.FILESYSTEM_WRITE, **ACTION),
         {"changes": [SimpleNamespace(operation="create", service="Google Calendar", notifies=2,
                                      describe=lambda: "add an event")]}, "irreversible"),
    ],
)  # fmt: skip
def test_the_gate_records_the_way_back_it_shows(cap, kwargs, way):
    decided = gate(cap, **kwargs)
    assert decided.reversal == way
    detail = decided.as_trace_detail("approved")
    assert detail["reversal"] == way and detail["undo"] == decided.undo


def test_the_recorded_way_back_and_the_sentence_shown_never_disagree():
    """One branch decides both, so they cannot drift: each class keeps its own sentence."""
    said = {
        "none": "nothing to undo",
        "run_folder": "vesper's run folder",
        "journal": "vesper undo puts it back",
        "application": "in the app",
        "irreversible": "cannot be",
    }
    cases = [
        gate(spec()),
        gate(spec(side_effects=SideEffectLevel.FILESYSTEM_WRITE)),
        gate(spec(side_effects=SideEffectLevel.FILESYSTEM_WRITE, **ACTION),
             changes=[Change("mkdir", Path("C:/w/new"))]),
        gate(spec(side_effects=SideEffectLevel.APP_STATE, reversible=False, **ACTION),
             changes=[UiChange("type", "type 'hello' into Notepad")]),
        gate(spec(side_effects=SideEffectLevel.IRREVERSIBLE, reversible=False, **ACTION)),
    ]  # fmt: skip
    for decided in cases:
        assert said[decided.reversal] in decided.undo, (decided.reversal, decided.undo)


# ------------------------------------------------------------------ the journal, both tables
def test_the_journals_rows_for_a_request_are_read_from_both_tables(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "a.txt").write_text("x")
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as journal:
        journal.move("t1", work / "a.txt", work / "b.txt")
        journal.make_dir("t1", work / "new")
        journal.remote("t1", service="gcal", operation="create", resource="ev1",
                       summary="event 'Standup' on Fri", prior_state=None,
                       call=lambda: {"id": "ev1"})  # fmt: skip
        journal.make_dir("t2", work / "other")  # another request's: never in this receipt
    effects = receipt.journal_effects(tmp_path / "undo" / "journal.sqlite", "t1")
    assert [(e.kind, e.operation, e.status) for e in effects] == [
        ("file", "move", "done"),
        ("file", "mkdir", "done"),
        ("remote", "create", "done"),
    ]
    assert effects[2].service == "Google Calendar" and effects[2].reversible
    assert receipt.journal_effects(tmp_path / "missing.sqlite", "t1") is None


# ------------------------------------------------------------------ the receipt, from stored rows
def row(**changes):
    base = {
        "id": "8f3a2b1c" + "0" * 24, "ts": 1_761_550_000.0, "entry_point": "cli",
        "raw_text": "make a folder called reports in D:\\work", "outcome": "executed",
        "executed": "fs.make_folder@1.0.0", "tier": "action", "route": "action",
        "verifier_detail": {"outcome": "passed", "checks": [{"check": "a", "outcome": "passed"}]},
        "decision_detail": {"goal": {"status": "completed", "requirements": [
            {"id": "capability:fs.make_folder", "state": "met", "origins": ["check"]}]}},
        "side_effect_detail": {"gate": {"required": True, "answer": "approved",
                                        "reversal": "journal", "undo": "vesper undo puts it back"}},
        "sensitivity_detail": {"level": "NORMAL"}, "cost_usd": None, "children": [],
    }  # fmt: skip
    return {**base, **changes}


def effect(**changes):
    base = dict(kind="file", operation="mkdir", status="done", reversible=True,
                what="D:\\work\\reports", service="")  # fmt: skip
    return receipt.Effect(**{**base, **changes})


def lines(node, effects=(), show_text=True):
    return "\n".join(receipt.render(node, list(effects), show_text=show_text))


def test_a_journalled_change_says_vesper_undo_takes_it_back():
    text = lines(row(), [effect()])
    assert "RECEIPT" in text and "8f3a2b1c" in text
    assert "ran            fs.make_folder@1.0.0: executed, checks 1/1 passed" in text
    assert "goal           completed" in text
    assert "evidence       a check on the output" in text
    assert "changed        1 change on this machine: mkdir D:\\work\\reports" in text
    assert "way back       vesper undo puts it back: 1 change still undoable" in text
    assert "sent           nothing left this machine" in text
    assert "cost           no model cost" in text


def test_a_change_already_undone_says_so():
    text = lines(row(undone=1), [effect(status="reversed")])
    assert "way back       already undone: 1 change reversed" in text


def test_a_change_started_and_not_finished_is_said_never_hidden():
    text = lines(row(outcome="failed"), [effect(status="pending")])
    assert "1 change was started and not finished" in text
    assert "vesper undo --list" in text


def test_a_change_inside_an_application_says_undo_it_there():
    gated = {"gate": {"required": True, "answer": "approved", "reversal": "application",
                      "undo": "nothing on disk changes, and vesper cannot take it back: undo "
                              "it in the app"}}  # fmt: skip
    node = row(
        executed="ui.click@1.1.1",
        side_effect_detail=gated,
        plan_json={"ui": [{"operation": "click", "target": "click 'OK' in Excel"}]},
    )
    text = lines(node)
    assert "changed        inside an application: click 'OK' in Excel" in text
    assert "way back       not by vesper: undo it in the application itself" in text


def test_an_irreversible_step_says_it_cannot_be_taken_back_and_where_it_went():
    gated = {
        "gate": {
            "required": True,
            "always": True,
            "answer": "approved",
            "reversal": "irreversible",
            "undo": "it cannot be taken back",
        }
    }
    node = row(
        executed="gmail.send@1.2.0",
        side_effect_detail=gated,
        sensitivity_detail={"level": "HIGH", "sends_to": ["gmail.googleapis.com"]},
    )
    text = lines(node)
    assert "way back       none: it cannot be taken back" in text
    assert "sent           to gmail.googleapis.com" in text


def test_a_store_of_vespers_own_says_its_own_command():
    gated = {
        "gate": {
            "required": False,
            "answer": "not_asked",
            "reversal": "vesper_store",
            "undo": "vesper reminders cancel N takes it back",
        }
    }
    text = lines(row(executed="reminders.create@1.5.0", side_effect_detail=gated))
    assert "way back       kept in vesper's own store: vesper reminders cancel N takes it back" \
        in text  # fmt: skip


def test_nothing_done_is_said_plainly():
    text = lines(row(outcome="declined", executed=None))
    assert "ran            nothing: declined" in text
    assert "way back       nothing to take back: nothing was done" in text


def test_a_retry_that_found_the_work_made_points_at_the_interrupted_request():
    """W03: the retry ran nothing; the change, and the way back, are the earlier request's."""
    found = {"recovery": {"earlier": "4d5e6f70" + "0" * 24, "verdict": "complete"}}
    text = lines(row(outcome="recovered", executed=None, decision_detail=found,
                     side_effect_detail={}))  # fmt: skip
    assert ("way back       nothing done here: the interrupted request 4d5e6f70 made the "
            "change, and its receipt has the way back") in text  # fmt: skip


def test_an_interrupted_request_with_nothing_to_read_back_says_so():
    found = {"recovery": {"verdict": "unclear"}}
    text = lines(row(outcome="interrupted", executed="app.open@1.4.0", decision_detail=found,
                     side_effect_detail={}))  # fmt: skip
    assert "ran            app.open@1.4.0: interrupted" in text
    assert ("way back       unknown: it was interrupted before its record was written "
            "(vesper recover shows what was found)") in text  # fmt: skip


def test_a_row_from_before_the_way_back_was_recorded_says_so():
    old = {"gate": {"required": True, "answer": "approved"}}
    text = lines(row(side_effect_detail=old), [effect()])
    assert "vesper undo puts it back: 1 change still undoable" in text  # the journal still says
    assert "the way back was not recorded" not in text
    text = lines(row(side_effect_detail=old, executed="ui.click@1.0.0"))
    assert "way back       not recorded for this request (before 2026-10-27)" in text


def test_a_row_no_gate_decided_never_claims_a_date():
    """vesper's own commands (remote.on, google.auth) write a row and no gate decides them: found
    on the owner's store, 274 of the newest 400 receipts said "before 2026-10-27" for them."""
    text = lines(row(executed="remote.on", side_effect_detail={}))
    assert "way back       not recorded: no gate decided this request" in text
    assert "before 2026-10-27" not in text


def test_model_answers_name_the_model_the_words_went_to():
    child = {"id": "c1", "executed": "gemini-3.5-flash-lite", "tier": "hosted",
             "params_json": {"error_kind": None}, "children": []}  # fmt: skip
    shadow = {"id": "c2", "executed": "openai/gpt-oss-120b", "tier": "hosted", "is_shadow": 1,
              "params_json": {}, "children": []}  # fmt: skip
    node = row(outcome="answered", executed="gemini-3.5-flash-lite", tier="hosted",
               route="model", side_effect_detail={}, cost_usd=0.0002, tokens_in=120,
               tokens_out=80, children=[child, shadow])  # fmt: skip
    text = lines(node)
    assert "sent           the words to gemini-3.5-flash-lite (hosted)" in text
    assert "openai/gpt-oss-120b (hosted, a shadow)" in text
    assert "cost           $0.0002 - tokens 120 in, 80 out" in text


def test_remaining_work_is_what_the_goal_did_not_meet():
    """verify/goal.py's own words: a requirement is met, or contradicted, stale, inconclusive or
    missing; only met counts as done, and a step's own report is never evidence."""
    goal = {"goal": {"status": "partial", "requirements": [
        {"id": "capability:xlsx.set_cell", "state": "met", "origins": ["check", "artifact"]},
        {"id": "ask:summary", "state": "missing", "origins": ["report"]}]}}  # fmt: skip
    text = lines(row(decision_detail=goal))
    assert "goal           partial" in text
    assert "left to do     ask:summary (missing)" in text
    assert "evidence       a check on the output, the file re-read" in text
    assert "report" not in text.split("evidence", 1)[1].splitlines()[0]


def test_an_answer_from_the_owners_files_or_trusted_sources_counts_what_it_cited():
    node = row(outcome="answered", executed="gemini-3.5-flash-lite", tier="hosted",
               decision_detail={}, side_effect_detail={},
               plan_json={"corpus": {"sources": ["c1", "c7"]}})  # fmt: skip
    assert "evidence       2 excerpts of your files cited" in lines(node)
    node = row(outcome="answered", executed="gemini-3.5-flash-lite", tier="hosted",
               decision_detail={}, side_effect_detail={},
               plan_json={"reference": {"cited": ["wikipedia"], "given": 3}})  # fmt: skip
    assert "evidence       1 trusted source cited" in lines(node)


def test_no_text_hides_the_words_and_the_paths_but_keeps_the_receipt():
    text = lines(row(), [effect()], show_text=False)
    assert "reports" not in text and "D:\\work" not in text
    assert "1 change on this machine" in text and "vesper undo puts it back" in text


# ------------------------------------------------------------------ the whole path
@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def world(tmp_path):
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        yield SimpleNamespace(writer=writer, store=store, tmp=tmp_path)


def stored_receipt(world, trace_id, *, show_text=True):
    from vesper.memory import explorer
    from vesper.memory import sqlite as db

    conn = db.connect(world.tmp / "t.sqlite", read_only=True)
    try:
        node = explorer.tree(conn, explorer.find(conn, trace_id))
    finally:
        conn.close()
    effects = receipt.journal_effects(world.tmp / "undo" / "journal.sqlite", trace_id)
    return "\n".join(receipt.render(node, effects or [], show_text=show_text))


def test_a_real_request_then_its_undo_read_back_as_receipts(world, registry):
    nothing_answers = SimpleNamespace(client=lambda: None)
    target = world.tmp / "Invoices"
    outcome = request(world, registry, f"make a folder named Invoices in {world.tmp}",
                      nothing_answers, understand=False, confirm=lambda gate: True)  # fmt: skip
    assert outcome.status == "executed" and target.is_dir()
    before = stored_receipt(world, outcome.trace_id)
    assert "fs.make_folder" in before
    assert "way back       vesper undo puts it back: 1 change still undoable" in before
    with UndoJournal(world.tmp / "undo", trash=lambda p: p.rmdir()) as journal:
        journal.undo(outcome.trace_id)
    after = stored_receipt(world, outcome.trace_id)
    assert "already undone: 1 change reversed" in after and not target.exists()


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A scratch VESPER_HOME: the command reads its store and its journal, never the real ones."""
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    return tmp_path


def test_the_command_prints_the_receipt_and_writes_nothing(home, registry, capsys):
    from vesper.cli.main import main
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import run_request
    from vesper.core.paths import data_dir
    from vesper.memory.traces import default_db_path
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    work = home / "work"
    work.mkdir()
    with (
        TraceWriter(default_db_path(), redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(data_dir() / "undo", trash=lambda p: None) as journal,
    ):
        outcome = run_request(
            f"make a folder named Kept in {work}", registry=registry,
            embedder=RealisticEmbedder(), executor=Executor(runs_root=home / "runs"),
            writer=writer, store=store, gate=EgressGate(Redactor()), cwd=home, journal=journal,
            confirm=lambda gate: True,
        )  # fmt: skip
        writer.flush()
    assert outcome.status == "executed"
    before = default_db_path().stat().st_mtime_ns
    assert main(["trace", outcome.trace_id[:8], "--receipt"]) == 0
    shown = capsys.readouterr().out
    assert "RECEIPT" in shown and str(work / "Kept") in shown
    assert "way back       vesper undo puts it back: 1 change still undoable" in shown
    assert main(["trace", "--receipt", "--no-text"]) == 0  # no id: the newest request
    hidden = capsys.readouterr().out
    assert outcome.trace_id[:8] in hidden and str(work) not in hidden
    assert "1 change on this machine: 1 mkdir" in hidden
    assert default_db_path().stat().st_mtime_ns == before  # read-only: looking is not a use


def test_receipt_and_json_do_not_combine(home, capsys):
    from vesper.cli.main import main

    assert main(["trace", "abcd", "--receipt", "--json"]) == 2
    assert "--receipt" in capsys.readouterr().out


def test_the_explanation_shows_the_way_back_the_gate_recorded(world, registry):
    from vesper.memory import explorer
    from vesper.memory import sqlite as db

    outcome = request(world, registry, f"make a folder named Shown in {world.tmp}",
                      SimpleNamespace(client=lambda: None), understand=False,
                      confirm=lambda gate: True)  # fmt: skip
    conn = db.connect(world.tmp / "t.sqlite", read_only=True)
    try:
        node = explorer.tree(conn, explorer.find(conn, outcome.trace_id))
    finally:
        conn.close()
    assert "way back       journal: vesper undo puts it back" in explorer.explain(node)
    assert "way back       journal: [hidden]" in explorer.explain(node, show_text=False)


def test_a_declined_request_has_nothing_to_take_back(world, registry):
    outcome = request(world, registry, f"make a folder named Kept in {world.tmp}",
                      SimpleNamespace(client=lambda: None), understand=False,
                      confirm=lambda gate: False)  # fmt: skip
    assert outcome.status == "declined"
    text = stored_receipt(world, outcome.trace_id)
    assert "nothing to take back: nothing was done" in text
