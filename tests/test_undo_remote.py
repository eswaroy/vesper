"""Undo for changes on another service (2026-10-09, the owner's choice: an additive table in the
same journal; documents/google-integration-decision.md). A fake reverser stands in for a
service: gcal's own arrives with gcal.* (deliverable 4)."""

import sqlite3

import pytest

from vesper.safety.undo import REVERSERS, RemoteEffectUnclear, RemoteEntry, UndoJournal

DAY = 86_400


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


class FakeService:
    """A calendar of one kind of thing; its reverser reads it as it is now before acting."""

    def __init__(self):
        self.items: dict[str, dict] = {}
        self.calls: list[str] = []
        self.offline = False

    def describe(self, entry: RemoteEntry) -> str:
        return {"create": "delete it", "move": "move it back"}[entry.operation]

    def check(self, entry: RemoteEntry) -> str:
        if self.offline:
            raise ConnectionError("no network")
        now = self.items.get(entry.resource)
        if now is None:
            return "it is gone already"
        if now["etag"] != (entry.after_state or {}).get("etag"):
            return "it was changed since vesper made it; it is left as it is"
        return ""

    def reverse(self, entry: RemoteEntry) -> None:
        self.calls.append(f"{entry.operation}:{entry.resource}")
        if entry.operation == "create":
            del self.items[entry.resource]
        else:
            self.items[entry.resource] = dict(entry.prior_state or {})


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def service():
    return FakeService()


@pytest.fixture
def journal(tmp_path, clock, service):
    with UndoJournal(tmp_path / "undo", clock=clock, trash=lambda p: None,
                     reversers={"gcal": service}) as opened:  # fmt: skip
        yield opened


def create(journal, service, trace="t1", resource="e1"):
    def call():
        service.items[resource] = {"title": "Dentist", "etag": "v1"}
        return {"resource": resource, "etag": "v1"}

    return journal.remote(trace, service="gcal", operation="create", resource="(new)",
                          summary="event 'Dentist' on Fri 10 Oct", prior_state=None,
                          call=call)  # fmt: skip


def test_the_row_is_on_disk_before_the_call(journal, tmp_path):
    seen = []

    def call():
        with sqlite3.connect(tmp_path / "undo" / "journal.sqlite") as other:
            seen.extend(other.execute("SELECT status, summary FROM remote_changes").fetchall())
        return {"resource": "e9", "etag": "v1"}

    entry = journal.remote("t1", service="gcal", operation="create", resource="(new)",
                           summary="event 'x'", prior_state=None, call=call)  # fmt: skip
    assert seen == [("pending", "event 'x'")]
    assert entry.status == "done" and entry.resource == "e9"
    assert entry.after_state == {"resource": "e9", "etag": "v1"}


def test_a_call_lost_to_the_network_is_left_unclear_and_never_reversed(journal):
    def call():
        raise ConnectionError("timed out")

    with pytest.raises(RemoteEffectUnclear, match="cannot tell"):
        journal.remote("t1", service="gcal", operation="create", resource="(new)",
                       summary="event 'x'", prior_state=None, call=call)  # fmt: skip
    [entry] = journal.remote_entries("t1")
    assert entry.status == "pending" and "ConnectionError" in entry.detail
    assert journal.read_back(entry) == "unclear"
    assert journal.plan("t1") == [] and journal.undoable() == []


def test_undo_takes_a_remote_change_back_and_marks_it(journal, service):
    create(journal, service)
    [step] = journal.plan("t1")
    assert step.possible and step.action == "delete it"
    assert step.entry.where == "event 'Dentist' on Fri 10 Oct (Google Calendar)"
    [result] = journal.undo("t1")
    assert result.reversed and service.items == {} and service.calls == ["create:e1"]
    assert journal.remote_entries("t1")[0].status == "reversed"
    assert journal.undoable() == []


def test_a_change_made_since_is_never_overwritten(journal, service):
    create(journal, service)
    service.items["e1"]["etag"] = "v2"  # the owner edited it in Google Calendar
    [result] = journal.undo("t1")
    assert not result.reversed and "changed since" in result.reason
    assert service.calls == [] and journal.remote_entries("t1")[0].status == "done"


def test_a_move_is_put_back_from_the_state_saved_before_it(journal, service):
    service.items["e2"] = {"start": "10:00", "etag": "v1"}

    def call():
        service.items["e2"] = {"start": "15:00", "etag": "v2"}
        return {"resource": "e2", "etag": "v2"}

    journal.remote("t2", service="gcal", operation="move", resource="e2",
                   summary="event 'Standup'", prior_state={"start": "10:00", "etag": "v1"},
                   call=call)  # fmt: skip
    [result] = journal.undo("t2")
    assert result.reversed and service.items["e2"]["start"] == "10:00"


def test_offline_or_unknown_services_are_reported_never_raised(journal, service, tmp_path):
    create(journal, service)
    service.offline = True
    [step] = journal.plan("t1")
    assert not step.possible and step.reason == "needs Google Calendar: no network"
    journal.remote("t3", service="elsewhere", operation="create", resource="r",
                   summary="a thing", prior_state=None, call=lambda: {"resource": "r"})  # fmt: skip
    [step] = journal.plan("t3")
    assert not step.possible and "nothing here can take back" in step.reason


def test_files_and_remote_changes_list_and_undo_together_newest_first(journal, service, clock,
                                                                      tmp_path):  # fmt: skip
    folder = tmp_path / "made"
    journal.make_dir("t0", folder)
    clock.now += 60
    create(journal, service, trace="t1")
    ops = journal.operations()
    assert [o.trace_id for o in ops] == ["t1", "t0"]
    assert journal.undoable(limit=2) == ["t1", "t0"]
    clock.now += 60
    journal.make_dir("t1", tmp_path / "also")  # one request that did both
    steps = journal.plan("t1")
    assert [type(s.entry).__name__ for s in steps] == ["Entry", "RemoteEntry"]


def test_forget_and_prune_reach_remote_rows(journal, service, clock):
    create(journal, service, trace="t1")
    journal.remote("t2", service="gcal", operation="move", resource="e2", summary="event 'b'",
                   prior_state={"title": "private words"},
                   call=lambda: {"resource": "e2", "etag": "v2"})  # fmt: skip
    assert journal.forget("t1") == 1 and journal.remote_entries("t1") == []
    clock.now += 31 * DAY
    assert journal.prune() == 1
    [entry] = journal.remote_entries("t2")
    assert entry.status == "expired" and entry.prior_state is None and not entry.reversible


def test_vesper_undo_lists_and_shows_remote_changes(journal, service, capsys):
    from vesper.cli import undo as undo_cli

    create(journal, service)
    assert undo_cli.list_operations(journal) == 0
    assert "created event 'Dentist' on Fri 10 Oct" in capsys.readouterr().out
    plan = {"t1": journal.plan("t1")}
    undo_cli._show(plan)  # noqa: SLF001
    assert "delete it: event 'Dentist' on Fri 10 Oct (Google Calendar)" in capsys.readouterr().out


def test_run_undo_traces_a_remote_undo_as_irreversible(journal, service, tmp_path):
    from vesper.core.enums import SideEffectLevel
    from vesper.core.orchestrator import run_undo
    from vesper.memory.traces import TraceStore, TraceWriter

    create(journal, service)
    with TraceWriter(tmp_path / "t.sqlite") as writer:
        outcome = run_undo(["t1"], journal=journal, writer=writer, text="vesper undo",
                           confirm=lambda plan: True)  # fmt: skip
        writer.flush()
        with TraceStore(writer.db_path) as store:
            row = store.get(outcome.trace_id)
    assert outcome.status == "undone"
    assert row["side_effect_level"] == str(SideEffectLevel.IRREVERSIBLE)


def test_only_the_reviewed_services_register_a_reverser():
    assert REVERSERS == {
        "gcal": "vesper.capabilities.actions.gcal:reverser",  # deliverable 4
        "gtasks": "vesper.capabilities.actions.gtasks:reverser",  # engineer feature 9
        "browser": "vesper.capabilities.actions.tabs:reverser",  # the extension's tab tools
        "git": "vesper.capabilities.actions.gitops:reverser",  # the GitHub upgrade, 2026-11-27
        "github": "vesper.capabilities.actions.ghwrite:reverser",  # the same
    }
