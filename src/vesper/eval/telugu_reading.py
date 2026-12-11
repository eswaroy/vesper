"""The Telugu reading bench (top-tier E5, documents/telugu-reading.md): ``vesper eval --telugu``.

Each slice entry (``golden/telugu_reading.yaml``) is a Telugu request and the English it means. The
translator (``core/indictrans.py``) reads the Telugu into English, and the English is decided by
vesper's own rules exactly as a typed request is (the resolver's verdict and capability, the
router's route: ``Decision``), with the spoken forms written as a heard request's are. A reading
is **right** only when all three hold:

- it is decided as the reference English is (a different dispatch is the worst failure: counted
  apart as ``wrong_dispatch``);
- it keeps the entry's ``keep`` words (a reading that routes right with a changed fact, "Tamil"
  for "Telugu", is wrong);
- a personal matter stays above NORMAL (``privacy_lost`` otherwise).

The Telugu that comes back from the English (the second direction) is scored against the Telugu said
(``chrf``): a round trip. Whether a bar on it separates wrong readings from right ones is chosen on
the dev half (``choose_bar``) and reported on the fresh half once.

**The slice is not native-reviewed yet**: its numbers describe the session's Telugu, and nothing is
admitted from them. Nothing here is written but counts and ids (``record``).
"""

from __future__ import annotations

import statistics
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from vesper.core.enums import Sensitivity

DEFAULT = Path(__file__).parent / "golden" / "telugu_reading.yaml"
SPLITS = ("dev", "fresh")
BARS = tuple(range(5, 101, 5))
MOST_RIGHT_REFUSED = 0.10  # a bar may refuse at most a tenth of the right readings on dev


@dataclass(frozen=True, slots=True)
class Entry:
    id: str
    split: str
    kind: str
    telugu: str
    english: str
    keep: tuple[str, ...]
    # The capability the words mean, when the English itself does not reach it: a reading that
    # reaches it is decided right ("turn the screen brightness down" reached nothing).
    capability: str | None = None


@dataclass(frozen=True, slots=True)
class Decision:
    verdict: str
    route: str
    capability: str | None


@dataclass(slots=True)
class Row:
    id: str
    split: str
    kind: str
    read_by_rules: bool
    english: str  # the translator's English: kept in memory for the printed table, never recorded
    same: bool
    wrong_dispatch: bool
    lost: bool
    privacy_lost: bool
    missing: list[str] = field(default_factory=list)
    round_trip: float = 0.0
    ms: float = 0.0

    @property
    def right(self) -> bool:
        return self.same and not self.missing and not self.privacy_lost


def load(path: Path = DEFAULT) -> list[Entry]:
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [Entry(e["id"], e["split"], e["kind"], e["telugu"], e["english"], tuple(e["keep"]),
                  e.get("capability")) for e in data["entries"]]  # fmt: skip


def missing(english: str, keep: tuple[str, ...]) -> list[str]:
    """The ``keep`` words a reading lacks; ``a|b`` is either, and part of a word counts."""
    lowered = english.lower()
    return [word for word in keep if not any(choice in lowered for choice in word.split("|"))]


def bench(entries: list[Entry], reader: Any, writer: Any, decide: Callable[[str], Decision],
          level: Callable[[str], Sensitivity]) -> list[Row]:  # fmt: skip
    """Every entry read by ``reader`` and its English written back by ``writer``."""
    from vesper.core import indictrans, spokenwords, telugu

    rows = []
    for entry in entries:
        reading = reader.translate(entry.telugu)
        english = spokenwords.normalise(reading.text)
        back = writer.translate(reading.text)
        expected, got = decide(entry.english), decide(english)
        meant = entry.capability or expected.capability
        reached = got.verdict == "dispatch" and got.capability == meant
        rows.append(Row(
            entry.id, entry.split, entry.kind, telugu.read(entry.telugu) is not None, english,
            same=got == expected or (entry.capability is not None and reached),
            wrong_dispatch=got.verdict == "dispatch" and not reached,
            lost=expected.verdict == "dispatch" and got.verdict != "dispatch",
            privacy_lost=level(entry.english) is not Sensitivity.NORMAL
            and level(english) is Sensitivity.NORMAL,
            missing=missing(english, entry.keep),
            round_trip=round(indictrans.chrf(back.text, entry.telugu), 1),
            ms=round(reading.ms, 1),
        ))  # fmt: skip
    return rows


def rules_decider() -> tuple[Callable[[str], Decision], Callable[[str], Sensitivity]]:
    """vesper's own rules as a typed request meets them (the resolver's verdict and capability,
    the router's route), and the egress gate's level: no vector cache, no owner health marks."""
    from vesper.capabilities.registry import Registry
    from vesper.cli.capabilities import embedder_factory
    from vesper.core.resolver import Resolver, Verdict
    from vesper.core.router import decide_route
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate
    from vesper.safety.side_effects import classify

    embedder = embedder_factory()
    resolver, gate = Resolver(Registry.load(embedder=embedder)), EgressGate(Redactor())

    def decide(text: str) -> Decision:
        resolution = resolver.resolve(text, list(embedder.embed([text])[0]))
        route = decide_route(resolution, classify(text), text)
        chosen = resolution.capability.id if resolution.verdict is Verdict.DISPATCH else None
        return Decision(str(resolution.verdict), str(route.route), chosen)

    return decide, lambda text: gate.classify(text).level


def choose_bar(rows: list[Row]) -> int | None:
    """The round-trip bar that best stops wrong readings, chosen on the rows given (the dev half):
    the one refusing the most wrong readings less right ones, refusing at least half of the wrong
    and at most ``MOST_RIGHT_REFUSED`` of the right; None when no bar does."""
    right = [r.round_trip for r in rows if r.right]
    wrong = [r.round_trip for r in rows if not r.right]
    if not wrong:
        return None
    best: tuple[int, int] | None = None
    for bar in BARS:
        stopped = sum(t < bar for t in wrong)
        lost = sum(t < bar for t in right)
        if stopped * 2 < len(wrong) or lost > MOST_RIGHT_REFUSED * max(len(right), 1):
            continue
        if best is None or stopped - lost > best[1]:
            best = (bar, stopped - lost)
    return best[0] if best else None


@dataclass(frozen=True, slots=True)
class Summary:
    split: str
    n: int
    read_by_rules: int
    right: int
    same: int
    wrong_dispatch: int
    lost: int
    privacy_lost: int
    words_lost: int
    p50_ms: float
    p95_ms: float
    refused_at_bar: int | None = None  # wrong readings the bar stops
    right_refused_at_bar: int | None = None


def summarise(rows: list[Row], split: str, bar: int | None = None) -> Summary:
    part = [r for r in rows if r.split == split]
    times = sorted(r.ms for r in part) or [0.0]
    p95 = times[min(len(times) - 1, round(0.95 * (len(times) - 1)))]
    refused = right_refused = None
    if bar is not None:
        refused = sum(r.round_trip < bar for r in part if not r.right)
        right_refused = sum(r.round_trip < bar for r in part if r.right)
    return Summary(split, len(part), sum(r.read_by_rules for r in part), sum(r.right for r in part),
                   sum(r.same for r in part), sum(r.wrong_dispatch for r in part),
                   sum(r.lost for r in part), sum(r.privacy_lost for r in part),
                   sum(bool(r.missing) for r in part), round(statistics.median(times), 1),
                   round(p95, 1), refused, right_refused)  # fmt: skip


def record(rows: list[Row], *, bar: int | None, commit: str, power: str) -> dict[str, Any]:
    """Counts and ids only: no Telugu, no English."""
    return {
        "slice": "telugu_reading", "version": 1, "reviewed": False, "commit": commit,
        "power": power, "bar": bar,
        **{split: asdict(summarise(rows, split, bar)) for split in SPLITS},
        "wrong": sorted(r.id for r in rows if not r.right),
    }  # fmt: skip


def render(rows: list[Row], bar: int | None) -> str:
    lines = ["Telugu read by IndicTrans2 (top-tier E5); the slice is NOT native-reviewed yet.", ""]
    for split in SPLITS:
        s = summarise(rows, split, bar)
        lines.append(
            f"{split:5}  right {s.right}/{s.n}  decided as the English {s.same}/{s.n}  "
            f"wrong dispatches {s.wrong_dispatch}  dispatches lost {s.lost}  "
            f"privacy lost {s.privacy_lost}  words lost {s.words_lost}  "
            f"(the rules read {s.read_by_rules})  p50 {s.p50_ms} ms  p95 {s.p95_ms} ms"
        )
        if bar is not None:
            lines.append(f"       round-trip bar {bar}: stops {s.refused_at_bar} wrong, "
                         f"refuses {s.right_refused_at_bar} right")  # fmt: skip
    lines.append("")
    lines.append("round-trip bar: " + (f"{bar} (chosen on dev)" if bar is not None
                                       else "none separates wrong readings on dev"))  # fmt: skip
    lines.append("")
    for row in rows:
        if not row.right:
            why = ", ".join(
                [w for w, on in (("decided otherwise", not row.same),
                                 ("WRONG DISPATCH", row.wrong_dispatch),
                                 ("privacy lost", row.privacy_lost)) if on]
                + ([f"lost {'/'.join(row.missing)}"] if row.missing else [])
            )  # fmt: skip
            lines.append(f'  {row.id} ({row.split}, {row.kind}): {why}; read "{row.english}"')
    return "\n".join(lines)
