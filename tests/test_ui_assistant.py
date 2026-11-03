"""The assistant capabilities on the web page (2026-10-09; the handover's section 4.7).

Reminders, the Google sign-in and the email drafts are views of the terminal's own code
(``vesper reminders``, ``vesper google status``, ``vesper drafts``): reminders can be marked
done, cancelled or reopened (reversible, as the commands ask nothing), signing in is a command to
copy and never a call, the sign-in is shown **by name, never a value**, and sending a draft is the
typed request "send draft N" through the gate. A request's result says whether ``vesper undo``
would find something of it, read from the undo journal (a file, or a change on another service).
``VESPER_HOME`` is a temporary folder and the vault an in-memory fake in every test.
"""

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from vesper.api.server import undoable
from vesper.api.views import Views
from vesper.capabilities.registry import Registry
from vesper.core.resolver import Resolver, Verdict
from vesper.safety.undo import UndoJournal

STATIC = Path(__file__).parents[1] / "src" / "vesper" / "api" / "static"
# Fakes only, shaped like the real thing so a leak would be recognised.
CLIENT_ID_VALUE = "123456789-fakefakefake.apps.googleusercontent.com"
CLIENT_SECRET_VALUE = "GOCSPX-fakeFAKEfake0123456789"
REFRESH_VALUE = "1//0fakeRefreshTokenValue-0123456789"


@pytest.fixture(scope="module")
def registry():
    """Loaded before the scratch home is set (module scope first): its smoke fixtures are the
    repository's own."""
    return Registry.load()


@pytest.fixture(autouse=True)
def scratch_home(monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("VESPER_HOME", str(home))
    return home


@pytest.fixture(autouse=True)
def no_real_vault(monkeypatch):
    from fakes import vault_with_keys
    from vesper.cli import secrets as secrets_cli

    monkeypatch.setattr(secrets_cli, "vault_factory", vault_with_keys)


def views_with(vault=None, journal=None):
    """The page's views over a stand-in for the session (these views need only its vault)."""
    session = SimpleNamespace(vault=vault, journal=journal)
    return Views(SimpleNamespace(runner=SimpleNamespace(session=session), output=None))


def signed_in_vault():
    from fakes import vault_with_keys
    from vesper.capabilities.tools import google

    vault = vault_with_keys()
    vault.set(google.CLIENT_ID, CLIENT_ID_VALUE)
    vault.set(google.CLIENT_SECRET, CLIENT_SECRET_VALUE)
    vault.set(google.REFRESH_TOKEN, REFRESH_VALUE)
    return vault


# ------------------------------------------------------------------ reminders
def keep_reminders():
    from datetime import datetime, timedelta

    from vesper.memory.reminders import Due, ReminderStore

    yesterday = Due(datetime.now() - timedelta(days=1), has_time=True)
    with ReminderStore() as store:
        later = store.add("water the plants", None, sensitivity="NORMAL")
        late = store.add("pay the rent", yesterday, sensitivity="NORMAL")
        closed = store.add("call the plumber", None, sensitivity="NORMAL")
        store.set_status(closed, "done")
    return later, late, closed


def test_the_reminders_view_is_the_commands_list_overdue_first():
    views = views_with()
    assert views.reminders() == (200, {"reminders": []})  # no store yet: nothing, no error
    later, late, closed = keep_reminders()
    status, body = views.reminders()
    assert status == 200
    shown = [item["id"] for item in body["reminders"]]
    assert shown == [late, later]  # open only, the overdue one first
    assert body["reminders"][0]["overdue"] is True and body["reminders"][0]["due"]
    every = [item["id"] for item in views.reminders(include_closed=True)[1]["reminders"]]
    assert sorted(every) == sorted([later, late, closed])


def test_a_reminder_is_done_cancelled_or_reopened_and_nothing_else():
    later, _, closed = keep_reminders()
    views = views_with()
    status, body = views.reminder_status({"number": later, "status": "done"})
    assert status == 200 and body["reminder"]["status"] == "done" and body["already"] is False
    assert views.reminder_status({"number": later, "status": "done"})[1]["already"] is True
    reopened = views.reminder_status({"number": closed, "status": "open"})[1]["reminder"]
    assert reopened["status"] == "open"
    assert views.reminder_status({"number": later, "status": "cancelled"})[0] == 200
    for bad in ({"number": True, "status": "done"}, {"number": "1", "status": "done"},
                {"number": 0, "status": "done"}, {"number": later, "status": "deleted"},
                {"number": later}):  # fmt: skip
        assert views.reminder_status(bad)[0] == 400
    assert views.reminder_status({"number": 999, "status": "done"})[0] == 404
    from vesper.memory.reminders import ReminderStore

    with ReminderStore() as store:  # nothing was deleted: that stays a typed command
        assert len(store.all()) == 3


# ------------------------------------------------------------------ google and the drafts
def test_the_google_view_names_what_is_stored_and_never_a_value():
    from vesper.capabilities.tools import google

    views = views_with(vault=signed_in_vault())
    google._write_grant(google.Grant(google.SCOPES[:2], time.time()))  # noqa: SLF001
    status, body = views.google()
    assert status == 200
    assert body["client_id"] and body["client_secret"] and body["signed_in"]
    assert body["since"] and body["ends_around"]
    assert body["granted"] == [google.SCOPE_WORDS[s] for s in google.SCOPES[:2]]
    assert body["missing"] == [google.SCOPE_WORDS[google.SCOPES[2]]]
    assert body["command"] == "vesper google auth"  # a command to copy: never a call
    sent = json.dumps(body)
    for value in (CLIENT_ID_VALUE, CLIENT_SECRET_VALUE, REFRESH_VALUE, "GOCSPX", "1//"):
        assert value not in sent


def test_the_google_view_without_a_sign_in_or_with_a_locked_vault():
    status, body = views_with().google()  # the session's vault locked: the same fake factory
    assert status == 200 and body["signed_in"] is False and body["missing"] == []
    assert body["ends_around"] is None and body["drafts"] == []


def test_a_sign_in_with_no_grant_record_here_is_unknown_never_not_granted():
    """Found live: a vesper home without the grant record listed all three as not granted."""
    status, body = views_with(vault=signed_in_vault()).google()
    assert status == 200 and body["signed_in"] and body["recorded"] is False
    assert body["granted"] == [] and body["missing"] == [] and body["since"] is None
    script = (STATIC / "views.js").read_text(encoding="utf-8")
    assert "not recorded in this vesper home" in script


def test_a_draft_is_listed_and_shown_in_full_only_when_asked():
    from vesper.memory.drafts import DraftStore

    with DraftStore() as store:
        number = store.add(["someone@example.com"], "Lunch", "See you at noon.")
    views = views_with(vault=signed_in_vault())
    listed = views.google()[1]["drafts"]
    assert listed == [{"id": number, "to": ["someone@example.com"], "subject": "Lunch",
                       "characters": 16, "status": "kept", "attachments": 0}]  # fmt: skip
    assert "See you" not in json.dumps(listed)  # the list holds no body
    status, body = views.draft(str(number))
    assert status == 200 and body["draft"]["body"] == "See you at noon."
    assert views.draft("x")[0] == 400 and views.draft("-1")[0] == 400
    assert views.draft("99")[0] == 404


def test_send_draft_n_is_gmail_send_by_its_trigger_with_the_draft_read_by_rule(registry):
    """The page's Send button types "send draft N": it must reach gmail.send without a model."""
    from vesper.core import mailwords

    resolution = Resolver(registry).resolve("send draft 3", None)
    assert resolution.verdict is Verdict.DISPATCH and resolution.capability.id == "gmail.send"
    assert mailwords.send_draft_asked("send draft 3") == "#3"
    script = (STATIC / "views.js").read_text(encoding="utf-8")
    assert "words.value = `send draft ${number}`" in script
    assert '$("prompt").requestSubmit()' in script  # the typed request's own path, its gate


def test_signing_in_is_never_a_call_the_page_can_make():
    script = "\n".join(p.read_text(encoding="utf-8") for p in STATIC.glob("*.js"))
    assert "/api/google/auth" not in script and "sign_in" not in script
    server = (Path(__file__).parents[1] / "src" / "vesper" / "api" / "server.py").read_text(
        encoding="utf-8"
    )
    assert "sign_in" not in server and "google/auth" not in server


# ------------------------------------------------------------------ undo on a request's result
class _Nothing:
    """A reverser nothing calls: the tests only read the journal."""

    def describe(self, entry):
        return entry.summary

    def check(self, entry):
        return ""

    def reverse(self, entry):
        return None


def test_a_result_is_undoable_only_when_the_journal_holds_a_reversible_change(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    with UndoJournal(tmp_path / "undo", trash=lambda p: None,
                     reversers={"gcal": _Nothing()}) as journal:  # fmt: skip
        session = SimpleNamespace(journal=journal)
        journal.make_dir("t-file", work / "Projects")
        assert undoable(session, SimpleNamespace(trace_id="t-file")) is True
        journal.remote("t-event", service="gcal", operation="create", resource="(new)",
                       summary="event 'Dentist'", prior_state=None,
                       call=lambda: {"resource": "e1", "etag": "v1"})  # fmt: skip
        assert undoable(session, SimpleNamespace(trace_id="t-event")) is True
        journal.remote("t-sent", service="gcal", operation="update", resource="e2",
                       summary="notified", prior_state=None, reversible=False,
                       call=lambda: {"resource": "e2", "etag": "v2"})  # fmt: skip
        assert undoable(session, SimpleNamespace(trace_id="t-sent")) is False
        with pytest.raises(RuntimeError):
            journal.remote("t-failed", service="gcal", operation="create", resource="(new)",
                           summary="x", prior_state=None,
                           call=lambda: (_ for _ in ()).throw(RuntimeError("no")))  # fmt: skip
        assert undoable(session, SimpleNamespace(trace_id="t-failed")) is False
        assert undoable(session, SimpleNamespace(trace_id="nothing")) is False
        assert undoable(session, SimpleNamespace(trace_id=None)) is False
    assert undoable(SimpleNamespace(), SimpleNamespace(trace_id="t-file")) is False


def test_the_page_offers_undo_when_the_server_says_so_and_the_new_views_exist():
    script = (STATIC / "views.js").read_text(encoding="utf-8")
    assert "view.undoable ||" in script
    for command in ('case "reminders"', 'case "google"', 'case "drafts"'):
        assert command in script
    for title in ('title: "Reminders"', 'title: "Google"'):
        assert title in script
