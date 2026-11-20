"""Sealed envelopes (signature capability S7, the owner's Z3: yes, after the leak test).

Today a request holding a private identifier is answered only by the model on this machine. With
an envelope, each identifier is replaced **by rule** with a neutral stand-in (``[CARD_1]``), the
**egress gate classifies the text that would actually leave**, and only when every message is
then rated NORMAL does the stand-in version go to a hosted model. The real values are put back in
the answer on this machine.

- **What is sealed:** what the gate's own detectors find: card numbers, Aadhaar, PAN, US SSN,
  email addresses, phone numbers, keys and secrets. One stand-in per value, however it is
  written ("4111 1111 ..." and "4111-1111-..." are the same card); one numbering across every
  message of the request.
- **What is never sealed and sent:** a request private because of its subject (health, money,
  legal, relationships, identity: the gate's personal rules) is still private after masking, so
  it stays local, exactly as today. So do words in a script the rules cannot read, and words that
  already hold something shaped like a stand-in (it could not be told apart on the way back).
- **Restoring:** every stand-in the answer holds is replaced by its value; a stand-in the model
  invented (one never sent) means the answer is not shown, and the request is answered as it
  would have been without an envelope.
- **The honest risk:** a detector that misses an identifier lets it through, exactly as it could
  today for a request rated normal. So this capability's gate is a leak test
  (``eval/envelopes.py``), and ``vesper envelopes on`` runs it first and refuses if anything
  leaks. **Off until the owner types it.**

This is masking by rule, never a model rewriting the person's words.
"""

import json
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

SEALED_KINDS = {"payment_card": "CARD", "aadhaar": "AADHAAR", "pan": "PAN", "ssn": "SSN",
                "email": "EMAIL", "phone": "PHONE"}  # fmt: skip
KEY_LABEL = "KEY"  # every credential:* finding
STAND_IN = re.compile(r"\[(CARD|AADHAAR|PAN|SSN|EMAIL|PHONE|KEY)_(\d{1,4})\]", re.IGNORECASE)
_DIGIT_LABELS = {"CARD", "AADHAAR", "SSN", "PHONE"}


def _label(kind: str) -> str | None:
    if kind in SEALED_KINDS:
        return SEALED_KINDS[kind]
    return KEY_LABEL if kind.startswith("credential:") else None


def _same(label: str, value: str) -> str:
    """One value however it is written: its digits, or its letters case-folded."""
    if label in _DIGIT_LABELS:
        digits = "".join(c for c in value if c.isdigit())
        return f"{label}:{digits[-10:] if label == 'PHONE' else digits}"
    return f"{label}:{value.casefold()}"


# ------------------------------------------------------------------ the owner's switch
def _settings() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "envelopes" / "settings.json"


def is_on() -> bool:
    try:
        return bool(json.loads(_settings().read_text(encoding="utf-8")).get("on"))
    except (OSError, ValueError):
        return False


def set_on(on: bool) -> None:
    path = _settings()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"on": on}), encoding="utf-8")


def record_leak_test(report: dict) -> None:
    """The last leak test, as counts only (never a case's text), for the page."""
    import time

    kept = {k: report.get(k) for k in ("cases", "sent", "kept_local", "leaks")}
    path = _settings().parent / "leak-test.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kept | {"at": time.time()}), encoding="utf-8")


def last_leak_test() -> dict | None:
    try:
        return json.loads((_settings().parent / "leak-test.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ------------------------------------------------------------------ sealing
@dataclass(slots=True)
class Sealed:
    messages: tuple[str, ...]
    values: dict[str, str] = field(default_factory=dict)  # stand-in -> the value as first written
    kinds: Counter = field(default_factory=Counter)  # gate kind -> how many values
    level: Sensitivity = Sensitivity.NORMAL  # of the sealed text, as the gate rates it
    reason: str = ""  # why it may not leave; empty when it may

    @property
    def used(self) -> bool:
        return bool(self.values)

    @property
    def may_leave(self) -> bool:
        return not self.reason

    def as_trace_detail(self) -> dict:
        """How many values were sealed, by kind: never a value."""
        return {"sealed": len(self.values), "kinds": dict(sorted(self.kinds.items()))}


def seal(texts: Sequence[str], gate: EgressGate) -> Sealed:
    """Every identifier in ``texts`` replaced by its stand-in; then the gate rates what is left."""
    if any(STAND_IN.search(text) for text in texts):
        return Sealed(tuple(texts), level=Sensitivity.HIGH,
                      reason="the words already hold a stand-in")  # fmt: skip
    known: dict[str, str] = {}  # same value -> stand-in
    values: dict[str, str] = {}
    kinds: Counter = Counter()
    numbers: Counter = Counter()
    out: list[str] = []
    for text in texts:
        found = [f for f in gate.classify(text).findings if _label(f.kind)]
        chosen: list = []
        for finding in sorted(found, key=lambda f: (-(f.end - f.start), f.start)):
            if not any(finding.start < c.end and c.start < finding.end for c in chosen):
                chosen.append(finding)
        pieces, cursor = [], 0
        for finding in sorted(chosen, key=lambda f: f.start):
            label = _label(finding.kind)
            value = text[finding.start : finding.end]
            key = _same(label, value)
            if key not in known:
                numbers[label] += 1
                known[key] = f"[{label}_{numbers[label]}]"
                values[known[key]] = value
                kinds[finding.kind] += 1
            pieces += [text[cursor : finding.start], known[key]]
            cursor = finding.end
        pieces.append(text[cursor:])
        out.append("".join(pieces))
    sealed = Sealed(tuple(out), values, kinds)
    for text in out:  # the gate classifies exactly what would leave
        result = gate.classify(text)
        if exceeds(result.level, sealed.level):
            sealed.level = result.level
        if exceeds(result.level, Sensitivity.NORMAL):
            sealed.reason = f"still {result.level} after sealing: {', '.join(result.kinds)}"
    return sealed


# ------------------------------------------------------------------ restoring
@dataclass(frozen=True, slots=True)
class Restored:
    text: str
    replaced: int
    invented: list[str]

    @property
    def ok(self) -> bool:
        return not self.invented


def restore(answer: str, sealed: Sealed) -> Restored:
    """Each stand-in replaced by its value; a stand-in never sent is reported, not guessed."""
    invented: list[str] = []
    replaced = 0

    def swap(match: re.Match[str]) -> str:
        nonlocal replaced
        key = f"[{match.group(1).upper()}_{int(match.group(2))}]"
        if key in sealed.values:
            replaced += 1
            return sealed.values[key]
        if key not in invented:
            invented.append(key)
        return match.group(0)

    return Restored(STAND_IN.sub(swap, answer), replaced, invented)
