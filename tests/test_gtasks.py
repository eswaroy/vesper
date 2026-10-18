"""The reminders kept in step with Google Tasks (2026-10-17, feature 9 of the engineer features):
tasks.sync_google and the words it is read from (core/taskwords.py).

Nothing reaches Google: a fake answers like the Google Tasks API (lists, tasks with etags,
completed and deleted ones), the reminders store and the links file are scratch, and the undo
journal is scratch with its reversers read through the same fake."""

import json
import re
from datetime import datetime
from urllib.parse import urlsplit

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.actions import gtasks
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.registry import Registry
from vesper.capabilities.tools import google
from vesper.capabilities.tools.web import ServiceRefused
from vesper.core import taskwords
from vesper.core.executor import Executor
from vesper.memory.reminders import Due, ReminderStore, reminder_ids_in
from vesper.safety.undo import UndoJournal
from vesper.verify.checks.gtasks import tasks_synced_as_planned

HOST = gtasks.HOST
SECRETS = frozenset({"google_client_id", "google_client_secret", "google_refresh_token"})


class Tasks:
    """Google Tasks, as its API answers for the owner: lists and their tasks."""

    def __init__(self):
        self.lists: dict[str, dict] = {}
        self.tasks: dict[str, dict[str, dict]] = {}
        self.calls: list[tuple[str, str, dict | None]] = []
        self.made = 0

    def add_list(self, title):
        self.made += 1
        made = {"id": f"L{self.made}", "title": title}
        self.lists[made["id"]], self.tasks[made["id"]] = made, {}
        return made["id"]

    def add_task(self, list_id, title, **fields):
        self.made += 1
        task = {"id": f"T{self.made}", "etag": '"1"', "status": "needsAction", "title": title,
                **fields}  # fmt: skip
        self.tasks[list_id][task["id"]] = task
        return task["id"]

    def edit(self, list_id, task_id, **fields):
        task = self.tasks[list_id][task_id]
        task.update(fields)
        task["etag"] = f'"{int(task["etag"].strip(chr(34))) + 1}"'

    def call(self, method, url, body=None, *, headers=None):
        self.calls.append((method, url, body))
        path = urlsplit(url).path
        if path.endswith("/users/@me/lists"):
            if method == "GET":
                return {"items": [dict(entry) for entry in self.lists.values()]}
            return dict(self.lists[self.add_list(body["title"])])
        found = re.match(r".*/lists/([^/]+)/tasks(?:/([^/]+))?$", path)
        list_id, task_id = found.group(1), found.group(2)
        tasks = self.tasks[list_id]
        if task_id is None:
            if method == "GET":
                return {"items": [dict(task) for task in tasks.values()]}
            return dict(tasks[self.add_task(list_id, **body)])
        task = tasks.get(task_id)
        if task is None or task.get("deleted"):
            raise ServiceRefused(HOST, 404, "NOT_FOUND")
        if method == "GET":
            return dict(task)
        if method == "DELETE":
            task["deleted"] = True
            return {}
        self.edit(list_id, task_id, **(body or {}))
        return dict(task)


@pytest.fixture
def world(tmp_path, monkeypatch):
    service = Tasks()
    path = tmp_path / "reminders.sqlite"
    monkeypatch.setattr(gtasks, "session_factory", lambda: service)
    monkeypatch.setattr(gtasks, "reminders_factory", lambda: ReminderStore(path))
    monkeypatch.setattr(gtasks, "links_file", tmp_path / "google" / "tasks.json")
    with ReminderStore(path) as store:
        store.add("call the bank", Due(datetime(2026, 10, 20), False), sensitivity="NORMAL")
        store.add("renew the passport", None, sensitivity="NORMAL")
        done = store.add("buy milk", None, sensitivity="NORMAL")
        store.set_status(done, "done")
    return service, path


@pytest.fixture
def journal(tmp_path):
    with UndoJournal(tmp_path / "undo", trash=lambda p: None) as opened:
        yield opened


def sync(journal, trace_id):
    plan = gtasks.sync_tasks()
    return plan, gtasks.sync_tasks.apply(plan, journal=journal, trace_id=trace_id)


def statuses(path):
    with ReminderStore(path) as store:
        return {r.id: (r.text, r.status) for r in store.all()}


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "asked"), [
    ("sync my reminders with google tasks", True),
    ("push my reminders to google tasks", True),
    ("bring my google tasks into my reminders", True),
    ("sync google tasks", True),
    ("keep google tasks in step with my reminders", True),
    ("add buy milk to google tasks", False),  # one task: a reminder, then a sync
    ("how do I use google tasks", False),
    ("sync my files to onedrive", False),
    ("what is google tasks", False),
])  # fmt: skip
def test_a_sync_is_asked_for(words, asked):
    assert (taskwords.sync_asked(words) is not None) is asked


# ------------------------------------------------------------------ syncing
def test_the_first_sync_makes_the_list_and_a_task_for_each_open_reminder(world, journal):
    service, path = world
    plan, result = sync(journal, "t-first")
    assert plan.list_id == "" and [c.operation for c in plan.changes] == ["create", "create"]
    assert plan.changes[0].describe() == (
        "add the task 'call the bank' (due 2026-10-20) to your Google Tasks list 'vesper'"
    )
    [list_id] = service.lists
    made = sorted(service.tasks[list_id].values(), key=lambda t: t["id"])
    assert [t["title"] for t in made] == ["call the bank", "renew the passport"]
    assert made[0]["due"] == "2026-10-20T00:00:00.000Z" and made[1].get("due") is None
    assert made[0]["notes"] == "vesper reminder 1"
    assert tasks_synced_as_planned(result, {}, None).passed
    links = json.loads(gtasks.links_path().read_text(encoding="utf-8"))
    assert links["list_id"] == list_id and set(links["tasks"]) == {"1", "2"}
    assert "call the bank" not in gtasks.links_path().read_text(encoding="utf-8")  # ids only
    with pytest.raises(PlanError, match="already in step"):
        gtasks.sync_tasks()


def test_both_ways_and_undo_takes_back_what_vesper_did_in_google(world, journal):
    service, path = world
    sync(journal, "t-first")
    [list_id] = service.lists
    links = gtasks.Links.read()
    service.edit(list_id, links.tasks[1], status="completed")  # the owner ticks it there
    service.add_task(list_id, "book the dentist", due="2026-10-22T00:00:00.000Z")  # adds one
    with ReminderStore(path) as store:
        store.set_status(2, "cancelled")  # and closes another here
    plan, result = sync(journal, "t-second")
    assert sorted(c.operation for c in plan.changes) == ["complete", "done_here", "import"]
    kept = statuses(path)
    assert kept[1] == ("call the bank", "done")
    new = result["reminder_ids"]
    assert len(new) == 1 and kept[new[0]] == ("book the dentist", "open")
    assert reminder_ids_in([json.dumps(result)]) == new  # forget reaches what it brought in
    assert service.tasks[list_id][links.tasks[2]]["status"] == "completed"
    assert tasks_synced_as_planned(result, {}, None).passed
    journal.undo("t-second")  # reopens the task vesper completed
    assert service.tasks[list_id][links.tasks[2]]["status"] == "needsAction"
    journal.undo("t-first")  # deletes the tasks vesper made, unless changed since; the list stays
    assert service.tasks[list_id][links.tasks[2]].get("deleted")  # only vesper had touched it
    assert not service.tasks[list_id][links.tasks[1]].get("deleted")  # the owner ticked it there
    assert list_id in service.lists


def test_a_task_changed_after_vesper_left_it_is_never_undone(world, journal):
    service, path = world
    sync(journal, "t-first")
    [list_id] = service.lists
    task_id = gtasks.Links.read().tasks[1]
    service.edit(list_id, task_id, title="call the bank about the loan")  # the owner edits it
    journal.undo("t-first")
    assert not service.tasks[list_id][task_id].get("deleted")  # left as the owner made it


def test_links_lost_are_found_again_never_a_second_task(world, journal, tmp_path):
    service, path = world
    sync(journal, "t-first")
    gtasks.links_path().unlink()
    with pytest.raises(PlanError, match="already in step"):
        gtasks.sync_tasks()  # vesper's own tasks, by their notes: nothing new to make


def test_deleted_on_one_side_is_unlinked_never_recreated(world, journal):
    service, path = world
    sync(journal, "t-first")
    [list_id] = service.lists
    links = gtasks.Links.read()
    service.edit(list_id, links.tasks[1], deleted=True)
    with ReminderStore(path) as store:
        store.remove([2])
    plan, result = sync(journal, "t-unlink")
    assert sorted(c.operation for c in plan.changes) == ["unlink", "unlink"]
    assert gtasks.Links.read().tasks == {}
    assert tasks_synced_as_planned(result, {}, None).passed


def test_the_permission_is_the_owners_and_said_in_words(tmp_path, monkeypatch):
    monkeypatch.setattr(gtasks, "session_factory", None)
    grant = google.Grant(google.SCOPES, 1.0)
    google._write_grant(grant)  # conftest points the grant file at a scratch folder
    with pytest.raises(google.NotGranted, match="vesper google auth --with tasks"):
        gtasks.sync_tasks()
    refused = ServiceRefused(HOST, 403, "PERMISSION_DENIED", "ACCESS_TOKEN_SCOPE_INSUFFICIENT")

    class Refusing:
        def call(self, *args, **kwargs):
            raise refused

    monkeypatch.setattr(gtasks, "session_factory", lambda: Refusing())
    with pytest.raises(google.NotGranted, match="--with tasks"):
        gtasks.sync_tasks()


def test_through_the_executor_planned_shown_applied_and_checked(world, tmp_path):
    service, path = world
    registry = Registry.load(embedder=RealisticEmbedder())
    spec = registry.get("tasks.sync_google")
    executor = Executor(runs_root=tmp_path / "runs", secrets_present=SECRETS)
    planned = executor.plan_action(spec, {"asked": "sync my reminders with google tasks"})
    assert planned.plan is not None and len(planned.plan.changes) == 2, planned.reason
    with UndoJournal(tmp_path / "undo2", trash=lambda p: None) as journal:
        execution = executor.execute(spec, planned.params, journal=journal, trace_id="t-ex",
                                     plan=planned.plan)  # fmt: skip
    assert execution.succeeded, execution.reason
    assert execution.result["done"].startswith("Synced: 2 task(s) added to Google Tasks")


def test_one_task_for_google_tasks_is_kept_as_a_reminder_and_said_so(tmp_path, monkeypatch):
    from vesper.capabilities.tools import reminders as handler
    from vesper.core.parameters import extract

    registry = Registry.load(embedder=RealisticEmbedder())
    found = extract(registry.get("reminders.create"), "add buy milk to google tasks", cwd=None)
    assert found.complete and found.params == {"text": "buy milk", "google": True}
    plain = extract(registry.get("reminders.create"), "add buy milk to my to-do list", cwd=None)
    assert "google" not in plain.params
    monkeypatch.setattr(handler, "_store", lambda: ReminderStore(tmp_path / "r.sqlite"))
    kept = handler.create(text="buy milk", google=True)
    assert '"sync google tasks" puts it in your Google Tasks' in kept["note"]
    assert "note" not in handler.create(text="call the bank")


def test_the_gate_says_every_way_back(world, journal):
    from vesper.safety.confirm import decide
    from vesper.safety.side_effects import assess

    service, path = world
    sync(journal, "t-first")
    [list_id] = service.lists
    service.edit(list_id, gtasks.Links.read().tasks[1], status="completed")
    service.add_task(list_id, "book the dentist")
    registry = Registry.load(embedder=RealisticEmbedder())
    spec = registry.get("tasks.sync_google")
    plan = gtasks.sync_tasks.plan()
    words = "sync my reminders with google tasks"
    gate = decide(spec, assess(words, spec.side_effects), {"asked": words}, changes=plan.changes)
    assert gate.required and "vesper reminders reopen N" in gate.undo
    assert "vesper reminders delete N" in gate.undo
