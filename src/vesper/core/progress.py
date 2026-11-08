"""Progress from what the owner showed, never from time spent or a guess (W16).

The roadmap asks that progress rest on observed answers, corrections and completed practice,
and that conflicting evidence never makes a false mastery claim. So a skill's state is a rule
over its **checked** answers (correct, partial, incorrect; an unchecked answer counts for
nothing), with the owner's own correction taking the checker's place, and every state names
the attempts it rests on:

- **not started**: nothing checked.
- **demonstrated**: the last ``RUN`` checked answers right, on at least two different questions.
- **struggling**: at least ``RUN`` checked and at most one right among the last ``RECENT``.
- **mixed**: right and not-right answers among the last ``RECENT``: never demonstrated.
- **practising**: anything else (too few answers yet).

Adjustments are proposals, kept until the owner accepts or declines them; none is applied here.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

RUN = 3
RECENT = 5
DOWN_WINDOW = 6  # checked answers across the level, at most a third right: easier practice
IDLE_S = 14 * 86400.0  # no practice this long: a lighter pace is proposed
MIN_MINUTES = 60
NEXT_LEVEL = {"beginner": "intermediate", "intermediate": "advanced"}
EASIER = {"advanced": "intermediate", "intermediate": "beginner"}
_CHECKED = ("correct", "partial", "incorrect")


@dataclass(frozen=True, slots=True)
class Evidence:
    """One attempt as progress reads it: ids, the skill, the verdict and the owner's correction."""

    id: int
    item_id: int
    skill: str
    verdict: str
    corrected: str = ""
    at: float = 0.0

    @property
    def effective(self) -> str:
        return self.corrected or self.verdict


@dataclass(frozen=True, slots=True)
class State:
    name: str
    evidence: list[int]
    why: str


@dataclass(frozen=True, slots=True)
class Proposal:
    kind: str  # level_up | level_down | pace_down
    reason: str
    evidence: list[int] = field(default_factory=list)
    level: str = ""
    minutes_week: int = 0


def _ids(attempts: Iterable[Evidence]) -> str:
    return ", ".join(str(a.id) for a in attempts)


def skill_state(attempts: Sequence[Evidence]) -> State:
    checked = [a for a in sorted(attempts, key=lambda a: (a.at, a.id)) if a.effective in _CHECKED]
    if not checked:
        return State("not started", [], "nothing checked yet")
    last = checked[-RUN:]
    recent = checked[-RECENT:]
    right = sum(1 for a in recent if a.effective == "correct")
    corrected = " (one or more corrected by you)" if any(a.corrected for a in last) else ""
    if len(last) == RUN and all(a.effective == "correct" for a in last):
        questions = len({a.item_id for a in last})
        if questions >= 2:
            return State("demonstrated", [a.id for a in last],
                         f"{RUN} right in a row on {questions} different questions (attempts "
                         f"{_ids(last)}){corrected}")  # fmt: skip
        return State("practising", [a.id for a in last],
                     f"{RUN} right in a row, but all on one question: it needs different "
                     f"questions (attempts {_ids(last)})")  # fmt: skip
    if len(checked) >= RUN and right <= 1:
        return State(
            "struggling",
            [a.id for a in recent],
            f"{right} right of the last {len(recent)} (attempts {_ids(recent)})",
        )
    if right and right < len(recent):
        return State("mixed", [a.id for a in recent],
                     f"{right} right of the last {len(recent)}, so not yet shown (attempts "
                     f"{_ids(recent)}){corrected}")  # fmt: skip
    return State(
        "practising",
        [a.id for a in checked],
        f"{len(checked)} checked so far; {RUN} right in a row shows it",
    )


def goal_report(ladder: Sequence[str], attempts: Sequence[Evidence]) -> dict:
    states = {skill: skill_state([a for a in attempts if a.skill == skill]) for skill in ladder}
    pending = [skill for skill in ladder if states[skill].name != "demonstrated"]
    return {"skills": states, "checkpoint": bool(ladder) and not pending,
            "next": pending[0] if pending else ""}  # fmt: skip


def proposals(
    ladder: Sequence[str],
    attempts: Sequence[Evidence],
    *,
    level: str,
    minutes_week: int,
    now: float,
    last_practice: float | None,
) -> list[Proposal]:
    """What the rules suggest changing, each with its reason and evidence. Applying one is the
    owner's choice (``learn.adjust``)."""
    found: list[Proposal] = []
    report = goal_report(ladder, attempts)
    if report["checkpoint"] and level in NEXT_LEVEL:
        shown = sorted({n for s in report["skills"].values() for n in s.evidence})
        found.append(Proposal("level_up", f"every {level} skill is demonstrated", shown,
                              level=NEXT_LEVEL[level]))  # fmt: skip
    checked = [a for a in sorted(attempts, key=lambda a: (a.at, a.id))
               if a.effective in _CHECKED and a.skill in ladder][-DOWN_WINDOW:]  # fmt: skip
    right = sum(1 for a in checked if a.effective == "correct")
    if len(checked) == DOWN_WINDOW and right * 3 <= DOWN_WINDOW and level in EASIER:
        found.append(Proposal("level_down", f"{right} right of the last {DOWN_WINDOW} at "
                                            f"{level}", [a.id for a in checked],
                              level=EASIER[level]))  # fmt: skip
    if last_practice is not None and now - last_practice >= IDLE_S and minutes_week > MIN_MINUTES:
        lighter = max(MIN_MINUTES, round(minutes_week * 2 / 3 / 30) * 30)
        if lighter < minutes_week:
            days = int((now - last_practice) // 86400)
            found.append(
                Proposal(
                    "pace_down",
                    f"no practice in {days} days: a lighter plan is easier to keep",
                    minutes_week=lighter,
                )
            )
    return found
