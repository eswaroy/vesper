"""Testing a generated tool's tests: small changes to its code they should catch (the plan's
mutation-score gate; 2026-10-18, documents/engineer-features.md section 10).

Tests that still pass when ``<`` becomes ``<=``, ``and`` becomes ``or`` or a count is off by one
do not test the code. Each mutant is one such change, made on the syntax tree (never by text),
inside a function only (a constant at the top is a setting, not logic):

- comparisons swapped (``<``/``<=``, ``>``/``>=``, ``==``/``!=``, ``in``/``not in``,
  ``is``/``is not``);
- arithmetic swapped (``+``/``-``, ``*``/``//``, ``/``/``*``, ``%``/``*``), in ``x += 1`` too;
- ``and``/``or``; a ``not`` or a minus removed; a whole number one larger; ``True``/``False``;
- the condition of an ``if``, ``while`` or ``x if c else y`` turned around.

At most ``MAX_MUTANTS``, spread evenly over the code in a fixed order, so the same code always
gives the same mutants. The runner (``factory/runner.py``) runs the tests against each in the
container; the share they catch is the score, and a tool whose tests catch less than ``GATE``
is not offered for approval. A mutant can mean the same as the original (``x * 1``): the gate
leaves room for those, and the report lists every survivor for the owner to read.
"""

import ast
import copy
from dataclasses import dataclass

MAX_MUTANTS = 12
GATE = 0.6  # a share of mutants the tests must catch; chosen before any generated tool ran

_COMPARE = {
    ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq, ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}  # fmt: skip
_ARITHMETIC = {
    ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.FloorDiv, ast.FloorDiv: ast.Mult,
    ast.Div: ast.Mult, ast.Mod: ast.Mult,
}  # fmt: skip
_SYMBOLS = {
    ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!=",
    ast.In: "in", ast.NotIn: "not in", ast.Is: "is", ast.IsNot: "is not", ast.Add: "+",
    ast.Sub: "-", ast.Mult: "*", ast.FloorDiv: "//", ast.Div: "/", ast.Mod: "%",
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Mutant:
    number: int
    line: int
    change: str  # "< became <=", for the report
    source: str


class _Mutator(ast.NodeTransformer):
    """Counts the places a change can be made; makes the one numbered ``target``."""

    def __init__(self, target: int = -1) -> None:
        self.target = target
        self.sites: list[tuple[int, str]] = []  # (line, change)
        self._depth = 0

    def _site(self, node: ast.AST, change: str) -> bool:
        if self._depth == 0:
            return False
        self.sites.append((getattr(node, "lineno", 0), change))
        return len(self.sites) - 1 == self.target

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        self._depth += 1
        node.body = [self.visit(statement) for statement in node.body]  # never the defaults
        self._depth -= 1
        return node

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        self.generic_visit(node)
        for position, op in enumerate(node.ops):
            swap = _COMPARE.get(type(op))
            if swap is not None and self._site(node, f"{_SYMBOLS[type(op)]} became "
                                                     f"{_SYMBOLS[swap]}"):  # fmt: skip
                node.ops[position] = swap()
        return node

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        self.generic_visit(node)
        swap = _ARITHMETIC.get(type(node.op))
        if swap is not None and self._site(node, f"{_SYMBOLS[type(node.op)]} became "
                                                 f"{_SYMBOLS[swap]}"):  # fmt: skip
            node.op = swap()
        return node

    def visit_AugAssign(self, node: ast.AugAssign) -> ast.AST:
        self.generic_visit(node)
        swap = _ARITHMETIC.get(type(node.op))
        if swap is not None and self._site(node, f"{_SYMBOLS[type(node.op)]}= became "
                                                 f"{_SYMBOLS[swap]}="):  # fmt: skip
            node.op = swap()
        return node

    def visit_BoolOp(self, node: ast.BoolOp) -> ast.AST:
        self.generic_visit(node)
        names = ("and", "or") if isinstance(node.op, ast.And) else ("or", "and")
        if self._site(node, f"{names[0]} became {names[1]}"):
            node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        return node

    def visit_UnaryOp(self, node: ast.UnaryOp) -> ast.AST:
        self.generic_visit(node)
        if isinstance(node.op, ast.Not) and self._site(node, "a not was removed"):
            return node.operand
        if isinstance(node.op, ast.USub) and self._site(node, "a minus was removed"):
            return node.operand
        return node

    def visit_Constant(self, node: ast.Constant) -> ast.AST:
        if isinstance(node.value, bool):
            if self._site(node, f"{node.value} became {not node.value}"):
                return ast.copy_location(ast.Constant(not node.value), node)
        elif isinstance(node.value, int) and self._site(node, f"{node.value} became "
                                                              f"{node.value + 1}"):  # fmt: skip
            return ast.copy_location(ast.Constant(node.value + 1), node)
        return node

    def _turned(self, node: ast.If | ast.While | ast.IfExp) -> None:
        if self._site(node, "a condition was turned around"):
            node.test = ast.UnaryOp(op=ast.Not(), operand=node.test)

    def visit_If(self, node: ast.If) -> ast.AST:
        self._turned(node)
        self.generic_visit(node)
        return node

    def visit_While(self, node: ast.While) -> ast.AST:
        self._turned(node)
        self.generic_visit(node)
        return node

    def visit_IfExp(self, node: ast.IfExp) -> ast.AST:
        self._turned(node)
        self.generic_visit(node)
        return node


def sites(source: str) -> list[tuple[int, str]]:
    """Every place a mutant could be made, in order: (line, change)."""
    counter = _Mutator()
    counter.visit(ast.parse(source))
    return counter.sites


def mutants(source: str, limit: int = MAX_MUTANTS) -> list[Mutant]:
    """Up to ``limit`` mutants spread evenly over ``source``, the same every time."""
    tree = ast.parse(source)
    original = ast.unparse(tree)
    places = sites(source)
    if not places:
        return []
    if len(places) <= limit:
        chosen = list(range(len(places)))
    else:
        chosen = sorted({round(i * (len(places) - 1) / (limit - 1)) for i in range(limit)})
    found: list[Mutant] = []
    for target in chosen:
        mutated = _Mutator(target).visit(copy.deepcopy(tree))
        ast.fix_missing_locations(mutated)
        text = ast.unparse(mutated)
        if text == original:
            continue
        try:
            compile(text, "tool.py", "exec")
        except SyntaxError:
            continue
        line, change = places[target]
        found.append(Mutant(len(found) + 1, line, change, text + "\n"))
    return found
