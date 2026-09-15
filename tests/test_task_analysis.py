"""Task analysis: finds recurring tasks, ranks by conversations, never leaks text to the summary."""

import hashlib
import json

import numpy as np
import pytest

from vesper.core.enums import Sensitivity
from vesper.memory.bootstrap import analysis
from vesper.memory.bootstrap.starter_catalogue import NEGATIVE_CONTROLS, STARTER_TWELVE
from vesper.memory.traces import TraceRecord, TraceStore, TraceWriter
from vesper.triage import embed


class TopicEmbedder:
    """Texts mentioning a topic word land near that topic; everything else is random."""

    model_name = "topic-fake"
    dim = 384
    TOPICS = {"pdf": 1, "spreadsheet": 2, "trip": 3}

    def embed(self, texts):
        vectors = []
        for text in texts:
            topic = next((seed for word, seed in self.TOPICS.items() if word in text.lower()), None)
            seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
            noise = np.random.default_rng(seed).normal(size=self.dim)
            if topic is None:
                vector = noise
            else:
                vector = np.random.default_rng(topic).normal(size=self.dim) + 0.25 * noise
            vectors.append((vector / np.linalg.norm(vector)).tolist())
        return vectors


QUESTION_TEXTS = []


def build_store(db_path):
    """pdf: 8 questions / 4 conversations; trip: 5 / 3; spreadsheet: 6 / 1; 6 one-offs."""
    records = []

    def ask(text, session, minute, entry="import:claude", **extra):
        QUESTION_TEXTS.append(text)
        record = TraceRecord(
            entry_point=entry, is_bootstrap=entry.startswith("import:"), raw_text=text,
            session_id=session, ts=1_750_000_000 + minute * 60, **extra,
        )  # fmt: skip
        records.append(record)
        return record

    for i in range(8):
        note = "\n\n[attached: 1 file: pdf]" if i < 2 else ""
        parent = ask(f"please convert pdf report number {i} into word{note}", f"s-pdf-{i % 4}", i)
        if i < 4:
            records.append(
                TraceRecord(
                    entry_point="import:claude",
                    is_bootstrap=True,
                    parent_id=parent.id,
                    session_id=parent.session_id,
                    ts=parent.ts,
                    executed="claude/tool/bash_tool",
                )
            )
    for i in range(5):
        signals = {"edited": True, "edited_after_s": 30.0} if i == 0 else None
        ask(f"plan my trip itinerary day {i}", f"s-trip-{i % 3}", 100 + i, implicit_signals=signals)
    for i in range(6):
        ask(f"update the spreadsheet totals row {i}", "s-sheet", 200 + i)
    for i, word in enumerate(("zebra", "quantum", "violin", "glacier", "saffron")):
        ask(f"{word} musings {word} {i}", f"s-noise-{i}", 300 + i)
    ask("orchid thoughts", "s-cli", 400, entry="cli")
    ask("mask me [PII:payment_card] now", "s-crit", 401, sensitivity=Sensitivity.CRITICAL)
    for text in (
        "[attached: 1 file: png]",
        "[attached: 1 file: png]",
        "[attached: 2 files: csv, py]",
    ):
        records.append(
            TraceRecord(
                entry_point="import:claude",
                is_bootstrap=True,
                raw_text=text,
                session_id="s-f",
                ts=1_750_100_000,
            )
        )

    with TraceWriter(db_path) as writer:
        for record in records:
            writer.submit(record)
        writer.flush()
    with TraceStore(db_path) as store:
        store.embed_pending(TopicEmbedder())


@pytest.fixture
def result(db_path):
    build_store(db_path)
    with TraceStore(db_path) as store:
        return analysis.analyze(store, TopicEmbedder(), now=1_760_000_000)


def by_keyword(result, word):
    return next(c for c in result.clusters if word in c.keywords)


def test_counts(result):
    assert result.questions == 8 + 5 + 6 + 5 + 1 + 1
    assert result.file_only == {"png": 2, "csv": 1, "py": 1}
    assert result.file_only_messages == 3
    assert len(result.clusters) == 3
    assert result.noise == 7
    assert result.sources == {"import:claude": 28, "cli": 1}
    assert result.critical == 1


def test_ranking_is_by_distinct_conversations(result):
    assert [(c.size, c.conversations) for c in result.clusters] == [(8, 4), (5, 3), (6, 1)]
    assert [c.recurring for c in result.clusters] == [True, True, False]


def test_far_away_points_are_not_absorbed_into_clusters(result, db_path):
    # HDBSCAN attached two unrelated points to the one-conversation spreadsheet cluster,
    # faking recurrence; the centroid-similarity floor must return them to noise.
    sheet = by_keyword(result, "spreadsheet")
    assert (sheet.size, sheet.conversations) == (6, 1)
    assert not sheet.recurring


def test_prune_dissolves_clusters_that_become_too_small():
    matrix = np.eye(4)[[0, 0, 1, 2]].astype(float)  # one tight pair, two unrelated points
    labels = analysis._prune_outliers(matrix, [0, 0, 0, 0], min_cluster_size=3)
    assert labels == [-1, -1, -1, -1]


def test_keywords_name_the_topic(result):
    assert "pdf" in by_keyword(result, "pdf").keywords
    assert "trip" in by_keyword(result, "trip").keywords
    assert "please" not in by_keyword(result, "pdf").keywords  # filler removed


def test_tools_files_and_signals_per_cluster(result):
    pdf, trip = by_keyword(result, "pdf"), by_keyword(result, "trip")
    assert pdf.tools == {"bash_tool": 4}
    assert pdf.attachment_types == {"pdf": 2}
    assert trip.signals == {"edited": 1}


def test_starter_capability_estimates(result):
    pdf, trip = by_keyword(result, "pdf"), by_keyword(result, "trip")
    sheet = by_keyword(result, "spreadsheet")
    assert pdf.tool_shaped_share == 1.0
    assert analysis.FAMILY[pdf.nearest_capability] == "documents"
    assert sheet.nearest_capability == "xlsx.read_write_formula"
    assert trip.tool_shaped_share == 0.0 and trip.nearest_capability is None
    assert result.tool_shaped == 14
    assert result.capability_counts["media.convert"] == 0


def test_summary_is_content_free(result):
    text = "\n".join(analysis.summary_lines(result))
    for question in QUESTION_TEXTS:
        assert question.split("\n")[0] not in text
    for word in ("trip", "totals", "zebra", "itinerary"):  # "spreadsheets" is a family label
        assert word not in text


def test_keywords_only_on_request(result):
    assert "trip" in "\n".join(analysis.summary_lines(result, show_keywords=True))


def test_private_report_has_keywords_examples_and_decisions(result):
    report = analysis.render_report(result)
    assert "**Private.**" in report
    assert "plan my trip itinerary" in report  # example questions live only here
    gap_section = report.split("### Starter-twelve swaps")[1].split("### Local model tier")[0]
    assert "trip" in gap_section and "pdf" not in gap_section
    assert "`media.convert`" in report
    assert "CRITICAL requests: 1 of 29" in report


def test_assignments_file_has_ids_but_no_text(result):
    data = json.loads(analysis.assignments_json(result))
    assert len(data["assignments"]) == result.questions
    rendered = json.dumps(data)
    assert "trip" not in rendered and "pdf" not in rendered


def test_empty_store(db_path):
    with TraceStore(db_path) as store:
        result = analysis.analyze(store, TopicEmbedder())
    assert (result.questions, result.clusters, result.noise) == (0, [], 0)
    assert analysis.summary_lines(result)


# ------------------------------------------------ the real catalogue and thresholds
REAL_MODEL = pytest.mark.skipif(not embed.is_installed(), reason="embedding model not downloaded")


@REAL_MODEL
def test_thresholds_still_hold_on_the_real_model():
    model = embed.BgeSmallEmbedder()
    examples = [(cap.id, text) for cap in STARTER_TWELVE for text in cap.examples]
    vectors = np.array(model.embed([text for _, text in examples]))
    owners = [owner for owner, _ in examples]

    own_best = []
    for i in range(len(examples)):
        scores = vectors @ vectors[i]
        scores[i] = -1
        own_best.append(max(s for s, o in zip(scores, owners, strict=True) if o == owners[i]))
    recall = np.mean(np.array(own_best) >= analysis.TOOL_SHAPED_THRESHOLD)
    negatives = (np.array(model.embed(list(NEGATIVE_CONTROLS))) @ vectors.T).max(axis=1)

    assert recall >= 0.70, f"held-out recall fell to {recall:.0%}"
    assert negatives.max() < analysis.TOOL_SHAPED_THRESHOLD, (
        f"generic question scored {negatives.max():.3f}"
    )
