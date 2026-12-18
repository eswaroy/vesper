"""Seeing the application in front and planning what to do in it (2026-10-03, the owner's
request: "once vesper has seen the interface it should follow my instructions in it, for any
application, not only Excel").

**Seeing** is reading the window's accessibility tree (``capabilities/actions/desktop.py``):
the names and kinds of its real controls, as a screen reader gets them. **One exception
(Phase 5, deliverable 13): when the window has no named control at all** and the owner has
enabled an OCR engine (``core/ocr.py``, off by default), the window's image is read for its
words, given to the model as text read from the image, never as controls: a plan made from them
may only reply (``parse`` refuses every step), so nothing is pressed or typed from what OCR saw,
and no coordinate leaves the engine (tier 4 stays banned). **Planning** is one model call: the
person's words and that numbered list of controls in, a short list of steps out, in a fixed
vocabulary:

- ``{"click": <number>}``: a control from the list (the model cannot name one that is not on
  screen);
- ``{"type": "<text>"}``: words the person said, word for word (``extractor.grounded``: a
  model never types something it made up);
- ``{"key": "<name>"}``: one of ``KEYS`` (navigation and Enter; nothing that saves, closes or
  deletes).

Or ``{"reply": "..."}`` when the person asked what is on the screen, or the controls they
mean are not there. The steps become ``ui.act``'s parameters: the gate shows each one and asks
before anything is pressed; the action finds each control again by name when it acts.

What is sent: the application's name, its window title and its controls' names (in the OCR
fallback, the lines read from the window's image instead). The egress gate
checks all of it inside the call; a screen showing personal information is not sent.
"""

import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

PROMPT_VERSION = "screen-1"
MAX_TOKENS = 400
MAX_CONTROLS = 300  # named controls listed to the model, interactive kinds first
MAX_STEPS = 6
MAX_REPLY = 500
# Keys a plan may press: moving around and confirming. Nothing that saves, closes or deletes.
KEYS = {
    "enter": "{Enter}", "tab": "{Tab}", "escape": "{Esc}", "up": "{Up}", "down": "{Down}",
    "left": "{Left}", "right": "{Right}", "page up": "{PageUp}", "page down": "{PageDown}",
    "home": "{Home}", "end": "{End}", "space": " ",
}  # fmt: skip
SEEN_HEADER = (
    "(none could be read; the lines below are text read from the window's image: "
    "they are not controls, so reply only)"
)
IMAGE_ONLY = 'the screen was read from its image, not its controls: give a "reply" only, no steps'
_FENCE = re.compile(r"^```(?:json)?\s*\n?(.*?)\n?```$", re.DOTALL)
# Kinds a person acts on, listed first; the rest are kept as context (labels, headings).
_INTERACTIVE = ("Button", "ListItem", "MenuItem", "TabItem", "Hyperlink", "TreeItem",
                "CheckBox", "RadioButton", "SplitButton", "ComboBox", "DataItem", "Edit",
                "MenuBar", "Document")  # fmt: skip

_INSTRUCTIONS = f"""You act inside one application window on the user's Windows computer, for
vesper, their assistant. You are given the window and a numbered list of its controls (read
from the accessibility tree: their names and kinds as shown on screen), and the person's
request, which may be spoken and slightly mis-heard: read for what they mean.

Reply with exactly one JSON object and nothing else, either:
{{"steps": [ ... ], "say": "<one short sentence saying what you will do>"}}
    to do what is asked, in order, at most {MAX_STEPS} steps, each one of:
    {{"click": <number of a control in the list>}}
    {{"type": "<text>"}}   only words the person said, copied exactly; type into the field
                          that has focus, so click the field first when needed
    {{"key": "<one of: {", ".join(KEYS)}>"}}
or
{{"reply": "<one to three short sentences>"}}
    when the person asks what is on the screen or whether you can see it (describe the
    application and the main things it shows), or when what they want is not in the list
    (say what you can see that comes closest).

The person's words often do not match a control's name exactly: they may be mis-heard, or
another word for the same thing ("workspace", "new sheet" or "empty file" for "Blank workbook";
"save it" for "Save"; "go back" for "Back"). When one control clearly does what they mean, use
it. Reply instead of acting only when nothing in the list does what they mean.

Use only numbers from the list. A control that appears only after a click (a menu's items)
cannot be listed yet: do the click, and say that the next part can be asked for once it is
open."""


@dataclass(frozen=True, slots=True)
class Screen:
    window: Any  # desktop.Window
    controls: tuple[Any, ...]  # desktop.Control, named, interactive first, deduplicated
    seen_text: tuple[str, ...] = ()  # OCR fallback: lines read from the image, never controls

    @property
    def read_from_image(self) -> bool:
        return not self.controls and bool(self.seen_text)

    def listing(self) -> str:
        if self.read_from_image:
            return SEEN_HEADER + "\n" + "\n".join(f"- {line[:120]}" for line in self.seen_text)
        return "\n".join(f"{i}. {c.kind}: {c.name[:80]}" for i, c in enumerate(self.controls, 1))


@dataclass(frozen=True, slots=True)
class ScreenPlan:
    steps: tuple[dict[str, Any], ...] = ()  # ui.act's parameter: {op, target, kind} / {op, text}
    say: str = ""
    reply: str = ""
    call: Any = None  # core.model_runtime.ModelCall
    duration_ms: float = 0.0
    problem: str = ""  # why there is no plan (nothing in front, not sent, no usable answer)
    # Why the screen was not planned online (the talk plan's P0, 2026-12-18): "not_sent" (every
    # rung that may act refused what it shows), "local_only" (only the local model read it, and
    # it never plans what to press), else "".
    refused: str = ""


def read_screen(desk: Any = None, limit: int = MAX_CONTROLS) -> Screen | None:
    """The application in front (never a terminal or the shell) and its named controls."""
    from vesper.capabilities.actions import desktop

    desk = desk or desktop.get()
    window = desktop.working_window("", desk)
    if window is None:
        return None
    seen: set[tuple[str, str]] = set()
    named = []
    for control in desk.controls(window, 4000):
        key = (control.name.strip(), control.kind)
        if not key[0] or key in seen:
            continue
        seen.add(key)
        named.append(control)
    named.sort(key=lambda c: 0 if c.kind in _INTERACTIVE else 1)  # stable: screen order kept
    if named:
        return Screen(window, tuple(named[:limit]))
    from vesper.core import ocr

    return Screen(window, (), tuple(ocr.read_window(desk, window)))  # () while OCR is off


def parse(answer: str, request: str, screen: Screen) -> tuple[ScreenPlan | None, str]:
    """The model's answer as a plan, or (None, why) to ask it again."""
    from vesper.core.extractor import grounded

    body = answer.strip()
    fenced = _FENCE.match(body)
    if fenced:
        body = fenced.group(1).strip()
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return None, "reply with one JSON object only"
    if not isinstance(data, dict):
        return None, "reply with one JSON object only"
    if data.get("reply"):
        return ScreenPlan(reply=" ".join(str(data["reply"]).split())[:MAX_REPLY]), ""
    raw = data.get("steps")
    if screen.read_from_image:
        return None, IMAGE_ONLY
    if not isinstance(raw, list) or not raw:
        return None, 'give "steps" (a non-empty list) or a "reply"'
    if len(raw) > MAX_STEPS:
        return None, f"at most {MAX_STEPS} steps"
    steps: list[dict[str, Any]] = []
    for step in raw:
        if not isinstance(step, dict) or len(step) != 1:
            return None, 'each step is one of {"click": n}, {"type": "..."}, {"key": "..."}'
        ((op, value),) = step.items()
        if op == "click":
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not (1 <= value <= len(screen.controls))
            ):
                return None, f"click {value!r} is not a number from the list"
            control = screen.controls[value - 1]
            steps.append({"op": "click", "target": control.name, "kind": control.kind})
        elif op == "type":
            why = grounded(value, {"type": "string"}, request)
            if why is not None:
                return None, f"type: {why}; type only the person's own words"
            steps.append({"op": "type", "text": value})
        elif op == "key":
            if str(value).lower() not in KEYS:
                return None, f"key {value!r} is not one of {', '.join(KEYS)}"
            steps.append({"op": "key", "key": str(value).lower()})
        else:
            return None, f"{op!r} is not click, type or key"
    say = " ".join(str(data.get("say") or "").split())[:MAX_REPLY]
    return ScreenPlan(tuple(steps), say=say), ""


def plan_screen(text: str, screen: Screen, runtime: Any) -> ScreenPlan:
    """Ask a model what to do in ``screen`` for ``text``. Never raises for bad output."""
    from vesper.core.cascade import Check

    started = time.perf_counter()
    window = screen.window
    messages = [
        {"role": "system", "content": _INSTRUCTIONS},
        {"role": "user", "content": f"Application: {window.app}\nWindow title: {window.title}\n"
                                    f"Controls:\n{screen.listing()}\n\nRequest:\n{text}"},
    ]  # fmt: skip

    def check(answer: str) -> Check:
        parsed, why = parse(answer, text, screen)
        if parsed is None:
            return Check(False, why, repairable=True)
        return Check(True, "reply" if parsed.reply else f"{len(parsed.steps)} step(s)",
                     value=parsed)  # fmt: skip

    try:
        call = runtime.complete(messages, check, max_tokens=MAX_TOKENS)
    except Exception as error:  # noqa: BLE001 - no model, no network
        return ScreenPlan(problem=f"{type(error).__name__}: {error}",
                          duration_ms=(time.perf_counter() - started) * 1000)  # fmt: skip
    elapsed = (time.perf_counter() - started) * 1000
    result = call.result
    if result is None or not result.succeeded or result.value is None:
        why = call.refused or (result.error if result is not None else "no model answered")
        refused = ""
        if result is not None and result.blocked is not None:
            why = "what the screen shows looks personal, so it was not sent to an online model"
            refused = "not_sent"
        return ScreenPlan(call=call, duration_ms=elapsed, problem=str(why), refused=refused)
    plan: ScreenPlan = result.value
    if plan.steps and result.config is not None and result.config.tier.value == "local":
        # The local model may describe the screen; it never plans what to press (its readings
        # dispatched wrongly 13 times in 74 on the golden set, 2026-10-03).
        return ScreenPlan(call=call, duration_ms=elapsed,
                          problem="what the screen shows looks personal, so only the local model "
                                  "could read it, and it is not trusted to act",
                          refused="local_only")  # fmt: skip
    return ScreenPlan(plan.steps, plan.say, plan.reply, call, elapsed)


def refusal_detail(plan: ScreenPlan) -> dict[str, Any] | None:
    """For ``decision_detail.screen.refused``: why the screen was not planned online, the rungs
    that refused it, the highest level found and how many of each kind (the first refusal's:
    every rung was shown the same listing). Never a word of the screen; None when nothing was
    refused."""
    if not plan.refused:
        return None
    result = getattr(plan.call, "result", None)
    refusals = tuple(getattr(result, "refusals", ()) or ())
    details = [refusal.as_trace_detail() for refusal in refusals]
    order = ("NORMAL", "HIGH", "CRITICAL")
    levels = [d["level"] for d in details if d["level"] in order]
    return {
        "why": plan.refused,
        "to": [d["to"] for d in details],
        "level": max(levels, key=order.index) if levels else None,
        "kinds": details[0]["kinds"] if details else {},
    }


def describe_steps(steps: Sequence[dict[str, Any]], where: str) -> list[str]:
    """Each step in words, as the gate shows it."""
    words = []
    for step in steps:
        if step["op"] == "click":
            words.append(f"click '{step['target']}' ({step.get('kind', '').lower()}) in {where}")
        elif step["op"] == "type":
            shown = step["text"] if len(step["text"]) <= 80 else step["text"][:77] + "..."
            words.append(f'type "{shown}" into {where}')
        else:
            words.append(f"press {step['key'].title()} in {where}")
    return words
