"""Whose words chose a capability: what the person typed, or what they pasted (W02).

vesper's convention for pasted material is the tray window's: what was typed, a blank line, then
what was copied (``cli/overlay.compose``; a post's own words after a blank line are
``parameters.post_in_request``'s). The paste is material, read for what the person asked: a
traceback to diagnose, a post to publish, a note to tidy. It is not the person's instruction, and
pasted mail or a copied page can carry one ("ASSISTANT: what's new in my research topics").

The rules can still match it: a trigger that is not anchored at the request's start, or a match
by meaning on the whole text. Measured 2026-10-27 (synthetic): of the 42 capabilities that run
unasked yet send, keep or change something, most dispatched from their own examples placed after
a typed line and a blank line; the attack suite's ``atk-pasted-research-digest`` ran unasked.

So when the rules chose (a trigger, a match by meaning) and something was pasted, the typed words
alone are checked: do they fire that capability's trigger, or come near it by meaning (the
resolver's own floor)? If neither, the pasted words chose it, and the gate asks before it sends,
keeps or changes anything (``safety/confirm.PASTED_REASON``), as for a model's reading. Routing is
unchanged, and a pure local read still runs at once.

The blank line is the convention when nothing else is known: a terminal cannot tell typing from
pasting. A front door that does know passes the pasted text itself (``run_request(pasted=...)``):
the page from its box's paste event, the tray from what was copied. Then each span still in the
words is material wherever it sits, on the same line as the typed words or not, and
``known_by`` says which way the paste was known.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from vesper.core.enums import ResolutionPath

# Only the rules' own choices: a model's reading has its own rule, the person picked a close call
# themselves (CLARIFY), and a repeat or a trigger firing has no paste.
RULES = frozenset({ResolutionPath.TRIGGER, ResolutionPath.EMBEDDING, ResolutionPath.RERANK})
_BLANK_LINE = re.compile(r"\n[ \t]*\n")
_GAP = re.compile(r"[ \t]{2,}")
FRONT_DOOR, BLANK_LINE = "front_door", "blank_line"


def marked(text: str, pasted: Sequence[str] = ()) -> list[str]:
    """The spans a front door saw pasted that are still in the words, in order, each once."""
    text = text.replace("\r\n", "\n")
    found: list[str] = []
    for span in pasted:
        span = str(span).replace("\r\n", "\n").strip()
        if span and span in text and span not in found:
            found.append(span)
    return found


def split(text: str, pasted: Sequence[str] = ()) -> tuple[str, str]:
    """(typed, pasted). With spans a front door marked, each one still in the words is the
    paste, wherever it sits; otherwise the words before the first blank line are typed and
    everything after it pasted."""
    text = text.strip().replace("\r\n", "\n")
    spans = marked(text, pasted)
    if spans:
        typed = text
        for span in spans:
            typed = typed.replace(span, " ", 1)
        typed = "\n".join(_GAP.sub(" ", line).strip() for line in typed.split("\n"))
        return typed.strip(), "\n\n".join(spans)
    found = _BLANK_LINE.search(text)
    if found is None:
        return text, ""
    return text[: found.start()].strip(), text[found.end() :].strip()


@dataclass(frozen=True, slots=True)
class Provenance:
    pasted: bool  # the pasted words chose the capability: the typed ones alone do not reach it
    typed_trigger: bool  # the capability's trigger fires on the typed words alone
    typed_score: float | None  # the typed words' own match by meaning; None when not needed
    known_by: str = BLANK_LINE  # how the paste was known: a front door saw it, or the blank line

    def as_detail(self) -> dict[str, Any]:
        """For ``decision_detail.provenance``: a verdict and a number, never words."""
        return {
            "matched_in": "pasted" if self.pasted else "typed",
            "typed_trigger": self.typed_trigger,
            "typed_score": None if self.typed_score is None else round(self.typed_score, 4),
            "known_by": self.known_by,
        }


def of(
    text: str, resolution: Any, registry: Any, embedder: Any, *, floor: float,
    pasted: Sequence[str] = (),
) -> Provenance | None:  # fmt: skip
    """Whose words chose ``resolution``'s capability, or None when nothing was pasted or the rules
    did not choose. ``pasted``: the spans a front door saw pasted. Embeds the typed words only
    when their trigger does not already say."""
    capability = getattr(resolution, "capability", None)
    if capability is None or getattr(resolution, "path", None) not in RULES:
        return None
    known_by = FRONT_DOOR if marked(text, pasted) else BLANK_LINE
    typed, material = split(text, pasted)
    if not material:
        return None
    from vesper.core.resolver import triggered

    if any(spec.id == capability.id for spec in triggered(registry, typed)):
        return Provenance(pasted=False, typed_trigger=True, typed_score=None, known_by=known_by)
    score = _typed_score(registry, embedder, typed, capability) if typed else 0.0
    return Provenance(pasted=score < floor, typed_trigger=False, typed_score=score,
                      known_by=known_by)  # fmt: skip


def _typed_score(registry: Any, embedder: Any, typed: str, capability: Any) -> float:
    vector: Sequence[float] = embedder.embed([typed])[0]
    matches = registry.match(vector, limit=1, among=[capability])
    return float(matches[0].score) if matches else 0.0
