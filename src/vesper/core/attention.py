"""One notification admission and delivery policy (W08, documents/proactive-attention.md).

Every proactive notice (a reminder falling due, a calendar alert, the morning briefing, a CI or
Kaggle run ending, a commitment at risk, a trigger's report, a meeting to prepare for, a reply
arriving, a selected dataset changing) is **offered** to one durable queue and **delivered** by
one policy: the trigger kill switch and the owner's pause, quiet hours (DST-correct, in a named
zone), manual focus and fresh calendar focus, an explicit owner-typed urgency rule, a shared
hourly and daily cap, a digest mode, snoozes and useful/too-frequent feedback. A repeated signal
is one notice. Nothing here runs a model, sends, buys, changes a setting or promotes autonomy:
a notice is words on a channel and a command the owner may type.

**What a notice says.** Its source's own rules decide what a public surface may show (a
personal reminder is already "a reminder is due, number N", a private event already "a private
event"). That display text is checked again by the egress gate (above NORMAL: dropped, the
generic notice shown) and kept only while the notice is pending; it is wiped the moment the
notice is settled and never enters a trace. A channel the owner made private (``vesper attention
private toast voice``: a lock screen, a shared room) shows only the generic notice. Every notice
ends with why now, the next useful command and how old its evidence is.

**Durability.** A content-free trace row is committed before anything is shown
(``delivery_intent``) and after (``delivery_receipt``); a notice claimed for delivery is never
shown twice, and an uncertain display is never automatically repeated.
"""

import contextlib
import hashlib
import json
import math
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from vesper.memory import sqlite as db
from vesper.memory.attention import KINDS

REASONS = {
    "reminder.due": ("A reminder is due", "its selected due time has arrived", "vesper reminders"),
    "calendar.starting": (
        "A calendar event is starting",
        "its scheduled start has arrived",
        "vesper briefing",
    ),
    "calendar.upcoming": (
        "A calendar event is near",
        "its selected alert window has arrived",
        "vesper briefing",
    ),
    "ci.finished": (
        "A watched CI run changed",
        "a selected run has new status evidence",
        "vesper github",
    ),
    "training.finished": (
        "A training run changed",
        "a run Vesper started has new status evidence",
        "vesper kaggle",
    ),
    "training.nan": (
        "A training run needs review",
        "its observed loss is not finite",
        "vesper kaggle",
    ),
    "commitment.risk": (
        "A commitment needs review",
        "a deadline or prerequisite is at risk",
        "vesper commitments",
    ),
    "morning.ready": (
        "Your briefing is ready",
        "your selected briefing time has arrived",
        "vesper briefing",
    ),
    "trigger.notice": (
        "A selected trigger has an update",
        "its guarded event was observed",
        "vesper triggers",
    ),
    "meeting.prepare": (
        "A meeting is approaching",
        "a calendar occurrence starts within 30 minutes",
        "vesper briefing",
    ),
    "reply.arrived": (
        "An expected reply arrived",
        "a later reply matched an explicitly watched thread",
        "vesper drafts",
    ),
    "task.question": (
        "Vesper is waiting for you",
        "something you asked for from your phone needs an answer",
        "open vesper on your phone",
    ),
    "task.finished": (
        "Vesper finished something",
        "something you asked for from your phone has ended",
        "open vesper on your phone",
    ),
    "inbox.ready": (
        "Something you captured can run now",
        "what you asked it to wait for has happened",
        "open vesper on your phone",
    ),
    "answer.stale": (
        "An earlier answer may no longer hold",
        "a passage of your files or library it drew on has changed",
        "vesper truth",
    ),
    "order.result": (
        "A standing order ran",
        "it is the time you set for it, and it only reads",
        "vesper orders",
    ),
    "page.changed": (
        "A page you watch changed",
        "a page you asked vesper to watch changed, or its price dropped below your amount",
        "what pages am I watching",
    ),
    "dataset.changed": (
        "A selected dataset changed",
        "its bytes differ from the experiment's selected baseline",
        "vesper attention watches",
    ),
}
# Facts a notice may carry: counts, ids and times only, never words.
NUMERIC_FACTS = frozenset(
    {
        "starts_at",
        "ends_at",
        "due_count",
        "draft_number",
        "reply_count",
        "watch_id",
        "experiment_id",
        "reminder_id",
        "commitment_id",
        "observed_signature_at",
        "voice",  # 1: the source's own switch lets it be said aloud
        "laptop_only",  # 1: its words stay on this machine: Telegram says the generic notice
    }
)
DISPLAY_FIELDS = ("title", "body", "spoken", "page")
MAX_DISPLAY = 2000
MAX_QUEUE = 2000
RETENTION_S = 30 * 86400
ERROR_EVERY_S = 600  # a failing flush is traced at most this often


@dataclass(frozen=True, slots=True)
class Notice:
    key: str
    kind: str
    observed: float
    expires: float
    source_trace_id: str | None = None
    facts: dict = field(default_factory=dict)
    # What a public surface may show, as the source's own rules wrote it: title, body (toast and
    # page), spoken (voice), page (a longer page text, e.g. the briefing). Never traced.
    display: dict | None = None


def paused() -> bool:
    from vesper.triggers.store import default_triggers_dir

    return (default_triggers_dir() / "PAUSED").exists()


def quiet(policy: dict, now: float) -> bool:
    if not policy["quiet_start"]:
        return False
    zone = None if policy["zone"] == "local" else ZoneInfo(policy["zone"])
    label = datetime.fromtimestamp(now, zone).strftime("%H:%M")
    first, last = policy["quiet_start"], policy["quiet_end"]
    return first <= label < last if first < last else label >= first or label < last


def _checked_display(display: dict | None) -> dict | None:
    """The display text when every part of it is a bounded string the egress gate rates NORMAL;
    otherwise None, and the generic notice is shown (over-classify: the asymmetry is total)."""
    if not display:
        return None
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

    kept = {}
    gate = EgressGate(Redactor())
    for name in DISPLAY_FIELDS:
        value = display.get(name)
        if value is None:
            continue
        if not isinstance(value, str) or not value.strip() or len(value) > MAX_DISPLAY:
            return None
        if exceeds(gate.classify(value).level, Sensitivity.NORMAL):
            return None
        kept[name] = " ".join(value.split()) if name != "page" else value.strip()
    if set(display) - set(DISPLAY_FIELDS):
        return None
    return kept or None


class Attention:
    def __init__(
        self,
        open_store: Callable,
        writer: Any,
        *,
        toast=None,
        page=None,
        say=None,
        phone=None,
        telegram=None,
        clock=time.time,
        paused=paused,
        entry_point="schedule",
        learned=None,
        rng=None,
    ):
        import random

        from vesper.core import notifylearn

        self.learned = learned or notifylearn.load  # F1: the saved model, read at each flush
        self.rng = rng or random.Random()  # noqa: S311 - exploration, not a secret
        self.phone, self.telegram = phone, telegram
        self.open_store, self.writer = open_store, writer
        self.toast, self.page, self.say = toast, page, say
        self.clock, self.paused = clock, paused
        self.entry_point = entry_point
        self._stop = threading.Event()
        self._thread = None
        self._users = 1
        self._shared_key: str | None = None
        self._last_error = 0.0

    def record(self, operation: str, detail: dict) -> str | None:
        from vesper.memory.traces import TraceRecord

        row = TraceRecord(
            entry_point=self.entry_point,
            executed="maintenance.attention",
            raw_text="attention event",
            outcome="executed",
            tier="tool",
            route="tool",
            sensitivity="HIGH",
            retention_class="HIGH",
            decision_detail={"attention": {"operation": operation, **detail}},
        )
        return row.id if self.writer.submit(row) and self.writer.durable(row.id) else None

    def offer(self, notice: Notice, *, dedup_s: float = 30 * 86400) -> str | None:
        now = self.clock()
        if (
            notice.kind not in KINDS
            or not notice.key
            or len(notice.key) > 2048
            or not 0 <= notice.observed <= now + 60
            or not notice.observed < notice.expires <= notice.observed + 48 * 3600
        ):
            raise ValueError("invalid bounded attention event")
        for name, value in notice.facts.items():
            if name in {"baseline_hash", "current_hash"}:
                if (
                    not isinstance(value, str)
                    or len(value) != 64
                    or any(c not in "0123456789abcdef" for c in value)
                ):
                    raise ValueError("invalid dataset fingerprint")
            elif (
                name not in NUMERIC_FACTS
                or type(value) not in {int, float}
                or not math.isfinite(value)
                or value < 0
            ):
                raise ValueError("attention facts contain only checked counts, ids and times")
        display = _checked_display(notice.display)
        if not self.record("observed", {"kind": notice.kind, "displayable": display is not None}):
            return None
        hashed = hashlib.sha256(notice.key.encode()).hexdigest()
        with self.open_store() as store, db.transaction(store.conn):
            row = store.conn.execute(
                # A notice no longer true (cancelled) or gone stale (expired) never absorbs a new
                # one: a reminder snoozed and due again must be said again.
                "SELECT id FROM attention_notices WHERE key_hash=? AND created>=? "
                "AND state NOT IN ('cancelled','expired') ORDER BY created DESC LIMIT 1",
                (hashed, now - dedup_s),
            ).fetchone()
            if row:
                return row[0]
            # Receipts are bounded: anything older than the retention ages out, an uncertain
            # 'delivering' claim left by a crash included (it is never retried, only kept).
            store.conn.execute(
                "DELETE FROM attention_notices WHERE created<?", (now - RETENTION_S,)
            )
            full = (
                store.conn.execute("SELECT count(*) FROM attention_notices").fetchone()[0]
                >= MAX_QUEUE
            )
            if not full:
                number = uuid.uuid4().hex
                store.conn.execute(
                    "INSERT INTO attention_notices(id,key_hash,kind,created,observed,expires,"
                    "not_before,state,source_trace_id,facts_json,display_json)"
                    " VALUES(?,?,?,?,?,?,?,'pending',?,?,?)",
                    (
                        number,
                        hashed,
                        notice.kind,
                        now,
                        notice.observed,
                        notice.expires,
                        now,
                        notice.source_trace_id,
                        json.dumps(notice.facts),
                        json.dumps(display) if display else None,
                    ),
                )
        if full:
            self.record("queue_full", {"kind": notice.kind, "limit": MAX_QUEUE})
            return None
        return number

    def legacy(
        self,
        source: str,
        title: str,
        body: str,
        *,
        spoken: str | None = None,
        page_text: str | None = None,
        facts: dict | None = None,
        voice: bool = False,
    ) -> str | None:
        """An existing alarm's notice: its title and body as its own rules wrote them for a
        public surface (and, for the briefing, the spoken and page text), offered to the
        queue. The words are kept only for display while pending; the key is their hash."""
        kinds = {
            "reminder": "reminder.due",
            "calendar": "calendar.upcoming",
            "ci": "ci.finished",
            "training": "training.finished",
            "commitment": "commitment.risk",
            "morning": "morning.ready",
            "trigger": "trigger.notice",
            "order": "order.result",
        }
        kind = kinds[source]
        if source == "training" and "loss went NaN or infinite" in body:
            kind = "training.nan"
        if source == "calendar" and "is starting now" in body:
            kind = "calendar.starting"
        now = self.clock()
        key = hashlib.sha256((title + "\0" + body).encode()).hexdigest()
        lifetime = 1200 if source == "calendar" else 12 * 3600
        display = {"title": title, "body": body, "spoken": spoken or body}
        if page_text:
            display["page"] = page_text
        facts = dict(facts or {})
        if voice:  # the source's own voice switch (vesper reminders alerts --voice, ...)
            facts["voice"] = 1
        return self.offer(
            Notice(key, kind, now, now + lifetime, facts=facts, display=display), dedup_s=300
        )

    def _deferred(self, row, policy, now, store):
        if row["kind"] in policy["urgent"]:
            return ""
        if quiet(policy, now):
            return "quiet_hours"
        if policy["focus_until"] > now:
            return "focus"
        if policy["context_until"] > now and policy["busy_until"] > now:
            return "meeting_or_calendar_focus"
        latest = store.conn.execute(
            "SELECT feedback FROM attention_notices WHERE kind=? AND feedback_at>? "
            "ORDER BY feedback_at DESC LIMIT 1",
            (row["kind"], now - 3600),
        ).fetchone()
        feedback = bool(latest and latest[0] == "too_frequent")
        if (policy["mode"] == "digest" or feedback) and now < row["created"] + 60 * policy[
            "digest_minutes"
        ]:
            return "feedback_digest" if feedback else "digest"
        return ""

    def _learned(self, row, policy, now, store, model) -> str:
        """F1: asked only after every rule said now. Decided once per notice and logged on it;
        held only when switched on, and then only until the digest window ends."""
        from vesper.core import notifylearn

        logged = row["learned_json"]
        if logged is None:
            last = store.conn.execute(
                "SELECT max(attempted) FROM attention_notices WHERE kind=? AND state='delivered'",
                (row["kind"],),
            ).fetchone()[0]
            recent = store.conn.execute(
                "SELECT count(*) FROM attention_notices WHERE state='delivered' AND attempted>?",
                (now - 3600,),
            ).fetchone()[0]
            x = notifylearn.features(
                row["kind"], now, zone=policy["zone"], delivered_last_hour=recent,
                minutes_since_kind=None if last is None else (now - last) / 60,
            )  # fmt: skip
            decision = notifylearn.decide(model, x, mode=policy["learned"], rng=self.rng)
            logged = decision.logged(x)
            store.conn.execute(
                "UPDATE attention_notices SET learned_json=? WHERE id=?", (logged, row["id"])
            )
        held = json.loads(logged).get("hold")
        if held and now < row["created"] + 60 * policy["digest_minutes"]:
            return "learned_digest"
        return ""

    def flush(self) -> list[str]:
        from vesper.core.attention_sources import still_relevant

        now = self.clock()
        with self.open_store() as store, db.transaction(store.conn):
            store.conn.execute(
                "UPDATE attention_notices SET state='expired',reason='stale',display_json=NULL "
                "WHERE state='pending' AND expires<=?",
                (now,),
            )
            policy = store.policy()
            if self.paused() or policy["paused"]:
                store.conn.execute(
                    "UPDATE attention_notices SET reason='paused' WHERE state='pending'"
                )
                return []
            if any(
                store.conn.execute(
                    "SELECT count(*) FROM attention_batches WHERE attempted>?",
                    (now - window,),
                ).fetchone()[0]
                >= policy[cap]
                for window, cap in ((3600, "max_hour"), (86400, "max_day"))
            ):
                store.conn.execute(
                    "UPDATE attention_notices SET reason='rate_limited' WHERE state='pending'"
                )
                return []
            model = self.learned()
            candidates = store.conn.execute(
                "SELECT * FROM attention_notices WHERE state='pending' AND "
                "not_before<=? ORDER BY observed",
                (now,),
            ).fetchall()
            rows = []
            for row in candidates:
                if not still_relevant(dict(row), store):
                    store.conn.execute(
                        "UPDATE attention_notices SET state='cancelled',reason='no_longer_true',"
                        "display_json=NULL WHERE id=?",
                        (row["id"],),
                    )
                    continue
                reason = self._deferred(row, policy, now, store)
                if not reason and row["kind"] not in policy["urgent"]:
                    reason = self._learned(row, policy, now, store, model)
                if reason:
                    store.conn.execute(
                        "UPDATE attention_notices SET reason=? WHERE id=?", (reason, row["id"])
                    )
                    continue
                rows.append(dict(row))
            rows.sort(key=lambda r: (r["kind"] not in policy["urgent"], r["observed"]))
            rows = rows[:20]
            channels = [c for c in policy["channels"] if self._channel(c) is not None]
            if not rows or not channels:
                return []
            batch = uuid.uuid4().hex
            store.conn.execute("DELETE FROM attention_batches WHERE attempted<?", (now - 86400,))
            store.conn.execute("INSERT INTO attention_batches VALUES(?,?)", (batch, now))
            for row in rows:
                store.conn.execute(
                    "UPDATE attention_notices SET "
                    "state='delivering',attempted=?,batch=? WHERE id=?",
                    (now, batch, row["id"]),
                )
        ids = [row["id"] for row in rows]
        if not self.record("delivery_intent", {"notices": ids, "channels": channels}):
            # No output occurred. Retry is safe; a crashed delivering claim is never retried.
            with self.open_store() as store:
                store.conn.execute(
                    "UPDATE attention_notices SET state='pending' WHERE batch=?", (batch,)
                )
            return []
        succeeded, failures = [], []
        for channel in channels:
            # A pause or preference may arrive while the durable intent is committing.
            # Recheck at the output boundary; previously accepted channels are never replayed.
            with self.open_store() as store:
                current = store.policy()
                moment = self.clock()
                if (
                    self.paused()
                    or current["paused"]
                    or any(self._deferred(r, current, moment, store) for r in rows)
                    or any(r["expires"] <= moment or not still_relevant(r, store) for r in rows)
                ):
                    break
                if channel not in current["channels"]:
                    continue
                private = channel in current["private"]
            try:
                callback = self._channel(channel)
                arguments = _rendered(channel, rows, private=private, now=now)
                if arguments is None:
                    continue  # nothing in this batch may be said aloud
                result = callback(*arguments)
                if result is False:
                    failures.append(channel)
                else:
                    succeeded.append(channel)
            except Exception:  # noqa: BLE001 - uncertainty is recorded, never automatically retried
                failures.append(channel)
        with self.open_store() as store:
            state = "delivered" if succeeded else "failed" if failures else "pending"
            store.conn.execute(
                "UPDATE attention_notices SET state=?,reason=?,"
                "display_json=CASE WHEN ?='pending' THEN display_json ELSE NULL END WHERE batch=?",
                (
                    state,
                    "channel_failure"
                    if failures
                    else "delivered"
                    if succeeded
                    else "context_changed",
                    state,
                    batch,
                ),
            )
        self.record(
            "delivery_receipt", {"notices": ids, "succeeded": succeeded, "failed": failures}
        )
        return ids if succeeded else []

    # ------------------------------------------------------------ one hub per process
    def _channel(self, name: str):
        if name == "telegram" and self.telegram is not None:
            from vesper.core import telegramchannel

            return self.telegram if telegramchannel.is_on() else None
        return {"toast": self.toast, "page": self.page, "voice": self.say,
                "phone": self.phone, "telegram": None}[name]  # fmt: skip

    def add_channels(self, *, toast=None, page=None, say=None, phone=None, telegram=None) -> None:
        """A second front-door part of the same process adds the channels it has; one already
        given is kept (the first part's voice mutes its own microphone, for instance)."""
        self.toast = self.toast or toast
        self.page = self.page or page
        self.say = self.say or say
        self.phone = self.phone or phone
        self.telegram = self.telegram or telegram

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name="vesper-attention")
            self._thread.start()
        return self

    def stop(self, timeout=1.0):
        with _SHARED_LOCK:
            self._users -= 1
            if self._users > 0:
                return  # another part of this process still uses the hub
            if self._shared_key is not None and _SHARED.get(self._shared_key) is self:
                del _SHARED[self._shared_key]
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)

    def _run(self):
        while not self._stop.is_set():
            try:
                self.flush()
            except Exception as error:  # noqa: BLE001 - a locked or invalid policy refuses delivery
                if self.clock() - self._last_error >= ERROR_EVERY_S:
                    self._last_error = self.clock()
                    with contextlib.suppress(Exception):
                        self.record("delivery_error", {"error": type(error).__name__})
            self._stop.wait(20)


def _rendered(channel: str, rows: list[dict], *, private: bool, now: float) -> tuple | None:
    """The arguments one channel is called with: the source's display text where it has one
    and the channel is not private, else the generic notice; with why now, the next useful
    command and the evidence's age (a voice says its sentence and why, never a command)."""
    shown = [None if private else json.loads(r.get("display_json") or "null") for r in rows]
    kinds = [r["kind"] for r in rows]
    reason = "; ".join(dict.fromkeys(REASONS[k][1] for k in kinds))
    action = (
        REASONS[kinds[0]][2]
        if len(set(kinds)) == 1 and len(rows) == 1
        else ("vesper attention digest")
    )
    age = max(0, int((now - min(r["observed"] for r in rows)) / 60))
    tail = f"Why now: {reason}. Next: {action}. Evidence observed {age} min ago."
    lines = [
        (d or {}).get("body") or REASONS[k][0] + "." for d, k in zip(shown, kinds, strict=True)
    ]
    if len(rows) == 1:
        title = (shown[0] or {}).get("title") or REASONS[kinds[0]][0]
        body = f"{lines[0]} {tail}"
    else:
        title = f"Vesper: {len(rows)} updates"
        body = "; ".join(lines) + f". {tail}"
    if channel == "phone":
        return ()  # W13: a push carries nothing at all; the page says it, once opened
    if channel == "telegram":  # T7: it writes its own words; a terminal's command is no use there
        facts = [json.loads(r.get("facts_json") or "{}") for r in rows]
        return (
            [
                {"id": r["id"], "kind": r["kind"], "generic": REASONS[r["kind"]][0] + ".",
                 "display": d or {}, "facts": f}
                for r, d, f in zip(rows, shown, facts, strict=True)
            ],
        )  # fmt: skip
    if channel == "toast":
        return (title, body)
    if channel == "voice":
        # Only what a source lets be said aloud: its own voice switch, as before W08.
        spoken = [
            (d or {}).get("spoken") or REASONS[k][0] + "."
            for d, k, r in zip(shown, kinds, rows, strict=True)
            if json.loads(r.get("facts_json") or "{}").get("voice")
        ]
        return (" ".join(spoken),) if spoken else None
    ids = [r["id"] for r in rows]
    if len(rows) == 1 and kinds[0] == "morning.ready" and shown[0] and shown[0].get("page"):
        return ({"type": "briefing", "text": shown[0]["page"]},)
    kind = "reminder" if kinds == ["reminder.due"] else "alert"
    return ({"type": kind, "title": title, "body": body, "notice_ids": ids},)


# ------------------------------------------------------------------ the process's hub
_SHARED: dict[str, Attention] = {}
_SHARED_LOCK = threading.RLock()


def for_writer(writer, *, toast=None, page=None, say=None, entry_point="schedule") -> Attention:
    from vesper.core import notify
    from vesper.memory import attention

    key = attention.store_key()
    return Attention(
        lambda: attention.AttentionStore(key=key),
        writer,
        toast=toast or notify.toast,
        page=page,
        say=say,
        entry_point=entry_point,
    )


def shared(writer, *, toast=None, page=None, say=None, entry_point="schedule") -> Attention:
    """The one running hub of this process (``vesper tray`` runs both its alarms and its trigger
    bus): every part adds its channels to it, so a notice never depends on which part's thread
    claimed it, and the hub stops when its last user stops it."""
    from vesper.memory import attention

    path = str(attention.default_path())
    with _SHARED_LOCK:
        hub = _SHARED.get(path)
        if hub is not None and not hub._stop.is_set():
            hub.add_channels(toast=toast, page=page, say=say)
            hub._users += 1
            return hub
        hub = for_writer(writer, toast=toast, page=page, say=say, entry_point=entry_point)
        with hub.open_store() as store:
            store.policy()  # a locked store or an invalid policy refuses here, visibly
        hub._shared_key = path
        _SHARED[path] = hub
        return hub.start()
