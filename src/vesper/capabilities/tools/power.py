"""``system.power_status`` — whether the laptop is on battery, and how much charge is left.

The answer to "what is my battery percentage?" that vesper used to lack: it said "I cannot
check your laptop battery level yet", from a model that could not check anything. Windows
already keeps this number, and ``core/power.py`` reads it in one call for the confirmation gate.
This capability is only that read, put in words: a rule, not a model (invariant 3), changing
nothing (side effects NONE), and refusing honestly when Windows cannot say.
"""

from typing import Any

from vesper.capabilities.errors import PreconditionError


def describe(status: Any) -> dict[str, Any]:
    """The answer for a ``PowerStatus``: what the person is told, and the fields behind it."""
    if status.on_battery:
        if status.percent is None:
            say = "The laptop is running on battery, and Windows does not report a charge level."
        else:
            say = f"The laptop is running on battery, with {status.percent}% charge left."
    elif status.percent is None:
        say = "The laptop is plugged in, and Windows reports no battery."
    else:
        say = f"The laptop is plugged in, and the battery is at {status.percent}%."
    return {
        "on_battery": bool(status.on_battery),
        "plugged_in": not status.on_battery,
        "percent": status.percent,
        "say": say,
    }


def power_status(request: str = "", read=None) -> dict[str, Any]:
    """The laptop's power state now. ``read`` exists for tests; the default is Windows' own."""
    from vesper.core import power

    status = (read or power.read)()
    if status is None:
        raise PreconditionError(
            "Windows did not report the power state, so vesper cannot say what the battery is"
        )
    return describe(status)
