"""One local model per machine (top-tier B3): the lease every vesper process reads.

The first process that needs a family starts it and publishes where it is; any other process
borrows that server instead of starting a second copy, and its requests count as use, so the
owner never unloads it under them. Scratch files only; pids and liveness are fakes.
"""

import threading
import time

import pytest

from vesper.core import llmlease

QWEN = "qwen3.5-2b"


@pytest.fixture
def world(tmp_path):
    living = {100, 200}
    clock = [1000.0]

    def lease(pid):
        return llmlease.Lease(tmp_path / "llm", pid=pid, alive=living.__contains__,
                              clock=lambda: clock[0])  # fmt: skip

    return living, clock, lease


def test_a_published_server_is_held_by_another_process(world):
    _, _, lease = world
    owner, other = lease(100), lease(200)
    owner.publish(QWEN, port=5001, model_id="qwen3.5-2b-q4_k_m", device="gpu", step=0)
    held = other.held(QWEN)
    assert (held.pid, held.port, held.model_id, held.device, held.step) == (
        100, 5001, "qwen3.5-2b-q4_k_m", "gpu", 0)  # fmt: skip
    assert owner.held(QWEN) is None  # its own server is not something it borrows
    assert other.held("gemma-3-1b") is None


def test_a_lease_of_a_process_that_has_gone_is_dropped(world):
    living, _, lease = world
    lease(100).publish(QWEN, port=5001, model_id="m", device="gpu", step=0)
    living.discard(100)
    assert lease(200).held(QWEN) is None
    living.add(100)  # the pid comes back as some other program: the row is gone for good
    assert lease(200).held(QWEN) is None


def test_withdrawing_removes_only_the_processs_own_lease(world):
    _, _, lease = world
    lease(100).publish(QWEN, port=5001, model_id="m", device="gpu", step=0)
    lease(200).withdraw(QWEN)
    assert lease(300).held(QWEN) is not None
    lease(100).withdraw(QWEN)
    assert lease(300).held(QWEN) is None


def test_use_by_any_process_is_counted_and_dated(world):
    living, clock, lease = world
    owner, other = lease(100), lease(200)
    assert owner.others_in_use(QWEN) == 0 and owner.others_last_used(QWEN) == 0.0
    with other.using(QWEN):
        assert owner.others_in_use(QWEN) == 1
        assert other.others_in_use(QWEN) == 0  # its own use is its own to know
        clock[0] = 1010.0
    assert owner.others_in_use(QWEN) == 0 and owner.others_last_used(QWEN) == 1010.0
    with other.using(QWEN):
        living.discard(200)  # it died mid-request: its use no longer holds the model
        assert owner.others_in_use(QWEN) == 0


def test_only_one_process_starts_a_family_at_a_time(world):
    _, _, lease = world
    first, second = lease(100), lease(200)
    order = []

    def wait_then_start():
        with second.starting(QWEN, timeout_s=2.0):
            order.append("second")

    with first.starting(QWEN, timeout_s=2.0):
        waiter = threading.Thread(target=wait_then_start)
        waiter.start()
        time.sleep(0.3)
        order.append("first done")
    waiter.join(3)
    assert order == ["first done", "second"]


def test_a_start_lock_not_released_in_time_is_said(world):
    _, _, lease = world
    held, other = lease(100).starting(QWEN, timeout_s=1.0), lease(200)
    with held, pytest.raises(llmlease.Busy), other.starting(QWEN, timeout_s=0.3):
        pass


def test_the_lease_holds_no_words(world, tmp_path):
    _, _, lease = world
    lease(100).publish(QWEN, port=5001, model_id="qwen3.5-2b-q4_k_m", device="gpu", step=0)
    import sqlite3

    conn = sqlite3.connect(tmp_path / "llm" / llmlease.FILE)
    columns = {row[1] for table in ("lease", "use") for row in
               conn.execute(f"PRAGMA table_info({table})")}  # fmt: skip
    conn.close()
    assert columns == {"family", "pid", "port", "model_id", "device", "step", "started",
                       "in_use", "last_used"}  # fmt: skip
