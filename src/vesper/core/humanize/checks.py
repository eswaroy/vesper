"""Proof that an edit changed only the wording (P8). Every edit passes these, or it is not made."""

import ast
import hashlib
import re
from collections import Counter

from vesper.core import evidence
from vesper.core.humanize import spans

MIN_RATIO = 0.4
MAX_RATIO = 1.3
_CITATIONS = (spans.CITE_TEX, spans.CITE_TEXT)


def _strip_docstrings(tree: ast.AST) -> ast.AST:
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            value = getattr(first, "value", None)
            if (
                isinstance(first, ast.Expr)
                and isinstance(value, ast.Constant)
                and isinstance(value.value, str)
            ):
                node.body = node.body[1:] or [ast.Pass()]
    return tree


def _same_code(before: str, after: str) -> bool:
    try:
        return ast.dump(_strip_docstrings(ast.parse(before))) == ast.dump(
            _strip_docstrings(ast.parse(after))
        )
    except SyntaxError:
        return False


def _multiset(pattern: re.Pattern[str], text: str) -> Counter[str]:
    return Counter(found.group(0) for found in pattern.finditer(text))


def _maths_hash(text: str) -> str:
    joined = "\x00".join(sorted(found.group(0) for found in spans.MATHS.finditer(text)))
    return hashlib.sha256(joined.encode()).hexdigest()


def document_problems(before: str, after: str, kind: str) -> list[str]:
    """Which locks an edit broke: ``ast``, ``maths``, ``citation``, ``number``, ``name``."""
    if kind == "python":
        return [] if _same_code(before, after) else ["ast"]
    problems = []
    if kind == "tex" and _maths_hash(before) != _maths_hash(after):
        problems.append("maths")
    if any(_multiset(p, before) != _multiset(p, after) for p in _CITATIONS):
        problems.append("citation")
    plain_before, plain_after = before, after
    if kind == "tex":
        plain_before, plain_after = spans.MATHS.sub(" ", before), spans.MATHS.sub(" ", after)
    if _multiset(spans.NUMBER, plain_before) != _multiset(spans.NUMBER, plain_after):
        problems.append("number")
    if _multiset(spans.NAME, plain_before) != _multiset(spans.NAME, plain_after):
        problems.append("name")
    return problems


def edit_problem(before: str, after: str, *, by_model: bool) -> str:
    """Why this masked edit may not be made; empty when it may."""
    if spans.placeholders(before) != spans.placeholders(after):
        return "a protected span changed"
    if not by_model:  # a reviewed replacement from the bank: the document's own checks follow
        return ""
    bare_before, bare_after = (re.sub(r"\[\[P\d+\]\]", " ", t) for t in (before, after))
    ratio = len(after) / max(1, len(before))
    if not MIN_RATIO <= ratio <= MAX_RATIO:
        return "the length moved too far"
    for claim, source in ((bare_after, bare_before), (bare_before, bare_after)):
        held, why = evidence.supports(claim, source)
        if not held and evidence.content(claim):
            return f"meaning: {why}"
    return ""
