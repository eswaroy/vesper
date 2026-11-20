"""The page's Memory and Library (api/spaces.py, the page plan's UI4, 2026-11-15): read from
each store's own code, a waiting line decided only by the owner on the laptop, a private fact or
an unanswered question withheld on the phone, and nothing made by looking."""

from types import SimpleNamespace

import pytest


@pytest.fixture(autouse=True)
def scratch_home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("VESPER_HOME", str(home))
    return home


def _fact(text, *, sensitivity="NORMAL", **kept):
    from vesper.memory.facts import FactStore

    with FactStore() as store:
        return store.add(text, sensitivity=sensitivity, model="test", vector=[0.0] * 4, **kept)


def _waiting(statement, category="tool"):
    from vesper.memory import profile

    line = SimpleNamespace(statement=statement, category=category, evidence=statement.lower(),
                           key="", local_only=False)  # fmt: skip
    with profile.ProfileStore() as store:
        return store.propose(line, "")


def test_looking_makes_no_store(scratch_home):
    from vesper.api import spaces

    assert spaces.memory() == {"waiting": [], "accepted": [], "rejected": [], "review_here": True,
                               "counts": {"waiting": 0, "accepted": 0, "rejected": 0}}  # fmt: skip
    assert spaces.library()["empty"] is True
    assert not (scratch_home / "data" / "memory").exists()  # nothing created by a read


def test_memory_shows_facts_and_waiting_lines_and_the_phone_never_a_private_one():
    """The Memory board: lines To review, Accepted, Rejected, each with the words it came from,
    where it is used and how long it is kept."""
    from vesper.api import spaces

    _fact("I prefer reports as markdown")
    _fact("my blood pressure is high", sensitivity="HIGH", local_only=True)
    _waiting("I use VS Code for Python")
    laptop = spaces.memory(typed=lambda trace: 1_800_000_000.0)
    assert [f["text"] for f in laptop["accepted"]] == [
        "I prefer reports as markdown", "my blood pressure is high"
    ]  # fmt: skip
    private = laptop["accepted"][1]
    assert private["personal"] and "on this machine only" in private["used_in"]
    assert laptop["accepted"][0]["used_in"] == "Every conversation"
    assert laptop["accepted"][0]["kept"] == "Until you change it"
    (line,) = laptop["waiting"]
    assert (
        line["statement"] == "I use VS Code for Python"
        and line["quote"] == "i use vs code for python"
    )
    assert line["typed_at"] == 1_800_000_000.0 and line["conflict"] is None
    assert laptop["counts"] == {"waiting": 1, "accepted": 2, "rejected": 0}
    phone = spaces.memory(phone=True)
    assert phone["accepted"][1]["text"] == "a personal fact" and phone["accepted"][1]["withheld"]
    assert phone["accepted"][1]["quote"] == ""
    assert phone["waiting"] == [] and phone["counts"]["waiting"] == 1 and not phone["review_here"]


def test_a_waiting_line_that_would_replace_an_accepted_one_says_so():
    from vesper.api import spaces
    from vesper.memory import profile

    _fact("Your home city is Vijayawada", fact_key="home.city")
    line = SimpleNamespace(statement="Your home city is Hyderabad", category="location",
                           evidence="I live in Hyderabad", key="home.city",
                           local_only=False)  # fmt: skip
    with profile.ProfileStore() as store:
        store.propose(line, "")
    (waiting,) = spaces.memory()["waiting"]
    assert waiting["conflict"]["text"] == "Your home city is Vijayawada"


def test_a_rejected_line_can_be_taken_back_and_waits_again():
    from vesper.api import spaces

    number = _waiting("I work on vesper", "work")
    rows = []
    assert (
        spaces.review({"number": number, "decision": "reject"}, record=lambda *r: rows.append(r))[0]
        == 200
    )
    assert [r["statement"] for r in spaces.memory()["rejected"]] == ["I work on vesper"]
    code, said = spaces.review(
        {"number": number, "decision": "reopen"}, record=lambda *r: rows.append(r)
    )
    assert code == 200 and said["waiting_count"] == 1
    assert [w["statement"] for w in spaces.memory()["waiting"]] == ["I work on vesper"]
    assert rows == [("reject", number, None), ("reopen", number, None)]
    again = spaces.review(
        {"number": number, "decision": "reopen"}, record=lambda *r: rows.append(r)
    )
    assert again[0] == 409  # only a rejected line is taken back here


def test_a_waiting_line_is_kept_in_the_owners_words_rejected_once_and_traced(monkeypatch):
    from vesper.api import spaces
    from vesper.memory import maintenance

    written = []

    def write(words, **kept):  # the fact store's own writer, without loading an embedder
        written.append((words, kept["origin"]))
        return {"fact_id": 7}

    monkeypatch.setattr(maintenance, "write", write)
    one, two = _waiting("I use VS Code for Python"), _waiting("I work on vesper", "work")
    rows = []

    def record(*row):
        rows.append(row)

    body = {"number": one, "decision": "edit", "text": "I write Python in VS Code"}
    assert spaces.review(body, record=record) == (
        200, {"said": "Accepted: used from now on (fact 7).", "fact": 7, "waiting_count": 1}
    )  # fmt: skip
    assert written == [("I write Python in VS Code", "owner_reviewed")]
    code, said = spaces.review({"number": two, "decision": "reject"}, record=record)
    assert code == 200 and said["waiting_count"] == 0
    assert rows == [("edit", one, 7), ("reject", two, None)]  # one content-free row each
    again = spaces.review({"number": two, "decision": "accept"}, record=record)
    assert again[0] == 409 and "decided already" in again[1]["error"]
    assert spaces.review({"number": one, "decision": "edit", "text": " "}, record=record)[0] == 400
    assert spaces.review({"number": True, "decision": "accept"}, record=record)[0] == 400
    assert spaces.review({"number": one, "decision": "forget"}, record=record)[0] == 400
    assert len(rows) == 2  # a refusal records nothing


def test_the_library_lists_sources_and_withholds_the_owners_questions_on_the_phone():
    from vesper.api import spaces
    from vesper.memory.knowledge.store import KnowledgeStore

    with KnowledgeStore() as store:
        store.add_source(kind="book", title="Linear Algebra Done Right", sha256="a" * 64,
                         origin="D:/books/ladr.pdf")  # fmt: skip
        store.add_gap("what is a jordan block", "t1")
        store.add_gap("a private question", "t2")
    laptop = spaces.library()
    assert [s["title"] for s in laptop["sources"]] == ["Linear Algebra Done Right"]
    assert [g["question"] for g in laptop["gaps"]] == ["what is a jordan block"]
    assert laptop["gap_count"] == 2
    phone = spaces.library(phone=True)
    assert phone["gaps"] == [] and phone["gap_count"] == 2


def test_the_page_reviews_on_the_laptop_and_forgets_only_by_a_typed_command():
    from pathlib import Path

    from vesper.api.server import STATIC

    script = (Path(STATIC) / "spaces.js").read_text(encoding="utf-8")
    assert '"/api/memory/review"' in script
    assert "/api/memory/forget" not in script and "/api/knowledge" not in script
    assert "vesper memory forget N" in script and "vesper knowledge remove N" in script
    server = (Path(STATIC).parent / "server.py").read_text(encoding="utf-8")
    assert 'if phone and path == "/api/memory/review":' in server


# ------------------------------------------------------------------ Projects, Learning, Research
def test_spaces_without_stores_say_so_and_make_none(scratch_home):
    from vesper.api import spaces

    assert spaces.projects()["projects"] == []
    assert spaces.learning() == {"goals": []}
    assert spaces.research() == {"following": [], "last_digest": None}
    assert not (scratch_home / "data").exists() or not any(
        (scratch_home / "data").rglob("*.sqlite")
    )


def test_projects_show_the_active_ones_decisions_and_the_phone_never_a_private_one():
    from vesper.api import spaces
    from vesper.memory.projects import ProjectStore

    with ProjectStore() as store:
        atlas = store.create("atlas", "D:/code/atlas")
        store.create("orbit", "D:/code/orbit")
        store.set_active(atlas.id)
        store.log(atlas.id, "use SQLite for the cache", "NORMAL")
        store.log(atlas.id, "my salary pays for the server", "HIGH")
    laptop = spaces.projects()
    assert laptop["active"] == "atlas" and [p["name"] for p in laptop["projects"]] == [
        "atlas", "orbit"
    ]  # fmt: skip
    assert {d["text"] for d in laptop["decisions"]} == {
        "use SQLite for the cache", "my salary pays for the server"
    }  # fmt: skip
    phone = {d["text"] for d in spaces.projects(phone=True)["decisions"]}
    assert phone == {"use SQLite for the cache", "a private decision"}


def test_learning_reads_checked_progress_and_waiting_changes_without_writing_any():
    from vesper.api import spaces
    from vesper.core.progress import Proposal
    from vesper.memory.learning import LearningStore

    with LearningStore() as store:
        goal, _ = store.add_goal("linear algebra", "math", "beginner", 120)
        store.add_proposal(goal.id, Proposal("pace_down", "no practice for three weeks",
                                             minutes_week=60))  # fmt: skip
    first = spaces.learning()
    (shown,) = first["goals"]
    assert shown["topic"] == "linear algebra" and shown["skills"]
    assert all(s["state"] == "not started" for s in shown["skills"])  # no answer, no progress
    assert shown["waiting"] == [{"number": 1, "reason": "no practice for three weeks",
                                 "change": "practise 60 minutes a week"}]  # fmt: skip
    assert spaces.learning() == first  # reading twice proposes nothing new


def test_research_lists_what_is_followed():
    from vesper.api import spaces
    from vesper.memory.research import ResearchStore

    with ResearchStore() as store:
        store.follow("topic", "speculative decoding")
        store.follow("repo", "ggml-org/llama.cpp")
    said = [f["said"] for f in spaces.research()["following"]]
    assert said == ['papers on "speculative decoding"', "releases of ggml-org/llama.cpp"]


def test_the_spaces_change_nothing_from_the_page_but_put_words_in_the_box():
    from pathlib import Path

    from vesper.api.server import STATIC

    script = (Path(STATIC) / "spaces.js").read_text(encoding="utf-8")
    projects = script[script.index("async function showProjects()") :]
    assert "call(" not in projects  # Projects, Learning, Research only read and fill the box
    assert "reuseWords(`accept learning change ${change.number}`)" in script


# ------------------------------------------------------------------ the library's own tests (S9)
def test_the_library_shows_each_chapters_score_and_never_runs_the_tests(scratch_home, tmp_path):
    from pathlib import Path

    from vesper.api import menu, server, spaces, views
    from vesper.api.server import STATIC
    from vesper.core import knowledge_answer as ka
    from vesper.memory.knowledge import ingest, selftest
    from vesper.memory.knowledge.store import KnowledgeStore
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    assert menu._library_tests(None) == {"text": "no library yet", "tone": ""}
    assert spaces.library()["tested"] == []
    book = tmp_path / "book.md"
    book.write_text(
        "# Book\n\n## One\n\nA vector is defined as an ordered list of numbers that obeys "
        "addition and scaling.\nThe magnitude of a vector measures how long the arrow is from "
        "its tail to its head.\n",
        encoding="utf-8",
    )
    with KnowledgeStore() as store:
        ingest.ingest_file(store, book, gate=EgressGate(Redactor()), licence_class="open",
                           own_file=True)  # fmt: skip
        assert menu._library_tests(None) == {"text": "not tested yet", "tone": ""}
        selftest.run(ka.Library(store, None))
    shown = spaces.library()
    assert [s["chapter"] for s in shown["tested"]] == ["One"] and shown["flagged"] == 0
    assert shown["tested"][0]["said"].startswith("Book > One: ")
    assert menu._library_tests(None) == {"text": "1 chapter tested, none flagged", "tone": ""}
    for module in (server, views, spaces):
        assert "selftest.run(" not in Path(module.__file__).read_text(encoding="utf-8")
    script = (Path(STATIC) / "spaces.js").read_text(encoding="utf-8")
    assert "vesper knowledge selftest run" in script and "/api/knowledge" not in script
