"""The triage labelling session (triage/session.py, top-tier C2): the owner labels the pool's
questions at their terminal, five keys a question, in an order that lets the heads train early;
the held-out split is never offered, and `vesper forget` reaches every file it writes.

Stores here are scratch ones with synthetic questions (VESPER_HOME is a temporary folder).
"""

import json

import pytest

from vesper.triage import session
from vesper.triage.labels import HEADS, validate_label
from vesper.triage.pool import BATCH_SIZE


def _item(split, batch, n):
    return {"trace_id": f"t-{split}-{batch}-{n}", "text_hash": f"{n:064x}"[-64:], "split": split,
            "batch": batch}  # fmt: skip


def _items():
    out = []
    n = 0
    for split, batches in (("train", 3), ("dev", 1), ("calibration", 1), ("heldout", 1)):
        for batch in range(1, batches + 1):
            for _ in range(3):
                n += 1
                out.append(_item(split, batch, n))
    return out


def test_the_queue_trains_scores_and_calibrates_first_and_never_offers_the_held_out_split():
    order = [(i["split"], i["batch"]) for i in session.queue(_items())]
    blocks = [order[k] for k in range(0, len(order), 3)]
    assert blocks == [("train", 1), ("dev", 1), ("calibration", 1), ("train", 2), ("train", 3)]
    assert all(split != "heldout" for split, _ in order)


def test_the_queue_leaves_out_what_is_labelled_skipped_or_forgotten():
    items = _items()
    done = {items[0]["text_hash"]}
    skipped = {items[1]["text_hash"]}
    tombstoned = [{"forgotten": True}, *items]
    left = session.queue(tombstoned, labelled=done, skipped=skipped)
    hashes = {i["text_hash"] for i in left}
    assert items[0]["text_hash"] not in hashes and items[1]["text_hash"] not in hashes
    assert items[2]["text_hash"] in hashes


def test_five_keys_make_one_label_for_every_head():
    kind, labels = session.parse("8 1 1 1 1")
    assert kind == "label"
    assert labels == {"task_type": "lookup", "domain": "programming", "complexity": "simple",
                      "needs_retrieval": "no", "expected_format": "short_answer"}  # fmt: skip
    assert session.parse("31322")[1] == {
        "task_type": "code", "domain": "programming", "complexity": "hard",
        "needs_retrieval": "yes", "expected_format": "prose",
    }  # fmt: skip
    assert validate_label({"text_hash": "0" * 64, "labels": labels}) == []


@pytest.mark.parametrize(
    "typed", ["", "8111", "811111", "0 1 1 1 1", "9 8 1 1 1", "a b c d e", "8 1 4 1 1"]
)
def test_anything_else_is_asked_again_with_why(typed):
    kind, why = session.parse(typed)
    assert kind == "again" and why


@pytest.mark.parametrize(
    "typed,kind", [("s", "skip"), ("<", "back"), ("?", "help"), ("q", "quit"), (" Q ", "quit")]
)
def test_the_other_keys(typed, kind):
    assert session.parse(typed)[0] == kind


def test_the_help_lists_every_value_of_every_head_by_its_key():
    for head, values in HEADS.items():
        for number, value in enumerate(values, start=1):
            assert f"{number} {value}" in session.HELP, (head, value)


def _run(items, keys, texts=None):
    written, skips, said = [], [], []
    keys = iter(keys)
    counts = session.label_session(
        items,
        text_of=lambda trace: (texts or {}).get(trace, f"question {trace}"),
        ask=lambda prompt: next(keys),
        say=said.append,
        write_label=written.append,
        write_skip=skips.append,
        today="2026-11-29",
    )
    return counts, written, skips, "\n".join(said)


def test_a_session_writes_each_label_as_it_is_given_and_can_go_back_and_stop():
    items = session.queue(_items())[:4]
    counts, written, skips, said = _run(items, ["?", "x", "81111", "s", "<", "21111", "q"])
    assert counts == {"labelled": 2, "skipped": 0, "left": 2}
    assert [w["text_hash"] for w in written] == [items[0]["text_hash"], items[1]["text_hash"]]
    assert written[1]["labels"]["task_type"] == "write"
    assert skips == [items[1]["text_hash"]]  # skipped, then labelled after going back
    assert all(w["schema"] == "triage-labels-1" and w["labelled"] == "2026-11-29" for w in written)
    assert "question t-train-1-1" in said
    assert "dev" not in said.lower().split("question")[0]  # the split is never shown


def test_a_question_forgotten_since_the_pool_was_built_is_passed_over():
    items = session.queue(_items())[:2]
    texts = {items[0]["trace_id"]: None}
    counts, written, _, said = _run(items, ["81111"], texts={**texts})
    assert [w["text_hash"] for w in written] == [items[1]["text_hash"]]
    assert counts["labelled"] == 1


def test_the_latest_word_on_a_question_wins_and_a_later_skip_withdraws_its_label():
    rows = [
        {"text_hash": "a" * 64, "labels": {"task_type": "code"}},
        {"text_hash": "b" * 64, "labels": {"task_type": "write"}},
        {"text_hash": "a" * 64, "labels": {"task_type": "debug"}},
        {"text_hash": "c" * 64, "labels": {"task_type": "plan"}},
        {"text_hash": "c" * 64, "skip": True},
    ]
    labels, skipped = session.latest(rows)
    assert [r["labels"]["task_type"] for r in labels] == ["write", "debug"]
    assert skipped == {"c" * 64}


# ------------------------------------------------------------------ the command
def _store(tmp_path, monkeypatch, n=12):
    from vesper.memory.traces import TraceRecord, TraceWriter, default_db_path, request_hash
    from vesper.safety.redaction import Redactor

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    with TraceWriter(default_db_path()) as writer:
        for k in range(n):
            text = f"synthetic question number {k}"
            record = TraceRecord(entry_point="import:claude", is_bootstrap=True, raw_text=text,
                                 text_hash=request_hash(text, Redactor()))  # fmt: skip
            writer.submit(record)
        writer.flush()


def test_labelling_is_the_owners_and_refuses_without_a_terminal(tmp_path, monkeypatch, capsys):
    from vesper.cli.main import main

    _store(tmp_path, monkeypatch)
    assert main(["triage", "label"]) == 2
    assert "Nothing was shown" in capsys.readouterr().err
    assert not (tmp_path / "data" / "triage").exists()


def test_the_command_builds_the_pool_once_then_labels_and_train_reads_the_labels(
    tmp_path, monkeypatch, capsys
):
    from vesper.cli import triage as triage_cli
    from vesper.cli.main import main

    _store(tmp_path, monkeypatch)
    monkeypatch.setattr(triage_cli, "_at_a_terminal", lambda: True)
    keys = iter(["81111", "31111", "q"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(keys))
    assert main(["triage", "label"]) == 0
    out = capsys.readouterr().out
    assert "Labelled 2 this time" in out
    folder = tmp_path / "data" / "triage"
    assert (folder / "pool.json").is_file()
    lines = (folder / "labels-session.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and all("synthetic" not in line for line in lines)  # no words
    assert main(["triage", "status"]) == 0
    assert "labels: 2" in capsys.readouterr().out


def test_forget_reaches_the_triage_folder():
    from vesper.cli import lifecycle

    places = lifecycle._places()
    assert places["triage"] in lifecycle._private_dirs(places)


def test_forget_leaves_a_pool_the_commands_still_read(tmp_path, monkeypatch, capsys):
    from vesper.cli.main import main
    from vesper.safety.retention import _remove_mentions

    _store(tmp_path, monkeypatch)
    assert main(["triage", "pool"]) == 0
    capsys.readouterr()
    pool = tmp_path / "data" / "triage" / "pool.json"
    first = json.loads(pool.read_text(encoding="utf-8"))["items"][0]
    assert _remove_mentions(pool, {first["trace_id"]}) == 1
    assert main(["triage", "batch", first["split"], str(first["batch"])]) == 0
    assert main(["triage", "status"]) == 0
    assert BATCH_SIZE == 200


def test_forget_takes_a_question_out_of_the_label_log_and_the_batch_file(tmp_path):
    """Fails if forget's cleaner passes over .jsonl files (the label log, a batch's words)."""
    from types import SimpleNamespace

    from vesper.safety.retention import _remove_private_copies

    folder = tmp_path / "triage"
    folder.mkdir()
    gone, kept = "a" * 64, "b" * 64
    log = folder / "labels-session.jsonl"
    rows = [{"text_hash": gone, "labels": {"task_type": "code"}}, {"text_hash": kept, "skip": True}]
    log.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    batch = folder / "batch-train-1.jsonl"
    batch.write_text(json.dumps({"text_hash": gone, "text": "the words", "labels": {}}) + "\n",
                     encoding="utf-8")  # fmt: skip
    report = SimpleNamespace(derived_slice_entries=[], private_mentions={})
    _remove_private_copies([("trace-1", gone)], [folder], [], report)
    assert gone not in log.read_text(encoding="utf-8") and kept in log.read_text(encoding="utf-8")
    assert "the words" not in batch.read_text(encoding="utf-8")
    assert report.private_mentions == {str(log): 1, str(batch): 1}
