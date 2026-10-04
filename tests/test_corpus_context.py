"""Context assembly (Phase 5, deliverable 6): additive, extractive, and local_only by column."""

from vesper.memory.corpus.context import (
    INSTRUCTIONS,
    NOT_FOUND,
    PROMPT_VERSION,
    assemble,
    citation_problems,
    may_leave,
)
from vesper.memory.corpus.retrieve import Hit


def hit(n, *, local_only=False, sensitivity="NORMAL", text=None, page=None):
    return Hit(
        chunk_id=f"c{n}",
        source_path=f"C:/notes/file{n}.md",
        title=f"file{n}.md > Decisions",
        text=text or f"decision number {n}",
        locator={"page": page} if page else {},
        sensitivity=sensitivity,
        local_only=local_only,
        score=1.0 / n,
        bm25_rank=n,
        dense_rank=n,
        dense_distance=0.2,
    )


def test_the_question_is_sent_exactly_as_typed_after_the_excerpts():
    question = "what did I decide about the  WAL mode??"
    built = assemble(question, [hit(1), hit(2)], off_machine=True)
    system, excerpts, last = built.messages
    assert system["content"] == INSTRUCTIONS
    assert last == {"role": "user", "content": question}  # additive: never rewritten
    assert "[1] file1.md > Decisions" in excerpts["content"]
    assert "[2] file2.md > Decisions" in excerpts["content"]


def test_local_only_and_personal_chunks_never_go_off_the_machine():
    hits = [hit(1, local_only=True), hit(2, sensitivity="HIGH"), hit(3)]
    built = assemble("q", hits, off_machine=True)
    assert [h.chunk_id for h in built.used] == ["c3"]
    assert [h.chunk_id for h in built.withheld] == ["c1", "c2"]
    sent = " ".join(m["content"] for m in built.messages)
    assert "decision number 1" not in sent and "decision number 2" not in sent
    assert built.notes and "kept on this machine" in built.notes[0]
    assert not may_leave(hits[0]) and not may_leave(hits[1]) and may_leave(hits[2])


def test_on_this_machine_every_chunk_may_be_used():
    built = assemble("q", [hit(1, local_only=True), hit(2, sensitivity="CRITICAL")],
                     off_machine=False)  # fmt: skip
    assert len(built.used) == 2 and not built.withheld


def test_over_budget_excerpts_are_left_out_whole_never_cut():
    long = "x " * 2_000
    built = assemble("q", [hit(1), hit(2, text=long), hit(3)], off_machine=True,
                     budget_chars=500)  # fmt: skip
    assert [h.chunk_id for h in built.used] == ["c1", "c3"]
    assert [h.chunk_id for h in built.over_budget] == ["c2"]
    assert "[2] file3.md" in built.messages[1]["content"]  # renumbered, nothing truncated


def test_the_citation_carries_the_page():
    built = assemble("q", [hit(1, page=7)], off_machine=True)
    assert "[1] file1.md > Decisions (page 7)" in built.messages[1]["content"]


def test_the_trace_detail_holds_ids_never_text():
    built = assemble("q", [hit(1), hit(2, local_only=True)], off_machine=True)
    detail = built.as_trace_detail()
    assert detail == {"prompt": PROMPT_VERSION, "used": ["c1"], "withheld": 1, "over_budget": 0,
                      "off_machine": True, "chars": detail["chars"]}  # fmt: skip
    assert "decision" not in str(detail)


def test_citations_are_checked_against_the_excerpts_given():
    assert citation_problems("We chose SQLite [1]. It uses WAL [2].", used=2) == []
    assert citation_problems("It was decided [3].", used=2) == [
        "[3] is not one of the 2 excerpt(s) given"
    ]
    assert citation_problems(NOT_FOUND, used=2) == []
    assert "cites no excerpt" in citation_problems("We chose SQLite.", used=2)[0]
