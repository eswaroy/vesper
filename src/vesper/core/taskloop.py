"""A task in the browser, one step at a time (2026-10-24, stage 3 of the task runner;
documents/task-runner.md): "go to amazon, search for a usb c hub and open the cheapest one".

**The loop**: read the page through vesper's extension (core/browserbridge.py), ask a model for
**one** step in a fixed vocabulary, take it, read the page again; until the model says the task
is done, asks the person something, or a budget runs out (15 steps, 90 seconds).

**What a model may do** (``parse_step`` refuses anything else and asks it again): click an
element by its number on the page; type the person's own words (copied exactly, the extractor's
grounding rule) into a field; choose a shown option; open a result by its number; open a site
the task names or an address it gives; scroll; go back; say it is done; ask the person.

**What the loop never does**: press what cannot be taken back (a Post/Send/Buy-like control, or
Enter in a field that is not a search: ``ui.publishing``), type into a password, code or card
field, or answer a "prove you are human" page. Each stops the task and hands that step to the
person, who does it themselves or asks for it on its own (``browser.act``: the gate always asks).

**Privacy**: what the model reads (the page's address, title, element names, results and some
text) goes through the egress gate inside the model call: a page showing personal information
is not sent, and the task stops and says so. A step planned by the local model is never taken
(its readings dispatched wrongly 13 times in 74, 2026-10-03).
"""

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

PROMPT_VERSION = "task-1"
MAX_STEPS = 15
MAX_SECONDS = 90.0
MAX_TOKENS = 300
MAX_ELEMENTS = 80  # listed to the model, on screen first
MAX_TEXT = 600  # characters of the page's main text
_FENCE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL)
_TEXT_ROLES = ("textbox", "searchbox", "combobox")
_KINDS = ("click", "type", "select", "result", "open", "scroll", "back", "done", "ask")

INSTRUCTIONS = """You carry out a task in the user's web browser for vesper, their assistant, one
step at a time. You are given the task (the person's own words), the steps taken so far, and
the page open now: its address, title, numbered elements (role and name), search results and
some of its text.

Reply with exactly one JSON object and nothing else, one of:
{"click": <element number>}
{"type": {"field": <element number>, "text": "<words>", "enter": true or false}}
    only words from the task, copied exactly; "enter" sends a search box's words
{"select": {"field": <element number>, "option": "<one of its options>"}}
{"result": <result number>}      open that search result
{"open": "<a site's name, or an address, from the task>"}
{"scroll": "down" or "up"}
{"back": true}
{"done": "<one short sentence: what is now done or ready>"}
{"ask": "<one short question for the person>"}

One step per reply: after each step you see the page again. Use only numbers shown. When the
task is complete, or what is left is for the person to confirm (buying, paying, posting,
sending, deleting, subscribing, signing in), reply "done" saying what is ready. When you need
the person's choice, "ask"."""


@dataclass(frozen=True, slots=True)
class TaskStep:
    kind: str
    element: dict[str, Any] = field(default_factory=dict)  # the page's element, as read
    text: str = ""  # typed words
    submit: bool = False
    option: str = ""
    address: str = ""  # a result's or a site's address
    direction: str = ""
    say: str = ""  # done: what was done; ask: the question
    n: int = 0  # a result's place on its page

    def replay(self) -> dict[str, Any]:
        """The step as a routine keeps it (memory/routines.py): the element by its role and
        name, never its number on one page."""
        found: dict[str, Any] = {"kind": self.kind}
        if self.element:
            found |= {"role": self.element.get("role"), "name": self.element.get("name")}
        found |= {k: v for k, v in (("text", self.text), ("submit", self.submit),
                                    ("option", self.option), ("address", self.address),
                                    ("direction", self.direction), ("n", self.n)) if v}  # fmt: skip
        return found


@dataclass(slots=True)
class TaskOutcome:
    steps: list[dict[str, Any]] = field(default_factory=list)
    finished: bool = False
    said: str = ""
    question: str = ""
    stopped: str = ""

    def as_result(self) -> dict[str, Any]:
        return {"steps": self.steps, "finished": self.finished, "said": self.said,
                "question": self.question, "stopped": self.stopped}  # fmt: skip


# ------------------------------------------------------------------ what the model reads
def host(address: str) -> str:
    return (urlsplit(str(address or "")).hostname or "").lower().removeprefix("www.")


def _clip(text: Any, limit: int) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def render(request: str, page: dict[str, Any], history: list[dict[str, Any]]) -> str:
    """The task, the steps so far and the page, as the model reads them."""
    lines = [f"Task: {request}", "", "Steps so far:"]
    lines += [f"{i}. {s['did']}" for i, s in enumerate(history[-6:], 1)] or ["(none yet)"]
    lines += ["", f"Page: {host(page.get('url', ''))} - {_clip(page.get('title'), 100)}"]
    if page.get("secret_fields"):
        lines.append("(the page has a sign-in, code or card field: those are the person's)")
    lines.append("Elements:")
    for element in (page.get("elements") or [])[:MAX_ELEMENTS]:
        flags = [k for k in ("secret", "disabled") if element.get(k)]
        if "value" in element:
            flags.append(f"chosen: {_clip(element['value'], 40)}")
        if element.get("options"):
            flags.append("options: " + ", ".join(_clip(o, 30) for o in element["options"][:8]))
        if element.get("filled"):
            flags.append("filled")
        tail = f" ({'; '.join(flags)})" if flags else ""
        lines.append(f"[{element['id']}] {element.get('role')}: "
                     f"{_clip(element.get('name'), 80)}{tail}")  # fmt: skip
    results = page.get("results") or []
    if results:
        lines.append("Results:")
        lines += [f"R{r['n']}. {_clip(r.get('title'), 80)} ({host(r.get('url', ''))})"
                  for r in results[:10]]  # fmt: skip
    if page.get("text"):
        lines += ["Text:", _clip(page["text"], MAX_TEXT)]
    return "\n".join(lines)


# ------------------------------------------------------------------ the model's one step
def parse_step(answer: str, request: str, page: dict[str, Any]) -> tuple[TaskStep | None, str]:
    """The model's answer as one step on this page, or (None, why) to ask it again."""
    from vesper.core.extractor import grounded

    body = answer.strip()
    fenced = _FENCE.match(body)
    body = fenced.group(1).strip() if fenced else body
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return None, "reply with one JSON object only"
    if not isinstance(data, dict) or len(data) != 1:
        return None, "reply with exactly one step, as one JSON object with one key"
    ((kind, value),) = data.items()
    elements = {e.get("id"): e for e in page.get("elements") or [] if isinstance(e, dict)}
    if kind not in _KINDS:
        return None, f"{kind!r} is not a step; use one of {', '.join(_KINDS)}"
    if kind in ("done", "ask"):
        said = _clip(value, 300)
        return (TaskStep(kind, say=said), "") if said else (None, f"say what for {kind!r}")
    if kind == "click":
        if isinstance(value, bool) or value not in elements:
            return None, f"click {value!r} is not a number from the elements"
        return TaskStep("click", element=elements[value]), ""
    if kind in ("type", "select"):
        if not isinstance(value, dict) or value.get("field") not in elements:
            return None, f"{kind}: field {value!r} is not a number from the elements"
        element = elements[value["field"]]
        if "input" not in element and element.get("role") not in _TEXT_ROLES:
            return None, f"{kind}: element {value['field']} is not a field"
        if kind == "select":
            option = str(value.get("option") or "")
            if option not in (element.get("options") or []):
                return None, f"select: {option!r} is not one of the field's options"
            return TaskStep("select", element=element, option=option), ""
        text = str(value.get("text") or "")
        why = grounded(text, {"type": "string"}, request) if text else "no words to type"
        if why is not None:
            return None, f"type: {why}; type only the person's own words"
        return TaskStep("type", element=element, text=text, submit=bool(value.get("enter"))), ""
    if kind == "result":
        found = next((r for r in page.get("results") or [] if r.get("n") == value), None)
        if found is None or isinstance(value, bool):
            return None, f"there is no result {value!r} on the page"
        title = _clip(found.get("title"), 80)
        return TaskStep("result", address=str(found["url"]), say=title, n=int(value)), ""
    if kind == "open":
        address = _named_address(str(value or ""), request)
        if not address:
            return None, f"open: {value!r} was never named in the task"
        return TaskStep("open", address=address), ""
    if kind == "scroll":
        if value not in ("down", "up"):
            return None, 'scroll "down" or "up"'
        return TaskStep("scroll", direction=value), ""
    return TaskStep("back"), ""  # kind == "back"


def _named_address(value: str, request: str) -> str:
    """A site the task names ("amazon") or an address written in it; never one a model made."""
    from vesper.core import sites

    value = value.strip()
    if value.lower().startswith(("http://", "https://")):
        return value if value.rstrip("/") in request or value in request else ""
    if sites.fold(value) and re.search(rf"(?:^| ){re.escape(sites.fold(value))}(?: |$)",
                                       sites.fold(request)):  # fmt: skip
        try:
            place = sites.place(value, bookmarks=False)
        except sites.Ambiguous:
            return ""
        return place.address if place is not None else ""
    return ""


# ------------------------------------------------------------------ the loop
def _risky(step: TaskStep, page: dict[str, Any], exe: str) -> str:
    """Why the person must take this step themselves; "" when the loop may."""
    from vesper.capabilities.actions.ui import publishing

    element = step.element
    if step.kind == "click":
        why = publishing([{"op": "click", "target": element.get("name", "")}], exe)[0]
        return f"press '{element.get('name')}', which may publish, send or pay" if why else ""
    if step.kind == "type":
        if element.get("secret"):
            return f"type into '{element.get('name')}', a {element['secret']} field"
        searchy = element.get("role") == "searchbox" or element.get("input") == "search" or (
            "search" in str(element.get("name", "")).lower())  # fmt: skip
        if step.submit and not searchy:
            return f"send what is typed in '{element.get('name')}', which may post or send it"
    return ""


def _act(browser: Any, tab: int | None, step: TaskStep) -> dict[str, Any]:
    """Take one safe step; the tab's address and title after it."""
    if tab is None:
        if step.kind not in ("open", "result"):
            raise StepFailed("no page is open yet: the first step opens a site")
        _openable(step.address, from_page=step.kind == "result")
        return browser.ask("open", url=step.address, new_tab=True) or {}
    if step.kind in ("click", "type", "select", "scroll"):
        command: dict[str, Any] = {"kind": step.kind}
        if step.kind == "scroll":
            command["direction"] = step.direction
        else:
            command["id"] = step.element["id"]
        if step.kind == "type":
            command |= {"text": step.text, "submit": step.submit}
        if step.kind == "select":
            command["option"] = step.option
        reply = browser.ask("act", tab=tab, command=command)
        if isinstance(reply, dict) and reply.get("ok") is False:
            raise StepFailed(str(reply.get("error") or "the page refused"))
        return reply.get("after") or reply if isinstance(reply, dict) else {}
    if step.kind in ("result", "open"):
        _openable(step.address, from_page=step.kind == "result")
        return browser.ask("open", url=step.address, new_tab=False, tab=tab) or {}
    return browser.ask("back", tab=tab) or {}


class StepFailed(Exception):
    """A step the page refused, or an address that may not open."""


def _openable(address: str, *, from_page: bool) -> None:
    from vesper.capabilities.actions.filesystem import PlanError

    try:
        if from_page:
            from vesper.capabilities.actions.pages import _page_supplied

            _page_supplied(address)
        else:
            from vesper.capabilities.actions.browser import _check_address

            _check_address(address)
    except PlanError as error:
        raise StepFailed(str(error)) from None


def _did(step: TaskStep, now: dict[str, Any]) -> str:
    name = _clip(step.element.get("name"), 60)
    where = host(now.get("url", ""))
    said = {
        "click": f"clicked '{name}'",
        "type": f"typed \"{_clip(step.text, 60)}\" into '{name}'"
                + (" and sent it" if step.submit else ""),
        "select": f"chose '{_clip(step.option, 40)}' in '{name}'",
        "scroll": f"scrolled {step.direction}",
        "result": f"opened the result '{step.say}'",
        "open": f"opened {host(step.address)}",
        "back": "went back",
    }[step.kind]  # fmt: skip
    return f"{said} (now: {where})" if where else said


def run_task(request: str, *, browser: Any, planner: Callable[..., tuple[TaskStep | None, str]],
             tab: int | None = None, exe: str = "chrome.exe",
             clock: Callable[[], float] = time.monotonic, max_steps: int = MAX_STEPS,
             max_seconds: float = MAX_SECONDS) -> TaskOutcome:  # fmt: skip
    """Work through ``request`` on the page in ``tab``: read, one step, read again."""
    from vesper.capabilities.actions.pages import _page_tab
    from vesper.core.browserbridge import BridgeError, unreadable

    outcome = TaskOutcome()
    started = clock()
    if tab is None:
        try:
            tab = int(_page_tab(browser.ask("tabs"), "")["tab"])
        except Exception:  # noqa: BLE001 - no web page open: the first step opens one, in a new tab
            tab = None
    where = ""  # the page the last step reached
    while True:
        if len(outcome.steps) >= max_steps:
            outcome.stopped = f"the task reached its limit of {max_steps} steps"
            return outcome
        if clock() - started > max_seconds:
            outcome.stopped = f"the task reached its limit of {max_seconds:g} s"
            return outcome
        if tab is None:  # never vesper's own tab: the first step opens a site in a new one
            page: dict[str, Any] = {"url": "", "title": "(no page is open yet: open a site)"}
        else:
            try:
                page = browser.ask("snapshot", tab=tab, limit=200) or {}
            except BridgeError as error:
                if not unreadable(error):
                    raise
                if outcome.steps:  # reached on the way: nothing on it can be read or done
                    outcome.stopped = (f"the page it reached ({where or 'a page'}) is one "
                                       "browsers let no extension read")  # fmt: skip
                    return outcome
                # 2026-10-25: the page the person was on (the Chrome Web Store) may not be read;
                # the task begins in a tab of its own, and that page is left as it was.
                tab = None
                page = {"url": "", "title": "(vesper cannot read the page open now: open a site "
                                            "the task names)"}  # fmt: skip
        if page.get("challenge"):
            outcome.stopped = "the page asks you to prove you are a person: that is yours"
            return outcome
        step, why = planner(request, page, outcome.steps)
        if step is None:
            outcome.stopped = f"no next step: {why}"
            return outcome
        if step.kind == "done":
            outcome.finished, outcome.said = True, step.say
            return outcome
        if step.kind == "ask":
            outcome.question, outcome.stopped = step.say, "a question for you"
            return outcome
        risk = _risky(step, page, exe)
        if risk:
            outcome.stopped = f"the next step would {risk}: that one is yours to do"
            return outcome
        try:
            now = _act(browser, tab, step)
        except StepFailed as error:
            outcome.stopped = f"the step could not be taken: {error}"
            return outcome
        tab = int(now.get("tab") or 0) or tab
        where = host(now.get("url", "")) or where
        outcome.steps.append({"kind": step.kind, "did": _did(step, now), "url": where,
                              "replay": step.replay()})  # fmt: skip


# ------------------------------------------------------------------ a model as the planner
def model_planner(models: Any) -> Callable[..., tuple[TaskStep | None, str]]:
    """Each step one verified call through ``models`` (the governor, the egress gate and the
    breaker on every call); the calls are kept on the planner for the trace."""
    from vesper.core.cascade import Check

    calls: list[Any] = []

    def plan(request: str, page: dict[str, Any], history: list[dict[str, Any]]
             ) -> tuple[TaskStep | None, str]:  # fmt: skip
        messages = [{"role": "system", "content": INSTRUCTIONS},
                    {"role": "user", "content": render(request, page, history)}]  # fmt: skip

        def check(answer: str) -> Check:
            parsed, why = parse_step(answer, request, page)
            if parsed is None:
                return Check(False, why, repairable=True)
            return Check(True, parsed.kind, value=parsed)

        call = models.complete(messages, check, max_tokens=MAX_TOKENS)
        calls.append(call)
        result = call.result
        if result is None:
            return None, call.refused or "no model was allowed"
        if result.blocked is not None:
            return (
                None,
                "the page shows personal information, so it was not sent to an online model",
            )
        if not result.succeeded or result.value is None:
            return None, result.error or "no usable answer"
        if result.config is not None and result.config.tier.value == "local":
            return None, "only the local model could read the page, and it is not trusted to act"
        return result.value, ""

    plan.calls = calls  # type: ignore[attr-defined]
    return plan


def model_record(calls: list[Any]) -> dict[str, Any] | None:
    """Every planning call's tokens, cost and attempts, summed as the executor records one
    MODEL capability's call (``Execution.model``): the trace's parent row and child rows."""
    from vesper.core.governor import by_model_detail, costs_by_model, verified_cost

    done = [c for c in calls if c.result is not None]
    if not done:
        return None
    tokens_in = tokens_out = 0
    cost = 0.0
    attempts: list[Any] = []
    checks: list[Any] = []
    by_model: dict[str, float] = {}
    for call in done:
        outcome = call.result
        took_in, took_out = outcome.tokens()
        tokens_in, tokens_out = tokens_in + (took_in or 0), tokens_out + (took_out or 0)
        cost += verified_cost(outcome, call.cost.estimates_usd) or 0.0
        attempts += list(outcome.attempts)
        checks += list(outcome.checks)
        for name, spent in costs_by_model(outcome.outputs, outcome.attempts,
                                          call.cost.estimates_usd).items():  # fmt: skip
            by_model[name] = by_model.get(name, 0.0) + spent
    last = done[-1].result
    return {
        "executed": last.config.executed_id if last.config else None,
        "tokens_in": tokens_in, "tokens_out": tokens_out, "cost_usd": cost,
        "escalated": any(c.result.escalated for c in done),
        "escalation_reason": next((c.result.escalation_reason for c in done
                                   if c.result.escalation_reason), None),
        "repaired": any(c.result.repaired for c in done),
        "cost_detail": {"calls": len(calls), "prompt": PROMPT_VERSION,
                        "by_model": by_model_detail(by_model)},
        "calls": attempts, "checks": checks,
    }  # fmt: skip


__all__ = ["MAX_SECONDS", "MAX_STEPS", "PROMPT_VERSION", "TaskOutcome", "TaskStep",
           "model_planner", "model_record", "parse_step", "render", "run_task"]  # fmt: skip
