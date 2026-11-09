"""Reading a passage for tells (P8): rules only, nothing changes here."""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

BANK = Path(__file__).parent.parent / "banks" / "tells.yaml"
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\[])")


@dataclass(frozen=True, slots=True)
class Tell:
    id: str
    group: str
    pattern: re.Pattern[str]
    fix: str | None
    weak: bool


@dataclass(frozen=True, slots=True)
class Hit:
    tell: Tell
    start: int
    end: int
    text: str


@lru_cache(maxsize=1)
def catalogue() -> tuple[Tell, ...]:
    data = yaml.safe_load(BANK.read_text(encoding="utf-8"))
    return tuple(
        Tell(
            t["id"],
            t["group"],
            re.compile(t["pattern"], re.IGNORECASE | re.MULTILINE),
            t.get("fix"),
            bool(t.get("weak")),
        )  # fmt: skip
        for t in data["tells"]
    )


def sentences(text: str) -> list[tuple[int, int]]:
    """Each sentence's start and end in ``text``."""
    spans: list[tuple[int, int]] = []
    position = 0
    for found in _SENTENCE.finditer(text):
        spans.append((position, found.start()))
        position = found.end()
    if position < len(text):
        spans.append((position, len(text)))
    return spans


def _allowed(hit_text: str, voice: Any) -> bool:
    """Your voice overrides the list: what you write yourself is not a tell."""
    if voice is None:
        return False
    words = {w.lower() for w in re.findall(r"[a-zA-Z'-]+", hit_text)}
    return bool(words) and words <= set(voice.get("uses", ()))


def lint(text: str, *, voice: Any = None) -> list[Hit]:
    """The tells in ``text``. A weak one counts only beside another weak one in its sentence."""
    spans = sentences(text)
    found: list[Hit] = []
    for tell in catalogue():
        if tell.group == "dash" and voice is not None and voice.get("em_dash_per_1000", 0) >= 1:
            continue
        for sentence_start, sentence_end in spans:
            piece = text[sentence_start:sentence_end]
            for match in tell.pattern.finditer(piece):
                value = match.group(0)
                if not _allowed(value, voice):
                    found.append(Hit(tell, sentence_start + match.start(),
                                     sentence_start + match.end(), value))  # fmt: skip
    kept = []
    for hit in found:
        if not hit.tell.weak:
            kept.append(hit)
            continue
        here = next(s for s in spans if s[0] <= hit.start < max(s[1], s[0] + 1))
        beside = {
            other.tell.id
            for other in found
            if other.tell.weak and here[0] <= other.start < here[1] and other.tell.id != hit.tell.id
        }
        if beside:
            kept.append(hit)
    return sorted(kept, key=lambda hit: hit.start)


def density(hits: int, text: str) -> float:
    """Tells per 1,000 words."""
    words = len(text.split())
    return round(hits * 1000 / words, 2) if words else 0.0
