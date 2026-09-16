"""Shared vocabularies.

Values are stored verbatim in the trace store. Never rename or repurpose a member
once traces exist; add a new member instead.
"""

import re
from enum import StrEnum


class Tier(StrEnum):
    """Which kind of executor handled the request (plan section 3)."""

    TOOL = "tool"
    ACTION = "action"
    LOCAL = "local"
    HOSTED = "hosted"
    SPECIALIST = "specialist"
    FRONTIER = "frontier"


class ResolutionPath(StrEnum):
    """How the capability was chosen (plan section 15). CACHE covers a stage-2 exit."""

    CACHE = "cache"
    TRIGGER = "trigger"
    EMBEDDING = "embedding"
    RERANK = "rerank"
    MODEL = "model"
    PLANNER = "planner"
    NONE = "none"
    CLARIFY = "clarify"  # too close to call: the person picks from the top candidates
    UNAVAILABLE = "unavailable"  # the right capability cannot run now (offline, ceiling, key)


class Sensitivity(StrEnum):
    """Sensitivity of the request content (plan section 22)."""

    NORMAL = "NORMAL"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class RetentionClass(StrEnum):
    """How long a trace is kept (plan section 22, data lifecycle)."""

    NORMAL = "NORMAL"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class SideEffectLevel(StrEnum):
    """What executing the request can change, lowest to highest (plan section 22)."""

    NONE = "NONE"
    FILESYSTEM_READ = "FILESYSTEM_READ"
    NETWORK = "NETWORK"
    FILESYSTEM_WRITE = "FILESYSTEM_WRITE"
    APP_STATE = "APP_STATE"
    IRREVERSIBLE = "IRREVERSIBLE"


FIXED_ENTRY_POINTS = frozenset({"cli", "hotkey", "api", "schedule"})
_PREFIXED_ENTRY_POINT = re.compile(r"(trigger|import):[a-z0-9][a-z0-9._-]*")


def validate_entry_point(value: str) -> str:
    """Return ``value`` if it is a valid entry point, else raise ValueError.

    Valid: ``cli``, ``hotkey``, ``api``, ``schedule``, ``trigger:<trigger id>``,
    ``import:<source>`` (bootstrap history, e.g. ``import:claude``).
    """
    if value in FIXED_ENTRY_POINTS or _PREFIXED_ENTRY_POINT.fullmatch(value):
        return value
    raise ValueError(
        f"invalid entry_point {value!r}: expected one of {sorted(FIXED_ENTRY_POINTS)}, "
        "'trigger:<id>' or 'import:<source>'"
    )
