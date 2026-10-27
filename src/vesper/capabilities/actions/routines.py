"""``routine.run``: a routine the owner approved, done again without a model (2026-10-24, stage 4
of the task runner; documents/task-runner.md; the routines are memory/routines.py).

- **plan (read-only)**: the routine named in the words, approved (a pending one is refused, with
  the command that approves it), and the page the person was on; the gate shows its steps.
- **apply**: each step on the page as it is now, found by its role and name (never a number
  from another day's page); a result by its place on today's results page. A step that
  cannot be taken back (``ui.publishing``) or a "prove you are human" page stops it, as in the
  task loop. **A page that changed** stops the replay, unless the routine came from a task and a
  model may carry on: then the task loop (core/taskloop.py) works out the rest from the
  routine's own words, its calls recorded as any model capability's.

APP_STATE, CONFIRM: vesper cannot take a click back, and the gate says so.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from vesper.capabilities.actions import pages, tasks
from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.actions.ui import UiChange
from vesper.core import browserbridge, taskloop
from vesper.memory import routines

connect: Any = None  # tests replace it: (prefer) -> a bridge with ask() and close()
planner_for: Callable[[Any], Any] = taskloop.model_planner  # tests replace it


@dataclass(slots=True)
class RoutinePlan:
    changes: list[UiChange] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    browser: str = "default"
    tab: int | None = None
    routine: Any = None  # memory.routines.Routine, as approved

    def as_trace_detail(self) -> dict[str, Any]:
        return {"routine": [c.as_dict() for c in self.changes],
                "routine_id": self.routine.id if self.routine else None}  # fmt: skip


def _open(browser: str) -> Any:
    if connect is None:
        return tasks._open(browser)
    try:
        return connect(prefer=None if browser in ("", "default") else browser)
    except browserbridge.BridgeError as error:
        raise PlanError(str(error)) from None


def _said(step: dict[str, Any]) -> str:
    kind, name = step["kind"], step.get("name", "")
    return {
        "click": f"click '{name}'", "check": f"set '{name}' {'on' if step.get('on') else 'off'}",
        "type": f"type \"{step.get('text', '')}\" into '{name}'"
                + (" and send it" if step.get("submit") else ""),
        "select": f"choose '{step.get('option', '')}' in '{name}'",
        "result": f"open result {step.get('n', 1)}", "open": f"open {step.get('address', '')}",
        "scroll": f"scroll {step.get('direction', 'down')}", "back": "go back",
    }.get(kind, kind)  # fmt: skip


def _find(page: dict[str, Any], step: dict[str, Any]) -> dict[str, Any] | None:
    """The element as it is on the page now: the same role and the same name."""
    from vesper.core import sites

    want = (step.get("role"), sites.fold(step.get("name", "")))
    return next((e for e in page.get("elements") or []
                 if (e.get("role"), sites.fold(e.get("name", ""))) == want), None)  # fmt: skip


class RoutineAction:
    """An ACTION handler that replays a kept routine; a model only when a page changed."""

    uses_models = True

    def __call__(self, **params: Any) -> RoutinePlan:
        return self.plan(**params)

    def plan(self, name: str = "", browser: str = "default") -> RoutinePlan:
        if not routines.default_path().is_file():
            raise PlanError("no routine is kept yet: a task vesper finishes is offered as one")
        with routines.RoutineStore(routines.default_path(), key=routines.store_key()) as store:
            found = store.named(name)
        if not found:
            raise PlanError(f"no routine is called '{name}': `vesper routines` lists them")
        if len(found) > 1:
            names = ", ".join(f"'{r.name}'" for r in found[:3])
            raise PlanError(f"{len(found)} routines fit '{name}': {names}; say which")
        routine = found[0]
        if not routine.approved:
            raise PlanError(f"the routine '{routine.name}' waits for your approval: "
                            f"`vesper routines approve {routine.id}`")  # fmt: skip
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
            tab = None
        steps = "; ".join(_said(s) for s in routine.steps[:6])
        more = f"; and {len(routine.steps) - 6} more" if len(routine.steps) > 6 else ""
        label = pages.LABELS.get(browser, "your browser")
        plan = RoutinePlan(params={"name": name, "browser": browser}, browser=browser, tab=tab,
                           routine=routine)  # fmt: skip
        plan.changes.append(UiChange(
            "click",
            f"run the routine '{routine.name}' in {label}, {len(routine.steps)} steps as kept "
            f"({steps}{more}). It stops before anything that buys, posts or sends",
        ))  # fmt: skip
        return plan

    def apply(self, plan: RoutinePlan, *, journal: Any, trace_id: str,
              models: Any) -> dict[str, Any]:  # fmt: skip
        routine = plan.routine
        outcome = taskloop.TaskOutcome()
        try:
            bridge = _open(plan.browser)
        except PlanError as error:
            return {**outcome.as_result(), "said": f"Not begun: {error}.", "stopped": str(error)}
        exe = pages.EXES.get(plan.browser, "chrome.exe")
        tab, planner = plan.tab, None
        try:
            for number, step in enumerate(routine.steps, 1):
                page = (bridge.ask("snapshot", tab=tab, limit=200) or {}) if tab else {}
                if page.get("challenge"):
                    outcome.stopped = "the page asks you to prove you are a person: that is yours"
                    break
                problem, taken = self._step(bridge, tab, step, page, exe)
                if taken is None:
                    if problem.startswith("changed:") and models is not None and routine.phrase:
                        planner = planner_for(models)
                        rest = taskloop.run_task(routine.phrase, browser=bridge, planner=planner,
                                                 tab=tab, exe=exe)  # fmt: skip
                        outcome.steps += rest.steps
                        outcome.authority += rest.authority
                        outcome.finished, outcome.question = rest.finished, rest.question
                        outcome.stopped = rest.stopped
                        outcome.said = (f"The page had changed at step {number}, so vesper worked "
                                        f"out the rest: {rest.said or rest.stopped}")  # fmt: skip
                        break
                    outcome.stopped = (
                        f"step {number} could not be replayed: {problem.split(':', 1)[1].strip()}"
                    )
                    break
                tab = int(taken.get("tab") or 0) or tab
                outcome.steps.append({"kind": step["kind"], "did": _said(step),
                                      "url": taskloop.host(taken.get("url", ""))})  # fmt: skip
            else:
                outcome.finished = True
                outcome.said = f"The routine '{routine.name}' ran its {len(routine.steps)} steps."
        except browserbridge.BridgeError as error:
            outcome.stopped = str(error)
        finally:
            bridge.close()
        with routines.RoutineStore(routines.default_path(), key=routines.store_key()) as store:
            store.ran(routine.id)
        result = outcome.as_result()
        if not outcome.said:
            result["said"] = outcome.question or f"Stopped: {outcome.stopped}."
        record = taskloop.model_record(getattr(planner, "calls", [])) if planner else None
        if record is not None:
            result["_model"] = record
        return result

    def _step(self, bridge: Any, tab: int | None, step: dict[str, Any], page: dict[str, Any],
              exe: str) -> tuple[str, dict[str, Any] | None]:  # fmt: skip
        """("", the tab after) when taken; ("changed: ...", None) when the page no longer has
        it; ("risk: ...", None) when it is the person's to do."""
        kind = step["kind"]
        if kind in ("click", "type", "select", "check"):
            element = _find(page, step)
            if element is None:
                return f"changed: no '{step.get('name')}' ({step.get('role')}) is on the page", None
            as_task = taskloop.TaskStep(kind if kind != "check" else "click", element=element,
                                        text=step.get("text", ""),
                                        submit=bool(step.get("submit")))  # fmt: skip
            risk = taskloop._risky(as_task, page, exe) if kind != "check" else ""
            if risk:
                return f"risk: the next step would {risk}: that one is yours to do", None
            # The element as read just now: the page script refuses one changed since (W02).
            command: dict[str, Any] = {"kind": kind, "id": element["id"],
                                       "expect": browserbridge.expectation(element)}  # fmt: skip
            if kind == "type":
                command |= {"text": step.get("text", ""), "submit": bool(step.get("submit"))}
            elif kind == "select":
                command["option"] = step.get("option", "")
            elif kind == "check":
                command["on"] = bool(step.get("on"))
            reply = bridge.ask("act", tab=tab, command=command)
            if isinstance(reply, dict) and reply.get("ok") is False:
                return f"changed: {reply.get('error') or 'the page refused'}", None
            return "", (reply.get("after") or reply) if isinstance(reply, dict) else {}
        if kind == "result":
            results = page.get("results") or []
            place = int(step.get("n") or 1)
            if len(results) < place:
                return "changed: the page shows no result in that place", None
            as_task = taskloop.TaskStep("result", address=str(results[place - 1]["url"]), n=place)
        elif kind == "open":
            as_task = taskloop.TaskStep("open", address=str(step.get("address", "")))
        else:
            as_task = taskloop.TaskStep(kind, direction=step.get("direction", "down"))
        try:
            return "", taskloop._act(bridge, tab, as_task)
        except taskloop.StepFailed as error:
            return f"changed: {error}", None


def run_egress(name: str = "", **_: object) -> list[tuple[str, str]]:
    """What ``routine.run`` sends: the routine's typed words to the pages it acts on and, only
    when a page changed, what the page shows to the online models."""
    return [(f"the routine '{name}''s typed words, to the sites it opens", "those sites"),
            ("what a changed page shows, only when vesper must work out the rest",
             "the online models")]  # fmt: skip


run = RoutineAction()
