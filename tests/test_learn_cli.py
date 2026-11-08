"""W16: ``vesper learn``: the record of the owner's learning, to read, correct and delete."""

from types import SimpleNamespace

from vesper.capabilities.tools import learning as tools
from vesper.cli import learn
from vesper.memory import learning


def _one_answer():
    made = tools.goal(topic="linear algebra", _request_id="t")
    tools.practice(topic="linear algebra", count=1, _request_id="t")
    answered = tools.answer(given="12345", item=0, attempt=0, _request_id="t")
    return made["goal_id"], answered["attempt_id"]


def test_goals_are_listed_with_their_answers(capsys):
    goal, _ = _one_answer()
    assert learn._goals(SimpleNamespace()) == 0
    assert f"{goal}  linear algebra (math, beginner" in capsys.readouterr().out


def test_a_correction_is_kept(capsys):
    _, attempt = _one_answer()
    args = SimpleNamespace(attempt=attempt, verdict="right", why="same value")
    assert learn._correct(args) == 0
    with learning.LearningStore(key=None) as store:
        assert store.attempt(attempt).corrected == "correct"


def test_delete_asks_and_a_no_deletes_nothing(capsys, monkeypatch):
    goal, _ = _one_answer()
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
    assert learn._delete(SimpleNamespace(goal=goal, yes=False), ask=lambda _: "n") == 0
    with learning.LearningStore(key=None) as store:
        assert store.goal(goal) is not None
    assert learn._delete(SimpleNamespace(goal=goal, yes=False), ask=lambda _: "yes") == 0
    with learning.LearningStore(key=None) as store:
        assert store.goal(goal) is None and store.attempts() == []
    assert "1 answers" in capsys.readouterr().out


def test_delete_without_a_terminal_refuses_unless_told(monkeypatch):
    goal, _ = _one_answer()
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: False))
    assert learn._delete(SimpleNamespace(goal=goal, yes=False)) == learn.EXIT_FAILED
    assert learn._delete(SimpleNamespace(goal=goal, yes=True)) == 0
