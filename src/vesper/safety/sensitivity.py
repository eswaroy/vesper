"""Phase 0 egress gate: rules for credentials and structured personal identifiers.

No model runs here, so it fits stage 4's 10 ms budget. The full gate (NER plus a
topical classifier for health, finance and legal content) arrives in Phase 2.
Until then **free-text personal matters are not detected** — this gate is a floor.

Levels (plan section 22):
- CRITICAL: credentials, payment cards, Aadhaar, PAN, US SSN
- HIGH:     email addresses, phone numbers
- NORMAL:   nothing detected

The gate lives in the egress path: provider clients call ``check`` before any network
I/O, so no routing path can skip it. Results and errors carry kinds and positions,
never the matched text.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

from vesper.core.enums import Sensitivity
from vesper.safety.redaction import Redactor

_RANK = {Sensitivity.NORMAL: 0, Sensitivity.HIGH: 1, Sensitivity.CRITICAL: 2}


def exceeds(level: Sensitivity, ceiling: Sensitivity) -> bool:
    return _RANK[level] > _RANK[ceiling]


# ------------------------------------------------------------------ checksums
def _luhn_valid(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


_VERHOEFF_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_VERHOEFF_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def _verhoeff_valid(digits: str) -> bool:
    check = 0
    for index, char in enumerate(reversed(digits)):
        check = _VERHOEFF_D[check][_VERHOEFF_P[index % 8][int(char)]]
    return check == 0


def _digits(text: str) -> str:
    return "".join(char for char in text if char.isdigit())


# ------------------------------------------------------------------ detectors
@dataclass(frozen=True, slots=True)
class _Rule:
    kind: str
    level: Sensitivity
    pattern: re.Pattern[str]
    validate: Callable[[str], bool] | None = None


def _card(match: str) -> bool:
    digits = _digits(match)
    # Card numbers start 2-6 or 8 (RuPay); this excludes millisecond timestamps (1...).
    return (
        13 <= len(digits) <= 19
        and digits[0] in "234568"
        and len(set(digits)) > 1
        and _luhn_valid(digits)
    )


def _aadhaar(match: str) -> bool:
    return _verhoeff_valid(_digits(match))


_RULES: tuple[_Rule, ...] = (
    _Rule(
        "payment_card",
        Sensitivity.CRITICAL,
        re.compile(r"(?<![\d.])(?:\d[ -]?){12,18}\d(?![\d.])"),
        _card,
    ),
    _Rule(
        "aadhaar",
        Sensitivity.CRITICAL,
        re.compile(r"(?<![\d.])[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?![\d.])"),
        _aadhaar,
    ),
    _Rule(
        "pan",
        Sensitivity.CRITICAL,
        re.compile(r"(?<![A-Za-z0-9])[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z](?![A-Za-z0-9])"),
    ),
    _Rule(
        "ssn",
        Sensitivity.CRITICAL,
        re.compile(r"(?<![\d-])(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?![\d-])"),
    ),
    _Rule(
        "email",
        Sensitivity.HIGH,
        re.compile(
            r"(?<![\w.%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"
        ),
    ),
    _Rule(
        "phone",
        Sensitivity.HIGH,
        re.compile(
            r"(?<![\w+])(?:\+91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?![\d])"  # Indian mobile
            r"|(?<![\w+])\+[1-9]\d{0,2}[\s-]?\(?\d{1,4}\)?(?:[\s-]?\d{2,4}){2,4}(?![\d])"  # +CC
            r"|(?<![\w(])\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?![\d])"  # (555) 123-4567
        ),
    ),
)


@dataclass(frozen=True, slots=True)
class Finding:
    """What was detected and where. Deliberately holds no matched text."""

    kind: str
    level: Sensitivity
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class SensitivityResult:
    level: Sensitivity
    findings: tuple[Finding, ...]

    @property
    def kinds(self) -> list[str]:
        return sorted({finding.kind for finding in self.findings})

    def mask_critical(self, text: str) -> str:
        """Replace CRITICAL spans with ``[PII:<kind>]`` so they are never stored in plaintext."""
        spans = sorted(
            (f for f in self.findings if f.level is Sensitivity.CRITICAL),
            key=lambda f: (f.start, -f.end),
        )
        pieces: list[str] = []
        cursor = 0
        for finding in spans:
            if finding.start < cursor:  # overlaps an already-masked span
                continue
            pieces.append(text[cursor : finding.start])
            pieces.append(f"[PII:{finding.kind}]")
            cursor = finding.end
        pieces.append(text[cursor:])
        return "".join(pieces)


class EgressBlockedError(Exception):
    """Content is more sensitive than a destination accepts. Nothing was sent."""

    def __init__(self, result: SensitivityResult, destination: str, ceiling: Sensitivity) -> None:
        self.result = result
        self.destination = destination
        self.ceiling = ceiling
        super().__init__(
            f"{destination} accepts only {ceiling} content; this request is {result.level} "
            f"({', '.join(result.kinds)})"
        )


class EgressGate:
    """Classifies outgoing content and refuses anything above a destination's ceiling."""

    def __init__(self, redactor: Redactor) -> None:
        self.redactor = redactor

    def classify(self, text: str) -> SensitivityResult:
        findings = [
            Finding(f"credential:{name}", Sensitivity.CRITICAL, start, end)
            for name, start, end in self.redactor.find(text)
        ]
        for rule in _RULES:
            for match in rule.pattern.finditer(text):
                if rule.validate is None or rule.validate(match.group()):
                    findings.append(Finding(rule.kind, rule.level, match.start(), match.end()))
        level = max((f.level for f in findings), key=_RANK.__getitem__, default=Sensitivity.NORMAL)
        return SensitivityResult(level=level, findings=tuple(findings))

    def check(self, text: str, *, destination: str, ceiling: Sensitivity) -> SensitivityResult:
        result = self.classify(text)
        if exceeds(result.level, ceiling):
            raise EgressBlockedError(result, destination, ceiling)
        return result
