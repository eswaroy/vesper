"""The interactive prompt: one front door, warm, and it remembers what it could not do.

The shell is `run_request` behind a read loop, so these tests script the person's side (a
fake `read`) and check what reaches the trace store: the entry point, the outcome, the wish
list, undo and ratings. No network, no real Recycle Bin, no real store.
"""

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.cli.main import main
from vesper.cli.request import WISH_NOTE
from vesper.cli.session import Session
from vesper.cli.shell import Shell
from vesper.core.executor import Executor
from vesper.memory.traces import TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.safety.undo import UndoJournal

QUESTION = "what is write-ahead logging in SQLite"
UNKNOWN_WISH = "book a table at an italian restaurant"
ERROR_TEXT = "ModuleNotFoundError: No module named 'pandas'"


class Script:
    """Stands in for `input`: hands back the scripted lines, then behaves like Ctrl+D."""

    def __init__(self, *lines):
        self.lines = list(lines)
        self.prompts = []

    def __call__(self, prompt=""):
        self.prompts.append(prompt)
        if not self.lines:
            raise EOFError
        return self.lines.pop(0)


class NoOneToChoose:
    path = "clarify"

    def choose(self, text, candidates):
        return None


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


@pytest.fixture
def session(registry, tmp_path):
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=Redactor()) as writer,
        TraceStore(writer.db_path) as store,
        UndoJournal(tmp_path / "undo") as journal,
    ):
        yield Session(
            registry,
            RealisticEmbedder(),
            Executor(runs_root=tmp_path / "runs"),
            writer,
            store,
            EgressGate(Redactor()),
            journal,
            None,
            "shell",
        )


def make_shell(session, *lines, ask_model=None):
    script = Script(*lines)
    shell = Shell(session, read=script, disambiguator=NoOneToChoose(), ask_model=ask_model)
    return shell, script


def latest(session):
    session.writer.flush()
    return session.store.latest_request("shell")


# ------------------------------------------------------------------ the loop
def test_a_request_takes_the_same_path_and_is_traced_as_the_shell(session, capsys):
    shell, _ = make_shell(session, ERROR_TEXT)
    assert shell.run() == 0
    row = latest(session)
    assert row["entry_point"] == "shell"
    assert row["matched_capability"] == "env.diagnose_error"
    assert row["outcome"] == "executed"
    assert row["executed"].startswith("env.diagnose_error@")
    assert row["verifier_score"] == 1.0


def test_blank_lines_are_ignored_and_exit_leaves(session, capsys):
    shell, script = make_shell(session, "", "   ", ":exit", ERROR_TEXT)
    assert shell.run() == 0
    assert latest(session) is None  # nothing after :exit ran
    assert script.lines == [ERROR_TEXT]


@pytest.mark.parametrize("word", ["exit", "quit", ":q", ":QUIT"])
def test_every_way_of_leaving_leaves(session, word):
    assert make_shell(session)[0].handle(word) is False


def test_end_of_input_leaves_cleanly(session):
    shell, _ = make_shell(session)
    assert shell.run() == 0


def test_help_lists_the_commands_and_an_unknown_one_says_so(session, capsys):
    shell, _ = make_shell(session, ":help", ":wat")
    shell.run()
    out = capsys.readouterr().out
    assert ":undo" in out and ":gaps" in out and ":compare" in out
    assert "I do not know :wat" in out


def test_ctrl_c_at_the_prompt_stays_in_the_shell(session, capsys):
    class Interrupts(Script):
        def __call__(self, prompt=""):
            if not self.prompts:
                self.prompts.append(prompt)
                raise KeyboardInterrupt
            return super().__call__(prompt)

    shell = Shell(session, read=Interrupts(":exit"), disambiguator=NoOneToChoose())
    assert shell.run() == 0
    assert ":exit or Ctrl+D leaves" in capsys.readouterr().out


# ------------------------------------------------------------------ what it could not do
def test_a_request_nothing_does_is_noted_on_the_wish_list(session, capsys):
    shell, _ = make_shell(session, UNKNOWN_WISH)
    shell.run()
    captured = capsys.readouterr()
    assert "Nothing here does that" in captured.out
    assert WISH_NOTE in captured.err
    row = latest(session)
    assert row["outcome"] == "no_capability" and row["entry_point"] == "shell"
    assert [r["raw_text"] for r in session.store.unmet_requests()] == [UNKNOWN_WISH]


def test_gaps_shows_it_without_leaving_the_prompt(session, capsys):
    shell, _ = make_shell(session, UNKNOWN_WISH, ":gaps")
    shell.run()
    out = capsys.readouterr().out
    assert "Wish list" in out and UNKNOWN_WISH in out
    assert "via shell" in out


def test_gaps_with_days_only_reads_that_window(session, capsys):
    shell, _ = make_shell(session, UNKNOWN_WISH, ":gaps 7")
    shell.run()
    assert "the last 7 days" in capsys.readouterr().out


def model_session_answerer(recorder, shown):
    from fakes import vault_with_keys
    from vesper.core.model_registry import ladder
    from vesper.core.orchestrator import ModelAnswerer

    return ModelAnswerer(ladder(), vault_with_keys(), recorder.client(), shown.append)


def test_a_question_no_tool_answers_is_answered_by_a_model(session, capsys):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    shown = []
    recorder = Recorder({GEMINI_HOST: ok("WAL writes changes to a log first."), GROQ_HOST: ok("x")})
    shell = Shell(session, read=Script(QUESTION), disambiguator=NoOneToChoose(),
                  answerer=model_session_answerer(recorder, shown))  # fmt: skip
    shell.run()
    assert "".join(shown) == "WAL writes changes to a log first."
    row = latest(session)
    assert row["route"] == "model" and row["outcome"] == "answered"
    assert row["executed"] == "gemini/gemini-3.5-flash-lite"
    assert "a model answered" in capsys.readouterr().err
    assert session.store.unmet_requests() == []  # answered, so not on the wish list


def test_an_instruction_no_tool_does_is_never_sent_to_a_model(session, capsys):
    from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok

    recorder = Recorder({GEMINI_HOST: ok("never"), GROQ_HOST: ok("never")})
    shell = Shell(session, read=Script(UNKNOWN_WISH), disambiguator=NoOneToChoose(),
                  answerer=model_session_answerer(recorder, []))  # fmt: skip
    shell.run()
    assert recorder.requests == []
    row = latest(session)
    assert row["route"] == "wish" and row["outcome"] == "no_capability"
    assert WISH_NOTE in capsys.readouterr().err


def test_with_the_vault_locked_a_question_says_why_it_was_not_answered(session, capsys):
    shell, _ = make_shell(session, QUESTION)  # the session has no vault
    shell.run()
    row = latest(session)
    assert row["route"] == "model" and row["outcome"] == "no_capability"
    assert "a model would answer this, but none is available here" in row["outcome_reason"]


def test_ask_command_goes_straight_to_a_model(session, capsys):
    asked = []
    shell, _ = make_shell(session, ":ask what is a b-tree", ask_model=asked.append)
    shell.run()
    assert asked == ["what is a b-tree"]


def test_ask_without_a_question_says_how(session, capsys):
    shell, _ = make_shell(session, ":ask")
    shell.run()
    assert "Usage: :ask" in capsys.readouterr().out


# ------------------------------------------------------------------ rating
def test_good_and_bad_rate_the_last_request(session, capsys):
    shell, _ = make_shell(session, ERROR_TEXT, ":good", ":bad")
    shell.run()
    row = latest(session)
    assert row["explicit_feedback"] == -1  # the later verdict stands
    assert "Rated bad" in capsys.readouterr().out


def test_rating_with_nothing_to_rate_says_so(session, capsys):
    shell, _ = make_shell(session, ":good")
    shell.run()
    assert "Nothing to rate yet" in capsys.readouterr().out


# ------------------------------------------------------------------ undo, numbered
@pytest.fixture
def two_operations(session, tmp_path):
    files = tmp_path / "files"
    files.mkdir()
    (files / "a.pdf").write_bytes(b"a")
    session.journal.make_dir("op-1", files / "PDF")
    session.journal.move("op-1", files / "a.pdf", files / "PDF" / "a.pdf")
    session.journal.make_dir("op-2", files / "Other")
    return files


def test_undo_list_is_numbered_and_says_what_each_did(session, two_operations, capsys):
    shell, _ = make_shell(session, ":undo list")
    shell.run()
    out = capsys.readouterr().out
    assert " 1  op-2" in out and " 2  op-1" in out
    assert "made folder Other" in out and "made folder PDF" in out


def test_undo_reverses_the_last_operation_after_a_yes(session, two_operations, capsys):
    shell, _ = make_shell(session, ":undo", "y")
    shell.run()
    assert not (two_operations / "Other").exists()
    assert (two_operations / "PDF" / "a.pdf").exists()  # the earlier operation is untouched
    assert "Undid 1 of 1 change(s)." in capsys.readouterr().out
    assert latest(session)["entry_point"] == "shell"


def test_undo_declined_changes_nothing(session, two_operations):
    shell, _ = make_shell(session, ":undo", "n")
    shell.run()
    assert (two_operations / "Other").exists()


def test_undo_by_number_reaches_an_earlier_task(session, two_operations, capsys):
    shell, _ = make_shell(session, ":undo 2", "y")
    shell.run()
    assert (two_operations / "a.pdf").exists() and not (two_operations / "PDF").exists()
    assert (two_operations / "Other").exists()  # the later task is left alone


def test_undo_with_a_number_out_of_range_says_so(session, two_operations, capsys):
    shell, _ = make_shell(session, ":undo 9")
    shell.run()
    assert "There is no operation 9" in capsys.readouterr().out
    assert (two_operations / "Other").exists()


def test_undo_with_something_that_is_not_a_number_shows_usage(session, capsys):
    shell, _ = make_shell(session, ":undo banana")
    shell.run()
    assert "Usage: :undo" in capsys.readouterr().out


# ------------------------------------------------------------------ the command line
def test_plain_vesper_without_a_terminal_still_prints_help(capsys):
    assert main([]) == 0  # pytest's stdin is not a terminal
    assert "Personal capability router" in capsys.readouterr().out


def test_the_shell_command_needs_a_terminal(capsys):
    assert main(["shell"]) == 2
    assert "needs a terminal" in capsys.readouterr().out


# ------------------------------------------------------------------ :why (Phase 4)
def test_why_explains_the_last_request_from_its_trace(session, capsys):
    shell, _ = make_shell(session, ERROR_TEXT, ":why")
    assert shell.run() == 0
    out = capsys.readouterr().out
    assert "RESOLUTION" in out and "env.diagnose_error" in out
    assert "exact trigger for env.diagnose_error" in out  # the stored reason, not a re-run
    assert f"TRACE    {shell.last_trace}" in out


def test_why_before_any_request_says_so(session, capsys):
    shell, _ = make_shell(session, ":why")
    assert shell.run() == 0
    assert "Nothing to explain yet" in capsys.readouterr().out


# ------------------------------------------------------------------ :briefing (2026-10-04)
def test_briefing_reads_only_this_sessions_own_store(session, capsys):
    """Never the real repo's data/, whatever VESPER_HOME happens to be in this process."""
    shell, _ = make_shell(session, ":briefing")
    assert shell.run() == 0
    out = capsys.readouterr().out
    assert "Nothing since" in out
    data = session.store.db_path.parent
    assert (data / "jobs").is_dir() and (data / "triggers").is_dir()  # this session's own
