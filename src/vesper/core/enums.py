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
    SESSION = "session"  # "do it again": the session's last request, not the resolver (Phase 4)


class Route(StrEnum):
    """What the router decided to do with a request (trace column ``route``, migration 6).

    Phase 3's question is exactly this choice, and ``propensity`` is the probability of it.
    ``tier`` says which executor *ran*; ``route`` says what was *decided*, which is recorded
    even when nothing ran (a model answer refused by the egress gate is still route MODEL).
    """

    TOOL = "tool"  # a deterministic capability
    ACTION = "action"  # a capability that changes the person's files or applications
    COMPOSITE = "composite"  # a named chain of capabilities
    MODEL = "model"  # a plain model answer: a question or a request for text
    CACHE = "cache"  # an earlier model answer served again (stage 2)
    CLARIFY = "clarify"  # capabilities too close to call: the person picks
    WISH = "wish"  # an instruction nothing here does: noted on the wish list, never a model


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


class Outcome(StrEnum):
    """How a request ended (trace column ``outcome``, schema migration 4).

    ``error`` holds real failures only. "Nothing here does that", "I need more", a dry
    run and a refusal at the confirmation gate are designed outcomes, not failures, and
    a metric computed as ``error IS NOT NULL`` must not count them.
    """

    EXECUTED = "executed"  # ran and verified
    FAILED = "failed"  # tried to run and did not work: `error` says why
    NEEDS_INPUT = "needs_input"  # a parameter or a destination is missing: a question
    AMBIGUOUS = "ambiguous"  # capabilities too close to choose between
    NO_CAPABILITY = "no_capability"
    UNAVAILABLE = "unavailable"  # the right capability cannot run now
    DRY_RUN = "dry_run"  # decided and stopped on purpose
    DECLINED = "declined"  # the person said no at the confirmation gate
    ANSWERED = "answered"  # vesper ask: a model answered
    BLOCKED = "blocked"  # vesper ask: the egress gate refused to send
    CANCELLED = "cancelled"  # the person interrupted
    UNDONE = "undone"  # vesper undo: everything put back
    PARTLY_UNDONE = "partly_undone"  # vesper undo: some changes could not be put back
    NOTHING_TO_DO = "nothing_to_do"  # vesper undo, or an ACTION whose plan changes nothing
    # W03: an ACTION stopped mid-way (a crash, a kill, Ctrl+C): its row is written when it is
    # recovered, with what was read back in decision_detail.recovery
    INTERRUPTED = "interrupted"
    # W03: asked again after such a stop, and found already made: nothing was done again
    RECOVERED = "recovered"


# One front door, several surfaces (plan Revision 4, section 0.6): every surface hands its
# request to the same path and only says where it came from. `shell` is the interactive
# `vesper` prompt (Phase 2); `voice` is Phase 4's wake word and speech input. `ui` and
# `ui_voice` are the local web page (`vesper ui`, 2026-10-04): a request typed there, and one
# spoken into it and transcribed on this machine (documents/ui-frontend-decision.md).
# `ui_remote` is that page typed into on the owner's paired phone, through their own tailnet
# (2026-10-18, api/remote.py: off until the owner switches it on), and `ui_remote_voice` that
# phone's push-to-talk, heard on the laptop (2026-10-19, api/talk.py: off until the owner types
# `vesper remote voice on`). `signal` is the owner's own Note to Self in Signal, read on the laptop
# (2026-11-22, core/signalchannel.py: off until the owner types `vesper signal on`). `telegram` is
# the owner's own private chat with their own bot (2026-12-07, core/telegramchannel.py: off until
# the owner types `vesper telegram on`), and `telegram_voice` a voice note sent there.
# `demo` is `vesper demo`, the guided tour (2026-12-13, cli/demo.py): a person at a terminal
# answers its questions, but its requests are vesper showing itself, never use. They are kept in
# the tour's own stores, never the owner's, and the entry point is in TOURS, so no list of a
# person's requests (eval/holdout.PERSON, eval/metrics.PERSON, core/feedback.PERSON) names it.
FIXED_ENTRY_POINTS = frozenset(
    {"cli", "shell", "voice", "hotkey", "api", "schedule", "ui", "ui_voice", "ui_remote",
     "ui_remote_voice", "mcp", "signal", "telegram", "telegram_voice", "vscode", "eval", "demo"}
)  # fmt: skip
TOURS = frozenset({"demo"})
_PREFIXED_ENTRY_POINT = re.compile(r"(trigger|import):[a-z0-9][a-z0-9._-]*")


def validate_entry_point(value: str) -> str:
    """Return ``value`` if it is a valid entry point, else raise ValueError.

    Valid: ``cli``, ``shell``, ``voice``, ``hotkey``, ``api``, ``schedule``, ``ui``, ``ui_voice``,
    ``ui_remote``, ``ui_remote_voice``, ``mcp``, ``signal``, ``telegram``, ``telegram_voice``,
    ``vscode``, ``eval``, ``demo``, ``trigger:<trigger id>`` and
    ``import:<source>`` (bootstrap history, e.g. ``import:claude``).
    """
    if value in FIXED_ENTRY_POINTS or _PREFIXED_ENTRY_POINT.fullmatch(value):
        return value
    raise ValueError(
        f"invalid entry_point {value!r}: expected one of {sorted(FIXED_ENTRY_POINTS)}, "
        "'trigger:<id>' or 'import:<source>'"
    )
