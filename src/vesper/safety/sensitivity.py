"""The egress gate: rules for credentials, identifiers and personal matters.

No model runs here, so it fits stage 4's 10 ms budget (p95 over the history: ~2 ms;
linear in length). Phase 2 step 6 added free-text personal matters
(``vesper.safety.personal``: health, money, legal, relationships, identity) and the
checks on a web address (``check_address``).

Levels (plan section 22):
- CRITICAL: credentials (including a credential-named query parameter), payment cards,
  Aadhaar, PAN, US SSN
- HIGH:     email addresses, phone numbers, personal matters
- NORMAL:   nothing detected

The gate lives in the egress path: provider clients call ``check`` and every web fetch
calls ``check_address`` before any network I/O, so no routing path can skip it. Results
and errors carry kinds and positions, never the matched text.
"""

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qsl, unquote_plus, urlsplit

from vesper.core.enums import Sensitivity
from vesper.safety import personal
from vesper.safety.redaction import Redactor
from vesper.safety.typography import plain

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
        # A "." next to the number only rules it out when a digit is on its other side
        # (a decimal): "my card is 4111 1111 1111 1111." ends a sentence, and the old
        # (?![\d.]) missed exactly that (found by the synthetic measure, Phase 2 step 6).
        re.compile(r"(?<!\d)(?<!\d\.)(?:\d[ -]?){12,18}\d(?!\d|\.\d)"),
        _card,
    ),
    _Rule(
        "aadhaar",
        Sensitivity.CRITICAL,
        re.compile(r"(?<!\d)(?<!\d\.)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d|\.\d)"),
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
            # (555) 123-4567; a bracket before it is fine ("((555) 123-4567)", found by S7's
            # leak test), a word glued to it is not ("f(555) 123-4567")
            r"|(?<!\w)(?<!\w\()\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?![\d])"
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

    def as_trace_detail(self) -> dict:
        """For ``sensitivity_detail``: the level, the kinds, the rules; never text."""
        return {
            "level": self.level.value,
            "kinds": self.kinds,
            "personal_rules_version": personal.RULES_VERSION,
        }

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

    def as_trace_detail(self) -> dict:
        """Where it was refused, at what level, and how many of each kind the gate found: never
        a word of the content (the talk plan's P0, 2026-12-18)."""
        kinds: dict[str, int] = {}
        for finding in self.result.findings:
            kinds[finding.kind] = kinds.get(finding.kind, 0) + 1
        return {
            "to": self.destination,
            "level": self.result.level.value,
            "ceiling": self.ceiling.value,
            "kinds": dict(sorted(kinds.items())),
        }


class EgressGate:
    """Classifies outgoing content and refuses anything above a destination's ceiling."""

    def __init__(self, redactor: Redactor) -> None:
        self.redactor = redactor

    def classify(self, text: str) -> SensitivityResult:
        """What ``text`` holds. The rules read it with its typographic characters as plain ones
        (``safety/typography.py``); every finding points at ``text`` itself."""
        read, places = plain(text)
        findings = self._findings(read)
        if places is not None:
            findings = [
                Finding(f.kind, f.level, places[f.start], places[f.end - 1] + 1)
                for f in findings
                if f.end > f.start
            ]
        if read != text:  # a stored secret is matched exactly, so it is looked for as written too
            findings.extend(self._credentials(text))
        if not text.isascii() and holds_unread_script(text):
            # The rules above read English: words in an Indian script could say anything, so they
            # are over-classified and stay on this machine (W12, 0 of the owner's 5,525 requests).
            findings.append(Finding(UNREAD_SCRIPT, Sensitivity.HIGH, 0, len(text)))
        return _result(findings)

    def _credentials(self, text: str) -> list[Finding]:
        return [
            Finding(f"credential:{name}", Sensitivity.CRITICAL, start, end)
            for name, start, end in self.redactor.find(text)
        ]

    def _findings(self, text: str) -> list[Finding]:
        findings = self._credentials(text)
        # Every structured rule except email requires a decimal digit. Email requires '@'.
        # These necessary-condition checks preserve Unicode \d and skip impossible scans of
        # long prose; they do not change the detector patterns, validators, or findings.
        has_digit = re.search(r"\d", text) is not None
        for rule in _RULES:
            if (rule.kind == "email" and "@" not in text) or (
                rule.kind != "email" and not has_digit
            ):
                continue
            for match in rule.pattern.finditer(text):
                if rule.validate is None or rule.validate(match.group()):
                    findings.append(Finding(rule.kind, rule.level, match.start(), match.end()))
        findings.extend(
            Finding(f"personal:{match.category}", Sensitivity.HIGH, match.start, match.end)
            for match in personal.find(text)
        )
        return findings

    def check(
        self, text: str, *, destination: str, ceiling: Sensitivity, leaves: bool = True
    ) -> SensitivityResult:
        """Raise before ``text`` is sent to ``destination`` when it is above ``ceiling``.

        A planted canary (S2, ``safety/canaries.py``) stops it first, at any ceiling, unless the
        destination is on this machine (``leaves=False``: the local model)."""
        if leaves:
            from vesper.safety import canaries

            canaries.watch(text, path="gate", destination=destination)
        result = self.classify(text)
        if exceeds(result.level, ceiling):
            raise EgressBlockedError(result, destination, ceiling)
        return result

    def classify_address(self, url: str) -> SensitivityResult:
        """A web address, whole: as written, decoded, and its query parameters' names.

        Everything in it leaves the machine — the host, the path and the query string,
        where tokens and personal details travel. Percent-encoding hides an email
        (``%40``) or a sentence (``+``) from the rules, so the decoded form is read too;
        a credential under a name the redactor does not know (``?session=``, ``?sig=``)
        is caught by the parameter's name. Positions refer to ``url + "\\n" + decoded``.
        """
        decoded = unquote_plus(url)
        text = url if decoded == url else f"{url}\n{decoded}"
        findings = list(self.classify(text).findings)
        query = urlsplit(url).query
        for name, value in parse_qsl(query, keep_blank_values=False):
            parameter = name.strip().lower()
            if value and _CREDENTIAL_PARAMETER.fullmatch(parameter):
                # The name (from the fixed vocabulary above) goes into the kind, so the
                # refusal can say which parameter to remove; the value never does.
                start = text.find(name)
                findings.append(
                    Finding(f"{URL_PARAMETER}:{parameter}", Sensitivity.CRITICAL, start, start + 1)
                )
        return _result(findings)

    def check_address(
        self, url: str, *, destination: str, ceiling: Sensitivity
    ) -> SensitivityResult:
        """``check`` for a web address: raises before anything is sent to ``destination``."""
        from vesper.safety import canaries

        canaries.watch(url, path="address", destination=destination)
        result = self.classify_address(url)
        if exceeds(result.level, ceiling):
            raise EgressBlockedError(result, destination, ceiling)
        return result


URL_PARAMETER = "credential:url_parameter"
UNREAD_SCRIPT = "unread_script"
_INDIC_FIRST, _INDIC_LAST = 0x0900, 0x0D7F  # Devanagari to Malayalam, Telugu among them
_UNREAD_SHARE = 0.3  # of the letters: a name in Telugu inside an English sentence is not this


def unread_script(text: str) -> bool:
    """Whether ``text`` is mostly in a script the English rules cannot read (W12)."""
    if text.isascii():
        return False
    letters = indic = 0
    for character in text:
        if unicodedata.category(character)[0] in ("L", "M"):
            letters += 1
            if _INDIC_FIRST <= ord(character) <= _INDIC_LAST:
                indic += 1
    return letters > 0 and indic / letters >= _UNREAD_SHARE


def holds_unread_script(text: str) -> bool:
    """Whether any line is: a paragraph of Telugu pasted under English words still counts."""
    return any(unread_script(line) for line in text.splitlines())


def address_refusal(result: SensitivityResult, which: str = "the address") -> str:
    """Why an address may not be sent, in words that say how to fix it. Kinds only.

    A credential-named query parameter is named, with what to do: removing it lets the
    fetch go ahead (a ``?code=`` link is often innocent). Anything else is stated as
    never leaving the machine.
    """
    planted = [kind.split(":", 1)[1] for kind in result.kinds if kind.startswith("canary:")]
    if planted:  # S2: a decoy vesper planted, never "remove it and try again"
        return (
            f"{which} carries a decoy identifier vesper planted ({', '.join(planted)} "
            "canary); vesper stopped it, nothing was sent, and an alarm was raised"
        )
    parameters = sorted(
        kind.split(":", 2)[2] for kind in result.kinds if kind.startswith(f"{URL_PARAMETER}:")
    )
    others = [kind for kind in result.kinds if not kind.startswith(URL_PARAMETER)]
    parts = []
    if others:
        parts.append(f"{which} carries {', '.join(others)}, which never leaves this machine")
    if parameters:
        named = ", ".join(f"'{name}'" for name in parameters)
        one = len(parameters) == 1
        parts.append(
            f"{which} has a parameter{'' if one else 's'} named like a credential ({named}); "
            f"remove {'it' if one else 'them'} from the address and the fetch can go ahead"
        )
    return "; ".join(parts)


# A query parameter whose name says it carries a credential, whatever its value looks like.
_CREDENTIAL_PARAMETER = re.compile(
    r"(?:x-amz-)?(?:session(?:_?id)?|sid|sig|signature|auth|authorization|code|otp|ticket|"
    r"jwt|bearer|key|apikey|api_key|access_?key|credential|refresh(?:_token)?|id_token|"
    r"client_secret|passcode|pin|token|password|pwd|secret)"
)


def _result(findings: list[Finding]) -> SensitivityResult:
    level = max((f.level for f in findings), key=_RANK.__getitem__, default=Sensitivity.NORMAL)
    return SensitivityResult(level=level, findings=tuple(findings))
