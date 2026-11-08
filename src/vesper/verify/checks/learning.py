"""Checks for the learning capabilities (W16): each reads the learning store back, after the
handler has closed it, and holds the result to what is there. ``answer_marked_as_kept`` marks
the answer again by its rules (code excepted: the sandbox ran it once, and its verdict is the
container's), so a verdict and its stored row cannot disagree."""

import re
from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


def _open() -> Any:
    from vesper.capabilities.tools import learning

    return learning._store()  # noqa: SLF001 - the store the handlers wrote, opened afresh


@check("learning_goal_is_kept")
def learning_goal_is_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    from vesper.core import practice
    from vesper.memory.learning import _normal

    number = result.get("goal_id")
    if not isinstance(number, int):
        return CheckResult.failed("the result names no learning goal")
    with _open() as store:
        kept = store.goal(number)
    if kept is None:
        return CheckResult.failed(f"learning goal {number} is not in the store")
    problems = []
    if _normal(kept.topic) != _normal(str(params.get("topic", ""))):
        problems.append("the stored topic is not the one asked")
    if kept.track != practice.track_of(kept.topic):
        problems.append("the stored track is not the topic's")
    if result.get("made") and kept.level != params.get("level", "beginner"):
        problems.append("the stored level is not the one asked")
    if problems:
        return CheckResult.failed("; ".join(problems))
    return CheckResult.ok(f"goal {kept.id} is kept: {kept.topic}, {kept.track}, {kept.level}")


@check("practice_matches_the_goal")
def practice_matches_the_goal(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every question is kept, under the goal, at its track and level, and of a skill of that
    level (or from the goal's own materials): the roadmap's 'practice matches the goal'."""
    from vesper.core import practice

    numbers = result.get("item_ids") or []
    if not numbers:
        return CheckResult.failed("no question was made")
    with _open() as store:
        chosen = store.goal(int(result.get("goal_id") or 0))
        if chosen is None:
            return CheckResult.failed("the goal the questions belong to is not in the store")
        ladder = set(practice.skills(chosen.track, chosen.level)) | {practice.MATERIAL_SKILL}
        for number in numbers:
            item = store.item(int(number))
            if item is None or item.goal_id != chosen.id:
                return CheckResult.failed(f"question {number} is not kept under the goal")
            if (item.track, item.level) != (chosen.track, chosen.level):
                return CheckResult.failed(f"question {number} is {item.track}/{item.level}, the "
                                          f"goal is {chosen.track}/{chosen.level}")  # fmt: skip
            if item.skill not in ladder:
                return CheckResult.failed(f"question {number}'s skill is not of this level")
            if f"Question {number} " not in str(result.get("said", "")):
                return CheckResult.failed(f"question {number} is not shown with its number")
    return CheckResult.ok(f"{len(numbers)} questions at {chosen.track}/{chosen.level}")


@check("answer_marked_as_kept")
def answer_marked_as_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    from vesper.core import practice

    number = result.get("attempt_id")
    if not isinstance(number, int):
        return CheckResult.failed("the result names no attempt")
    with _open() as store:
        kept = store.attempt(number)
        item = store.item(kept.item_id) if kept else None
    if kept is None or item is None:
        return CheckResult.failed(f"attempt {number} is not in the store")
    if kept.verdict != result.get("verdict"):
        return CheckResult.failed(f"the store says {kept.verdict}, the result {result['verdict']}")
    if item.answer.get("kind") == "code":
        return CheckResult.ok(f"attempt {number} kept: {kept.verdict} (the sandbox's verdict)")
    if params.get("given") and kept.answer != params.get("given"):
        # a card or ID number in an answer is kept masked; it was marked as typed
        return CheckResult.ok(f"attempt {number} kept masked: {kept.verdict}, marked as typed")
    again = practice.check(item.as_practice(), kept.answer)
    if again.verdict != kept.verdict and kept.verdict != "unchecked":
        return CheckResult.failed(f"marked again by its rules the answer is {again.verdict}, not "
                                  f"{kept.verdict}")  # fmt: skip
    return CheckResult.ok(f"attempt {number}: {kept.verdict}, the same marked again")


@check("learning_progress_holds")
def learning_progress_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every skill state said is the one the rules give from the store now."""
    from vesper.core import practice
    from vesper.core.progress import goal_report

    said = str(result.get("said", ""))
    with _open() as store:
        goals = store.goals()
        for kept in goals:
            if kept.topic not in said:
                continue
            report = goal_report(practice.skills(kept.track, kept.level), store.evidence(kept.id))
            for skill, state in report["skills"].items():
                if f"{skill}: {state.name} (" not in said:
                    return CheckResult.failed(
                        f"{kept.topic}: {skill} is {state.name} by the "
                        "rules, and the result does not say so"
                    )
    return CheckResult.ok("every state said is the rules' from the store")


@check("learning_history_holds")
def learning_history_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    shown = result.get("attempts") or []
    with _open() as store:  # once: thirty opens of an encrypted store cost 140 ms (measured)
        kept_items = {a.id: a.item_id for a in store.attempts()}
    for line in shown:
        found = re.match(r"attempt (\d+) · question (\d+) ·", str(line))
        if not found:
            return CheckResult.failed("a line does not name its attempt and question")
        if kept_items.get(int(found.group(1))) != int(found.group(2)):
            return CheckResult.failed(f"attempt {found.group(1)} is not in the store as shown")
    return CheckResult.ok(f"{len(shown)} attempts, each as stored")


@check("learning_correction_is_kept")
def learning_correction_is_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    number = result.get("attempt_id")
    with _open() as store:
        kept = store.attempt(int(number)) if isinstance(number, int) else None
    if kept is None:
        return CheckResult.failed("the corrected attempt is not in the store")
    if kept.corrected != params.get("verdict") or not kept.corrected_at:
        return CheckResult.failed("the store does not hold the correction asked")
    return CheckResult.ok(f"attempt {kept.id}: {kept.verdict} by the checker, {kept.corrected} "
                          "by the owner")  # fmt: skip


@check("learning_change_is_decided")
def learning_change_is_decided(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    with _open() as store:
        kept = store.proposal(int(result.get("change") or 0))
        chosen = store.goal(kept.goal_id) if kept else None
    if kept is None or chosen is None:
        return CheckResult.failed("the change is not in the store")
    wanted = "accepted" if params.get("accept") else "declined"
    if kept.state != wanted:
        return CheckResult.failed(f"the change is {kept.state}, not {wanted}")
    if wanted == "accepted":
        if kept.kind in ("level_up", "level_down") and chosen.level != kept.level:
            return CheckResult.failed("the goal's level is not the accepted one")
        if kept.kind == "pace_down" and chosen.minutes_week != kept.minutes_week:
            return CheckResult.failed("the goal's time is not the accepted one")
    return CheckResult.ok(f"change {kept.id} {kept.state}")


@check("study_plan_fits")
def study_plan_fits(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    with _open() as store:
        chosen = store.goal(int(result.get("goal_id") or 0))
    if chosen is None:
        return CheckResult.failed("the plan's goal is not in the store")
    used = int(result.get("sessions", 0)) * int(result.get("minutes_each", 0))
    if not 0 < used <= chosen.minutes_week:
        return CheckResult.failed(f"the plan uses {used} minutes of the {chosen.minutes_week} "
                                  "given")  # fmt: skip
    return CheckResult.ok(f"{used} of {chosen.minutes_week} minutes a week")


@check("learning_schedule_is_kept")
def learning_schedule_is_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    from vesper.capabilities.tools import commitments

    number = result.get("series_id")
    with _open() as store:
        chosen = store.goal(int(result.get("goal_id") or 0))
    if chosen is None or chosen.series_id != number:
        return CheckResult.failed("the goal is not linked to the repeat the result names")
    with commitments._store() as kept:  # noqa: SLF001 - W07's own store, opened afresh
        series = kept.series(int(number))
    if series is None or chosen.topic not in series.text:
        return CheckResult.failed("the repeating commitment is not in the commitments store")
    return CheckResult.ok(f"series {series.id}: {series.text}")


@check("learning_material_is_kept")
def learning_material_is_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    number = result.get("material_id")
    with _open() as store:
        chosen = store.goal(int(result.get("goal_id") or 0))
        found = [m for m in store.materials(chosen.id) if m.id == number] if chosen else []
    if not found:
        return CheckResult.failed("the material is not in the store under the goal")
    if found[0].excerpts != result.get("excerpts"):
        return CheckResult.failed(f"{found[0].excerpts} excerpts kept, the result says "
                                  f"{result.get('excerpts')}")  # fmt: skip
    return CheckResult.ok(f"material {found[0].id}: {found[0].excerpts} excerpts")


@check("learning_excerpts_may_leave")
def learning_excerpts_may_leave(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every excerpt given on is, in the store, one that may leave this machine."""
    given = result.get("excerpts") or []
    if not given:
        return CheckResult.ok("no excerpt given on")
    with _open() as store:
        allowed = {(e["title"], e["text"]) for g in store.goals() for e in store.excerpts(g.id)
                   if e["may_leave"]}  # fmt: skip
    for excerpt in given:
        if (excerpt.get("title"), excerpt.get("text")) not in allowed:
            return CheckResult.failed("an excerpt given on may not leave this machine")
    return CheckResult.ok(f"{len(given)} excerpts, each one that may leave")


_CITE = re.compile(r"\[(\d{1,2})\]")


@check("explanation_cites_its_excerpts")
def explanation_cites_its_excerpts(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    from vesper.capabilities.models.explain import GENERATED_NOTE

    answer = str(result.get("answer", ""))
    cited = {int(n) for n in _CITE.findall(answer)}
    given = {int(e["n"]) for e in params.get("excerpts") or []}
    if result.get("mode") == "generated":
        if cited:
            return CheckResult.failed("a generated explanation cites nothing", repairable=True)
        if GENERATED_NOTE not in answer:
            return CheckResult.failed("a generated explanation must say it is generated")
        return CheckResult.ok("generated, and says so")
    if not cited:
        return CheckResult.failed("cite the excerpt each sentence comes from", repairable=True)
    if cited - given:
        return CheckResult.failed(f"it cites {sorted(cited - given)}, not given",
                                  repairable=True)  # fmt: skip
    return CheckResult.ok(f"cites {sorted(cited)} of the {len(given)} given")
