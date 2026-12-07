"""The stronger model for hard requests (top-tier B6; documents/stronger-model.md).

The owner's Q2 (2026-11-27): a paid model with a low hard cap, NORMAL content only, the provider
chosen by measurement, its key the owner's to store. Two parts, both rules, no model:

- **The words** (``read``): a request that asks vesper to think hard, carefully, deeply or step
  by step, to think it through, to take its time, or to use its best model, at its start ("think
  hard: ...", "take your time and compare ...", "think carefully about ...") or at its end
  ("..., think step by step"). The router sends such a request to a model when what is left is a
  question, a request for text or a topic to think about (``core/router.THINK_REASON``); the cue
  alone read as an instruction before, so it went to the wish list. Nothing that writes, changes
  or sends is ever routed by it.
- **The owner's choice** (``choose``, ``chosen``, ``clear``): which paid candidate answers such a
  request first, kept in ``data/models/strong.json``, typed only (``vesper models strong
  NAME|off``), refused without the candidate's key in the vault. Until one is chosen, asking to
  think hard reaches the free ladder like any question.

When both hold, ``orchestrator.run_request(strong=)`` asks the chosen model first and the ladder
after it, from a person's own front door only, online, for words at NORMAL; the governor's caps
($20 a month, $0.15 a request) bound every call it makes, and its answers are never cached.
"""

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from vesper.core.provider_config import PROVIDERS, ProviderConfig

# The paid candidates (core/provider_config.py), none in the ladder; measurement picks one.
CANDIDATES: tuple[str, ...] = ("gemini-paid", "openai", "anthropic")

_CUE = (
    r"(?:(?:think|reason)\s+(?:(?:really|very|extra|super|long\s+and)\s+)?"
    r"(?:hard(?:er)?|carefully|deeply)"
    r"|(?:think|reason|work)\s+(?:it|this|that)\s+(?:all\s+)?through"
    r"|(?:think|reason)\s+(?:it\s+)?step[\s-]+by[\s-]+step"
    r"|take\s+your\s+time"
    r"|use\s+(?:your\s+)?(?:very\s+)?(?:best|strongest|smartest|most\s+capable|biggest)\s+model)"
    r"(?:\s+(?:before\s+(?:you\s+)?(?:answer|reply|respond)(?:ing)?|please))?"
)
_LEADING = re.compile(
    rf"^{_CUE}"
    r"(?:\s+(?:about|on)\s+(?P<topic>\S.*)"
    r"|\s*[:;,.]\s*(?P<clause>\S.*)"
    r"|\s+[-–—]+\s*(?P<dashed>\S.*)"
    r"|\s+(?:and\s+then|and|then)\s+(?P<joined>\S.*)"
    r"|\s+to\s+(?P<purpose>\S.*))$",
    re.IGNORECASE | re.DOTALL,
)
_TRAILING = re.compile(
    rf"^(?P<rest>\S.*?)(?P<sep>\s*[:;,.!?]\s*|\s+[-–—]+\s*|\s+and\s+)"
    rf"(?:(?:and|please|but|so)\s+)*{_CUE}(?:\s+about\s+(?:it|this|that))?\s*[.!]*$",
    re.IGNORECASE | re.DOTALL,
)
_WORD = re.compile(r"[^\W_]", re.UNICODE)


@dataclass(frozen=True, slots=True)
class Asked:
    """A request that asks vesper to think hard, without the words that ask it."""

    rest: str
    # True: ``rest`` is a clause of its own, whose mood the router reads (a question, a request
    # for text, or an instruction it never routes); False: a topic to think about ("about X").
    clause: bool


def read(text: str) -> Asked | None:
    """The request without its "think hard" words, or None when it has none, or nothing else."""
    if not text:
        return None
    from vesper.core.parameters import courteous

    words = courteous(text).strip()
    found = _LEADING.match(words)
    if found is not None:
        if found["topic"] is not None:
            return _asked(found["topic"], clause=False)
        rest = found["clause"] or found["dashed"] or found["joined"] or found["purpose"]
        return _asked(rest, clause=True)
    found = _TRAILING.match(words)
    if found is not None:
        question = "?" if found["sep"].strip() == "?" else ""
        return _asked(found["rest"] + question, clause=True)
    return None


def asked(text: str) -> bool:
    """Whether the words ask vesper to think hard about something."""
    return read(text) is not None


def _asked(rest: str, *, clause: bool) -> Asked | None:
    rest = rest.strip()
    return Asked(rest, clause) if _WORD.search(rest) else None


def first(strong: ProviderConfig, ladder: Sequence[ProviderConfig]) -> tuple[ProviderConfig, ...]:
    """The stronger model, then the ladder as it was (never twice)."""
    return (strong, *(config for config in ladder if config.name != strong.name))


# ------------------------------------------------------------------ the owner's choice
class StrongModelError(ValueError):
    """A choice that cannot be kept: not a candidate, or its key is not stored."""


def default_path() -> Path:
    from vesper.memory.traces import default_db_path

    return default_db_path().parent / "models" / "strong.json"


def chosen(path: Path | None = None) -> ProviderConfig | None:
    """The stronger model the owner chose, or None: none chosen, switched off, or a file this
    code did not write (read each time a request is made: one small file)."""
    try:
        data = json.loads((path or default_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    name = data.get("provider") if isinstance(data, dict) else None
    return PROVIDERS[name] if name in CANDIDATES else None


def choose(
    name: str, *, has_secret: Callable[[str], bool], path: Path | None = None
) -> ProviderConfig:
    """Keep ``name`` as the stronger model. Typed by the owner only (`vesper models strong NAME`):
    a candidate whose key is already in the vault, else refused with what to do."""
    if name not in CANDIDATES:
        raise StrongModelError(
            f"{name!r} is not one of the stronger models: {', '.join(CANDIDATES)}"
        )
    config = PROVIDERS[name]
    if not has_secret(config.secret_name):
        raise StrongModelError(
            f"no key is stored for {config.label}: store one with `vesper secrets set "
            f"{config.secret_name}`, then choose it again"
        )
    _write({"provider": name}, path or default_path())
    return config


def clear(path: Path | None = None) -> bool:
    """Switch the stronger model off; whether one was chosen."""
    path = path or default_path()
    was = chosen(path) is not None
    if was:
        _write({"provider": None}, path)
    return was


def _write(data: dict[str, object], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(path)
