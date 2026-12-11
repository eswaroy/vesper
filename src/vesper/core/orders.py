"""Standing orders, run (2026-11-22; documents/openclaw-features.md).

OpenClaw's heartbeat wakes a model on a timer, with its tools, and reads a checklist: the path a
planted document used to make it set up an attacker's integration. vesper's standing order is
narrower on purpose:

- **Only reads, chosen once by you.** An order is approved at a terminal (``vesper orders
  approve N``), after a dry run of its words shows the one capability they reach and that it
  asks nobody: a TOOL, AUTO, that changes nothing but at most reads the network
  (``approvable``). That capability is recorded with the order.
- **No model decides anything at run time.** At its time the words go through the request path
  as an ordinary request (entry point ``schedule``: the gate can ask nobody, so anything that
  would ask is declined). If they now reach another capability, or end other than executed, the
  order is paused and said, never run as something else.
- **Said, never acted on.** What it found goes to the one notification policy (W08, the hub):
  a toast, a page notice, a spoken line where the source allows, and the channels the owner
  switched on; the words of a result rated above NORMAL are never shown, only that it ran.

Orders run in vesper core (``cli/core.SERVICES``): a schedule needs a process that is there.
"""

import contextlib
import hashlib
import threading
import time
from collections.abc import Callable
from typing import Any

POLL_S = 30.0
READS = ("NONE", "FILESYSTEM_READ", "NETWORK")


def approvable(spec: Any) -> str:
    """Why a capability may not be a standing order ("" when it may): only a TOOL that asks
    nobody and changes nothing (its own store included) runs unattended."""
    from vesper.capabilities.spec import CapabilityClass

    if spec.capability_class is not CapabilityClass.TOOL:
        return f"{spec.id} is not a read: a standing order only runs a tool that changes nothing"
    if str(spec.confirmation) != "AUTO":
        return f"{spec.id} asks before it runs: a standing order runs only what asks nobody"
    if str(spec.side_effects) not in READS:
        return f"{spec.id} changes something: a standing order only reads"
    if getattr(spec, "undo_note", None):
        return f"{spec.id} keeps something in vesper's stores: a standing order only reads"
    if spec.intent.step_only:
        return f"{spec.id} is a step of another capability, never a request of its own"
    return ""


def check(session: Any, request: str, *, run: Callable[..., Any] | None = None) -> tuple[str, str]:
    """(the capability the words reach, "") or ("", why not): a dry run of the request as a
    standing order would make it (nothing runs, no model is called)."""
    if run is None:
        from vesper.cli.request import run_in_session as run
    outcome = run(session, request, dry_run=True, entry_point="schedule")
    if outcome.question:
        return "", f"it would need an answer first: {outcome.question}"
    capability = getattr(getattr(outcome, "resolution", None), "capability", None)
    if capability is None:
        return "", ("those words reach none of vesper's tools: say them the way you would ask "
                    "vesper now, and check them first by asking")  # fmt: skip
    why = approvable(capability)
    if why:
        return "", why
    gate = getattr(outcome, "gate", None)
    if gate is not None and getattr(gate, "ask", False):
        return "", (f"{capability.id} would ask first here: a standing order runs only what "
                    "asks nobody")  # fmt: skip
    return capability.id, ""


def result_sentence(outcome: Any) -> str:
    """What a run found, in one sentence (the voice's own words for a result)."""
    from vesper.core.voice import spoken_result

    execution = getattr(outcome, "execution", None)
    result = getattr(execution, "result", None)
    said = spoken_result(result) if result is not None else ""
    if not said and isinstance(result, dict):
        said = _shown(getattr(getattr(outcome, "resolution", None), "capability", None), result)
    return " ".join(said.split())[:400] or "It ran; there was nothing to say."


def _shown(spec: Any, result: dict[str, Any]) -> str:
    """What the capability's own spec shows a person: its paragraph, else its statements."""
    properties = (getattr(spec, "output_schema", None) or {}).get("properties", {})
    for wanted in ("paragraph", "statements"):
        for name, prop in properties.items():
            value = result.get(name)
            if isinstance(prop, dict) and prop.get("display") == wanted and value:
                return "; ".join(map(str, value[:5])) if isinstance(value, list) else str(value)
    return str(result.get("said") or result.get("done") or "")


def run_once(session: Any, order: Any, *, run: Callable[..., Any] | None = None) -> tuple[str, str]:
    """(outcome word, sentence) for one run of an approved order. ``paused:`` when it must not
    run again unattended."""
    if run is None:
        from vesper.cli.request import run_in_session as run
    outcome = run(session, order.request, entry_point="schedule")
    capability = getattr(getattr(outcome, "resolution", None), "capability", None)
    reached = getattr(capability, "id", "")
    status = str(getattr(outcome, "status", "")).rsplit(".", 1)[-1].lower()
    if reached != order.capability:
        return ("paused", f"its words now reach {reached or 'nothing'} instead of "
                          f"{order.capability}: approve it again to run it")  # fmt: skip
    if status != "executed":
        why = getattr(outcome, "reason", "") or getattr(outcome, "question", "") or status
        if status in ("declined", "needs_input"):
            return "paused", f"it would have asked first ({why})"
        return status or "failed", f"it did not run: {why}"
    return "executed", result_sentence(outcome)


def stays(session: Any, outcome: Any, sentence: str) -> bool:
    """Whether a result is one Telegram never carries, by the rule its replies follow (T7); a
    result whose row cannot be read stays."""
    from vesper.core import chatchannel, telegramchannel

    try:
        session.writer.flush()
        row = session.store.get(outcome.trace_id)
        return row is None or bool(
            chatchannel.share(row, sentence, session.gate, telegramchannel.Policy())
        )
    except Exception:  # noqa: BLE001 - unread is private
        return True


class OrderRunner:
    """vesper core's service: due orders, claimed once, run on the session's thread."""

    def __init__(self, runner: Any, *, notify: Callable[..., Any],
                 poll_s: float = POLL_S, clock: Callable[[], float] = time.time,
                 run: Callable[..., Any] | None = None) -> None:  # fmt: skip
        self.runner, self.notify, self.poll_s, self.clock, self._run = (
            runner, notify, poll_s, clock, run)  # fmt: skip
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> "OrderRunner":
        self._thread = threading.Thread(target=self._loop, daemon=True, name="vesper-orders")
        self._thread.start()
        return self

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            with contextlib.suppress(Exception):  # a locked store waits for the next round
                self.tick()
            self._stop.wait(self.poll_s)

    def tick(self) -> int:
        """Run what is due now; how many ran."""
        from vesper.memory import orders

        store = orders.open_if_any(key=orders.store_key())
        if store is None:
            return 0
        ran = 0
        with store:
            for order in store.due(self.clock()):
                if not store.claim(order, now=self.clock()):
                    continue
                word, sentence, here = self._one(order)
                store.ran(order.id, word, now=self.clock())
                ran += 1
                if word == "paused":
                    store.set_state(order.id, "paused", sentence)
                    self.notify(f"Standing order {order.id} paused", sentence)
                    continue
                if word != "executed":
                    if store.failed(order.id) >= orders.FAILURES_TO_PAUSE:
                        why = ("it failed ten times in a row, and is paused: approve it again "
                               f"to run it ({sentence})")  # fmt: skip
                        store.set_state(order.id, "paused", why)
                        self.notify(f"Standing order {order.id} paused", why)
                        continue
                else:
                    store.succeeded(order.id)
                    if order.schedule.get("tell") == "changes" and not self._changed(
                        store, order.id, sentence
                    ):
                        store.ran(order.id, "unchanged", now=self.clock())
                        continue  # D5: nothing new, nothing said
                self.notify(f"Standing order {order.id}: {order.request}"[:120], sentence,
                            laptop_only=here)  # fmt: skip
        return ran

    @staticmethod
    def _changed(store: Any, order_id: int, sentence: str) -> bool:
        """Whether what a check found differs from what it last said (kept as a hash only)."""
        digest = hashlib.sha256(" ".join(sentence.split()).encode("utf-8")).hexdigest()
        if store.seen(order_id) == digest:
            return False
        store.see(order_id, digest)
        return True

    def _one(self, order: Any) -> tuple[str, str, bool]:
        """The outcome word, the sentence, and whether the sentence stays on the laptop."""
        ran: list[Any] = []

        def run(*args: Any, **options: Any) -> Any:
            if self._run is None:
                from vesper.cli.request import run_in_session

                ran.append(run_in_session(*args, **options))
            else:
                ran.append(self._run(*args, **options))
            return ran[-1]

        def once(session: Any) -> tuple[str, str, bool]:
            word, sentence = run_once(session, order, run=run)
            return word, sentence, stays(session, ran[-1], sentence)

        try:
            return self.runner.call(once, timeout=600)
        except Exception as error:  # noqa: BLE001 - said; the next time runs again
            return "failed", f"it did not run ({type(error).__name__})", False


def start_service(core: Any) -> OrderRunner:
    """vesper core's starter: notices through the hub (the one notification policy)."""
    runner, hub = core.runner, getattr(core, "hub", None)

    def notify(title: str, body: str, *, laptop_only: bool = False) -> None:
        if hub is not None:
            hub.legacy("order", title, body, facts={"laptop_only": 1} if laptop_only else None)
        else:
            from vesper.core.notify import toast

            toast(title, body)

    return OrderRunner(runner, notify=notify).start()
