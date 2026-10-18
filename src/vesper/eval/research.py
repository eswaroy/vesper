"""`vesper eval --research`: when does a paper belong to a topic the owner follows?
(golden/research.yaml, 2026-10-17, feature 2 of the engineer features).

Two methods, every (topic, paper) pair of the slice scored by each on what the radar reads, the
title and its abstract (a paper labelled with the topic is a positive, every other pair a
negative):

- **words**, the radar's own rule (``capabilities/tools/research.matches``): every word of one of
  the topic's alternatives is in the paper's title or abstract. What the radar uses.
- **similarity**, cosine between the topic and the paper (bge-small): measured, not used. The
  slice's rule picks its threshold: the lowest at which precision is at least
  ``PRECISION_FLOOR``.
"""

from pathlib import Path
from typing import Any

import yaml

SLICE = Path(__file__).parent / "golden" / "research.yaml"
PRECISION_FLOOR = 0.90
THRESHOLDS = tuple(round(0.60 + 0.01 * step, 2) for step in range(31))  # 0.60 .. 0.90


def _load(path: Path) -> tuple[dict[str, str], list[dict[str, Any]]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data["topics"], data["papers"]


def _text(paper: dict[str, Any]) -> str:
    return f"{paper['title']}. {paper.get('abstract') or ''}".strip()


def word_rule(path: Path = SLICE) -> dict[str, Any]:
    """The radar's rule over every pair: shown, right, precision, recall."""
    from vesper.capabilities.tools.research import matches, words

    topics, papers = _load(path)
    shown = right = positives = 0
    for paper in papers:
        have = words(_text(paper))
        for key, topic in topics.items():
            labelled = key in (paper["topics"] or [])
            hit = matches(topic, have)
            positives += labelled
            shown += hit
            right += hit and labelled
    return {"shown": shown, "right": right, "positives": positives,
            "precision": right / shown if shown else 1.0,
            "recall": right / positives if positives else 0.0}  # fmt: skip


def pairs(embedder: Any, path: Path = SLICE) -> list[tuple[float, bool]]:
    """(similarity, labelled) for every topic and paper of the slice."""
    topics, papers = _load(path)
    keys = list(topics)
    topic_vectors = embedder.embed([topics[k] for k in keys])
    paper_vectors = embedder.embed([_text(p) for p in papers])
    scored = []
    for paper, vector in zip(papers, paper_vectors, strict=True):
        for key, topic in zip(keys, topic_vectors, strict=True):
            similarity = sum(a * b for a, b in zip(vector, topic, strict=True))
            scored.append((float(similarity), key in (paper["topics"] or [])))
    return scored


def table(scored: list[tuple[float, bool]], thresholds=THRESHOLDS) -> list[dict[str, Any]]:
    """Precision and recall at each threshold (ascending)."""
    positives = sum(1 for _, labelled in scored if labelled)
    rows = []
    for threshold in thresholds:
        right = sum(1 for s, labelled in scored if labelled and s >= threshold)
        shown = sum(1 for s, _ in scored if s >= threshold)
        rows.append({
            "threshold": threshold, "shown": shown, "right": right,
            "precision": right / shown if shown else 1.0,
            "recall": right / positives if positives else 0.0,
        })  # fmt: skip
    return rows


def chosen(rows: list[dict[str, Any]], floor: float = PRECISION_FLOOR) -> dict[str, Any] | None:
    """The slice's rule: the lowest threshold whose precision is at least ``floor``."""
    for row in rows:
        if row["right"] and row["precision"] >= floor:
            return row
    return None
