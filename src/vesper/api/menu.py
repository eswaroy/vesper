"""The page's menu and its Settings view (2026-10-19, decision 14 of
documents/ui-frontend-decision.md).

``lines``: one line of live state for each view the menu lists ("1 running", "3 open · 2 due
today", "signed in · 5 days left"), read when the menu opens, never polled. ``settings_rows``: the
state of everything the owner types at a terminal (a voice, the owner check, alerts, remote
access...), each with the command that changes it; the page shows them and never changes one.

Everything is read from each subsystem's own reader, never by parsing its file here, on the
server's thread (so the menu answers while a request waits at the gate), and nothing here writes.
**Two views never feed a line**: the briefing, because reading it marks it as given, and the wish
list, because it shows the owner's own words. A line that cannot be read is left out, and a
setting that cannot be read says so: the menu still opens, and nothing is guessed.
"""

import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

Line = dict[str, str]


def lines(app: Any, *, phone: bool = False) -> dict[str, Line]:
    """{view: {"text", "tone"}} for each view with something to say now. ``phone``: the call
    came from the paired phone, which is not shown the laptop's pairing state."""
    readers: dict[str, Callable[[Any], Line | None]] = {
        "briefing": _briefing, "reminders": _reminders, "jobs": _jobs, "undo": _undo,
        "inbox": _inbox, "now": _now,
        "triggers": _triggers, "google": _google, "models": _models, "proofs": _proofs,
        "nightshift": _nightshift, "autonomy": _autonomy, "exposure": _exposure,
        "library": _library_tests, "truth": _truth, "guard": _guard,
        "anticipation": _anticipation, "browser": _browser, "voices": _voices,
        "modes": _modes_line, "signal": _signal_line,
        "telegram": _telegram_line, "channels": _channels_line,
        "orders": _orders_line, "github": _github_line,
    }  # fmt: skip
    if not phone:
        readers["phone"] = _phone  # pairing phones is the laptop's (api/remote.LAPTOP_ONLY)
        readers["places"] = _places_line  # phones' ids too (2026-11-22)
    found: dict[str, Line] = {}
    for name, read in readers.items():
        try:
            line = read(app)
        except Exception:  # noqa: BLE001 - a line not read is left out; the menu still opens
            line = None
        if line:
            found[name] = line
    return found


def _line(text: str, tone: str = "") -> Line:
    return {"text": text, "tone": tone}


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def when(stamp: float, now: float | None = None) -> str:
    """A past moment as a person says it: "08:10", "yesterday 21:05", "Tue 13 Oct"."""
    today = datetime.fromtimestamp(now if now is not None else time.time()).date()
    then = datetime.fromtimestamp(stamp)
    if then.date() == today:
        return then.strftime("%H:%M")
    if (today - then.date()).days == 1:
        return "yesterday " + then.strftime("%H:%M")
    return then.strftime("%a %d %b")


# ------------------------------------------------------------------ the views' lines
def _github_line(app: Any) -> Line | None:
    """The GitHub tab's last read (never a read of GitHub here): how much needs the owner."""
    from vesper.api import githubview

    found = githubview.cached_counts()
    if found is None:
        return None
    if found["needs"]:
        return _line(f"{found['needs']} need{'s' if found['needs'] == 1 else ''} you", "warn")
    return _line("nothing needs you")


def _briefing(app: Any) -> Line:
    from vesper.cli import briefing as briefing_cli

    last = briefing_cli.last_briefing()  # when it was given; reading the briefing would mark it
    return _line(f"last given {when(last)}" if last else "not given yet")


def _reminders(app: Any) -> Line:
    from vesper.cli import reminders as reminders_cli
    from vesper.core.morning import reminders_today

    store = reminders_cli.open_reminders()
    if store is None:
        return _line("none kept")
    with store:
        kept = store.all("open")
        due, overdue = reminders_today(store, datetime.now())
    if not kept:
        return _line("nothing open")
    parts = [f"{len(kept)} open"]
    if due:
        parts.append(f"{len(due)} due today")
    if overdue:
        parts.append(f"{overdue} overdue")
    return _line(" · ".join(parts), "warn" if due or overdue else "")


def _jobs(app: Any) -> Line:
    active = app.runner.session.jobs.recent(limit=50, active_only=True)
    running = sum(1 for job in active if str(job.state).lower() == "running")
    waiting = len(active) - running
    if not active:
        return _line("nothing running")
    parts = [f"{running} running"] if running else []
    if waiting:
        parts.append(f"{waiting} waiting")
    return _line(" · ".join(parts), "cool")


def _undo(app: Any) -> Line:
    from vesper.cli.undo import LIST_LIMIT
    from vesper.safety.undo import UndoJournal

    # A connection of its own, for this read: the session's journal stays on its thread.
    with UndoJournal(app.runner.session.journal.directory) as journal:
        count = len(journal.undoable(limit=LIST_LIMIT))
    if not count:
        return _line("nothing to put back")
    return _line(f"{count}{'+' if count >= LIST_LIMIT else ''} can be put back")


def _triggers(app: Any) -> Line:
    from vesper.triggers.listing import rows
    from vesper.triggers.spec import load_triggers
    from vesper.triggers.store import TriggerStore

    store = TriggerStore()
    if store.paused():
        return _line("paused: nothing fires", "warn")
    specs, _ = load_triggers()
    built = [row for row in rows(specs, store) if row["state"] != "planned"]
    on = sum(1 for row in built if row["state"] == "enabled")
    return _line(f"{on} of {len(built)} on" if on else f"all {len(built)} off")


def _anticipation(app: Any) -> Line:
    """S11: off, or how many runs ahead were used."""
    from vesper.core import anticipate

    found = anticipate.overview()
    if not found["on"]:
        return _line("off")
    runs = found["report"]
    if not runs["runs"]:
        return _line("on; nothing run ahead yet")
    return _line(f"{runs['hits']} of {_plural(runs['runs'], 'run')} ahead used")


def _voices(app: Any) -> Line:
    """The voice vesper speaks as, and how many of the shelf's voices are on this laptop."""
    from vesper.core import voices, voiceshelf

    chosen = voices.chosen()
    name = voiceshelf.BY_ID[chosen].name if chosen in voiceshelf.BY_ID else (
        "Windows' default" if chosen == voices.DEFAULT else chosen)  # fmt: skip
    return _line(f"speaks as {name} · {len(voiceshelf.SHELF)} voices")


def _orders_line(app: Any) -> Line:
    """How many standing orders run, and how many wait for approval (memory/orders.py)."""
    from vesper.memory import orders

    store = orders.open_if_any(key=orders.store_key())
    if store is None:
        return _line("none yet")
    with store:
        states = [o.state for o in store.listed(every=True)]
    waiting = states.count("pending")
    parts = [f"{states.count('active')} running"]
    if waiting:
        parts.append(f"{waiting} waiting for approval")
    if states.count("paused"):
        parts.append(f"{states.count('paused')} paused")
    return _line(" · ".join(parts), "warn" if waiting or "paused" in states else "")


def _modes_line(app: Any) -> Line:
    """The current mode, and how many front doors keep their own (core/modes.py)."""
    from vesper.core import modes

    now, bound = modes.current(), modes.bindings()
    tail = f" · {_plural(len(bound), 'front door')} with its own" if bound else ""
    return _line(f"{now} mode{tail}" if now else f"no mode: everything offered{tail}")


def _places_line(app: Any) -> Line:
    """How many places are named and how many phones may say them (core/nodes.py)."""
    from vesper.core import nodes

    named = nodes.places()
    phones = sum("location" in held for held in nodes.abilities().values())
    if not named:
        return _line("no places named")
    return _line(f"{_plural(len(named), 'place')} · {_plural(phones, 'phone')} may say them",
                 "" if phones else "warn")  # fmt: skip


def _signal_line(app: Any) -> Line:
    """Signal's Note to Self: set up, linked, on (core/signalchannel.py)."""
    from vesper.core import signalchannel

    state = signalchannel.state()
    return _line({"on": "reading your Note to Self", "off": "linked, switched off"}.get(
        state, state))  # fmt: skip


def _telegram_line(app: Any) -> Line:
    """The owner's Telegram bot: bound, on (core/telegramchannel.py)."""
    from vesper.core import telegramchannel

    state = telegramchannel.state()
    return _line({"on": "answering you in Telegram", "off": "bound, switched off"}.get(
        state, "not bound"))  # fmt: skip


def _channels_line(app: Any) -> Line:
    """Who was turned away this week, by count only (core/channels.py)."""
    from vesper.core import channels

    turned = sum(sum(r.values()) for r in channels.counts(7).values())
    return _line(f"{turned} turned away this week" if turned else "nobody turned away this week",
                 "warn" if turned else "")  # fmt: skip


def _browser(app: Any) -> Line:
    """The extension: which browsers are connected, the shield, and the pages watched."""
    _, body = app.views.browser()
    if not body["connected"]:
        return _line("no browser connected")
    parts = [", ".join(body["connected"]) + " connected"]
    if body["shield"]:
        parts.append("shield on")
    if body["watches"]:
        parts.append(_plural(len(body["watches"]), "page") + " watched")
    return _line(" · ".join(parts))


def _guard(app: Any) -> Line:
    """S5: guarded calls this week, the refused ones in the warn tone."""
    _, body = app.views.guard()
    calls = body["calls"]
    if not calls and not body["servers"]:
        return _line("no guarded server yet")
    refused = sum(1 for c in calls if c["outcome"] in ("blocked", "declined"))
    said = f"{_plural(len(calls), 'guarded call')} this week"
    return _line(f"{said}, {refused} refused", "warn") if refused else _line(said)


def _truth(app: Any) -> Line:
    """S8: how many recent answers drew on a passage that has changed since."""
    from vesper.core import truth

    stale = len(truth.check_now())
    if not stale:
        return _line("every recent answer still holds")
    return _line(f"{_plural(stale, 'answer')} may no longer hold", "warn")


def _library_tests(app: Any) -> Line:
    """S9: the library's chapters on vesper's own tests, the flagged ones in the warn tone."""
    from vesper.memory.knowledge import selftest
    from vesper.memory.knowledge import store as knowledge

    if not knowledge.default_path().is_file():
        return _line("no library yet")
    with knowledge.KnowledgeStore(key=knowledge.store_key()) as store:
        scores = selftest.scores(store)
    if not scores:
        return _line("not tested yet")
    flagged = sum(1 for s in scores if s.flags)
    if flagged:
        return _line(f"{flagged} of {_plural(len(scores), 'chapter')} flagged", "warn")
    return _line(f"{_plural(len(scores), 'chapter')} tested, none flagged")


def _exposure(app: Any) -> Line:
    """S6: the latest report's counts, the risky places in the warn tone."""
    from vesper.safety import exposure

    report = exposure.latest()
    if report is None:
        return _line("no scan yet")
    places = report.get("places") or []
    risky = sum(1 for p in places if p.get("risks"))
    if risky:
        return _line(f"{_plural(risky, 'risky place')} hold identifiers", "warn")
    if not places:
        return _line("no identifiers found")
    return _line(f"{_plural(len(places), 'file')} {'holds' if len(places) == 1 else 'hold'} "
                 "identifiers")  # fmt: skip


def _autonomy(app: Any) -> Line:
    """S4, cheaply: the promotions in force, never the evidence (the view computes that)."""
    from vesper.safety import autonomy

    if not autonomy.default_path().is_file():
        return _line("everything asks first")
    with autonomy.AutonomyStore(key=autonomy.store_key()) as store:
        live = [p for p in store.promotions() if p.demoted_at is None]
    if not live:
        return _line("everything asks first")
    return _line(f"{_plural(len(live), 'kind')} of action run without asking")


def _nightshift(app: Any) -> Line:
    """S10: off, or what the last night's runs came to."""
    from vesper.jobs import nightshift

    if not nightshift.read_settings()["enabled"]:
        return _line("off")
    recent = nightshift.runs(since=time.time() - 18 * 3600)
    if any(nightshift._found_something(r.get("result")) for r in recent):
        return _line("found something last night", "warn")
    done = sum(1 for r in recent if r.get("outcome") == "done")
    return _line(f"{_plural(done, 'check')} last night, all fine" if done else "on, nothing yet")


def _proofs(app: Any) -> Line:
    """S1 and S2, cheaply: a sighting first; else whether the record is signed and canaries are
    planted. The full check (every row hashed again) runs when the view is opened."""
    from vesper.safety import canaries, ledger

    seen = len(canaries.sightings())
    if seen:
        return _line(f"{_plural(seen, 'sighting')}: open to see where", "warn")
    signed = "record signed" if ledger.public_key() else "record not signed yet"
    planted = "canaries planted" if canaries.planted() else "no canaries"
    return _line(f"{signed}, {planted}")


def _google(app: Any) -> Line:
    from vesper.capabilities.tools import google
    from vesper.cli import secrets as secrets_cli

    vault = app.runner.session.vault or secrets_cli.vault_factory()
    found = google.status(vault)  # names only, never a value, and no network
    if not found["signed_in"]:
        return _line("not signed in")
    if not found["signed_in_at"]:
        return _line("signed in")
    left = found["signed_in_at"] + google.TESTING_DAYS * 86_400 - time.time()
    if left <= 0:
        return _line("its week is over: sign in again", "warn")
    days = int(left // 86_400)
    if days == 0:
        return _line("signed in · ends today", "warn")
    return _line(f"signed in · {_plural(days, 'day')} left", "warn" if days == 1 else "")


def _models(app: Any) -> Line:
    from vesper.core import network
    from vesper.core.model_registry import selectable

    vault = app.runner.session.vault
    has = vault.has if vault is not None else (lambda _name: False)
    offline = network.offline_now()
    choices = selectable(has_secret=has, offline=offline)
    ready = sum(1 for choice in choices if choice["available"])
    text = f"{ready} of {len(choices)} can answer" + (" · offline" if offline else "")
    return _line(text, "warn" if ready == 0 else "")


def _inbox(app: Any) -> Line | None:
    _, kept = app.phone.items()
    waiting = kept["counts"]["new"]
    return _line(f"{waiting} waiting", "warn") if waiting else None


def _now(app: Any) -> Line | None:
    questions = len(app.hub.open_events())
    going = len(app.running_now())
    if questions:
        return _line(f"{questions} waiting for you", "warn")
    return _line(f"{going} going", "good") if going else None


def _phone(app: Any) -> Line:
    from vesper.api import remote

    state = remote.described()
    if not state["on"]:
        return _line("remote access off")
    talk = " · push-to-talk on" if state["voice"] else ""
    return _line(f"on · {_plural(app.pairing.phones, 'phone')} paired{talk}", "good")


# ------------------------------------------------------------------ Settings
Row = tuple[str, bool | None, str]  # (its state in words, on, the command that changes it)


def settings_rows(*, phone: bool = False) -> list[dict[str, Any]]:
    """Each setting typed at a terminal: {name, state, on, command}. The page shows the command
    to copy; it never runs one. ``phone`` is where the call came from (the rows are the same)."""
    rows: list[dict[str, Any]] = []
    for name, read in SETTINGS:
        try:
            state, on, command = read()
        except Exception as error:  # noqa: BLE001 - said in its row, never guessed
            state, on, command = f"could not be read ({type(error).__name__})", None, ""
        rows.append({"name": name, "state": state, "on": on, "command": command})
    return rows


def _night_shift() -> Row:
    from vesper.jobs import nightshift

    settings = nightshift.read_settings()
    if not settings["enabled"]:
        return "off", False, "vesper nightshift on"
    said = (f"on: after {settings['idle_minutes']} idle minutes on AC power, up to "
            f"{settings['budget_minutes']} minutes a night")  # fmt: skip
    return said, True, "vesper nightshift off"


def _voice() -> Row:
    from vesper.core import voices

    chosen = voices.chosen()
    words = "Windows' own voice (the default)" if chosen == voices.DEFAULT else chosen
    return words, None, "vesper voice speaker NAME"


def _owner() -> Row:
    from vesper.core import speaker_id

    voiceprint = speaker_id.load(key=speaker_id.store_key())
    if voiceprint is None:
        return (
            "off: not enrolled, so any voice saying vesper wakes it",
            False,
            "vesper voice enroll",
        )
    if voiceprint.wake_check:
        return "on: only your voice wakes vesper", True, "vesper voice owner off"
    return "off: your voiceprint is kept", False, "vesper voice owner on"


def _interrupt() -> Row:
    from vesper.core import voice

    on = voice.load_settings().get("interrupt") is True
    return ("on" if on else "off"), on, f"vesper voice interrupt {'off' if on else 'on'}"


def _capture() -> Row:
    """S12: what is held is the truth of the switch and the voiceprint check together."""
    from vesper.core import capture, speaker_id

    if not capture.is_on():
        return "off: nothing you say is held", False, "vesper voice capture on"
    try:
        voiceprint = speaker_id.load(key=speaker_id.store_key())
    except Exception:  # noqa: BLE001 - a voiceprint that cannot be read checks nothing
        voiceprint = None
    if voiceprint is None or not voiceprint.wake_check:
        return ("on, but nothing is held: it needs your voiceprint check", False,
                "vesper voice owner on")  # fmt: skip
    return ("on: the last 90 seconds in memory while listening, your voice only", True,
            "vesper voice capture off")  # fmt: skip


def _morning() -> Row:
    from vesper.core import alarms

    found = alarms.read_morning()
    if found["enabled"]:
        return f"on, at {found['at']}", True, "vesper briefing morning off"
    return "off", False, f"vesper briefing morning {found['at']}"


def _calendar_alerts() -> Row:
    from vesper.core import alarms

    found = alarms.read_calendar_alerts()
    if found["enabled"]:
        spoken = ", said aloud" if found["voice"] else ", shown only"
        return f"on, {found['before']} minutes before{spoken}", True, "vesper google alerts off"
    return "off", False, "vesper google alerts on"


def _switched(found: dict[str, bool], command: str) -> Row:
    """An alert switch kept as {enabled, voice}."""
    if found["enabled"]:
        return ("on, said aloud" if found["voice"] else "on, shown only"), True, f"{command} off"
    return "off", False, f"{command} on"


def _reminder_alerts() -> Row:
    from vesper.core import alarms

    return _switched(alarms.read_settings(), "vesper reminders alerts")


def _kaggle_alerts() -> Row:
    from vesper.core import alarms

    return _switched(alarms.read_kaggle_alerts(), "vesper kaggle alerts")


def _github_alerts() -> Row:
    from vesper.core import alarms

    return _switched(alarms.read_github_alerts(), "vesper github alerts")


def _github_writes() -> Row:
    from vesper.cli.github import _tokens

    if _tokens()[1]:
        return ("on: the write token is stored; every change asks first, and pushes, merges and "
                "comments always ask", True, "vesper github setup")  # fmt: skip
    return (
        "off: nothing on GitHub is changed (commits on this machine still work)",
        False,
        ("vesper github setup"),
    )


def _github_notices() -> Row:
    from vesper.triggers.store import TriggerStore

    if TriggerStore().state("attention.github").enabled is True:
        return ("on: reviews asked of you, and your pull requests approved, sent back or failing",
                True, "vesper triggers disable attention.github")  # fmt: skip
    return "off", False, "vesper triggers enable attention.github"


def _memory() -> Row:
    from vesper.memory import conversation_memory as memory

    found = memory.read_settings()
    if not found.enabled:
        return "off", False, "vesper memory context on"
    earlier = {"hosted": "hosted models may see what they answered then",
               "local": "the local model only", "off": "off"}[found.earlier]  # fmt: skip
    return (f"on: the last {found.turns} turns, {found.sessions} earlier conversations "
            f"({earlier})"), True, "vesper memory context off"  # fmt: skip


def _ocr() -> Row:
    from vesper.core import ocr

    engine = ocr.enabled()
    if engine:
        return f"on ({engine})", True, "vesper ocr disable"
    return "off", False, "vesper ocr enable windows"


def _remote() -> Row:
    from vesper.api import remote

    state = remote.described()
    if state["on"]:
        return f"on, for {state['host']}", True, "vesper remote off"
    return "off: this page answers this laptop only", False, "vesper remote on"


def _phone_voice() -> Row:
    from vesper.api import remote

    if not remote.described()["on"]:
        return "off: remote access is off", False, "vesper remote on"
    if remote.voice_on():
        return "on: hold its microphone button to talk", True, "vesper remote voice off"
    return "off", False, "vesper remote voice on"


def _stay_reachable() -> Row:
    from vesper.core import reachable

    if reachable.is_on():
        return "on: the lid does nothing while plugged in", True, "vesper remote stay off"
    return "off: a closed lid sleeps the laptop", False, "vesper remote stay on"


def _sign_in() -> Row:
    from vesper.capabilities.actions import signin

    if signin.registered():
        return "on: vesper starts when you sign in", True, "vesper remote startup off"
    return "off", False, "vesper remote startup on"


def _telugu() -> Row:
    from vesper.core import languages

    if languages.TELUGU in languages.selected():
        return "on: English and Telugu", True, "vesper voice language off te"
    return "off: English only", False, "vesper voice language on te"


def _commitment_alerts() -> Row:
    from vesper.core import alarms

    return _switched(alarms.read_commitment_alerts(), "vesper commitments alerts")


def _envelopes() -> Row:
    from vesper.safety import envelope

    if envelope.is_on():
        return ("on: card numbers, IDs, phones, emails and keys are replaced by stand-ins before "
                "a hosted model sees them; a private subject still stays here", True,
                "vesper envelopes off")  # fmt: skip
    return ("off: a request holding one is answered on this machine only", False,
            "vesper envelopes on")  # fmt: skip


def _library() -> Row:
    from vesper.core import knowledge_answer

    if knowledge_answer.implicit_on():
        return ("on: an ordinary question is looked up in your library first, on this machine",
                True, "vesper knowledge implicit off")  # fmt: skip
    return ("off: only when you ask your library in so many words", False,
            "vesper knowledge implicit on")  # fmt: skip


def _sources() -> Row:
    from vesper.core import sources

    found = sources.read_settings()
    if not found["grounding"]:
        return "off", False, "vesper sources grounding on"
    off = found["off"]
    state = (
        f"on: {len(off)} source{'' if len(off) == 1 else 's'} off" if off else "on: every source on"
    )
    return state, True, "vesper sources grounding off"


def _browser_shield() -> Row:
    from vesper.core import browserprefs

    if browserprefs.read()["shield"]:
        return ("on: lookalike sign-in pages are flagged, and a form sending a card, ID or key to "
                "a site vesper does not know is held for your say", True,
                "vesper browser shield off")  # fmt: skip
    return "off", False, "vesper browser shield on"


def _browsing_memory() -> Row:
    from vesper.core import browserprefs

    settings = browserprefs.read()
    if not settings["memory"]:
        return "off", False, "vesper browser memory on"
    sites = settings["memory_sites"]
    said = f"on: {len(sites)} site{'' if len(sites) == 1 else 's'} allowed" if sites else (
        "on, but no site is allowed yet: vesper browser memory allow SITE")  # fmt: skip
    return said, True, "vesper browser memory off"


def _watched_pages() -> Row:
    from vesper.triggers.store import TriggerStore

    if TriggerStore().state("attention.pagewatch").enabled is True:
        return ("on: watched pages are read again every half hour while vesper runs", True,
                "vesper triggers disable attention.pagewatch")  # fmt: skip
    return "off", False, "vesper triggers enable attention.pagewatch"


def _core() -> Row:
    from vesper.capabilities.actions import signin
    from vesper.core import gateway

    startup = " and starts when you sign in" if signin.core_registered() else ""
    if gateway.running() is not None:
        return (f"running: the alarms, triggers and channels, once for this machine{startup}",
                True, "vesper core stop")  # fmt: skip
    return f"not running{startup}", False, "vesper core start"


def _signal() -> Row:
    from vesper.core import signalchannel

    state = signalchannel.state()
    if state == "on":
        return "on: your Note to Self is read while vesper core runs", True, "vesper signal off"
    if state == "off":
        return "linked, off", False, "vesper signal on"
    return state, False, "vesper signal setup" if state.startswith("not set up") else (
        "vesper signal link")  # fmt: skip


def _telegram() -> Row:
    from vesper.core import telegramchannel

    state = telegramchannel.state()
    if state == "on":
        return "on: your bot answers you while vesper core runs", True, "vesper telegram off"
    if state == "off":
        return "bound, off", False, "vesper telegram on"
    return "not bound", False, "vesper telegram setup"


def _nodes() -> Row:
    from vesper.core import nodes

    told = [d for d, held in nodes.abilities().items() if "location" in held]
    named = nodes.places()
    where = f"places: {', '.join(named)}" if named else "no places named (vesper places add home)"
    if told:
        return (f"{len(told)} phone(s) may say when you arrive or leave; {where}", True,
                "vesper nodes deny PHONE location")  # fmt: skip
    return f"off; {where}", False, "vesper nodes allow PHONE location"


def _modes() -> Row:
    from vesper.core import modes

    now = modes.current()
    bound = ", ".join(f"{e} in {m}" for e, m in sorted(modes.bindings().items()))
    tail = f"; {bound}" if bound else ""
    if now:
        return f"{now} mode{tail}", True, "vesper mode use off"
    return f"none: everything offered{tail}", False, "vesper mode use work"


def _channels() -> Row:
    from vesper.core import channels

    turned = sum(sum(r.values()) for r in channels.counts(7).values())
    said = f"{turned} turned away this week, never answered" if turned else (
        "nobody turned away this week")  # fmt: skip
    return f"only you, on each; {said}", turned == 0, "vesper channels"


def _bookmarks() -> Row:
    from vesper.core import sites

    if sites.read_settings()["bookmarks"]:
        return "on", True, "vesper sites bookmarks off"
    return "off", False, "vesper sites bookmarks on"


SETTINGS: tuple[tuple[str, Callable[[], Row]], ...] = (
    ("vesper core (always on, nothing on screen)", _core),
    ("Signal, Note to Self", _signal),
    ("Telegram, your own bot", _telegram),
    ("Who each way in lets in", _channels),
    ("Mode (work, personal)", _modes),
    ("Your phone saying you arrived or left", _nodes),
    ("Speaking voice", _voice),
    ("Only your voice wakes vesper", _owner),
    ("Interrupting vesper mid-sentence", _interrupt),
    ("Noting what you just said", _capture),
    ("Telugu, spoken", _telugu),
    ("Morning briefing, spoken", _morning),
    ("Google Calendar alerts", _calendar_alerts),
    ("Reminder alerts", _reminder_alerts),
    ("Kaggle run alerts", _kaggle_alerts),
    ("GitHub CI alerts", _github_alerts),
    ("GitHub changes (pushes, pull requests, issues)", _github_writes),
    ("GitHub notices (reviews, your pull requests)", _github_notices),
    ("Commitment alerts", _commitment_alerts),
    ("Conversation memory", _memory),
    ("Answers from your library, without asking for it", _library),
    ("Private identifiers sealed for the stronger model (S7)", _envelopes),
    ("Facts looked up in trusted sources", _sources),
    ("Your browser's bookmarks, as sites vesper opens by name", _bookmarks),
    ("The browser shield (lookalike sign-ins, identifiers sent)", _browser_shield),
    ("Browsing memory (pages you read, on sites you allowed)", _browsing_memory),
    ("Watched pages, checked every half hour", _watched_pages),
    ("Reading the screen when no control is named (OCR)", _ocr),
    ("Your phone (remote access)", _remote),
    ("Push-to-talk from your phone", _phone_voice),
    ("Staying reachable with the lid closed", _stay_reachable),
    ("Starting vesper when you sign in", _sign_in),
    ("The night shift (safe work while plugged in and idle)", _night_shift),
)
