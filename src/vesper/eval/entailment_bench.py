"""B1's measurement: does an entailment check make the library's shown sentences right?

The plan's gate: **95% precision of shown sentences and at most 5% of unanswerable questions
explained**, on a fresh slice, with the checker's time reported. P5 measured 83% (25 of 30 read)
and 12.5% with the rule alone.

How it is measured, so nothing is graded by what is being tested:

1. **Collect** (``collect``): every question of the knowledge slices through the real path, the
   pinned mini-library (a scratch store) and the real local model, exactly as
   ``core/knowledge_answer.answer`` does. Every cited sentence is kept with the passages it cites
   and the rule's verdict, in ``data/eval/entailment/sentences.jsonl`` (open-licensed book text
   and the model's sentences only).
2. **Label** by reading, before any checker score is computed: each sentence the rule keeps,
   beside its passages, holds or does not (``labels.jsonl``, ``labelled_by`` recorded).
3. **Score** each checker on every rule-kept sentence (``scores-<model>.jsonl``, with times).
4. **Measure**: the threshold is chosen on dev only (``choose_threshold``), then fresh is
   measured once with it. A question is explained only when at least a third of its sentences
   are kept, as ``knowledge_answer.MIN_KEPT_SHARE`` says.
"""

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from vesper.core import knowledge_answer as ka

TARGET_PRECISION = 0.95
TARGET_UNANSWERED = 0.05
GRID = tuple(round(i * 0.05, 2) for i in range(1, 20))  # 0.05 .. 0.95


def folder() -> Path:
    from vesper.core.paths import data_dir

    return data_dir() / "eval" / "entailment"


def sentence_key(slice_name: str, question: str, claim: str) -> str:
    return hashlib.sha256(f"{slice_name}\x1f{question}\x1f{claim}".encode()).hexdigest()[:16]


def _claim(sentence: str) -> str:
    return " ".join(ka._CITE.sub("", sentence).split()).replace(" .", ".")  # noqa: SLF001


def sentence_records(slice_name: str, question: str, output: str,
                     shown: Sequence[Any]) -> list[dict[str, Any]]:  # fmt: skip
    """Every cited sentence of a model's output as the check sees it (three words or more)."""
    records = []
    for sentence in ka._sentences(output):  # noqa: SLF001 - the answer's own splitting
        claim = _claim(sentence)
        if len(claim.split()) < 3:
            continue
        numbers = [int(n) for n in ka._CITE.findall(sentence)]  # noqa: SLF001
        valid = [n for n in numbers if 1 <= n <= len(shown)]
        records.append({
            "key": sentence_key(slice_name, question, claim),
            "claim": claim,
            "premise": " ".join(shown[n - 1].text for n in valid),
            "rule": not ka._holds(sentence, shown),  # noqa: SLF001
        })  # fmt: skip
    return records


def collect(library: Any, entries: Iterable[Mapping[str, Any]], runtime: Any, *,
            slice_name: str) -> list[dict[str, Any]]:  # fmt: skip
    """Each question through the library and the local model, as the request path does."""
    from dataclasses import replace

    questions = []
    for number, entry in enumerate(entries):
        found = library.find(entry["q"])
        record: dict[str, Any] = {"slice": slice_name, "id": entry.get("id", f"{number:03d}"),
                                  "type": entry["type"], "gated": False, "abstained": False,
                                  "sentences": []}  # fmt: skip
        if found.answerable is False or not found.passages:
            record["gated"] = True
            questions.append(record)
            continue
        done = ka.answer(
            entry["q"], found, providers=runtime.ladder,
            runtime_for=lambda rungs: replace(runtime, ladder=list(rungs)),
        )  # fmt: skip
        result = done.call.result if done.call is not None else None
        output = str(result.value) if result is not None and result.succeeded else ""
        record["abstained"] = ka.verify(output, done.passages).abstained
        record["sentences"] = sentence_records(slice_name, record["id"], output, done.passages)
        record["model_ms"] = round(done.duration_ms)
        questions.append(record)
    return questions


def shown(question: Mapping[str, Any], keep: Callable[[Mapping[str, Any]], bool]) -> list[str]:
    """The keys of the sentences shown for a question under a policy (rule, then ``keep``)."""
    if question["gated"] or question["abstained"] or not question["sentences"]:
        return []
    kept = [s["key"] for s in question["sentences"] if s["rule"] and keep(s)]
    if kept and len(kept) / len(question["sentences"]) >= ka.MIN_KEPT_SHARE:
        return kept
    return []


def _policy(scores: Mapping[str, float], threshold: float | None) -> Callable[[Any], bool]:
    if threshold is None:
        return lambda sentence: True
    return lambda sentence: scores.get(sentence["key"], 0.0) >= threshold


def measure(questions: Sequence[Mapping[str, Any]], labels: Mapping[str, bool],
            scores: Mapping[str, float], *, threshold: float | None) -> dict[str, Any]:  # fmt: skip
    """Precision of what is shown and unanswerables explained, under the rule (``threshold``
    None) or the rule and the checker at ``threshold``."""
    keep = _policy(scores, threshold)
    shown_keys: list[str] = []
    none = none_explained = answerable = explained = 0
    for question in questions:
        keys = shown(question, keep)
        if question["type"] == "none":
            none += 1
            none_explained += bool(keys)
        else:
            answerable += 1
            explained += bool(keys)
        shown_keys += keys
    held = sum(1 for key in shown_keys if labels.get(key) is True)
    unlabelled = sum(1 for key in shown_keys if key not in labels)
    return {
        "threshold": threshold, "shown": len(shown_keys), "held": held, "unlabelled": unlabelled,
        "precision": round(held / len(shown_keys), 4) if shown_keys else None,
        "answerable": answerable, "explained": explained,
        "none": none, "none_explained": none_explained,
        "none_share": round(none_explained / none, 4) if none else None,
    }  # fmt: skip


def choose_threshold(questions: Sequence[Mapping[str, Any]], labels: Mapping[str, bool],
                     scores: Mapping[str, float], *,
                     target: float = TARGET_PRECISION) -> float:  # fmt: skip
    """On dev only: the lowest threshold whose precision reaches ``target``; else the most
    precise (the lowest of those)."""
    best, best_precision = GRID[-1], -1.0
    for threshold in GRID:
        found = measure(questions, labels, scores, threshold=threshold)
        precision = found["precision"] if found["precision"] is not None else -1.0
        if precision >= target:
            return threshold
        if precision > best_precision:
            best, best_precision = threshold, precision
    return best


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
                    encoding="utf-8")  # fmt: skip
