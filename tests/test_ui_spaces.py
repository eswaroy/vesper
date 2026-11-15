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

    assert spaces.memory() == {"facts": [], "waiting": [], "waiting_count": 0, "review_here": True}
    assert spaces.library()["empty"] is True
    assert not (scratch_home / "data" / "memory").exists()  # nothing created by a read


def test_memory_shows_facts_and_waiting_lines_and_the_phone_never_a_private_one():
    from vesper.api import spaces

    _fact("I prefer reports as markdown")
    _fact("my blood pressure is high", sensitivity="HIGH", local_only=True)
    _waiting("I use VS Code for Python")
    laptop = spaces.memory()
    assert [f["text"] for f in laptop["facts"]] == [
        "I prefer reports as markdown", "my blood pressure is high"
    ]  # fmt: skip
    assert laptop["facts"][1]["personal"] and laptop["facts"][1]["local_only"]
    assert [w["statement"] for w in laptop["waiting"]] == ["I use VS Code for Python"]
    phone = spaces.memory(phone=True)
    assert phone["facts"][1]["text"] == "a personal fact" and phone["facts"][1]["withheld"]
    assert phone["waiting"] == [] and phone["waiting_count"] == 1 and not phone["review_here"]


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
        200, {"said": "Kept as fact 7.", "fact": 7, "waiting_count": 1}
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
