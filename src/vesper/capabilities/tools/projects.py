"""``project.switch``, ``project.log_decision``, ``project.decisions``, ``project.standup``: the
owner's projects (2026-10-17, feature 7 of the engineer features; documents/engineer-features.md
section 7).

The store is ``memory/projects.py``. A project is a name and a folder, made only when the owner
names both; the active one is the one they said they work on. Decisions are logged only when they
ask in so many words, CRITICAL ones refused; nothing is inferred. **The standup reads only this
machine**: the project's own git history and changes (the project's MinGit, read-only), the
decisions logged and the coding work handed over on it since the last working day. Nothing goes
to a model or the network.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import PreconditionError

COMMITS_SHOWN = 10
COMMITS_COUNTED = 1000  # a standup counts at most this many commits since the last working day
DECISIONS_SHOWN = 30


def _store() -> Any:
    from vesper.memory.projects import ProjectStore, store_key

    return ProjectStore(key=store_key())


def _target(store: Any, project: str) -> Any:
    """The project named, else the active one; a question when there is neither."""
    if project:
        found = store.find(project)
        if found is None:
            known = ", ".join(p.name for p in store.all()) or "none yet"
            raise PreconditionError(f"vesper has no project called {project} (projects: {known})")
        return found
    found = store.active()
    if found is None:
        raise PreconditionError('no project is active: say "switch to the <name> project" first, '
                                "or name it")  # fmt: skip
    return found


# ------------------------------------------------------------------ switching
def switch(name: str = "", folder: str = "") -> dict[str, Any]:
    from vesper.memory.projects import MAX_PROJECTS

    name = " ".join(str(name or "").split())
    if not name:
        raise PreconditionError('say which project: "switch to the <name> project"')
    with _store() as store:
        before = store.active()
        found = store.find(name)
        created = False
        if found is None:
            if not folder:
                raise PreconditionError(
                    f'vesper has no project called {name}: say its folder ("start a project '
                    f'called {name} in D:\\code\\{name}")'
                )
            root = Path(folder)
            if not root.is_absolute() or not root.is_dir():
                raise PreconditionError(f"{folder} is not a folder written out in full")
            taken = next((p for p in store.all() if Path(p.root) == root), None)
            if taken is not None:
                raise PreconditionError(f"{root} is already the project {taken.name}")
            if len(store.all()) >= MAX_PROJECTS:
                raise PreconditionError(f"{MAX_PROJECTS} projects are kept already")
            found = store.create(name, str(root))
            created = True
        store.set_active(found.id)
    if created:
        said = f"Started the project {found.name} in {found.root}; working on it now."
    else:
        said = f"Working on {found.name} ({found.root})."
    result: dict[str, Any] = {"project": found.name, "root": found.root, "created": created,
                              "before": before.name if before else "", "said": said}  # fmt: skip
    if created:  # forgetting the request that made it removes the project
        result["project_id"] = found.id
    return result


# ------------------------------------------------------------------ decisions
def log_decision(text: str = "", project: str = "") -> dict[str, Any]:
    from vesper.memory.projects import MAX_DECISION_CHARS
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity

    words = " ".join(str(text or "").split())
    if not words:
        raise PreconditionError('say the decision: "log a decision: <what was decided>"')
    if len(words) > MAX_DECISION_CHARS:
        raise PreconditionError(f"a decision is at most {MAX_DECISION_CHARS} characters")
    found = EgressGate(Redactor()).classify(words)
    if found.level is Sensitivity.CRITICAL:
        raise PreconditionError("vesper never keeps a card number, an ID number or a key "
                                f"({', '.join(found.kinds)}); nothing was logged")  # fmt: skip
    with _store() as store:
        target = _target(store, project)
        decision = store.log(target.id, words, found.level.value)
        count = len(store.decisions(target.id))
    return {"project": target.name, "decision": words, "decision_id": decision.id,
            "count": count, "said": f"Logged for {target.name}: {words}"}  # fmt: skip


def _about(topic: str, text: str) -> bool:
    """The radar's word rule: every content word of the topic (or of one alternative) is in the
    decision, plural or singular."""
    from vesper.capabilities.tools.research import matches, words

    return matches(topic, words(text))


def decisions(asked: str = "", project: str = "", about: str = "") -> dict[str, Any]:
    with _store() as store:
        target = _target(store, project)
        found = store.decisions(target.id)
    if about:
        found = [d for d in found if _about(about, d.text)]
    rows = [f"{datetime.fromtimestamp(d.decided_at):%d %b %Y}: {d.text}"
            for d in found[:DECISIONS_SHOWN]]  # fmt: skip
    what = f" about {about}" if about else ""
    if not rows:
        said = f"No decision{what} is logged for {target.name}."
    else:
        said = (f"{len(found)} decision{'s' if len(found) != 1 else ''}{what} for {target.name}; "
                f"the latest: {found[0].text}")  # fmt: skip
    return {"project": target.name, "decisions": rows, "count": len(found), "said": said}


# ------------------------------------------------------------------ the standup
def last_working_day(now: datetime) -> datetime:
    """Midnight starting the last working day: Friday on a Monday (or a weekend), else
    yesterday."""
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    back = {0: 3, 6: 2, 5: 1}.get(today.weekday(), 1)  # Monday, Sunday, Saturday
    return today - timedelta(days=back)


def _since_words(since: datetime, now: datetime) -> str:
    if (now.date() - since.date()).days == 1:
        return "since yesterday"
    return f"since {since:%A}"


@dataclass(frozen=True, slots=True)
class _Git:
    top: Path | None  # the repository's top folder; None when the project's folder is not one
    commits: list[str]  # "abc1234 subject", newest first, at most COMMITS_SHOWN
    count: int  # every commit since, not only those listed
    uncommitted: int


def _git_activity(root: str, since: datetime) -> _Git:
    """The project's own history since ``since`` and its uncommitted changes, read with the
    project's MinGit (read-only: no optional locks, no hooks, no config of the owner's)."""
    from vesper.core import reposcan

    try:
        top = reposcan.top_level(Path(root))
        status = reposcan.git(top, "--no-optional-locks", "status", "--porcelain")
    except reposcan.RepoError:
        return _Git(None, [], 0, 0)
    uncommitted = len([line for line in status.splitlines() if line.strip()])
    try:  # one call lists and counts (each git start costs ~180 ms on battery)
        log = reposcan.git(top, "log", f"--since={since.isoformat()}", "--no-merges",
                           "--pretty=format:%h%x09%s", f"-n{COMMITS_COUNTED}")  # fmt: skip
    except reposcan.RepoError:  # a repository with no commit yet
        return _Git(top, [], 0, uncommitted)
    commits = []
    for line in log.splitlines():
        sha, _, subject = line.partition("\t")
        if sha.strip():
            commits.append(f"{sha.strip()} {' '.join(subject.split())[:120]}")
    return _Git(top, commits[:COMMITS_SHOWN], len(commits), uncommitted)


def _agent_work(folders: set[Path], since: float) -> list[str]:
    """The work handed to the coding agent on the project since, by vesper's own record."""
    from vesper.memory import agentruns

    store = agentruns.open_if_any(key=agentruns.store_key())
    if store is None:
        return []
    with store:
        runs = [r for r in store.all() if r.started_at >= since and _same(r.repo, folders)]
    return [f"{r.task} ({r.state})" for r in runs]


def _same(folder: str, folders: set[Path]) -> bool:
    try:
        return Path(folder).resolve() in folders
    except OSError:
        return False


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'s' if count != 1 else ''}"


def standup(asked: str = "", project: str = "") -> dict[str, Any]:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity

    now = datetime.now()
    since = last_working_day(now)
    with _store() as store:
        target = _target(store, project)
        logged = store.decisions(target.id, since=since.timestamp())
    git = _git_activity(target.root, since)
    folders = {Path(target.root).resolve()} | ({git.top.resolve()} if git.top else set())
    agents = _agent_work(folders, since.timestamp())
    parts = []
    if git.top is None:
        parts.append("its folder is not a git repository, so no commits were read")
    else:
        parts.append(_plural(git.count, "commit"))
        subject = git.commits[0].split(" ", 1)[-1] if git.commits else ""
        if subject and EgressGate(Redactor()).classify(subject).level is Sensitivity.NORMAL:
            parts[0] += f", the latest '{subject}'"  # a private subject is listed, never said
        if git.uncommitted:
            parts.append(_plural(git.uncommitted, "uncommitted change"))
    if logged:
        parts.append(f"{_plural(len(logged), 'decision')} logged")
    if agents:
        parts.append(f"{_plural(len(agents), 'task')} handed to the coding agent")
    said = f"On {target.name} {_since_words(since, now)}: " + "; ".join(parts) + "."
    return {"project": target.name, "root": target.root,
            "since": since.isoformat(timespec="minutes"), "commits": git.commits,
            "commit_count": git.count, "uncommitted": git.uncommitted,
            "decisions": [d.text for d in logged], "agents": agents, "said": said}  # fmt: skip


DECIDED_SAID = 5  # decisions said in answer to "what did we decide about X"; the rest counted


def decided_answer(topic: str, project: str | None = None) -> str | None:
    """ "What did we decide about X", from the decision log (core/orchestrator.py, by rule): the
    decisions about X logged for the project named, else for the active one, else for any
    project. None when none is logged: the request then goes on as before (the owner's files)."""
    from vesper.memory.projects import open_if_any, store_key

    store = open_if_any(key=store_key())
    if store is None:
        return None
    with store:
        if project:
            named = store.find(project)
            scopes = [[named]] if named is not None else []
        else:
            active = store.active()
            scopes = ([[active]] if active is not None else []) + [store.all()]
        found: list[tuple[Any, Any]] = []
        for scope in scopes:
            found = [(p, d) for p in scope for d in store.decisions(p.id) if _about(topic, d.text)]
            if found:
                break
    if not found:
        return None
    found.sort(key=lambda pair: pair[1].decided_at, reverse=True)
    names = list(dict.fromkeys(p.name for p, _ in found))
    where = names[0] if len(names) == 1 else "your projects"
    said = []
    for p, d in found[:DECIDED_SAID]:
        which = "" if len(names) == 1 else f", {p.name}"
        said.append(f"{d.text} ({datetime.fromtimestamp(d.decided_at):%d %b %Y}{which})")
    if len(found) == 1:
        return f"You logged this for {where}: {said[0]}."
    answer = f"You logged {len(found)} decisions about {topic} for {where}: {'; '.join(said)}."
    if len(found) > DECIDED_SAID:
        answer += f" {len(found) - DECIDED_SAID} more: vesper projects decisions."
    return answer


def morning_line() -> str:
    """For the morning briefing: the active project's standup in one sentence; "" when no
    project is active or it cannot be read (the briefing is given without it)."""
    from vesper.memory.projects import open_if_any, store_key

    try:
        store = open_if_any(key=store_key())
        if store is None:
            return ""
        with store:
            if store.active() is None:
                return ""
        return str(standup()["said"])
    except Exception:  # noqa: BLE001 - the briefing is given without it
        return ""


def current(asked: str = "") -> dict[str, Any]:
    """project.current: which project is active, and every project kept, from vesper's store."""
    found = projects_now()
    rows = [f"{name}{' (active)' if name == found['active'] else ''}: {root}, "
            f"{_plural(count, 'decision')}" for name, root, count in found["projects"]]  # fmt: skip
    roots = {name: root for name, root, _ in found["projects"]}
    if not rows:
        said = ('No project yet. Start one with its folder: "start a project called atlas in '
                'D:\\code\\atlas".')  # fmt: skip
    elif found["active"] is None:
        said = (f"No project is active; {_plural(len(rows), 'project')} kept: "
                f"{', '.join(roots)}.")  # fmt: skip
    else:
        others = [name for name in roots if name != found["active"]]
        said = f"You're working on {found['active']} ({roots[found['active']]})."
        if others:
            said += f" Also kept: {', '.join(others)}."
    return {"active": found["active"] or "", "projects": rows, "count": len(rows), "said": said}


def projects_now() -> dict[str, Any]:
    """For ``vesper projects`` and project.current: every project, and which is active."""
    from vesper.memory.projects import open_if_any, store_key

    store = open_if_any(key=store_key())
    if store is None:
        return {"projects": [], "active": None}
    with store:
        active = store.active()
        return {"projects": [(p.name, p.root, len(store.decisions(p.id))) for p in store.all()],
                "active": active.name if active else None}  # fmt: skip
