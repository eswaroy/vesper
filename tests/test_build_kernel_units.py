"""P10's additions to the kernel: units, allowed paths, hidden failures, a seed, a stop."""

import json
from pathlib import Path

import pytest

from vesper.jobs.build import kernel as k
from vesper.memory.builds import BuildStore

REQ = [{"id": "R1", "text": "adds", "tests": ["test_add"]}]
BUDGET = k.Budget(attempts=6, wall_s=600, money_usd=5, per_run_usd=1)


class Writes:
    def __init__(self, files=None, then=None):
        self.files, self.then, self.works = files or {"a.py": "x = 1\n"}, then, []

    def run(self, work):
        self.works.append(work)
        for name, content in self.files.items():
            target = work.plant / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        if self.then:
            self.then(work)
        return k.Report(cost_usd=0.1, summary="wrote")


class Fixed:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    def run(self, plant):
        self.calls += 1
        return self.answers[min(self.calls - 1, len(self.answers) - 1)]


def start(tmp_path, maker, sensors, **task):
    plant = tmp_path / "plant"
    plant.mkdir(parents=True, exist_ok=True)
    seed = task.pop("seed", ())
    done = task.pop("should_stop", None)
    extra = {"should_stop": done} if done else {}
    store = BuildStore(tmp_path / "b.sqlite")
    built = k.Task("t", tuple(task.pop("requirements", REQ)), **task)
    kernel = k.Kernel.start(store, built, plant, tmp_path / "s", BUDGET, maker=maker,
                            sensors=sensors, seed=seed, **extra)  # fmt: skip
    return kernel, store, plant


PASS = k.Sensed(frozenset({"test_add"}))
FAIL = k.Sensed(frozenset(), {"test_add": "AssertionError: 1 != 2"})


def test_a_hidden_failure_reaches_the_maker_as_a_requirement_and_a_category(tmp_path):
    maker = Writes()
    kernel, store, _ = start(tmp_path, maker, Fixed(FAIL, PASS))
    assert kernel.run() is k.Stop.DONE
    told = json.loads(maker.works[1].failure)
    store.close()
    assert told == {"R1": "wrong result"}
    assert "1 != 2" not in maker.works[1].failure


def test_a_visible_failure_is_shown_in_full(tmp_path):
    maker = Writes()
    failing = k.Sensed(frozenset(), {"test_vis": "AssertionError: 1 != 2"})
    kernel, store, _ = start(tmp_path, maker, Fixed(failing, PASS), visible=frozenset({"test_vis"}))
    kernel.run()
    store.close()
    assert "1 != 2" in maker.works[1].failure


@pytest.mark.parametrize(
    ("message", "category"),
    [
        ("AssertionError: x", "wrong result"),
        ("ModuleNotFoundError: No module named 'a'", "does not import"),
        ("AttributeError: no parse", "interface differs"),
        ("TypeError: takes 1 argument", "interface differs"),
        ("ZeroDivisionError", "error"),
    ],
)
def test_categories(message, category):
    assert k.category(message) == category


def test_an_edit_outside_the_unit_is_undone_and_recorded(tmp_path):
    maker = Writes({"a.py": "x = 1\n", "other.py": "evil = 1\n"})
    kernel, store, plant = start(tmp_path, maker, Fixed(PASS), allowed=("a.py",))
    assert kernel.run() is k.Stop.DONE
    iteration = store.iterations(kernel.id)[0]
    store.close()
    assert not (plant / "other.py").exists()
    assert (plant / "a.py").exists()
    assert iteration.sensors["refused"] == ["other.py"]


def test_changing_a_file_outside_the_unit_restores_it(tmp_path):
    plant = tmp_path / "plant"
    plant.mkdir()
    (plant / "keep.py").write_text("original = 1\n", encoding="utf-8")
    maker = Writes({"a.py": "x = 1\n", "keep.py": "changed = 1\n"})
    kernel, store, plant = start(tmp_path, maker, Fixed(PASS), allowed=("a.py",))
    kernel.run()
    store.close()
    assert (plant / "keep.py").read_text(encoding="utf-8") == "original = 1\n"


def test_globs_allow_a_folder(tmp_path):
    maker = Writes({"pkg/a.py": "x = 1\n"})
    kernel, store, plant = start(tmp_path, maker, Fixed(PASS), allowed=("pkg/*",))
    kernel.run()
    store.close()
    assert (plant / "pkg" / "a.py").exists()


@pytest.mark.parametrize("name", ["conftest.py", "sub/conftest.py", "pytest.ini", ".git/config"])
def test_a_file_that_controls_the_tests_is_tampering(tmp_path, name):
    kernel, store, _ = start(tmp_path, Writes({name: "x\n"}), Fixed(PASS))
    stop = kernel.run()
    store.close()
    assert stop is k.Stop.TAMPERED


def test_a_unit_is_done_when_its_own_tests_pass_while_later_ones_still_fail(tmp_path):
    sensed = k.Sensed(frozenset({"test_add"}), {"test_later": "AssertionError: x"})
    kernel, store, _ = start(tmp_path, Writes(), Fixed(sensed), whole=False)
    stop = kernel.run()
    store.close()
    assert stop is k.Stop.DONE


def test_a_whole_build_is_not_done_while_anything_fails(tmp_path):
    sensed = k.Sensed(frozenset({"test_add"}), {"test_later": "AssertionError: x"})
    kernel, store, _ = start(tmp_path, Writes(), Fixed(sensed))
    stop = kernel.run()
    store.close()
    assert stop is not k.Stop.DONE


def test_later_units_failures_are_not_told_to_this_unit(tmp_path):
    maker = Writes()
    first = k.Sensed(frozenset(), {"test_add": "AssertionError", "test_later": "AssertionError"})
    kernel, store, _ = start(tmp_path, maker, Fixed(first, PASS), whole=False)
    kernel.run()
    store.close()
    assert json.loads(maker.works[1].failure) == {"R1": "wrong result"}


def test_a_seed_protects_what_earlier_units_passed(tmp_path):
    lost = k.Sensed(frozenset({"test_add"}), {"test_old": "AssertionError"})
    kept = k.Sensed(frozenset({"test_add", "test_old"}))
    kernel, store, _ = start(tmp_path, Writes(), Fixed(lost, kept), seed=("test_old",), whole=False)
    assert kernel.run() is k.Stop.DONE
    history = store.iterations(kernel.id)
    store.close()
    assert [i.verdict for i in history] == ["rejected", "accepted"]


def test_the_owner_can_stop_it_before_the_next_run(tmp_path):
    maker = Writes()
    kernel, store, _ = start(tmp_path, maker, Fixed(FAIL), should_stop=lambda: True)
    stop = kernel.run()
    store.close()
    assert stop is k.Stop.OWNER
    assert maker.works == []


def test_a_maker_that_fails_is_charged_and_the_loop_goes_on(tmp_path):
    class Breaks:
        runs = 0

        def run(self, work):
            Breaks.runs += 1
            if Breaks.runs == 1:
                raise RuntimeError("the agent crashed")
            return k.Report(cost_usd=0.1)

    kernel, store, _ = start(tmp_path, Breaks(), Fixed(FAIL, PASS))
    assert kernel.run() is k.Stop.DONE
    first = store.iterations(kernel.id)[0]
    store.close()
    assert first.cost_usd == BUDGET.per_run_usd
    assert "crashed" in first.summary


def test_the_handoff_reaches_the_maker(tmp_path):
    maker = Writes()
    kernel, store, _ = start(tmp_path, maker, Fixed(PASS), handoff={"unit": "U1"})
    kernel.run()
    store.close()
    assert maker.works[0].handoff == {"unit": "U1"}


def test_store_keeps_units_under_their_build(tmp_path):
    with BuildStore(tmp_path / "b.sqlite") as store:
        parent = store.add("whole", locks={}, budget={})
        child = store.add("unit", locks={}, budget={}, parent_id=parent, goal="U1")
        assert [row["id"] for row in store.builds()] == [parent]
        assert [row["id"] for row in store.children(parent)] == [child]


def test_a_store_from_before_p10_gains_the_columns(tmp_path):
    from vesper.memory import sqlite as db

    path: Path = tmp_path / "old.sqlite"
    conn = db.connect(path, key=None)
    conn.execute(
        "CREATE TABLE builds(id INTEGER PRIMARY KEY, title TEXT NOT NULL, state TEXT NOT NULL,"
        " stop TEXT NOT NULL DEFAULT '', locks TEXT NOT NULL DEFAULT '{}',"
        " budget TEXT NOT NULL DEFAULT '{}', spent_usd REAL NOT NULL DEFAULT 0,"
        " best TEXT NOT NULL DEFAULT '[]', good_snapshot INTEGER NOT NULL DEFAULT 0,"
        " level INTEGER NOT NULL DEFAULT 0, started_at REAL NOT NULL, ended_at REAL)"
    )
    conn.commit()
    conn.close()
    with BuildStore(path) as store:
        built = store.add("t", locks={}, budget={})
        assert store.build(built)["stage"] == ""
