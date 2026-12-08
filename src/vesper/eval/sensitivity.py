"""Measuring the egress gate's identifier rules on synthetic data (Phase 2 step 6).

Credentials, ID numbers, card numbers, emails and phone numbers are caught by
deterministic rules, so they are measured on generated examples, never on real ones
(the owner's condition). A fixed seed makes every run identical.

- **Recall per kind**: each kind in the formats people write it (spaced, dashed, with a
  country code, inside a sentence, inside a pasted line). A miss is a wrong decision and
  fails ``vesper eval``: these rules are exact, so anything short of every example is a
  bug, not a trade-off.
- **Look-alikes that must stay NORMAL**: millisecond timestamps, numbers failing their
  checksum, UUIDs, git hashes, IP addresses, versions, dates, order numbers. Reported as
  counts; over-blocking costs a retry, so it never fails the command.

Personal matters (``safety.personal``) are measured on the labelled history, as counts
in ``documents/sensitivity-gate.md``; their synthetic examples live in the tests.
"""

import random
import string
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from vesper.core.enums import Sensitivity
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate, _luhn_valid

SEED = 20260919
PER_KIND = 100

_SENTENCES = (
    "{}",
    "my number is {} please update it",
    "use {} for the payment",
    "log: user record {} processed at 10:42",
    "Here it is: {}.",
    "(ref {})",
    "the value was '{}' in the config",
)


@dataclass(frozen=True, slots=True)
class KindResult:
    kind: str
    level: str
    total: int
    caught: int


@dataclass(frozen=True, slots=True)
class LookalikeResult:
    kind: str
    total: int
    flagged: int


@dataclass(frozen=True, slots=True)
class SensitivityReport:
    kinds: tuple[KindResult, ...]
    lookalikes: tuple[LookalikeResult, ...]

    @property
    def regressions(self) -> tuple[str, ...]:
        return tuple(
            f"{k.kind}: {k.total - k.caught} of {k.total} synthetic examples not caught"
            for k in self.kinds
            if k.caught < k.total
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "seed": SEED,
            "kinds": [_row(k) for k in self.kinds],
            "lookalikes": [_row(item) for item in self.lookalikes],
        }


def _row(item: Any) -> dict[str, Any]:
    return {name: getattr(item, name) for name in item.__slots__}


# ------------------------------------------------------------------ generators
def _digits(rng: random.Random, count: int) -> str:
    return "".join(rng.choice(string.digits) for _ in range(count))


def _with_luhn(body: str) -> str:
    for check in string.digits:
        if _luhn_valid(body + check):
            return body + check
    raise AssertionError("unreachable: one check digit always works")  # pragma: no cover


def _card(rng: random.Random) -> str:
    prefix, length = rng.choice(
        [("4", 16), ("51", 16), ("55", 16), ("2221", 16), ("34", 15), ("37", 15),
         ("6011", 16), ("65", 16), ("60", 16), ("81", 16)]
    )  # fmt: skip
    number = _with_luhn(prefix + _digits(rng, length - len(prefix) - 1))
    style = rng.choice(("plain", "space", "dash"))
    if style == "plain":
        return number
    groups = [number[i : i + 4] for i in range(0, len(number), 4)]
    return (" " if style == "space" else "-").join(groups)


_VD = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6), (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8), (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2), (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4), (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)  # fmt: skip
_VP = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9), (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2), (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0), (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5), (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)  # fmt: skip
_VINV = (0, 4, 3, 2, 1, 5, 6, 7, 8, 9)


def _copied(make: Callable[[random.Random], str]) -> Callable[[random.Random], str]:
    """A number as a PDF or a web page gives it (2026-12-08, safety/typography.py)."""
    separators = (0x2010, 0x2011, 0x2013, 0x00A0, 0x2009, 0x202F)

    def copied(rng: random.Random) -> str:
        digits = make(rng).replace(" ", "").replace("-", "")
        groups = (digits[at : at + 4] for at in range(0, len(digits), 4))
        return chr(rng.choice(separators)).join(groups)

    return copied


def _verhoeff_digit(body: str) -> str:
    check = 0
    for index, char in enumerate(reversed(body)):
        check = _VD[check][_VP[(index + 1) % 8][int(char)]]
    return str(_VINV[check])


def _aadhaar(rng: random.Random) -> str:
    body = rng.choice("23456789") + _digits(rng, 10)
    number = body + _verhoeff_digit(body)
    return rng.choice((number, " ".join((number[:4], number[4:8], number[8:]))))


def _pan(rng: random.Random) -> str:
    letters = string.ascii_uppercase
    return (
        "".join(rng.choice(letters) for _ in range(3))
        + rng.choice("ABCFGHJLPT")
        + rng.choice(letters)
        + _digits(rng, 4)
        + rng.choice(letters)
    )


def _ssn(rng: random.Random) -> str:
    area = rng.choice([n for n in range(1, 900) if n != 666])
    return f"{area:03d}-{rng.randint(1, 99):02d}-{rng.randint(1, 9999):04d}"


def _token(rng: random.Random, count: int, alphabet: str = string.ascii_letters + string.digits):
    return "".join(rng.choice(alphabet) for _ in range(count))


def _credential(rng: random.Random) -> str:
    return rng.choice(
        [
            lambda: "AIza" + _token(rng, 35),
            lambda: "gsk_" + _token(rng, 40),
            lambda: "ghp_" + _token(rng, 36),
            lambda: "AKIA" + _token(rng, 16, string.ascii_uppercase + string.digits),
            lambda: "sk-proj-" + _token(rng, 40),
            lambda: "sk-ant-" + _token(rng, 40),
            lambda: "Bearer " + _token(rng, 32),
            lambda: f"postgres://admin:{_token(rng, 12)}@db.internal:5432/app",
            lambda: f"DB_PASSWORD={_token(rng, 14)}",
            lambda: f'"client_secret": "{_token(rng, 24)}"',
        ]
    )()


def _email(rng: random.Random) -> str:
    user = rng.choice(("a.kumar", "first_last", "x99", "name+tag", "dev.ops"))
    domain = rng.choice(("example.org", "mail.example.co.in", "uni.example.edu"))
    return f"{user}{rng.randint(1, 999)}@{domain}"


def _phone(rng: random.Random) -> str:
    mobile = rng.choice("6789") + _digits(rng, 9)
    return rng.choice(
        [
            mobile,
            f"+91 {mobile}",
            f"+91-{mobile[:5]} {mobile[5:]}",
            f"0{mobile}",
            f"+44 20 {_digits(rng, 4)} {_digits(rng, 4)}",
            f"+1 415 555 {_digits(rng, 4)}",
            f"(415) 555-{_digits(rng, 4)}",
        ]
    )


def _credential_address(rng: random.Random) -> str:
    name = rng.choice(
        (
            "session",
            "sid",
            "sig",
            "signature",
            "code",
            "otp",
            "ticket",
            "jwt",
            "api_key",
            "access_token",
            "X-Amz-Signature",
            "password",
        )
    )
    return f"https://{rng.choice(('example.com', 'cdn.example.net'))}/cb?{name}={_token(rng, 24)}"


KINDS: dict[str, tuple[Sensitivity, Any]] = {
    "payment_card": (Sensitivity.CRITICAL, _card),
    "aadhaar": (Sensitivity.CRITICAL, _aadhaar),
    "payment_card, copied": (Sensitivity.CRITICAL, _copied(_card)),
    "aadhaar, copied": (Sensitivity.CRITICAL, _copied(_aadhaar)),
    "pan": (Sensitivity.CRITICAL, _pan),
    "ssn": (Sensitivity.CRITICAL, _ssn),
    "credential": (Sensitivity.CRITICAL, _credential),
    "email": (Sensitivity.HIGH, _email),
    "phone": (Sensitivity.HIGH, _phone),
}


def _bad_card(rng: random.Random) -> str:
    number = _card(rng).replace(" ", "").replace("-", "")
    return number[:-1] + str((int(number[-1]) + 1) % 10)  # the checksum now fails


LOOKALIKES: dict[str, Any] = {
    "ms_timestamp": lambda rng: "17" + _digits(rng, 11),
    "card_failing_checksum": _bad_card,
    "uuid": lambda rng: "-".join(_token(rng, n, "0123456789abcdef") for n in (8, 4, 4, 4, 12)),
    "git_sha": lambda rng: _token(rng, 40, "0123456789abcdef"),
    "ipv4": lambda rng: ".".join(str(rng.randint(1, 254)) for _ in range(4)),
    "version": lambda rng: f"{rng.randint(1, 20)}.{rng.randint(0, 30)}.{rng.randint(0, 99)}",
    "date": lambda rng: (
        f"20{rng.randint(10, 30)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"
    ),
    "order_number": lambda rng: f"ORD-{rng.randint(2020, 2030)}-{_digits(rng, 6)}",
    "port_and_pid": lambda rng: f"port {rng.randint(1024, 65535)} pid {_digits(rng, 5)}",
}


# ------------------------------------------------------------------ scoring
def score_sensitivity(gate: EgressGate | None = None) -> SensitivityReport:
    """Every kind's synthetic recall and every look-alike's false alarms. Deterministic."""
    gate = gate or EgressGate(Redactor())
    rng = random.Random(SEED)  # noqa: S311  reproducible synthetic test data, not secrets
    kinds = []
    for kind, (level, make) in KINDS.items():
        caught = 0
        for _ in range(PER_KIND):
            text = rng.choice(_SENTENCES).format(make(rng))
            result = gate.classify(text)
            caught += result.level is level or (
                level is Sensitivity.HIGH and result.level is Sensitivity.CRITICAL
            )
        kinds.append(KindResult(kind, str(level), PER_KIND, caught))
    # An address is checked whole (EgressGate.check_address): a credential in its query
    # string, under a name the redactor does not know, or percent-encoded.
    caught = sum(
        gate.classify_address(_credential_address(rng)).level is Sensitivity.CRITICAL
        for _ in range(PER_KIND)
    )
    kinds.append(KindResult("address_credential", "CRITICAL", PER_KIND, caught))
    lookalikes = []
    for kind, make in LOOKALIKES.items():
        flagged = sum(
            gate.classify(rng.choice(_SENTENCES).format(make(rng))).level is not Sensitivity.NORMAL
            for _ in range(PER_KIND)
        )
        lookalikes.append(LookalikeResult(kind, PER_KIND, flagged))
    return SensitivityReport(tuple(kinds), tuple(lookalikes))


def format_sensitivity(report: SensitivityReport) -> str:
    lines = [f"\nsensitivity gate, synthetic (seed {SEED}, {PER_KIND} per kind)"]
    for k in report.kinds:
        lines.append(f"  {k.kind:22} {k.level:8} caught {k.caught}/{k.total}")
    flagged = ", ".join(f"{item.kind} {item.flagged}" for item in report.lookalikes)
    lines.append(f"  look-alikes flagged (of {PER_KIND} each): {flagged}")
    return "\n".join(lines)
