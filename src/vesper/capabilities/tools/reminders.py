"""``reminders.*``: a plain reminders and task list (2026-10-09, the owner's request).

Four capabilities over one small store (``memory/reminders.py``): ``create`` keeps one,
``list_reminders`` shows them, ``complete`` marks one done, ``cancel`` drops one. Shaped like the
facts memory (``capabilities/tools/memory.py``), and classified like it: each writes only
vesper's own store, never a file of the owner's, so each is a TOOL run in process (a written
reason: the store is opened with the trace store's key) with ``confirmation: AUTO``, and each
is reversible by its opposite (cancel what was made; ``vesper reminders reopen N`` what was
closed; ``vesper forget`` of the request that made one).

The words and the due time come from the request by rules (``core/parameters``:
``reminder_in_request``, ``due_in_request``, ``reminder_ref_in_request``), never a model. A
phrase the rules would not turn into a time ("at 5") stays in the reminder's words and the
result says why it was not set. Refused: a reminder carrying a CRITICAL value (a card, an ID
number, a key: vesper never keeps those), more than ``MAX_CHARS``, past ``MAX_OPEN`` open ones.
"""

from datetime import datetime
from typing import Any

from vesper.capabilities.errors import PreconditionError

WHICH = ("open", "today", "overdue", "done", "all")


def _alert_note(when: Any, level: Any) -> str:
    """When and how the reminder will be said (core/alarms.py), in the result: never a promise
    the alarm will not keep (it runs only while a front door is open)."""
    from vesper.core.alarms import DAY_HOUR, read_settings

    settings = read_settings()
    if not settings["enabled"]:
        return "alerts are off, so it is listed but not said (vesper reminders alerts on)"
    at = when.label() if when.has_time else f"{when.label()} {DAY_HOUR:02d}:00"
    how = (
        "said aloud and shown as a notification" if settings["voice"] else "shown as a notification"
    )
    personal = "" if str(level) == "NORMAL" else " (personal: only that a reminder is due)"
    return f"{how} at {at}{personal} while vesper ui, the tray or vesper voice is open"


def _store() -> Any:
    """The store the capabilities write (tests replace this)."""
    from vesper.memory.reminders import ReminderStore, store_key

    return ReminderStore(key=store_key())


def _store_if_any() -> Any:
    """The store when one exists, else None: a listing never creates it (tests replace this)."""
    from vesper.memory.reminders import open_if_any, store_key

    return open_if_any(key=store_key())


def _gate() -> Any:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    return EgressGate(Redactor())


def _now() -> datetime:
    from vesper.memory import reminders

    return reminders._clock()  # noqa: SLF001 - one clock for the rules and the handlers


def _due(value: str) -> Any:
    from vesper.memory.reminders import Due

    if not value:
        return None
    try:
        if "T" in value:
            return Due(datetime.fromisoformat(value), True)
        return Due(datetime.fromisoformat(value), False)
    except ValueError:
        raise PreconditionError(f"{value!r} is not a date vesper wrote") from None


# ------------------------------------------------------------------ create
def _place(value: str) -> tuple[str, str]:
    """("home", "arrive") from the reader's "arrive:home"; ("", "") for none. A place the owner
    has not named is refused, with how to name it (core/nodes.py)."""
    if not value:
        return "", ""
    from vesper.core import nodes

    on, _, place = str(value).partition(":")
    if on not in nodes.EVENTS or not place:
        raise PreconditionError(f"{value!r} is not a place to wait for")
    try:
        place = nodes.place_name(place)
    except ValueError as error:
        raise PreconditionError(str(error)) from error
    if place not in nodes.places():
        raise PreconditionError(
            f"{place} is not a place you named, so vesper cannot know when you get there: "
            f"vesper places add {place}, then let your phone say so (vesper nodes)"
        )
    return place, on


def _place_note(place: str, on: str) -> str:
    from vesper.core import nodes
    from vesper.memory.reminders import place_label

    told = any("location" in held for held in nodes.abilities().values())
    said = f"it is said {place_label(place, on)}, when your phone says so"
    return said if told else (f"{said}; no phone may say where it is yet: vesper nodes allow "
                              "PHONE location")  # fmt: skip


def create(text: str, due: str = "", google: bool = False, place: str = "") -> dict[str, Any]:
    from vesper.core.enums import Sensitivity
    from vesper.memory.reminders import MAX_CHARS, MAX_OPEN, read_due

    words = " ".join(str(text).split())
    if not words:
        raise PreconditionError('say what to be reminded of after "remind me to"')
    if len(words) > MAX_CHARS:
        raise PreconditionError(f"a reminder is at most {MAX_CHARS} characters; this is "
                                f"{len(words)}")  # fmt: skip
    found = _gate().classify(words)
    if found.level is Sensitivity.CRITICAL:
        raise PreconditionError(
            "vesper never keeps a card number, an ID number or a key "
            f"({', '.join(found.kinds)}); no reminder was made"
        )
    when = _due(due)
    where, on = _place(place)
    if where and when is not None:
        where = on = ""  # a time and a place: said at its time (memory/reminders._placed)
    now = _now()
    notes = list(read_due(words, now).notes)  # what stayed in the words, unread, and why
    if when is not None and when.has_time and when.at <= now:
        notes.append(f"{when.label()} has already passed: it is due at once")
    elif when is not None:
        notes.append(_alert_note(when, found.level))
    elif where:
        notes.append(_place_note(where, on))
    with _store() as store:
        existing = store.find_open(words)
        if (existing is not None and existing.place == where
                and existing.due_at == (when.at.timestamp() if when else None)):  # fmt: skip
            # No reminder_id: forgetting this request must leave the first one's reminder alone.
            return {"reminders": [existing.as_item(now)], "already": existing.id,
                    "open": store.count_open(), "sensitivity": existing.sensitivity}  # fmt: skip
        if store.count_open() >= MAX_OPEN:
            raise PreconditionError(
                f"{MAX_OPEN} reminders are open already: finish or cancel some first "
                "(vesper reminders)"
            )
        reminder_id = store.add(words, when, sensitivity=str(found.level), place=where,
                                place_on=on)  # fmt: skip
        made = store.get(reminder_id)
        count = store.count_open()
    result: dict[str, Any] = {
        "reminders": [made.as_item(now)] if made else [],
        "reminder_id": reminder_id,
        "open": count,
        "sensitivity": str(found.level),
    }
    if google:  # 1.4.0: the words named Google Tasks; it is kept here until a sync puts it there
        notes.append('kept as a reminder here; "sync google tasks" puts it in your Google Tasks')
    if notes:
        result["note"] = "; ".join(notes)
    return result


# ------------------------------------------------------------------ list
def list_reminders(which: str = "open", asked: str = "") -> dict[str, Any]:
    """``reminders.list``. ``asked`` is the word that asked for reminders (1.2.0: the resolver
    offers this capability only when the words say reminder, task or to-do); it changes
    nothing here."""
    from vesper.memory.reminders import ordered

    if which not in WHICH:
        raise PreconditionError(f"which must be one of {', '.join(WHICH)}")
    now = _now()
    store = _store_if_any()
    if store is None:
        return {"reminders": [], "count": 0, "which": which, "open": 0, "overdue": 0}
    with store:
        everything = store.all()
    chosen = [r for r in everything if _shown(r, which, now)]
    items = [r.as_item(now) for r in ordered(chosen, now)]
    open_ones = [r for r in everything if r.status == "open"]
    return {
        "reminders": items,
        "count": len(items),
        "which": which,
        "open": len(open_ones),
        "overdue": sum(1 for r in open_ones if r.overdue(now)),
    }


def _shown(reminder: Any, which: str, now: datetime) -> bool:
    if which == "all":
        return True
    if which == "done":
        return reminder.status == "done"
    if reminder.status != "open":
        return False
    if which == "overdue":
        return reminder.overdue(now)
    if which == "today":
        due = reminder.due
        return due is not None and (reminder.overdue(now) or due.at.date() == now.date())
    return True


# ------------------------------------------------------------------ complete, cancel
def complete(which: str) -> dict[str, Any]:
    return _close(which, "done")


def cancel(which: str) -> dict[str, Any]:
    return _close(which, "cancelled")


def _close(which: str, status: str) -> dict[str, Any]:
    from vesper.memory.reminders import matches

    reference = " ".join(str(which).split())
    if not reference:
        raise PreconditionError('say which reminder: its number ("reminder 3") or its words')
    now = _now()
    with _store() as store:
        if reference.startswith("#") and reference[1:].isdigit():
            reminder = store.get(int(reference[1:]))
            if reminder is None:
                raise PreconditionError(f"there is no reminder {reference[1:]} (vesper reminders)")
            if reminder.status != "open":
                raise PreconditionError(
                    f"reminder {reminder.id} is {reminder.status} already "
                    f"(vesper reminders reopen {reminder.id} opens it again)"
                )
        else:
            candidates = [r for r in store.all("open") if matches(reference, r.text)]
            if not candidates:
                raise PreconditionError(f"no open reminder matches {reference!r}: "
                                        f"{_listing(store.all('open'))}")  # fmt: skip
            if len(candidates) > 1:
                raise PreconditionError(f"more than one open reminder matches {reference!r}; "
                                        f"say its number: {_listing(candidates)}")  # fmt: skip
            reminder = candidates[0]
        closed = store.set_status(reminder.id, status)
        count = store.count_open()
    # "reminder", never "reminder_id": only the request that MADE a reminder takes it with it
    # when forgotten (memory/reminders.reminder_ids_in).
    result: dict[str, Any] = {"reminders": [closed.as_item(now)], "reminder": closed.id,
                              "status": status, "open": count}  # fmt: skip
    consequence = _commitment_consequence(closed.id, status)
    if consequence is not None:  # W07: closing a linked reminder never finishes the work
        result["commitment"] = consequence["commitment"]
        result["consequence"] = consequence["effect"]
        result["note"] = consequence["said"]
    return result


def _commitment_consequence(reminder_id: int, status: str) -> dict[str, Any] | None:
    """What closing this reminder means for the commitment linked to it (W07), recorded in the
    commitment's history; None when no open commitment is linked."""
    from vesper.capabilities.tools import commitments

    store = commitments._store_if_any()  # noqa: SLF001 - the same store the commitments use
    if store is None:
        return None
    with store:
        return store.reminder_closed(reminder_id, status)


# ------------------------------------------------------------------ snooze (W07)
SNOOZE_LOOKBACK_S = 3600  # "snooze it": the reminder said within the last hour


def snooze(which: str = "", until: str = "", note: str = "") -> dict[str, Any]:
    """``reminders.snooze``: due again later, and said again then. "It" is the reminder said
    most recently (within the hour); otherwise its number or words, as complete and cancel."""
    from vesper.memory.reminders import matches

    if not until:
        raise PreconditionError(f"until when? {note or 'say how long, like for 10 minutes'}")
    when = _due(until)
    now = _now()
    if when.at <= now:
        raise PreconditionError(f"{when.label()} has already passed: say a later time")
    reference = " ".join(str(which).split())
    with _store() as store:
        if not reference:
            reminder = store.last_said(now.timestamp() - SNOOZE_LOOKBACK_S)
            if reminder is None:
                raise PreconditionError('no reminder was said in the last hour: say which one, '
                                        'like "snooze reminder 3 for 10 minutes"')  # fmt: skip
        elif reference.startswith("#") and reference[1:].isdigit():
            reminder = store.get(int(reference[1:]))
            if reminder is None:
                raise PreconditionError(f"there is no reminder {reference[1:]}")
        else:
            candidates = [r for r in store.all("open") if matches(reference, r.text)]
            if len(candidates) != 1:
                raise PreconditionError(
                    f"{'no' if not candidates else 'more than one'} open reminder matches "
                    f"{reference!r}: {_listing(candidates or store.all('open'))}"
                )
            reminder = candidates[0]
        before = reminder.due.label() if reminder.due else "no time"
        try:
            snoozed = store.snooze(reminder.id, when.at.timestamp())
        except (LookupError, ValueError) as error:
            raise PreconditionError(str(error)) from None
    said = f"Reminder {snoozed.id} is snoozed until {when.label()} (it was {before})."
    consequence = _linked(snoozed.id)
    if consequence:
        said += f" Commitment {consequence} keeps its own due day: snoozing never moves it."
    return {"reminders": [snoozed.as_item(now)], "reminder": snoozed.id, "status": "open",
            "snoozed_until": when.iso(), "said": said}  # fmt: skip


def _linked(reminder_id: int) -> int | None:
    from vesper.capabilities.tools import commitments

    store = commitments._store_if_any()  # noqa: SLF001 - the same store the commitments use
    if store is None:
        return None
    with store:
        found = store.by_reminder(reminder_id)
    return found.id if found is not None and found.is_open else None


def _listing(reminders: list[Any]) -> str:
    if not reminders:
        return "there are none open"
    shown = "; ".join(f"{r.id}. {r.text}" for r in reminders[:8])
    more = f"; and {len(reminders) - 8} more" if len(reminders) > 8 else ""
    return f"{shown}{more}"
