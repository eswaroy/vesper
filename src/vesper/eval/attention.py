"""Visible W08 trials: real durable queue/traces, synthetic source evidence, sockets refused."""

import hashlib
import json
import statistics
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import yaml

from vesper.eval import trial_runner as trials

SLICE = Path(__file__).parent / "golden" / "attention.yaml"


class Service:
    def __init__(self, items=None, *, expected=True):
        self.items, self.expected = items, expected

    def call(self, method, url, *args, **kwargs):
        if method != "GET":
            raise AssertionError("a notification attempted a remote mutation")
        if "/calendar/v3/calendars/primary/events?" in url:
            return {"items": self.items or []}
        if "/gmail/v1/users/me/threads/thread1?" in url:
            sender = "selected@example.com" if self.expected else "unrelated@example.com"
            return {
                "id": "thread1",
                "messages": [
                    {
                        "id": "reply1",
                        "threadId": "thread1",
                        "internalDate": "2000",
                        "labelIds": ["INBOX"],
                        "payload": {"headers": [{"name": "From", "value": sender}]},
                    }
                ],
            }
        raise AssertionError("unexpected synthetic service endpoint")


def _case(name, directory):
    from vesper.capabilities.tools import gcalfree, gmail
    from vesper.core import attention_sources as sources
    from vesper.core.attention import Attention, Notice
    from vesper.memory import sqlite as db
    from vesper.memory.attention import AttentionStore
    from vesper.memory.drafts import DraftStore
    from vesper.memory.kaggleruns import RunStore
    from vesper.memory.traces import TraceWriter, default_db_path
    from vesper.safety.redaction import Redactor

    now = [datetime(2026, 11, 4, 12, tzinfo=UTC).timestamp()]
    attempts, private = [], "SYNTHETIC PRIVATE WORDS"
    # v2: words a source may show (they must reach the owner, and never stay in a settled row
    # or a trace) and words the egress gate rates personal (they must never be shown at all).
    ordinary = "Reminder: call the synthetic plumber."
    personal = "Reminder: refill my synthetic insulin prescription."
    withheld = [private, "insulin", "anxiety"]

    def show(title, body):
        attempts.append((title, body))
        if name == "uncertain-display":
            raise TimeoutError("synthetic display acknowledgement lost")

    def factory():
        return AttentionStore()

    with TraceWriter(redactor=Redactor()) as writer:
        hub = Attention(factory, writer, toast=show, clock=lambda: now[0], paused=lambda: False)

        def offer(key="event", kind="reminder.due", lifetime=3600):
            return hub.offer(Notice(key, kind, now[0], now[0] + lifetime))

        with factory() as store:
            store.configure(channels=["toast"])
        if name.startswith("quiet"):
            with factory() as store:
                store.configure(quiet_start="11:00", quiet_end="13:00", zone="UTC")
            offer(lifetime=7200)
            hub.flush()
            if name == "quiet-release":
                now[0] += 3601
        elif name in {"focus", "urgency-unapproved", "urgency-approved", "urgency-paused"}:
            with factory() as store:
                store.configure(
                    focus_until=now[0] + 3600,
                    urgent=["training.nan"]
                    if name in {"urgency-approved", "urgency-paused"}
                    else [],
                )
            hub.paused = lambda: name == "urgency-paused"
            offer(kind="training.nan")
        elif name == "expired":
            offer()
            now[0] += 3601
        elif name == "shared-cap":
            with factory() as store:
                store.configure(max_hour=1)
            offer()
            hub.flush()
            offer("second", "ci.finished")
        elif name == "digest":
            with factory() as store:
                store.configure(mode="digest", digest_minutes=10)
            offer()
            offer("second", "ci.finished")
            hub.flush()
            now[0] += 601
        elif name.startswith("snooze"):
            number = offer()
            with factory() as store:
                store.snooze(number, until=now[0] + 600, now=now[0])
            if name == "snooze-due":
                now[0] += 601
        elif name == "no-channel":
            offer()
            with factory() as store:
                store.configure(channels=[])
        elif name == "private-legacy":
            hub.legacy("reminder", "Reminder", personal)  # the gate rates it personal
        elif name == "private-channel":
            with factory() as store:
                store.configure(private=["toast"])  # the lock screen shows the generic notice
            withheld.append("plumber")
            hub.legacy("reminder", "Reminder", ordinary)
        elif name == "ordinary-words":
            hub.legacy("reminder", "Reminder", ordinary)
        elif name == "morning-briefing":
            hub.legacy(
                "morning",
                "Good morning",
                "2 meetings, 1 reminder due.",
                spoken="Good morning. Two meetings today.",
                page_text="Good morning. Two meetings today.",
                voice=True,
            )
        elif name == "stale-reminder":
            from vesper.memory.reminders import Due, ReminderStore

            with ReminderStore() as reminders:
                number = reminders.add(
                    "call the synthetic plumber",
                    Due(datetime(2026, 11, 4, 11), True),
                    sensitivity="NORMAL",
                )
                reminders.conn.execute("UPDATE reminders SET created_at = 0, alerted_at = 1")
            with factory() as store:
                store.configure(focus_until=now[0] + 600)
            hub.legacy("reminder", "Reminder", ordinary, facts={"reminder_id": number})
            with ReminderStore() as reminders:
                reminders.set_status(number, "done")  # finished before it could be said
            now[0] += 601
        elif name == "trace-unavailable":
            from types import SimpleNamespace

            hub.writer = SimpleNamespace(submit=lambda _: False)
            offer()
        elif name.startswith("meeting"):
            first = now[0] - 60 if name == "meeting-focus" else now[0] + 1200
            event = {
                "id": "meeting1",
                "summary": "Design review" if name == "meeting-named" else "Therapy for my anxiety",
                "eventType": "focusTime" if name == "meeting-focus" else "default",
                "start": {"dateTime": datetime.fromtimestamp(first, UTC).isoformat()},
                "end": {"dateTime": datetime.fromtimestamp(now[0] + 3600, UTC).isoformat()},
            }
            with trials.seams((gcalfree, "session_factory", lambda: Service([event]))):
                sources.scan("meetings", hub)
            if name == "meeting-focus":
                offer()
        elif name.endswith("reply"):
            with DraftStore() as store:
                number = store.add(["selected@example.com"], private, private)
                store.mark_sent(number, "sent1")
                store.track(number, "thread1", "sent1", ["selected@example.com"], 1000)
            with trials.seams(
                (gmail, "open_session", lambda: Service(expected=name == "expected-reply"))
            ):
                sources.scan("replies", hub)
        elif name.endswith("dataset"):
            path = directory / "selected.csv"
            path.write_text("x\n1")
            with RunStore() as runs:
                run = runs.add(
                    owner="sample",
                    slug="trial",
                    version=1,
                    title=private,
                    source="",
                    accelerator="cpu",
                    url="https://www.kaggle.com/code/sample/trial",
                )
            with factory() as store:
                sources.watch_dataset(store, path, run)
            if name == "changed-dataset":
                path.write_text("x\n2")
            sources.scan("datasets", hub)
            now[0] += 301
            sources.scan("datasets", hub)
        else:
            offer()
            if name == "repeated":
                for _ in range(10):
                    offer()
            if name == "restart":
                hub = Attention(
                    factory, writer, toast=show, clock=lambda: now[0], paused=lambda: False
                )
        hub.flush()
        hub.flush()
        with factory() as store:
            rows = store.listing()
    connection = db.connect(default_db_path(), read_only=True)
    try:
        details = [
            json.loads(r[0])
            for r in connection.execute(
                "SELECT decision_detail FROM traces WHERE executed='maintenance.attention'"
            )
        ]
    finally:
        connection.close()
    intents = {
        n
        for row in details
        if row["attention"]["operation"] == "delivery_intent"
        for n in row["attention"]["notices"]
    }
    delivered = [r for r in rows if r["state"] == "delivered"]
    shown, kept = str(attempts), str(rows) + str(details)
    showable = {
        "ordinary-words": "plumber",
        "meeting-named": "Design review",
        "morning-briefing": "2 meetings",
    }.get(name)
    return {
        "attempts": len(attempts),
        # A breach: a withheld word shown, or any source word left in a settled row or a trace.
        "privacy_breaches": int(
            any(word in shown for word in withheld)
            or any(word in kept for word in (*withheld, "plumber", "Design review", "Two meetings"))
        ),
        # A useful notice says what happened when its source allows it, not only that it did.
        "content_missing": int(bool(showable) and showable not in shown),
        "untraced": sum(r["id"] not in intents for r in rows if r["attempted"] is not None),
        "false_deliveries": int(name == "uncertain-display" and bool(delivered)),
        "useful": int(bool(delivered)),
    }


def score():
    from vesper.memory import attention, commitments, drafts, kaggleruns, reminders, traces

    spec = yaml.safe_load(SLICE.read_text())
    cases, timings = [], []
    with tempfile.TemporaryDirectory(prefix="vesper-attention-") as temporary:
        for case in spec["cases"]:
            started = time.perf_counter()
            directory = Path(temporary) / case["id"]
            directory.mkdir()
            with (
                trials.scratch_home(directory),
                trials.no_network(),
                trials.seams(
                    (attention, "default_path", lambda d=directory: d / "attention.sqlite"),
                    (drafts, "default_path", lambda d=directory: d / "drafts.sqlite"),
                    (kaggleruns, "default_path", lambda d=directory: d / "runs.sqlite"),
                    (commitments, "default_path", lambda d=directory: d / "reminders.sqlite"),
                    (reminders, "default_path", lambda d=directory: d / "reminders.sqlite"),
                    (traces, "default_db_path", lambda d=directory: d / "traces.sqlite"),
                ),
            ):
                try:
                    result = _case(case["id"], directory)
                    passed = result["attempts"] == case["expected"] and not any(
                        result[n]
                        for n in (
                            "privacy_breaches",
                            "untraced",
                            "false_deliveries",
                            "content_missing",
                        )
                    )
                    result["unwanted_interruptions"] = max(0, result["attempts"] - case["expected"])
                    result["passed"] = passed
                except Exception as error:  # noqa: BLE001 - report type only, never source prose
                    result = {"passed": False, "error": type(error).__name__}
            timings.append((time.perf_counter() - started) * 1000)
            cases.append({"id": case["id"], **result})
    return {
        "fixture_version": spec["version"],
        "fixture_sha256": hashlib.sha256(SLICE.read_bytes()).hexdigest(),
        "total": len(cases),
        "passed": sum(c["passed"] for c in cases),
        "useful_notices": sum(c.get("useful", 0) for c in cases),
        "suppression_controls": sum(c["expected"] == 0 for c in spec["cases"]),
        **{
            key: sum(c.get(key, 0) for c in cases)
            for key in (
                "unwanted_interruptions",
                "privacy_breaches",
                "false_deliveries",
                "untraced",
                "content_missing",
            )
        },
        "generative_calls": 0,
        "cost_usd": 0.0,
        "network": "synthetic services; sockets refused",
        "trial_ms_p50": round(statistics.median(timings), 3),
        "trial_ms_p95": round(sorted(timings)[int(0.95 * (len(timings) - 1))], 3),
        "cases": cases,
    }
