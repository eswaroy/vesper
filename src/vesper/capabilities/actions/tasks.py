"""``browser.task``: a task in the browser, one step at a time (2026-10-24, stage 3 of the task
runner; documents/task-runner.md; the loop is core/taskloop.py).

- **plan (read-only)**: the words reach an online model, so they pass the egress gate at
  NORMAL first; the bridge must answer; the page the person was on is the one worked in. The
  gate shows the task once, with its limits and what it will never do.
- **apply**: the loop, each step one verified model call through the session's own model
  runtime (the executor hands it in: ``uses_models``), its calls recorded on the request's row
  and child rows like any model capability's.

Nothing on disk changes and vesper cannot take a click back: APP_STATE, CONFIRM. Steps that
cannot be taken back are never taken: the loop stops and hands them to the person.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from vesper.capabilities.actions import pages
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.actions.ui import UiChange
from vesper.core import browserbridge, taskloop

connect: Any = None  # tests replace it: (prefer) -> a bridge with ask() and close()
planner_for: Callable[[Any], Any] = taskloop.model_planner  # tests replace it


@dataclass(slots=True)
class TaskPlan:
    changes: list[UiChange] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    browser: str = "default"
    tab: int | None = None

    def as_trace_detail(self) -> dict[str, Any]:
        return {"task": [c.as_dict() for c in self.changes]}


def _open(browser: str) -> Any:
    if connect is None:
        return pages._open(browser)
    try:
        return connect(prefer=None if browser in ("", "default") else browser)
    except browserbridge.BridgeError as error:
        raise PlanError(str(error)) from None


def _gate_words(words: str) -> None:
    """The task's words go to an online model to plan its steps: only NORMAL ones."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressBlockedError, EgressGate, Sensitivity

    try:
        EgressGate(Redactor()).check(words, destination="an online model",
                                     ceiling=Sensitivity.NORMAL)  # fmt: skip
    except EgressBlockedError as error:
        kinds = ", ".join(sorted({f.kind for f in error.result.findings})) or "personal words"
        why = f"the words look personal ({kinds})"
        raise PlanError(f"{why}, so vesper does not send them to an online model to plan the "
                        "steps: this one is yours to do") from None  # fmt: skip


class TaskAction:
    """An ACTION handler that plans its steps with a model, one at a time."""

    uses_models = True

    def __call__(self, **params: Any) -> TaskPlan:
        return self.plan(**params)

    def plan(self, request: str = "", browser: str = "default") -> TaskPlan:
        words = " ".join(str(request or "").split())
        if not words:
            raise PlanError("say the task, in so many words")
        _gate_words(words)
        bridge = _open(browser)
        try:
            tabs = bridge.ask("tabs")
        except browserbridge.BridgeError as error:
            raise PlanError(str(error)) from None
        finally:
            bridge.close()
        try:
            tab: int | None = int(pages._page_tab(tabs, "")["tab"])
        except PlanError:
            tab = None  # no web page yet: the first step opens one, in a new tab
        label = pages.LABELS.get(browser, "your browser")
        plan = TaskPlan(params={"request": words, "browser": browser}, browser=browser, tab=tab)
        plan.changes.append(UiChange(
            "click",
            f'work through this in {label}, one step at a time (at most {taskloop.MAX_STEPS} '
            f'steps, {taskloop.MAX_SECONDS:g} s): "{words}". It stops and hands over anything that '
            "buys, pays, posts, sends or deletes, sign-ins and human checks",
        ))  # fmt: skip
        return plan

    def apply(self, plan: TaskPlan, *, journal: Any, trace_id: str,
              models: Any) -> dict[str, Any]:  # fmt: skip
        """The confirmed task, through the loop. Nothing is journalled: nothing on disk
        changes, and vesper cannot take a click back."""
        try:
            bridge = _open(plan.browser)
        except PlanError as error:
            return {"steps": [], "finished": False, "said": f"Not begun: {error}.",
                    "question": "", "stopped": str(error)}  # fmt: skip
        planner = planner_for(models)
        began = time.time()
        downloads: list[dict[str, Any]] = []
        try:
            outcome = taskloop.run_task(plan.params["request"], browser=bridge, planner=planner,
                                        tab=plan.tab, trace=trace_id,
                                        exe=pages.EXES.get(plan.browser, "chrome.exe"))  # fmt: skip
            taskloop.take_down(bridge, outcome)
            downloads = _downloaded(bridge, began)
        finally:
            bridge.close()
        result = outcome.as_result()
        if downloads:
            # The newest file the task downloaded is what "it" means next ("add it to my
            # library"): the session reads this path as the request's own output.
            result["downloaded"] = downloads[0]
            result["downloads"] = downloads
        if outcome.finished and len(outcome.steps) >= 2:
            result |= _kept_as_routine(plan.params["request"], outcome.steps, trace_id)
        if not outcome.finished:
            done = len(outcome.steps)
            steps = f"{done} step{'s' if done != 1 else ''}"
            result["said"] = outcome.question or f"Stopped after {steps}: {outcome.stopped}."
        record = taskloop.model_record(getattr(planner, "calls", []))
        if record is not None:
            result["_model"] = record  # the executor takes it for the trace; never shown
        return result


def _downloaded(bridge: Any, since: float) -> list[str]:
    """The files a task downloaded (the browser's own list, newest first; complete ones only),
    when the owner allowed the extension to see downloads; else none, quietly."""
    from vesper.core.browserbridge import BridgeError

    try:
        found = bridge.ask("downloads", since=since) or []
    except (BridgeError, AttributeError):
        return []
    return [str(d["path"]) for d in found
            if isinstance(d, dict) and d.get("state") == "complete" and d.get("path")]  # fmt: skip


def _kept_as_routine(request: str, steps: list[dict[str, Any]], trace_id: str) -> dict[str, Any]:
    """A finished task, kept to do again without a model (memory/routines.py): pending until
    the owner approves it, typed. ``routine_id`` lets forget and purge reach it."""
    from vesper.memory import routines

    try:
        with routines.RoutineStore(routines.default_path(), key=routines.store_key()) as store:
            routine = store.add(request[:60], [s.get("replay") or {} for s in steps],
                                phrase=request, source="task", trace_id=trace_id)  # fmt: skip
    except Exception as error:  # noqa: BLE001 - keeping it is a convenience: the task stands
        return {"routine": f"not kept as a routine ({type(error).__name__})"}
    return {"routine_id": routine.id,
            "routine": f"kept as routine {routine.id}, waiting for your approval: "
                       f"`vesper routines approve {routine.id}`"}  # fmt: skip


def task_egress(request: str = "", **_: object) -> list[tuple[str, str]]:
    """What ``browser.task`` sends, and where: the task's words and, at each step, the page's
    address, title, element names and some text, to the model ladder's hosts."""
    from vesper.core.model_registry import remote_hosts

    where = ", ".join(remote_hosts()) or "the online models"
    return [(f'the task "{request}", and at each step what the page shows', where)]


task = TaskAction()
