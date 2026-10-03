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

from dataclasses import dataclass, field
from typing import Any

from vesper.capabilities.actions import desktop
from vesper.capabilities.actions.filesystem import PlanError

# The control was there when planned; by the time the person said yes the app may be redrawing.
APPLY_WAIT_S = 8.0


@dataclass(frozen=True, slots=True)
class UiChange:
    """What the gate shows. ``operation`` marks it as a change to an application, not a file."""

    operation: str  # "click" | "type" | "new_document"
    text: str  # in words, exactly as it will be done

    def describe(self) -> str:
        return self.text

    def as_dict(self) -> dict[str, str]:
        return {"operation": self.operation, "target": self.text}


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
            plan.changes.append(UiChange("click", f"bring {window.describe()} to the front and "
                                                  f"click '{target}'"))  # fmt: skip
            return plan
        try:
            control, _ = desktop.find_control(window, target)
        except desktop.DesktopError as error:
            raise PlanError(str(error)) from None
        plan.found = control.name
        kind = f" ({control.kind.lower()})" if control.kind else ""
        plan.changes.append(
            UiChange("click", f"click '{control.name}'{kind} in {window.describe()}")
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
            desktop.get().type_text(plan.window, plan.params["text"])
        except Exception as error:  # noqa: BLE001 - reported as what was not done
            return {"planned": 1, "done": [], "skipped": [
                {"target": "typing", "reason": f"{type(error).__name__}: {error}"}]}  # fmt: skip
        return {"planned": 1, "done": [{"action": "type", "target": plan.params["text"][:80],
                                        "where": plan.window.describe(), "how": "typed"}],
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


click = ClickAction()
type_text = TypeAction()
new_document = NewDocumentAction()
