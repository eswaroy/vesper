"""Practice made by rules and checked exactly (W16, documents/learning.md).

Four tracks, the owner's (2026-11-08): math for ML, Python and DSA, ML and LLM concepts, a
language (Telugu first). **No model makes or marks practice**: least powerful sufficient
technology, and an answer is learning history, which never reaches a hosted model.

- **math**: questions generated from a seed, so the same seed is the same question. Each knows
  its exact answer (fractions), a worked solution, and the usual mistakes by value. An answer is
  read by ``core/numbers`` (never ``eval``) and compared exactly, or within the places the
  question states. Each generator's answer is recomputed by a second path (``recompute``).
- **code**: a reviewed bank (``banks/code.yaml``). An answer is parsed here (a syntax error or a
  missing function is said without running anything), then run **only in the Docker sandbox**
  against the exercise's hidden tests (``practicerun.py`` inside the container). Without the
  sandbox it is unchecked, never guessed.
- **concepts**: a cited bank (``banks/concepts.yaml``) and questions taken from the owner's own
  materials (a definition sentence becomes the question and its rubric). Open answers are marked
  against the rubric's points by content words on this machine (``check_rubric``).
- **language**: a word and phrase bank (``banks/telugu.yaml``), exact in the script or a listed
  romanisation; a sentence holding the right words in another form is partly right.

A verdict is ``correct``, ``partial``, ``incorrect`` or ``unchecked``. Only correct and incorrect
are evidence of progress (``core/progress.py``); unchecked never counts either way.
"""

import ast
import copy
import json
import random
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from functools import cache
from math import comb, exp, log2
from pathlib import Path
from typing import Any

TRACKS = ("math", "code", "concepts", "language")
LEVELS = ("beginner", "intermediate", "advanced")
_BANKS = Path(__file__).with_name("banks")

# The ladder of skills, in teaching order, per track and level: a checkpoint is a level's skills
# all demonstrated (core/progress.py).
_SKILLS = {
    "math": {
        "beginner": ("vector addition", "dot product", "matrix multiplication", "power rule",
                     "probability", "mean"),
        "intermediate": ("matrix-vector product", "determinant", "chain rule", "expected value",
                         "bayes rule", "variance"),
        "advanced": ("eigenvalues", "matrix inverse", "mse gradient", "binomial probability",
                     "softmax", "entropy"),
    },
    "code": {
        "beginner": ("lists", "strings", "dictionaries"),
        "intermediate": ("two pointers", "stacks", "binary search", "sorting"),
        "advanced": ("recursion", "dynamic programming", "graphs"),
    },
    "concepts": {
        "beginner": ("learning basics", "neural networks"),
        "intermediate": ("training", "transformers"),
        "advanced": ("llm techniques",),
    },
    "language": {
        "beginner": ("everyday words", "numbers", "greetings"),
        "intermediate": ("questions", "days and time"),
        "advanced": ("sentences",),
    },
}  # fmt: skip
MATERIAL_SKILL = "your materials"

_TRACK_WORDS = (
    ("language", r"\b(?:telugu|tamil|hindi|kannada|spanish|french|german|japanese|language|"
                 r"vocabulary|words?)\b"),
    ("code", r"\b(?:python|coding|code|programming|dsa|data\s+structures?|algorithms?|"
             r"leetcode|interview\s+problems?)\b"),
    ("math", r"\b(?:math(?:s|ematics)?|linear\s+algebra|algebra|matri(?:x|ces)|vectors?|"
             r"calculus|derivatives?|gradients?|probability|statistics|stats|eigen\w*)\b"),
)  # fmt: skip


def track_of(topic: str) -> str:
    """The track a topic belongs to, by its words: math, code or a language by name, else the
    concepts track (ML and LLM ideas, and anything else taught from materials)."""
    words = topic.lower()
    for track, pattern in _TRACK_WORDS:
        if re.search(pattern, words):
            return track
    return "concepts"


def skills(track: str, level: str) -> tuple[str, ...]:
    return _SKILLS[track][level]


# ------------------------------------------------------------------ items and verdicts
@dataclass(frozen=True, slots=True)
class Item:
    """One question as kept: what is asked, how its answer is checked, and where it came from.
    ``origin``: ``generated`` (by rule), ``bank`` (reviewed bank), ``material`` (the owner's)."""

    track: str
    level: str
    skill: str
    prompt: str
    answer: dict[str, Any]
    solution: str
    origin: str
    key: str
    citations: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class Verdict:
    verdict: str  # correct | partial | incorrect | unchecked
    feedback: str
    checker: str
    detail: dict[str, Any] = field(default_factory=dict)


class CannotRun(RuntimeError):
    """The sandbox could not run the owner's code: the answer stays unchecked, and why is said."""


def make_item(track: str, level: str, skill: str, *, seed: int) -> Item:
    if track == "math":
        # seeded so a question can be made again exactly; nothing here is a secret
        rng = random.Random(f"{skill}:{seed}")  # noqa: S311 - practice, not security
        return _MATH[skill](rng, level, skill, seed)
    if track == "code":
        return code_item(_pick([e for e in code_bank() if e["level"] == level
                                and e["skill"] == skill], seed))  # fmt: skip
    if track == "concepts":
        return concept_item(_pick([e for e in concept_bank() if e["level"] == level
                                   and e["skill"] == skill], seed))  # fmt: skip
    if track == "language":
        entry = _pick([e for e in language_bank()["entries"] if e["level"] == level
                       and e["skill"] == skill], seed)  # fmt: skip
        return word_item(entry, "to_language" if seed % 2 == 0 else "to_english")
    raise ValueError(f"no track {track!r}")


def _pick(entries: list[dict[str, Any]], seed: int) -> dict[str, Any]:
    if not entries:
        raise ValueError("nothing in the bank for that level and skill")
    return entries[seed % len(entries)]


def check(item: Item, given: str, *, run: Any = None) -> Verdict:
    kind = item.answer["kind"]
    if kind in ("number", "vector", "matrix", "set"):
        return check_math(item, given)
    if kind == "code":
        return check_code(item, given, run=run or run_in_container)
    if kind == "word":
        return check_word(item, given)
    if kind == "rubric":
        return check_rubric(item, given)
    raise ValueError(f"no checker for {kind!r}")


# ------------------------------------------------------------------ numbers, exactly
def _frac(value: Fraction | int) -> str:
    value = Fraction(value)
    if value.denominator == 1:
        return str(value.numerator)
    return f"{value.numerator}/{value.denominator}"


def shown_answer(item: Item) -> str:
    """The answer as a person would write it (what a worked solution ends with)."""
    kind, value = item.answer["kind"], item.answer["value"]
    if kind == "number":
        if item.answer.get("places"):
            return f"{float(Fraction(value)):.{item.answer['places']}f}"
        return value
    if kind in ("vector", "set"):
        return "[" + ", ".join(value) + "]"
    if kind == "matrix":
        return "[" + ", ".join("[" + ", ".join(row) + "]" for row in value) + "]"
    raise ValueError(kind)


def number_item(value: Fraction, *, prompt: str = "What is the value?", places: int = 0) -> Item:
    """A question whose answer is one number (also what a material or a test may ask)."""
    answer: dict[str, Any] = {"kind": "number", "value": _frac(value), "mistakes": []}
    if places:
        answer["places"] = places
    return Item("math", "beginner", "number", prompt, answer, f"The answer is {_frac(value)}.",
                "generated", "number")  # fmt: skip


_THOUSANDS = re.compile(r"-?\d{1,3}(?:,\d{3})+(?:\.\d+)?")


def _read_number(text: str) -> Fraction:
    from vesper.core.numbers import NumberError, evaluate

    cleaned = text.strip().rstrip(".")
    if _THOUSANDS.fullmatch(cleaned):  # "1,200" is one number; "1, 2" is two entries
        cleaned = cleaned.replace(",", "")
    try:
        return Fraction(evaluate(cleaned.strip()))
    except NumberError as error:
        raise ValueError(str(error)) from None


def _split_entries(text: str) -> list[str]:
    inner = text.strip().strip("[]() ")
    parts = re.split(r"\s*[,;]\s*|\s+(?![^()]*\))", inner)
    return [p for p in parts if p]


def _read(kind: str, text: str) -> Any:
    if kind == "number":
        return _read_number(text)
    if kind in ("vector", "set"):
        return [_read_number(p) for p in _split_entries(text)]
    if kind == "matrix":
        rows = re.findall(r"\[([^\[\]]*)\]", text)
        if not rows:
            rows = [r for r in re.split(r"\s*;\s*|\n", text.strip().strip("[]")) if r.strip()]
        return [[_read_number(p) for p in _split_entries(row)] for row in rows]
    raise ValueError(kind)


def _close(given: Fraction, value: Fraction, places: int | None) -> bool:
    if places:
        return abs(given - value) <= Fraction(5, 10 ** (places + 1)) + Fraction(1, 10**12)
    return abs(given - value) <= Fraction(1, 10**12) * max(1, abs(value))


def _matches(kind: str, given: Any, value: Any, places: int | None) -> bool:
    if kind == "number":
        return _close(given, Fraction(value), places)
    if kind == "vector":
        return len(given) == len(value) and all(
            _close(g, Fraction(v), places) for g, v in zip(given, value, strict=True)
        )
    if kind == "set":
        return len(given) == len(value) and all(
            _close(g, Fraction(v), places)
            for g, v in zip(sorted(given), sorted(Fraction(x) for x in value), strict=True)
        )
    if kind == "matrix":
        return len(given) == len(value) and all(
            _matches("vector", g, v, places) for g, v in zip(given, value, strict=True)
        )
    return False


def check_math(item: Item, given: str) -> Verdict:
    kind = item.answer["kind"]
    places = item.answer.get("places")
    try:
        read = _read(kind, given)
    except (ValueError, ZeroDivisionError):
        want = {"number": "a number", "vector": "a list of numbers, like [1, 2, 3]",
                "set": "a list of numbers, like 2, 5",
                "matrix": "a matrix, like [[1, 2], [3, 4]]"}[kind]  # fmt: skip
        return Verdict("unchecked", f"vesper could not read that as {want}; nothing was marked.",
                       "exact numbers")  # fmt: skip
    right = shown_answer(item)
    if _matches(kind, read, item.answer["value"], places):
        return Verdict("correct", f"Right: {right}.", "exact numbers")
    why = ""
    for mistake in item.answer.get("mistakes") or []:
        try:
            if _matches(kind, read, _as_value(kind, mistake["value"]), places):
                why = f" {mistake['why']}"
                break
        except (ValueError, ZeroDivisionError):
            continue
    return Verdict("incorrect", f"Not quite: the answer is {right}.{why}\n{item.solution}",
                   "exact numbers", {"named_mistake": bool(why)})  # fmt: skip


def _as_value(kind: str, text: str) -> Any:
    if kind == "number":
        return str(_read_number(text))
    if kind in ("vector", "set"):
        return [str(x) for x in _read(kind, text)]
    return [[str(x) for x in row] for row in _read(kind, text)]


# ------------------------------------------------------------------ math generators
def _vec(values: list) -> list[str]:
    return [_frac(v) for v in values]


def _mat(rows: list[list]) -> list[list[str]]:
    return [[_frac(v) for v in row] for row in rows]


def _show_vec(values: list) -> str:
    return "[" + ", ".join(_frac(v) for v in values) + "]"


def _show_mat(rows: list[list]) -> str:
    return "[" + ", ".join(_show_vec(r) for r in rows) + "]"


def _math(level: str, skill: str, seed: int, prompt: str, kind: str, value: Any, solution: str,
          inputs: dict[str, Any], mistakes: list[tuple[Any, str]] = (),
          places: int = 0) -> Item:  # fmt: skip
    answer: dict[str, Any] = {"kind": kind, "value": value, "inputs": inputs}
    if places:
        answer["places"] = places
    shown = []
    for wrong, why in mistakes:
        text = _show_any(kind, wrong)
        if text != _show_any(kind, value) and text not in {m["value"] for m in shown}:
            shown.append({"value": text, "why": why})
    answer["mistakes"] = shown
    return Item("math", level, skill, prompt, answer, solution, "generated", f"{skill}:{seed}")


def _show_any(kind: str, value: Any) -> str:
    if kind == "number":
        return value if isinstance(value, str) else _frac(value)
    if kind in ("vector", "set"):
        return "[" + ", ".join(value) + "]"
    return "[" + ", ".join("[" + ", ".join(r) + "]" for r in value) + "]"


def _ints(rng: random.Random, n: int, low: int = -9, high: int = 9) -> list[int]:
    return [rng.randint(low, high) for _ in range(n)]


def _vector_addition(rng, level, skill, seed):
    u, v = _ints(rng, 3), _ints(rng, 3)
    total = [a + b for a, b in zip(u, v, strict=True)]
    return _math(level, skill, seed, f"Add the vectors u = {_show_vec(u)} and v = {_show_vec(v)}.",
                 "vector", _vec(total),
                 f"Add entry by entry: {_show_vec(u)} + {_show_vec(v)} = {_show_vec(total)}.",
                 {"u": u, "v": v},
                 [(_vec([a - b for a, b in zip(u, v, strict=True)]),
                   "That is u - v: add the entries, do not subtract them.")])  # fmt: skip


def _dot_product(rng, level, skill, seed):
    u, v = _ints(rng, 3), _ints(rng, 3)
    terms = [a * b for a, b in zip(u, v, strict=True)]
    return _math(level, skill, seed,
                 f"What is the dot product of u = {_show_vec(u)} and v = {_show_vec(v)}?",
                 "number", _frac(sum(terms)),
                 "Multiply matching entries and add: " + " + ".join(
                     f"({a})({b})" for a, b in zip(u, v, strict=True)) + f" = {sum(terms)}.",
                 {"u": u, "v": v},
                 [(_frac(sum(u) + sum(v)), "That adds every entry: multiply matching entries "
                                           "first, then add the products.")])  # fmt: skip


def _matmul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(len(b))) for j in range(len(b[0]))]
            for i in range(len(a))]  # fmt: skip


def _matrix_multiplication(rng, level, skill, seed):
    a = [_ints(rng, 2, -5, 5) for _ in range(2)]
    b = [_ints(rng, 2, -5, 5) for _ in range(2)]
    product = _matmul(a, b)
    elementwise = [[a[i][j] * b[i][j] for j in range(2)] for i in range(2)]
    return _math(
        level,
        skill,
        seed,
        f"Compute A·B for A = {_show_mat(a)} and B = {_show_mat(b)}.",
        "matrix",
        _mat(product),
        f"Entry (i, j) is row i of A times column j of B: A·B = {_show_mat(product)}.",
        {"a": a, "b": b},
        [
            (
                _mat(elementwise),
                "That multiplies entry by entry: each entry of A·B is a "
                "row of A times a column of B.",
            ),
            (_mat(_matmul(b, a)), "That is B·A: the order of a matrix product matters."),
        ],
    )


def _power_rule(rng, level, skill, seed):
    a, n, x0 = rng.randint(2, 6), rng.randint(2, 5), rng.randint(-3, 3) or 2
    value = a * n * x0 ** (n - 1)
    return _math(level, skill, seed, f"f(x) = {a}x^{n}. What is f'({x0})?", "number",
                 _frac(value),
                 f"By the power rule f'(x) = {a}·{n}·x^{n - 1} = {a * n}x^{n - 1}, so "
                 f"f'({x0}) = {a * n}·({x0})^{n - 1} = {value}.",
                 {"a": a, "n": n, "x0": x0},
                 [(_frac(a * x0 ** (n - 1)), "The exponent was not brought down as a factor."),
                  (_frac(a * n * x0**n), "The power was not reduced by one.")])  # fmt: skip


def _probability(rng, level, skill, seed):
    faces = sorted(rng.sample(range(1, 7), rng.randint(1, 5)))
    value = Fraction(len(faces), 6)
    shown = ", ".join(map(str, faces))
    return _math(
        level,
        skill,
        seed,
        f"A fair six-sided die is rolled once. What is the probability that it shows "
        f"one of {shown}?",
        "number",
        _frac(value),
        f"{len(faces)} of the 6 equally likely faces count: {len(faces)}/6 = {_frac(value)}.",
        {"faces": faces},
        [(_frac(1 - value), "That is the probability of NOT rolling one of them.")],
    )


def _mean(rng, level, skill, seed):
    values = _ints(rng, 5, 0, 20)
    value = Fraction(sum(values), len(values))
    median = sorted(values)[2]
    return _math(
        level,
        skill,
        seed,
        f"What is the mean of {', '.join(map(str, values))}?",
        "number",
        _frac(value),
        f"Add them ({sum(values)}) and divide by how many there are (5): {_frac(value)}.",
        {"values": values},
        [(_frac(median), "That is the median (the middle value), not the mean.")],
    )


def _matrix_vector(rng, level, skill, seed):
    a = [_ints(rng, 3, -4, 4) for _ in range(3)]
    x = _ints(rng, 3, -4, 4)
    product = [sum(a[i][k] * x[k] for k in range(3)) for i in range(3)]
    column = [sum(a[k][i] * x[k] for k in range(3)) for i in range(3)]
    return _math(
        level,
        skill,
        seed,
        f"Compute A·x for A = {_show_mat(a)} and x = {_show_vec(x)}.",
        "vector",
        _vec(product),
        f"Each entry is a row of A times x: A·x = {_show_vec(product)}.",
        {"a": a, "x": x},
        [(_vec(column), "That uses the columns of A: each entry is a ROW of A times x.")],
    )


def _det(m: list[list[Fraction]]) -> Fraction:
    if len(m) == 1:
        return Fraction(m[0][0])
    return sum(((-1) ** j) * m[0][j] * _det([row[:j] + row[j + 1:] for row in m[1:]])
               for j in range(len(m)))  # fmt: skip


def _determinant(rng, level, skill, seed):
    a = [_ints(rng, 3, -4, 4) for _ in range(3)]
    value = (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1])
             - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
             + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))  # fmt: skip
    return _math(level, skill, seed, f"What is the determinant of A = {_show_mat(a)}?",
                 "number", _frac(value),
                 "Expand along the first row: a11(a22a33 - a23a32) - a12(a21a33 - a23a31) + "
                 f"a13(a21a32 - a22a31) = {value}.", {"a": a},
                 [(_frac(a[0][0] * a[1][1] * a[2][2]),
                   "That multiplies the diagonal only, which is right only for a triangular "
                   "matrix.")])  # fmt: skip


def _chain_rule(rng, level, skill, seed):
    a, b, n = rng.randint(2, 5), rng.randint(-4, 4), rng.randint(2, 4)
    x0 = rng.randint(-2, 2)
    inner = a * x0 + b
    value = n * a * inner ** (n - 1)
    return _math(level, skill, seed, f"f(x) = ({a}x + {b})^{n}. What is f'({x0})?", "number",
                 _frac(value),
                 f"Outer then inner: f'(x) = {n}({a}x + {b})^{n - 1}·{a}. At x = {x0} the inner "
                 f"value is {inner}, so f'({x0}) = {n}·{inner}^{n - 1}·{a} = {value}.",
                 {"a": a, "b": b, "n": n, "x0": x0},
                 [(_frac(n * inner ** (n - 1)), "The inner derivative (×" + str(a) + ") is "
                                                "missing.")])  # fmt: skip


def _expected_value(rng, level, skill, seed):
    values = sorted(rng.sample(range(-5, 11), 3))
    weights = [rng.randint(1, 4) for _ in values]
    total = sum(weights)
    probs = [Fraction(w, total) for w in weights]
    value = sum(p * v for p, v in zip(probs, values, strict=True))
    pairs = zip(values, probs, strict=True)
    table = ", ".join(f"{v} with probability {_frac(p)}" for v, p in pairs)
    return _math(level, skill, seed, f"X takes the values {table}. What is E[X]?", "number",
                 _frac(value),
                 "Weight each value by its probability and add: " + " + ".join(
                     f"({v})({_frac(p)})" for v, p in zip(values, probs, strict=True))
                 + f" = {_frac(value)}.", {"values": values, "weights": weights},
                 [(_frac(Fraction(sum(values), len(values))),
                   "That averages the values without their probabilities.")])  # fmt: skip


def _bayes_rule(rng, level, skill, seed):
    prior = Fraction(rng.choice([1, 2, 5, 10]), 100)
    sensitivity = Fraction(rng.choice([80, 90, 95, 99]), 100)
    false_positive = Fraction(rng.choice([5, 10, 20]), 100)
    evidence = sensitivity * prior + false_positive * (1 - prior)
    value = sensitivity * prior / evidence
    return _math(level, skill, seed,
                 f"A condition affects {_frac(prior * 100)}% of people. A test detects it "
                 f"{_frac(sensitivity * 100)}% of the time when present, and is positive "
                 f"{_frac(false_positive * 100)}% of the time when absent. What is "
                 "P(condition | positive)? (a fraction or a decimal)", "number", _frac(value),
                 f"P(positive) = {_frac(sensitivity)}·{_frac(prior)} + {_frac(false_positive)}·"
                 f"{_frac(1 - prior)} = {_frac(evidence)}; so P(condition | positive) = "
                 f"{_frac(sensitivity * prior)} / {_frac(evidence)} = {_frac(value)}.",
                 {"prior": _frac(prior), "sensitivity": _frac(sensitivity),
                  "false_positive": _frac(false_positive)},
                 [(_frac(sensitivity), "That is P(positive | condition): Bayes' rule turns it "
                                       "around with the prior.")])  # fmt: skip


def _variance(rng, level, skill, seed):
    values = _ints(rng, 4, 0, 10)
    mean = Fraction(sum(values), 4)
    squares = sum((v - mean) ** 2 for v in values)
    value = squares / 4
    return _math(
        level,
        skill,
        seed,
        f"What is the population variance (divide by n) of {', '.join(map(str, values))}?",
        "number",
        _frac(value),
        f"The mean is {_frac(mean)}; the squared deviations add to {_frac(squares)}; "
        f"divided by 4 that is {_frac(value)}.",
        {"values": values},
        [
            (
                _frac(squares / 3),
                "That divides by n - 1 (the sample variance); the "
                "question asks for the population variance.",
            )
        ],
    )


_P = ((1, 1), (1, 2))  # determinant 1, so P·D·P⁻¹ stays whole
_P_INV = ((2, -1), (-1, 1))


def _eigenvalues(rng, level, skill, seed):
    first, second = rng.sample(range(-4, 6), 2)
    d = ((first, 0), (0, second))
    a = _matmul(_matmul([list(r) for r in _P], [list(r) for r in d]), [list(r) for r in _P_INV])
    values = sorted([first, second])
    trace = a[0][0] + a[1][1]
    det = a[0][0] * a[1][1] - a[0][1] * a[1][0]
    return _math(level, skill, seed, f"What are the eigenvalues of A = {_show_mat(a)}?", "set",
                 _vec(values),
                 f"Solve det(A - λI) = λ² - {trace}λ + {det} = 0 (the trace and the "
                 f"determinant): λ = {values[0]} and λ = {values[1]}.", {"a": a},
                 [(_vec(sorted([a[0][0], a[1][1]])),
                   "Those are the diagonal entries, which are the eigenvalues only for a "
                   "triangular matrix.")])  # fmt: skip


def _matrix_inverse(rng, level, skill, seed):
    while True:
        a = [_ints(rng, 2, -5, 5) for _ in range(2)]
        det = a[0][0] * a[1][1] - a[0][1] * a[1][0]
        if det:
            break
    inverse = [[Fraction(a[1][1], det), Fraction(-a[0][1], det)],
               [Fraction(-a[1][0], det), Fraction(a[0][0], det)]]  # fmt: skip
    adjugate = [[a[1][1], -a[0][1]], [-a[1][0], a[0][0]]]
    return _math(
        level,
        skill,
        seed,
        f"What is the inverse of A = {_show_mat(a)}?",
        "matrix",
        _mat(inverse),
        f"det A = {det}; swap the diagonal, negate the other two, divide by {det}: "
        f"A⁻¹ = {_show_mat(inverse)}.",
        {"a": a},
        [(_mat(adjugate), f"That is not yet divided by the determinant ({det}).")],
    )


def _mse_gradient(rng, level, skill, seed):
    xs = _ints(rng, 3, -3, 4)
    ys = _ints(rng, 3, -5, 5)
    w = rng.randint(-2, 3)
    value = Fraction(2, 3) * sum(x * (w * x - y) for x, y in zip(xs, ys, strict=True))
    points = ", ".join(f"({x}, {y})" for x, y in zip(xs, ys, strict=True))
    return _math(
        level,
        skill,
        seed,
        f"A model predicts ŷ = w·x. With the points {points} and w = {w}, what is the "
        "derivative of L(w) = (1/3)·Σ(w·x - y)² with respect to w?",
        "number",
        _frac(value),
        f"dL/dw = (2/3)·Σ x(w·x - y) = (2/3)·"
        f"{sum(x * (w * x - y) for x, y in zip(xs, ys, strict=True))} = {_frac(value)}.",
        {"xs": xs, "ys": ys, "w": w},
        [(_frac(value / 2), "The 2 from differentiating the square is missing.")],
    )


def _binomial(rng, level, skill, seed):
    n = rng.randint(3, 6)
    k = rng.randint(1, n - 1)
    value = Fraction(comb(n, k), 2**n)
    return _math(level, skill, seed,
                 f"A fair coin is tossed {n} times. What is the probability of exactly {k} "
                 "heads?", "number", _frac(value),
                 f"C({n}, {k}) = {comb(n, k)} arrangements, each with probability 1/{2**n}: "
                 f"{comb(n, k)}/{2**n} = {_frac(value)}.", {"n": n, "k": k},
                 [(_frac(Fraction(1, 2**n)), f"That counts one arrangement; there are "
                                             f"C({n}, {k}) = {comb(n, k)}.")])  # fmt: skip


def _softmax(rng, level, skill, seed):
    logits = _ints(rng, 3, -2, 3)
    index = rng.randrange(3)
    weights = [exp(z) for z in logits]
    value = Fraction(Decimal(f"{weights[index] / sum(weights):.10f}"))
    return _math(level, skill, seed,
                 f"For the logits {_show_vec(logits)}, what is the softmax probability of entry "
                 f"{index + 1}? Give it to 3 decimal places.", "number", _frac(value),
                 f"softmax_i = e^z_i / Σ e^z_j = e^{logits[index]} / ("
                 + " + ".join(f"e^{z}" for z in logits) + f") ≈ {float(value):.3f}.",
                 {"logits": logits, "index": index},
                 [(_frac(Fraction(logits[index] - min(logits), sum(z - min(logits)
                                                                for z in logits) or 1)),
                   "That divides the logits themselves; softmax exponentiates them first.")],
                 places=3)  # fmt: skip


def _entropy(rng, level, skill, seed):
    shapes = [(Fraction(1, 2), Fraction(1, 2)), (Fraction(1, 2), Fraction(1, 4), Fraction(1, 4)),
              (Fraction(1, 4),) * 4, (Fraction(1, 2), Fraction(1, 4), Fraction(1, 8),
                                      Fraction(1, 8)),
              (Fraction(1, 8),) * 8]  # fmt: skip
    probs = list(rng.choice(shapes))
    rng.shuffle(probs)
    value = sum(p * Fraction(round(-log2(p))) for p in probs)
    return _math(level, skill, seed,
                 f"What is the entropy, in bits, of a distribution with probabilities "
                 f"{', '.join(_frac(p) for p in probs)}?", "number", _frac(value),
                 "H = -Σ p·log2(p) = " + " + ".join(f"{_frac(p)}·{round(-log2(p))}"
                                                    for p in probs) + f" = {_frac(value)} bits.",
                 {"probs": [_frac(p) for p in probs]},
                 [(_frac(len(probs)), "That counts the outcomes; entropy weighs each one's "
                                      "surprise by its probability.")])  # fmt: skip


_MATH = {
    "vector addition": _vector_addition, "dot product": _dot_product,
    "matrix multiplication": _matrix_multiplication, "power rule": _power_rule,
    "probability": _probability, "mean": _mean, "matrix-vector product": _matrix_vector,
    "determinant": _determinant, "chain rule": _chain_rule, "expected value": _expected_value,
    "bayes rule": _bayes_rule, "variance": _variance, "eigenvalues": _eigenvalues,
    "matrix inverse": _matrix_inverse, "mse gradient": _mse_gradient,
    "binomial probability": _binomial, "softmax": _softmax, "entropy": _entropy,
}  # fmt: skip


def _central(f: Any, x: int) -> Fraction:
    """The derivative's definition, as a central difference with an exact step: exact for a
    quadratic, within h^2 otherwise (an integer answer is then rounded to)."""
    h = Fraction(1, 10**6)
    return (f(Fraction(x) + h) - f(Fraction(x) - h)) / (2 * h)


def recompute(item: Item) -> Any:
    """The answer again by a second path, from the item's own inputs: general formulas (Laplace
    expansion, eigenvalues from the characteristic polynomial, the definition of a mean), never
    the generator's own arithmetic."""
    i, skill = item.answer["inputs"], item.skill
    if skill == "vector addition":
        return _vec([sum(pair) for pair in zip(i["u"], i["v"], strict=True)])
    if skill == "dot product":
        return _frac(sum(Fraction(a) * b for a, b in zip(i["u"], i["v"], strict=True)))
    if skill == "matrix multiplication":
        return _mat([[sum(i["a"][r][k] * i["b"][k][c] for k in range(2)) for c in range(2)]
                     for r in range(2)])  # fmt: skip
    if skill == "power rule":

        def power(x: Fraction) -> Fraction:
            return i["a"] * x ** i["n"]

        return _frac(round(_central(power, i["x0"])))
    if skill == "probability":
        return _frac(Fraction(sum(1 for face in range(1, 7) if face in i["faces"]), 6))
    if skill == "mean":
        return _frac(Fraction(sum(i["values"])) / len(i["values"]))
    if skill == "matrix-vector product":
        return _vec([sum(a * b for a, b in zip(row, i["x"], strict=True)) for row in i["a"]])
    if skill == "determinant":
        return _frac(_det([[Fraction(v) for v in row] for row in i["a"]]))
    if skill == "chain rule":

        def composed(x: Fraction) -> Fraction:
            return (i["a"] * x + i["b"]) ** i["n"]

        return _frac(round(_central(composed, i["x0"])))
    if skill == "expected value":
        total = sum(i["weights"])
        return _frac(sum(Fraction(w, total) * v for w, v in zip(i["weights"], i["values"],
                                                                 strict=True)))  # fmt: skip
    if skill == "bayes rule":
        p, s, f = (Fraction(i[k]) for k in ("prior", "sensitivity", "false_positive"))
        joint = p * s
        return _frac(joint / (joint + (1 - p) * f))
    if skill == "variance":
        n = len(i["values"])
        return _frac(Fraction(sum(v * v for v in i["values"])) / n
                     - (Fraction(sum(i["values"])) / n) ** 2)  # fmt: skip
    if skill == "eigenvalues":
        a = i["a"]
        trace, det = a[0][0] + a[1][1], a[0][0] * a[1][1] - a[0][1] * a[1][0]
        root = round((trace * trace - 4 * det) ** 0.5)
        return _vec(sorted([Fraction(trace - root, 2), Fraction(trace + root, 2)]))
    if skill == "matrix inverse":
        a = [[Fraction(v) for v in row] for row in i["a"]]
        det = _det(a)
        return _mat([[a[1][1] / det, -a[0][1] / det], [-a[1][0] / det, a[0][0] / det]])
    if skill == "mse gradient":

        def loss(w: Fraction) -> Fraction:
            return Fraction(1, 3) * sum(
                (w * x - y) ** 2 for x, y in zip(i["xs"], i["ys"], strict=True)
            )

        return _frac(_central(loss, i["w"]))  # exact: a central difference of a quadratic
    if skill == "binomial probability":
        n, k = i["n"], i["k"]
        count = sum(1 for mask in range(2**n) if bin(mask).count("1") == k)
        return _frac(Fraction(count, 2**n))
    if skill == "softmax":
        logits, index = i["logits"], i["index"]
        top = max(logits)
        weights = [exp(z - top) for z in logits]  # shifted: the same ratio by another path
        return _frac(Fraction(Decimal(f"{weights[index] / sum(weights):.10f}")))
    if skill == "entropy":
        return _frac(sum(Fraction(p) * (Fraction(p).denominator.bit_length() - 1)
                         for p in i["probs"]))  # fmt: skip
    raise ValueError(skill)


# ------------------------------------------------------------------ code
@cache
def _bank(name: str) -> dict[str, Any]:
    import yaml

    return yaml.safe_load((_BANKS / f"{name}.yaml").read_text(encoding="utf-8"))


def code_bank() -> list[dict[str, Any]]:
    return list(_bank("code")["exercises"])


def concept_bank() -> list[dict[str, Any]]:
    return list(_bank("concepts")["concepts"])


def language_bank() -> dict[str, Any]:
    return _bank("telugu")


def exercise(key: str) -> dict[str, Any]:
    for entry in code_bank():
        if entry["key"] == key:
            return entry
    raise KeyError(key)


SHOWN_EXAMPLES = 2


def code_item(entry: dict[str, Any]) -> Item:
    examples = "\n".join(f"  {entry['function']}({', '.join(repr(a) for a in case['args'])}) "
                         f"-> {case['expected']!r}"
                         for case in entry["tests"][:SHOWN_EXAMPLES])  # fmt: skip
    prompt = (f"Write {entry['signature']}.\n{entry['prompt']}\nFor example:\n{examples}\n"
              f"(It is checked against {len(entry['tests'])} tests in the sandbox. Reply with "
              "\"answer:\", a blank line, then your code.)")  # fmt: skip
    return Item("code", entry["level"], entry["skill"], prompt,
                {"kind": "code", "key": entry["key"], "function": entry["function"]},
                "One way to write it:\n" + entry["solution"], "bank", entry["key"])  # fmt: skip


def copied(args: list[Any]) -> list[Any]:
    return copy.deepcopy(args)


def _plain(value: Any) -> Any:
    if isinstance(value, tuple | list):
        return [_plain(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    return value


def same(got: Any, expected: Any, unordered: bool = False) -> bool:
    got, expected = _plain(got), _plain(expected)
    if unordered and isinstance(got, list) and isinstance(expected, list):
        return sorted(json.dumps(g, sort_keys=True) for g in got) == sorted(
            json.dumps(e, sort_keys=True) for e in expected
        )
    return (
        got == expected
        and type(got) is type(expected)
        or (isinstance(got, bool) is isinstance(expected, bool) and got == expected)
    )


def _reads(code: str, function: str) -> str:
    """Why the code cannot be checked by reading it, or "": parsed, never run."""
    try:
        tree = ast.parse(code)
    except SyntaxError as error:
        where = f"line {error.lineno or 1}: {error.msg}"
        return f"{where} (Python could not read it, so it was not run)"
    names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    if function not in names:
        return f"there is no function named {function}; the exercise asks for {function}(...)"
    return ""


def check_code(item: Item, code: str, *, run: Any) -> Verdict:
    entry = exercise(item.answer["key"])
    function = entry["function"]
    code = code.strip("\n")
    problem = _reads(code, function)
    if problem:
        return Verdict("incorrect", f"Not yet: {problem}.", "read before running")
    request = {
        "code": code,
        "function": function,
        "unordered": bool(entry.get("unordered")),
        "cases": [{"args": c["args"], "expected": c["expected"]} for c in entry["tests"]],
    }
    try:
        found = run(request)
    except CannotRun as error:
        return Verdict(
            "unchecked",
            f'Not checked: {error}. Nothing was marked; say "check attempt N again" once it is.',
            "tests in the sandbox",
        )
    if found.get("timeout"):
        return Verdict("incorrect", "Not yet: your code did not finish in time (an endless "
                                    "loop, or far too slow for these inputs).",
                       "tests in the sandbox")  # fmt: skip
    if found.get("load_error"):
        return Verdict("incorrect", f"Not yet: running the file raised {found['load_error']}.",
                       "tests in the sandbox")  # fmt: skip
    cases = found.get("cases") or []
    passed = sum(1 for c in cases if c.get("ok"))
    total = len(entry["tests"])
    if len(cases) == total and passed == total:
        return Verdict("correct", f"Right: {passed} of {total} tests passed.",
                       "tests in the sandbox", {"passed": passed, "total": total})  # fmt: skip
    for case, outcome in zip(entry["tests"], cases, strict=False):
        if not outcome.get("ok"):
            call = f"{function}({', '.join(repr(a) for a in case['args'])})"
            got = (f"it raised {outcome['error']}" if outcome.get("error")
                   else f"your code returned {outcome.get('got')!r}")  # fmt: skip
            return Verdict(
                "incorrect",
                f"Not yet: {passed} of {total} tests passed. For {call} "
                f"the expected answer is {case['expected']!r}; {got}.",
                "tests in the sandbox",
                {"passed": passed, "total": total},
            )
    return Verdict("unchecked", "The sandbox did not report every test; nothing was marked.",
                   "tests in the sandbox")  # fmt: skip


RUNNER_MODULE = "vesper_practice_run"
CODE_TIMEOUT_S = 30.0


def run_in_container(request: dict[str, Any]) -> dict[str, Any]:
    """The owner's code against the tests, in the Docker sandbox only: no network, read-only,
    its own memory and processes capped, the guard on (``confine_writes``). A refusal (Docker
    not running, the image not built) is ``CannotRun``, said, never a verdict."""
    import shutil
    import tempfile

    from vesper.safety.sandbox import (
        CodeTrust,
        ResourceLimits,
        SandboxRefusedError,
        SandboxRequest,
        run_in_sandbox,
    )
    from vesper.safety.sandbox.docker import DockerBackend

    with tempfile.TemporaryDirectory(prefix="vesper-practice-") as scratch:
        code = Path(scratch) / "code"
        out = Path(scratch) / "out"
        code.mkdir()
        out.mkdir()
        shutil.copyfile(Path(__file__).with_name("practicerun.py"), code / f"{RUNNER_MODULE}.py")
        sandbox = SandboxRequest(
            entrypoint=f"{RUNNER_MODULE}:check", params=request, trust=CodeTrust.UNTRUSTED,
            output_dir=out, code_dir=code, confine_writes=True,
            limits=ResourceLimits(timeout_s=CODE_TIMEOUT_S),
        )  # fmt: skip
        try:
            result = run_in_sandbox(sandbox, [DockerBackend()])
        except SandboxRefusedError as refused:
            raise CannotRun(_refusal_words(str(refused))) from None
    if result.ok and isinstance(result.value, dict):
        return result.value
    if (result.error_type or "").lower().startswith("timeout"):
        return {"timeout": True}
    raise CannotRun(f"the sandbox stopped ({result.error_type or 'no result'})")


def _refusal_words(reason: str) -> str:
    if "image" in reason.lower():
        return "the sandbox image is not built (run `vesper factory setup`)"
    if "docker" in reason.lower():
        return "Docker Desktop is not running, and your code runs only in its sandbox"
    return reason


# ------------------------------------------------------------------ language
def _letters(text: str) -> str:
    text = unicodedata.normalize("NFC", text).casefold()
    text = re.sub(r"[‌‍​﻿]", "", text)
    return " ".join(re.sub(r"[^\w\s']", " ", text).split())


def _english(text: str) -> str:
    words = [w for w in _letters(text).split() if w not in {"a", "an", "the", "to"}]
    return " ".join(words)


def _roman(text: str) -> str:
    return re.sub(r"(.)\1+", r"\1", _letters(text).replace(" ", ""))


def word_item(entry: dict[str, Any], direction: str) -> Item:
    language = language_bank().get("language", "Telugu")
    script, roman = entry["telugu"][0], entry.get("roman") or []
    shown = f"{script} ({roman[0]})" if roman else script
    if direction == "to_language":
        prompt = (f"How do you say \"{entry['english'][0]}\" in {language}? "
                  "(the script or romanised)")  # fmt: skip
        answer = {"kind": "word", "direction": direction, "accept": list(entry["telugu"]),
                  "roman": list(roman), "keywords": list(entry.get("keywords") or []),
                  "show": shown}  # fmt: skip
        solution = f'"{entry["english"][0]}" is {shown}.'
    else:
        prompt = f"What does {shown} mean?"
        answer = {"kind": "word", "direction": direction, "accept": list(entry["english"]),
                  "keywords": [], "show": entry["english"][0]}  # fmt: skip
        solution = f'{shown} means "{entry["english"][0]}".'
    return Item("language", entry["level"], entry["skill"], prompt, answer, solution, "bank",
                f"{entry['key']}:{direction}")  # fmt: skip


def check_word(item: Item, given: str) -> Verdict:
    answer = item.answer
    if answer["direction"] == "to_english":
        said = _english(given)
        if any(said == _english(gloss) for gloss in answer["accept"]):
            return Verdict("correct", f"Right: {item.solution}", "word list")
        return Verdict("incorrect", f"Not quite. {item.solution}", "word list")
    said = _letters(given)
    if any(said == _letters(form) for form in answer["accept"]):
        return Verdict("correct", f"Right: {answer['show']}.", "word list")
    if said and any(_roman(given) == _roman(form) for form in answer.get("roman") or []):
        return Verdict("correct", f"Right: {answer['show']}.", "word list")
    keywords = answer.get("keywords") or []
    if keywords and all(k in said for k in keywords):
        return Verdict("partial", f"Close: the usual way to say it is {answer['show']}.",
                       "word list")  # fmt: skip
    return Verdict("incorrect", f"Not quite: it is {answer['show']}.", "word list")


# ------------------------------------------------------------------ concepts: the rubric
COVER = 0.5  # of a point's own content words (the question's left out) the answer must hold
MIN_WORDS = 3  # an answer with fewer content words of its own is too short to mark


def rubric_item(points: list[str], *, prompt: str = "Explain this.", need: int = 0,
                model_answer: str = "", source: str = "", level: str = "beginner",
                skill: str = MATERIAL_SKILL, origin: str = "material", key: str = "",
                citations: list[dict[str, Any]] | None = None,
                track: str = "concepts") -> Item:  # fmt: skip
    need = need or len(points)
    answer = {"kind": "rubric", "points": list(points), "need": need, "source": source}
    model = model_answer or " ".join(points)
    solution = f"A full answer says: {model}" + (f"\n(Source: {source}.)" if source else "")
    return Item(track, level, skill, prompt, answer, solution, origin, key or "rubric",
                list(citations or []))  # fmt: skip


def concept_item(entry: dict[str, Any]) -> Item:
    return rubric_item(entry["points"], prompt=entry["question"], need=entry["need"],
                       model_answer=entry["model_answer"], source=entry["source"],
                       level=entry["level"], skill=entry["skill"], origin="bank",
                       key=entry["key"], citations=[{"source": entry["source"]}])  # fmt: skip


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?;])\s+|\n+", text) if s.strip()]


_CLAUSE = re.compile(r"(?<=[.!?;])\s+|\n+|,\s*|\s+(?:so|and|but|while|because|whereas)\s+")


def _covers(point: str, answer: str, asked: set[str], others: set[str] = frozenset()) -> tuple[
        bool, float]:  # fmt: skip
    """Whether the answer makes the point: most of the point's own content words are the
    answer's, at least one of them a word no other point of the rubric has (so a sentence making
    one point never counts for a second that shares its words), and no clause that says them
    adds a negation the point does not have."""
    from vesper.core.evidence import _negations, content

    words = content(point) - asked
    if not words:
        return False, 0.0
    said = content(answer) - asked
    shared = words & said
    share = len(shared) / len(words)
    if share < COVER or len(shared) < min(2, len(words)):
        return False, share
    distinctive = words - others
    if distinctive and not distinctive & said:
        return False, share
    # a point of two claims ("low when right and high when wrong") is made only when each claim
    # is: every part says at least one word the other parts do not (rubric slice v2)
    parts = [content(part) - asked for part in _PART.split(point)]
    parts = [part for part in parts if len(part) >= 2]
    for number, part in enumerate(parts if len(parts) > 1 else ()):
        own = part - set().union(*(p for j, p in enumerate(parts) if j != number))
        if own and not own & said:
            return False, share
    for clause in _CLAUSE.split(answer):
        # "does not remove" never covers "removes", whichever clause the negation is in, once
        # that clause says a word of the point (rubric slice v2: "... and never splits them")
        if words & content(clause) and _negations(clause) - _negations(point):
            return False, share
    return True, share


_PART = re.compile(r",\s*|;\s*|\s+(?:and|but|while|whereas)\s+")


def check_rubric(item: Item, given: str) -> Verdict:
    from vesper.core.evidence import content

    asked = content(item.prompt)
    own = content(given) - asked
    points = item.answer["points"]
    need = item.answer["need"]
    if len(own) < MIN_WORDS:
        return Verdict("incorrect", "Too short to mark: say it in your own words.\n"
                                    f"{item.solution}", "rubric")  # fmt: skip
    words = [content(point) - asked for point in points]
    covered = [(point, *_covers(point, given, asked,
                                set().union(*(w for j, w in enumerate(words) if j != i))))
               for i, point in enumerate(points)]  # fmt: skip
    hit = [p for p, ok, _ in covered if ok]
    missed = [p for p, ok, _ in covered if not ok]
    detail = {"covered": len(hit), "points": len(points), "need": need,
              "shares": [round(s, 2) for _, _, s in covered]}  # fmt: skip
    if len(hit) >= need:
        extra = f" It could also say: {'; '.join(missed)}." if missed else ""
        return Verdict("correct", f"Right: it makes {len(hit)} of the {len(points)} points."
                                  f"{extra}", "rubric", detail)  # fmt: skip
    missing = "; ".join(missed)
    verdict = "partial" if hit else "incorrect"
    lead = "Partly right" if hit else "Not yet"
    return Verdict(
        verdict,
        f"{lead}: it makes {len(hit)} of the {need} points needed. "
        f"Missing: {missing}.\n{item.solution}",
        "rubric",
        detail,
    )


# ------------------------------------------------------------------ the owner's materials
_DEFINITION = re.compile(
    r"^(?P<term>(?:[A-Z][\w\-]*|[a-z][\w\-]*-[\w\-]+)(?:\s+[\w\-]+){0,4}?)\s+"
    r"(?:is|are|refers\s+to|means|denotes)\s+(?:a|an|the)?\s*(?P<def>[^.]{15,300})[.]?$"
)
_NOT_TERMS = frozenset(
    {
        "it",
        "this",
        "that",
        "there",
        "here",
        "we",
        "they",
        "he",
        "she",
        "i",
        "you",
        "these",
        "those",
        "which",
        "what",
        "one",
        "each",
    }
)


def material_item(excerpt: dict[str, Any], track: str, level: str) -> Item | None:
    """A question from one of the owner's excerpts: a sentence that defines a term ("X is ...")
    becomes "what is X?", its definition the rubric. Cited to the excerpt. None when the excerpt
    defines nothing: no question is invented from it."""
    for sentence in _sentences(excerpt["text"]):
        found = _DEFINITION.match(sentence.strip())
        if not found:
            continue
        term = found.group("term").strip()
        if term.lower().split()[0] in _NOT_TERMS or len(term) > 60:
            continue
        definition = found.group("def").strip()
        prompt = f"According to {excerpt['title']}, what is {term[0].lower() + term[1:]}?"
        return rubric_item(
            [definition],
            prompt=prompt,
            need=1,
            model_answer=sentence.strip(),
            source=excerpt["title"],
            level=level,
            origin="material",
            key=f"excerpt:{excerpt['id']}:{term.lower()}",
            track=track,
            citations=[{"excerpt": excerpt["id"], "title": excerpt["title"]}],
        )
    return None
