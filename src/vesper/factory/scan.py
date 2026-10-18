"""Reading generated code before anything runs it (the capability factory's static scan, the
plan's "static scan for banned calls"; 2026-10-18, documents/engineer-features.md section 10).

Rules over the syntax tree, never a model, and an allowlist rather than a list of dangers:

- **imports**: the Python standard library modules in ``ALLOWED_IMPORTS`` only (computing,
  parsing, reading files, writing new ones); no network module, no ``os``, ``subprocess``,
  ``shutil``, ``ctypes``, ``pickle``, ``importlib`` or ``sqlite3``. The tests may also import
  ``pytest`` and the tool itself (``tool``), and nothing else;
- **no way around the rules**: ``eval``, ``exec``, ``compile``, ``__import__``, ``globals``,
  ``locals``, ``vars``, ``getattr``/``setattr``/``delattr`` with a computed name, double-underscore
  attributes and names (``__class__``, ``__globals__``, ``__builtins__`` and the rest);
- **no changing what is there**: deleting, renaming, moving, linking, unpacking an archive or
  changing permissions (``unlink``, ``rmdir``, ``rename``, ``chmod``, ``extractall``, ...);
- **nothing at import time** but imports, definitions and constants: a call there only to a few
  constructors (``re.compile``, ``frozenset``, ...), decorators from a short list, no ``if``,
  ``for``, ``try`` or ``with`` at the top of the file;
- **sizes**: 400 lines and 16,000 characters for each file; tests: at least three ``test_``
  functions, each asserting something.

The container and the guard enforce the same boundaries at run time (``safety/sandbox``); this
reading refuses code that tries before it ever runs, and says why, so the one repair the model
gets can fix it.
"""

import ast
from collections.abc import Iterable
from dataclasses import dataclass

MAX_LINES = 400
MAX_CHARS = 16_000
MIN_TESTS = 3

ALLOWED_IMPORTS = frozenset(
    {
        "abc", "array", "base64", "binascii", "bisect", "bz2", "calendar", "cmath", "codecs",
        "collections", "collections.abc", "colorsys", "configparser", "contextlib", "copy",
        "csv", "dataclasses", "datetime", "decimal", "difflib", "email", "email.message",
        "email.parser", "email.policy", "email.utils", "enum", "fnmatch", "fractions",
        "functools", "glob", "gzip", "hashlib", "heapq", "hmac", "html", "html.parser", "io",
        "ipaddress", "itertools", "json", "keyword", "lzma", "math", "mimetypes", "numbers",
        "operator", "pathlib", "pprint", "quopri", "random", "re", "shlex", "statistics",
        "string", "struct", "textwrap", "time", "tomllib", "typing", "unicodedata",
        "urllib.parse", "uuid", "xml.etree.ElementTree", "zipfile", "zlib", "zoneinfo",
    }
)  # fmt: skip
ALLOWED_NOTE = "only the standard library modules in vesper's contract (factory/scan.py)"
TEST_ONLY_IMPORTS = frozenset({"pytest", "tool"})

FORBIDDEN_NAMES = frozenset(
    {"eval", "exec", "compile", "__import__", "globals", "locals", "vars", "breakpoint",
     "input", "help", "exit", "quit", "memoryview", "__builtins__", "__loader__", "__spec__"}
)  # fmt: skip
FORBIDDEN_ATTRIBUTES = frozenset(
    {"unlink", "rmdir", "rmtree", "removedirs", "rename", "renames", "chmod", "lchmod",
     "chown", "symlink_to", "hardlink_to", "link_to", "extractall", "extract", "system",
     "popen", "kill", "fork", "startfile", "spawn", "spawnl", "spawnv", "execv", "execve",
     "execl", "putenv", "unsetenv", "load_module", "exec_module"}
)  # fmt: skip
ALLOWED_DUNDERS = frozenset({"__init__", "__name__", "__doc__"})
SAFE_DECORATORS = frozenset(
    {"staticmethod", "classmethod", "property", "dataclass", "dataclasses.dataclass",
     "functools.lru_cache", "functools.cache", "lru_cache", "cache", "functools.wraps",
     "pytest.fixture", "pytest.mark.parametrize", "pytest.mark.skip", "pytest.mark.skipif",
     "pytest.mark.xfail", "abstractmethod", "abc.abstractmethod", "functools.total_ordering",
     "total_ordering", "enum.unique", "unique"}
)  # fmt: skip
# Calls allowed where they run at import time: building constants, nothing else.
SAFE_IMPORT_TIME_CALLS = frozenset(
    {"frozenset", "set", "tuple", "dict", "list", "range", "int", "float", "str", "bytes",
     "bool", "sorted", "len", "re.compile", "decimal.Decimal", "Decimal", "fractions.Fraction",
     "Fraction", "datetime.timedelta", "timedelta", "datetime.date", "date", "datetime.time",
     "datetime.timezone", "timezone", "collections.namedtuple", "namedtuple",
     "typing.NamedTuple", "typing.TypeVar", "TypeVar", "string.Template", "Template",
     "dataclasses.field", "field", "enum.auto", "auto", "zoneinfo.ZoneInfo", "ZoneInfo",
     "pytest.mark.parametrize", "pytest.fixture", "pytest.param", "pytest.mark.skipif",
     "pytest.mark.skip", "pytest.mark.xfail", "pytest.approx", "lru_cache",
     "functools.lru_cache", "dataclass", "dataclasses.dataclass", "Path", "pathlib.Path",
     "PurePosixPath", "pathlib.PurePosixPath"}
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Signature:
    """``run``'s parameters: their names, and which have a default."""

    names: tuple[str, ...]
    with_default: frozenset[str]


def scan_module(source: str) -> list[str]:
    """Every problem with the tool's code, each one line for the person and the model."""
    tree, problems = _parse(source, "tool.py")
    if tree is None:
        return problems
    problems += _common(tree, ALLOWED_IMPORTS)
    if signature(tree) is None:
        problems.append("tool.py has no module-level function run(...)")
    return problems


def scan_tests(source: str) -> list[str]:
    """Every problem with the generated tests."""
    tree, problems = _parse(source, "test_tool.py")
    if tree is None:
        return problems
    problems += _common(tree, ALLOWED_IMPORTS | TEST_ONLY_IMPORTS)
    imports_tool = any(
        (isinstance(node, ast.ImportFrom) and node.module == "tool")
        or (isinstance(node, ast.Import) and any(a.name == "tool" for a in node.names))
        for node in tree.body
    )
    if not imports_tool:
        problems.append("test_tool.py must import the tool: from tool import run")
    tests = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
    if len(tests) < MIN_TESTS:
        problems.append(f"test_tool.py has {len(tests)} test function(s); at least {MIN_TESTS}")
    for test in tests:
        if not _asserts(test):
            problems.append(f"line {test.lineno}: {test.name} asserts nothing")
    return problems


def signature(tree_or_source: ast.Module | str) -> Signature | None:
    """``run``'s parameters (keyword arguments only: no ``*args`` or ``**kwargs``), or None."""
    tree = ast.parse(tree_or_source) if isinstance(tree_or_source, str) else tree_or_source
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "run":
            arguments = node.args
            if arguments.vararg or arguments.kwarg or arguments.posonlyargs:
                return None
            positional = [a.arg for a in arguments.args]
            first_default = len(positional) - len(arguments.defaults)
            defaults = positional[first_default:] if arguments.defaults else []
            keyword = [a.arg for a in arguments.kwonlyargs]
            keyword_defaults = {
                a.arg for a, d in zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True) if d
            }
            return Signature(tuple(positional + keyword), frozenset(defaults) | keyword_defaults)
    return None


# ---------------------------------------------------------------------- internals
def _parse(source: str, name: str) -> tuple[ast.Module | None, list[str]]:
    problems: list[str] = []
    lines = source.count("\n") + 1
    if lines > MAX_LINES:
        problems.append(f"{name} is {lines} lines; at most {MAX_LINES}")
    if len(source) > MAX_CHARS:
        problems.append(f"{name} is {len(source):,} characters; at most {MAX_CHARS:,}")
    try:
        return ast.parse(source, filename=name), problems
    except SyntaxError as error:
        return None, [*problems, f"{name} line {error.lineno}: not valid Python ({error.msg})"]


def _common(tree: ast.Module, allowed: frozenset[str]) -> list[str]:
    problems: list[str] = []
    for node in ast.walk(tree):
        problems += _node_problems(node, allowed)
    problems += _import_time(tree.body, top=True)
    return list(dict.fromkeys(problems))


def _node_problems(node: ast.AST, allowed: frozenset[str]) -> list[str]:
    line = getattr(node, "lineno", 0)
    if isinstance(node, ast.Import):
        return [f"line {line}: import {a.name} is not allowed ({ALLOWED_NOTE})"
                for a in node.names if a.name not in allowed]  # fmt: skip
    if isinstance(node, ast.ImportFrom):
        if node.level:
            return [f"line {line}: relative imports are not allowed"]
        module = node.module or ""
        if module in allowed:
            return []
        wanted = [f"{module}.{a.name}" for a in node.names]
        if all(name in allowed for name in wanted):
            return []
        return [f"line {line}: from {module} import ... is not allowed ({ALLOWED_NOTE})"]
    if isinstance(node, ast.Name):
        if node.id in FORBIDDEN_NAMES:
            return [f"line {line}: {node.id} is not allowed"]
        if _dunder(node.id) and node.id not in ALLOWED_DUNDERS:
            return [f"line {line}: {node.id} is not allowed"]
    if isinstance(node, ast.Attribute):
        if node.attr in FORBIDDEN_ATTRIBUTES:
            return [f"line {line}: .{node.attr} is not allowed (a tool never deletes, moves, "
                    "links, unpacks or changes what is there)"]  # fmt: skip
        if _dunder(node.attr) and node.attr not in ALLOWED_DUNDERS:
            return [f"line {line}: .{node.attr} is not allowed"]
    if (
        isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id in {"getattr", "setattr", "delattr"}
        and (len(node.args) < 2 or not isinstance(node.args[1], ast.Constant)
             or not isinstance(node.args[1].value, str) or _dunder(node.args[1].value))
    ):  # fmt: skip
        return [f"line {line}: {node.func.id} only with a plain written name"]
    if isinstance(node, ast.AsyncFunctionDef | ast.Await | ast.AsyncFor | ast.AsyncWith):
        return [f"line {line}: async code is not allowed"]
    if isinstance(node, ast.ExceptHandler) and node.type is None:
        return [f"line {line}: a bare except: catches everything; name the exception"]
    return []


def _import_time(body: Iterable[ast.stmt], *, top: bool) -> list[str]:
    """What runs when the file is imported: definitions, imports and constants only."""
    problems: list[str] = []
    for position, statement in enumerate(body):
        line = statement.lineno
        if isinstance(statement, ast.Import | ast.ImportFrom | ast.Pass):
            continue
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant):
            if position == 0 and isinstance(statement.value.value, str):
                continue  # the docstring
            problems.append(f"line {line}: only a docstring may stand alone at the top")
            continue
        if isinstance(statement, ast.FunctionDef):
            problems += _decorators(statement)
            for default in [*statement.args.defaults, *statement.args.kw_defaults]:
                if default is not None:
                    problems += _calls_at_import(default)
            continue
        if isinstance(statement, ast.ClassDef):
            problems += _decorators(statement)
            for base in statement.bases:
                problems += _calls_at_import(base)
            problems += _import_time(statement.body, top=False)
            continue
        if isinstance(statement, ast.Assign | ast.AnnAssign):
            if statement.value is not None:
                problems += _calls_at_import(statement.value)
            continue
        where = "at the top of the file" if top else "in a class body"
        problems.append(f"line {line}: {type(statement).__name__.lower()} is not allowed {where}"
                        " (it would run when the tool is imported)")  # fmt: skip
    return problems


def _decorators(definition: ast.FunctionDef | ast.ClassDef) -> list[str]:
    problems = []
    for decorator in definition.decorator_list:
        target = decorator.func if isinstance(decorator, ast.Call) else decorator
        name = _dotted(target)
        # pytest's own marks only: vesper's suite runs --strict-markers, so a mark of the
        # model's own would pass in the container and fail once approved.
        if name is None or name not in SAFE_DECORATORS:
            problems.append(f"line {decorator.lineno}: decorator {name or '?'} is not allowed")
        if isinstance(decorator, ast.Call):
            for argument in [*decorator.args, *(k.value for k in decorator.keywords)]:
                problems += _calls_at_import(argument)
    return problems


def _calls_at_import(expression: ast.AST) -> list[str]:
    problems = []
    for node in ast.walk(expression):
        if isinstance(node, ast.Lambda):
            continue
        if isinstance(node, ast.Call):
            name = _dotted(node.func)
            if name is None or name not in SAFE_IMPORT_TIME_CALLS:
                problems.append(f"line {node.lineno}: calling {name or 'that'} when the tool "
                                "is imported is not allowed; call it inside run()")  # fmt: skip
    return problems


def _asserts(test: ast.FunctionDef) -> bool:
    for node in ast.walk(test):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.With) and any(
            _dotted(item.context_expr.func if isinstance(item.context_expr, ast.Call)
                    else item.context_expr) in {"pytest.raises", "raises"}
            for item in node.items
        ):  # fmt: skip
            return True
    return False


def _dotted(node: ast.AST) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _dunder(name: str) -> bool:
    return len(name) > 4 and name.startswith("__") and name.endswith("__")
