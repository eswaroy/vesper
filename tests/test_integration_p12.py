"""P12: the tracks joined up. Every test here is on scratch stores and synthetic text."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from vesper.capabilities.tools import learning
from vesper.core import buildwords, learnwords
from vesper.eval import realquestions
from vesper.eval.build_bench import LocalSensors
from vesper.jobs.build import documents, pipeline, references
from vesper.jobs.build.kernel import Report
from vesper.memory import builds as store_module
from vesper.memory.knowledge import proposals
from vesper.memory.knowledge import store as library

CODE = "def add(a, b):\n    if a < 0:\n        return abs(a) + b\n    return a + b\n"
HIDDEN = (
    "from calc import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n\n\n"
    "def test_negative():\n    assert add(-1, 2) == 3\n"
)
PLAN = {
    "objectives": [{"id": "O1", "text": "gradient descent converges on convex functions"}],
    "requirements": [{"id": "R1", "text": "adds", "objective": "O1",
                      "tests": ["test_add", "test_negative"]}],
}  # fmt: skip
DESIGN = {
    "summary": "s", "decisions": ["keep the learning rate fixed"], "interfaces": ["add(a, b)"],
    "units": [{"id": "U1", "title": "add", "paths": ["calc.py"], "requirements": ["R1"]}],
}  # fmt: skip


class Planner:
    def __init__(self):
        self.prompts = []

    def plan(self, goal):
        self.prompts.append(goal)
        return PLAN

    def design(self, goal, plan):
        self.prompts.append(json.dumps(plan))
        return DESIGN

    def tests(self, goal, plan, design):
        self.prompts.append(json.dumps(design))
        return {"hidden": HIDDEN, "visible": "def test_v():\n    assert 1 + 1 == 2\n"}


class Maker:
    def __init__(self):
        self.works = []

    def run(self, work):
        self.works.append(work)
        (work.plant / "calc.py").write_text(CODE, encoding="utf-8")
        return Report(cost_usd=0.1)


class Reviewer:
    def score(self, requirements, code, results):
        return {r["id"]: {"pass": True, "reason": ""} for r in requirements}


SECRET = "convex functions converge under gradient descent with a fixed step, private book text"


def passage(text=SECRET):
    return SimpleNamespace(chunk_no=7, title="My Own Book", page=12, text=text)


def parts(find=None):
    return pipeline.Parts(planner=Planner(), maker=Maker(), evaluator=Reviewer(),
                          sensors=lambda tests: LocalSensors(tests["hidden"]),
                          documenter=documents.write_and_check, library=find)  # fmt: skip


@pytest.fixture
def store():
    with store_module.BuildStore() as opened:
        yield opened


def designed(store, made, **kwargs):
    build = pipeline.new_build(store, "an optimiser helper", **kwargs)
    pipeline.draft_plan(store, build, made)
    pipeline.approve_plan(store, build, made)
    return build


def test_a_design_cites_the_library_when_asked(store):
    made = parts(lambda text: [passage()])
    build = designed(store, made, library=True)
    workspace = Path(store.build(build)["workspace"])
    text = (workspace / references.FILENAME).read_text("utf-8")
    assert "My Own Book, p. 12" in text
    assert "convex functions" in text


def test_the_library_is_not_read_unless_asked(store):
    asked = []
    made = parts(lambda text: asked.append(text) or [passage()])
    build = designed(store, made)
    assert asked == []
    assert not (Path(store.build(build)["workspace"]) / references.FILENAME).exists()


def test_library_text_never_reaches_a_model_or_the_agents_copy(store):
    made = parts(lambda text: [passage()])
    build = designed(store, made, library=True)
    pipeline.approve_design(store, build)
    pipeline.develop(store, build, made)
    assert not any("private book text" in prompt for prompt in made.planner.prompts)
    plant = Path(store.build(build)["workspace"]) / "plant"
    for path in plant.rglob("*"):
        if path.is_file():
            assert "private book text" not in path.read_text("utf-8", "replace"), path.name
    assert not any("private book text" in json.dumps(w.handoff) for w in made.maker.works)


def test_a_weak_match_is_not_cited():
    rows = references.gather(PLAN, DESIGN, lambda text: [passage("something else entirely")])
    assert rows == []


def test_no_library_yet_means_no_finder():
    assert references.finder() is None


def test_the_finder_reads_a_real_store():
    with library.KnowledgeStore(key=None) as opened:
        source = opened.add_source(kind="book", title="Optim", sha256="a" * 64, origin="test")
        opened.store_chunks(source, [{"text": SECRET, "header": "Ch 1", "sensitivity": "HIGH",
                                      "page_from": 3, "page_to": 3}])  # fmt: skip
        opened.set_status(source, "ready")
    find = references.finder()
    assert find is not None
    found = find("convex gradient descent")
    assert [p.title for p in found] == ["Optim"]


def test_the_words_ask_for_the_library():
    found = buildwords.parse("start a build of a solver, citing my library")
    assert found is not None
    assert found[1]["goal"] == "a solver"
    assert found[1]["library"] is True
    assert buildwords.parse("start a build of a solver")[1]["library"] is False


def test_the_documenter_uses_the_humanizer_and_changes_no_fact(store, monkeypatch):
    from vesper.core.humanize import pipeline as humanize

    seen = []
    original = humanize.humanize

    def spying(source, kind, **kwargs):
        seen.append(kind)
        assert kwargs.get("rewrite") is None  # rules only: no model writes a build's documents
        return original(source, kind, **kwargs)

    monkeypatch.setattr(humanize, "humanize", spying)
    made = parts()
    build = designed(store, made)
    pipeline.approve_design(store, build)
    assert pipeline.develop(store, build, made) is pipeline.Stage.AWAIT_APPLY
    assert seen
    validation = json.loads(store.build(build)["validation"])
    assert "humanized" in validation
    plant = Path(store.build(build)["workspace"]) / "plant"
    assert "`calc.py`" in (plant / "WALKTHROUGH.md").read_text("utf-8")


def add_library_text(*texts):
    with library.KnowledgeStore(key=None) as opened:
        source = opened.add_source(kind="book", title="Linear Book", sha256="b" * 64, origin="test")
        opened.store_chunks(source, [{"text": t, "header": "Ch", "sensitivity": "NORMAL",
                                      "may_leave": True} for t in texts])  # fmt: skip
        opened.set_status(source, "ready")


def test_the_words_use_the_library_for_learning():
    assert learnwords.parse("use my library for my linear algebra learning") == (
        "learn.add_library",
        {"topic": "linear algebra"},
    )


def test_practice_can_come_from_the_library():
    add_library_text("A matrix is a rectangular array of numbers arranged in rows and columns.")
    learning.goal(topic="matrix theory study")
    added = learning.add_library(topic="matrix theory study")
    assert added["excerpts"] >= 1
    asked = learning.practice(topic="matrix theory study", count=2)
    assert any("what is a matrix" in question for question in asked["questions"])


def test_a_private_library_passage_is_kept_from_hosted_models():
    add_library_text("A matrix is a rectangular array of numbers arranged in rows and columns.")
    rows = learning._library_rows("matrix")
    assert rows
    assert all(row[3] is True for row in rows)  # local_only


def test_no_library_is_said_plainly():
    with pytest.raises(learning.PreconditionError, match="library"):
        learning._library_rows("matrix")


def test_gaps_become_what_to_add():
    text = proposals.said(
        ["what is bayesian inference", "bayesian priors explained", "a private question"]
    )
    assert "bayesian (2)" in text
    assert "private" not in text


def test_one_gap_proposes_nothing():
    assert proposals.said(["what is a monad"]) == ""


def test_the_digest_proposes_papers_only_when_a_library_exists():
    from vesper.capabilities.tools import research

    rows = [{"url": "https://arxiv.org/abs/2401.01234", "title": "A"},
            {"url": "https://huggingface.co/papers/x", "title": "B"}]  # fmt: skip
    assert research._library_proposals(rows) == []
    with library.KnowledgeStore(key=None):
        pass
    assert research._library_proposals(rows) == ["add arXiv 2401.01234 to my library"]


def test_a_proposed_addition_is_a_request_vesper_can_read():
    from vesper.core.knowledgewords import parse

    found = parse("add arXiv 2401.01234 to my library")
    assert found is not None
    assert found[0] == "knowledge.add_paper"


def test_the_draw_is_repeatable_and_keeps_one_per_question():
    rows = [{"id": f"t{n}", "text_hash": f"h{n % 5}"} for n in range(20)]
    first = realquestions.draw(rows, size=3)
    assert first == realquestions.draw(rows, size=3)
    assert len(first) == 3
    assert len(realquestions.draw(rows, size=50)) == 5


def test_the_slice_holds_no_words(tmp_path):
    data = {"drawn": ["t1"], "labels": {"t1": {"chunks": [4]}}}
    path = tmp_path / "r.json"
    realquestions.save(data, path)
    assert realquestions.load(path) == data
    assert "question" not in path.read_text("utf-8")


def test_scoring_is_in_aggregate():
    data = {"labels": {"a": {"chunks": [1]}, "b": {"chunks": [2]}, "c": {"chunks": []},
                       "d": {"chunks": [3]}}}  # fmt: skip
    words = {"a": "x", "b": "y", "c": "z"}
    answers = {"x": [1, 9], "y": [8], "z": []}
    found = realquestions.score(data, words.get, answers.__getitem__)
    assert found == {"answerable": 2, "recall_at_5": 0.5, "unanswerable": 1,
                     "unanswerable_found_nothing": 1.0, "forgotten": 1}  # fmt: skip


def test_labelling_refuses_without_a_terminal(capsys):
    import argparse

    from vesper.cli import knowledge as cli

    assert cli._questions(argparse.Namespace(verb="label")) == 2
    assert "terminal" in capsys.readouterr().out
