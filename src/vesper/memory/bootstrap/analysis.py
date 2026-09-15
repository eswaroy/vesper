"""Bootstrap task analysis: what do I actually ask for, and how often does it recur?

Runs entirely on this machine: HDBSCAN over the stored local embeddings, class-based
TF-IDF for keywords (statistics, no language model), and similarity to the starter
twelve's intent examples. History is never sent to a provider.

Two outputs with different audiences:
- ``summary_lines``: content-free (sizes, conversations, tools, file types, matches).
  Safe for terminals, logs and assistants.
- ``render_report``: adds keywords and example questions. Private — written only to
  ``data/reports/`` (local, gitignored).

Measured on the real catalogue (2026-09-15, bge-small-en-v1.5):
- a held-out example picks its own capability only 54% of the time, its family 71%;
- at similarity 0.70, 79% of held-out examples match a starter capability and 0 of 8
  generic questions do (max 0.632).
So the headline number is the *tool-shaped share*; per-capability attribution is low
confidence, and only an *absence* of matches is strong evidence.
"""

import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import numpy as np

from vesper.memory.bootstrap.starter_catalogue import STARTER_TWELVE
from vesper.memory.traces import Embedder, TraceStore

TOOL_SHAPED_THRESHOLD = 0.70
STRONG_THRESHOLD = 0.75
RECURRING_CONVERSATIONS = 3  # plan: a gap cluster is actionable at >= 3 occurrences
DEFAULT_MIN_CLUSTER_SIZE = 3  # chosen by sweep: most clusters spanning >= 3 conversations
DEFAULT_MIN_SAMPLES = 2
EXAMPLES_PER_CLUSTER = 3
# HDBSCAN can attach far-away points to a cluster, inflating its conversation count
# and faking recurrence. Measured 2026-09-15: absorbed outliers sat at 0.25 cosine to
# their cluster centre; every real member of the 56 real clusters was >= 0.77.
# HDBSCAN's own membership probability cannot separate them (real p5 = 0.00).
MIN_CENTROID_SIMILARITY = 0.60

FAMILY = {
    "doc.convert": "documents",
    "pdf.extract_text": "documents",
    "pdf.merge_split_rotate": "documents",
    "docx.create_from_markdown": "documents",
    "text.diff_and_merge": "documents",
    "fs.organise": "files",
    "fs.search": "files",
    "app.open": "files",
    "xlsx.read_write_formula": "spreadsheets",
    "web.fetch_clean": "web",
    "project.scaffold_docs": "project docs",
    "media.convert": "media",
}

_ATTACHMENT_NOTE = re.compile(r"\[attached: \d+ files?: ([^\]]+)\]")
_NOTE_ONLY = re.compile(r"^\s*\[attached: [^\]]*\]\s*$")
_EXTRA_STOP_WORDS = {
    "please", "pls", "want", "need", "like", "make", "help", "use", "using", "just", "know",
    "tell", "give", "hi", "hey", "hello", "thanks", "thank", "ok", "okay", "yes", "sure",
    "bro", "also", "can", "could", "would", "should", "im", "dont", "does", "did", "let",
    "way", "good", "best", "better", "right", "get", "got", "ll", "ve", "re", "attached",
    "file", "files", "pii", "redacted", "one", "new", "now", "really", "thing", "things",
}  # fmt: skip


@dataclass(slots=True)
class Point:
    trace_id: str
    session_id: str
    ts: float
    text: str  # stored (masked, redacted) request text
    words: str  # text without the attachment note
    attachment_types: list[str]
    signals: dict[str, Any]
    tools: set[str]
    vector: np.ndarray
    best_capability: str | None = None
    best_score: float = 0.0


@dataclass(slots=True)
class TaskCluster:
    label: int
    size: int
    conversations: int
    months: int
    first_ts: float
    last_ts: float
    tools: Counter[str]  # questions whose answer used the tool
    attachment_types: Counter[str]
    signals: Counter[str]
    capability_matches: Counter[str]  # members with best starter match >= threshold
    trace_ids: list[str]
    keywords: list[str] = field(default_factory=list)
    examples: list[str] = field(default_factory=list)  # private: report only

    @property
    def recurring(self) -> bool:
        return self.conversations >= RECURRING_CONVERSATIONS

    @property
    def tool_shaped_share(self) -> float:
        return sum(self.capability_matches.values()) / self.size if self.size else 0.0

    @property
    def nearest_capability(self) -> str | None:
        return self.capability_matches.most_common(1)[0][0] if self.capability_matches else None


@dataclass(slots=True)
class TaskAnalysis:
    generated_at: float
    sources: Counter[str]
    questions: int  # with words, clustered or not
    file_only: Counter[str]  # files in file-only uploads, by type (not clustered)
    file_only_messages: int
    noise: int
    clusters: list[TaskCluster]
    tool_shaped: int
    strong: int
    capability_counts: Counter[str]
    family_counts: Counter[str]
    critical: int
    high: int
    parameters: dict[str, Any]
    assignments: dict[str, int]  # trace_id -> cluster label (-1 = one-off)

    @property
    def recurring_clusters(self) -> list[TaskCluster]:
        return [c for c in self.clusters if c.recurring]


# ------------------------------------------------------------------ analysis
def analyze(
    store: TraceStore,
    embedder: Embedder,
    *,
    min_cluster_size: int = DEFAULT_MIN_CLUSTER_SIZE,
    min_samples: int = DEFAULT_MIN_SAMPLES,
    now: float | None = None,
) -> TaskAnalysis:
    points, file_only, file_only_messages, sources, critical, high = _load_points(store)
    _match_starter_capabilities(points, embedder)
    labels = _cluster([p.vector for p in points], min_cluster_size, min_samples)

    members: dict[int, list[Point]] = defaultdict(list)
    for point, label in zip(points, labels, strict=True):
        if label >= 0:
            members[label].append(point)
    clusters = [_summarise(label, group) for label, group in members.items()]
    _add_keywords(clusters, members)
    clusters.sort(key=lambda c: (-c.conversations, -c.size, c.first_ts))

    matched = [p for p in points if p.best_score >= TOOL_SHAPED_THRESHOLD]
    return TaskAnalysis(
        generated_at=now if now is not None else datetime.now().timestamp(),
        sources=sources,
        questions=len(points),
        file_only=file_only,
        file_only_messages=file_only_messages,
        noise=sum(1 for label in labels if label < 0),
        clusters=clusters,
        tool_shaped=len(matched),
        strong=sum(1 for p in points if p.best_score >= STRONG_THRESHOLD),
        capability_counts=Counter(p.best_capability for p in matched if p.best_capability),
        family_counts=Counter(FAMILY[p.best_capability] for p in matched if p.best_capability),
        critical=critical,
        high=high,
        parameters={
            "min_cluster_size": min_cluster_size,
            "min_samples": min_samples,
            "min_centroid_similarity": MIN_CENTROID_SIMILARITY,
            "tool_shaped_threshold": TOOL_SHAPED_THRESHOLD,
            "embedding_model": getattr(embedder, "model_name", "unknown"),
        },
        assignments={p.trace_id: int(label) for p, label in zip(points, labels, strict=True)},
    )


def _load_points(
    store: TraceStore,
) -> tuple[list[Point], Counter[str], int, Counter[str], int, int]:
    conn = store._conn()
    vectors = {
        row["trace_id"]: np.frombuffer(row["embedding"], dtype=np.float32)
        for row in conn.execute("SELECT trace_id, embedding FROM trace_vec")
    }  # never JOIN against vec0: it returns wrong rows
    tools: dict[str, set[str]] = defaultdict(set)
    for row in conn.execute(
        "SELECT parent_id, executed FROM traces "
        "WHERE parent_id IS NOT NULL AND executed LIKE '%/tool/%'"
    ):
        tools[row["parent_id"]].add(row["executed"].split("/tool/", 1)[1])

    points: list[Point] = []
    file_only: Counter[str] = Counter()
    file_only_messages = 0
    sources: Counter[str] = Counter()
    critical = high = 0
    rows = conn.execute(
        "SELECT id, session_id, ts, entry_point, raw_text, sensitivity, implicit_signals "
        "FROM traces WHERE parent_id IS NULL AND raw_text IS NOT NULL AND raw_text != '' "
        "AND entry_point NOT LIKE 'trigger:%' ORDER BY ts"
    )
    for row in rows:
        sources[row["entry_point"]] += 1
        critical += row["sensitivity"] == "CRITICAL"
        high += row["sensitivity"] == "HIGH"
        text = row["raw_text"]
        types = _attachment_types(text)
        if _NOTE_ONLY.match(text):
            file_only.update(types)
            file_only_messages += 1
            continue
        if row["id"] not in vectors:
            continue  # not embedded yet
        points.append(
            Point(
                trace_id=row["id"],
                session_id=row["session_id"] or row["id"],
                ts=row["ts"],
                text=text,
                words=_ATTACHMENT_NOTE.sub("", text).strip(),
                attachment_types=types,
                signals=json.loads(row["implicit_signals"]) if row["implicit_signals"] else {},
                tools=tools.get(row["id"], set()),
                vector=vectors[row["id"]],
            )
        )
    return points, file_only, file_only_messages, sources, critical, high


def _attachment_types(text: str) -> list[str]:
    match = _ATTACHMENT_NOTE.search(text)
    if not match:
        return []
    types: list[str] = []
    for item in match.group(1).split(","):
        parts = item.strip().split(" ", 1)
        count, kind = (
            (int(parts[0]), parts[1]) if len(parts) == 2 and parts[0].isdigit() else (1, parts[0])
        )
        types.extend([kind] * count)
    return types


def _match_starter_capabilities(points: Sequence[Point], embedder: Embedder) -> None:
    if not points:
        return
    owners = [cap.id for cap in STARTER_TWELVE for _ in cap.examples]
    examples = np.asarray(
        embedder.embed([e for cap in STARTER_TWELVE for e in cap.examples]), dtype=np.float32
    )
    matrix = np.stack([p.vector for p in points]) @ examples.T  # cosine: all unit vectors
    best = matrix.argmax(axis=1)
    for point, index, score in zip(points, best, matrix.max(axis=1), strict=True):
        point.best_capability = owners[int(index)]
        point.best_score = float(score)


def _cluster(vectors: Sequence[np.ndarray], min_cluster_size: int, min_samples: int) -> list[int]:
    if len(vectors) < max(min_cluster_size, 2):
        return [-1] * len(vectors)
    from sklearn.cluster import HDBSCAN

    model = HDBSCAN(
        min_cluster_size=min_cluster_size, min_samples=min_samples, metric="euclidean", copy=True
    )  # euclidean on unit vectors orders pairs exactly like cosine
    matrix = np.stack(vectors)
    labels = [int(label) for label in model.fit_predict(matrix)]
    return _prune_outliers(matrix, labels, min_cluster_size)


def _prune_outliers(matrix: np.ndarray, labels: list[int], min_cluster_size: int) -> list[int]:
    """Return far-from-centre members to noise; dissolve clusters that become too small."""
    labels = list(labels)
    for label in sorted(set(labels) - {-1}):
        members = [i for i, value in enumerate(labels) if value == label]
        centre = matrix[members].mean(axis=0)
        centre /= max(float(np.linalg.norm(centre)), 1e-12)
        for index in members:
            if float(matrix[index] @ centre) < MIN_CENTROID_SIMILARITY:
                labels[index] = -1
        if sum(1 for value in labels if value == label) < min_cluster_size:
            labels = [-1 if value == label else value for value in labels]
    return labels


def _summarise(label: int, group: list[Point]) -> TaskCluster:
    capability_matches = Counter(
        p.best_capability
        for p in group
        if p.best_score >= TOOL_SHAPED_THRESHOLD and p.best_capability
    )
    signal_counts: Counter[str] = Counter()
    for point in group:
        signal_counts.update(k for k, v in point.signals.items() if not k.endswith("_s") and v)
    ordered = sorted(group, key=lambda p: p.ts)
    return TaskCluster(
        label=label,
        size=len(group),
        conversations=len({p.session_id for p in group}),
        months=len({datetime.fromtimestamp(p.ts).strftime("%Y-%m") for p in group}),
        first_ts=ordered[0].ts,
        last_ts=ordered[-1].ts,
        tools=Counter(tool for p in group for tool in p.tools),
        attachment_types=Counter(kind for p in group for kind in p.attachment_types),
        signals=signal_counts,
        capability_matches=capability_matches,
        trace_ids=[p.trace_id for p in ordered],
        examples=_examples(ordered),
    )


def _examples(ordered: list[Point]) -> list[str]:
    """One example per conversation where possible, shortest first."""
    seen: set[str] = set()
    picks: list[Point] = []
    for point in sorted(ordered, key=lambda p: len(p.words)):
        if point.session_id not in seen and point.words:
            seen.add(point.session_id)
            picks.append(point)
        if len(picks) == EXAMPLES_PER_CLUSTER:
            break
    return [_shorten(p.words) for p in picks]


def _shorten(text: str, limit: int = 160) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _add_keywords(
    clusters: list[TaskCluster], members: dict[int, list[Point]], top: int = 6
) -> None:
    """Class-based TF-IDF: terms frequent in one cluster and rare across the others."""
    if not clusters:
        return
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, CountVectorizer

    documents = [" ".join(p.words for p in members[c.label]) for c in clusters]
    vectorizer = CountVectorizer(
        stop_words=sorted(ENGLISH_STOP_WORDS | _EXTRA_STOP_WORDS),
        token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z0-9+#]{2,}\b",  # noqa: S106 - a regex, not a secret
        lowercase=True,
    )
    try:
        counts = vectorizer.fit_transform(documents).toarray().astype(float)
    except ValueError:  # every document was only stop words
        return
    terms = vectorizer.get_feature_names_out()
    term_totals = counts.sum(axis=0)
    average_words = counts.sum() / len(clusters)
    idf = np.log1p(average_words / np.maximum(term_totals, 1))
    for index, cluster in enumerate(clusters):
        row_total = counts[index].sum()
        if row_total == 0:
            continue
        scores = (counts[index] / row_total) * idf
        best = np.argsort(scores)[::-1][:top]
        cluster.keywords = [str(terms[i]) for i in best if scores[i] > 0]


# ------------------------------------------------------------------ output
def _day(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def _top(counter: Counter[str], total: int, n: int = 2) -> str:
    if not counter or not total:
        return "-"
    return ", ".join(
        f"{name} {math.floor(count * 100 / total)}%" for name, count in counter.most_common(n)
    )


def summary_lines(
    analysis: TaskAnalysis, *, show_keywords: bool = False, limit: int = 15
) -> list[str]:
    """Content-free unless ``show_keywords``: never includes question text."""
    a = analysis
    clustered = a.questions - a.noise
    share = (lambda n: f"{n * 100 / a.questions:.0f}%") if a.questions else (lambda n: "-")
    lines = [
        "Task analysis (local only: nothing was sent anywhere)",
        f"Questions with words: {a.questions}  (sources: "
        + ", ".join(f"{k} {v}" for k, v in sorted(a.sources.items()))
        + f")  | file-only uploads: {a.file_only_messages} messages "
        f"({sum(a.file_only.values())} files)",
        f"Grouped into clusters: {clustered} ({share(clustered)}) in {len(a.clusters)} clusters | "
        f"one-off questions: {a.noise} ({share(a.noise)})",
        f"Recurring tasks (in >= {RECURRING_CONVERSATIONS} separate conversations): "
        f"{len(a.recurring_clusters)} clusters, "
        f"{sum(c.size for c in a.recurring_clusters)} questions",
        "",
        f"Tool-shaped share (similarity >= {TOOL_SHAPED_THRESHOLD} to a starter capability): "
        f"{a.tool_shaped} ({share(a.tool_shaped)}) | "
        f">= {STRONG_THRESHOLD}: {a.strong} ({share(a.strong)})",
        "  by family (~71% reliable): "
        + (", ".join(f"{k} {v}" for k, v in a.family_counts.most_common()) or "-"),
        "  starter capabilities with NO match at all: "
        + (", ".join(c.id for c in STARTER_TWELVE if a.capability_counts[c.id] == 0) or "none"),
        f"Privacy: CRITICAL {a.critical}, HIGH {a.high} of {sum(a.sources.values())} requests",
        "",
        "Top recurring and largest clusters:",
    ]
    header = (
        f"  {'#':>2} {'cluster':>7} {'qs':>4} {'convs':>5} {'months':>6}  {'tool-shaped':>11}  "
        f"{'nearest starter':<24} {'tools Claude used':<32} files"
    )
    lines.append(header + ("  keywords" if show_keywords else ""))
    for rank, c in enumerate(a.clusters[:limit], start=1):
        row = (
            f"  {rank:>2} {'C' + str(c.label):>7} {c.size:>4} {c.conversations:>5} {c.months:>6}  "
            f"{c.tool_shaped_share * 100:>10.0f}%  {(c.nearest_capability or '-'):<24} "
            f"{_top(c.tools, c.size):<32} "
            f"{_top(c.attachment_types, sum(c.attachment_types.values()), 1)}"
        )
        if show_keywords:
            row += "  " + ", ".join(c.keywords[:4])
        lines.append(row)
    return lines


def render_report(analysis: TaskAnalysis) -> str:
    """Private markdown report with keywords and example questions. Local only."""
    a = analysis
    out = [
        f"# Task analysis — {_day(a.generated_at)}",
        "",
        "> **Private.** Generated locally from your own traces. Contains keywords and example",
        "> questions. Stored in `data/reports/` (gitignored). Do not commit or share it.",
        "",
        "## Summary",
        "",
        "```",
        *summary_lines(a, show_keywords=True, limit=len(a.clusters)),
        "```",
        "",
        "## How to read this",
        "",
        "- **conversations** is what matters: a task asked in many separate conversations recurs;",
        "  many messages in one conversation are follow-ups, not a recurring task.",
        f"- **tool-shaped** = similarity >= {TOOL_SHAPED_THRESHOLD} to a starter capability's "
        "examples."
        " It estimates what tools could handle; it is not a measurement.",
        "- **nearest starter** is low confidence (54% correct on held-out examples). Only an",
        "  *absence* of matches is strong evidence.",
        "",
        "## Decisions this informs",
        "",
        "### Starter-twelve swaps (at most four, each backed by a named cluster)",
        "",
        "Recurring clusters that no starter capability matches:",
        "",
    ]
    gaps = [c for c in a.recurring_clusters if c.tool_shaped_share < 0.5]
    out += [
        f"- **C{c.label}** — {c.size} questions in {c.conversations} conversations; keywords: "
        f"{', '.join(c.keywords) or '-'}; tools: {_top(c.tools, c.size, 3)}"
        for c in gaps
    ] or ["- none"]
    unused = [cap.id for cap in STARTER_TWELVE if a.capability_counts[cap.id] == 0]
    out += ["", "Starter capabilities with no matching question in your history:", ""]
    out += [f"- `{cap_id}`" for cap_id in unused] or ["- none"]
    total = sum(a.sources.values()) or 1
    out += [
        "",
        "### Local model tier (Phase 5 gate)",
        "",
        f"CRITICAL requests: {a.critical} of {total} ({a.critical * 100 / total:.1f}%). "
        f"HIGH: {a.high} ({a.high * 100 / total:.1f}%).",
        "",
        "## Clusters",
        "",
    ]
    for rank, c in enumerate(a.clusters, start=1):
        out += [
            f"### {rank}. C{c.label} — {c.size} questions, {c.conversations} conversations"
            f"{' (recurring)' if c.recurring else ''}",
            "",
            f"- keywords: {', '.join(c.keywords) or '-'}",
            f"- active: {_day(c.first_ts)} to {_day(c.last_ts)} ({c.months} months)",
            f"- tool-shaped: {c.tool_shaped_share * 100:.0f}% · "
            f"nearest starter: {c.nearest_capability or '-'}",
            f"- tools Claude used: {_top(c.tools, c.size, 4)}",
            f"- attached files: {_top(c.attachment_types, sum(c.attachment_types.values()), 3)}",
            f"- signals: {', '.join(f'{k} {v}' for k, v in c.signals.most_common()) or '-'}",
            "- examples:",
            *[f"  - {example}" for example in c.examples],
            "",
        ]
    out += [
        "## File-only uploads (not clustered)",
        "",
        ", ".join(f"{k} {v}" for k, v in a.file_only.most_common()) or "none",
        "",
        "## Parameters",
        "",
        "```json",
        json.dumps(a.parameters, indent=2),
        "```",
        "",
    ]
    return "\n".join(out)


def assignments_json(analysis: TaskAnalysis) -> str:
    """Trace-to-cluster assignments for reproducibility. Ids only, no text."""
    return json.dumps(
        {
            "generated_at": analysis.generated_at,
            "parameters": analysis.parameters,
            "clusters": [
                {
                    "label": c.label,
                    "size": c.size,
                    "conversations": c.conversations,
                    "trace_ids": c.trace_ids,
                }
                for c in analysis.clusters
            ],
            "assignments": analysis.assignments,
        },
        indent=2,
    )
