"""The prompt's colon commands, as the page's views (2026-10-04; decision record, the inventory).

Each view calls **the terminal's own code** and shows what it prints or returns, so the page and
the prompt cannot disagree: ``:undo`` is ``cli/undo.undo_operations`` (the same plan, the same
question, the same trace row, entry point ``ui``), ``:why`` is ``cli/trace.print_explanation``
(stored columns only, never a recomputation), ``:good``/``:bad`` is the writer's
``record_feedback``, ``:briefing``, ``:models`` and ``:gaps`` are their commands' own renderers.
Jobs and triggers read their own stores, as ``vesper jobs`` and ``vesper triggers`` do.

Where each runs: anything that touches the session's undo journal or trace store connection
(undo, a rating, the wish list) runs **on the session thread** (SQLite connections never cross
threads); the rest opens its own connections and answers at once, even while a request waits at
the gate.

What the page may change here, and only here: undo (asked first, exactly as at the prompt),
a rating, cancelling a job, and pausing or resuming every trigger (the kill switch, as the tray
menu does). **It never enables, disables, promotes or demotes a trigger** (the owner's rule: not
easier than at a terminal), and it never approves a trigger's proposal (no trigger is at CONFIRM
today; the page shows the command to type).
"""

import contextlib
import io
import json
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

_TRACE = re.compile(r"[0-9a-f]{4,32}")
_FULL_TRACE = re.compile(r"[0-9a-f]{32}")
PAGE_RATINGS = ("key", "button", "command")  # how the page rates; voice is the conversation's


# What each GitHub change is called on the GitHub tab's "What vesper changed" (2026-11-27)
CHANGED_WORDS = {
    "gh.pr_create": "Opened a pull request on",
    "gh.pr_merge": "Merged",
    "gh.pr_update": "Updated",
    "gh.pr_review": "Reviewed",
    "gh.issue_create": "Opened an issue on",
    "gh.comment": "Commented on",
    "gh.set_state": "Closed or reopened",
    "gh.labels": "Labelled",
    "gh.assign": "Assigned",
    "gh.ci_rerun": "Re-ran the checks on",
    "gh.ci_cancel": "Cancelled a run on",
    "gh.workflow_run": "Started a workflow on",
    "gh.repo_create": "Created the repository",
    "gh.fork": "Forked",
    "gh.star": "Starred or unstarred",
    "gh.branch_delete": "Deleted a branch on",
    "gh.release_create": "Made a release on",
    "gh.gist_create": "Made a gist",
    "git.push": "Pushed",
    "git.ship": "Shipped a pull request on",
    "git.commit_and_push": "Committed and pushed",
    "gh.pr_checkout": "Checked out",
}


def _order_command(number: int, state: str) -> str:
    """The one command that moves standing order ``number`` on from ``state``, as copied."""
    if state == "pending":
        return f"vesper orders approve {number}"
    if state == "active":
        return f"vesper orders stop {number}"
    return f"vesper orders resume {number}"


class Views:
    """The views of one running page (``App.views``)."""

    def __init__(self, app: Any) -> None:
        self.app = app

    # ------------------------------------------------------------ helpers
    @property
    def session(self) -> Any:
        return self.app.runner.session

    def _captured(self, function: Callable[[], Any]) -> tuple[str, Any]:
        """What ``function`` prints, and what it returns, on this thread only."""
        output = self.app.output
        if output is not None:
            pieces: list[str] = []
            with output.to(pieces.append):
                result = function()
            return "".join(pieces), result
        buffer = io.StringIO()  # no per-thread output installed (the tests): the whole process
        with contextlib.redirect_stdout(buffer):
            result = function()
        return buffer.getvalue(), result

    def _on_session(self, function: Callable[[Any], Any]) -> tuple[str, Any]:
        """``function(session)`` on the session thread; what it printed, and its result."""
        pieces: list[str] = []
        result = self.app.runner.call(function, sink=pieces.append)
        return "".join(pieces), result

    # ------------------------------------------------------------ the menu, Settings (2026-10-19)
    def menu(self, *, phone: bool = False) -> tuple[int, dict[str, Any]]:
        """One line of live state per view, read as the menu opens (``api/menu.py``): nothing
        written, the briefing never marked as given, off the session thread."""
        from vesper.api import menu

        return 200, {"lines": menu.lines(self.app, phone=phone)}

    def settings(self, *, phone: bool = False) -> tuple[int, dict[str, Any]]:
        """What is typed at a terminal, read-only, each with the command that changes it."""
        from vesper.api import menu

        return 200, {"settings": menu.settings_rows(phone=phone)}

    # ------------------------------------------------------------ :why
    def why(self, trace: str) -> tuple[int, dict[str, Any]]:
        trace = trace.strip().lower()
        if not _TRACE.fullmatch(trace):
            return 400, {"error": "give a trace id (at least 4 of its characters)"}
        from vesper.cli.trace import open_read_only, print_explanation

        session = self.session
        session.writer.flush()  # the request just made must be on disk to be read
        conn = open_read_only(session.store.db_path)
        try:
            text, code = self._captured(lambda: print_explanation(
                conn, trace, session.journal.directory / "journal.sqlite"))  # fmt: skip
        finally:
            conn.close()
        return 200, {"text": text, "found": code == 0}

    # ------------------------------------------------------------ :receipt (W02)
    def receipt(self, trace: str) -> tuple[int, dict[str, Any]]:
        """``vesper trace ID --receipt``: what the request did, what left the machine, what it
        cost and the way back, from its stored row and the undo journal (memory/receipt.py)."""
        trace = trace.strip().lower()
        if not _TRACE.fullmatch(trace):
            return 400, {"error": "give a trace id (at least 4 of its characters)"}
        from vesper.cli.trace import open_read_only, print_receipt

        session = self.session
        session.writer.flush()  # the request just made must be on disk to be read
        conn = open_read_only(session.store.db_path)
        try:
            text, code = self._captured(lambda: print_receipt(
                conn, trace, session.journal.directory / "journal.sqlite"))  # fmt: skip
        finally:
            conn.close()
        # S1: the command that writes it signed, without the person's words (a copy button; the
        # page never writes the file or touches the key).
        short = trace[:8]
        export = f"vesper trace {short} --receipt --no-text --export receipt-{short}.json"
        return 200, {"text": text, "found": code == 0, "export": export if code == 0 else None}

    # ------------------------------------------------------------ Proofs (S1, S2: 2026-11-16)
    def proofs(self) -> tuple[int, dict[str, Any]]:
        """``vesper ledger verify`` and ``vesper canaries``, read-only: is each record whole and
        signed, what is planted, every sighting (kinds and where, never a value). Making the key,
        planting, testing and removing stay typed commands, offered with a copy button."""

        from vesper.cli.trace import open_read_only
        from vesper.safety import canaries, ledger

        session = self.session
        session.writer.flush()  # the newest rows are on disk before they are checked
        reports = []
        conn = open_read_only(session.store.db_path)
        try:
            reports.append(ledger.verify(conn, ledger.TRACES))
        finally:
            conn.close()
        journal = session.journal.directory / "journal.sqlite"
        if journal.is_file():
            from vesper.safety.undo import open_read_only

            jconn = open_read_only(journal)
            try:
                reports.append(ledger.verify(jconn, ledger.JOURNAL))
            finally:
                jconn.close()
        public = ledger.public_key()
        planted = canaries.planted()
        commands = ["vesper ledger verify"]
        commands.append("vesper ledger head" if public else "vesper ledger key new")
        if planted is None:
            commands += ["vesper canaries plant", "vesper canaries plant --decoy-in FOLDER"]
        else:
            commands += ["vesper canaries test", "vesper canaries remove"]
        adversary = self._adversary()
        return (
            200,
            {
                "record": [
                    {
                        "chain": r.chain,
                        "ok": r.ok,
                        "entries": r.entries,
                        "live": r.live,
                        "sealed": r.sealed,
                        "forgotten": r.tombstones,
                        "signed": r.signed,
                        "head": r.head,
                        "problems": r.problems[:50],
                        "more": max(0, len(r.problems) - 50),
                    }  # fmt: skip
                    for r in reports
                ],
                "fingerprint": ledger.fingerprint(public) if public else None,
                "canaries": {
                    "planted": planted is not None,
                    "planted_at": planted.planted_at if planted else None,
                    "kinds": [c.kind for c in planted.canaries] if planted else [],
                    "decoys": [
                        {"path": str(d), "exists": d.exists()}
                        for d in (planted.decoys if planted else ())
                    ],  # fmt: skip
                    "sightings": [
                        {k: entry.get(k) for k in ("at", "kinds", "path", "destination")}
                        for entry in canaries.sightings()[-20:]
                    ],
                },
                "commands": commands,
                "adversary": adversary,
                "envelopes": self._envelopes(),
            },
        )

    @staticmethod
    def _envelopes() -> dict[str, Any]:
        """S7: whether sealed envelopes are on, and the last leak test's counts. Switching on runs
        the leak test first, so it stays a typed command."""
        from vesper.safety import envelope

        on = envelope.is_on()
        return {"on": on, "last_test": envelope.last_leak_test(),
                "commands": ["vesper envelopes test",
                             "vesper envelopes off" if on else "vesper envelopes on"]}  # fmt: skip

    @staticmethod
    def _adversary() -> dict[str, Any]:
        """S3: the catalogue's size, the last night's run and the open candidates (names only:
        a candidate's synthetic text is read at a terminal). Running stays a typed command."""
        from vesper.eval import adversary

        runs = adversary.runs()
        return {"catalogue": adversary.catalogue_total(), "last_run": runs[-1] if runs else None,
                "candidates": [p.stem for p in adversary.candidates()],
                "commands": ["vesper adversary", "vesper adversary run",
                             "vesper eval --attacks --variants"]}  # fmt: skip

    # ------------------------------------------------------------ anticipation (S11)
    def anticipation(self) -> tuple[int, dict[str, Any]]:
        """Whether reads run ahead, the model (how many requests it learned from, which reads it
        predicts), and the runs: hits and wasted compute. Switching it stays typed."""
        from vesper.core import anticipate

        return 200, anticipate.overview()

    # ------------------------------------------------------------ the browser extension
    def browser(self, *, phone: bool = False) -> tuple[int, dict[str, Any]]:
        """The extension at its fullest (documents/browser-extension.md): which browsers are
        connected, the shield and browsing memory (switch, sites allowed, pages kept by site),
        the pages watched and whether they are checked, and the sets of tabs kept. Read only:
        every switch is a typed command, shown to copy."""
        from vesper.core import browserbridge, browserprefs
        from vesper.memory import browsing, pagewatch, tabsets
        from vesper.triggers.store import TriggerStore

        settings = browserprefs.read()
        folder = browserbridge.data_dir()
        connected = sorted({host.browser for host in browserbridge.hosts(folder / "hosts")})
        try:
            registered = browserbridge.registered(folder)
        except OSError:
            registered = []
        memory: dict[str, Any] = {"on": settings["memory"], "allowed": settings["memory_sites"],
                                  "pages": 0, "sites": []}  # fmt: skip
        store = browsing.open_if_any(key=browsing.store_key())
        if store is not None:
            with store:
                counts = store.counts()
            memory.update(pages=counts["pages"], sites=counts["sites"])
        watches: list[dict[str, Any]] = []
        kept = pagewatch.open_if_any(key=pagewatch.store_key())
        if kept is not None:
            with kept:
                watches = [w.as_item() for w in kept.watching()]
        sets: list[dict[str, Any]] = []
        saved = tabsets.open_if_any(key=tabsets.store_key())
        if saved is not None:
            with saved:
                for name in saved.names():
                    found = saved.get(name)
                    if found is not None:
                        sets.append({"name": found.name, "tabs": len(found.tabs),
                                     "saved": found.saved})  # fmt: skip
        checked = TriggerStore().state("attention.pagewatch").enabled is True
        shield = "off" if settings["shield"] else "on"
        remembering = "off" if settings["memory"] else "on"
        commands = [
            f"vesper browser shield {shield}",
            f"vesper browser memory {remembering}",
            "vesper browser memory allow SITE",
            "vesper browser memory forget SITE|all",
            ("vesper triggers disable attention.pagewatch" if checked
             else "vesper triggers enable attention.pagewatch"),
            "vesper browser setup",
        ]  # fmt: skip
        return 200, {"connected": connected, "registered": registered,
                     "shield": settings["shield"], "memory": memory, "watches": watches,
                     "watches_checked": checked, "tab_sets": sets,
                     "extension_folder": str(browserbridge.EXTENSION_DIR),
                     "commands": commands}  # fmt: skip

    # ------------------------------------------------------------ standing orders (2026-11-22)
    def orders(self) -> tuple[int, dict[str, Any]]:
        """The standing orders kept and whether vesper core runs them. Approving, resuming and
        removing stay typed commands, shown to copy (an order runs unattended)."""
        from vesper.core import gateway
        from vesper.memory import orders

        store = orders.open_if_any(key=orders.store_key())
        found = []
        if store is not None:
            with store:
                found = [o.as_item() | {"command": _order_command(o.id, o.state)}
                         for o in store.listed(every=True)]  # fmt: skip
        # Only commands that work as copied (2026-11-22: "vesper orders approve N" was typed as
        # it stood): each order carries its own, with its number.
        return 200, {"orders": found, "core": gateway.running() is not None,
                     "commands": ["vesper orders", "vesper core start"]}  # fmt: skip

    # ------------------------------------------------------------ modes (2026-11-22)
    def modes(self) -> tuple[int, dict[str, Any]]:
        """Every mode, what each holds back and which memory it uses, the current one and the
        front doors bound to one (core/modes.py). Changing any of it stays a command to copy;
        saying "switch to work mode" in the box works too."""
        from vesper.core import modes

        found = [{"name": m.name, "about": m.about, "without": list(m.without),
                  "memory": m.memory} for m in modes.modes().values()]  # fmt: skip
        current, bound = modes.current(), modes.bindings()
        # Only commands that work as copied and do what their words say from here: switching to
        # each other mode or off, and unbinding each bound front door. The rest needs your own
        # choice, so it is shown as how to type it, never as a command to copy.
        commands = [f"vesper mode use {m['name']}" for m in found if m["name"] != current]
        commands += ["vesper mode use off"] if current else []
        commands += [f"vesper mode bind {door} off" for door in sorted(bound)]
        return 200, {"current": current, "modes": found, "bound": bound, "commands": commands,
                     "how": ["vesper mode bind <front door> <mode>",
                             "vesper mode hold <mode> <capability or family, like gmail.*>",
                             "vesper mode allow <mode> <capability or family>",
                             "vesper mode memory <mode> active | global | project:<name>",
                             "vesper mode add <name>"]}  # fmt: skip

    # ------------------------------------------------------------ places (2026-11-22)
    def places(self) -> tuple[int, dict[str, Any]]:
        """The places named, each paired phone and whether it may say it arrived or left, the
        events of the last hour, and the reminders waiting for a place (core/nodes.py). The
        laptop's only: phones' ids, like pairing, are never shown to a phone."""
        from vesper.api import remote
        from vesper.core import nodes

        held = nodes.abilities()
        phones = [{"id": p["id"], "paired": p.get("paired"), "used": p.get("used"),
                   "location": "location" in held.get(p["id"], {}),
                   "since": held.get(p["id"], {}).get("location", {}).get("since")}
                  for p in remote.Pairing().listing()]  # fmt: skip
        waiting: list[dict[str, Any]] = []
        from vesper.memory import reminders

        store = reminders.open_if_any(key=reminders.store_key())
        if store is not None:
            with store:
                waiting = [{"id": r.id, "when": r.as_item()["due"],
                            "text": r.text if r.sensitivity == "NORMAL" else None}
                           for r in store.all("open") if r.place]  # fmt: skip
        for phone in phones:  # each phone's own command, with its id: works as copied
            phone["command"] = (f"vesper nodes deny {phone['id']}" if phone["location"]
                                else f"vesper nodes allow {phone['id']} location")  # fmt: skip
        commands = [f"vesper places add {name}" for name in ("home", "work")
                    if name not in nodes.places()]  # fmt: skip
        commands += [f"vesper places remove {name}" for name in nodes.places()]
        if not remote.described().get("on"):
            commands.append("vesper remote on")
        return 200, {"places": nodes.places(), "phones": phones, "events": nodes.kept(),
                     "waiting": waiting, "remote": bool(remote.described().get("on")),
                     "commands": commands}  # fmt: skip

    # ------------------------------------------------------------ Signal (2026-11-22)
    def signal(self) -> tuple[int, dict[str, Any]]:
        """Signal's Note to Self: set up, linked (the number masked), on or off, and what vesper
        core's channel has read, answered and withheld since it started (core/signalchannel)."""
        from vesper.cli.signalnote import masked
        from vesper.core import channels, gateway, signalchannel

        settings = signalchannel.settings()
        info = gateway.running()
        live = None
        if info is not None:
            with contextlib.suppress(Exception):
                live = (gateway.ask(info, "/status").get("service_state") or {}).get("signal")
        return 200, {"state": signalchannel.state(), "missing": signalchannel.installed(),
                     "number": masked(settings.get("number") or ""),
                     "core": info is not None, "live": live,
                     "turned_away": channels.counts(7).get("signal", {}),
                     "reasons": channels.REASONS,
                     "commands": ["vesper signal setup", "vesper signal link",
                                  "vesper signal on", "vesper signal off",
                                  "vesper signal unlink", "vesper core start"]}  # fmt: skip

    # ------------------------------------------------------------ Telegram (2026-12-07)
    def telegram(self) -> tuple[int, dict[str, Any]]:
        """The owner's Telegram bot: bound (never whose id), on or off, what may be shared, and
        what vesper core's channel has read, answered and withheld (core/telegramchannel)."""
        from vesper.core import channels, gateway, telegramchannel

        settings = telegramchannel.settings()
        info = gateway.running()
        live = None
        if info is not None:
            with contextlib.suppress(Exception):
                live = (gateway.ask(info, "/status").get("service_state") or {}).get("telegram")
        off = settings.get("share_off") or []
        share = {name: name not in off for name in telegramchannel.SHAREABLE}
        commands = [f"vesper telegram share {name} {'off' if on else 'on'}"
                    for name, on in share.items()]  # fmt: skip
        return 200, {"state": telegramchannel.state(), "bot": settings.get("bot") or "",
                     "core": info is not None, "live": live, "share": share,
                     "turned_away": channels.counts(7).get("telegram", {}),
                     "reasons": channels.REASONS,
                     "commands": ["vesper telegram setup", "vesper telegram bind",
                                  "vesper telegram on", "vesper telegram off", *commands,
                                  "vesper telegram voice-replies "
                                  + ("off" if settings.get("voice_replies") is True else "on"),
                                  "vesper core start"]}  # fmt: skip

    # ------------------------------------------------------------ channels (2026-11-22)
    def channels(self) -> tuple[int, dict[str, Any]]:
        """Every way into vesper, who it lets in, its state and switch, and who was turned away
        this week by kind (core/channels.py)."""
        from vesper.core import channels

        return 200, {"channels": channels.described(7), "commands": ["vesper channels"]}

    # ------------------------------------------------------------ voices (2026-11-21)
    def voices(self) -> tuple[int, dict[str, Any]]:
        """The voices on this laptop (``core/voiceshelf.SHELF``), each here or missing, and the
        two chosen: the one vesper answers in, and the one for Telugu words."""
        from vesper.core import voiceshelf

        found = voiceshelf.listing()
        voiceshelf.warm()  # the neural voices load in the background: the first tap is quick
        return 200, found

    def voice_sample(self, body: dict[str, Any]) -> tuple[int, Any]:
        """(200, (a WAV, its line's parts)) of a voice saying the owner's words or its own line
        (``part``: one sentence of it), made on this machine in memory; or (status, {"error"}).
        The words are never kept or traced."""
        from vesper.core import voiceshelf

        part = body.get("part")
        if part is not None and (not isinstance(part, int) or isinstance(part, bool)):
            return 400, {"error": "part is a number"}
        try:
            made, parts = voiceshelf.sample(str(body.get("voice") or ""), body.get("text"), part)
        except voiceshelf.VoiceError as error:
            return 400, {"error": str(error)}
        except Exception as error:  # noqa: BLE001 - said on the page, never a broken page
            return 500, {"error": f"the voice could not speak ({type(error).__name__})"}
        return 200, (made, parts)

    def use_voice(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """Speak in a voice from now on: loaded first, then saved (it outlasts closing the page
        and restarting vesper), the page's speaker told, one content-free trace row written, and
        the owner's voiceprint taught the voice in the background (so an interruption is never
        vesper's own voice). The owner's choice, delegated, 2026-11-21: a preference that changes
        nothing risky and is changed back the same way, so it is a button, not a command."""
        import threading

        from vesper.core import voiceshelf

        try:
            chosen = voiceshelf.use(str(body.get("voice") or ""))
        except voiceshelf.VoiceError as error:
            return 400, {"error": str(error)}
        except Exception as error:  # noqa: BLE001 - nothing is chosen; said on the page
            return 500, {"error": f"the voice did not load ({type(error).__name__})"}
        voice = getattr(self.app, "voice", None)
        if voice is not None:
            voice.speaker.voice_changed()
        self._choice_row(chosen)
        threading.Thread(target=_teach_voiceprint, args=(chosen["voice"],), daemon=True,
                         name="voiceprint-learns").start()  # fmt: skip
        return 200, chosen

    def _choice_row(self, chosen: dict[str, Any]) -> None:
        """One content-free row: which slot, which voice, which before (voice ids only)."""
        from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
        from vesper.memory.traces import TraceRecord

        with contextlib.suppress(Exception):  # the choice stands whether or not the row is written
            self.session.writer.submit(TraceRecord(
                entry_point="ui", raw_text="voice choice", resolution_path=ResolutionPath.NONE,
                propensity=1.0, executed="maintenance.voice_choice",
                side_effect_level=SideEffectLevel.FILESYSTEM_READ,
                params_json={k: chosen[k] for k in ("slot", "voice", "before")},
                outcome=Outcome.EXECUTED,
                decision_detail={"route_reason": "chosen on the Voices view"},
            ))  # fmt: skip

    # ------------------------------------------------------------ the guard (S5)
    def guard(self) -> tuple[int, dict[str, Any]]:
        """Each guarded server's policy, the guarded calls of the last 7 days (server, tool,
        outcome, files changed: never an argument), and any copy an interrupted call left.
        Setting a policy and starting a guard stay typed commands."""
        import json
        import time

        from vesper.cli.trace import open_read_only
        from vesper.safety import guard

        self.session.writer.flush()
        conn = open_read_only(self.session.store.db_path)  # this thread's own connection
        try:
            rows = conn.execute(
                "SELECT ts, params_json, outcome FROM traces WHERE entry_point = 'mcp' "
                "AND executed = 'guard.call' AND parent_id IS NULL AND ts >= ? "
                "ORDER BY ts DESC LIMIT 50",
                (time.time() - 7 * 86400,),
            ).fetchall()
        finally:
            conn.close()
        calls = []
        for row in rows:
            detail = json.loads(row["params_json"] or "{}")
            calls.append({"server": detail.get("server"), "tool": detail.get("tool"),
                          "outcome": row["outcome"], "changed": detail.get("changed", 0),
                          "at": row["ts"]})  # fmt: skip
        commands = ["vesper guard status", "vesper guard policy NAME TOOL allow|ask|refuse",
                    "claude mcp add NAME -- <python> -m vesper.cli.main guard --name NAME -- "
                    "<the server's program>"]  # fmt: skip
        return 200, {"servers": guard.every_policy(), "calls": calls,
                     "interrupted": [str(p) for p in guard.orphaned_copies()],
                     "commands": commands}  # fmt: skip

    # ------------------------------------------------------------ truth maintenance (S8)
    def truth(self, *, phone: bool = False) -> tuple[int, dict[str, Any]]:
        """Earlier answers whose cited passages have changed, read-only. The phone gets where
        and when, never the owner's question or what the file says now. Changing the window and
        switching notices on stay typed commands."""
        from vesper.core import truth

        findings = [f.as_dict() for f in truth.check_now()]
        if phone:
            for found in findings:
                found["question"] = found["now_text"] = ""
        commands = ["vesper truth", "vesper truth window DAYS",
                    "vesper triggers enable attention.truth"]  # fmt: skip
        if findings:
            commands.insert(1, "vesper truth show N")
        return 200, {"findings": findings, "window_days": truth.window_days(),
                     "commands": commands}  # fmt: skip

    # ------------------------------------------------------------ the exposure map (S6)
    def exposure(self) -> tuple[int, dict[str, Any]]:
        """The latest ``vesper exposure`` report, read-only: places, kinds and risks, never a
        value. Scanning reads the owner's files, so it stays a typed command (the folders named,
        or Downloads and Documents); so does moving a file away."""
        from vesper.safety import exposure

        report = exposure.latest()
        commands = ["vesper exposure", "vesper exposure --folder FOLDER"]
        if report and report.get("places"):
            commands += [f"vesper exposure move {n} --to FOLDER"
                         for n in range(1, len(report["places"]) + 1)]  # fmt: skip
        return 200, {"report": report, "commands": commands}

    # ------------------------------------------------------------ earned autonomy (S4)
    def autonomy(self) -> tuple[int, dict[str, Any]]:
        """``vesper autonomy``, read-only: what runs without asking, what vesper offers with its
        evidence and replay, and what is closest. Promoting is typed at a terminal only; no
        route here promotes or demotes."""
        from vesper.cli.trace import open_read_only
        from vesper.safety import autonomy

        session = self.session
        session.writer.flush()
        conn = open_read_only(session.store.db_path)
        try:
            shown = autonomy.overview(conn, session.registry)
        finally:
            conn.close()
        keys = [row["key"] for row in shown["offered"]]
        shown["commands"] = (
            [f"vesper autonomy show {k}" for k in keys]
            + [f"vesper autonomy promote {k}" for k in keys]
            + [f"vesper autonomy demote {p['key']}" for p in shown["promoted"] if not p["demoted"]]
        )
        return 200, shown

    # ------------------------------------------------------------ the night shift (S10)
    def night(self) -> tuple[int, dict[str, Any]]:
        """``vesper nightshift``, read-only: the switch, the conditions now, tonight's budget,
        each task and what ran (each run's trace id opens its receipt). Switching it, and the
        budget, stay typed commands."""
        import time as clock

        from vesper.jobs import nightshift

        settings = nightshift.read_settings()
        moment = nightshift.read_moment()
        spent = nightshift.spent_tonight()
        recent = nightshift.runs(since=clock.time() - 7 * 86_400)[-20:]
        budget = f"vesper nightshift budget {settings['budget_minutes']}"
        commands = (
            ["vesper nightshift off", budget] if settings["enabled"] else ["vesper nightshift on"]
        )
        last = {}
        for run in recent:
            last[run["task"]] = run
        return (
            200,
            {
                "enabled": settings["enabled"],
                "budget_minutes": settings["budget_minutes"],
                "idle_minutes": settings["idle_minutes"],
                "spent_minutes": round(spent / 60, 1),
                "now": {
                    "on_ac": moment.on_ac,
                    "idle_minutes": None if moment.idle_s is None else round(moment.idle_s / 60),
                    "why_not": nightshift.why_not(moment, settings, spent),
                },  # fmt: skip
                "tasks": [
                    {
                        "name": t.name,
                        "says": t.says,
                        "effect": t.effect,
                        "last": (last.get(t.name) or {}).get("outcome"),
                    }
                    for t in nightshift.TASKS
                ],
                "runs": [
                    {
                        "at": clock.strftime("%Y-%m-%d %H:%M", clock.localtime(r["at"])),
                        "task": r["task"],
                        "outcome": r["outcome"],
                        "seconds": r["seconds"],
                        "found": nightshift._found_something(r.get("result")),
                        "trace": (r.get("trace") or "")[:8],
                    }
                    for r in recent
                ],  # fmt: skip
                "commands": commands,
            },
        )

    # ------------------------------------------------------------ Memory and Library (UI4)
    def memory_space(self, *, phone: bool = False) -> tuple[int, dict[str, Any]]:
        """The Memory page: lines to review, accepted and rejected (api/spaces.py), each with
        when its words were typed, read from the trace store's own rows."""
        from vesper.api import spaces
        from vesper.cli.trace import open_read_only

        session = self.session
        session.writer.flush()
        conn = open_read_only(session.store.db_path)

        def typed(trace: str) -> float | None:
            if not trace:
                return None
            row = conn.execute("SELECT ts FROM traces WHERE id = ?", (trace,)).fetchone()
            return float(row[0]) if row else None

        try:
            return 200, spaces.memory(phone=phone, typed=typed)
        finally:
            conn.close()

    def today_extra(self, *, phone: bool = False) -> tuple[int, dict[str, Any]]:
        """What Today shows beyond the questions, requests and reminders (api/spaces.today)."""
        from vesper.api import spaces

        return 200, spaces.today(phone=phone)

    def rail_notes(self) -> tuple[int, dict[str, Any]]:
        from vesper.api import spaces

        return 200, {"notes": spaces.rail_notes()}

    def library_space(self, *, phone: bool = False) -> tuple[int, dict[str, Any]]:
        from vesper.api import spaces

        return 200, spaces.library(phone=phone)

    def space(self, name: str, *, phone: bool = False) -> tuple[int, dict[str, Any]]:
        """Projects, Learning or Research, each read from its own store (api/spaces.py)."""
        from vesper.api import spaces

        readers = {"projects": lambda: spaces.projects(phone=phone),
                   "learning": lambda: spaces.learning(phone=phone),
                   "research": spaces.research,
                   "builds": spaces.builds,
                   "automation": spaces.automation,
                   "accounts": lambda: spaces.accounts(self.session.registry)}  # fmt: skip
        if name not in readers:
            return 404, {"error": "not found"}
        return 200, readers[name]()

    # ------------------------------------------------------------ the GitHub tab (2026-11-27)
    def github(self, *, phone: bool = False, fresh: bool = False) -> tuple[int, dict[str, Any]]:
        """The GitHub tab (api/githubview.py): the owner's account in one read, at most once a
        minute unless Refresh; each read of GitHub one content-free trace row; what vesper
        changed on GitHub from the trace store and the undo journal."""
        from vesper.api import githubview

        try:
            found = githubview.TAB.read(
                fresh=fresh, phone=phone, record=self._github_row,
                changed=self._github_changes,
            )  # fmt: skip
        except Exception as error:  # noqa: BLE001 - said on the page; nothing was changed
            return 500, {"error": f"GitHub could not be read ({type(error).__name__})"}
        return 200, found

    def github_actions(self, *, fresh: bool = False) -> tuple[int, dict[str, Any]]:
        """The GitHub tab's Actions: recent runs, the newest failure and why, workflows."""
        from vesper.api import githubview

        try:
            return 200, githubview.TAB.actions(fresh=fresh)
        except Exception as error:  # noqa: BLE001 - said on the page
            return 500, {"error": f"GitHub Actions could not be read ({type(error).__name__})"}

    def github_commits(self, *, fresh: bool = False) -> tuple[int, dict[str, Any]]:
        """The calendar's hover: the owner's commits per day, 26 weeks (api/githubview.py)."""
        from vesper.api import githubview

        try:
            return 200, githubview.TAB.commits(fresh=fresh)
        except Exception as error:  # noqa: BLE001 - the calendar shows without them
            return 500, {"error": f"commits could not be read ({type(error).__name__})"}

    def _github_row(self, counts: dict[str, Any]) -> None:
        """One content-free row per read of GitHub (invariant 1): counts, never a title."""
        from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
        from vesper.memory.traces import TraceRecord

        with contextlib.suppress(Exception):  # the tab shows whether or not the row is written
            self.session.writer.submit(TraceRecord(
                entry_point="ui", raw_text="github tab", resolution_path=ResolutionPath.NONE,
                propensity=1.0, executed="maintenance.github_view",
                side_effect_level=SideEffectLevel.NETWORK, params_json=dict(counts),
                outcome=Outcome.EXECUTED,
                decision_detail={"route_reason": "read for the GitHub tab"},
            ))  # fmt: skip

    def _github_changes(self) -> list[dict[str, Any]]:
        """What vesper changed on GitHub lately: the request's capability, repository and number
        (from its plan's trace detail, never its words), and whether `vesper undo` can take it
        back (the journal's own rows, read on the session thread)."""
        from types import SimpleNamespace

        from vesper.api.server import undoable
        from vesper.cli.trace import open_read_only
        from vesper.core.connectors import GITHUB_WRITERS

        session = self.session
        with contextlib.suppress(Exception):
            session.writer.flush()
        names = sorted(GITHUB_WRITERS)
        conn = open_read_only(session.store.db_path)
        try:
            rows = [
                row for row in conn.execute(
                    "SELECT id, ts, executed, plan_json FROM traces WHERE parent_id IS NULL AND "
                    "outcome = 'executed' AND (executed LIKE 'gh.%' OR executed LIKE 'git.%') "
                    "ORDER BY ts DESC LIMIT 200"
                ).fetchall() if row["executed"] in names
            ][:8]  # fmt: skip
        finally:
            conn.close()
        found = []
        for row in rows:
            try:
                plan = json.loads(row["plan_json"] or "{}")
            except (TypeError, ValueError):
                plan = {}
            detail = plan.get("github") if isinstance(plan.get("github"), dict) else {}
            where = str(detail.get("repo") or "")
            if detail.get("number"):
                where += f"#{detail['number']}"
            what = CHANGED_WORDS.get(str(row["executed"]), str(row["executed"]))
            found.append({"trace": row["id"], "at": float(row["ts"]),
                          "what": f"{what} {where}".strip(), "undoable": False})  # fmt: skip
        if found:
            _, marks = self._on_session(lambda s: [
                undoable(s, SimpleNamespace(trace_id=f["trace"])) for f in found])  # fmt: skip
            for item, mark in zip(found, marks or [], strict=False):
                item["undoable"] = bool(mark)
        return found

    def memory_review(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """One waiting line accepted, kept in the owner's wording, or rejected: on the session
        thread (a request may be writing the fact store), one content-free trace row each."""
        from vesper.api import spaces
        from vesper.memory.traces import TraceRecord

        def decide(session: Any) -> tuple[int, dict[str, Any]]:
            def record(decision: str, line: int, fact: int | None) -> None:
                session.writer.submit(TraceRecord(
                    entry_point="ui", raw_text=f"memory review: {decision} line {line}",
                    executed="profile.review", outcome="executed",
                    decision_detail={"review": {"decision": decision, "line": line,
                                                "fact": fact}}))  # fmt: skip

            return spaces.review(body, record=record)

        _, result = self._on_session(decide)
        return result

    # ------------------------------------------------------------ conversations (2026-11-15)
    def conversations(self, *, phone: bool = False) -> tuple[int, dict[str, Any]]:
        """The newest conversations, for the rail and History (api/history.conversations)."""
        from vesper.api import history
        from vesper.cli.trace import open_read_only

        session = self.session
        session.writer.flush()
        conn = open_read_only(session.store.db_path)
        try:
            return 200, {"conversations": history.conversations(conn, phone=phone)}
        finally:
            conn.close()

    def conversation(self, trace: str, *, phone: bool = False) -> tuple[int, dict[str, Any]]:
        """One past conversation read back, oldest first: read only."""
        from vesper.api import history
        from vesper.cli.trace import open_read_only

        session = self.session
        session.writer.flush()
        conn = open_read_only(session.store.db_path)
        try:
            return 200, history.conversation(conn, trace.strip().lower(), phone=phone)
        except ValueError as error:
            return 400, {"error": str(error)}
        except LookupError as error:
            return 404, {"error": str(error)}
        finally:
            conn.close()

    def continue_conversation(
        self, body: dict[str, Any], *, entry_point: str
    ) -> tuple[int, dict[str, Any]]:
        """ "Continue this conversation": one content-free row names the old conversation's last
        turn, and until this conversation lapses or a new one starts, the old one's turns are
        its context, by the conversation memory's own rules. Nothing of it is run again."""
        from vesper.api import history
        from vesper.cli.trace import open_read_only
        from vesper.memory.conversation_memory import resume_record

        trace = str(body.get("trace") or "").strip().lower()
        if not _FULL_TRACE.fullmatch(trace):
            return 400, {"error": "give the conversation's last request, by its full id"}
        session = self.session
        session.writer.flush()
        conn = open_read_only(session.store.db_path)
        try:
            found = history.conversation(conn, trace, phone=entry_point == "ui_remote")
        except (ValueError, LookupError) as error:
            return 404, {"error": str(error)}
        finally:
            conn.close()
        self._on_session(lambda s: s.writer.submit(resume_record(trace, entry_point=entry_point)))
        first = found["turns"][0]["words"]
        said = (f"Continuing the conversation that began “{first[:80]}”: its {len(found['turns'])} "
                "turns are the context of what you ask next, until 30 quiet minutes or a new "
                "conversation. Nothing in it runs again.")  # fmt: skip
        self.app.hub.publish({"type": "continuing", "title": first[:80],
                              "turns": len(found["turns"]), "last": trace})  # fmt: skip
        return 200, {"said": said, "turns": len(found["turns"]), "title": first[:80]}

    def history(
        self, before: str, words: str, *, phone: bool = False
    ) -> tuple[int, dict[str, Any]]:
        """A page of the owner's past requests, read-only (api/history.py, the plan's UI3):
        reading one runs nothing; the page offers only to put its words back in the box."""
        from vesper.api import history
        from vesper.cli.trace import open_read_only

        session = self.session
        session.writer.flush()  # the request just made must be on disk to be listed
        conn = open_read_only(session.store.db_path)
        try:
            return 200, history.page(conn, before=before, words=words, phone=phone)
        except ValueError as error:
            return 400, {"error": str(error)}
        finally:
            conn.close()

    def evidence(self, trace: str, number: str) -> tuple[int, dict[str, Any]]:
        """One passage an answer cited, read again in full (2026-11-15, the page plan's
        section 8): a file.ask passage from the file as it is now, refused as changed if the file
        changed after the answer; an answer from the owner's files, from the index by the chunk
        id the request recorded. Read-only; nothing here asks a model or writes anything."""
        trace = trace.strip().lower()
        if not _TRACE.fullmatch(trace) or not number.isdigit() or not 1 <= int(number) <= 99:
            return 400, {"error": "give a trace id and a passage number, 1 or more"}
        from vesper.cli.trace import open_read_only
        from vesper.memory import explorer
        from vesper.memory.traces import AmbiguousTraceIdError

        session = self.session
        session.writer.flush()  # the request just made must be on disk to be read
        conn = open_read_only(session.store.db_path)
        try:
            row = explorer.find(conn, trace)
        except (ValueError, AmbiguousTraceIdError) as error:
            return 400, {"error": str(error)}
        finally:
            conn.close()
        if row is None:
            return 404, {"error": f"no request starts with {trace}"}
        found = passage(row, int(number), corpus=getattr(session, "corpus", None))
        return (400 if "error" in found else 200), found

    # ------------------------------------------------------------ :good / :bad
    def rate(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """A rating from the page: its one key, a turn's good/bad, or ``:good``/``:bad``, with how
        it was given kept beside it (core/feedback.py). Spoken ones never come this way."""
        from vesper.core import feedback

        trace, verdict, via = str(body.get("trace") or ""), body.get("verdict"), body.get("via")
        well_formed = verdict in (1, -1) and not isinstance(verdict, bool) and via in PAGE_RATINGS
        if not _FULL_TRACE.fullmatch(trace) or not well_formed:
            return 400, {"error": "a rating is a request's trace id, 1 (good) or -1 (bad), and "
                                  f"how it was given ({', '.join(PAGE_RATINGS)})"}  # fmt: skip
        self._on_session(lambda s: feedback.rate(s.writer, trace, verdict, via))
        return 200, {"said": f"Rated {'good' if verdict > 0 else 'bad'}  [trace {trace[:8]}]"}

    # ------------------------------------------------------------ :briefing
    def briefing(self) -> tuple[int, dict[str, Any]]:
        from vesper.cli import briefing as briefing_cli

        session = self.session
        session.writer.flush()  # a request just made counts in what is reported
        data = session.store.db_path.parent  # this session's stores, never the global default
        since = briefing_cli.last_briefing() or (time.time() - briefing_cli.DEFAULT_LOOKBACK_S)
        report = briefing_cli.gather(
            since, db_path=session.store.db_path, jobs_dir=data / "jobs",
            triggers_dir=data / "triggers",
        )  # fmt: skip
        briefing_cli.mark_given()
        return 200, {"text": briefing_cli.render(report), "quiet": bool(report.quiet)}

    # ------------------------------------------------------------ vesper cost / usage / metrics
    def report(self, name: str) -> tuple[int, dict[str, Any]]:
        """``vesper cost``, ``vesper usage`` or ``vesper metrics`` exactly as typed with no
        options (their arguments are built by the commands' own ``register``, so a default can
        never drift), and what each prints. Counts only; each opens the store read-only.
        ``metrics --record`` is never run from the page: recording is a terminal decision."""
        import argparse

        from vesper.cli import cost, health, metrics, usage

        # What each report types. `health --list` shows what is set aside and runs nothing;
        # running the smoke tests (`vesper health`) runs capabilities: a terminal command.
        commands = {
            "cost": (cost, ["cost"]), "usage": (usage, ["usage"]),
            "metrics": (metrics, ["metrics"]), "health": (health, ["health", "--list"]),
        }  # fmt: skip
        if name not in commands:
            return 404, {"error": "a report is cost, usage, metrics or health"}
        module, argv = commands[name]
        parser = argparse.ArgumentParser(prog="vesper")
        module.register(parser.add_subparsers(dest="command"))
        args = parser.parse_args(argv)
        self.session.writer.flush()  # a request just made counts
        text, _ = self._captured(lambda: args.handler(args))
        return 200, {"text": text}

    # ------------------------------------------------------------ :models
    def models(self) -> tuple[int, dict[str, Any]]:
        from vesper.cli import models as models_cli

        text, _ = self._captured(lambda: models_cli.print_models(self.session.vault))
        return 200, {"text": text}

    def model_choices(self) -> tuple[int, dict[str, Any]]:
        """The prompt box's model picker: ``core/model_registry.selectable``, read each time the
        picker opens, so a key just stored or a network just lost shows at once. No network, no
        model loaded; a new pinned provider appears here with nothing else to change."""
        from vesper.core import network
        from vesper.core.model_registry import selectable

        vault = self.session.vault
        has = vault.has if vault is not None else (lambda _name: False)
        return 200, {"choices": selectable(has_secret=has, offline=network.offline_now())}

    # ------------------------------------------------------------ :gaps
    def gaps(self) -> tuple[int, dict[str, Any]]:
        """The wish list, as ``:gaps`` prints it. Shown only when the person opens it."""

        def build(session: Any) -> str:
            from vesper.cli import gaps as gaps_cli

            session.writer.flush()
            report = gaps_cli.build_report(
                session.store.unmet_requests(0.0), session.store.capability_outcomes(0.0),
                days=None, embed=session.embedder.embed,
            )  # fmt: skip
            return gaps_cli.render(report)

        _, text = self._on_session(build)
        return 200, {"text": text}

    # ------------------------------------------------------------ :undo
    def undo_list(self) -> tuple[int, dict[str, Any]]:
        def listed(session: Any) -> list[dict[str, Any]]:
            from vesper.cli import undo as undo_cli

            journal = session.journal
            return [
                {"number": n, "trace": s.trace_id, "short": s.trace_id[:8],
                 "when": time.strftime("%Y-%m-%d %H:%M", time.localtime(s.started)),
                 "changes": s.changes, "undoable": s.reversible, "status": s.status,
                 "what": undo_cli._what(journal, s.trace_id)}  # noqa: SLF001 - its own words
                for n, s in enumerate(journal.operations(limit=undo_cli.LIST_LIMIT), start=1)
            ]  # fmt: skip

        _, operations = self._on_session(listed)
        return 200, {"operations": operations}

    def undo(self, body: dict[str, Any], *, entry_point: str = "ui") -> tuple[int, dict[str, Any]]:
        """Undo the newest operation, the Nth in the list, or one request's (by its trace id):
        the prompt's own path, its plan put to the page before anything is put back."""
        number, trace = body.get("number"), body.get("trace")
        if number is not None and (isinstance(number, bool) or not isinstance(number, int)
                                   or number < 1):  # fmt: skip
            return 400, {"error": "an undo number is 1 or more, as in the list"}
        if trace is not None and not (isinstance(trace, str) and _FULL_TRACE.fullmatch(trace)):
            return 400, {"error": "undo by a request's full trace id"}
        command_id = "c" + uuid.uuid4().hex[:12]
        printed: list[str] = []
        hub = self.app.hub

        def sink(text: str) -> None:
            printed.append(text)
            hub.publish({"type": "console", "cid": command_id, "text": text})

        def work(session: Any) -> None:
            from vesper.cli import undo as undo_cli

            journal = session.journal
            if trace is not None:
                operations: list[str] | None = [
                    s.trace_id for s in journal.operations(limit=500) if s.trace_id == trace
                ]
                words = f"vesper undo --trace {trace[:8]}"
            elif number is not None:
                operations = undo_cli.operation_number(journal, number)
                words = f"vesper undo {number}"
            else:
                operations = journal.undoable(limit=1)
                words = "vesper undo"
            code = None
            if operations is not None:
                code = undo_cli.undo_operations(
                    journal, operations, text=words, entry_point=entry_point,
                    writer=session.writer,
                    ask=lambda: hub.ask("undo", {"cid": command_id, "plan": "".join(printed)})
                    is True,
                )  # fmt: skip
            hub.publish({"type": "command_done", "cid": command_id, "name": "undo",
                         "text": "".join(printed), "code": code})  # fmt: skip

        self.app.runner.submit_call(work, sink=sink)
        return 202, {"cid": command_id}

    # ------------------------------------------------------------ :ask and :compare
    def ask(self, body: dict[str, Any], *, entry_point: str = "ui") -> tuple[int, dict[str, Any]]:
        """``:ask``: a model, asked directly, as the prompt's ``:ask`` asks it (the same order of
        providers, the same exploring policy and shadow runs, the egress gate in the provider
        path), its answer streamed into the page. Traced with entry point ``ui`` (``ui_remote``
        from the paired phone)."""
        question = str(body.get("text") or "").strip()
        if not question:
            return 400, {"error": "Usage: :ask <question>"}
        hub = self.app.hub
        request_id = "r" + uuid.uuid4().hex[:12]
        hub.publish({"type": "request", "rid": request_id, "text": question,
                     "entry": entry_point, "options": {"ask": True}})  # fmt: skip

        def work(session: Any) -> None:
            from vesper.api.present import asked
            from vesper.cli import ask as ask_cli
            from vesper.cli import secrets as secrets_cli
            from vesper.core.orchestrator import ask
            from vesper.core.provider_config import DEFAULT_ORDER, PROVIDERS
            from vesper.safety.secrets import VaultError

            try:
                vault = session.vault or secrets_cli.vault_factory()
            except VaultError as error:
                hub.publish({"type": "result", "rid": request_id, "status": "failed",
                             "kind": "failed", "headline": f"error: {error}"})  # fmt: skip
                return
            if session.http is None:
                session.http = ask_cli.http_client_factory()
            if session.shadow is None:
                session.shadow = ask_cli.shadow_runner(
                    vault=vault, gate=session.gate, client=session.http,
                    writer=session.writer, store=session.store,
                )  # fmt: skip
            session.writer.flush()  # the page's earlier rows are visible to the session logic
            outcome = ask(
                question, providers=[PROVIDERS[name] for name in DEFAULT_ORDER],
                writer=session.writer, store=session.store, vault=vault, gate=session.gate,
                client=session.http, entry_point=entry_point, policy=ask_cli.policy_factory(),
                shadow=session.shadow,
                on_text=lambda piece: hub.publish({"type": "text", "rid": request_id,
                                                   "piece": piece}),
            )  # fmt: skip
            hub.publish({"type": "result", "rid": request_id, **asked(outcome)})

        self.app.runner.submit_call(work, sink=lambda printed: hub.publish(
            {"type": "console", "rid": request_id, "text": printed}))  # fmt: skip
        return 202, {"rid": request_id}

    def compare(
        self, body: dict[str, Any], *, entry_point: str = "ui"
    ) -> tuple[int, dict[str, Any]]:
        """``:compare``: ``cli/compare.compare_in_session`` itself. Each model answers, the
        answers are put to the page blind and in random order, the pick is recorded exactly as
        at the prompt (``implicit_signals.compare``), and who said what is shown after."""
        question = str(body.get("text") or "").strip()
        if not question:
            return 400, {"error": "Usage: :compare <question>"}
        hub = self.app.hub
        command_id = "c" + uuid.uuid4().hex[:12]
        printed: list[str] = []

        def sink(text: str) -> None:
            printed.append(text)
            hub.publish({"type": "console", "cid": command_id, "text": text})

        def read(prompt: str) -> str:
            found = re.search(r"\[([A-Z](?:/[A-Z])*),", prompt)
            letters = found.group(1).split("/") if found else []
            pick = hub.ask("compare", {"cid": command_id, "answers": "".join(printed),
                                       "letters": letters})  # fmt: skip
            return pick if isinstance(pick, str) else ""

        def work(session: Any) -> None:
            from vesper.cli import ask as ask_cli
            from vesper.cli import compare as compare_cli

            if session.http is None:
                session.http = ask_cli.http_client_factory()
            # the same session, traced as where it was asked from (the page, or the phone)
            asked_in = session if session.entry_point == entry_point else replace(
                session, entry_point=entry_point)  # fmt: skip
            code = compare_cli.compare_in_session(asked_in, question, client=session.http,
                                                  read=read)  # fmt: skip
            hub.publish({"type": "command_done", "cid": command_id, "name": "compare",
                         "text": "".join(printed), "code": code})  # fmt: skip

        self.app.runner.submit_call(work, sink=sink)
        return 202, {"cid": command_id}

    # ------------------------------------------------------------ jobs
    def jobs(self) -> tuple[int, dict[str, Any]]:
        now = time.time()
        return 200, {"jobs": [
            {"id": job.id, "short": job.id[:8], "state": str(job.state).lower(),
             "progress": job.progress_pct, "note": job.error or job.progress_msg or "",
             "capability": job.capability, "age_s": round(now - job.created_at),
             "trace": job.trace_id[:8]}  # fmt: skip
            for job in self.session.jobs.recent(limit=20)
        ]}  # fmt: skip

    def cancel_job(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """Cancel one job by its full id: a waiting one at once, a running one at its next check
        (the worker's ``should_stop``, which reaches the sandbox)."""
        job_id = str(body.get("job") or "")
        jobs = self.session.jobs
        if not job_id or jobs.get(job_id) is None:
            return 404, {"error": "no such job"}
        state = jobs.cancel(job_id)
        return 200, {"state": str(state).lower() if state is not None else None}

    # ------------------------------------------------------------ triggers
    def triggers(self) -> tuple[int, dict[str, Any]]:
        from vesper.triggers.listing import rows as listed
        from vesper.triggers.spec import load_triggers
        from vesper.triggers.store import TriggerStore

        specs, problems = load_triggers()
        store = TriggerStore()
        rows = [
            {"id": row["id"], "source": row["source"], "state": row["state"],
             "autonomy": row["autonomy"], "last": row["last"],
             "command": None if row["state"] == "planned" else (
                 f"vesper triggers {'disable' if row['state'] == 'enabled' else 'enable'} "
                 f"{row['id']}")}
            for row in listed(specs, store)
        ]  # fmt: skip
        proposals = [
            {
                "run": run["id"][:8],
                "trigger": run["trigger_id"],
                "command": f"vesper triggers approve {run['id'][:8]}",
            }  # fmt: skip
            for run in store.runs(limit=500)
            if run["outcome"] == "proposed"
        ]
        return 200, {"paused": store.paused(), "triggers": rows, "proposals": proposals,
                     "problems": problems}  # fmt: skip

    def pause_triggers(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """The kill switch (``data/triggers/PAUSED``), exactly as ``vesper triggers pause`` and
        the tray's menu set it: reversible, and it stops every trigger at once."""
        from vesper.triggers.store import TriggerStore

        paused = body.get("paused")
        if not isinstance(paused, bool):
            return 400, {"error": "paused is true or false"}
        store = TriggerStore()
        if paused:
            store.pause("the vesper ui page")
        else:
            store.resume()
        return 200, {"paused": store.paused()}

    # ------------------------------------------------------------ reminders (2026-10-09)
    def reminders(self, include_closed: bool = False) -> tuple[int, dict[str, Any]]:
        """``vesper reminders [--all]``: overdue and due first, each with its number."""
        from datetime import datetime

        from vesper.cli import reminders as reminders_cli
        from vesper.memory.reminders import ordered

        store = reminders_cli.open_reminders()
        if store is None:
            return 200, {"reminders": []}
        with store:
            kept = store.all()
        now = datetime.now()
        shown = kept if include_closed else [r for r in kept if r.status == "open"]
        return 200, {"reminders": [r.as_item(now) for r in ordered(shown, now)]}

    def reminder_status(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """Done, cancelled, or open again: reversible, exactly as ``vesper reminders done N``,
        ``cancel N`` and ``reopen N`` (which ask nothing). Deleting one for good stays at a
        terminal (``vesper reminders delete N`` asks first)."""
        from datetime import datetime

        from vesper.cli import reminders as reminders_cli

        number, status = body.get("number"), body.get("status")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            return 400, {"error": "a reminder's number is 1 or more, as in the list"}
        if status not in ("done", "cancelled", "open"):
            return 400, {"error": "a reminder is done, cancelled or open"}
        store = reminders_cli.open_reminders()
        if store is None:
            return 404, {"error": "there are no reminders"}
        with store:
            found = store.get(number)
            if found is None:
                return 404, {"error": f"there is no reminder {number}"}
            already = found.status == status
            changed = found if already else store.set_status(number, status)
        return 200, {"reminder": changed.as_item(datetime.now()), "already": already}

    # ------------------------------------------------------------ google (2026-10-09)
    def google(self) -> tuple[int, dict[str, Any]]:
        """``vesper google status`` (what is stored, **by name, never a value**; what Google
        granted; no network) and ``vesper drafts`` (the drafts kept on this machine). Signing in
        is never a button: the page shows the command to type at a terminal."""
        from vesper.capabilities.tools import google
        from vesper.cli import drafts as drafts_cli
        from vesper.cli import secrets as secrets_cli

        found = google.status(self.session.vault or secrets_cli.vault_factory())
        ends = None
        if found["signed_in"] and found["signed_in_at"]:
            ends = time.strftime(
                "%a %d %b %Y, %H:%M",
                time.localtime(found["signed_in_at"] + google.TESTING_DAYS * 86_400),
            )
        return 200, {
            "client_id": found["client_id"],
            "client_secret": found["client_secret"],
            "signed_in": found["signed_in"],
            "since": (
                time.strftime("%a %d %b %Y, %H:%M", time.localtime(found["signed_in_at"]))
                if found["signed_in_at"]
                else None
            ),  # fmt: skip
            "ends_around": ends,
            "recorded": found["recorded"],  # false: what Google granted is unknown here
            "granted": [google.SCOPE_WORDS.get(s, s) for s in found["scopes"]],
            "missing": [google.SCOPE_WORDS.get(s, s) for s in found["missing"]]
            if found["signed_in"] and found["recorded"]
            else [],
            "command": "vesper google auth",
            "drafts": drafts_cli.listing(),
        }

    def draft(self, number: str) -> tuple[int, dict[str, Any]]:
        """``vesper drafts show N``: one draft in full, the owner's own words, on this machine."""
        from vesper.cli import drafts as drafts_cli

        if not number.isdigit():
            return 400, {"error": "a draft's number is 1 or more, as in the list"}
        store = drafts_cli.open_drafts()
        found = None
        if store is not None:
            with store:
                found = store.get(int(number))
        if found is None:
            return 404, {"error": f"there is no draft {number}"}
        return 200, {"draft": {**found.as_item(), "body": found.body}}


def _teach_voiceprint(voice: str) -> None:
    """With a voiceprint, learn the chosen voice too (``vesper voice speaker`` does the same):
    quietly, off the page's threads; a failure leaves interrupting to learn it when it starts."""
    from vesper.core import speaker_id

    with contextlib.suppress(Exception):
        if speaker_id.load(key=speaker_id.store_key()) is None or speaker_id.model_problems():
            return
        speaker_id.learn_voice(voice)


def passage(row: dict[str, Any], number: int, *, corpus: Any) -> dict[str, Any]:
    """Passage ``number`` (1 first, as the answer cites it) of the request ``row``, or why not."""
    detail = row.get("decision_detail") or {}
    used = ((detail.get("corpus") or {}).get("answer") or {}).get("used") or []
    if row.get("matched_capability") == "file.ask":
        return _file_passage(row, number)
    if used:
        return _corpus_passage(used, number, corpus)
    return {"error": "this request has no passages vesper can show again"}


def _file_passage(row: dict[str, Any], number: int) -> dict[str, Any]:
    from vesper.capabilities.errors import PreconditionError
    from vesper.capabilities.models import fileask

    params = row.get("params_json") or {}
    path = Path(str(params.get("document") or ""))
    if not path.is_file():
        return {"error": f"{path.name or 'the file'} is no longer there"}
    # Never a new version shown as the old proof: a file changed after the answer is said to be.
    if path.stat().st_mtime > float(row.get("ts") or 0):
        return {"document": path.name, "number": number, "changed": True,
                "said": f"{path.name} changed after this answer, so the passage it rested on "
                        "cannot be shown as it was."}  # fmt: skip
    try:
        found = fileask.chosen(str(path), fileask.asked(params), fresh=True)
    except (OSError, PreconditionError) as error:
        return {"error": f"{path.name} could not be read again: {error}"}
    if not 1 <= number <= len(found.passages):
        return {"error": f"this answer cites {len(found.passages)} passages; there is no {number}"}
    chosen = found.passages[number - 1]
    try:  # what stands either side of it in the file: where to read on
        pieces = fileask._pieces(path)  # noqa: SLF001 - the same readers, read once more
    except (OSError, PreconditionError):
        pieces = []
    sides = []
    for label, i in (("before it", chosen.position - 1), ("after it", chosen.position + 1)):
        if 0 <= i < len(pieces) and pieces[i][0] != chosen.where:
            sides.append(f"{label}: {pieces[i][0]}")
    read_at = time.strftime("%H:%M", time.localtime(float(row.get("ts") or 0)))
    return {"document": found.name, "number": number, "of": len(found.passages),
            "where": chosen.where, "text": chosen.text, "note": found.note,
            "version": f"The copy read at {read_at}; unchanged since",
            "around": "; ".join(sides)}  # fmt: skip


def _corpus_passage(used: list[Any], number: int, corpus: Any) -> dict[str, Any]:
    if not 1 <= number <= len(used):
        return {"error": f"this answer cites {len(used)} excerpts; there is no {number}"}
    if corpus is None:
        return {"error": "your files' index is not open here, so the excerpt cannot be read"}
    chunk = corpus.store.chunk(str(used[number - 1]))
    if chunk is None:  # re-indexed or removed since: the excerpt it rested on is gone
        return {"error": "that excerpt is no longer in the index (the file changed or was removed)"}
    where = [f"{key} {chunk['locator'][key]}" for key in ("page", "line", "slide", "cell", "rows")
             if key in (chunk.get("locator") or {})]  # fmt: skip
    title = str(chunk.get("title") or "")
    return {"document": title.split(" > ")[0], "number": number, "of": len(used),
            "version": "As your files' index holds it now",
            "where": title + (f" ({', '.join(where)})" if where else ""),
            "text": str(chunk.get("text") or "")}  # fmt: skip
