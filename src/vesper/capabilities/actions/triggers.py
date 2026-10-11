"""Trigger control in words (2026-10-10, the owner's request).

The record: ``documents/capability-expansion.md``, its last section.

"pause my triggers", "turn my triggers back on", "enable the downloads trigger", "turn off the
weekly health check", "automate the downloads trigger", "stop automating it". Until now these
were terminal commands only (``vesper triggers pause | resume | enable | disable | promote |
demote``), and nothing in the registry reached them. Each is an ACTION here, through the
ordinary resolver and gate (invariant 4), planned read-only and applied once:

- **Each writes only vesper's own trigger state** (``data/triggers/``: the kill-switch file, a
  row of ``trigger_state``), never a person's file, and is reversed by its opposite, as
  ``app.forget`` and ``app.allow`` are. Nothing is journalled; the gate says how to take it back
  in words (each change's own ``undo`` sentence), never promising ``vesper undo``.
- **Never easier than the terminal**: the commands ask nothing; each of these asks (CONFIRM),
  and ``triggers.promote`` is ALWAYS_CONFIRM (the owner's answer, 2026-10-10: a promotion is
  confirmed by a typed yes only; a spoken yes never promotes).
- **Promotion is earned, by the same rule as the terminal's** (``triggers/promotion.py``, one
  function both call) and refused for an IRREVERSIBLE or ALWAYS_CONFIRM capability in AUTO by
  ``triggers/spec.check_against``, which the bus runs again at every firing. A refusal is said
  in the plan, with what is still needed.
- **A folder is never guessed**: a watched-folder trigger is enabled on the folder the words
  name, else the one already recorded for it, else its spec's own; a spec that says ``ask`` and
  no folder named is a question.
"""

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import PlanError

SAID_NO_TRIGGER = (
    'say which trigger ("the downloads trigger"); "what triggers do I have" lists them'
)


@dataclass(frozen=True, slots=True)
class TriggerChange:
    """One change to vesper's own trigger state, as the gate shows it."""

    what: str
    undo: str
    effect: str = "it changes what vesper's triggers may do while you are away"
    operation: str = "set"

    @property
    def target(self) -> Path:  # the gate's lists read ``describe``; this keeps the shape whole
        from vesper.triggers.store import default_triggers_dir

        return default_triggers_dir()

    def describe(self) -> str:
        return self.what

    def as_dict(self) -> dict[str, str]:
        return {"operation": self.operation, "what": self.what}


@dataclass(slots=True)
class TriggerPlan:
    """What will change; nothing has changed yet. ``changes`` is empty when there is nothing
    to do (already paused, already enabled...): the request then ends ``nothing_to_do``."""

    action: str  # pause | resume | enable | disable | promote | demote
    trigger: str = ""  # empty for pause and resume: every trigger
    before: dict[str, Any] = field(default_factory=dict)
    after: dict[str, Any] = field(default_factory=dict)
    changes: tuple[TriggerChange, ...] = ()
    said: str = ""  # what the result says, in one sentence

    def as_trace_detail(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "trigger": self.trigger,
            "before": dict(self.before),
            "after": dict(self.after),
            "changes": [c.as_dict() for c in self.changes],
        }


# ------------------------------------------------------------------ helpers
def _store() -> Any:
    from vesper.triggers.store import TriggerStore

    return TriggerStore()


@lru_cache(maxsize=1)
def _trigger_specs() -> tuple[tuple[Any, ...], tuple[str, ...]]:
    """The trigger specs, read once per process: they are files in the package, and a new one is
    loaded at the next start, as the registry's specs are (measured: ~30 ms a read)."""
    from vesper.triggers.spec import load_triggers

    specs, problems = load_triggers()
    return tuple(specs), tuple(problems)


def _spec(trigger: str) -> Any:
    specs, problems = _trigger_specs()
    if problems:
        raise PlanError("the trigger specs cannot be used: " + "; ".join(problems))
    found = next((spec for spec in specs if spec.id == trigger), None)
    if found is None:
        raise PlanError(f"there is no trigger {trigger!r}; " + SAID_NO_TRIGGER.split("; ", 1)[1])
    return found


def _enabled(spec: Any, store: Any) -> bool:
    state = store.state(spec.id)
    return spec.enabled if state.enabled is None else bool(state.enabled)


def _level(spec: Any, store: Any) -> Any:
    from vesper.triggers.spec import Autonomy

    return Autonomy(store.state(spec.id).autonomy or spec.autonomy)


@lru_cache(maxsize=1)
def _capabilities() -> Any:
    """What ``check_against`` reads (each capability's class, level and confirmation), from the
    specs themselves: no embedder, nothing else loaded. Read once per process, as the registry
    reads them (measured: ~500 ms to parse every spec, which a promotion's plan paid each time)."""
    from types import SimpleNamespace

    from vesper.capabilities.loader import load_specs

    return SimpleNamespace(by_id={spec.id: spec for spec in load_specs()})


class _TriggerAction:
    """An ACTION handler: calling it plans (read-only), ``apply`` makes exactly that plan."""

    def __call__(self, **params: Any) -> TriggerPlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> TriggerPlan:  # pragma: no cover - each subclass's own
        raise NotImplementedError

    def apply(self, plan: TriggerPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        if plan.changes:
            self._make(plan, _store(), trace_id)
        return {
            "action": plan.action,
            "trigger": plan.trigger,
            "after": dict(plan.after),
            "said": plan.said,
        }

    def _make(self, plan: TriggerPlan, store: Any, trace_id: str) -> None:  # pragma: no cover
        raise NotImplementedError


# ------------------------------------------------------------------ the kill switch
class PauseAction(_TriggerAction):
    """``triggers.pause``: every trigger stops firing (the kill switch, as ``vesper triggers
    pause`` and the tray's menu set it). The safe direction, still asked."""

    def plan(self, **params: Any) -> TriggerPlan:
        paused = _store().paused()
        if paused:
            return TriggerPlan(
                "pause",
                before={"paused": True},
                after={"paused": True},
                said="Every trigger is already paused.",
            )
        change = TriggerChange(
            "pause every trigger: none fires until you resume them",
            undo='say "resume my triggers" (or vesper triggers resume)',
        )
        return TriggerPlan(
            "pause",
            before={"paused": False},
            after={"paused": True},
            changes=(change,),
            said="Paused: no trigger fires until you resume them.",
        )

    def _make(self, plan: TriggerPlan, store: Any, trace_id: str) -> None:
        store.pause(f"a request ({trace_id[:8]})")


class ResumeAction(_TriggerAction):
    """``triggers.resume``: the kill switch off; enabled triggers fire again."""

    def plan(self, **params: Any) -> TriggerPlan:
        if not _store().paused():
            return TriggerPlan(
                "resume",
                before={"paused": False},
                after={"paused": False},
                said="The triggers were not paused.",
            )
        change = TriggerChange(
            "resume the triggers: the enabled ones fire again",
            undo='say "pause my triggers" (or vesper triggers pause)',
        )
        return TriggerPlan(
            "resume",
            before={"paused": True},
            after={"paused": False},
            changes=(change,),
            said="Resumed: the enabled triggers fire again.",
        )

    def _make(self, plan: TriggerPlan, store: Any, trace_id: str) -> None:
        store.resume()


pause_triggers = PauseAction()
resume_triggers = ResumeAction()


# ------------------------------------------------------------------ one trigger
class EnableAction(_TriggerAction):
    """``triggers.enable``: one trigger starts firing (at its current autonomy level) while
    vesper runs. A watched folder is the one named, else the one recorded, else the spec's."""

    def plan(self, trigger: str = "", **params: Any) -> TriggerPlan:
        if not trigger:
            raise PlanError(SAID_NO_TRIGGER)
        spec, store = _spec(trigger), _store()
        if spec.planned:
            raise PlanError(f"{spec.id} is planned, not built: {spec.planned_reason}")
        level = _level(spec, store)
        path = None
        if str(spec.source) == "FILE_WATCH":
            # The folder is never read from words (never guess a path): the one recorded for it,
            # else the spec's own (a Windows known folder), else the owner types it.
            from vesper.triggers.watchers import WatchRefused, folder_for, watchable

            given = folder_for(spec, store)
            if not given:
                raise PlanError(
                    f"{spec.id} watches a folder you choose: type vesper triggers "
                    f"enable {spec.id} --path <the folder>"
                )
            try:
                path = str(watchable(Path(given)))
            except WatchRefused as error:
                raise PlanError(str(error)) from None
        state = store.state(spec.id)
        before = {"enabled": _enabled(spec, store), "autonomy": str(level), "folder": state.path}
        after = {**before, "enabled": True, "folder": path or before["folder"]}
        if before["enabled"] and after["folder"] == before["folder"]:
            return TriggerPlan(
                "enable", spec.id, before, after, said=f"{spec.id} is already enabled."
            )
        where = f" on {path}" if path else ""
        does = {
            "NOTIFY_ONLY": "it says what it would do and does nothing",
            "CONFIRM": "it proposes, and you approve",
        }.get(str(level), "it runs on its own")
        change = TriggerChange(
            f"enable {spec.id}{where} ({spec.description}), at {level}: {does}",
            undo=f'say "disable the {spec.id} trigger" (or vesper triggers disable {spec.id})',
        )
        return TriggerPlan(
            "enable",
            spec.id,
            before,
            after,
            (change,),
            said=f"{spec.id} enabled{where}, at {level}.",
        )

    def _make(self, plan: TriggerPlan, store: Any, trace_id: str) -> None:
        changes: dict[str, Any] = {"enabled": True}
        if plan.after.get("folder"):
            changes["path"] = plan.after["folder"]
        store.set_state(plan.trigger, **changes)


class DisableAction(_TriggerAction):
    """``triggers.disable``: one trigger stops firing; its record and level are kept."""

    def plan(self, trigger: str = "", **params: Any) -> TriggerPlan:
        if not trigger:
            raise PlanError(SAID_NO_TRIGGER)
        spec, store = _spec(trigger), _store()
        before = {"enabled": _enabled(spec, store), "autonomy": str(_level(spec, store))}
        after = {**before, "enabled": False}
        if not before["enabled"]:
            return TriggerPlan(
                "disable", spec.id, before, after, said=f"{spec.id} is already disabled."
            )
        change = TriggerChange(
            f"disable {spec.id} ({spec.description}): it stops firing",
            undo=f'say "enable the {spec.id} trigger" (or vesper triggers enable {spec.id})',
        )
        return TriggerPlan(
            "disable", spec.id, before, after, (change,), said=f"{spec.id} disabled."
        )

    def _make(self, plan: TriggerPlan, store: Any, trace_id: str) -> None:
        store.set_state(plan.trigger, enabled=False)


class PromoteAction(_TriggerAction):
    """``triggers.promote``: one step up NOTIFY_ONLY -> CONFIRM -> AUTO, only when earned:
    the record by ``triggers/promotion.py`` (the terminal's own rule) and, for AUTO, the
    capability by ``spec.check_against``. Not earned is a refusal that says what is missing."""

    def plan(self, trigger: str = "", **params: Any) -> TriggerPlan:
        from vesper.triggers import promotion
        from vesper.triggers.spec import LADDER, check_against

        if not trigger:
            raise PlanError(SAID_NO_TRIGGER)
        spec, store = _spec(trigger), _store()
        current = _level(spec, store)
        index = LADDER.index(current)
        before = {"autonomy": str(current)}
        if index == len(LADDER) - 1:
            return TriggerPlan(
                "promote",
                spec.id,
                before,
                before,
                said=f"{spec.id} already runs on its own (AUTO).",
            )
        if spec.action.ui:
            raise PlanError(
                f"{spec.id} opens a window for you and runs nothing itself: there is "
                "nothing to promote"
            )
        target = LADDER[index + 1]
        refusal = promotion.record(spec.id, store, current).refusal()
        if refusal:
            raise PlanError(f"{spec.id} has not earned it yet: {refusal}")
        problems = check_against(spec, _capabilities(), target)
        if problems:
            raise PlanError("; ".join(problems))
        what = (
            "it will propose, and you approve each one"
            if str(target) == "CONFIRM"
            else "it will run on its own, pre-approved only for what --yes may cover"
        )
        change = TriggerChange(
            f"promote {spec.id} from {current} to {target}: {what}",
            undo=f'say "demote the {spec.id} trigger" (or vesper triggers demote {spec.id})',
            effect="it lets a trigger do more while you are away",
        )
        return TriggerPlan(
            "promote",
            spec.id,
            before,
            {"autonomy": str(target)},
            (change,),
            said=f"{spec.id}: {current} -> {target}. Any undo or refusal is a reason to demote it.",
        )

    def _make(self, plan: TriggerPlan, store: Any, trace_id: str) -> None:
        store.set_state(plan.trigger, autonomy=plan.after["autonomy"])


class DemoteAction(_TriggerAction):
    """``triggers.demote``: one step down; the safe direction, still asked."""

    def plan(self, trigger: str = "", **params: Any) -> TriggerPlan:
        from vesper.triggers.spec import LADDER

        if not trigger:
            raise PlanError(SAID_NO_TRIGGER)
        spec, store = _spec(trigger), _store()
        current = _level(spec, store)
        index = LADDER.index(current)
        before = {"autonomy": str(current)}
        if index == 0:
            return TriggerPlan(
                "demote", spec.id, before, before, said=f"{spec.id} is already NOTIFY_ONLY."
            )
        target = LADDER[index - 1]
        change = TriggerChange(
            f"demote {spec.id} from {current} to {target}",
            undo=f"promoting it again needs its record at {target} (vesper triggers promote "
            f"{spec.id})",
            effect="it lets a trigger do less while you are away",
        )
        return TriggerPlan(
            "demote",
            spec.id,
            before,
            {"autonomy": str(target)},
            (change,),
            said=f"{spec.id}: {current} -> {target}.",
        )

    def _make(self, plan: TriggerPlan, store: Any, trace_id: str) -> None:
        store.set_state(plan.trigger, autonomy=plan.after["autonomy"])


enable_trigger = EnableAction()
disable_trigger = DisableAction()
promote_trigger = PromoteAction()
demote_trigger = DemoteAction()
