"""Cold-start bootstrap: import past chat history as traces (plan section 29).

Imported traces carry ``is_bootstrap = 1`` and are label sources and gap evidence only:
they are excluded from every cost, latency and escalation metric.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

# Fixed namespace: the same export always yields the same trace ids, so re-importing
# (or importing overlapping exports) never creates duplicates.
ID_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/eswaroy/vesper/bootstrap")


def stable_id(*parts: str) -> str:
    return uuid.uuid5(ID_NAMESPACE, ":".join(parts)).hex


@dataclass(frozen=True, slots=True)
class ImportedToolCall:
    """A tool the assistant used while answering. Inputs and outputs are not kept."""

    name: str
    is_error: bool
    ts: float
    call_id: str


@dataclass(frozen=True, slots=True)
class ImportedRequest:
    """One user message and the answer it received, independent of the export format."""

    source: str  # "claude", later "chatgpt"
    message_id: str  # the export's own id for the user message
    conversation_id: str
    ts: float  # epoch seconds
    text: str  # the user's words, plus a note about attached file types
    answer: str | None  # text of the final reply; None if never answered
    tool_calls: tuple[ImportedToolCall, ...] = ()
    signals: Mapping[str, Any] = field(default_factory=dict)
