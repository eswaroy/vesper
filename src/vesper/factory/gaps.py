"""The gap detector: the wish list grouped into what vesper could be taught to do (the plan's
Phase 7; built 2026-10-18 with the capability factory, documents/engineer-features.md section 10).

Its input is the wish list as ``vesper gaps`` reads it (``TraceStore.unmet_requests``: live
requests that ended with no capability, typed or spoken; imported history never), and of those
only the **instructions** (``memory/gaps.classify_request``): a question is a model's job
(Flywheel B), a capability that could not run is not a missing one.

- **Grouped on this machine**, by meaning: HDBSCAN over the resolver's own vectors, stored with
  each request (``TraceStore.vectors_for``; a request without one is embedded locally, or left
  out and counted). HDBSCAN because it leaves a one-off alone rather than forcing it into a
  group; members far from their group's centre (cosine < 0.60) are returned to the one-offs,
  as the bootstrap analysis found it must (``memory/bootstrap/analysis.py``).
- **Counted in conversations**, never messages: three phrasings in one sitting are one need.
- **Named by keywords** from the group's own words (class-based TF-IDF, local); never a model.
- **What it would take**, by the side-effect rules' own signals (``safety/side_effects.py``,
  ``kind_of``): a TOOL (it finds, reads, computes, or makes a new file from one: what a tool
  does in its own run folder), NETWORK (it fetches) or an ACTION (it changes files, programs or
  accounts in place); the group takes its most common kind, a tie the stronger one. And whether
  the closest existing capability is a **near miss** (its best score >= 0.70), which wants that
  capability improved, not a new one.

A group the factory may write a tool for is **actionable**: three conversations or more, a TOOL,
not a near miss. Below three it is an anecdote (the plan); an ACTION is never generated (the
strictest review in the project, and ACTIONs never run in a sandbox once registered), nor
anything that needs the network (a container never has one).
"""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from vesper.factory.store import FoundGroup

MIN_CONVERSATIONS = 3  # the plan: below three separate conversations it is an anecdote
MIN_CLUSTER_SIZE = 3  # HDBSCAN's smallest group: three requests can reach three conversations
# Measured on golden/factory_gaps.yaml (2026-10-18, before any owner's request was grouped):
# min_samples 3 kept every group whole and pure and pulled in no one-off; 1 and 2 pulled one in.
MIN_SAMPLES = 3
MIN_CENTROID_SIMILARITY = 0.60  # memory/bootstrap/analysis.py: absorbed outliers sat at 0.25
# When HDBSCAN finds no group at all (four phrasings of one need are too few for its density),
# requests close to a group's centre still make one: 0.78, the threshold that grouped the slice as
# HDBSCAN did, and every pair at least 0.70 alike (one need's closest pair measured 0.76;
# unrelated requests' 0.39, though their shared centre was within 0.73-0.83 of each).
SAME_NEED = 0.78
PAIR_FLOOR = 0.70
# A near miss for the factory: the closest capability reached the resolver's floor (0.76), so it
# wants improving, not a twin. Not the wish list's 0.70 hint: on the slice, counting words scored
# 0.724 against docx.create_from_markdown, which has nothing to do with it.
NEAR_MISS = 0.76
KEYWORDS = 6
_EXTRA_STOP_WORDS = frozenset(
    {"please", "vesper", "want", "need", "like", "make", "just", "really", "thing", "things"}
)
# The side-effect rules' signals (their rule kinds) a tool in its own run folder can honour:
# finding, reading this machine, and making a new file from one ("convert notes.csv to json").
TOOL_SIGNALS = frozenset({"find", "local_file", "machine_state", "transform_file", "produce_file"})
NETWORK_SIGNALS = frozenset({"fetch", "url", "web", "download"})
_STRENGTH = {"TOOL": 0, "NETWORK": 1, "ACTION": 2}


def kind_of(text: str) -> str:
    """TOOL, NETWORK or ACTION for one request, by the side-effect rules' signals. Any signal
    beyond a tool's and the network's (move, delete, save, send, open an app...) is an ACTION."""
    from vesper.safety.side_effects import classify

    signals = set(classify(text).signals)
    if signals - TOOL_SIGNALS - NETWORK_SIGNALS:
        return "ACTION"
    if signals & NETWORK_SIGNALS:
        return "NETWORK"
    return "TOOL"


@dataclass(frozen=True, slots=True)
class WishRequest:
    trace_id: str
    ts: float
    text: str
    conversation: str
    closest: str | None
    score: float | None
    suggested: str  # TOOL | NETWORK | ACTION, by the side-effect rules over this request


@dataclass(frozen=True, slots=True)
class Detection:
    groups: tuple[FoundGroup, ...]
    instructions: int  # wish-list rows read as instructions
    others: int  # questions and capabilities that could not run: not the factory's
    without_vector: int  # no stored vector and nothing to embed it with: left out, counted
    one_offs: int  # in no group


def actionable(group: Any) -> bool:
    """May the factory write a tool for this group (a ``FoundGroup`` or a stored ``Group``)?"""
    return (
        group.conversations >= MIN_CONVERSATIONS
        and group.suggested == "TOOL"
        and not group.near_miss
    )


def why_not(group: Any) -> str | None:
    """Why the factory will not write for this group, in words; None when it may."""
    if group.conversations < MIN_CONVERSATIONS:
        plural = "s" if group.conversations != 1 else ""
        return (f"asked in {group.conversations} conversation{plural} "
                f"({MIN_CONVERSATIONS} needed)")  # fmt: skip
    if group.suggested == "ACTION":
        return "it would change files or applications: an ACTION, which the factory never writes"
    if group.suggested == "NETWORK":
        return "it needs the network, which a tool the factory writes never has"
    if group.suggested != "TOOL":
        return "it asks for an answer, not a tool: a model's job"
    if group.near_miss:
        return (f"a near miss of {group.closest} ({group.closest_score:.2f}): improve that "
                "capability rather than write a new one")  # fmt: skip
    return None


def wish_requests(rows: Sequence[Mapping[str, Any]]) -> tuple[list[WishRequest], int]:
    """The instructions among the wish list's rows, and how many rows were something else."""
    from vesper.memory import gaps

    found: list[WishRequest] = []
    others = 0
    for row in rows:
        wish = gaps.classify_request(dict(row))
        if wish.kind != gaps.DO:
            others += 1
            continue
        found.append(
            WishRequest(
                trace_id=wish.trace_id, ts=wish.ts, text=wish.text,
                conversation=str(row.get("session_id") or wish.trace_id),
                closest=wish.closest, score=wish.score, suggested=kind_of(wish.text),
            )
        )  # fmt: skip
    return found, others


def detect(
    rows: Sequence[Mapping[str, Any]],
    vectors: Mapping[str, Any],
    *,
    embed: Callable[[Sequence[str]], Sequence[Sequence[float]]] | None = None,
    min_cluster_size: int = MIN_CLUSTER_SIZE,
    min_samples: int = MIN_SAMPLES,
) -> Detection:
    """Group the wish list's instructions. ``vectors`` are the stored ones by trace id;
    ``embed`` (the local embedder) covers requests stored without one."""
    import numpy as np

    requests, others = wish_requests(rows)
    known = {r.trace_id: np.asarray(vectors[r.trace_id], dtype=float)
             for r in requests if r.trace_id in vectors}  # fmt: skip
    missing = [r for r in requests if r.trace_id not in known]
    if missing and embed is not None:
        for request, vector in zip(missing, embed([r.text for r in missing]), strict=True):
            array = np.asarray(vector, dtype=float)
            known[request.trace_id] = array / max(float(np.linalg.norm(array)), 1e-12)
    usable = [r for r in requests if r.trace_id in known]
    without_vector = len(requests) - len(usable)
    if not usable:
        return Detection((), len(requests), others, without_vector, 0)
    matrix = np.stack([known[r.trace_id] for r in usable])
    labels = _labels(matrix, min_cluster_size, min_samples)
    members: dict[int, list[WishRequest]] = {}
    for request, label in zip(usable, labels, strict=True):
        if label >= 0:
            members.setdefault(label, []).append(request)
    keywords = _keywords([members[label] for label in sorted(members)])
    groups = [
        _found(members[label], words)
        for label, words in zip(sorted(members), keywords, strict=True)
    ]
    groups.sort(key=lambda g: (-g.conversations, -len(g.trace_ids)))
    one_offs = sum(1 for label in labels if label < 0)
    return Detection(tuple(groups), len(requests), others, without_vector, one_offs)


def _labels(matrix: Any, min_cluster_size: int, min_samples: int) -> list[int]:
    """HDBSCAN labels with far-from-centre members returned to the one-offs (-1)."""
    import numpy as np

    if len(matrix) < max(min_cluster_size, 2):
        return [-1] * len(matrix)
    from sklearn.cluster import HDBSCAN

    # Not allow_single_cluster: measured, it merged every file request of the slice into one
    # group of 15. A list that is all one need is the fallback's (below).
    model = HDBSCAN(min_cluster_size=min_cluster_size, min_samples=min_samples,
                    metric="euclidean", copy=True)  # fmt: skip
    # Euclidean distance between unit vectors orders pairs exactly as cosine does.
    labels = [int(label) for label in model.fit_predict(matrix)]
    if all(label < 0 for label in labels):
        labels = _by_centre(matrix, min_cluster_size)
    for label in sorted(set(labels) - {-1}):
        group = [i for i, value in enumerate(labels) if value == label]
        centre = matrix[group].mean(axis=0)
        centre /= max(float(np.linalg.norm(centre)), 1e-12)
        for index in group:
            if float(matrix[index] @ centre) < MIN_CENTROID_SIMILARITY:
                labels[index] = -1
        if sum(1 for value in labels if value == label) < min_cluster_size:
            labels = [-1 if value == label else value for value in labels]
    return labels


def _by_centre(matrix: Any, min_cluster_size: int) -> list[int]:
    """Each request joins the group whose centre it is closest to, at ``SAME_NEED`` or more, else
    starts one; a group is kept when it is ``min_cluster_size`` strong and every pair in it is
    ``PAIR_FLOOR`` alike. In the order given, which is the wish list's own (oldest first)."""
    import numpy as np

    groups: list[list[int]] = []
    centres: list[Any] = []
    for index, vector in enumerate(matrix):
        scores = [float(vector @ centre) for centre in centres]
        best = int(np.argmax(scores)) if scores else -1
        if best >= 0 and scores[best] >= SAME_NEED:
            groups[best].append(index)
            total = matrix[groups[best]].sum(axis=0)
            centres[best] = total / max(float(np.linalg.norm(total)), 1e-12)
        else:
            groups.append([index])
            centres.append(vector.copy())
    labels = [-1] * len(matrix)
    for label, members in enumerate(groups):
        pairs = matrix[members] @ matrix[members].T
        if len(members) >= min_cluster_size and float(pairs.min()) >= PAIR_FLOOR:
            for index in members:
                labels[index] = label
    return labels


def _found(members: list[WishRequest], keywords: list[str]) -> FoundGroup:
    ordered = sorted(members, key=lambda r: r.ts)
    kinds = Counter(r.suggested for r in members)
    most = max(kinds.values())
    # A tie reads as the stronger kind: over-classify (CLAUDE.md's reflex).
    suggested = max((k for k, n in kinds.items() if n == most), key=lambda k: _STRENGTH.get(k, 2))
    named = [r for r in members if r.closest]
    closest, best = None, None
    if named:
        closest = Counter(r.closest for r in named).most_common(1)[0][0]
        best = max((r.score or 0.0) for r in named if r.closest == closest)
    return FoundGroup(
        trace_ids=tuple(r.trace_id for r in ordered),
        conversations=len({r.conversation for r in members}),
        keywords=tuple(keywords), suggested=suggested, closest=closest,
        closest_score=round(best, 3) if best is not None else None,
        near_miss=best is not None and best >= NEAR_MISS,
    )  # fmt: skip


def _keywords(groups: list[list[WishRequest]], top: int = KEYWORDS) -> list[list[str]]:
    """Class-based TF-IDF: words frequent in one group and rare across the others (the
    bootstrap analysis's own method, ``memory/bootstrap/analysis._add_keywords``)."""
    import numpy as np

    if not groups:
        return []
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, CountVectorizer

    documents = [" ".join(r.text for r in group) for group in groups]
    vectorizer = CountVectorizer(
        stop_words=sorted(ENGLISH_STOP_WORDS | _EXTRA_STOP_WORDS),
        token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z0-9+#]{2,}\b",  # noqa: S106 - a regex, not a secret
        lowercase=True,
    )
    try:
        counts = vectorizer.fit_transform(documents).toarray().astype(float)
    except ValueError:  # every document was only stop words
        return [[] for _ in groups]
    terms = vectorizer.get_feature_names_out()
    totals = counts.sum(axis=0)
    idf = np.log1p((counts.sum() / len(groups)) / np.maximum(totals, 1))
    found: list[list[str]] = []
    for row in counts:
        if row.sum() == 0:
            found.append([])
            continue
        scores = (row / row.sum()) * idf
        best = np.argsort(scores)[::-1][:top]
        found.append([str(terms[i]) for i in best if scores[i] > 0])
    return found
