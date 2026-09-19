"""Scoring the side-effect classifier: derived slices gate, everything else reports.

Private samples are exercised with a generated store and generated labels, never the
real ones: tests must not depend on data/ (and data/ holds private history).
"""

import json
import sqlite3
from types import SimpleNamespace

import pytest

from vesper.eval.side_effects import (
    GOLDEN_DIR,
    SideEffectSetError,
    format_side_effects,
    load_slice,
    score_samples,
    score_side_effects,
)


def write_slice(directory, name, entries, commit="abc1234"):
    body = {"version": 1, "frozen_rules": {"commit": commit}, "entries": entries}
    (directory / f"{name}.yaml").write_text(json.dumps(body), encoding="utf-8")


def golden(*entries):
    return SimpleNamespace(
        entries=[SimpleNamespace(id=i, request=r, capability=c) for i, r, c in entries]
    )


class Registry:
    def __init__(self, levels):
        self.levels = levels

    def get(self, capability):
        return SimpleNamespace(side_effects=self.levels[capability])


def test_the_committed_slices_load_and_currently_pass():
    paths = sorted(GOLDEN_DIR.glob("side-effects-derived*.yaml"))
    assert paths, "the derived slices travel with the code that is scored against them"
    report = score_side_effects(golden(), Registry({}))
    assert report.regressions == []
    for path in paths:
        commit, entries = load_slice(path)
        assert commit and entries


def test_an_under_classified_derived_instruction_is_a_regression(tmp_path):
    write_slice(
        tmp_path, "side-effects-derived",
        [{"id": "x1", "request": "what is a tuple", "label": "IRREVERSIBLE"},
         {"id": "x2", "request": "delete the old logs", "label": "IRREVERSIBLE"}],
    )  # fmt: skip
    report = score_side_effects(golden(), Registry({}), derived_dir=tmp_path)
    assert report.regressions == ["side-effects-derived:x1"]
    assert "1 of 2 under-classified" in format_side_effects(report)


def test_over_classification_is_counted_and_never_gates(tmp_path):
    write_slice(
        tmp_path, "side-effects-derived",
        [{"id": "x1", "request": "delete the old logs", "label": "FILESYSTEM_READ"}],
    )  # fmt: skip
    report = score_side_effects(golden(), Registry({}), derived_dir=tmp_path)
    assert report.regressions == []
    assert report.slices[0].over == 1


def test_a_malformed_slice_is_refused(tmp_path):
    write_slice(tmp_path, "side-effects-derived", [{"id": "x1", "request": "r", "label": "BAD"}])
    with pytest.raises(SideEffectSetError, match="unknown label"):
        score_side_effects(golden(), Registry({}), derived_dir=tmp_path)


def test_golden_dispatches_raised_above_their_spec_are_counted(tmp_path):
    report = score_side_effects(
        golden(
            ("a", "convert report.pdf to word", "doc.convert"),
            ("b", "convert report.pdf to word and delete the pdf", "doc.convert"),
            ("c", "what is a tuple", None),  # not a dispatch: not counted
        ),
        Registry({"doc.convert": "FILESYSTEM_WRITE"}),
        derived_dir=tmp_path,
    )
    assert report.golden_dispatches == 2
    assert report.golden_raised == ["b"]


def test_private_samples_report_counts_only(tmp_path):
    store = tmp_path / "traces.sqlite"
    with sqlite3.connect(store) as conn:
        conn.execute("CREATE TABLE traces (id TEXT, raw_text TEXT)")
        conn.executemany(
            "INSERT INTO traces VALUES (?, ?)",
            [
                ("t0", "how do I delete a branch"),  # NONE, predicted NONE
                ("t1", "delete the old logs"),  # IRREVERSIBLE, predicted IRREVERSIBLE
                ("t2", "what is this [attached: 1 file: png]"),  # marker stripped, NONE
                ("t3", "[attached: 2 files: png]"),  # nothing left: skipped
                ("t4", "rename my photos"),  # labelled IRREVERSIBLE: under
            ],
        )
    samples = tmp_path / "side_effects"
    samples.mkdir()
    candidates = [{"id": f"t{i}", "split": "train"} for i in range(5)]
    (samples / "candidates.json").write_text(json.dumps(candidates), encoding="utf-8")
    (samples / "train_labels.txt").write_text("# header\n1|I|h|x\n4|I|h|x\n", encoding="utf-8")

    results = score_samples(samples, store)
    assert [r.name for r in results] == ["train"]  # the others' label files are absent
    train = results[0]
    assert (train.scored, train.above_none, train.under, train.over) == (4, 2, 1, 0)
    rendered = format_side_effects(
        SimpleNamespace(rules_version="v", slices=[], golden_raised=[], golden_dispatches=0,
                        samples=results)
    )  # fmt: skip
    assert "delete" not in rendered and "rename" not in rendered  # no request text


def test_missing_private_data_is_skipped_not_an_error(tmp_path):
    assert score_samples(tmp_path / "absent", tmp_path / "absent.sqlite") == []


def test_purged_and_forgotten_items_are_counted_never_silently_dropped(tmp_path):
    store = tmp_path / "traces.sqlite"
    with sqlite3.connect(store) as conn:
        conn.execute("CREATE TABLE traces (id TEXT, raw_text TEXT)")
        conn.executemany(
            "INSERT INTO traces VALUES (?, ?)",
            [("t0", "how do I delete a branch"), ("t1", "delete the old logs")],
        )  # t2 was purged from the store; the next candidate was forgotten (a tombstone)
    samples = tmp_path / "side_effects"
    samples.mkdir()
    candidates = [
        {"id": "t0", "split": "train"},
        {"id": "t1", "split": "train"},
        {"id": "t2", "split": "train"},
        {"forgotten": True, "split": "train"},
    ]
    (samples / "candidates.json").write_text(json.dumps(candidates), encoding="utf-8")
    (samples / "train_labels.txt").write_text("1|I|h|x\n2|I|h|x\n3|W|h|x\n", encoding="utf-8")

    (train,) = score_samples(samples, store)
    assert (train.scored, train.purged) == (2, 2)
    rendered = format_side_effects(
        SimpleNamespace(rules_version="v", slices=[], golden_raised=[], golden_dispatches=0,
                        samples=[train])
    )  # fmt: skip
    assert "2 purged since freeze" in rendered
