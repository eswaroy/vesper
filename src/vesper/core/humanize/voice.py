"""Your voice, from samples you choose (P8). Numbers and common words only: no sentence is kept."""

import json
import re
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_CONTRACTION = re.compile(r"\b\w+'(?:s|t|re|ve|ll|d|m)\b", re.IGNORECASE)
_PASSIVE = re.compile(r"\b(?:is|are|was|were|been|being|be)\s+\w+ed\b", re.IGNORECASE)
_WORD = re.compile(r"[a-z][a-z'-]+")
MIN_USES = 3


def path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "humanize" / "voice.json"


def profile(texts: Iterable[str]) -> dict[str, Any]:
    joined = "\n".join(texts)
    words = joined.split()
    if not words:
        return {}
    sentences = [s for s in _SENTENCE.split(joined) if s.strip()]
    counts = Counter(_WORD.findall(joined.lower()))
    per_1000 = 1000 / len(words)
    return {
        "samples_words": len(words),
        "sentence_words": round(len(words) / max(1, len(sentences))),
        "contractions": len(_CONTRACTION.findall(joined)) * per_1000 >= 5,
        "em_dash_per_1000": round(joined.count("—") * per_1000, 2),
        "passive_per_1000": round(len(_PASSIVE.findall(joined)) * per_1000, 2),
        "uses": sorted(word for word, n in counts.items() if n >= MIN_USES),
    }


def save(found: dict[str, Any]) -> None:
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp")
    staged.write_text(json.dumps(found), encoding="utf-8")
    staged.replace(target)


def load() -> dict[str, Any] | None:
    try:
        return json.loads(path().read_text(encoding="utf-8")) or None
    except (OSError, ValueError):
        return None


def clear() -> bool:
    from send2trash import send2trash

    if not path().is_file():
        return False
    send2trash(str(path()))
    return True
