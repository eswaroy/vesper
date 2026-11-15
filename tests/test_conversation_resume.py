"""Continuing an old conversation (2026-11-15, documents/ui-next-level-plan.md section 9): the
owner presses Continue on a past conversation, vesper writes one `conversation.resume` row, and
until the conversation lapses (30 quiet minutes) or a new one is started, the old conversation's
turns are this one's context, by the same rules as ever (only words a hosted model already had go
to one again). No approval, path or workspace is replayed: only words, as context."""

from resume_rows import NOW, answered, ran, resume, write
from vesper.memory import conversation_memory as memory
from vesper.memory import sqlite as db


def _read(path, *, now=NOW, entry_point="ui"):
    conn = db.connect(path, read_only=True)
    try:
        return memory.read(conn, entry_point, now)
    finally:
        conn.close()


def _assemble(path, *, now=NOW, local=False):
    conn = db.connect(path, read_only=True)
    try:
        return memory.assemble(conn, entry_point="ui", now=now, local=local,
                               settings=memory.Settings())  # fmt: skip
    finally:
        conn.close()


DAY = 86_400


def test_an_old_conversation_continued_is_this_conversations_turns(tmp_path):
    path = tmp_path / "traces.sqlite"
    old = answered("what is a b-tree", "A balanced search tree.", ts=NOW - 2 * DAY)
    later = answered("and a heap?", "A tree ordered by priority.", ts=NOW - 2 * DAY + 60)
    other = answered("weather words", "Rain.", ts=NOW - DAY)  # another, later conversation
    write(path, old, later, other, resume(later.id, ts=NOW - 30))
    found = _read(path)
    assert [t.question for t in found.current] == ["what is a b-tree", "and a heap?"]
    assert all(t.trace_id not in {old.id, later.id} for g in found.earlier for t in g)
    assert found.resumed == later.id
    context = _assemble(path)
    assert "A tree ordered by priority." in [m["content"] for m in context.pairs]


def test_turns_after_the_resume_follow_the_old_ones(tmp_path):
    path = tmp_path / "traces.sqlite"
    old = answered("what is a b-tree", "A balanced search tree.", ts=NOW - 2 * DAY)
    after = answered("how deep does it get?", "Logarithmic.", ts=NOW - 60)
    write(path, old, resume(old.id, ts=NOW - 120), after)
    found = _read(path)
    assert [t.question for t in found.current] == ["what is a b-tree", "how deep does it get?"]


def test_a_resume_lapses_after_thirty_quiet_minutes_and_ends_at_a_new_conversation(tmp_path):
    path = tmp_path / "traces.sqlite"
    old = answered("what is a b-tree", "A balanced search tree.", ts=NOW - 2 * DAY)
    write(path, old, resume(old.id, ts=NOW - memory.GAP_S - 10))
    assert _read(path).current == ()  # lapsed
    path2 = tmp_path / "traces2.sqlite"
    old2 = answered("what is a b-tree", "A balanced search tree.", ts=NOW - 2 * DAY)
    reset = ran("start a new conversation", "conversation", ts=NOW - 60)
    reset.executed = memory.RESET
    write(path2, old2, resume(old2.id, ts=NOW - 120), reset)
    assert _read(path2).current == ()  # a new conversation began after it


def test_only_words_a_hosted_model_already_had_go_to_one_again(tmp_path):
    path = tmp_path / "traces.sqlite"
    private = answered("my blood results", "Local answer.", ts=NOW - DAY, tier="local",
                       sensitivity="HIGH")  # fmt: skip
    write(path, private, resume(private.id, ts=NOW - 30))
    hosted = _assemble(path)
    assert hosted is None or all("blood" not in m["content"] for m in hosted.pairs)
    local = _assemble(path, local=True)
    assert any("blood" in m["content"] for m in local.pairs)


def test_a_follow_up_right_after_continuing_is_about_the_old_answer(tmp_path):
    path = tmp_path / "traces.sqlite"
    old = answered("explain b-trees", "A balanced search tree.", ts=NOW - DAY)
    write(path, old, resume(old.id, ts=NOW - 30))
    conn = db.connect(path, read_only=True)
    try:
        newest = memory.newest_answer(conn, "ui", NOW)
    finally:
        conn.close()
    assert newest is not None and newest.trace_id == old.id


def test_continuing_reads_the_old_conversation_back_to_its_start_and_no_further(tmp_path):
    path = tmp_path / "traces.sqlite"
    before = answered("a much older topic", "Old.", ts=NOW - 3 * DAY)
    first = answered("what is a b-tree", "A balanced search tree.", ts=NOW - 2 * DAY)
    second = answered("and a heap?", "Priority.", ts=NOW - 2 * DAY + 600)
    write(path, before, first, second)
    conn = db.connect(path, read_only=True)
    try:
        turns = memory.conversation_until(conn, second.id)
        assert [t.question for t in turns] == ["what is a b-tree", "and a heap?"]
        assert memory.conversation_until(conn, "f" * 32) == ()
    finally:
        conn.close()
