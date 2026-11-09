"""The learning capabilities' handlers (W16, documents/learning.md).

Every handler is rules over the owner's learning store (``memory/learning.py``): no model makes
or marks practice, and nothing here sends anything anywhere. The one model step, an explanation
(``capabilities/models/explain.py``), gets only the question and the excerpts the owner chose
that may leave; never an answer, a verdict or a progress state.

Items say where they came from: made by vesper's rules, vesper's reviewed bank (with its
source), or the owner's own materials (with the excerpt), so generated practice is never
presented as grounded.
"""

import time
from collections import Counter
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import PreconditionError

MAX_COUNT = 5
MAX_FILES = 200
MAX_EXCERPTS = 3000
EXCERPTS_SHOWN = 5
SHOWN_HISTORY = 30
_LABEL = {"generated": "made by vesper's rules", "material": "from your materials"}


def _store() -> Any:
    from vesper.memory import learning

    return learning.LearningStore(key=learning.store_key())


def _gate() -> Any:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    return EgressGate(Redactor())


def _level(words: str) -> str:
    from vesper.safety.sensitivity import Sensitivity

    found = _gate().classify(words)
    if found.level is Sensitivity.CRITICAL:
        raise PreconditionError("vesper never keeps a card number, an ID number or a key "
                                f"({', '.join(found.kinds)}); nothing was kept")  # fmt: skip
    return str(found.level)


def _masked(text: str) -> str:
    """CRITICAL values masked and keys redacted, as the trace store keeps words."""
    from vesper.safety.redaction import Redactor

    return Redactor().redact(_gate().classify(text).mask_critical(text))


def _hours(minutes: int) -> str:
    return f"{minutes // 60} h" + (f" {minutes % 60} min" if minutes % 60 else "") if minutes >= \
        60 else f"{minutes} min"  # fmt: skip


def _goal_line(goal: Any) -> str:
    return (f"learning goal {goal.id}: {goal.topic} ({goal.track}, {goal.level}, "
            f"{_hours(goal.minutes_week)} a week, check-ins every {goal.checkpoint_weeks} "
            "weeks)")  # fmt: skip


def _resolve(store: Any, topic: str) -> Any:
    """The goal the words name, else the goal of the newest question, else the only one."""
    from vesper.memory.learning import _normal

    goals = store.goals()
    if topic:
        found = store.find_goals(topic)
        if not found:
            said = _normal(topic)
            found = [g for g in goals if said and f" {said} " in f" {_normal(g.topic)} "]
        if len(found) > 1:  # "python web" names "python" too: the longer topic is the one meant
            longest = max(len(_normal(g.topic)) for g in found)
            found = [g for g in found if len(_normal(g.topic)) == longest]
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            raise PreconditionError("which learning goal: " +
                                    ", ".join(g.topic for g in found))  # fmt: skip
        raise PreconditionError(f'there is no learning goal for {topic}: say "I want to learn '
                                f'{topic}" first')  # fmt: skip
    if not goals:
        raise PreconditionError('there is no learning goal yet: say "I want to learn ..." first')
    if len(goals) == 1:
        return goals[0]
    row = store.conn.execute("SELECT goal_id FROM items ORDER BY id DESC LIMIT 1").fetchone()
    if row:
        newest = store.goal(int(row[0]))
        if newest is not None and newest.state == "active":
            return newest
    raise PreconditionError("which learning goal: " + ", ".join(g.topic for g in goals))


# ------------------------------------------------------------------ goals
def goal(topic: str, level: str = "beginner", minutes_week: int = 120,
         checkpoint_weeks: int = 2, _request_id: str | None = None) -> dict[str, Any]:  # fmt: skip
    from vesper.core import practice

    topic = " ".join(str(topic).split())
    if not topic:
        raise PreconditionError('say what to learn: "I want to learn linear algebra"')
    sensitivity = _level(topic)
    track = practice.track_of(topic)
    if level not in practice.LEVELS:
        raise PreconditionError("a level is beginner, intermediate or advanced")
    with _store() as store:
        kept, made = store.add_goal(topic, track, level, int(minutes_week),
                                    checkpoint_weeks=int(checkpoint_weeks) or 2,
                                    sensitivity=sensitivity,
                                    source_trace=_request_id or "")  # fmt: skip
    note = ""
    if track == "language" and "telugu" not in topic.lower():
        note = (" vesper's word bank is Telugu only for now: add your own materials for "
                f"{topic} (\"use <folder> for my {topic} learning\").")  # fmt: skip
    if track == "concepts":
        note = (" Practice comes from vesper's cited ML bank and, once you add them, your own "
                f"materials (\"use <folder> for my {topic} learning\").")  # fmt: skip
    lead = "Kept" if made else "You already have"
    said = f'{lead} {_goal_line(kept)}. Say "quiz me on {kept.topic}" to start.{note}'
    return {"said": said, "goal_id": kept.id, "goal_ids": [kept.id], "made": made,
            "track": kept.track, "level": kept.level}  # fmt: skip


# ------------------------------------------------------------------ practice
def _review_first(ladder: tuple[str, ...], evidence: list[Any], report: dict) -> list[str]:
    """Skills in the order to practise: one whose latest checked answer was not right first,
    then the first not yet shown, then the rest of the ladder after it."""
    latest: dict[str, str] = {}
    for attempt in sorted(evidence, key=lambda a: (a.at, a.id)):
        if attempt.effective in ("correct", "partial", "incorrect"):
            latest[attempt.skill] = attempt.effective
    review = [s for s in ladder if latest.get(s) in ("partial", "incorrect")
              and report["skills"][s].name != "demonstrated"]  # fmt: skip
    start = ladder.index(report["next"]) if report["next"] else 0
    rest = [s for s in ladder[start:] + ladder[:start] if s not in review]
    return review + rest


def _bank_size(track: str, level: str, skill: str) -> int:
    from vesper.core import practice

    if track == "code":
        return sum(1 for e in practice.code_bank() if e["level"] == level and e["skill"] == skill)
    if track == "concepts":
        return sum(1 for e in practice.concept_bank() if e["level"] == level
                   and e["skill"] == skill)  # fmt: skip
    if track == "language":
        return 2 * sum(1 for e in practice.language_bank()["entries"] if e["level"] == level
                       and e["skill"] == skill)  # fmt: skip
    return 0


def _fresh(track: str, level: str, skill: str, asked: Counter, start: int) -> tuple[Any, int]:
    """A question of this skill not asked before when the bank has one; a generated one is
    always new (another seed)."""
    from vesper.core import practice

    size = _bank_size(track, level, skill)
    tries = size or 1
    best = None
    for offset in range(tries):
        seed = start + offset
        item = practice.make_item(track, level, skill, seed=seed)
        if track == "math" or not asked[item.key]:
            return item, seed
        best = best or (item, seed)
    return best  # type: ignore[return-value]


def _origin(item: Any) -> str:
    if item.origin == "material":
        return f"from your materials: {item.citations[0]['title']}" if item.citations else \
            _LABEL["material"]  # fmt: skip
    if item.origin == "bank":
        if item.track == "language":
            return "from vesper's Telugu bank (not yet reviewed by a native speaker)"
        source = item.answer.get("source")
        return "from vesper's reviewed bank" + (f"; source: {source}" if source else "")
    return _LABEL["generated"]


def practice(topic: str = "", count: int = 1, _request_id: str | None = None) -> dict[str, Any]:
    from vesper.core import practice as rules
    from vesper.core.progress import goal_report

    count = max(1, min(MAX_COUNT, int(count or 1)))
    with _store() as store:
        open_item = store.open_item() if not topic else None
        chosen = store.goal(open_item.goal_id) if open_item else _resolve(store, topic)
        ladder = rules.skills(chosen.track, chosen.level)
        evidence = store.evidence(chosen.id)
        report = goal_report(ladder, evidence)
        order = _review_first(ladder, evidence, report)
        kept = store.items(chosen.id)
        asked = Counter(i.key for i in kept)
        per_skill = Counter(i.skill for i in kept)
        excerpts = [e for e in store.excerpts(chosen.id) if not asked[f"excerpt:{e['id']}"]]
        made: list[tuple[int, Any]] = []
        for position in range(count):
            item = None
            if excerpts and position % 2 == 1 or (excerpts and chosen.track == "concepts"
                                                   and not order):  # fmt: skip
                while excerpts and item is None:
                    excerpt = excerpts.pop(0)
                    item = rules.material_item(excerpt, chosen.track, chosen.level)
                seed = 0
            if item is None:
                skill = order[position % len(order)]
                item, seed = _fresh(chosen.track, chosen.level, skill, asked,
                                    chosen.id * 1000 + per_skill[skill] + position)  # fmt: skip
                per_skill[skill] += 1
            asked[item.key] += 1
            number = store.add_item(chosen.id, item, seed=seed, source_trace=_request_id or "")
            made.append((number, item))
        pending = _pending(store, chosen, ladder)
    questions = [f"Question {n} · {i.skill} ({i.level}) · {_origin(i)}\n{i.prompt}"
                 for n, i in made]  # fmt: skip
    first = made[0][0]
    how = (f'Answer with "answer {first}: ..."' if len(made) == 1
           else 'Answer each with "answer N: ...", N its number')  # fmt: skip
    said = "\n\n".join(questions) + f"\n\n{how}." + pending
    return {"said": said, "questions": questions, "item_ids": [n for n, _ in made],
            "goal_id": chosen.id}  # fmt: skip


def _pending(store: Any, chosen: Any, ladder: tuple[str, ...]) -> str:
    """Store what the rules propose now, and say every open proposal for this goal."""
    from vesper.core.progress import proposals

    for found in proposals(ladder, store.evidence(chosen.id), level=chosen.level,
                           minutes_week=chosen.minutes_week, now=time.time(),
                           last_practice=store.last_practice(chosen.id)):  # fmt: skip
        store.add_proposal(chosen.id, found)
    lines = []
    for kept in store.proposals(chosen.id):
        change = (f"move to {kept.level}" if kept.kind in ("level_up", "level_down")
                  else f"practise {_hours(kept.minutes_week)} a week")  # fmt: skip
        lines.append(f"Learning change {kept.id} is waiting: {change} ({kept.reason}). Say "
                     f"\"accept learning change {kept.id}\" or \"decline learning change "
                     f"{kept.id}\".")  # fmt: skip
    return ("\n\n" + "\n".join(lines)) if lines else ""


# ------------------------------------------------------------------ answers
def _state_line(store: Any, goal_id: int, skill: str) -> str:
    from vesper.core.progress import skill_state

    state = skill_state([e for e in store.evidence(goal_id) if e.skill == skill])
    return f"{skill}: {state.name} ({state.why})"


def answer(given: str = "", item: int = 0, attempt: int = 0,
           _request_id: str | None = None) -> dict[str, Any]:  # fmt: skip
    from vesper.core import practice as rules

    with _store() as store:
        if attempt:
            return _recheck(store, int(attempt))
        if not str(given).strip():
            raise PreconditionError('say the answer after "answer:"')
        found = store.item(int(item)) if item else store.open_item()
        if found is None:
            if item:
                raise PreconditionError(f"there is no question {item}")
            raise PreconditionError('there is no question waiting: say "quiz me" for one')
        verdict = rules.check(found.as_practice(), str(given))  # marked as typed, kept masked
        number = store.add_attempt(found.id, _masked(str(given)), verdict,
                                   source_trace=_request_id or "")  # fmt: skip
        state = _state_line(store, found.goal_id, found.skill)
    said = f"Attempt {number} on question {found.id}: {verdict.feedback}\n\n{state}."
    return {
        "said": said,
        "verdict": verdict.verdict,
        "attempt_id": number,
        "attempt_ids": [number],
        "item_id": found.id,
        "checker": verdict.checker,
    }


def _recheck(store: Any, number: int) -> dict[str, Any]:
    from vesper.core import practice as rules

    kept = store.attempt(number)
    if kept is None:
        raise PreconditionError(f"there is no attempt {number}")
    if kept.verdict != "unchecked":
        raise PreconditionError(f"attempt {number} was already checked: {kept.verdict}")
    found = store.item(kept.item_id)
    verdict = rules.check(found.as_practice(), kept.answer)
    if verdict.verdict != "unchecked":
        store.recheck(number, verdict)
    state = _state_line(store, found.goal_id, found.skill)
    said = f"Attempt {number} on question {found.id}: {verdict.feedback}\n\n{state}."
    return {
        "said": said,
        "verdict": verdict.verdict,
        "attempt_id": number,
        "attempt_ids": [number],
        "item_id": found.id,
        "checker": verdict.checker,
    }


def correct(attempt: int, verdict: str, why: str = "",
            _request_id: str | None = None) -> dict[str, Any]:  # fmt: skip
    from vesper.memory.learning import LearningError

    with _store() as store:
        try:
            kept = store.correct(int(attempt), verdict, why)
        except LearningError as error:
            raise PreconditionError(str(error)) from None
        found = store.item(kept.item_id)
        state = _state_line(store, found.goal_id, found.skill)
    reason = f" because {kept.corrected_why}" if kept.corrected_why else ""
    said = (f"Attempt {kept.id} is corrected by you to {kept.corrected}{reason} (the checker "
            f"said {kept.verdict}; both are kept).\n\n{state}.")  # fmt: skip
    return {"said": said, "attempt_id": kept.id, "attempt_ids": [kept.id],
            "corrected": kept.corrected}  # fmt: skip


# ------------------------------------------------------------------ progress and history
def progress(topic: str = "") -> dict[str, Any]:
    from vesper.core import practice as rules
    from vesper.core.progress import goal_report, skill_state

    with _store() as store:
        goals = [_resolve(store, topic)] if topic else store.goals()
        if not goals:
            return {"said": 'There is no learning goal yet: say "I want to learn ..." to start.',
                    "lines": [], "goals": 0}  # fmt: skip
        lines: list[str] = []
        blocks = []
        for kept in goals:
            ladder = rules.skills(kept.track, kept.level)
            evidence = store.evidence(kept.id)
            report = goal_report(ladder, evidence)
            rows = [f"  {skill}: {state.name} ({state.why})"
                    for skill, state in report["skills"].items()]  # fmt: skip
            own = [e for e in evidence if e.skill == rules.MATERIAL_SKILL]
            if own:
                state = skill_state(own)
                rows.append(f"  {rules.MATERIAL_SKILL}: {state.name} ({state.why})")
            checkpoint = ("every skill of this level is demonstrated" if report["checkpoint"]
                          else f"next: {report['next']}")  # fmt: skip
            pending = _pending(store, kept, ladder)
            block = f"{kept.topic} ({kept.level}): {checkpoint}\n" + "\n".join(rows) + pending
            blocks.append(block)
            lines.extend([f"{kept.topic} ({kept.level}): {checkpoint}", *rows])
    said = ("\n\n".join(blocks) + "\n\nOnly checked answers count: time spent and unchecked "
            "answers never do.")  # fmt: skip
    return {"said": said, "lines": lines, "goals": len(goals)}


def _ago(moment: float) -> str:
    seconds = max(0, time.time() - moment)
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    return f"{int(seconds // 86400)} days ago"


def history(topic: str = "") -> dict[str, Any]:
    with _store() as store:
        goal_id = _resolve(store, topic).id if topic else None
        attempts = store.attempts(goal_id)
    shown = []
    for kept in reversed(attempts[-SHOWN_HISTORY:]):
        first = (kept.answer.strip().splitlines() or [""])[0][:60]
        fixed = f" (you: {kept.corrected})" if kept.corrected else ""
        shown.append(f"attempt {kept.id} · question {kept.item_id} · {kept.skill} · "
                     f"{kept.verdict}{fixed} · {_ago(kept.at)}: {first}")  # fmt: skip
    said = (f"{len(attempts)} answers kept." if attempts else "No answers kept yet.") + (
        ' Correct one with "attempt N was right because ...".' if attempts else ""
    )
    return {"said": said, "attempts": shown, "count": len(attempts)}


# ------------------------------------------------------------------ changes, plans, schedules
def adjust(change: int, accept: bool, _request_id: str | None = None) -> dict[str, Any]:
    from vesper.memory.learning import LearningError

    with _store() as store:
        try:
            decided = store.decide(int(change), accept=bool(accept))
        except LearningError as error:
            raise PreconditionError(str(error)) from None
        kept = store.goal(decided.goal_id)
        if not accept:
            said = f"Learning change {decided.id} is declined; nothing changed."
        elif decided.kind in ("level_up", "level_down"):
            kept = store.set_goal(kept.id, level=decided.level)
            said = (f"Learning change {decided.id} is accepted: {kept.topic} is now practised at "
                    f"{kept.level}.")  # fmt: skip
        else:
            kept = store.set_goal(kept.id, minutes_week=decided.minutes_week)
            said = (f"Learning change {decided.id} is accepted: {kept.topic} is now "
                    f"{_hours(kept.minutes_week)} a week.")  # fmt: skip
            if kept.series_id:
                said += (" Its scheduled sessions keep their length: schedule it again to "
                         "change them.")  # fmt: skip
    return {"said": said, "change": decided.id, "state": decided.state, "goal_id": kept.id,
            "level": kept.level, "minutes_week": kept.minutes_week}  # fmt: skip


def _sessions(minutes: int) -> int:
    return 2 if minutes <= 90 else 3 if minutes <= 180 else 4 if minutes <= 300 else 5


def plan(topic: str = "") -> dict[str, Any]:
    from vesper.core import practice as rules
    from vesper.core.progress import goal_report

    with _store() as store:
        kept = _resolve(store, topic)
        report = goal_report(rules.skills(kept.track, kept.level), store.evidence(kept.id))
        has_materials = bool(store.materials(kept.id))
    sessions = _sessions(kept.minutes_week)
    each = max(10, kept.minutes_week // sessions // 5 * 5)
    todo = [s for s, state in report["skills"].items() if state.name != "demonstrated"][:3]
    lines = [f"{sessions} sessions a week of {each} minutes ({_hours(sessions * each)} of your "
             f"{_hours(kept.minutes_week)})",
             "each session: questions until two are wrong in a row, then read the worked "
             "solutions",
             ("next skills: " + ", ".join(todo)) if todo else "every skill of this level is "
             "shown: practice keeps it, and moving up is proposed",
             f"check-in every {kept.checkpoint_weeks} weeks: vesper proposes a change only "
             "when your answers show one"]  # fmt: skip
    if has_materials:
        lines.append("every other question comes from your materials")
    said = (f"A plan for {kept.topic}:\n- " + "\n- ".join(lines) + "\n\nTo put it in your "
            f"commitments, say \"schedule my {kept.topic} practice every monday and thursday "
            "at 7pm\" (any days and time).")  # fmt: skip
    return {"said": said, "plan": lines, "sessions": sessions, "minutes_each": each,
            "goal_id": kept.id}  # fmt: skip


def schedule(topic: str, rule: str, _request_id: str | None = None) -> dict[str, Any]:
    from vesper.capabilities.tools import commitments
    from vesper.core import recurrence
    from vesper.memory.commitments import CommitmentError

    try:
        repeat = recurrence.read_rule(str(rule))
    except recurrence.RuleError as error:
        raise PreconditionError(str(error)) from None
    with _store() as store:
        kept = _resolve(store, topic)
        if kept.series_id:
            raise PreconditionError(f"{kept.topic} is already scheduled (repeating commitment "
                                    f"series {kept.series_id}): stop it first, then schedule "
                                    "it again")  # fmt: skip
    per_week = (
        len(repeat.weekdays)
        if repeat.freq == "weekly"
        else (7 // max(1, repeat.interval) if repeat.freq == "daily" else 1)
    )
    each = max(15, kept.minutes_week // max(1, per_week))
    now = commitments._now()  # noqa: SLF001 - one clock for the rules and the handlers
    with commitments._store() as kept_commitments:  # noqa: SLF001 - the store W07's handlers use
        try:
            series, first, _ = kept_commitments.add_series(
                f"practice {kept.topic}", repeat, sensitivity=kept.sensitivity,
                starts=now.date(), effort_minutes=each, source_trace_id=_request_id,
                now=now.timestamp(),
            )  # fmt: skip
        except CommitmentError as error:
            raise PreconditionError(str(error)) from None
    with _store() as store:
        store.set_goal(kept.id, series_id=series.id)
    said = (f"Scheduled: practice {kept.topic}, {repeat.said()}, {each} minutes each (a "
            f"repeating commitment, series {series.id}). Plan or book its blocks as any "
            "commitment's: \"plan my week\".")  # fmt: skip
    return {"said": said, "series_id": series.id,
            "commitment_ids": [first.id] if first else [], "goal_id": kept.id,
            "minutes_each": each}  # fmt: skip


# ------------------------------------------------------------------ materials
def _corpus_rules() -> tuple[list[Path], list[Path]]:
    """The owner's own corpus rules, when they have a corpus: folders never read, and folders
    whose files stay on this machine. A learning material keeps them too."""
    try:
        from vesper.cli.store import store_key
        from vesper.memory.corpus.store import CorpusStore, default_path

        if not default_path().is_file():
            return [], []
        with CorpusStore(default_path(), key=store_key()) as corpus:
            entries = corpus.sources()
    except Exception:  # noqa: BLE001 - no corpus, or one that cannot be read: its rules are none
        return [], []
    never = [Path(e.path) for e in entries if e.kind == "never_index"]
    local = [Path(e.path) for e in entries if e.kind == "local_only" or e.local_only]
    return never, local


def _excerpts_of(path: Path, file_type: str, local_only: bool, name: str,
                 gate: Any) -> list[tuple[str, str, str, bool]]:  # fmt: skip
    from vesper.memory.corpus.chunkers import ChunkError, chunk_file
    from vesper.safety.redaction import Redactor

    try:
        pieces = chunk_file(path, file_type)
    except ChunkError:
        return []
    redactor = Redactor()
    rows = []
    for piece in pieces:
        found = gate.classify(piece.text)
        text = redactor.redact(found.mask_critical(piece.text))
        rows.append((piece.title(name), text, str(found.level),
                     local_only or str(found.level) != "NORMAL"))  # fmt: skip
    return rows


def add_material(topic: str, path: str, _request_id: str | None = None) -> dict[str, Any]:
    from vesper.memory.corpus import sources

    target = Path(str(path))
    if not target.is_absolute():
        raise PreconditionError(f"{path} is not a full path; vesper never guesses where a file is")
    never, local_under = _corpus_rules()
    gate = _gate()
    rows: list[tuple[str, str, str, bool]] = []
    files = skipped = 0
    try:
        if target.is_dir():
            root = sources.check_source(target, "index")
            for found in sources.walk(root, never=never, local_only_under=local_under):
                if isinstance(found, sources.Skipped):
                    skipped += 1
                    continue
                if files >= MAX_FILES or len(rows) >= MAX_EXCERPTS:
                    skipped += 1
                    continue
                files += 1
                rows.extend(_excerpts_of(found.path, found.file_type, found.local_only,
                                         found.path.name, gate))  # fmt: skip
            kind, title = "folder", root.name
        else:
            root = sources.check_source(target, "file")
            file_type = sources.file_type(root)
            if file_type is None:
                raise PreconditionError(f"vesper does not read {root.suffix or 'that'} files")
            if sources.credential_like(root.name):
                raise PreconditionError(f"{root.name} is named like a credential: it is never "
                                        "read")  # fmt: skip
            if any(root.is_relative_to(n) for n in never):
                raise PreconditionError(f"{root} is marked never to be read")
            files = 1
            rows = _excerpts_of(
                root, file_type, any(root.is_relative_to(p) for p in local_under), "", gate
            )
            kind, title = "file", root.name
    except sources.SourceError as error:
        raise PreconditionError(str(error)) from None
    if not rows:
        raise PreconditionError(f"nothing readable was found in {target}")
    rows = rows[:MAX_EXCERPTS]
    with _store() as store:
        kept = _resolve(store, topic)
        material = store.add_material(kept.id, kind, str(root), title, rows,
                                      source_trace=_request_id or "")  # fmt: skip
    staying = sum(1 for r in rows if r[3])
    note = f"; {staying} stay on this machine" if staying else ""
    passed = f" ({skipped} files not read)" if skipped else ""
    said = (
        f"Added {files} {'file' if files == 1 else 'files'}{passed} to your {kept.topic} "
        f"materials: {len(rows)} excerpts{note}. Questions now come from them too, cited."
    )
    return {"said": said, "material_id": material.id, "files": files, "excerpts": len(rows),
            "staying": staying, "goal_id": kept.id}  # fmt: skip


MAX_LIBRARY = 12


def _library_rows(topic: str) -> list[tuple[str, str, str, bool]]:
    """The owner's library on a topic, by word search. Local only: never to a hosted model."""
    from vesper.memory.knowledge import store as library
    from vesper.memory.knowledge.retrieve import Retriever

    if not Path(library.default_path()).is_file():
        raise PreconditionError("there is no library yet: add a book with vesper knowledge add")
    with library.KnowledgeStore(key=library.store_key()) as store:
        found = Retriever(store).search(topic, k=MAX_LIBRARY, ways=("bm25",), rerank=False)
    return [(p.title, p.text, p.sensitivity, True) for p in found.passages]


def add_library(topic: str, _request_id: str | None = None) -> dict[str, Any]:
    """Passages of the owner's library become material for a goal: practice is made by rule."""
    with _store() as store:
        kept = _resolve(store, topic)
        rows = _library_rows(kept.topic)
        if not rows:
            raise PreconditionError(f"your library has nothing on {kept.topic}")
        material = store.add_material(kept.id, "library", f"library:{kept.topic}",
                                      f"your library on {kept.topic}", rows,
                                      source_trace=_request_id or "")  # fmt: skip
    said = (f"Added {len(rows)} passages from your library to your {kept.topic} materials; "
            'questions can now come from them. To read one word for word, ask "what does my '
            f'library say about {kept.topic}". They stay on this machine.')  # fmt: skip
    return {"said": said, "material_id": material.id, "excerpts": len(rows), "goal_id": kept.id}


def keep_paper(topic: str, paper: str, title: str = "",
               _request_id: str | None = None) -> dict[str, Any]:  # fmt: skip
    """A paper fetched by ``paper.fetch`` (public), split into its sections as excerpts."""
    from vesper.capabilities.models.teaching import read_paper
    from vesper.memory.corpus.chunkers import pack

    markdown = Path(str(paper)).read_text(encoding="utf-8")
    named, sections = read_paper(markdown)
    rows = []
    for section in sections:
        for piece in pack([p for p in section.text.split("\n\n") if p.strip()]):
            rows.append((section.title, piece, "NORMAL", False))
    if not rows:
        raise PreconditionError("the paper has no sections vesper could read")
    with _store() as store:
        kept = _resolve(store, topic)
        material = store.add_material(
            kept.id,
            "paper",
            title or named,
            title or named,
            rows[:MAX_EXCERPTS],
            source_trace=_request_id or "",
        )
    said = (
        f'Added "{title or named}" to your {kept.topic} materials: {len(sections)} '
        f"sections, {len(rows)} excerpts. Questions now come from it too, cited."
    )
    return {"said": said, "material_id": material.id, "excerpts": len(rows),
            "goal_id": kept.id}  # fmt: skip


def excerpts(question: str, topic: str = "") -> dict[str, Any]:
    """The excerpts of the goal's materials nearest the question, by shared content words
    weighted by how rare each word is among them. Only those that may leave are given on; the
    rest are counted. No goal or no materials: the explanation is generated, and says so."""
    from math import log

    from vesper.core.evidence import content

    with _store() as store:
        try:
            kept = _resolve(store, topic)
        except PreconditionError:
            kept = None
        rows = store.excerpts(kept.id) if kept else []
    asked = content(question)
    level = kept.level if kept else "beginner"
    if not rows or not asked:
        return {"excerpts": [], "withheld": 0, "mode": "generated", "level": level,
                "goal": kept.topic if kept else ""}  # fmt: skip
    documents = [content(r["title"] + " " + r["text"]) for r in rows]
    weight = {w: log(1 + len(rows) / (1 + sum(1 for d in documents if w in d))) for w in asked}
    scored = sorted(((sum(weight[w] for w in asked & d), -r["id"], r)
                     for d, r in zip(documents, rows, strict=True)), reverse=True)  # fmt: skip
    near = [r for score, _, r in scored if score > 0][:EXCERPTS_SHOWN]
    given = [r for r in near if r["may_leave"]]
    shown = [{"n": n, "title": r["title"], "text": r["text"]} for n, r in enumerate(given, 1)]
    return {"excerpts": shown, "withheld": len(near) - len(given),
            "mode": "materials" if shown else "generated", "level": level,
            "goal": kept.topic if kept else ""}  # fmt: skip


for _handler in (goal, practice, answer, correct, adjust, schedule, add_material, keep_paper):
    _handler.accepts_request_id = True  # type: ignore[attr-defined]  # runtime metadata, never a parameter


def ids_in(outputs: Any, key: str) -> list[int]:
    found: list[int] = []
    for output in outputs or []:
        if isinstance(output, dict) and isinstance(output.get(key), list):
            found.extend(int(v) for v in output[key] if isinstance(v, int))
    return found
