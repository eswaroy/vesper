"""``ui.click``, ``ui.type_text`` and ``office.new_document``: acting inside the app on screen.

The owner's request of 2026-10-03: "open excel and select a blank workbook" must work, and
vesper must work in whatever application is in front. Each is an ACTION in two phases, like
every ACTION:

- **plan (read-only)**: find the window (the app named, else the app in front, never a
  terminal), wait for it if it is still starting, and find the exact control by its name in
  the accessibility tree; the gate shows what will be pressed or typed, where;
- **apply**: find that control again (the screen may have changed) and act on it through its
  own pattern (``capabilities/actions/desktop.py``).

Nothing on disk changes, and vesper cannot take a click back: the gate says so. APP_STATE,
so CONFIRM in the spec (an APP_STATE capability may never be AUTO): typed at the prompt it
asks first, and spoken it is read back and asked about ("Go ahead?"), like every spoken action.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from vesper.capabilities.actions import desktop
from vesper.capabilities.actions.filesystem import PlanError

# The control was there when planned; by the time the person said yes the app may be redrawing.
APPLY_WAIT_S = 8.0


@dataclass(frozen=True, slots=True)
class UiChange:
    """What the gate shows. ``operation`` marks it as a change to an application, not a file.
    ``irreversible`` says why this step cannot be taken back (it may publish or send): the gate
    then always asks, and nothing pre-approves it (``publishing``)."""

    operation: str  # "click" | "type" | "new_document"
    text: str  # in words, exactly as it will be done
    irreversible: str = ""

    def describe(self) -> str:
        return self.text

    def as_dict(self) -> dict[str, str]:
        found = {"operation": self.operation, "target": self.text}
        if self.irreversible:
            found["irreversible"] = "may publish or send"
        return found


# Never auto-post (2026-10-16, feature 7; the owner: browser actions "always confirmed, never
# auto-post"). A press on a control whose name publishes, sends or pays, and Enter after typing
# in a browser or a chat application (where Enter sends what was typed), cannot be taken back:
# the gate makes them IRREVERSIBLE, so they are always asked, never covered by --yes or a
# trigger, and never confirmed by voice (the Bluesky rule: a public post is never pre-approved).
_PUBLISHING = re.compile(
    r"^(?:post|send|publish|tweet|retweet|repost|reply|comment|share|submit|upload|buy|pay"
    r"|purchase|checkout|check\s+out|donate|subscribe|place\s+(?:your\s+)?order"
    r"|confirm\s+(?:order|purchase|payment|and\s+pay)|complete\s+(?:order|purchase))\b",
    re.IGNORECASE,
)
_SENDS_ON_ENTER = frozenset({
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "teams.exe",
    "ms-teams.exe", "slack.exe", "discord.exe", "whatsapp.exe", "telegram.exe", "signal.exe",
    "outlook.exe", "olk.exe", "thunderbird.exe", "skype.exe", "zoom.exe",
})  # fmt: skip


def publishing(steps: list[dict[str, Any]], exe: str) -> list[str]:
    """For each step, why it may publish or send ("" when it does not)."""
    reasons, typed = [], False
    for step in steps:
        why = ""
        if step["op"] == "click":
            name = " ".join(str(step.get("target", "")).split())
            if _PUBLISHING.match(name):
                why = f"pressing '{name}' may publish or send, and that cannot be taken back"
        elif step["op"] == "type":
            typed = True
        elif step["op"] == "key" and step.get("key") == "enter" and typed:
            if exe in _SENDS_ON_ENTER:
                why = "pressing Enter after typing here may send it, and that cannot be taken back"
        reasons.append(why)
    return reasons


@dataclass(slots=True)
class UiPlan:
    changes: list[UiChange] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    window: Any = None  # desktop.Window, when one was found
    found: str = ""  # the control's real name

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``plan_json``: what and where, as the gate showed it."""
        return {"ui": [c.as_dict() for c in self.changes]}


def _window(app: str) -> Any:
    try:
        return desktop.wait_for_window(app)
    except desktop.DesktopError as error:
        raise PlanError(str(error)) from None


def _minimized(window: Any) -> bool:
    check = getattr(desktop.get(), "minimized", None)
    return bool(check(window)) if check is not None else False


class ClickAction:
    """``ui.click``: press the control the words name, in the app named or the app in front."""

    def __call__(self, **params: Any) -> UiPlan:
        return self.plan(**params)

    def plan(self, target: str = "", app: str = "") -> UiPlan:
        target = " ".join(str(target).split())
        if not target:
            raise PlanError("say what to click, by the name it shows on screen")
        window = _window(app)
        plan = UiPlan(params={"target": target, "app": app}, window=window)
        if _minimized(window):
            plan.found = target
            why = publishing([{"op": "click", "target": target}], window.exe)[0]
            plan.changes.append(UiChange("click", f"bring {window.describe()} to the front and "
                                                  f"click '{target}'", why))  # fmt: skip
            return plan
        try:
            control, _ = desktop.find_control(window, target)
        except desktop.DesktopError as error:
            raise PlanError(str(error)) from None
        plan.found = control.name
        kind = f" ({control.kind.lower()})" if control.kind else ""
        why = publishing([{"op": "click", "target": control.name}], window.exe)[0]
        plan.changes.append(
            UiChange("click", f"click '{control.name}'{kind} in {window.describe()}", why)
        )
        return plan

    def apply(self, plan: UiPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        desk = desktop.get()
        try:
            window = plan.window or desktop.wait_for_window(plan.params["app"])
            desk.activate(window)
            control, _ = desktop.find_control(window, plan.found or plan.params["target"],
                                              timeout=APPLY_WAIT_S)  # fmt: skip
            how = desk.invoke(window, control)
        except desktop.DesktopError as error:
            return {"planned": 1, "done": [], "skipped": [
                {"target": plan.params["target"], "reason": str(error)}]}  # fmt: skip
        return {"planned": 1, "done": [{"action": "click", "target": control.name,
                                        "kind": control.kind, "where": window.describe(),
                                        "how": how}], "skipped": []}  # fmt: skip


class TypeAction:
    """``ui.type_text``: type the person's words into the app named or the app in front."""

    def __call__(self, **params: Any) -> UiPlan:
        return self.plan(**params)

    def plan(self, text: str = "", app: str = "") -> UiPlan:
        if not str(text).strip():
            raise PlanError("say what to type")
        if len(text) > 5000:
            raise PlanError("that is more than 5,000 characters; paste it instead")
        window = _window(app)
        shown = text if len(text) <= 80 else text[:77] + "..."
        return UiPlan([UiChange("type", f"type \"{shown}\" into {window.describe()}")],
                      {"text": text, "app": app}, window)  # fmt: skip

    def apply(self, plan: UiPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        try:
            how = desktop.get().type_text(plan.window, plan.params["text"]) or "typed"
        except Exception as error:  # noqa: BLE001 - reported as what was not done
            return {"planned": 1, "done": [], "skipped": [
                {"target": "typing", "reason": f"{type(error).__name__}: {error}"}]}  # fmt: skip
        return {"planned": 1, "done": [{"action": "type", "target": plan.params["text"][:80],
                                        "where": plan.window.describe(), "how": how}],
                "skipped": []}  # fmt: skip


class NewDocumentAction:
    """``office.new_document``: a new blank workbook, document or presentation, in the app."""

    def __call__(self, **params: Any) -> UiPlan:
        return self.plan(**params)

    def plan(self, app: str = "") -> UiPlan:
        app = desktop.app_key(app or "")
        if app not in desktop.OFFICE:
            raise PlanError("say which: a blank workbook (Excel), document (Word) or "
                            "presentation (PowerPoint)")  # fmt: skip
        kind = desktop.OFFICE[app][2]
        running = desktop.working_window(app) is not None
        how = "" if running else f" (starting {app.title()})"
        return UiPlan([UiChange("new_document", f"a new blank {kind} in {app.title()}{how}")],
                      {"app": app})  # fmt: skip

    def apply(self, plan: UiPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        app = plan.params["app"]
        try:
            how = desktop.get().office_new(app)
        except Exception as error:  # noqa: BLE001 - COM and UI errors, reported as not done
            return {"planned": 1, "done": [], "skipped": [
                {"target": app, "reason": f"{type(error).__name__}: {error}"}]}  # fmt: skip
        return {"planned": 1, "done": [{"action": "new_document", "target": app, "how": how,
                                        "where": app.title()}], "skipped": []}  # fmt: skip


class ActAction:
    """``ui.act``: a short plan of clicks, typing and keys in one window, made by
    ``core/screen.py`` from the window's real controls and the person's words.

    Plan (read-only): the window must still be open, every step must be in the fixed vocabulary
    (a control's name, the person's own words, a key from ``screen.KEYS``), and the first
    control must be on screen now; later ones may appear only after the clicks before them (a
    menu's items), so they are found when acting. Apply: each step in order, each control found
    again by name; the first step that cannot be done stops the rest, and says so."""

    def __call__(self, **params: Any) -> UiPlan:
        return self.plan(**params)

    def plan(self, steps: Any = (), window: int = 0, app: str = "", say: str = "") -> UiPlan:
        from vesper.core.screen import KEYS, MAX_STEPS, describe_steps

        steps = list(steps or [])
        if not steps or len(steps) > MAX_STEPS:
            raise PlanError(f"a plan in the app has 1 to {MAX_STEPS} steps")
        for step in steps:
            op = step.get("op") if isinstance(step, dict) else None
            if op == "click" and str(step.get("target", "")).strip():
                continue
            if op == "type" and str(step.get("text", "")) and len(step["text"]) <= 5000:
                continue
            if op == "key" and step.get("key") in KEYS:
                continue
            raise PlanError(f"not a step vesper can take in an app: {step!r}")
        found = next((w for w in desktop.get().windows() if w.handle == window), None)
        if found is None:
            raise PlanError(f"the {app or 'application'} window has closed")
        first = steps[0]
        if first["op"] == "click" and not _minimized(found):
            try:
                desktop.find_control(found, first["target"], timeout=3.0)
            except desktop.DesktopError as error:
                raise PlanError(str(error)) from None
        where = found.describe()
        changes = [
            UiChange(step["op"], text, why)
            for step, text, why in zip(
                steps, describe_steps(steps, where), publishing(steps, found.exe), strict=True
            )
        ]
        if _minimized(found):
            changes.insert(0, UiChange("click", f"bring {where} to the front"))
        return UiPlan(changes, {"steps": steps, "window": window, "app": app}, found)

    def apply(self, plan: UiPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        from vesper.core.screen import KEYS

        desk = desktop.get()
        window = plan.window
        steps = plan.params["steps"]
        done: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        try:
            desk.activate(window)
        except Exception as error:  # noqa: BLE001 - reported as what was not done
            skipped.append({"target": window.describe(), "reason": f"could not bring it to the "
                                                                   f"front: {error}"})  # fmt: skip
        for index, step in enumerate(steps):
            if skipped:
                skipped.append({"target": _what(step), "reason": "an earlier step was not done"})
                continue
            try:
                if step["op"] == "click":
                    control, _ = desktop.find_control(window, step["target"], timeout=APPLY_WAIT_S)
                    how = desk.invoke(window, control)
                    done.append({"action": "click", "target": control.name, "kind": control.kind,
                                 "where": window.describe(), "how": how})  # fmt: skip
                elif step["op"] == "type":
                    how = desk.type_text(window, step["text"]) or "typed"
                    done.append({"action": "type", "target": step["text"][:80],
                                 "where": window.describe(), "how": how})  # fmt: skip
                else:
                    desk.press_key(window, KEYS[step["key"]])
                    done.append({"action": "press", "target": step["key"],
                                 "where": window.describe(), "how": "pressed"})  # fmt: skip
            except Exception as error:  # noqa: BLE001 - a control gone, an app that refused
                skipped.append({"target": _what(step),
                                "reason": f"step {index + 1}: {error}"})  # fmt: skip
        return {"planned": len(steps), "done": done, "skipped": skipped}


def _what(step: dict[str, Any]) -> str:
    return str(step.get("target") or step.get("text") or step.get("key") or step.get("op"))


click = ClickAction()
type_text = TypeAction()
new_document = NewDocumentAction()
act = ActAction()
