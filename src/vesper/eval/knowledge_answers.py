"""`vesper eval --knowledge-answers`: what the local model's explanation is worth (P5).

Asked of the pinned mini-library with the real local model. An answerable question scores whether
an explanation was shown, how many of its sentences held, and whether the kept sentences carry the
answer's phrases; an unanswerable one scores whether an explanation was written anyway. Dev may be
used to choose; fresh is the measure. Kept sentences pass the rule by construction, so "kept" is
never reported as accuracy on its own.
"""

import statistics
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from vesper.core import knowledge_answer as ka
from vesper.eval.knowledge import DEV, FRESH, load  # noqa: F401 - the slices callers name


def _carried(entry: dict[str, Any], kept: Sequence[str]) -> bool:
    joined = " ".join(" ".join(kept).lower().split())
    return all(phrase.lower() in joined for phrase in entry["contains"])


def score(library: Any, path: Path, *, providers: Sequence[Any], runtime_for: Any,
          every: int = 1) -> dict[str, Any]:  # fmt: skip
    counts = {"answerable": 0, "explained": 0, "passages_only": 0, "phrase_in_explanation": 0,
              "none": 0, "none_gated": 0, "none_explained": 0,
              "sentences_kept": 0, "sentences_dropped": 0}  # fmt: skip
    times: list[float] = []
    for entry in load(path)[::every]:
        found = library.find(entry["q"])
        is_none = entry["type"] == "none"
        counts["none" if is_none else "answerable"] += 1
        if found.answerable is False or not found.passages:
            counts["none_gated"] += is_none
            continue
        started = time.perf_counter()
        done = ka.answer(entry["q"], found, providers=providers, runtime_for=runtime_for)
        times.append(time.perf_counter() - started)
        counts["sentences_kept"] += len(done.kept)
        counts["sentences_dropped"] += done.dropped
        explained = done.status == "answered"
        if is_none:
            counts["none_explained"] += explained
        else:
            counts["explained"] += explained
            counts["passages_only"] += not explained
            counts["phrase_in_explanation"] += explained and _carried(entry, done.kept)
    times.sort()
    return {
        **counts,
        "s_p50": round(statistics.median(times), 1) if times else None,
        "s_p95": round(times[int(0.95 * len(times))], 1) if times else None,
    }
