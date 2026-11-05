"""W08: real scratch queues, controlled clocks, no OS notifications or live stores."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from vesper.core.attention import Attention, Notice
from vesper.memory.attention import AttentionStore


class Writer:
    def __init__(self, durable=True):
        self.rows = []
        self.ok = durable

    def submit(self, record):
        self.rows.append(record)
        return True

    def durable(self, trace_id):
        return self.ok


@pytest.fixture
def setup(tmp_path):
    now = [datetime(2026, 11, 4, 12, tzinfo=ZoneInfo("UTC")).timestamp()]
    shown, pages, spoken = [], [], []
    writer = Writer()

    def factory():
        return AttentionStore(tmp_path / "attention.sqlite")

    hub = Attention(
        factory,
        writer,
        toast=lambda t, b: shown.append((t, b)),
        page=pages.append,
        say=spoken.append,
        clock=lambda: now[0],
        paused=lambda: False,
    )
    return hub, factory, now, shown, pages, spoken, writer


def event(now, key="one", kind="reminder.due", **kwargs):
    return Notice(key=key, kind=kind, observed=now, expires=now + 3600, **kwargs)


def test_repeated_signal_is_one_durable_notice_across_front_doors(setup):
    hub, factory, now, shown, _, _, writer = setup
    n = hub.offer(event(now[0]))
    other = Attention(
        factory,
        writer,
        toast=lambda t, b: shown.append((t, b)),
        clock=lambda: now[0],
        paused=lambda: False,
    )
    assert other.offer(event(now[0])) == n
    hub.flush()
    other.flush()
    assert len(shown) == 1
    with factory() as store:
        assert store.get(n)["state"] == "delivered"


def test_quiet_hours_cross_midnight_and_fresh_deferred_notice_is_delivered(setup):
    hub, factory, now, shown, *_ = setup
    with factory() as store:
        store.configure(quiet_start="22:00", quiet_end="08:00", zone="UTC")
    now[0] = datetime(2026, 11, 4, 23, tzinfo=ZoneInfo("UTC")).timestamp()
    n = hub.offer(Notice("quiet", "ci.finished", now[0], now[0] + 12 * 3600))
    assert hub.flush() == [] and shown == []
    now[0] += 9 * 3600
    assert hub.flush() == [n] and len(shown) == 1


def test_quiet_hours_use_named_zone_at_the_dst_boundary(setup):
    hub, factory, now, shown, *_ = setup
    with factory() as store:
        store.configure(quiet_start="01:00", quiet_end="03:00", zone="America/New_York")
    for hour in (5, 6):  # both instances of 01:30 on the fall-back day
        now[0] = datetime(2026, 11, 1, hour, 30, tzinfo=ZoneInfo("UTC")).timestamp()
        hub.offer(event(now[0], key=str(hour)))
        assert hub.flush() == []
    assert shown == []


def test_urgency_bypasses_focus_only_after_explicit_owner_rule(setup):
    hub, factory, now, shown, *_ = setup
    with factory() as store:
        store.configure(focus_until=now[0] + 600)
    n = hub.offer(event(now[0], kind="training.nan"))
    assert hub.flush() == []
    with factory() as store:
        store.configure(urgent=["training.nan"])
    assert hub.flush() == [n] and len(shown) == 1


def test_pause_blocks_even_owner_approved_urgency(setup):
    hub, factory, now, shown, *_ = setup
    hub.paused = lambda: True
    with factory() as store:
        store.configure(urgent=["training.nan"])
    hub.offer(event(now[0], kind="training.nan"))
    assert hub.flush() == [] and not shown


def test_pause_arriving_after_trace_intent_stops_delivery(setup):
    hub, factory, now, shown, *_ = setup
    n = hub.offer(event(now[0]))

    def durable(trace_id):
        if hub.writer.rows[-1].decision_detail["attention"]["operation"] == "delivery_intent":
            hub.paused = lambda: True
        return True

    hub.writer.durable = durable
    assert hub.flush() == [] and not shown
    with factory() as store:
        assert store.get(n)["state"] == "pending"


def test_latest_useful_feedback_clears_an_older_frequency_complaint(setup):
    hub, factory, now, shown, *_ = setup
    first = hub.offer(event(now[0]))
    hub.flush()
    with factory() as store:
        store.feedback(first, "too_frequent", now[0])
    now[0] += 60
    second = hub.offer(event(now[0], key="second"))
    with factory() as store:
        store.feedback(second, "useful", now[0])
    assert hub.flush() == [second] and len(shown) == 2


def test_shared_rate_cap_covers_all_sources_and_keeps_deferred_items(setup):
    hub, factory, now, shown, *_ = setup
    with factory() as store:
        store.configure(max_hour=1)
    first = hub.offer(event(now[0], kind="reminder.due"))
    assert hub.flush() == [first]
    second = hub.offer(event(now[0], key="two", kind="ci.finished"))
    assert hub.flush() == []
    with factory() as store:
        assert store.get(second)["state"] == "pending"
    assert len(shown) == 1


def test_stale_notice_is_expired_not_announced(setup):
    hub, factory, now, shown, *_ = setup
    n = hub.offer(event(now[0]))
    now[0] += 3601
    assert hub.flush() == [] and shown == []
    with factory() as store:
        assert store.get(n)["state"] == "expired"


def test_snooze_defers_and_owner_can_snooze_a_delivered_notice(setup):
    hub, factory, now, shown, *_ = setup
    n = hub.offer(event(now[0]))
    hub.flush()
    with factory() as store:
        store.snooze(n, until=now[0] + 600, now=now[0])
    assert hub.flush() == []
    now[0] += 601
    assert hub.flush() == [n] and len(shown) == 2


def test_digest_batches_notices_and_feedback_defers_that_source(setup):
    hub, factory, now, shown, *_ = setup
    with factory() as store:
        store.configure(mode="digest", digest_minutes=10)
    one = hub.offer(event(now[0]))
    two = hub.offer(event(now[0], key="two", kind="ci.finished"))
    assert hub.flush() == []
    now[0] += 601
    assert set(hub.flush()) == {one, two} and len(shown) == 1
    with factory() as store:
        store.configure(mode="immediate")
        store.feedback(one, "too_frequent", now[0])
    hub.offer(event(now[0], key="three"))
    assert hub.flush() == []  # negative feedback causes a bounded digest, never execution


def test_no_source_text_reaches_a_private_channel_a_trace_or_a_settled_queue_row(setup):
    """Words a source shows are kept only while pending, never traced; a private channel (the
    lock screen, a shared room) shows the generic notice (presentation: the next file's tests)."""
    hub, factory, now, shown, pages, spoken, writer = setup
    with factory() as store:
        store.configure(channels=["toast", "page", "voice"], private=["toast", "page", "voice"])
    hub.legacy("reminder", "PRIVATE PERSON", "PRIVATE medical appointment words", voice=True)
    traced = str([(r.params_json, r.decision_detail, r.raw_text) for r in writer.rows])
    assert "PRIVATE" not in traced
    hub.flush()
    rendered = str(shown) + str(pages) + str(spoken) + str([r.decision_detail for r in writer.rows])
    assert "PRIVATE" not in rendered and "medical" not in rendered
    assert "Why now" in rendered and "Next" in rendered and "observed" in rendered
    with factory() as store:
        assert "PRIVATE" not in str(store.listing())


def test_no_output_without_durable_trace(setup):
    hub, _, now, shown, *_ = setup
    hub.writer.ok = False
    assert hub.offer(event(now[0])) is None
    assert hub.flush() == [] and shown == []


def test_restarted_process_drains_persisted_work_and_racing_workers_claim_once(setup):
    from concurrent.futures import ThreadPoolExecutor

    hub, factory, now, shown, _, _, writer = setup
    hub.offer(event(now[0]))
    other = Attention(
        factory,
        writer,
        toast=lambda t, b: shown.append((t, b)),
        clock=lambda: now[0],
        paused=lambda: False,
    )
    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda h: h.flush(), (hub, other)))
    assert sum(map(len, results)) == 1 and len(shown) == 1


def test_encrypted_queue_round_trip_and_wrong_key_refuses(tmp_path):
    from vesper.memory import sqlite as db

    path = tmp_path / "encrypted.sqlite"
    with AttentionStore(path, key="12" * 32) as store:
        store.configure(quiet_start="22:00", quiet_end="07:00")
    assert db.is_encrypted(path)
    with AttentionStore(path, key="12" * 32) as store:
        assert store.policy()["quiet_start"] == "22:00"
    with pytest.raises(db.StoreLockedError):
        AttentionStore(path, key="34" * 32)


def test_invalid_event_facts_cannot_smuggle_words_into_notices(setup):
    hub, _, now, shown, *_ = setup
    with pytest.raises(ValueError):
        hub.offer(event(now[0], facts={"subject": "private words"}))
    assert shown == []


def test_failed_or_uncertain_delivery_is_not_automatically_repeated(setup):
    hub, factory, now, shown, *_ = setup
    with factory() as store:
        store.configure(channels=["toast"])

    def uncertain(title, body):
        shown.append(body)
        raise TimeoutError("possibly displayed")

    hub.toast = uncertain
    n = hub.offer(event(now[0]))
    assert hub.flush() == []  # an attempted but unacknowledged output is not successful
    hub.flush()
    assert len(shown) == 1
    with factory() as store:
        assert store.get(n)["state"] == "failed"


def test_snoozing_does_not_erase_the_shared_delivery_budget(setup):
    hub, factory, now, shown, *_ = setup
    with factory() as store:
        store.configure(max_hour=2)
    n = hub.offer(event(now[0]))
    hub.flush()
    with factory() as store:
        store.snooze(n, until=now[0] + 1, now=now[0])
    now[0] += 2
    assert hub.flush() == [n]
    with factory() as store:
        store.snooze(n, until=now[0] + 1, now=now[0])
    now[0] += 2
    assert hub.flush() == [] and len(shown) == 2


def test_meeting_context_must_be_fresh_and_does_not_authorize_an_action(setup):
    hub, factory, now, shown, *_ = setup
    with factory() as store:
        store.configure(busy_until=now[0] + 1800, context_until=now[0] + 300)
    hub.offer(event(now[0]))
    assert hub.flush() == []
    now[0] += 301
    hub.flush()
    assert len(shown) == 1


@pytest.mark.parametrize(
    "settings",
    [
        {"max_hour": 0},
        {"quiet_start": "25:00"},
        {"zone": "not/a/zone"},
        {"urgent": ["anything"]},
        {"channels": ["email"]},
        {"mode": "auto"},
    ],
)
def test_invalid_policy_is_rejected_atomically(setup, settings):
    _, factory, *_ = setup
    with factory() as store:
        before = store.policy()
        with pytest.raises(ValueError):
            store.configure(**settings)
        assert store.policy() == before
