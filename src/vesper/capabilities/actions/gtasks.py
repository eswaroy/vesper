"""``tasks.sync_google``: vesper's reminders kept in step with a Google Tasks list (2026-10-17,
feature 9 of documents/engineer-features.md).

**The permission is the owner's**: Google Tasks is not among the three scopes granted on
2026-10-09; it is asked for only when the owner runs ``vesper google auth --with tasks``. Until
then this capability says so, and changes nothing (``google.require``, and Google's own 403 put
in the same words by ``google.refused``).

**One list, vesper's**: the reminders live in a Google Tasks list named "vesper" (made at the
first sync, after the gate). Nothing outside that list is read or touched.

**An ACTION in two phases.** The plan reads both sides and lists every change; the gate shows them
all; apply makes exactly those, once:

- an open reminder with no task gets one (its words, and its day: Google Tasks keeps no time);
- a reminder done or cancelled here completes its task there;
- a task completed in Google Tasks marks its reminder done here;
- a task the owner added to the list in Google Tasks becomes a reminder here (their own words);
- a task deleted there, or a reminder deleted here, is unlinked and said, never recreated (two
  places deleting and recreating each other's work is how a sync loops).

Each change in Google goes through the undo journal's ``remote`` primitive (service ``gtasks``):
``vesper undo`` deletes a task vesper made and reopens one it completed, each only if the task is
still as vesper left it (its etag). The list itself stays. A reminder marked done here is reopened
with ``vesper reminders reopen N``, and one brought in from Google Tasks goes with ``vesper
reminders delete N`` or ``vesper forget`` of the request (``reminder_ids``).

**Ids only on disk**: which task stands for which reminder is kept in ``data/google/tasks.json``,
never their words. Every call goes through ``google.Session`` at the HIGH ceiling: a reminder's
words may go to the owner's own Google account; a CRITICAL value never does (the reminders store
refuses one, and the egress gate checks every body).
"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import CapabilityError

API = "https://tasks.googleapis.com/tasks/v1"
HOST = "tasks.googleapis.com"
SERVICE = "Google Tasks"
LIST_TITLE = "vesper"
MAX_TASKS = 1000
MAX_TITLE = 1024
MAX_IMPORTED = 300  # a reminder's own cap (memory/reminders.MAX_CHARS)

session_factory: Any = None  # seam for the tests: something with ``call``
reminders_factory: Any = None  # seam for the tests: a ReminderStore
links_file: Path | None = None  # seam for the tests: where the links are kept


def _session() -> Any:
    if session_factory is not None:
        return session_factory()
    from vesper.capabilities.tools import google

    google.require("tasks")
    return google.Session()


def _reminders() -> Any:
    if reminders_factory is not None:
        return reminders_factory()
    from vesper.memory.reminders import ReminderStore, store_key

    return ReminderStore(key=store_key())


def _call(session: Any, method: str, url: str, body: dict | None = None) -> dict[str, Any]:
    """One call to Google Tasks; a refusal of the permission said in words that say what to do."""
    from vesper.capabilities.tools import google, web

    try:
        return session.call(method, url, body)
    except web.ServiceRefused as error:
        raise google.refused(error, "tasks") from None


def links_path() -> Path:
    if links_file is not None:
        return links_file
    from vesper.core.paths import data_dir

    return data_dir() / "google" / "tasks.json"


@dataclass
class Links:
    """Which task stands for which reminder: ids only, never words."""

    list_id: str = ""
    tasks: dict[int, str] = field(default_factory=dict)  # reminder id -> task id

    @classmethod
    def read(cls) -> "Links":
        try:
            data = json.loads(links_path().read_text(encoding="utf-8"))
            return cls(str(data.get("list_id") or ""),
                       {int(k): str(v) for k, v in (data.get("tasks") or {}).items()})  # fmt: skip
        except (OSError, ValueError, TypeError, AttributeError):
            return cls()

    def write(self) -> None:
        path = links_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        kept = {"list_id": self.list_id, "tasks": {str(k): v for k, v in self.tasks.items()}}
        temporary.write_text(json.dumps(kept, indent=2), encoding="utf-8")
        temporary.replace(path)


# ------------------------------------------------------------------ what the gate shows
@dataclass(frozen=True, slots=True)
class TaskChange:
    operation: str  # create | complete | done_here | import | unlink
    words: str  # the reminder's or the task's words
    reminder: int | None = None
    task: str = ""
    due: str = ""  # YYYY-MM-DD, or ""
    service: str = SERVICE

    @property
    def target(self) -> Path:
        return Path(SERVICE)

    def describe(self) -> str:
        due = f" (due {self.due})" if self.due else ""
        if self.operation == "create":
            return f"add the task '{self.words}'{due} to your {SERVICE} list '{LIST_TITLE}'"
        if self.operation == "complete":
            return (f"complete the task '{self.words}' in {SERVICE}: reminder {self.reminder} "
                    "is closed here")  # fmt: skip
        if self.operation == "done_here":
            return f"mark reminder {self.reminder} '{self.words}' done here: completed in {SERVICE}"
        if self.operation == "import":
            return f"add the reminder '{self.words}'{due} here, from your {SERVICE} list"
        return f"unlink reminder {self.reminder}: {self.words}"

    @property
    def undo(self) -> str:
        """What takes this change back, as the gate says it (a reminder here is the reminders'
        own command, never the undo journal's)."""
        return {
            "create": "vesper undo deletes the tasks it added",
            "complete": "vesper undo reopens the tasks it completed",
            "done_here": "vesper reminders reopen N reopens a reminder marked done",
            "import": "vesper reminders delete N removes a reminder brought in",
        }.get(self.operation, "")

    def as_dict(self) -> dict[str, Any]:
        return {"operation": self.operation, "target": SERVICE, "reminder": self.reminder}


@dataclass(slots=True)
class SyncPlan:
    changes: list[TaskChange] = field(default_factory=list)
    list_id: str = ""  # "" when the list is made at apply
    unchanged: int = 0

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``plan_json``: counts by kind, never words."""
        counts: dict[str, int] = {}
        for change in self.changes:
            counts[change.operation] = counts.get(change.operation, 0) + 1
        return {"gtasks": {"changes": counts, "unchanged": self.unchanged,
                           "list": "existing" if self.list_id else "new"}}  # fmt: skip


def sync_egress(**_: object) -> list[tuple[str, str]]:
    """What leaves: open reminders' words and days, to the owner's own Google Tasks list."""
    return [(f"your open reminders' words and days, to your {SERVICE} list '{LIST_TITLE}'", HOST)]


# ------------------------------------------------------------------ reading both sides
_MADE_BY_VESPER = re.compile(r"^vesper reminder (\d+)$")


def _find_list(session: Any, links: Links) -> str:
    """vesper's list: the one linked before, else the one named "vesper", else none yet."""
    lists = _call(session, "GET", f"{API}/users/@me/lists?maxResults=100").get("items") or []
    if links.list_id and any(entry.get("id") == links.list_id for entry in lists):
        return links.list_id
    named = [entry for entry in lists if entry.get("title") == LIST_TITLE]
    if len(named) > 1:
        raise PlanError(f"two {SERVICE} lists are named '{LIST_TITLE}': rename one, then ask again")
    return str(named[0]["id"]) if named else ""


def _tasks(session: Any, list_id: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    token = ""
    while len(found) < MAX_TASKS:
        query = {"showCompleted": "true", "showHidden": "true", "maxResults": "100"}
        if token:
            query["pageToken"] = token
        answer = _call(session, "GET", f"{API}/lists/{quote(list_id, safe='')}/tasks?"
                                       f"{urlencode(query)}")  # fmt: skip
        found.extend(answer.get("items") or [])
        token = str(answer.get("nextPageToken") or "")
        if not token:
            break
    return found


def _day(reminder: Any) -> str:
    return datetime.fromtimestamp(reminder.due_at).date().isoformat() if reminder.due_at else ""


def _level(words: str) -> str:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    return str(EgressGate(Redactor()).classify(words).level)


def plan_sync() -> SyncPlan:
    """Both sides read; every change listed. Nothing is changed."""
    from vesper.safety.sensitivity import Sensitivity, exceeds

    session = _session()
    links = Links.read()
    list_id = _find_list(session, links)
    if list_id != links.list_id:
        links = Links(list_id, {})  # another list: the old links name nothing in it
    tasks = {str(t["id"]): t for t in _tasks(session, list_id)} if list_id else {}
    store = _reminders()
    try:
        reminders = {r.id: r for r in store.all()}
    finally:
        store.close()
    plan = SyncPlan(list_id=list_id)
    linked = dict(links.tasks)
    for task_id, task in tasks.items():  # a task vesper made whose link was lost: linked again
        made = _MADE_BY_VESPER.match(str(task.get("notes") or ""))
        if made and int(made.group(1)) in reminders and task_id not in linked.values():
            linked.setdefault(int(made.group(1)), task_id)
    for reminder_id, task_id in sorted(linked.items()):
        reminder, task = reminders.get(reminder_id), tasks.get(task_id)
        if reminder is None:
            plan.changes.append(TaskChange("unlink", "its reminder was deleted here",
                                           reminder_id, task_id))  # fmt: skip
            continue
        if task is None or task.get("deleted"):
            plan.changes.append(TaskChange("unlink", f"its task was deleted in {SERVICE}",
                                           reminder_id, task_id))  # fmt: skip
            continue
        completed = task.get("status") == "completed"
        if reminder.status != "open" and not completed:
            plan.changes.append(TaskChange("complete", reminder.text, reminder_id, task_id))
        elif reminder.status == "open" and completed:
            plan.changes.append(TaskChange("done_here", reminder.text, reminder_id, task_id))
        else:
            plan.unchanged += 1
    for reminder in reminders.values():
        if reminder.status == "open" and reminder.id not in linked:
            plan.changes.append(TaskChange("create", reminder.text[:MAX_TITLE], reminder.id,
                                           due=_day(reminder)))  # fmt: skip
    for task_id, task in tasks.items():
        if task_id in linked.values() or task.get("deleted") or task.get("status") == "completed":
            continue
        if _MADE_BY_VESPER.match(str(task.get("notes") or "")):
            continue  # vesper's own, its reminder gone: unlinked above, never brought back
        words = " ".join(str(task.get("title") or "").split())[:MAX_IMPORTED]
        if not words or exceeds(_level(words), Sensitivity.HIGH):
            continue
        plan.changes.append(TaskChange("import", words, None, task_id,
                                       due=str(task.get("due") or "")[:10]))  # fmt: skip
    if not plan.changes:
        raise PlanError(f"your reminders and your {SERVICE} list '{LIST_TITLE}' are already in "
                        f"step ({plan.unchanged} linked)")  # fmt: skip
    return plan


# ------------------------------------------------------------------ applying
def _task_url(list_id: str, task_id: str = "") -> str:
    base = f"{API}/lists/{quote(list_id, safe='')}/tasks"
    return f"{base}/{quote(task_id, safe='')}" if task_id else base


def _left(list_id: str, answer: dict[str, Any]) -> dict[str, Any]:
    """What vesper left, for the journal: the resource, its version, and when it was changed."""
    return {"resource": f"{list_id}/{answer.get('id')}", "etag": answer.get("etag"),
            "updated": answer.get("updated")}  # fmt: skip


class SyncTasks:
    """tasks.sync_google's handler: calling plans; ``apply`` makes exactly that plan, once."""

    def __call__(self, asked: str = "") -> SyncPlan:
        return self.plan(asked)

    def plan(self, asked: str = "") -> SyncPlan:
        return plan_sync()

    def apply(self, plan: SyncPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        from vesper.memory.reminders import Due

        session = _session()
        links = Links.read()
        list_id = plan.list_id
        if list_id != links.list_id:
            links = Links(list_id, {})
        applied: list[dict[str, Any]] = []  # in Google Tasks, each journalled
        here: list[dict[str, Any]] = []  # in vesper's own reminders
        made: list[int] = []

        def remote(operation: str, resource: str, summary: str, prior: dict | None,
                   call: Callable[[], dict[str, Any]], reversible: bool = True) -> Any:  # fmt: skip
            # The journal's own words: making a list or a task is "create", completing a task
            # is an "update" of its status (prior_state says which, for the reverser).
            journalled = "update" if operation == "complete" else "create"
            entry = journal.remote(trace_id, service="gtasks", operation=journalled,
                                   resource=resource, summary=summary, prior_state=prior,
                                   call=call, reversible=reversible)  # fmt: skip
            applied.append({"operation": operation, "target": SERVICE, "undo_id": entry.id,
                            "status": entry.status, "reversible": entry.reversible})  # fmt: skip
            return entry

        if not list_id and any(change.operation == "create" for change in plan.changes):
            entry = remote(
                "create_list", "(new list)", f"the {SERVICE} list '{LIST_TITLE}'", None,
                lambda: {"resource": _call(session, "POST", f"{API}/users/@me/lists",
                                           {"title": LIST_TITLE}).get("id")},
                reversible=False,  # the list stays: tasks the owner adds to it are theirs
            )  # fmt: skip
            list_id = str(entry.resource)
            links = Links(list_id, {})
        store = _reminders()
        try:
            for change in plan.changes:
                if change.operation == "create":
                    body = {"title": change.words, "notes": f"vesper reminder {change.reminder}"}
                    if change.due:
                        body["due"] = f"{change.due}T00:00:00.000Z"  # Google keeps the day only
                    entry = remote(
                        "create", f"{list_id}/(new)", f"the task '{change.words}'",
                        {"list": list_id},
                        lambda b=body: _left(list_id, _call(session, "POST", _task_url(list_id),
                                                            b)),
                    )  # fmt: skip
                    links.tasks[int(change.reminder or 0)] = str(entry.resource).split("/", 1)[1]
                elif change.operation == "complete":
                    remote(
                        "complete", f"{list_id}/{change.task}", f"the task '{change.words}'",
                        {"status": "needsAction"},
                        lambda t=change.task: _left(list_id, _call(
                            session, "PATCH", _task_url(list_id, t), {"status": "completed"})),
                    )  # fmt: skip
                elif change.operation == "done_here":
                    store.set_status(int(change.reminder or 0), "done")
                    here.append({"operation": "done", "reminder": change.reminder})
                elif change.operation == "import":
                    due = Due(datetime.fromisoformat(change.due), False) if change.due else None
                    number = store.add(change.words, due, sensitivity=_level(change.words))
                    links.tasks[number] = change.task
                    made.append(number)
                    here.append({"operation": "added", "reminder": number})
                else:  # unlink
                    links.tasks.pop(int(change.reminder or 0), None)
                    here.append({"operation": "unlinked", "reminder": change.reminder})
                links.write()  # after every change: a failure part-way keeps what was done
        finally:
            store.close()
            links.write()
        return _result(plan, applied, here, made)


def _result(plan: SyncPlan, applied: list[dict[str, Any]], here: list[dict[str, Any]],
            made: list[int]) -> dict[str, Any]:  # fmt: skip
    counts: dict[str, int] = {}
    for change in plan.changes:
        counts[change.operation] = counts.get(change.operation, 0) + 1
    parts = []
    if counts.get("create"):
        parts.append(f"{counts['create']} task(s) added to {SERVICE}")
    if counts.get("complete"):
        parts.append(f"{counts['complete']} completed there")
    if counts.get("done_here"):
        parts.append(f"{counts['done_here']} reminder(s) marked done here")
    if counts.get("import"):
        parts.append(f"{counts['import']} reminder(s) brought in from {SERVICE}")
    if counts.get("unlink"):
        parts.append(f"{counts['unlink']} unlinked (deleted on one side)")
    undo = "vesper undo deletes the tasks it added and reopens the ones it completed"
    if counts.get("done_here"):
        undo += "; vesper reminders reopen N reopens a reminder"
    done = "Synced: " + ", ".join(parts) + f". {undo}."
    return {"done": done, "planned": len(plan.changes), "applied": applied, "here": here,
            "reminder_ids": made, "counts": counts}  # fmt: skip


sync_tasks = SyncTasks()


# ------------------------------------------------------------------ vesper undo
class Reverser:
    """Takes back a task vesper made or completed, only if it is as vesper left it."""

    def describe(self, entry: Any) -> str:
        if "/" not in str(entry.resource):
            return "leave the list"
        return {"create": "delete the task", "update": "reopen the task"}.get(
            entry.operation, "take it back"
        )

    def _now_as(self, entry: Any) -> dict[str, Any]:
        from vesper.capabilities.tools.web import ServiceRefused

        list_id, task_id = str(entry.resource).split("/", 1)
        try:
            return _call(_session(), "GET", _task_url(list_id, task_id))
        except ServiceRefused as error:
            if error.status in (404, 410):
                return {}
            raise

    def check(self, entry: Any) -> str:
        if "/" not in str(entry.resource) or entry.operation not in ("create", "update"):
            return f"the list stays: delete it in {SERVICE} if you want it gone"
        now = self._now_as(entry)
        if not now or now.get("deleted"):
            return f"it is gone from {SERVICE}"
        if now.get("etag") != (entry.after_state or {}).get("etag"):
            return f"it was changed in {SERVICE} after vesper changed it; it is left as it is"
        return ""

    def reverse(self, entry: Any) -> dict[str, Any] | None:
        list_id, task_id = str(entry.resource).split("/", 1)
        session = _session()
        if entry.operation == "create":
            _call(session, "DELETE", _task_url(list_id, task_id))
            return None
        answer = _call(session, "PATCH", _task_url(list_id, task_id),
                       {"status": "needsAction", "completed": None})  # fmt: skip
        if not isinstance(answer, dict):
            raise CapabilityError(f"{SERVICE} sent an unexpected answer")
        return {"etag": answer.get("etag")}


def reverser() -> Reverser:
    return Reverser()
