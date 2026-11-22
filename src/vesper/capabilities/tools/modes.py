"""``mode.switch`` and ``mode.current`` (2026-11-22; core/modes.py, documents/openclaw-features.md):
the current mode changed or said, by rule. Writes only vesper's own setting; a front door bound to
a mode stays in it (that is changed only at a terminal: vesper mode bind)."""

from typing import Any

from vesper.capabilities.errors import PreconditionError


def _described(name: str | None) -> dict[str, Any]:
    from vesper.core import modes

    mode = modes.modes().get(name) if name else None
    if mode is None:
        return {"mode": "", "holds": [], "memory": "as without a mode"}
    memory = {"active": "the active project's and the global facts",
              "global": "only the global facts, no project's"}.get(
        mode.memory, f"the {mode.memory[8:]} project's facts")  # fmt: skip
    return {"mode": mode.name, "holds": list(mode.without), "memory": memory}


def _bound() -> str:
    from vesper.core import modes

    bound = modes.bindings()
    if not bound:
        return ""
    pairs = ", ".join(f"{entry} is always in {name}" for entry, name in sorted(bound.items()))
    return f" ({pairs}: vesper mode bind changes that, at a terminal.)"


def switch(name: str) -> dict[str, Any]:
    from vesper.core import modes

    wanted = None if name == "off" else name
    try:
        before = modes.use(wanted)
    except modes.ModeError as error:
        raise PreconditionError(str(error)) from error
    shown = _described(wanted)
    if wanted is None:
        said = "No mode now: every capability is offered, as before."
    else:
        held = ", ".join(shown["holds"]) or "nothing"
        said = (f"In {wanted} mode now: holding back {held}; memory: {shown['memory']}. "
                f'"switch off {wanted} mode" leaves it.')  # fmt: skip
    return {**shown, "before": before or "", "said": said + _bound(),
            "set": wanted or "off"}  # fmt: skip


def current(asked: str = "") -> dict[str, Any]:
    from vesper.core import modes

    name = modes.current()
    shown = _described(name)
    if name is None:
        said = 'No mode: every capability is offered. "switch to work mode" or "personal mode".'
    else:
        held = ", ".join(shown["holds"]) or "nothing"
        said = f"{name} mode: holding back {held}; memory: {shown['memory']}."
    return {**shown, "said": said + _bound()}
