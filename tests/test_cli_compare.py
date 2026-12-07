"""`vesper compare` and `vesper models`: your own picks are how a model gets chosen.

Every call is a fake HTTP transport, so nothing leaves the machine. What is checked is the
part that would quietly ruin the measurement if wrong: the answers really are shown without
names and in a shuffled order, the verdict lands on the right trace, a repeat of the same
question is not recorded as the person re-asking, and a private question reaches no model.
"""

import io
import sys
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, status, vault_with_keys
from vesper.cli import ask as ask_cli
from vesper.cli import compare as compare_cli
from vesper.cli import models as models_cli
from vesper.cli import secrets as secrets_cli
from vesper.cli.main import main
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate

QUESTION = "explain write-ahead logging"


class Reverse:
    """A shuffle that is not random: the order flips, so who is 'A' is known."""

    def shuffle(self, items):
        items.reverse()


@pytest.fixture
def parts(tmp_path):
    vault = vault_with_keys()
    gate = EgressGate(vault.redactor())
    with (
        TraceWriter(tmp_path / "traces.sqlite", redactor=gate.redactor) as writer,
        TraceStore(writer.db_path) as store,
    ):
        yield SimpleNamespace(writer=writer, store=store, gate=gate, vault=vault, entry_point="cli")


def compare(parts, capsys, *answer, routes=None, models=None, question=QUESTION):
    """Run one comparison; return (exit code, what was on screen when the pick was asked)."""
    recorder = Recorder(
        routes or {GEMINI_HOST: ok("a careful explanation"), GROQ_HOST: ok("a terse explanation")}
    )
    on_screen = []

    def read(prompt):
        on_screen.append(capsys.readouterr().out + prompt)
        return answer[0] if answer else ""

    with recorder.client() as client:
        code = compare_cli.compare_in_session(
            parts, question, client=client, read=read, models=models, rng=Reverse()
        )
    parts.writer.flush()
    return code, on_screen, recorder


def traces(parts):
    return {
        row["executed"]: row
        for row in (parts.store.get(t) for t in parts.store.ids_for_entry_point("cli"))
        if row["parent_id"] is None
    }


# ------------------------------------------------------------------ choosing the models
def test_by_default_every_pinned_model_takes_part_in_order():
    assert [c.name for c in compare_cli.parse_models(None)] == ["gemini", "groq"]


def test_with_names_an_exact_model_and_never_changes_the_default():
    (config,) = compare_cli.parse_models(["groq:openai/gpt-oss-20b"])
    assert config.model == "openai/gpt-oss-20b" and config.name == "groq"
    from vesper.core.provider_config import GROQ

    assert GROQ.model == "openai/gpt-oss-120b"  # trying a model here pins nothing


@pytest.mark.parametrize("spec", ["gemini:gemini-flash-latest", "groq:Some-LATEST"])
def test_an_alias_is_refused_because_it_would_change_which_model_answers(spec):
    with pytest.raises(ValueError, match="alias"):
        compare_cli.parse_models([spec])


def test_an_unknown_provider_and_too_many_models_are_refused():
    with pytest.raises(ValueError, match="not a provider"):
        compare_cli.parse_models(["nonesuch"])
    with pytest.raises(ValueError, match="at most"):
        compare_cli.parse_models(["groq", "gemini", "groq", "gemini", "groq"])


# ------------------------------------------------------------------ the blind comparison
def test_answers_are_shown_by_letter_only_and_named_after_the_pick(parts, capsys):
    code, screen, _ = compare(parts, capsys, "A")
    assert code == 0
    before_pick = screen[0]
    assert "===== Answer A =====" in before_pick and "===== Answer B =====" in before_pick
    assert "gemini" not in before_pick.lower() and "groq" not in before_pick.lower()
    assert before_pick.index("a terse explanation") < before_pick.index("a careful explanation")
    revealed = capsys.readouterr().out
    assert "A: groq/openai/gpt-oss-120b" in revealed  # Reverse() put groq first
    assert "B: gemini/gemini-3.5-flash-lite" in revealed
    assert "<- your pick" in revealed


def test_the_verdict_lands_on_the_trace_of_the_answer_that_was_picked(parts, capsys):
    compare(parts, capsys, "A")  # A was groq
    rows = traces(parts)
    groq = rows["groq/openai/gpt-oss-120b"]["implicit_signals"]["compare"]
    gemini = rows["gemini/gemini-3.5-flash-lite"]["implicit_signals"]["compare"]
    assert groq["result"] == "win" and gemini["result"] == "loss"
    assert groq["id"] == gemini["id"]
    assert groq["against"] == ["gemini/gemini-3.5-flash-lite"]


def test_about_the_same_is_recorded_as_a_tie_on_both(parts, capsys):
    compare(parts, capsys, "t")
    results = {r["implicit_signals"]["compare"]["result"] for r in traces(parts).values()}
    assert results == {"tie"}


@pytest.mark.parametrize("pick", ["", "s", "skip", "Z"])
def test_skipping_or_a_bad_letter_records_no_verdict(parts, capsys, pick):
    code, _, _ = compare(parts, capsys, pick)
    assert code == 0
    assert "No verdict recorded" in capsys.readouterr().out
    assert all("compare" not in (r["implicit_signals"] or {}) for r in traces(parts).values())


def test_asking_the_same_question_of_each_model_is_not_a_re_ask(parts, capsys):
    compare(parts, capsys, "A")
    for row in traces(parts).values():
        assert "re_asked" not in (row["implicit_signals"] or {})


def test_every_call_is_traced_as_one_session(parts, capsys):
    compare(parts, capsys, "A")
    first, second = traces(parts).values()
    assert first["session_id"] == second["session_id"]
    assert first["raw_text"] == second["raw_text"] == QUESTION


# ------------------------------------------------------------------ what must not happen
def test_a_private_question_reaches_no_model(parts, capsys):
    code, _, recorder = compare(
        parts,
        capsys,
        "A",
        question="my card number is 4111 1111 1111 1111 please explain it",
        routes={GEMINI_HOST: ok("x"), GROQ_HOST: ok("y")},
    )
    assert code == 2
    assert recorder.requests == []
    assert "Nothing left this machine" in capsys.readouterr().out


def test_with_one_model_down_there_is_nothing_to_compare(parts, capsys):
    code, screen, _ = compare(
        parts, capsys, "A", routes={GEMINI_HOST: status(503, b"down"), GROQ_HOST: ok("only me")}
    )
    assert code == 1
    assert screen == []  # nobody was asked to pick between one answer
    assert "nothing to compare" in capsys.readouterr().out


def test_an_alias_given_to_a_running_comparison_stops_before_any_call(parts, capsys):
    code, _, recorder = compare(parts, capsys, "A", models=["gemini:gemini-flash-latest"])
    assert code == 2 and recorder.requests == []


# ------------------------------------------------------------------ reading the picks back
def test_the_store_returns_one_row_per_judged_answer(parts, capsys):
    compare(parts, capsys, "A")
    compare(parts, capsys, "B", question="what is a b-tree")
    rows = parts.store.compare_results()
    assert len(rows) == 4
    assert {row["result"] for row in rows} == {"win", "loss"}
    assert len({row["compare_id"] for row in rows}) == 2


def test_results_count_wins_per_model_and_admit_when_it_is_too_early_to_say():
    rows = [
        {"executed": "groq/x", "result": "win", "compare_id": "c1", "latency_ms_total": 2000},
        {"executed": "gemini/y", "result": "loss", "compare_id": "c1", "latency_ms_total": 1000},
        {"executed": "groq/x", "result": "tie", "compare_id": "c2", "latency_ms_total": 4000},
        {"executed": "gemini/y", "result": "tie", "compare_id": "c2", "latency_ms_total": 3000},
    ]
    text = models_cli.summarise(rows)
    assert "across 2 comparison(s)" in text
    assert "That is 2 comparison(s)" in text and "noise" in text
    groq_line = next(line for line in text.splitlines() if line.strip().startswith("groq/x"))
    assert groq_line.split()[1:5] == ["2", "1", "0", "1"]  # answers, picked, lost, tied
    assert "3.0 s" in groq_line  # median of 2 s and 4 s


def test_with_no_picks_yet_it_says_how_to_start():
    assert 'vesper compare "' in models_cli.summarise([])


# ------------------------------------------------------------------ the commands
@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    vault = vault_with_keys()
    monkeypatch.setattr(secrets_cli, "vault_factory", lambda: vault)
    return tmp_path


def at_a_terminal(monkeypatch, text=""):
    stdin = io.StringIO(text)
    stdin.isatty = lambda: True
    monkeypatch.setattr(sys, "stdin", stdin)


def test_compare_needs_a_question_and_a_terminal(home, capsys):
    assert main(["compare"]) == 2
    assert "nothing to ask" in capsys.readouterr().err
    assert main(["compare", QUESTION]) == 2  # pytest's stdin is not a terminal
    assert "needs a terminal" in capsys.readouterr().err


def test_compare_refuses_an_alias_before_anything_is_sent(home, monkeypatch, capsys):
    at_a_terminal(monkeypatch)
    recorder = Recorder({GEMINI_HOST: ok("x"), GROQ_HOST: ok("y")})
    monkeypatch.setattr(ask_cli, "http_client_factory", recorder.client)
    assert main(["compare", "--with", "gemini:gemini-flash-latest", QUESTION]) == 2
    assert "alias" in capsys.readouterr().err
    assert recorder.requests == []


def test_compare_end_to_end_records_the_pick(home, monkeypatch, capsys):
    at_a_terminal(monkeypatch)
    recorder = Recorder({GEMINI_HOST: ok("one answer"), GROQ_HOST: ok("another answer")})
    monkeypatch.setattr(ask_cli, "http_client_factory", recorder.client)
    monkeypatch.setattr("builtins.input", lambda prompt="": "t")
    assert main(["compare", QUESTION]) == 0
    assert "Recorded." in capsys.readouterr().out
    with TraceStore(home / "data" / "traces.sqlite") as store:
        assert len(store.compare_results()) == 2


def test_models_lists_each_provider_and_whether_its_key_is_stored(home, capsys):
    assert main(["models"]) == 0
    out = capsys.readouterr().out
    assert "gemini-3.5-flash-lite" in out and "openai/gpt-oss-120b" in out
    assert out.count("key: stored") == 2
    assert "accepts NORMAL only" in out


def test_models_names_the_command_that_stores_a_missing_key(home, monkeypatch, capsys):
    from fakes import InMemoryBackend
    from vesper.safety.secrets import SecretsVault

    empty = SecretsVault(InMemoryBackend())
    monkeypatch.setattr(secrets_cli, "vault_factory", lambda: empty)
    main(["models"])
    assert "MISSING: vesper secrets set gemini_api_key" in capsys.readouterr().out


def test_models_results_with_nothing_judged_yet(home, capsys):
    with TraceWriter(redactor=Redactor()) as writer:
        writer.submit(TraceRecord(entry_point="cli", raw_text="hi"))
    assert main(["models", "--results"]) == 0
    assert "No comparisons yet" in capsys.readouterr().out


# ------------------------------------------------------------------ --history
def test_history_groups_each_comparison_newest_first_in_the_order_seen(parts, capsys):
    compare(parts, capsys, "A")  # Reverse: A is groq's answer
    compare(parts, capsys, "T", question="what is a b-tree")
    history = parts.store.compare_history()
    assert [entry["question"] for entry in history] == ["what is a b-tree", QUESTION]
    first = history[1]
    assert [a["executed"].split("/")[0] for a in first["answers"]] == ["groq", "gemini"]
    assert [a["text"] for a in first["answers"]] == ["a terse explanation", "a careful explanation"]
    assert [a["result"] for a in first["answers"]] == ["win", "loss"]
    assert {a["result"] for a in history[0]["answers"]} == {"tie"}
    assert parts.store.compare_history(limit=1) == history[:1]


def test_a_skipped_comparison_is_not_in_the_history(parts, capsys):
    compare(parts, capsys, "")
    assert parts.store.compare_history() == []


def test_history_text_names_the_pick_and_each_answers_author():
    history = [
        {"id": "c1", "ts": 1_790_000_000.0, "question": QUESTION, "answers": [
            {"executed": "groq/x", "text": "terse", "latency_ms_total": 6000, "result": "win"},
            {"executed": "gemini/y", "text": None, "latency_ms_total": 12100, "result": "loss"},
        ]},
    ]  # fmt: skip
    text = compare_cli.format_history(history, total=23)
    assert "(1 of 23;" in text and "you picked groq/x" in text
    assert "--- Answer A: groq/x  (6.0 s)  your pick\nterse" in text
    assert "--- Answer B: gemini/y  (12.1 s)  not picked" in text
    assert "(this answer's text was not stored)" in text


def test_compare_history_end_to_end_reads_only(home, monkeypatch, capsys):
    at_a_terminal(monkeypatch)
    recorder = Recorder({GEMINI_HOST: ok("one answer"), GROQ_HOST: ok("another answer")})
    monkeypatch.setattr(ask_cli, "http_client_factory", recorder.client)
    monkeypatch.setattr("builtins.input", lambda prompt="": "a")
    assert main(["compare", QUESTION]) == 0
    capsys.readouterr()
    with TraceStore(home / "data" / "traces.sqlite") as store:
        rows_before = len(store.ids_for_entry_point("cli"))
    assert main(["compare", "--history"]) == 0
    out = capsys.readouterr().out
    assert QUESTION in out and "one answer" in out and "another answer" in out
    assert "your pick" in out and "not picked" in out
    with TraceStore(home / "data" / "traces.sqlite") as store:
        assert len(store.ids_for_entry_point("cli")) == rows_before  # nothing written
    assert main(["models", "--results"]) == 0
    assert "vesper compare --history" in capsys.readouterr().out


def test_history_takes_no_question_and_says_how_to_start(home, capsys):
    assert main(["compare", "--history", QUESTION]) == 2
    assert "takes no question" in capsys.readouterr().err
    assert main(["compare", "--history", "--last", "-1"]) == 2
    assert main(["compare", "--history"]) == 0
    assert "No judged comparisons yet" in capsys.readouterr().out
