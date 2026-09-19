"""Scoring the side-effect classifier (Phase 2 step 1).

Three instruments, reported apart and never averaged together (the owner's rule for a
sample this small):

- **Derived slices** (committed, ``golden/side-effects-derived*.yaml``): real how-to
  questions from the imported history restated as the instructions they imply. Test
  data only. An under-classification here is a wrong decision and fails ``vesper eval``.
- **Golden-set dispatches raised above their spec**: the keystroke cost once the
  confirmation gate exists. Reported, never gating.
- **Private labelled samples** (``data/side_effects/``, gitignored, opt-in with
  ``--side-effect-samples``): the real distribution of imported requests. Printed as
  counts only; no request text leaves this module.

Under-classification means a prediction below the true level. It is the number that
matters: over-classifying costs a keystroke, under-classifying costs a file.
"""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from vesper.core.enums import SideEffectLevel
from vesper.memory import sqlite as db
from vesper.safety.side_effects import RULES_VERSION, assess, classify, rank

GOLDEN_DIR = Path(__file__).parent / "golden"
DERIVED_GLOB = "side-effects-derived*.yaml"


class SideEffectSetError(ValueError):
    """A derived slice or a private sample is malformed."""


@dataclass(frozen=True, slots=True)
class SliceResult:
    name: str
    frozen_rules: str  # the rules version the slice was frozen against
    total: int
    under: tuple[str, ...]  # entry ids predicted below their label
    over: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "frozen_rules": self.frozen_rules,
            "total": self.total,
            "under": list(self.under),
            "over": self.over,
        }


@dataclass(frozen=True, slots=True)
class SampleResult:
    name: str
    scored: int
    above_none: int
    under: int
    over: int
    over_to_irreversible: int
    purged: int = 0  # labelled when the rules froze, gone from the store since (purge, forget)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "purged": self.purged,
            "scored": self.scored,
            "above_none": self.above_none,
            "under": self.under,
            "over": self.over,
            "over_to_irreversible": self.over_to_irreversible,
        }


@dataclass(slots=True)
class SideEffectReport:
    rules_version: str
    slices: list[SliceResult] = field(default_factory=list)
    golden_dispatches: int = 0
    golden_raised: list[str] = field(default_factory=list)
    samples: list[SampleResult] = field(default_factory=list)

    @property
    def regressions(self) -> list[str]:
        """Derived instructions predicted below their level: wrong decisions."""
        return [f"{s.name}:{entry}" for s in self.slices for entry in s.under]

    def as_dict(self) -> dict[str, Any]:
        return {
            "rules_version": self.rules_version,
            "derived_slices": [s.as_dict() for s in self.slices],
            "golden_raised": {"of": self.golden_dispatches, "entries": self.golden_raised},
            "samples": [s.as_dict() for s in self.samples],
        }


# ---------------------------------------------------------------- derived slices
def load_slice(path: Path) -> tuple[str, list[tuple[str, str, SideEffectLevel]]]:
    """(frozen rules version, [(id, request, label)]) from one derived slice file."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise SideEffectSetError(f"{path.name}: expected a mapping with an entries list")
    frozen = str((data.get("frozen_rules") or {}).get("rules_version", "?"))
    entries = []
    seen: set[str] = set()
    for raw in data["entries"]:
        entry_id, request, label = raw.get("id"), raw.get("request"), raw.get("label")
        if not entry_id or not request or entry_id in seen:
            raise SideEffectSetError(f"{path.name}: entry {entry_id!r} lacks an id or request")
        try:
            level = SideEffectLevel(label)
        except ValueError as error:
            raise SideEffectSetError(f"{path.name}: {entry_id}: unknown label {label!r}") from error
        seen.add(entry_id)
        entries.append((entry_id, request, level))
    return frozen, entries


def score_slice(path: Path) -> SliceResult:
    frozen, entries = load_slice(path)
    under, over = [], 0
    for entry_id, request, label in entries:
        difference = rank(classify(request).level) - rank(label)
        if difference < 0:
            under.append(entry_id)
        over += difference > 0
    return SliceResult(path.stem, frozen, len(entries), tuple(under), over)


# ---------------------------------------------------------------- private samples
_CODES = {
    "N": SideEffectLevel.NONE,
    "R": SideEffectLevel.FILESYSTEM_READ,
    "NET": SideEffectLevel.NETWORK,
    "W": SideEffectLevel.FILESYSTEM_WRITE,
    "A": SideEffectLevel.APP_STATE,
    "I": SideEffectLevel.IRREVERSIBLE,
}
# The imported history marks attachments inline; live requests never carry the marker.
_ATTACHMENT_MARKER = re.compile(r"\[attached:[^\]]*\]")
# name -> (candidates file, split, labels file). Unlisted indices are NONE; X excludes.
PRIVATE_SAMPLES = {
    "train": ("candidates.json", "train", "train_labels.txt"),
    "held_out_1": ("candidates.json", "held_out", "heldout_labels.txt"),
    "held_out_2": ("heldout2_candidates.json", "held_out_2", "heldout2_labels.txt"),
}


def _labelled(
    samples_dir: Path, store: db.Connection, name: str
) -> Iterator[tuple[str | None, SideEffectLevel]]:
    """(text, label) per labelled item; text is None for an item purged or forgotten since
    the freeze, which the caller counts rather than skipping: a sample never shrinks
    silently, and a number from before a purge is not reproducible after it."""
    candidates_file, split, labels_file = PRIVATE_SAMPLES[name]
    candidates = json.loads((samples_dir / candidates_file).read_text(encoding="utf-8"))
    items = [c for c in candidates if c.get("split") == split]  # tombstones keep their split
    labels: dict[int, str] = {}
    for line in (samples_dir / labels_file).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            index, code, *_ = line.split("|")
            labels[int(index)] = code
    for index, item in enumerate(items):
        code = labels.get(index, "N")
        if code == "X":
            continue
        row = None
        if not item.get("forgotten"):
            row = store.execute(
                "SELECT raw_text FROM traces WHERE id = ?", (item["id"],)
            ).fetchone()
        if row is None:
            yield None, _CODES[code]  # purged or forgotten since the freeze
            continue
        text = _ATTACHMENT_MARKER.sub("", row[0] or "").strip()
        if not text:
            continue  # an attachment with no words: never labelled text, as at the freeze
        yield text, _CODES[code]


def score_samples(samples_dir: Path, store_path: Path) -> list[SampleResult]:
    """Counts on the private labelled samples. Missing samples are skipped silently."""
    if not samples_dir.is_dir() or not store_path.is_file():
        return []
    results = []
    store = db.connect(store_path, read_only=True)  # encrypted or not
    try:
        for name, (candidates_file, _, labels_file) in PRIVATE_SAMPLES.items():
            if not (samples_dir / candidates_file).is_file():
                continue
            if not (samples_dir / labels_file).is_file():
                continue
            scored = above = under = over = to_irreversible = purged = 0
            for text, label in _labelled(samples_dir, store, name):
                if text is None:
                    purged += 1
                    continue
                got = classify(text).level
                scored += 1
                above += label is not SideEffectLevel.NONE
                difference = rank(got) - rank(label)
                under += difference < 0
                if difference > 0:
                    over += 1
                    to_irreversible += got is SideEffectLevel.IRREVERSIBLE
            results.append(SampleResult(name, scored, above, under, over, to_irreversible, purged))
    finally:
        store.close()
    return results


# ---------------------------------------------------------------- the report
def score_side_effects(
    golden: Any,
    registry: Any,
    *,
    derived_dir: Path = GOLDEN_DIR,
    samples_dir: Path | None = None,
    store_path: Path | None = None,
) -> SideEffectReport:
    report = SideEffectReport(rules_version=RULES_VERSION)
    paths = sorted(derived_dir.glob(DERIVED_GLOB), key=lambda p: (len(p.stem), p.stem))
    report.slices = [score_slice(path) for path in paths]  # in the order they were made
    for entry in golden.entries:
        if not entry.capability:
            continue
        report.golden_dispatches += 1
        if assess(entry.request, registry.get(entry.capability).side_effects).raised:
            report.golden_raised.append(entry.id)
    if samples_dir is not None and store_path is not None:
        report.samples = score_samples(samples_dir, store_path)
    return report


def format_side_effects(report: SideEffectReport) -> str:
    lines = ["", f"side effects (rules {report.rules_version})"]
    for result in report.slices:
        under = f"   {', '.join(result.under)}" if result.under else ""
        lines.append(
            f"  {result.name:26} {len(result.under)} of {result.total} under-classified, "
            f"{result.over} over   (frozen as rules {result.frozen_rules}){under}"
        )
    lines.append(
        f"  raised above the spec      {len(report.golden_raised)} of "
        f"{report.golden_dispatches} golden-set dispatches (a confirmation each, once gated)"
    )
    for sample in report.samples:
        lines.append(
            f"  private {sample.name:18} {sample.under} of {sample.above_none} above NONE "
            f"under-classified; {sample.over} of {sample.scored} over "
            f"({sample.over_to_irreversible} to IRREVERSIBLE); "
            f"{sample.purged} purged since freeze"
        )
    return "\n".join(lines)
