"""The triage heads: frozen bge-small vectors, one calibrated linear head per label.

The ml-training skill's default, and nothing heavier until an ablation says so: a multinomial
logistic regression per head (seconds on the CPU, interpretable, sub-millisecond at stage 3),
**calibrated** by temperature scaling fitted on the calibration split (raw scores are not
probabilities, and every head feeds a threshold somewhere). Reported per head: accuracy,
**macro-F1** and **expected calibration error** on the dev split, and the rarest class's count
(the working minimum is ~50).

Saved as plain JSON (classes, weights, bias, temperature), never a pickle: loading a model must
not be able to run code. Each save names its label schema, a hash of the labels it was trained
on, and the git commit, so a result can be traced to exactly what produced it.
"""

import hashlib
import json
import math
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from vesper.triage.labels import COMPLEXITY_SCALE, HEADS, SCHEMA_VERSION

MIN_PER_CLASS = 50  # the working minimum per class (Phase 2 handover, section 12)
ECE_BINS = 15


@dataclass(frozen=True, slots=True)
class Head:
    name: str
    classes: tuple[str, ...]
    weights: np.ndarray  # (dim, classes)
    bias: np.ndarray  # (classes,)
    temperature: float

    def probabilities(self, vectors: np.ndarray) -> np.ndarray:
        logits = (vectors @ self.weights + self.bias) / self.temperature
        logits -= logits.max(axis=1, keepdims=True)
        exp = np.exp(logits)
        return exp / exp.sum(axis=1, keepdims=True)

    def as_json(self) -> dict[str, Any]:
        return {
            "classes": list(self.classes),
            "weights": self.weights.round(6).tolist(),
            "bias": self.bias.round(6).tolist(),
            "temperature": self.temperature,
        }


@dataclass(slots=True)
class HeadReport:
    name: str
    train: int
    dev: int
    accuracy: float
    macro_f1: float
    ece_raw: float  # before temperature scaling
    ece: float  # after
    rarest_class_count: int
    enough: bool  # rarest class >= MIN_PER_CLASS in train


@dataclass(slots=True)
class Bundle:
    heads: dict[str, Head]
    manifest: dict[str, Any] = field(default_factory=dict)

    def predict(self, vector: Sequence[float]) -> dict[str, Any]:
        """Stage 3: each head's label and calibrated probability; complexity as a number."""
        row = np.asarray(vector, dtype=np.float32)[None, :]
        out: dict[str, Any] = {}
        for name, head in self.heads.items():
            probs = head.probabilities(row)[0]
            best = int(probs.argmax())
            out[name] = {"label": head.classes[best], "p": round(float(probs[best]), 4)}
            if name == "complexity":
                out[name]["value"] = round(
                    float(
                        sum(
                            p * COMPLEXITY_SCALE[c]
                            for p, c in zip(probs, head.classes, strict=True)
                        )
                    ),
                    4,
                )
        return out

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"manifest": self.manifest,
                "heads": {name: head.as_json() for name, head in self.heads.items()}}  # fmt: skip
        path.write_text(json.dumps(data), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "Bundle":
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("manifest", {}).get("schema") != SCHEMA_VERSION:
            raise ValueError(f"{path} was trained on another label schema")
        heads = {
            name: Head(
                name,
                tuple(h["classes"]),
                np.asarray(h["weights"], dtype=np.float32),
                np.asarray(h["bias"], dtype=np.float32),
                float(h["temperature"]),
            )  # fmt: skip
            for name, h in data["heads"].items()
        }
        return cls(heads, data.get("manifest", {}))


# ------------------------------------------------------------------ training
def _fit(vectors: np.ndarray, labels: Sequence[str], classes: Sequence[str]) -> tuple[Any, Any]:
    from sklearn.linear_model import LogisticRegression

    model = LogisticRegression(max_iter=2000, class_weight="balanced", C=1.0)
    model.fit(vectors, labels)
    present = list(model.classes_)
    weights = np.zeros((vectors.shape[1], len(classes)), dtype=np.float32)
    bias = np.full(len(classes), -30.0, dtype=np.float32)  # a class never seen stays improbable
    if len(present) == 2 and model.coef_.shape[0] == 1:
        # Binary: sklearn keeps one row; as two logits, [0, z].
        index = [classes.index(c) for c in present]
        weights[:, index[1]] = model.coef_[0]
        bias[index[1]] = model.intercept_[0]
        bias[index[0]] = 0.0
    else:
        for row, name in enumerate(present):
            weights[:, classes.index(name)] = model.coef_[row]
            bias[classes.index(name)] = model.intercept_[row]
    return weights, bias


def _temperature(head: Head, vectors: np.ndarray, labels: Sequence[str]) -> float:
    """The temperature minimising negative log-likelihood on the calibration split."""
    if len(labels) == 0:
        return 1.0
    targets = np.asarray([head.classes.index(label) for label in labels])
    best, best_nll = 1.0, math.inf
    for temperature in np.exp(np.linspace(np.log(0.05), np.log(20.0), 200)):
        probs = Head(
            head.name, head.classes, head.weights, head.bias, float(temperature)
        ).probabilities(vectors)
        nll = float(-np.log(np.clip(probs[np.arange(len(targets)), targets], 1e-12, None)).mean())
        if nll < best_nll:
            best, best_nll = float(temperature), nll
    return best


def expected_calibration_error(
    probs: np.ndarray, targets: np.ndarray, bins: int = ECE_BINS
) -> float:
    confidence = probs.max(axis=1)
    correct = (probs.argmax(axis=1) == targets).astype(float)
    edges = np.linspace(0.0, 1.0, bins + 1)
    ece = 0.0
    for low, high in zip(edges[:-1], edges[1:], strict=True):
        inside = (confidence > low) & (confidence <= high)
        if inside.any():
            ece += inside.mean() * abs(confidence[inside].mean() - correct[inside].mean())
    return float(ece)


def macro_f1(predicted: np.ndarray, targets: np.ndarray, classes: int) -> float:
    scores = []
    for c in range(classes):
        tp = int(((predicted == c) & (targets == c)).sum())
        fp = int(((predicted == c) & (targets != c)).sum())
        fn = int(((predicted != c) & (targets == c)).sum())
        if tp + fp + fn == 0:
            continue  # absent from both: says nothing
        scores.append(0.0 if tp == 0 else 2 * tp / (2 * tp + fp + fn))
    return float(np.mean(scores)) if scores else 0.0


@dataclass(frozen=True, slots=True)
class Example:
    text_hash: str
    split: str  # train | dev | calibration (never heldout while choosing anything)
    vector: Sequence[float]
    labels: Mapping[str, str]


def train(examples: Sequence[Example], *, commit: str = "") -> tuple[Bundle, list[HeadReport]]:
    """Fit, calibrate and score every head that has labels. Held-out examples are refused."""
    if any(e.split == "heldout" for e in examples):
        raise ValueError("held-out examples are scored once at the end, never trained on")
    heads: dict[str, Head] = {}
    reports: list[HeadReport] = []
    dim = len(examples[0].vector) if examples else 0
    for name, classes in HEADS.items():

        def part(split: str, _name: str = name) -> tuple[np.ndarray, list[str]]:
            chosen = [e for e in examples if e.split == split and _name in e.labels]
            vectors = np.asarray([e.vector for e in chosen], dtype=np.float32).reshape(
                len(chosen), dim
            )
            return vectors, [e.labels[_name] for e in chosen]

        train_x, train_y = part("train")
        if len(set(train_y)) < 2:
            continue  # nothing to learn yet
        weights, bias = _fit(train_x, train_y, classes)
        raw = Head(name, tuple(classes), weights, bias, 1.0)
        cal_x, cal_y = part("calibration")
        head = Head(name, tuple(classes), weights, bias, _temperature(raw, cal_x, cal_y))
        heads[name] = head
        dev_x, dev_y = part("dev")
        targets = np.asarray([classes.index(y) for y in dev_y])
        if len(dev_y):
            probs = head.probabilities(dev_x)
            predicted = probs.argmax(axis=1)
            accuracy = float((predicted == targets).mean())
            f1 = macro_f1(predicted, targets, len(classes))
            ece = expected_calibration_error(probs, targets)
            ece_raw = expected_calibration_error(raw.probabilities(dev_x), targets)
        else:
            accuracy = f1 = ece = ece_raw = float("nan")
        counts = Counter(train_y)
        rarest = min(counts.get(c, 0) for c in classes)
        reports.append(HeadReport(name, len(train_y), len(dev_y), accuracy, f1, ece_raw, ece,
                                  rarest, rarest >= MIN_PER_CLASS))  # fmt: skip
    digest = hashlib.sha256(
        json.dumps(sorted((e.text_hash, sorted(e.labels.items())) for e in examples)).encode()
    ).hexdigest()[:12]
    manifest = {
        "schema": SCHEMA_VERSION,
        "labels_hash": digest,
        "examples": len(examples),
        "commit": commit,
        "method": "logistic regression on frozen bge-small, temperature-scaled",
        "reports": [
            {
                k: (None if isinstance(v, float) and math.isnan(v) else v)
                for k, v in asdict(r).items()
            }
            for r in reports
        ],
    }
    return Bundle(heads, manifest), reports


def learning_curve(
    examples: Sequence[Example], batch_of: Mapping[str, int]
) -> list[dict[str, Any]]:
    """Dev macro-F1 per head after 1, 2, ... training batches: stop labelling when it flattens."""
    batches = sorted({batch_of[e.text_hash] for e in examples if e.split == "train"})
    curve = []
    for last in batches:
        subset = [e for e in examples if e.split != "train" or batch_of[e.text_hash] <= last]
        _, reports = train(subset)
        curve.append({"batches": last, **{r.name: round(r.macro_f1, 4) for r in reports}})
    return curve
