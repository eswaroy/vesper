"""What may not change, found by rule and hidden behind placeholders before anything is edited.

Standard library only: ``ast`` and ``tokenize`` for Python and regular expressions for TeX and text.
A document is cut into editable units; everything outside a unit is never touched.
"""

import ast
import io
import re
import tokenize
from dataclasses import dataclass, field

_PLACE = re.compile(r"\[\[P(\d+)\]\]")
_ENVS = (
    r"equation|align|alignat|gather|multline|eqnarray|displaymath|math|flalign|figure|table|"
    r"tabular|verbatim|lstlisting|minted|algorithm"
)
MATHS = re.compile(
    rf"\\begin\{{(?P<env>{_ENVS})\*?\}}.*?\\end\{{(?P=env)\*?\}}"
    r"|\$\$.+?\$\$|\\\[.+?\\\]|\\\(.+?\\\)|(?<![\\$])\$(?!\$)[^$\n]+?\$",
    re.DOTALL,
)
CITE_TEX = re.compile(
    r"\\(?:cite\w*|ref|eqref|autoref|cref|Cref|pageref|label|url|href)\*?"
    r"(?:\[[^\]]*\])*\{[^{}]*\}(?:\{[^{}]*\})?"
)
COMMAND = re.compile(r"\\[a-zA-Z@]+\*?(?:\[[^\]]*\])*(?:\{[^{}]*\})*|%[^\n]*")
CITE_TEXT = re.compile(
    r"\[\d+(?:\s*[,-]\s*\d+)*\]|\([A-Z][\w-]+(?: et al\.?)?,? (?:19|20)\d\d[a-z]?\)"
)
NUMBER = re.compile(
    r"[$\u20b9\u20ac\u00a3]?\d[\d,]*(?:\.\d+)?"
    r"(?:\s?(?:%|percent|million|billion|thousand|crore|lakh|[kK][mg]?|ms|GB|MB|TB))?(?!\w)"
)
FENCE = re.compile(r"```.*?```", re.DOTALL)
INLINE = re.compile(r"`[^`\n]+`")
URL = re.compile(r"https?://[^\s)\]>]+")
QUOTE = re.compile(r'"[^"\n]{1,300}"|\u201c[^\u201d\n]{1,300}\u201d')
NAME = re.compile(
    r"\b(?:Dr|Mr|Mrs|Ms|Prof)\.\s+[A-Z][\w-]+"
    r"|(?<=[a-z,;:] )[A-Z][\w-]+(?: [A-Z][\w-]+)*"
)
_TEXT_PATTERNS = (FENCE, INLINE, URL, QUOTE, CITE_TEXT, NUMBER, NAME)
_TEX_PATTERNS = (MATHS, CITE_TEX, COMMAND, QUOTE, NUMBER, NAME)
_KINDS = {".txt": "text", ".md": "text", ".markdown": "text", ".rst": "text", ".tex": "tex",
          ".py": "python"}  # fmt: skip


def kind_of(suffix: str) -> str | None:
    return _KINDS.get(suffix.lower())


@dataclass(slots=True)
class Masked:
    text: str
    spans: list[str] = field(default_factory=list)


def protect(text: str, kind: str) -> Masked:
    """``text`` with every span that may not change replaced by ``[[Pn]]``."""
    masked = Masked(text)

    def hide(found: re.Match[str]) -> str:
        masked.spans.append(found.group(0))
        return f"[[P{len(masked.spans) - 1}]]"

    for pattern in _TEX_PATTERNS if kind == "tex" else _TEXT_PATTERNS:
        masked.text = pattern.sub(hide, masked.text)
    return masked


def restore(text: str, spans: list[str]) -> str:
    """The placeholders put back, innermost last, because a span can hold an earlier placeholder."""
    previous = None
    while previous != text:
        previous = text
        text = _PLACE.sub(lambda m: spans[int(m.group(1))], text)
    return text


def placeholders(text: str) -> list[str]:
    return sorted(_PLACE.findall(text))


@dataclass(frozen=True, slots=True)
class Unit:
    start: int
    end: int
    text: str


def _paragraphs(source: str) -> list[Unit]:
    units = []
    position = 0
    for block in re.split(r"(\n\s*\n)", source):
        if block.strip() and not block.startswith("\n"):
            lead = len(block) - len(block.lstrip())
            units.append(Unit(position + lead, position + len(block.rstrip()), block.strip()))
        position += len(block)
    return units


def _is_prose(unit: Unit, kind: str) -> bool:
    text = unit.text
    if kind == "text":
        return not (text.startswith(("#", "```", "|", "    ")) or FENCE.fullmatch(text))
    return not text.startswith(("%", "\\documentclass", "\\usepackage"))


def _python_units(source: str) -> list[Unit]:
    lines = source.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))

    def at(row: int, column: int) -> int:
        return offsets[row - 1] + len(lines[row - 1].encode()[:column].decode())

    units = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            lead = len(token.string) - len(token.string.lstrip("# "))
            start = at(*token.start) + lead
            if token.string[lead:].strip():
                units.append(Unit(start, at(*token.end), token.string[lead:]))
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            first = node.body[0] if node.body else None
            value = getattr(first, "value", None)
            if not (isinstance(value, ast.Constant) and isinstance(value.value, str)):
                continue
            start = at(first.lineno, first.col_offset)
            end = at(first.end_lineno, first.end_col_offset)
            raw = source[start:end]
            quote = 3 if raw[:3] in ('"""', "'''") else 1
            units.append(Unit(start + quote, end - quote, raw[quote:-quote]))
    return sorted(units, key=lambda unit: unit.start)


def units_of(source: str, kind: str) -> list[Unit]:
    """The parts of a document that may be edited."""
    if kind == "python":
        return _python_units(source)
    return [unit for unit in _paragraphs(source) if _is_prose(unit, kind)]
