"""Reading CapabilitySpec YAML from disk, and the checks that need the real world.

Split from ``spec.py`` deliberately: parsing is pure and structural, while
everything here touches the filesystem or the import system. The registry
(Phase 1 step 2) calls :func:`load_specs` once at startup and then
:func:`check_handlers`, so a typo'd entrypoint fails at start rather than
halfway through someone's request.

YAML duplicate keys are a hard error. PyYAML's default is to keep the last
occurrence silently, which would let a second ``verifier:`` block delete every
check above it — the exact class of silent hazard this project refuses.
"""

import importlib
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any

import yaml

from vesper.capabilities.spec import CapabilitySpec, SpecError

SPEC_SUFFIXES = (".yaml", ".yml")


class SpecCollectionError(ValueError):
    """Something is wrong across specs — a duplicate id, an unresolvable handler."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        listed = "\n".join(f"  - {problem}" for problem in self.problems)
        super().__init__(f"{len(self.problems)} problem(s) in the capability set\n{listed}")


class _RefusesDuplicateKeys:
    """A safe loader's constructor that refuses a duplicated mapping key instead of dropping one."""

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)  # type: ignore[attr-defined]
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r}", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)  # type: ignore[misc]


class _PyUniqueKeyLoader(_RefusesDuplicateKeys, yaml.SafeLoader):
    """PyYAML's pure-Python parser: the reference libyaml is tested against, and the fallback."""


# Every vesper process reads every spec when it starts. libyaml, the C parser that ships in
# the same ``yaml`` package, reads them in 129 ms where the Python parser took 963 ms, and
# reads every spec identically (tested). Its constructor is the same safe one.
_UniqueKeyLoader: type
if yaml.__with_libyaml__:

    class _CUniqueKeyLoader(_RefusesDuplicateKeys, yaml.CSafeLoader):
        """libyaml's parser with the safe constructor and the duplicate-key refusal."""

    _UniqueKeyLoader = _CUniqueKeyLoader
else:
    _UniqueKeyLoader = _PyUniqueKeyLoader


def default_specs_root() -> Path:
    """Where the project's own specs live: ``src/vesper/capabilities/specs``."""
    return Path(__file__).resolve().parent / "specs"


def spec_files(root: Path) -> list[Path]:
    """Every spec file under ``root``, sorted, skipping dot directories.

    ``capabilities/.versions/`` holds superseded versions kept for rollback. Loading
    them would register two capabilities with the same id.
    """
    if not root.is_dir():
        raise FileNotFoundError(f"capability specs directory does not exist: {root}")
    found = [
        path
        for path in sorted(root.rglob("*"))
        if path.suffix in SPEC_SUFFIXES
        and path.is_file()
        and not any(part.startswith(".") for part in path.relative_to(root).parts)
    ]
    return found


def load_spec_file(path: Path, *, relative_to: Path | None = None) -> CapabilitySpec:
    """Parse and validate one spec file. Raises SpecError listing every problem."""
    source = str(path.relative_to(relative_to)) if relative_to else str(path)
    text = path.read_text(encoding="utf-8")
    try:
        data = yaml.load(text, Loader=_UniqueKeyLoader)  # noqa: S506  SafeLoader subclass
    except yaml.YAMLError as error:
        raise SpecError(source, [f"invalid YAML: {error}"]) from error
    if data is None:
        raise SpecError(source, ["file is empty"])
    return CapabilitySpec.from_mapping(data, source=source)


def load_specs(root: Path | None = None) -> tuple[CapabilitySpec, ...]:
    """Load every spec under ``root``, sorted by id.

    Reports all malformed specs together: fixing a set of specs one exception at a
    time is exactly the friction that stops people adding capabilities.
    """
    root = root or default_specs_root()
    specs: list[CapabilitySpec] = []
    problems: list[str] = []

    for path in spec_files(root):
        try:
            specs.append(load_spec_file(path, relative_to=root))
        except SpecError as error:
            problems.extend(f"{error.source}: {problem}" for problem in error.problems)

    by_id: dict[str, CapabilitySpec] = {}
    for spec in specs:
        existing = by_id.get(spec.id)
        if existing is not None:
            problems.append(f"duplicate id {spec.id!r} in {existing.source} and {spec.source}")
            continue
        by_id[spec.id] = spec

    if problems:
        raise SpecCollectionError(problems)
    return tuple(sorted(by_id.values(), key=lambda spec: spec.id))


def resolve_entrypoint(spec: CapabilitySpec) -> Callable[..., Any]:
    """Import a handler's function. Raises SpecError if it cannot be reached."""
    handler = spec.handler
    if handler is None:
        raise SpecError(spec.source, [f"{spec.id} is a {spec.capability_class} and has no handler"])
    try:
        module = importlib.import_module(handler.module)
    except ImportError as error:
        raise SpecError(
            spec.source, [f"handler.entrypoint: cannot import {handler.module!r} ({error})"]
        ) from error
    target = getattr(module, handler.function, None)
    if target is None:
        raise SpecError(
            spec.source,
            [f"handler.entrypoint: {handler.module!r} has no attribute {handler.function!r}"],
        )
    if str(spec.capability_class) == "MODEL":
        # A MODEL handler is an object: messages(params) says what to ask, parse(text, params)
        # reads the answer; the executor's model runtime does the asking (core/executor.py).
        missing = [
            name for name in ("messages", "parse") if not callable(getattr(target, name, None))
        ]
        if missing:
            raise SpecError(
                spec.source,
                [f"handler.entrypoint: a MODEL handler needs {' and '.join(missing)}()"],
            )
        return target
    if not callable(target):
        raise SpecError(spec.source, [f"handler.entrypoint: {handler.entrypoint} is not callable"])
    return target


def resolve_egress(spec: CapabilitySpec) -> Callable[..., Any] | None:
    """Import a spec's ``egress`` function (what leaves, and where). None if it has none."""
    if spec.egress is None:
        return None
    module_name, function = spec.egress.split(":", 1)
    try:
        module = importlib.import_module(module_name)
    except ImportError as error:
        raise SpecError(
            spec.source, [f"egress: cannot import {module_name!r} ({error})"]
        ) from error
    target = getattr(module, function, None)
    if not callable(target):
        raise SpecError(spec.source, [f"egress: {spec.egress} is not a function"])
    return target


def check_handlers(specs: Iterable[CapabilitySpec]) -> list[str]:
    """Return one message per handler or egress function that cannot be imported."""
    problems: list[str] = []
    for spec in specs:
        if spec.handler is None:
            continue
        try:
            resolve_entrypoint(spec)
            resolve_egress(spec)
        except SpecError as error:
            problems.extend(f"{spec.id}: {problem}" for problem in error.problems)
    return problems


def check_composite_references(specs: Iterable[CapabilitySpec]) -> list[str]:
    """Return one message per COMPOSITE step naming a capability that does not exist."""
    specs = tuple(specs)
    known = {spec.id for spec in specs}
    return [
        f"{spec.id}: step {step.id!r} calls unknown capability {step.capability!r}"
        for spec in specs
        for step in spec.steps
        if step.capability not in known
    ]


def check_fixtures(specs: Iterable[CapabilitySpec], home: Path) -> list[str]:
    """Return one message per smoke-test fixture missing from disk.

    A fixture may be a directory: a capability whose input is a folder
    (``code.context_bundle``) needs a tree to smoke-test against, not a file. A recorded
    answer (``http``) is a fixture too; a skipped smoke test names none.
    """
    return [
        f"{spec.id}: smoke_test {kind} not found: {path}"
        for spec in specs
        if spec.smoke_test is not None
        for kind, path in (("fixture", spec.smoke_test.fixture), ("http", spec.smoke_test.http))
        if path and not (home / path).exists()
    ]
