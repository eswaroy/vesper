"""Owner-selected W08 detections. Read-only remote evidence, local dataset fingerprints."""

import hashlib
import json
import stat
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

from vesper.core.attention import Notice
from vesper.memory import sqlite as db

SOURCES = ("meetings", "replies", "datasets", "truth", "pagewatch", "github")
MAX_BYTES = 50 * 1024 * 1024


def _digest(path: Path) -> str:
    if not path.is_absolute() or any(
        p.is_symlink() or p.is_junction() for p in (path, *path.parents)
    ):
        raise ValueError("select an absolute regular local file without links or junctions")
    before = path.stat()
    if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_BYTES:
        raise ValueError("dataset must be a regular file of at most 50 MiB")
    if getattr(before, "st_file_attributes", 0) & (0x400 | 0x1000 | 0x40000):
        raise ValueError("dataset placeholders and reparse points are refused")
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            total += len(chunk)
            if total > MAX_BYTES:
                raise ValueError("dataset grew beyond its allowed size")
            digest.update(chunk)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns, before.st_ino) != (
        after.st_size,
        after.st_mtime_ns,
        after.st_ino,
    ):
        raise ValueError("dataset changed while it was read; try after its writer finishes")
    return digest.hexdigest()


def watch_dataset(store, path: Path, experiment_id: int, *, source_trace_id=None) -> int:
    from vesper.memory.kaggleruns import RunStore, default_path, store_key

    if not default_path().is_file():
        raise ValueError("select the id of an experiment Vesper started")
    with RunStore(key=store_key()) as runs:
        experiment = runs.get(experiment_id)
        if experiment is None:
            raise ValueError("selected experiment is not recorded here")
    fingerprint = _digest(path)
    with db.transaction(store.conn):
        if len(store.watches()) >= 20:
            raise ValueError("at most 20 selected dataset watches")
        existing = store.conn.execute(
            "SELECT id FROM attention_watches WHERE path=? AND experiment_id=?",
            (str(path), experiment_id),
        ).fetchone()
        if existing:
            return existing[0]  # never silently move the baseline after changed data
        row = store.conn.execute(
            "INSERT INTO attention_watches(path,experiment_id,baseline,"
            "source_trace_id,experiment_trace_id) "
            "VALUES(?,?,?,?,?)",
            (str(path), experiment_id, fingerprint, source_trace_id, experiment.trace_id),
        )
        return int(row.lastrowid)


def _calendar(now):
    from vesper.capabilities.tools.gcalfree import API, _session

    first = datetime.fromtimestamp(now).astimezone()
    query = urlencode(
        {
            "singleEvents": "true",
            "maxResults": "250",
            "orderBy": "startTime",
            "timeMin": (first - timedelta(hours=12)).isoformat(),
            "timeMax": (first + timedelta(hours=3)).isoformat(),
        }
    )
    session = _session()
    try:
        result = session.call("GET", f"{API}/calendars/primary/events?{query}")
        if result.get("nextPageToken"):
            raise ValueError("calendar window is incomplete; no preparation context inferred")
        return result.get("items") or []
    finally:
        if hasattr(session, "close"):
            session.close()


def _instant(value):
    from vesper.capabilities.tools.gcalfree import _local

    return _local(value).timestamp()


def _meeting_scan(hub, now, fetch):
    from vesper.capabilities.tools.gcalfree import is_busy
    from vesper.cli.commitments import open_commitments

    events = fetch(now)
    busy_until, count = 0.0, 0
    active = []
    commitments = open_commitments()
    with commitments if commitments is not None else _empty() as store:
        due = [c.due_at for c in store.all() if c.due_at is not None] if store else []
    for event in events[:250]:
        if not is_busy(event):
            continue
        first, last = _instant(event["start"]), _instant(event["end"])
        if first <= now < last:
            busy_until = max(busy_until, last)
        if (
            not event.get("id")
            or not event["start"].get("dateTime")
            or event.get("eventType", "default") != "default"
        ):
            continue
        identity = f"meeting:{event['id']}:{first}"
        active.append(hashlib.sha256(identity.encode()).hexdigest())
        if now < first <= now + 1800:
            from vesper.capabilities.tools.gcalfree import said_title

            due_count = sum(now <= t <= last for t in due)
            named = said_title(str(event.get("summary") or "(no title)"))
            said = f"{named[0].upper()}{named[1:]} starts at {datetime.fromtimestamp(first):%H:%M}"
            if due_count:
                said += f"; {due_count} open commitment{'s' if due_count != 1 else ''} due before"
                said += " it ends"
            number = hub.offer(
                Notice(
                    identity,
                    "meeting.prepare",
                    now,
                    first,
                    facts={"starts_at": first, "ends_at": last, "due_count": due_count},
                    display={"title": "Meeting soon", "body": said + "."},
                )
            )
            count += number is not None
    with hub.open_store() as store:
        store.configure(busy_until=busy_until, context_until=now + 300)
        for row in store.listing():
            if (
                row["kind"] == "meeting.prepare"
                and row["state"] == "pending"
                and row["key_hash"] not in active
            ):
                store.conn.execute(
                    "UPDATE attention_notices SET state='cancelled' WHERE id=?", (row["id"],)
                )
    return count


def _empty():
    from contextlib import nullcontext

    return nullcontext(None)


def _reply_scan(hub, now, check):
    from vesper.capabilities.tools import gmail

    with gmail.open_drafts() as store:
        waiting = [
            dict(r)
            for r in store.conn.execute(
                "SELECT * FROM mail_waits WHERE state='waiting' ORDER BY draft_id LIMIT 20"
            )
        ]
    count = 0
    for watch in waiting:
        try:
            result = check(watch["draft_id"])
            if result.get("state") != "reply_found" or not result.get("reply_ids"):
                continue
            key = f"reply:{watch['draft_id']}:{watch['thread_id']}:" + ",".join(
                sorted(result["reply_ids"])
            )
            number = hub.offer(
                Notice(
                    key,
                    "reply.arrived",
                    now,
                    now + 12 * 3600,
                    watch["source_trace_id"],
                    {"draft_number": watch["draft_id"], "reply_count": len(result["reply_ids"])},
                    display={
                        "title": "Reply arrived",
                        "body": f"A reply arrived in the thread of draft {watch['draft_id']}.",
                    },
                )
            )
            count += number is not None
        except Exception as error:  # noqa: BLE001 - one unavailable thread never stops other watches
            hub.record("source_error", {"source": "replies", "error": type(error).__name__})
    return count


def _dataset_scan(hub, now):
    count = 0
    with hub.open_store() as store:
        watches = store.watches()
    for watch in watches:
        try:
            path = Path(watch["path"])
            info = path.stat()
            signature = f"{info.st_ino}:{info.st_size}:{info.st_mtime_ns}"
            if signature != watch["signature"]:
                with hub.open_store() as store:
                    store.conn.execute(
                        "UPDATE attention_watches SET signature=?,stable_since=? WHERE id=?",
                        (signature, now, watch["id"]),
                    )
                continue
            if now - watch["stable_since"] < 3:
                continue
            current = _digest(path)
            if current == watch["baseline"]:
                _settle_dataset(hub, watch["id"])  # restored: an earlier warning is no longer true
                continue
            if current != watch["baseline"]:
                number = hub.offer(
                    Notice(
                        f"dataset:{watch['id']}:{current}",
                        "dataset.changed",
                        now,
                        now + 24 * 3600,
                        watch["source_trace_id"],
                        {
                            "watch_id": watch["id"],
                            "experiment_id": watch["experiment_id"],
                            "baseline_hash": watch["baseline"],
                            "current_hash": current,
                            "observed_signature_at": watch["stable_since"],
                        },
                        display={
                            "title": "Dataset changed",
                            "body": f"Dataset watch {watch['id']} no longer matches the baseline "
                            f"of experiment {watch['experiment_id']}: review that experiment's "
                            "context.",
                        },
                    )
                )
                count += number is not None
        except (OSError, ValueError) as error:
            hub.record("source_error", {"source": "datasets", "error": type(error).__name__})
    return count


def _settle_dataset(hub, watch_id) -> None:
    with hub.open_store() as store:
        store.conn.execute(
            "UPDATE attention_notices SET state='cancelled',reason='no_longer_true',"
            "display_json=NULL WHERE kind='dataset.changed' AND state='pending' AND "
            "json_extract(facts_json,'$.watch_id')=?",
            (watch_id,),
        )


def scan(source, hub, *, calendar_fetch=None, reply_check=None) -> dict:
    if source not in SOURCES:
        raise ValueError("unknown attention source")
    now = hub.clock()
    if hub.paused() or not hub.record("source_poll", {"source": source}):
        return {"notices": 0, "paused": True}
    with hub.open_store() as store, db.transaction(store.conn):
        if store.policy()["paused"]:
            return {"notices": 0, "paused": True}
        row = store.conn.execute(
            "SELECT attempted FROM attention_polls WHERE source=?", (source,)
        ).fetchone()
        if row and now - row[0] < 300:
            return {"notices": 0, "rate_limited": True}
        store.conn.execute(
            "INSERT INTO attention_polls VALUES(?,?) ON CONFLICT(source) "
            "DO UPDATE SET attempted=excluded.attempted",
            (source, now),
        )
    if source == "meetings":
        count = _meeting_scan(hub, now, calendar_fetch or _calendar)
    elif source == "replies":
        from vesper.capabilities.tools.communications import check_wait

        count = _reply_scan(hub, now, reply_check or check_wait)
    elif source == "truth":
        count = _truth_scan(hub, now)
    elif source == "pagewatch":
        count = _pagewatch_scan(hub, now)
    elif source == "github":
        count = _github_scan(hub, now)
    else:
        count = _dataset_scan(hub, now)
    return {"notices": count}


def _pagewatch_scan(hub, now, check=None, due=None) -> int:
    """Watched pages (2026-11-21, documents/browser-extension.md): each due one read again
    (web.get, public addresses only); a change or a price below the amount is said once, with the
    site and the price only, never the page's words."""
    from vesper.capabilities.tools import pagewatch as tool
    from vesper.core.attention import Notice
    from vesper.memory import pagewatch

    if due is None:
        store = pagewatch.open_if_any(key=pagewatch.store_key())
        if store is None:
            return 0
        with store:
            due = store.due(now=now)
    count = 0
    for watch in due[:10]:  # at most ten pages a round: the rest wait for the next
        found = (check or tool.check)(watch, now=now)
        if not found:
            continue
        if found["kind"] == "below":
            title = "A price you watch dropped"
            body = (f"The price on {found['host']} is now {found['price']}, below your "
                    f"{found['threshold']}.")  # fmt: skip
        else:
            title = "A page you watch changed"
            body = f"{found['host']} changed ({found['lines']} lines). Open it to see."
        key = f"pagewatch:{watch.id}:{int(now)}"
        notice = Notice(key, "page.changed", now, now + 86400, None,
                        {"watch_id": watch.id},
                        display={"title": title, "body": body, "spoken": title + "."})  # fmt: skip
        count += hub.offer(notice) is not None
    return count


def _github_scan(hub, now, found=None) -> int:
    """GitHub (2026-11-27, documents/github-expert.md): a review asked of the owner, and on their
    own newest pull requests an approval, changes asked, or failed checks; each said once (its
    key), with the repository and number only, never a title."""
    from vesper.capabilities.errors import CapabilityError, PreconditionError
    from vesper.core.attention import Notice

    if found is None:
        from vesper.capabilities.tools import ghread

        try:
            found = ghread.notices(now)
        except (PreconditionError, CapabilityError):
            return 0  # offline, signed out or refused: the next round tries again
    count = 0
    for item in found:
        notice = Notice(item["key"], item["kind"], now, now + 3 * 86400, None, {},
                        display={"title": item["title"], "body": item["body"],
                                 "spoken": item["title"] + "."})  # fmt: skip
        count += hub.offer(notice) is not None
    return count


def _truth_scan(hub, now, check=None) -> int:
    """S8: an answer whose cited passage changed, as a notice that says no word of the file."""
    from vesper.core import truth

    count = 0
    for finding in (check or truth.check_now)():
        count += hub.offer(truth.notice(finding, now=now)) is not None
    return count


def still_relevant(row, attention_store) -> bool:
    facts = json.loads(row.get("facts_json") or "{}")
    if row["kind"] == "reply.arrived" and "draft_number" in facts:
        from vesper.capabilities.tools import gmail

        with gmail.open_drafts() as store:
            watch = store.waiting(facts["draft_number"])
        return bool(watch and watch["state"] == "waiting")
    if row["kind"] == "dataset.changed" and "watch_id" in facts:
        # The file must still be as it was when the change was seen: changed again (or put
        # back) since, the next stable scan decides, never this older notice.
        watch = next((w for w in attention_store.watches() if w["id"] == facts["watch_id"]), None)
        return watch is not None and watch["stable_since"] == facts.get(
            "observed_signature_at", watch["stable_since"]
        )
    if row["kind"] == "answer.stale":
        # the passage may have been put back, or the answer forgotten or rated bad since
        from vesper.core import truth

        return any(f.trace_id == row.get("source_trace_id") for f in truth.check_now())
    if row["kind"] == "reminder.due" and "reminder_id" in facts:
        return _reminder_still_due(int(facts["reminder_id"]))
    if row["kind"] == "commitment.risk" and "commitment_id" in facts:
        return _commitment_still_open(int(facts["commitment_id"]))
    return True


def _reminder_still_due(number: int) -> bool:
    """Open and still claimed as said: done, cancelled, deleted or snoozed (which clears the
    claim and moves the time) means the notice is no longer true."""
    from vesper.memory import reminders

    store = reminders.open_if_any(key=reminders.store_key())
    if store is None:
        return False
    with store:
        found = store.get(number)
    return found is not None and found.status == "open" and found.alerted_at is not None


def _commitment_still_open(number: int) -> bool:
    from vesper.memory import commitments

    store = commitments.open_if_any(key=commitments.store_key())
    if store is None:
        return False
    with store:
        found = store.get(number)
    return found is not None and found.is_open
