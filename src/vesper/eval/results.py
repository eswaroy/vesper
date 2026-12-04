"""Versioned evaluation results (Phase 6, deliverable 2): the project's measurement history in git.

``vesper eval --record`` appends one line to ``eval/results/golden.jsonl``, a committed file:
the golden set's version and content hash, every headline number with its asymmetric
counterpart, which visible entries failed, the held-out slice's aggregates and hash, the commit
the working tree sat on, and whether the laptop was on battery (timings are then upper bounds).
``git log -p src/vesper/eval/results/golden.jsonl`` is then the project's measurement history,
without re-reading commit messages for a number. ``vesper eval --history`` prints it.

**Append-only**: a line is never rewritten or removed, and a line older than the last is
refused. **Content-free**: ids, rates, counts and hashes; never a request (the visible entries'
words are public, but the held-out slice's are the owner's: only its aggregates are kept).

**The held-out gate.** A recorded line is the baseline for its slice: ``vesper eval`` fails when
the held-out slice, *with the same hash*, has more wrong decisions than its last record. The
slice is never perfect (it is real requests), so the gate is "no worse than recorded", never
"zero". A new slice (labels added or forgotten) has no baseline until it is recorded.

Off the always-run path: read and written by ``vesper eval`` only.
"""

import hashlib
import json
import subprocess
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

RESULTS_DIR = Path(__file__).parent / "results"
RESULTS = RESULTS_DIR / "golden.jsonl"
FORMAT = 1


class ResultsError(ValueError):
    """The results file is not append-only, or a line is not one this code writes."""


def golden_hash(path: Path) -> str:
    """The golden file's content hash, line endings folded (a checkout may write CRLF)."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def base_commit(repo: Path) -> tuple[str | None, bool | None]:
    """(short HEAD, whether the tracked files differ from it), through the project's own git.

    The line is committed together with the change it measures, so HEAD is the commit the
    measured tree sat on. (None, None) when git or the repository is not there.
    """
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    try:
        git = resolve_binary("git")
    except BinaryUnavailableError:
        return None, None
    base = [str(git), "-C", str(repo)]
    try:
        head = subprocess.run(
            [*base, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=20,
        )  # fmt: skip
        status = subprocess.run(
            [*base, "status", "--porcelain", "--untracked-files=no"],
            capture_output=True, text=True, timeout=20,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None, None
    if head.returncode != 0:
        return None, None
    return head.stdout.strip() or None, bool(status.stdout.strip())


def build_line(
    *,
    golden_version: int,
    golden_sha: str,
    visible: Mapping[str, Any],
    held_out: Mapping[str, Any] | None,
    slices: Mapping[str, Any],
    commit: str | None,
    dirty: bool | None,
    power: str,
    note: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    """One record. ``visible`` is ``EvalReport.as_dict()``; ``held_out`` its sealed summary."""
    keep = (
        "entries", "routing_accuracy", "recall_at_1", "false_dispatch_rate",
        "refusal_accuracy", "clarify_rate", "route_accuracy", "route_entries",
        "model_answered", "unanswered", "regressions", "known_misses", "fixed_misses",
        "executed_entries", "execution_success_rate", "end_to_end_rate", "resolve_ms_p50",
        "resolve_ms_p95", "execution_ms_p50", "execution_ms_p95", "model_calls",
        "not_copied_from_specs", "questions",
    )  # fmt: skip
    record_visible = {key: visible[key] for key in keep if key in visible}
    for key in ("model_answered", "unanswered"):  # lists of ids in the report: counts here
        if isinstance(record_visible.get(key), list):
            record_visible[key] = len(record_visible[key])
    record_visible["failed"] = sorted(f["id"] for f in visible.get("failures", ()))
    when = (now or datetime.now().astimezone()).isoformat(timespec="seconds")
    return {
        "format": FORMAT,
        "ts": when,
        "commit": commit,
        "dirty": dirty,
        "power": power,
        "golden": {"version": golden_version, "sha256": golden_sha[:16]},
        "visible": record_visible,
        "held_out": dict(held_out) if held_out else None,
        "slices": dict(slices),
        **({"note": note} if note else {}),
    }


def read(path: Path | None = None) -> list[dict[str, Any]]:
    path = path or RESULTS
    if not path.is_file():
        return []
    lines = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            line = json.loads(raw)
        except ValueError as error:
            raise ResultsError(f"{path.name} line {number} is not JSON: {error}") from None
        if not isinstance(line, dict) or line.get("format") != FORMAT:
            raise ResultsError(f"{path.name} line {number} is not a results line")
        lines.append(line)
    return lines


def append(line: Mapping[str, Any], path: Path | None = None) -> Path:
    """Add one line at the end. Refused if it is older than the last (append-only, in order)."""
    path = path or RESULTS
    existing = read(path)
    if existing and str(line["ts"]) < str(existing[-1]["ts"]):
        raise ResultsError("a results line may not be older than the last one recorded")
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(line, sort_keys=True, separators=(",", ":")) + "\n"
    with path.open("ab") as handle:  # bytes: LF on every platform
        handle.write(encoded.encode("utf-8"))
    return path


def last_for_slice(lines: Sequence[Mapping[str, Any]], slice_hash: str) -> dict | None:
    """The newest recorded held-out result for this exact slice, or None."""
    for line in reversed(lines):
        held = line.get("held_out") or {}
        if held.get("hash") == slice_hash and held.get("scored", True):
            return dict(line)
    return None


def held_out_regression(
    lines: Sequence[Mapping[str, Any]], slice_hash: str, wrong_now: int
) -> str | None:
    """Why the held-out slice fails the gate, or None. Only against the same slice's record."""
    recorded = last_for_slice(lines, slice_hash)
    if recorded is None:
        return None
    before = int(recorded["held_out"].get("wrong", 0))
    if wrong_now > before:
        return (
            f"held-out slice: {wrong_now} wrong decision(s), more than the {before} recorded "
            f"at {recorded.get('commit') or 'an earlier run'} ({recorded['ts'][:10]}). Find the "
            "kind (wrong by expected outcome) and add visible entries of it; never look at the "
            "slice"
        )
    return None


def format_history(lines: Sequence[Mapping[str, Any]]) -> str:
    """The recorded runs, oldest first: one row each."""
    if not lines:
        return "No results recorded yet: `vesper eval --record` adds the first."
    header = (
        f"{'date':10}  {'commit':8} {'golden':6} {'n':>4} {'routing':>7} {'recall':>6} "
        f"{'fresh':>6} {'false':>5} {'route':>6} {'wrong':>5}  held-out"
    )
    rows = [header]
    for line in lines:
        visible = line.get("visible", {})
        fresh = (visible.get("not_copied_from_specs") or {}).get("recall_at_1")
        held = line.get("held_out") or {}
        held_text = (
            f"{held.get('entries', 0)} @ {held.get('hash', '')[:8]}: routing "
            f"{_pct(held.get('routing_accuracy'))}, wrong {held.get('wrong', 0)}"
            if held.get("entries")
            else "-"
        )
        rows.append(
            f"{line['ts'][:10]}  {(line.get('commit') or '?')[:8]:8} "
            f"v{line['golden']['version']:<5} {visible.get('entries', 0):>4} "
            f"{_pct(visible.get('routing_accuracy')):>7} {_pct(visible.get('recall_at_1')):>6} "
            f"{_pct(fresh):>6} {_pct(visible.get('false_dispatch_rate')):>5} "
            f"{_pct(visible.get('route_accuracy')):>6} {visible.get('regressions', 0):>5}  "
            f"{held_text}" + (f"  ({line['power']})" if line.get("power") == "battery" else "")
        )
    return "\n".join(rows)


def _pct(value: Any) -> str:
    return "-" if value is None else f"{float(value) * 100:.1f}"
