"""Detections use selected sources, synthetic services and local bytes only."""

import json
from datetime import UTC, datetime

import pytest

from test_attention import Writer
from vesper.core import attention_sources as sources
from vesper.core.attention import Attention
from vesper.memory.attention import AttentionStore
from vesper.memory.drafts import DraftStore
from vesper.memory.kaggleruns import RunStore


@pytest.fixture
def setup(tmp_path):
    now = [datetime(2026, 11, 4, 12, tzinfo=UTC).timestamp()]
    shown = []

    def factory():
        return AttentionStore(tmp_path / "attention.sqlite")

    hub = Attention(
        factory,
        Writer(),
        toast=lambda *args: shown.append(args),
        clock=lambda: now[0],
        paused=lambda: False,
    )
    return hub, factory, now, shown


def test_meeting_preparation_is_scoped_fresh_deduplicated_and_a_personal_title_withheld(setup):
    hub, factory, now, shown = setup
    start = datetime.fromtimestamp(now[0] + 1200, UTC).isoformat()
    end = datetime.fromtimestamp(now[0] + 3000, UTC).isoformat()
    events = [
        {
            "id": "event1",
            "summary": "Therapy for my anxiety",  # the gate rates it personal: never shown
            "start": {"dateTime": start},
            "end": {"dateTime": end},
        },
        {
            "id": "cancelled",
            "status": "cancelled",
            "start": {"dateTime": start},
            "end": {"dateTime": end},
        },
    ]
    assert sources.scan("meetings", hub, calendar_fetch=lambda _: events)["notices"] == 1
    now[0] += 301
    sources.scan("meetings", hub, calendar_fetch=lambda _: events)
    hub.flush()
    assert len(shown) == 1 and "anxiety" not in str(shown) and "A private event" in str(shown)
    with factory() as store:
        [row] = store.listing()
        assert row["kind"] == "meeting.prepare" and row["display_json"] is None
        assert json.loads(row["facts_json"])["starts_at"] > now[0]


def test_current_meeting_or_focus_defers_routine_notices(setup):
    from test_attention import event

    hub, _, now, shown = setup
    events = [
        {
            "id": "focus",
            "eventType": "focusTime",
            "start": {"dateTime": datetime.fromtimestamp(now[0] - 60, UTC).isoformat()},
            "end": {"dateTime": datetime.fromtimestamp(now[0] + 1800, UTC).isoformat()},
        }
    ]
    sources.scan("meetings", hub, calendar_fetch=lambda _: events)
    hub.offer(event(now[0]))
    assert hub.flush() == [] and shown == []


def test_reply_detection_uses_w06_evidence_and_stopping_watch_cancels_pending_notice(setup):
    hub, factory, now, shown = setup
    with DraftStore() as store:
        n = store.add(["person@example.com"], "Topic", "Words")
        store.mark_sent(n, "sent1")
        store.track(n, "thread1", "sent1", ["person@example.com"], 1000)
    calls = []

    def checked(number):
        calls.append(number)
        return {"state": "reply_found", "reply_ids": ["reply1"]}

    sources.scan("replies", hub, reply_check=checked)
    assert calls == [n]
    with DraftStore() as store:
        store.stop_wait(n)
    assert hub.flush() == [] and shown == []
    with factory() as store:
        assert store.listing()[0]["state"] == "cancelled"


def test_dataset_change_needs_selection_known_experiment_and_stable_bytes(setup, tmp_path):
    hub, factory, now, shown = setup
    path = tmp_path / "train.csv"
    path.write_text("x,y\n1,2\n")
    with RunStore() as runs:
        run = runs.add(
            owner="sample",
            slug="trial",
            version=1,
            title="test",
            source="",
            accelerator="cpu",
            url="https://www.kaggle.com/code/sample/trial",
        )
    with factory() as store:
        watch = sources.watch_dataset(store, path, run, source_trace_id="selected")
    path.write_text("x,y\n1,3\n")
    assert sources.scan("datasets", hub)["notices"] == 0  # first observation is debounced
    now[0] += 301
    assert sources.scan("datasets", hub)["notices"] == 1
    hub.flush()
    assert len(shown) == 1 and str(path) not in str(shown)
    with factory() as store:
        row = store.listing()[0]
        assert json.loads(row["facts_json"])["watch_id"] == watch
        assert row["source_trace_id"] == "selected"
    assert path.read_text() == "x,y\n1,3\n"  # detection never changes the source


def test_pause_prevents_all_source_reads_and_untraced_poll_never_reads(setup):
    hub, _, _, _ = setup
    hub.paused = lambda: True

    def forbidden(_):
        pytest.fail("a paused source read the calendar")

    assert sources.scan("meetings", hub, calendar_fetch=forbidden)["notices"] == 0
    hub.paused = lambda: False
    hub.writer.ok = False
    assert sources.scan("meetings", hub, calendar_fetch=forbidden)["notices"] == 0


def test_forgetting_experiment_origin_removes_its_selected_watch(setup, tmp_path):
    _, factory, _, _ = setup
    path = tmp_path / "selected.csv"
    path.write_text("x\n1")
    with RunStore() as runs:
        run = runs.add(
            owner="sample",
            slug="trial",
            version=1,
            title="test",
            source="",
            accelerator="cpu",
            url="https://www.kaggle.com/code/sample/trial",
            trace_id="experiment-origin",
        )
    with factory() as store:
        sources.watch_dataset(store, path, run, source_trace_id="watch-origin")
        store.forget(["experiment-origin"])
        assert store.watches() == []
    assert path.is_file()


def test_a_restored_dataset_cannot_deliver_an_old_version_warning(setup, tmp_path):
    hub, factory, now, shown = setup
    path = tmp_path / "selected.csv"
    path.write_text("x\n1")
    with RunStore() as runs:
        run = runs.add(
            owner="sample",
            slug="trial",
            version=1,
            title="test",
            source="",
            accelerator="cpu",
            url="https://www.kaggle.com/code/sample/trial",
        )
    with factory() as store:
        sources.watch_dataset(store, path, run)
    path.write_text("x\n2")
    sources.scan("datasets", hub)
    now[0] += 301
    sources.scan("datasets", hub)
    path.write_text("x\n1")
    now[0] += 301
    sources.scan("datasets", hub)
    assert hub.flush() == [] and shown == []


def test_new_sources_ship_disabled_notify_only_with_all_guards():
    from vesper.triggers.spec import Autonomy, load_triggers

    specs, problems = load_triggers()
    assert problems == []
    chosen = [s for s in specs if s.id.startswith("attention.")]
    # meetings, replies, datasets (W08); truth (S8); pagewatch (extension); github (2026-11-27)
    assert len(chosen) == 6
    for spec in chosen:
        assert not spec.enabled and spec.autonomy is Autonomy.NOTIFY_ONLY
        assert spec.loop_guard.max_depth == 0 and spec.loop_guard.ignore_self_writes
        assert spec.rate_limit.max_per_hour <= 12


def test_forgetting_source_erases_watches_and_notices_but_not_original_file(setup, tmp_path):
    hub, factory, now, _ = setup
    path = tmp_path / "train.csv"
    path.write_text("x\n1")
    with RunStore() as runs:
        run = runs.add(
            owner="sample",
            slug="trial",
            version=1,
            title="test",
            source="",
            accelerator="cpu",
            url="https://www.kaggle.com/code/sample/trial",
        )
    with factory() as store:
        sources.watch_dataset(store, path, run, source_trace_id="origin")
    path.write_text("x\n2")
    sources.scan("datasets", hub)
    now[0] += 301
    sources.scan("datasets", hub)
    from vesper.safety.derived import stores

    registered = [
        s for s in stores() if s.name == "notification evidence and selected dataset watches"
    ]
    assert len(registered) == 1
    with factory() as store:
        registered[0].by_ids(store.path, ["origin"], None, None)
        assert store.listing() == [] and store.watches() == []
    assert path.is_file()
