"""The triage pipeline: split before reading, NORMAL only, calibrated heads, no text anywhere.

Synthetic throughout: no imported history is read by these tests.
"""

import hashlib
import json
import random
import time

import numpy as np
import pytest

from vesper.triage.heads import Bundle, Example, expected_calibration_error, macro_f1, train
from vesper.triage.labels import HEADS, SCHEMA_VERSION, validate_label
from vesper.triage.pool import BATCH_SIZE, build_pool, split_of

DIM = 384


def text_hash(n):
    return hashlib.sha256(f"q{n}".encode()).hexdigest()


# ------------------------------------------------------------------ the split
def test_the_split_is_fixed_by_the_hash_and_near_its_shares():
    hashes = [text_hash(n) for n in range(10_000)]
    splits = [split_of(h) for h in hashes]
    assert splits == [split_of(h) for h in hashes]  # deterministic
    share = {name: splits.count(name) / len(splits) for name in set(splits)}
    assert abs(share["train"] - 0.60) < 0.02 and abs(share["heldout"] - 0.10) < 0.02


class FakeGate:
    def classify(self, text):
        from types import SimpleNamespace

        level = "HIGH" if "my diagnosis" in text else "NORMAL"
        return SimpleNamespace(level=SimpleNamespace(value=level))


def test_the_pool_holds_normal_questions_once_each_and_no_text(tmp_path):
    rows = [{"id": f"t{n}", "text_hash": text_hash(n % 900), "raw_text": f"question {n % 900}"}
            for n in range(1000)]  # fmt: skip
    rows.append({"id": "private", "text_hash": text_hash(99_999), "raw_text": "my diagnosis is x"})
    pool = build_pool(rows, FakeGate())
    totals = pool.totals()
    assert totals["questions_read"] == 1001
    assert totals["excluded_repeats"] == 100 and totals["excluded_not_normal"] == 1
    assert totals["in_pool"] == 900
    assert "private" not in {item.trace_id for item in pool.items}
    train_items = [i for i in pool.items if i.split == "train"]
    assert max(i.batch for i in train_items) == -(-len(train_items) // BATCH_SIZE)
    pool.write(tmp_path / "pool.json")
    written = (tmp_path / "pool.json").read_text(encoding="utf-8")
    assert "question " not in written and "diagnosis" not in written


def test_labels_are_validated_against_the_schema():
    good = {"text_hash": text_hash(1), "labels": {"task_type": "explain", "domain": "general"}}
    assert validate_label(good) == []
    assert validate_label({**good, "labels": {"task_type": "dance"}})
    assert validate_label({**good, "labels": {"mood": "happy"}})
    assert validate_label({"text_hash": "short", "labels": {"task_type": "explain"}})


# ------------------------------------------------------------------ the heads
def synthetic(n_per_class=90, seed=7):
    """Separable clusters per task_type, noisy; complexity tied loosely to the cluster."""
    rng = np.random.default_rng(seed)
    classes = HEADS["task_type"][:4]
    centres = {c: rng.normal(size=DIM) for c in classes}
    examples = []
    for index, c in enumerate(classes):
        for k in range(n_per_class):
            v = centres[c] + rng.normal(scale=1.2, size=DIM)
            v = v / np.linalg.norm(v)
            h = text_hash(index * 10_000 + k)
            split = split_of(h)
            if split == "heldout":
                continue
            labels = {"task_type": c, "complexity": ("simple", "moderate", "hard")[index % 3]}
            examples.append(Example(h, split, v.tolist(), labels))
    return examples


def test_heads_train_calibrate_and_report():
    bundle, reports = train(synthetic())
    by_name = {r.name: r for r in reports}
    assert set(by_name) == {"task_type", "complexity"}  # heads without labels are skipped
    task = by_name["task_type"]
    assert task.macro_f1 > 0.8 and task.accuracy > 0.8
    assert task.ece <= task.ece_raw + 0.02  # temperature scaling does not make it worse
    assert task.rarest_class_count == 0 and not task.enough  # 5 classes were never labelled
    assert bundle.manifest["schema"] == SCHEMA_VERSION and bundle.manifest["labels_hash"]


def test_held_out_examples_are_never_trained_on():
    example = Example(text_hash(1), "heldout", [0.0] * DIM, {"task_type": "explain"})
    with pytest.raises(ValueError, match="held-out"):
        train([example])


def test_a_saved_bundle_is_plain_json_and_predicts_the_same(tmp_path):
    bundle, _ = train(synthetic())
    path = tmp_path / "heads.json"
    bundle.save(path)
    json.loads(path.read_text(encoding="utf-8"))  # plain JSON: loading runs no code
    again = Bundle.load(path)
    vector = synthetic()[0].vector
    first, second = bundle.predict(vector), again.predict(vector)
    assert first["task_type"]["label"] == second["task_type"]["label"]
    assert abs(first["task_type"]["p"] - second["task_type"]["p"]) < 1e-3
    assert 0.0 <= second["complexity"]["value"] <= 1.0


def test_prediction_fits_the_stage_3_budget():
    bundle, _ = train(synthetic())
    vector = synthetic()[0].vector
    started = time.perf_counter()
    for _ in range(200):
        bundle.predict(vector)
    assert (time.perf_counter() - started) / 200 * 1000 < 1.0


def test_metric_helpers():
    targets = np.array([0, 0, 1, 1])
    assert macro_f1(np.array([0, 0, 1, 1]), targets, 2) == 1.0
    confident_wrong = np.array([[0.99, 0.01]] * 4)
    assert expected_calibration_error(confident_wrong, targets) == pytest.approx(0.49, abs=0.01)


# ------------------------------------------------------------------ on the request path
def test_installed_heads_are_recorded_on_every_request(tmp_path):
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.executor import Executor
    from vesper.core.orchestrator import run_request
    from vesper.memory.traces import TraceStore, TraceWriter
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    rng = random.Random(3)  # noqa: S311 - test data

    def labels(n):
        return {
            "task_type": ("explain", "code")[n % 2],
            "domain": ("general", "programming")[n % 2],
        }

    examples = [
        Example(text_hash(n), split_of(text_hash(n)), [rng.gauss(0, 1) for _ in range(DIM)],
                labels(n))
        for n in range(200) if split_of(text_hash(n)) != "heldout"
    ]  # fmt: skip
    bundle, _ = train(examples)
    with TraceWriter(tmp_path / "t.sqlite") as writer, TraceStore(writer.db_path) as store:
        outcome = run_request(
            "what is a b-tree", registry=Registry.load(embedder=RealisticEmbedder()),
            embedder=RealisticEmbedder(), executor=Executor(runs_root=tmp_path / "runs"),
            writer=writer, store=store, gate=EgressGate(Redactor()), cwd=tmp_path, triage=bundle,
        )  # fmt: skip
        writer.flush()
        row = store.get(outcome.trace_id)
    assert row["task_type"] in {"explain", "code"} and row["domain"] in {"general", "programming"}
    assert row["triage_detail"]["schema"] == SCHEMA_VERSION
    assert "3_triage" in row["latency_by_stage"]
    assert "b-tree" not in json.dumps(row["triage_detail"])  # labels and numbers only


# ------------------------------------------------------------------ the commands
def test_pool_batch_train_and_status_on_a_temporary_home(tmp_path, monkeypatch, capsys):
    from vesper.cli.main import main
    from vesper.memory.traces import TraceRecord, TraceWriter, default_db_path, request_hash
    from vesper.safety.redaction import Redactor

    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    rng = np.random.default_rng(11)
    centres = {"explain": rng.normal(size=DIM), "code": rng.normal(size=DIM)}
    with TraceWriter(default_db_path()) as writer:
        for n in range(400):
            kind = ("explain", "code")[n % 2]
            text = f"synthetic {kind} question {n}"
            vector = centres[kind] + rng.normal(scale=0.8, size=DIM)
            record = TraceRecord(entry_point="import:claude", is_bootstrap=True, raw_text=text,
                                 text_hash=request_hash(text, Redactor()))  # fmt: skip
            writer.submit(record, vector=(vector / np.linalg.norm(vector)).tolist(),
                          vector_model="test")  # fmt: skip
        writer.flush()

    assert main(["triage", "pool"]) == 0
    totals = json.loads(capsys.readouterr().out)
    assert totals["in_pool"] == 400 and totals["excluded_not_normal"] == 0

    assert main(["triage", "batch", "train", "1"]) == 0
    batch = tmp_path / "data" / "triage" / "batch-train-1.jsonl"
    assert "never commit" in capsys.readouterr().out

    # The labelling session's output: every pool item labelled by its synthetic kind.
    pool = json.loads((tmp_path / "data" / "triage" / "pool.json").read_text(encoding="utf-8"))
    assert all("text" not in item for item in pool["items"])
    from vesper.memory.traces import TraceStore

    with TraceStore(default_db_path()) as store:
        rows = store._conn().execute("SELECT text_hash, raw_text FROM traces").fetchall()  # noqa: SLF001
    kinds = {row["text_hash"]: row["raw_text"].split()[1] for row in rows}
    labels = tmp_path / "data" / "triage" / "labels-1.jsonl"
    labels.write_text(
        "".join(json.dumps({"text_hash": h, "labels": {"task_type": k}}) + "\n"
                for h, k in kinds.items()),
        encoding="utf-8",
    )  # fmt: skip
    assert batch.is_file()

    assert main(["triage", "train", "--install"]) == 0
    out = capsys.readouterr().out
    assert "task_type" in out and "installed" in out and "held-out label(s) set aside" in out
    assert main(["triage", "status"]) == 0
    assert "heads:  installed" in capsys.readouterr().out
