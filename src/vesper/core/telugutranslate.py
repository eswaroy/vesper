"""Telugu read by a translator, admitted only by the owner (top-tier E5).

``vesper voice telugu [review|translate on|off]``; the record is documents/telugu-reading.md.

Today Telugu is read by rules (``core/telugu.py``); words they cannot read stay in Telugu, and
nothing runs or answers from them (W12). IndicTrans2 (``core/indictrans.py``, on this machine)
reads them well enough to measure: on the building session's own slice, not native-reviewed,
52 of 64 readings were decided as their English, 0 wrong dispatches after two routing fixes it
found (``vesper eval --telugu``). That is not the plan's gate, so the translator is **off**:

- ``vesper voice telugu review`` (the owner, at a terminal) marks each slice entry right, wrong or
  unnatural: ids and marks only, in ``data/voice/telugu-review.json``, tied to the words reviewed;
- ``vesper voice telugu translate on`` runs the bench then and refuses unless the whole slice is
  reviewed and, on the entries marked right, no reading dispatches what was not meant and at least
  ``ADMIT_RIGHT`` of them are read right.

While on, a request the rules could not read is translated; the English is read back before
anything runs (every Telugu request is), every dispatch asks as any spoken one does, and the
request is held at HIGH at least (``floored``): nothing it says goes to a hosted model. "I have
sugar, what food should I eat?" read a Telugu speaker's diabetes as sugar, and the gate let it pass
as NORMAL.
"""

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SETTING = "telugu_translate"
READ = "translated"  # speech.Heard.read, and decision_detail.heard.read, for a translated reading
ADMIT_RIGHT = 0.8
MARKS = ("right", "wrong", "unnatural")


def review_path() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "voice" / "telugu-review.json"


def digest(entries: list[Any]) -> str:
    """What the owner reviewed: each entry's id, Telugu and English. The bench's own labels (the
    words a reading must keep, the capability meant) may change without a new review."""
    joined = "\n".join(f"{e.id}\t{e.telugu}\t{e.english}" for e in entries)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class Review:
    digest: str
    marks: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        wrong = sorted(set(self.marks.values()) - set(MARKS))
        if wrong:
            raise ValueError(f"a mark is one of {', '.join(MARKS)}, not {', '.join(wrong)}")


def load_review() -> Review | None:
    try:
        data = json.loads(review_path().read_text(encoding="utf-8"))
        return Review(str(data["digest"]), {str(k): str(v) for k, v in data["marks"].items()})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def save_review(review: Review) -> None:
    path = review_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"digest": review.digest, "marks": dict(sorted(review.marks.items()))}
    path.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8", newline="\n")


def unmarked(entries: list[Any], review: Review | None) -> list[str]:
    """The entries the owner has not marked; all of them when the review was of other words."""
    if review is None or review.digest != digest(entries):
        return [e.id for e in entries]
    return [e.id for e in entries if e.id not in review.marks]


@dataclass(frozen=True, slots=True)
class Admission:
    passed: bool
    reasons: tuple[str, ...]
    judged: int  # the entries the owner marked right
    right: int
    wrong_dispatch: int
    privacy_lost: int


def admission(entries: list[Any], review: Review | None, rows: list[Any]) -> Admission:
    """The gate: the whole slice reviewed; on what the owner marked right, no wrong dispatch and
    at least ``ADMIT_RIGHT`` read right. A lost privacy is counted and said: the floor holds such
    a request on this machine whatever its words."""
    left = unmarked(entries, review)
    if left:
        done = len(entries) - len(left)
        return Admission(False, (f"reviewed {done} of {len(entries)}: `vesper voice telugu review` "
                                 "first",), 0, 0, 0, 0)  # fmt: skip
    assert review is not None  # noqa: S101 - unmarked() said every entry is marked
    judged = [r for r in rows if review.marks.get(r.id) == "right"]
    right = sum(r.right for r in judged)
    wrong = sum(r.wrong_dispatch for r in judged)
    reasons = []
    if not judged:
        reasons.append("no entry is marked right")
    if wrong:
        reasons.append(f"{wrong} wrong dispatch{'es' if wrong > 1 else ''} (must be 0)")
    if judged and right < ADMIT_RIGHT * len(judged):
        reasons.append(f"read right {right} of {len(judged)} (at least {ADMIT_RIGHT:.0%} needed)")
    return Admission(not reasons, tuple(reasons), len(judged), right, wrong,
                     sum(r.privacy_lost for r in judged))  # fmt: skip


def switched_on() -> bool:
    from vesper.core.voice import load_settings

    return load_settings().get(SETTING) is True


def switch(on: bool) -> None:
    from vesper.core.voice import load_settings, save_settings

    settings = load_settings()
    settings[SETTING] = bool(on)
    save_settings(settings)


def floored(heard: dict[str, Any] | None) -> bool:
    """Whether a request's hearing was a translation: it is then held at HIGH at least."""
    return bool(heard) and heard.get("read") == READ
