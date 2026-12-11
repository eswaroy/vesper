"""What a notice says on Telegram and what its buttons do (documents/telegram-channel-plan.md, T7).

The one notification policy (``core/attention.py``) decides when; its source's rules wrote the
words, and the gate has already rated them. Here a family the owner keeps off Telegram, and what a
source marks ``laptop_only``, is said only as the generic notice. A button acts at once, beside a
running request: it changes vesper's own reminders or keeps feedback, and "Open it again" takes a
Done back.
"""

import time
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

# The capabilities whose sharing rules a kind of notice follows (telegramchannel.SHAREABLE).
ABOUT = {
    "reminder.due": ("reminders.list",),
    "commitment.risk": ("commitments.list",),
    "calendar.starting": ("gcal.free_slots",),
    "calendar.upcoming": ("gcal.free_slots",),
    "meeting.prepare": ("gcal.free_slots",),
    "morning.ready": ("gcal.free_slots", "reminders.list", "project.standup"),
}
DAY = ("calendar.starting", "calendar.upcoming", "meeting.prepare", "morning.ready")
RUN = ("training.finished", "training.nan")
MOST = 5  # Done buttons under one message


def line(item: dict[str, Any], policy: Any, *, alone: bool) -> str:
    """One notice's words, or the generic ones."""
    shown = item["display"]
    if (item["facts"].get("laptop_only") or not shown.get("body")
            or any(policy.family(c) for c in ABOUT.get(item["kind"], ()))):  # fmt: skip
        return item["generic"]
    if not alone:
        return policy.tidy(shown["body"])
    title = shown.get("title", "")
    said = shown["body"] if not title or title in shown["body"] else f"{title}\n{shown['body']}"
    return policy.tidy(shown.get("page") or said)


def words(items: list[dict[str, Any]], policy: Any) -> tuple[str, str]:
    """The message, and the one sent when the gate refuses it."""
    generic = [item["generic"] for item in items]
    if len(items) == 1:
        return line(items[0], policy, alone=True), generic[0]
    said = [line(item, policy, alone=False) for item in items]
    head = f"{len(items)} updates:\n- "
    return head + "\n- ".join(said), head + "\n- ".join(generic)


def buttons(items: list[dict[str, Any]], said: str) -> Iterable[tuple[str, str, str]]:
    """(label, act, value) for each button under a notice."""
    due = [(i["facts"]["reminder_id"], i["id"]) for i in items if "reminder_id" in i["facts"]]
    if len(items) > 1:
        return [(f"Done: reminder {n}", "notice", f"done:{n}:{i}") for n, i in due[:MOST]]
    item = items[0]
    if due:
        ((number, notice),) = due
        return [("Done", "notice", f"done:{number}:{notice}"),
                ("In an hour", "notice", f"later:{number}:{notice}")]  # fmt: skip
    made = []
    if item["kind"] in DAY and said != item["display"].get("page"):
        made.append(("Your day", "briefing", ""))
    if item["kind"] in RUN:
        made.append(("Show the run", "say", "how is my kaggle run"))
    return [*made, ("Useful", "notice", f"useful:0:{item['id']}"),
            ("Too often", "notice", f"too_frequent:0:{item['id']}")]  # fmt: skip


def press(value: str) -> tuple[str, str]:
    """Do what a notice's button says: what the phone shows, and the act that takes it back."""
    from vesper.capabilities.errors import CapabilityError, PreconditionError

    what, number, notice = value.split(":")
    back = ""
    try:
        if what in ("useful", "too_frequent"):
            _feedback(notice, what)
            return "Noted.", ""
        shown = _reminder(what, int(number))
        back = f"open:{number}:{notice}" if what == "done" else ""
        if what != "open":
            _feedback(notice, "useful")  # acted on: it was wanted
    except (CapabilityError, PreconditionError, LookupError, ValueError) as error:
        return str(error).strip("'\"").partition(" (")[0] or "That did not work.", back
    return shown, back


def _reminder(what: str, number: int) -> str:
    from vesper.capabilities.tools import reminders

    if what == "done":
        result = reminders.complete(f"#{number}")
        more = " Its commitment stays open." if "commitment" in result else ""
        return f"Reminder {number} is done.{more}"
    if what == "later":
        until = datetime.now() + timedelta(hours=1)
        reminders.snooze(f"#{number}", until.strftime("%Y-%m-%dT%H:%M"))
        return f"Reminder {number}: again at {until:%H:%M}."
    with reminders._store() as store:  # noqa: SLF001 - the store the two above write
        store.set_status(number, "open")
    return f"Reminder {number} is open again."


def _feedback(notice: str, value: str) -> None:
    from vesper.memory import attention

    with attention.AttentionStore(key=attention.store_key()) as store:
        if store.get(notice) is not None:  # aged out: nothing to learn from
            store.feedback(notice, value, time.time())
