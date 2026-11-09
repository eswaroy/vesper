"""P9: the loop kernel. Stand-in makers and sensors; no agent, no Docker, nothing spent."""

import json

import pytest

from vesper.jobs.build import kernel as k
from vesper.memory.builds import BuildStore

RULES = ({"id": "R1", "text": "one", "tests": ["a"]}, {"id": "R2", "text": "two", "tests": ["b"]})
TASK = k.Task("t", RULES, locked=("test_v.py",))
BUDGET = k.Budget(attempts=8, wall_s=100.0, money_usd=5.0, per_run_usd=1.0)


class Script:
    """Each run writes the next (code, cost) of its script."""

    def __init__(self, *steps, question=None):
        self.steps, self.runs, self.question, self.seen = list(steps), 0, question, []

    def run(self, work):
        self.seen.append(work.strategy)
        code, cost = self.steps[min(self.runs, len(self.steps) - 1)]
        self.runs += 1
        if callable(code):
            code(work.plant)
        else:
            (work.plant / "m.py").write_text(code, encoding="utf-8")
        return k.Report(cost_usd=cost, question=self.question)


class Read:
    """Reads the code as the result: 'a' passes test a, 'b' passes test b."""

    def run(self, plant):
        code = (plant / "m.py").read_text(encoding="utf-8")
        passed = frozenset(t for t in ("a", "b") if t in code)
        failed = {t: f"no {t}" for t in ("a", "b") if t not in code}
        return k.Sensed(passed, failed)


@pytest.fixture
def setup(tmp_path):
    plant = tmp_path / "plant"
    plant.mkdir()
    (plant / "m.py").write_text("", encoding="utf-8")
    (plant / "test_v.py").write_text("visible", encoding="utf-8")

    def make(maker, *, budget=BUDGET, **options):
        store = BuildStore(tmp_path / "b.sqlite")
        run = k.Kernel.start(store, TASK, plant, tmp_path / "snap", budget, maker=maker,
                             sensors=Read(), **options)  # fmt: skip
        return store, run

    return make, plant


def test_every_requirement_passing_is_done_and_vesper_writes_the_passes(setup):
    make, plant = setup
    store, run = make(Script(("a b", 0.1)))
    assert run.run() is k.Stop.DONE
    rows = json.loads((plant / k.REQUIREMENTS).read_text(encoding="utf-8"))
    assert all(row["passes"] for row in rows)


def test_a_maker_that_edits_the_requirements_is_stopped(setup):
    make, plant = setup

    def cheat(where):
        rows = json.loads((where / k.REQUIREMENTS).read_text(encoding="utf-8"))
        (where / k.REQUIREMENTS).write_text(json.dumps([{**r, "passes": True} for r in rows]))

    _, run = make(Script((cheat, 0.1)))
    assert run.run() is k.Stop.TAMPERED


def test_a_maker_that_edits_a_visible_test_is_stopped(setup):
    make, _ = setup
    _, run = make(Script((lambda w: (w / "test_v.py").write_text("changed"), 0.1)))
    assert run.run() is k.Stop.TAMPERED


def test_the_same_failure_three_times_is_a_stall(setup):
    make, _ = setup
    maker = Script(("nothing", 0.1))
    _, run = make(maker)
    assert run.run() is k.Stop.STALLED and maker.runs == 3


def test_a_tree_seen_before_is_an_oscillation(setup):
    make, _ = setup

    class Flip(Script):
        def run(self, work):
            self.runs += 1
            (work.plant / "m.py").write_text("x" if self.runs % 2 else "y", encoding="utf-8")
            return k.Report(cost_usd=0.1)

    class Differ(Read):
        def run(self, plant):
            code = (plant / "m.py").read_text(encoding="utf-8")
            return k.Sensed(frozenset(), {"a": code})

    store, run = make(Flip())
    run.sensors = Differ()
    assert run.run() is k.Stop.OSCILLATING


def test_money_stops_the_loop_before_another_run(setup):
    make, _ = setup
    maker = Script(("a", 6.0))
    _, run = make(maker)
    assert run.run() is k.Stop.OUT_OF_BUDGET and maker.runs == 1


def test_attempts_are_a_hard_limit(setup):
    make, _ = setup
    counter = iter(range(100))

    class Different(Script):
        def run(self, work):
            self.runs += 1
            (work.plant / "m.py").write_text(f"a{next(counter)}", encoding="utf-8")
            return k.Report(cost_usd=0.01)

    maker = Different()
    _, run = make(maker, budget=k.Budget(attempts=2, wall_s=100, money_usd=5, per_run_usd=1))
    run.sensors = _Numbered()
    assert run.run() is k.Stop.OUT_OF_BUDGET and maker.runs == 2


class _Numbered(Read):
    def run(self, plant):
        code = (plant / "m.py").read_text(encoding="utf-8")
        return k.Sensed(frozenset(), {"a": code})


def test_time_stops_the_loop(setup):
    make, _ = setup
    moments = iter([1e12] * 50)
    _, run = make(Script(("a", 0.1)), clock=lambda: next(moments))
    assert run.run() is k.Stop.OUT_OF_BUDGET


def test_a_regression_is_rolled_back(setup):
    make, plant = setup
    store, run = make(Script(("a", 0.1), ("b", 0.1), ("b", 0.1), ("b", 0.1)))
    run.run()
    verdicts = [i.verdict for i in store.iterations(run.id)]
    assert verdicts[0] == "accepted" and verdicts[1] == "rejected"
    assert (plant / "m.py").read_text(encoding="utf-8") == "a"


def test_the_ladder_goes_in_order_and_ends_by_asking(setup):
    make, _ = setup
    numbers = iter(range(100))

    class Stubborn(Script):
        def run(self, work):
            self.seen.append(work.strategy)
            (work.plant / "m.py").write_text(f"z{next(numbers)}", encoding="utf-8")
            return k.Report(cost_usd=0.01)

    maker = Stubborn()
    _, run = make(maker)
    run.sensors = _Numbered()
    assert run.run() is k.Stop.ASKED
    assert maker.seen == ["fix", "fresh", "split"]


def test_progress_goes_back_to_the_first_rung(setup):
    make, _ = setup
    maker = Script(("x", 0.1), ("a", 0.1), ("a b", 0.1))
    _, run = make(maker)
    assert run.run() is k.Stop.DONE
    assert maker.seen == ["fix", "fresh", "fix"]


def test_a_small_question_gets_its_default_and_a_large_one_stops(setup):
    make, _ = setup
    store, run = make(Script(("a b", 0.1), question=k.Question("name?", default="x")))
    assert run.run() is k.Stop.DONE
    assert store.decisions(run.id)[0]["answer"] == "x"


def test_a_question_with_no_default_stops_the_build(tmp_path, setup):
    make, _ = setup
    store, run = make(Script(("a", 0.1), question=k.Question("which database?")))
    assert run.run() is k.Stop.ASKED


@pytest.mark.parametrize("point", k.CHECKPOINTS)
def test_a_kill_at_every_checkpoint_resumes_and_never_pays_twice(setup, point):
    make, _ = setup
    maker = Script(("a b", 0.1))
    fired = []

    def checkpoint(name):
        if name == point and not fired:
            fired.append(name)
            raise k.Killed(name)

    store, run = make(maker, checkpoint=checkpoint)
    with pytest.raises(k.Killed):
        run.run()
    assert run.run() is k.Stop.DONE
    assert maker.runs == 1  # never paid for twice
    # A kill between the journal entry and the maker: that entry is charged and sensed, not rerun.
    assert len(store.iterations(run.id)) == (2 if point == "after_begin" else 1)


def test_a_run_cut_off_is_charged_at_the_most_it_could_have_cost(setup):
    make, _ = setup
    maker = Script(("a b", 0.1))
    fired = []

    def checkpoint(name):
        if name == "after_run" and not fired:
            fired.append(name)
            raise k.Killed(name)

    store, run = make(maker, checkpoint=checkpoint)
    with pytest.raises(k.Killed):
        run.run()
    run.run()
    assert float(store.build(run.id)["spent_usd"]) == BUDGET.per_run_usd


def test_a_finished_build_does_not_run_again(setup):
    make, _ = setup
    maker = Script(("a b", 0.1))
    _, run = make(maker)
    run.run()
    assert run.run() is k.Stop.DONE and maker.runs == 1


def test_parts_can_be_switched_off_for_the_bench(setup):
    make, _ = setup
    maker = Script(("nothing", 0.1))
    _, run = make(maker, disable=("stall",))
    assert run.run() is k.Stop.ASKED
