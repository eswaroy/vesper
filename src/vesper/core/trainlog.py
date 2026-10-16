"""Reading a training run's log, by rules (2026-10-16, feature 1 of the engineer features:
"how's my run doing?", "tell me if the loss goes NaN").

A log is what a notebook printed. The losses in it are read in the forms the common trainers
print them, nothing guessed:

- Hugging Face ``Trainer``: ``{'loss': 0.5123, 'grad_norm': 1.2, 'learning_rate': 2e-05,
  'epoch': 0.5}`` and ``{'eval_loss': 0.61, ...}`` (a Python dict, or JSON);
- Keras: ``... loss: 0.4321 - accuracy: 0.85 - val_loss: 0.5012``;
- plain prints: ``loss: 0.123``, ``loss=0.123``, ``train_loss 0.12``, ``val loss: 0.2``, with
  ``epoch 2/3`` and ``step 100`` read when they are on the same line.

Then one verdict by rules: improving, a plateau, diverging, NaN, or too little to say. Kaggle
hands the log as a JSON list of ``{"stream_name", "time", "data"}`` entries; ``text_of`` turns it
back into what was printed. No model reads a log: it can hold the owner's data.
"""

import json
import math
import re
from dataclasses import dataclass, field

MIN_POINTS = 4  # fewer losses than this: too little to call a trend
PLATEAU_SHARE = 0.3  # the last 30% of the losses must improve on the best before them...
PLATEAU_GAIN = 0.01  # ...by at least 1%, or it is a plateau
DIVERGE_RATIO = 1.5  # the last losses this far above the best, and rising: diverging

_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?|nan|NaN|NAN|inf|-inf|Infinity|-Infinity"
# A dict or JSON object on one line ("{'loss': 0.51, 'epoch': 0.5}").
_KEYED = re.compile(r"""['"](?P<key>[A-Za-z_]+)['"]\s*:\s*(?P<value>""" + _NUMBER + r")")
# "loss: 0.12", "loss=0.12", "train_loss 0.12", "val loss: 0.2", "loss 0.12" (Keras: "- loss:")
_PLAIN = re.compile(
    r"(?<![A-Za-z])(?P<key>(?:(?:train(?:ing)?|val(?:idation)?|eval(?:uation)?|valid|test)[_ ])?"
    r"loss)\s*(?:[:=]\s*|\s+)(?P<value>" + _NUMBER + r")(?![\w.])",
    re.IGNORECASE,
)
_EPOCH = re.compile(r"(?<![A-Za-z_])epoch\s*[:=]?\s*(?P<at>\d+(?:\.\d+)?)(?:\s*/\s*(?P<of>\d+))?",
                    re.IGNORECASE)  # fmt: skip
_STEP = re.compile(r"(?<![A-Za-z_])(?:global_)?step\s*[:=]?\s*(?P<at>\d+)", re.IGNORECASE)
_EVAL_KEYS = ("val", "eval", "valid", "test")


@dataclass(slots=True)
class Reading:
    """The losses a log printed, in order, and what can be said about them."""

    train: list[float] = field(default_factory=list)
    eval: list[float] = field(default_factory=list)
    epoch: float | None = None  # the last epoch printed
    epochs: int | None = None  # how many, when printed as "epoch 2/3"
    step: int | None = None  # the last step printed
    nan_line: int | None = None  # the first line where a loss was NaN or infinite

    @property
    def verdict(self) -> str:
        """``nan``, ``diverging``, ``plateau``, ``improving``, ``too few`` or ``no loss``."""
        if self.nan_line is not None:
            return "nan"
        losses = self.train or self.eval
        if not losses:
            return "no loss"
        if len(losses) < MIN_POINTS:
            return "too few"
        best = min(losses)
        tail = losses[-max(2, len(losses) // 5) :]
        if best > 0 and tail[-1] > DIVERGE_RATIO * best and tail[-1] > tail[0]:
            return "diverging"
        cut = max(1, int(len(losses) * (1 - PLATEAU_SHARE)))
        before, recent = min(losses[:cut]), min(losses[cut:])
        if before > 0 and recent > before * (1 - PLATEAU_GAIN):
            return "plateau"
        if before <= 0 and recent >= before:
            return "plateau"
        return "improving"

    def summary(self) -> str:
        """One or two sentences for a person (and a voice)."""
        where = []
        if self.epoch is not None:
            of = f" of {self.epochs}" if self.epochs else ""
            where.append(f"epoch {_short(self.epoch)}{of}")
        if self.step is not None:
            where.append(f"step {self.step}")
        at = f" (at {', '.join(where)})" if where else ""
        verdict = self.verdict
        if verdict == "no loss":
            return "No loss was printed in the log yet."
        if verdict == "nan":
            return f"The loss became NaN or infinite at line {self.nan_line} of the log{at}."
        losses = self.train or self.eval
        which = "training loss" if self.train else "evaluation loss"
        said = f"The {which} went from {_short(losses[0])} to {_short(losses[-1])}{at}"
        if self.train and self.eval:
            said += f"; evaluation loss {_short(self.eval[-1])}"
        said += {"improving": ", still improving.",
                 "plateau": ", and has plateaued: the last stretch barely beat the best before.",
                 "diverging": ", and is rising again: it may be diverging.",
                 "too few": "."}[verdict]  # fmt: skip
        return said

    def as_dict(self) -> dict[str, object]:
        losses = self.train or self.eval
        return {"verdict": self.verdict, "train_points": len(self.train),
                "eval_points": len(self.eval), "first": losses[0] if losses else None,
                "last": losses[-1] if losses else None,
                "best": min(losses) if losses else None, "epoch": self.epoch,
                "step": self.step, "nan_line": self.nan_line}  # fmt: skip


def _short(value: float) -> str:
    if value != value or math.isinf(value):  # NaN, inf
        return str(value)
    if value == int(value) and abs(value) < 1e6:
        return str(int(value))
    return f"{value:.4g}"


def _number(text: str) -> float:
    lowered = text.lower()
    if lowered in ("nan",):
        return math.nan
    if lowered in ("inf", "infinity"):
        return math.inf
    if lowered in ("-inf", "-infinity"):
        return -math.inf
    return float(text)


def text_of(raw: str) -> str:
    """What the run printed: Kaggle's log is a JSON list of ``{"stream_name", "time",
    "data"}``; anything else is taken as the text itself."""
    stripped = raw.lstrip()
    if stripped.startswith("["):
        try:
            entries = json.loads(stripped)
        except ValueError:
            entries = None
        if isinstance(entries, list) and all(isinstance(e, dict) for e in entries):
            return "".join(str(e.get("data", "")) for e in entries)
    return raw


def read(log: str) -> Reading:
    """The losses ``log`` printed, in order, with the epoch and step last seen."""
    reading = Reading()
    for number, line in enumerate(text_of(log).splitlines(), start=1):
        keyed = {m.group("key").lower(): m.group("value") for m in _KEYED.finditer(line)}
        found: list[tuple[str, str]] = []
        if keyed:
            # The Trainer's closing summary ({'train_runtime': ..., 'train_loss': 0.45}) holds
            # the run's average loss, not its last: it is not a point of the curve.
            summary = "train_runtime" in keyed
            found = [(key, value) for key, value in keyed.items()
                     if key.endswith("loss") and not summary]  # fmt: skip
            if "epoch" in keyed:
                reading.epoch = _number(keyed["epoch"])
            if "step" in keyed:
                reading.step = int(float(keyed["step"]))
        else:
            found = [(m.group("key").lower(), m.group("value")) for m in _PLAIN.finditer(line)]
            epoch = _EPOCH.search(line)
            if epoch is not None and found:
                reading.epoch = float(epoch.group("at"))
                if epoch.group("of"):
                    reading.epochs = int(epoch.group("of"))
            step = _STEP.search(line)
            if step is not None and found:
                reading.step = int(step.group("at"))
        for key, text in found:
            value = _number(text)
            if (value != value or math.isinf(value)) and reading.nan_line is None:
                reading.nan_line = number
            normal = key.replace(" ", "_")
            if normal.startswith(_EVAL_KEYS):
                reading.eval.append(value)
            elif normal in ("loss", "train_loss", "training_loss"):
                reading.train.append(value)
    return reading
