"""The golden set: what a correct answer to a request looks like.

One YAML file of hand-verified entries, each an expected *verdict* rather than an
expected output. At Phase 1 that is the honest unit: the resolver decides, and a
wrong decision is the failure that matters. An entry may also carry ``execute``
parameters, and then the tool is run for real and its verifier must pass.

The loader is strict, because a golden set that quietly skips a malformed entry
reports a better number than the system deserves. Every problem is collected and
reported together, the way :mod:`vesper.capabilities.spec` does it.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

GOLDEN_DIR = Path(__file__).parent / "golden"
DEFAULT_GOLDEN = GOLDEN_DIR / "phase-1.yaml"
FIXTURE_PREFIX = "fixture:"
VERDICTS = frozenset({"dispatch", "clarify", "no_capability"})
# Where the router should send a request (core/enums.Route, core/router.py). From version 9 every
# entry the resolver should not dispatch names one; a dispatch entry's route is its capability's
# class and is not written out.
ROUTES = frozenset({"model", "wish", "clarify"})
ROUTE_REQUIRED_FROM = 9
# What an entry may say the session supplies (GoldenEntry.context). ``answer_in_focus: 1``
# (2026-10-16): said right after a model's answer, so a follow-up to it goes to a model.
CONTEXT_KEYS = frozenset({"draft_in_focus", "answer_in_focus"})


class GoldenSetError(ValueError):
    """The golden set itself is wrong. Never raised for a failing entry."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__(
            f"{len(problems)} problem(s) in the golden set:\n  - " + "\n  - ".join(problems)
        )


@dataclass(frozen=True, slots=True)
class GoldenEntry:
    """One hand-verified request and the decision it should produce."""

    id: str
    request: str
    verdict: str
    capability: str | None = None
    params: dict[str, Any] | None = None  # present only when the entry is executed
    from_request: bool = False  # parameters must come out of the request text itself
    provenance: str = ""
    note: str = ""
    route: str | None = None  # model | wish | clarify, for entries nothing should dispatch
    # What the session supplies, as run_request passes it: {"draft_in_focus": N} is a request
    # made right after one that wrote, showed or changed draft N (2026-10-10, mail.revise);
    # {"answer_in_focus": 1}, one made right after a model's answer (2026-10-16).
    context: dict[str, Any] | None = None

    @property
    def answer_in_focus(self) -> bool:
        return bool((self.context or {}).get("answer_in_focus"))

    @property
    def executes(self) -> bool:
        return self.params is not None or self.from_request

    @property
    def is_positive(self) -> bool:
        return self.verdict == "dispatch"


@dataclass(frozen=True, slots=True)
class GoldenSet:
    entries: tuple[GoldenEntry, ...]
    source: Path
    version: int = 1
    capabilities: tuple[str, ...] = field(default_factory=tuple)
    home: Path = Path()  # what a request's relative paths are resolved against
    known_misses: frozenset[str] = frozenset()  # entries that fail today, on purpose
    # The held-out slice (eval/holdout.py): scored like any set, reported in aggregate only.
    sealed: bool = False

    def __len__(self) -> int:
        return len(self.entries)

    def matching(self, prefix: str) -> "GoldenSet":
        """The subset whose ids start with ``prefix``; ``vesper eval --only env``."""
        kept = tuple(entry for entry in self.entries if entry.id.startswith(prefix))
        return GoldenSet(
            kept, self.source, self.version, self.capabilities, self.home, self.known_misses,
            self.sealed,
        )  # fmt: skip


def load_golden(path: Path | str = DEFAULT_GOLDEN, *, home: Path | None = None) -> GoldenSet:
    """Parse and validate the golden set. Raises :class:`GoldenSetError` on any problem."""
    source = Path(path)
    home = home or _repo_root()
    try:
        document = yaml.safe_load(source.read_text(encoding="utf-8"))
    except OSError as error:
        raise GoldenSetError([f"cannot read {source}: {error}"]) from None
    except yaml.YAMLError as error:
        raise GoldenSetError([f"{source} is not valid YAML: {error}"]) from None

    if not isinstance(document, dict):
        raise GoldenSetError([f"{source} must be a mapping with an 'entries' list"])
    raw_entries = document.get("entries")
    if not isinstance(raw_entries, list) or not raw_entries:
        raise GoldenSetError([f"{source} has no entries"])

    problems: list[str] = []
    entries: list[GoldenEntry] = []
    seen: set[str] = set()
    version = int(document.get("version", 1))
    for position, raw in enumerate(raw_entries, start=1):
        entry, entry_problems = _parse_entry(raw, position, home, version)
        problems.extend(entry_problems)
        if entry is None:
            continue
        if entry.id in seen:
            problems.append(f"entry {entry.id!r} appears more than once")
            continue
        seen.add(entry.id)
        entries.append(entry)

    # Entries known to fail: still run, still counted, still printed — but they do not
    # fail the command, because a gate that is permanently red is a gate people ignore.
    # Listing one that does not exist, or that has started passing, is itself a problem.
    known_misses = document.get("known_misses") or []
    if not isinstance(known_misses, list):
        problems.append("known_misses must be a list of entry ids")
        known_misses = []
    for identifier in known_misses:
        if identifier not in seen:
            problems.append(f"known_misses names {identifier!r}, which is not an entry")

    if problems:
        raise GoldenSetError(problems)
    return GoldenSet(
        entries=tuple(entries),
        source=source,
        version=version,
        capabilities=tuple(document.get("capabilities_at_time_of_writing") or ()),
        home=home,
        known_misses=frozenset(known_misses),
    )


def check_against_registry(golden: GoldenSet, registry) -> list[str]:
    """Problems only the registry can see: an entry naming a capability that is gone.

    Kept separate from loading so the golden set can be read and linted without
    building a registry, which is what the tests and the CLI's ``--no-execute`` do.
    """
    known = {spec.id for spec in registry.specs}
    problems = []
    for entry in golden.entries:
        if entry.capability and entry.capability not in known:
            problems.append(f"{entry.id}: expects {entry.capability}, which is not registered")
            continue
        if not entry.executes or entry.capability is None or entry.from_request:
            continue  # from_request params are checked by running the extractor
        spec = registry.get(entry.capability)
        allowed = set(spec.input_schema.get("properties", {}))
        unknown = sorted(set(entry.params or {}) - allowed)
        if unknown:
            problems.append(
                f"{entry.id}: execute params {unknown} are not in {entry.capability}'s input schema"
            )
        missing = sorted(set(spec.input_schema.get("required", [])) - set(entry.params or {}))
        if missing:
            problems.append(f"{entry.id}: execute is missing required param(s) {missing}")
    return problems


# ------------------------------------------------------------------ parsing
def _parse_entry(
    raw: Any, position: int, home: Path, version: int = 1
) -> tuple[GoldenEntry | None, list[str]]:
    where = f"entry {position}"
    if not isinstance(raw, dict):
        return None, [f"{where} is not a mapping"]
    identifier = raw.get("id")
    if not isinstance(identifier, str) or not identifier.strip():
        return None, [f"{where} has no id"]
    where = f"entry {identifier!r}"

    problems: list[str] = []
    request = raw.get("request")
    if not isinstance(request, str) or not request.strip():
        problems.append(f"{where} has no request text")

    expect = raw.get("expect")
    if not isinstance(expect, dict):
        problems.append(f"{where} has no expect block")
        return None, problems
    verdict = expect.get("verdict")
    if verdict not in VERDICTS:
        problems.append(f"{where}: verdict must be one of {sorted(VERDICTS)}, got {verdict!r}")
    capability = expect.get("capability")
    if verdict == "dispatch" and not capability:
        problems.append(f"{where}: a dispatch entry must name the capability it should reach")
    if verdict == "no_capability" and capability:
        problems.append(f"{where}: a no_capability entry must not name a capability")
    route = expect.get("route")
    if route is not None and route not in ROUTES:
        problems.append(f"{where}: route must be one of {sorted(ROUTES)}, got {route!r}")
    if route is not None and verdict == "dispatch":
        problems.append(f"{where}: a dispatch entry's route is its capability's class")
    if route is None and verdict != "dispatch" and version >= ROUTE_REQUIRED_FROM:
        problems.append(f"{where}: from version {ROUTE_REQUIRED_FROM} every entry names its route")

    params, from_request, param_problems = _parse_execute(raw.get("execute"), where, verdict, home)
    problems.extend(param_problems)
    context = raw.get("context")
    if context is not None and (
        not isinstance(context, dict)
        or set(context) - CONTEXT_KEYS
        or not all(isinstance(v, int) and not isinstance(v, bool) for v in context.values())
    ):
        problems.append(f"{where}: context holds only {sorted(CONTEXT_KEYS)}, each a number")
    if problems:
        return None, problems
    return (
        GoldenEntry(
            id=identifier,
            request=request,
            verdict=verdict,
            capability=capability,
            params=params,
            from_request=from_request,
            provenance=str(raw.get("provenance", "")),
            note=str(raw.get("note", "")),
            route=route,
            context=dict(context) if context else None,
        ),
        [],
    )


def _parse_execute(
    raw: Any, where: str, verdict: Any, home: Path
) -> tuple[dict[str, Any] | None, bool, list[str]]:
    if raw is None:
        return None, False, []
    if verdict != "dispatch":
        return None, False, [f"{where}: only a dispatch entry can be executed"]
    if not isinstance(raw, dict):
        return None, False, [f"{where}: execute must be a mapping"]
    if raw.get("from_request"):
        # The strongest form: the request alone must yield every parameter, which is
        # what actually happens when a person types it.
        if raw.get("params"):
            return None, True, [f"{where}: from_request and params are alternatives"]
        return None, True, []
    if not isinstance(raw.get("params"), dict):
        return None, False, [f"{where}: execute needs a params mapping, or from_request"]

    problems: list[str] = []
    params: dict[str, Any] = {}
    for name, value in raw["params"].items():
        if isinstance(value, str) and value.startswith(FIXTURE_PREFIX):
            relative = value[len(FIXTURE_PREFIX) :]
            resolved = (home / relative).resolve()
            if not resolved.exists():
                problems.append(f"{where}: fixture {relative} does not exist")
            params[name] = str(resolved)  # absolute: the executor requires it
        else:
            params[name] = value
    return (params if not problems else None), False, problems


def _repo_root() -> Path:
    """The directory fixture paths are relative to: the repository, not the package."""
    return Path(__file__).resolve().parents[3]
