"""The owner's approval of a generated tool, and taking it back (2026-10-18, the capability
factory; documents/engineer-features.md section 10).

``vesper factory approve P`` is typed by the owner at their terminal and nowhere else (never from
words, the page, a voice or a trigger). Nothing is written into vesper's tree before every one of
these holds, in this order:

1. the proposal **passed validation** in the container, and its files are **byte for byte** what
   was validated (a SHA-256 each);
2. its id is new and its four files would land only in the factory's own places
   (``ALLOWED_PLACES``: invariant 9, checked here in code, never by convention);
3. **the golden set**, run with and without it, gains **no wrong decision** (``vesper eval``'s
   own scoring; the held-out slice is left to the next ``vesper eval``);
4. the owner **types the capability's id**: reading it, not pressing a key.

Then the module, its spec (vesper's own, ACTIVE), its tests and a manifest are written with LF
line ends, the registry is loaded in a fresh process and the new tests run there; if either
fails, everything written is taken back. The files are left for the owner to commit: vesper
never commits. ``vesper factory rollback ID`` moves the four files into
``manifests/capabilities/.versions/`` (the last three versions kept) and reopens the group.
"""

import hashlib
import json
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from vesper.factory import generate, store

VERSIONS_KEPT = 3
# Invariant 9: the only places the factory ever writes inside vesper's tree.
ALLOWED_PLACES = (
    "src/vesper/capabilities/made",
    "src/vesper/capabilities/specs/made",
    "tests/made",
    "manifests/capabilities",
)
_IMPORT = re.compile(r"^([ \t]*)from[ \t]+tool[ \t]+import[ \t]+", re.MULTILINE)
_IMPORT_MODULE = re.compile(r"^([ \t]*)import[ \t]+tool[ \t]*$", re.MULTILINE)


def source_root() -> Path:
    """The repository vesper runs from: ``src/vesper/factory/approve.py`` is three below it."""
    return Path(__file__).resolve().parents[3]


@dataclass(frozen=True, slots=True)
class Places:
    module: Path
    spec: Path
    tests: Path
    manifest: Path

    def all(self) -> tuple[Path, ...]:
        return (self.module, self.spec, self.tests, self.manifest)


def places(capability_id: str, root: Path) -> Places:
    name = capability_id.split(".", 1)[1]
    return Places(
        module=root / "src/vesper/capabilities/made" / f"{name}.py",
        spec=root / "src/vesper/capabilities/specs/made" / f"made_{name}.yaml",
        tests=root / "tests/made" / f"test_made_{name}.py",
        manifest=root / "manifests/capabilities" / f"{capability_id}.json",
    )


def inside_allowed(path: Path, root: Path) -> bool:
    resolved = path.resolve()
    return any(resolved.is_relative_to((root / place).resolve()) for place in ALLOWED_PLACES)


def approved_tests(tests: str, module_name: str) -> str:
    """The generated tests importing the tool from its approved home."""
    target = f"vesper.capabilities.made.{module_name}"
    text = _IMPORT.sub(lambda m: f"{m.group(1)}from {target} import ", tests)
    return _IMPORT_MODULE.sub(lambda m: f"{m.group(1)}import {target} as tool", text)


@dataclass(slots=True)
class Outcome:
    approved: bool
    said: str
    written: list[str] = field(default_factory=list)  # paths relative to the repository
    eval_delta: dict[str, Any] = field(default_factory=dict)


def golden_delta(candidate: Any, registry: Any, embedder: Any,
                 golden: Any = None) -> dict[str, Any]:  # fmt: skip
    """The golden set with and without ``candidate`` (made ACTIVE): routing, the wrong
    decisions by entry id, false dispatch. No entry's words, only ids and rates."""
    from dataclasses import replace

    from vesper.capabilities.registry import Registry
    from vesper.capabilities.spec import Status
    from vesper.eval import load_golden, run_eval
    from vesper.eval.runner import FALSE_DISPATCH, WRONG_CAPABILITY

    golden = golden or load_golden()
    remembered = _Remembering(embedder)
    before = run_eval(golden, registry, remembered, execute=False)
    together = Registry([*registry.declared, replace(candidate, status=Status.ACTIVE)],
                        embedder=embedder)  # fmt: skip
    after = run_eval(golden, together, remembered, execute=False)

    def wrong(report: Any) -> set[str]:
        return {r.entry.id for r in report.results
                if r.outcome in {WRONG_CAPABILITY, FALSE_DISPATCH}
                and r.entry.id not in report.known_misses}  # fmt: skip

    return {
        "golden_version": getattr(golden, "version", None),
        "entries": before.total,
        "routing_before": round(before.routing_accuracy, 4),
        "routing_after": round(after.routing_accuracy, 4),
        "false_dispatch_before": round(before.false_dispatch_rate, 4),
        "false_dispatch_after": round(after.false_dispatch_rate, 4),
        "wrong_before": sorted(wrong(before)),
        "wrong_after": sorted(wrong(after)),
        "newly_wrong": sorted(wrong(after) - wrong(before)),
        "took_from_others": sorted(
            r.entry.id for r in after.results if r.capability == candidate.id
            and r.entry.is_positive and r.entry.capability != candidate.id
        ),
    }  # fmt: skip


def approve(
    proposal_id: int,
    *,
    factory: Any,
    registry: Any,
    delta: Callable[[Any], Mapping[str, Any]],
    typed: Callable[[str], str],
    root: Path | None = None,
    verify: Callable[[Places, Path], str | None] | None = None,
    trash: Callable[[str], None] | None = None,
    now: Callable[[], datetime] = datetime.now,
) -> Outcome:
    """The approval, in the order the module docstring gives. ``typed(question)`` returns what
    the owner typed; ``delta(candidate)`` is ``golden_delta`` bound to this session."""
    root = root or source_root()
    proposal = factory.proposal(proposal_id)
    if proposal is None:
        return Outcome(False, f"there is no proposal {proposal_id}: vesper factory list")
    if proposal.status != store.VALIDATED:
        return Outcome(False, f"proposal {proposal_id} is {proposal.status.lower()}: only one "
                       "that passed validation can be approved")  # fmt: skip
    folder = Path(proposal.folder)
    found = generate.hashes_of(folder)
    if not proposal.hashes or found != proposal.hashes:
        return Outcome(False, f"proposal {proposal_id}'s files changed since they were validated:"
                       " propose it again")  # fmt: skip
    draft = generate.Draft.from_dict(json.loads((folder / "draft.json").read_text("utf-8")))
    if draft.capability_id in registry.by_id or any(
        s.id == draft.capability_id for s in registry.declared
    ):  # fmt: skip
        return Outcome(False, f"{draft.capability_id} already exists: roll it back first")
    where = places(draft.capability_id, root)
    for path in where.all():
        if not inside_allowed(path, root):  # invariant 9, never relaxed
            return Outcome(False, f"refused: {path} is outside the factory's own places")
        if path.exists():
            return Outcome(False, f"{path.relative_to(root)} already exists: nothing written")
    candidate = generate.candidate(draft)
    eval_delta = dict(delta(candidate))
    if eval_delta.get("newly_wrong"):
        return Outcome(False, "refused: with it, the golden set decides "
                       f"{', '.join(eval_delta['newly_wrong'])} wrongly. Its examples take "
                       "requests that are not its own", eval_delta=eval_delta)  # fmt: skip
    answer = typed(f"Type {draft.capability_id} to approve it (anything else keeps it out): ")
    if answer.strip() != draft.capability_id:
        return Outcome(False, "not approved: nothing was written", eval_delta=eval_delta)

    group = factory.group(proposal.group_id)
    written = _write(where, draft, proposal, group, eval_delta, root, now())
    problem = (verify or _verify)(where, root)
    if problem is not None:
        _take_back(written, trash)
        return Outcome(False, f"not approved: {problem}. Everything written was taken back",
                       eval_delta=eval_delta)  # fmt: skip
    factory.update_proposal(proposal.id, status=store.APPROVED)
    if group is not None:
        factory.set_status(group.id, store.CLOSED, closed_by=draft.capability_id)
    relative = [str(path.relative_to(root)).replace("\\", "/") for path in written]
    return Outcome(
        True,
        f"{draft.capability_id} is approved and in vesper's tree; it is used from the next start "
        f"of vesper. Commit it yourself: git add {' '.join(relative)}",
        relative, eval_delta,
    )  # fmt: skip


def rollback(
    capability_id: str,
    *,
    factory: Any,
    root: Path | None = None,
    trash: Callable[[str], None] | None = None,
    now: Callable[[], datetime] = datetime.now,
) -> Outcome:
    """Take an approved tool out of vesper's tree: its files kept under ``.versions``."""
    root = root or source_root()
    where = places(capability_id, root)
    if not where.manifest.is_file():
        return Outcome(False, f"{capability_id} was not made by the factory (no manifest)")
    manifest = json.loads(where.manifest.read_text(encoding="utf-8"))
    version = manifest.get("to_version", "1.0.0")
    archive = root / "manifests/capabilities/.versions" / (
        f"{capability_id}-{version}-{now().strftime('%Y%m%d%H%M%S')}")  # fmt: skip
    archive.mkdir(parents=True)
    moved = []
    for path in where.all():
        if path.is_file():
            path.replace(archive / path.name)
            moved.append(str(path.relative_to(root)).replace("\\", "/"))
    _prune_versions(root, capability_id, trash)
    for proposal in factory.proposals():
        if proposal.capability_id == capability_id and proposal.status == store.APPROVED:
            factory.update_proposal(proposal.id, status=store.ROLLED_BACK)
            if factory.group(proposal.group_id) is not None:
                factory.set_status(proposal.group_id, store.OPEN)
    return Outcome(True, f"{capability_id} is out of vesper's tree from its next start; its "
                   f"files are in {archive.relative_to(root)}. Commit the removal yourself.",
                   moved)  # fmt: skip


# ---------------------------------------------------------------------- internals
def _write(where: Places, draft: Any, proposal: Any, group: Any, eval_delta: Mapping[str, Any],
           root: Path, when: datetime) -> list[Path]:  # fmt: skip
    folder = Path(proposal.folder)
    module_text = (folder / "tool.py").read_text(encoding="utf-8")
    tests_text = approved_tests((folder / "test_tool.py").read_text(encoding="utf-8"),
                                draft.module_name)  # fmt: skip
    report = proposal.report or {}
    header = [
        f"{draft.capability_id} — written by vesper's capability factory (prompt "
        f"{generate.PROMPT_VERSION}, {proposal.model or '?'}) for wish-list group "
        f"{proposal.group_id}, proposal {proposal.id};",
        f"validated in the Docker sandbox ({_validation_line(report)}) and approved by the owner "
        f"on {when.strftime('%Y-%m-%d')}.",
        f"Manifest: manifests/capabilities/{draft.capability_id}.json. Its spec is vesper's own "
        "(factory/generate.build_spec); the cost was",
        "measured on its logged requests in the container"
        if report.get("run_ms")
        else "not measured (no logged request could run): a cautious guess",
    ]
    spec_text = generate.spec_text(draft, header, status="ACTIVE",
                                   cost=report.get("run_ms") or None)  # fmt: skip
    day = when.strftime("%Y-%m-%d")
    tests_doc = (f'"""Tests vesper\'s capability factory wrote for {draft.capability_id}, '
                 f'approved by the owner on {day}."""\n\n')  # fmt: skip
    files = {
        where.module: module_text,
        where.spec: spec_text,
        where.tests: tests_doc + tests_text,
    }
    written: list[Path] = []
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as handle:  # never over a file
            handle.write(text if text.endswith("\n") else text + "\n")
        written.append(path)
    manifest = {
        "artifact": f"capability:{draft.capability_id}",
        "from_version": None,
        "to_version": "1.0.0",
        "promoted_at": when.isoformat(timespec="seconds"),
        "reason": (
            f"written by vesper's capability factory for wish-list group "
            f"{proposal.group_id}"
            + (
                f" ({len(group.trace_ids)} requests in "
                f"{group.conversations} separate conversations)"
                if group
                else ""
            )
        ),
        "proposal": proposal.id,
        "model": proposal.model,
        "prompt": generate.PROMPT_VERSION,
        "validation": {
            "tests": {k: report.get("tests", {}).get(k) for k in ("total", "passed", "failed")},
            "mutation": {
                k: report.get("mutation", {}).get(k) for k in ("total", "killed", "score", "gate")
            },
            "logged_requests": len(report.get("cases", [])),
            "reached": sum(1 for c in report.get("cases", []) if c.get("reached")),
            "ran": sum(1 for c in report.get("cases", []) if c.get("ran")),
            "answered": sum(1 for c in report.get("cases", []) if c.get("answered")),
        },
        "eval_delta": {k: v for k, v in eval_delta.items() if k != "took_from_others"},
        "approved_by": "user",
        "files": {
            name: str(getattr(where, name).relative_to(root)).replace("\\", "/")
            for name in ("module", "spec", "tests")
        },
        "sha256": {
            name: hashlib.sha256(getattr(where, name).read_bytes()).hexdigest()
            for name in ("module", "spec", "tests")
        },
    }
    where.manifest.parent.mkdir(parents=True, exist_ok=True)
    with where.manifest.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(manifest, indent=2) + "\n")
    written.append(where.manifest)
    return written


def _validation_line(report: Mapping[str, Any]) -> str:
    tests = report.get("tests", {})
    mutation = report.get("mutation", {})
    parts = [f"tests {tests.get('passed', 0)} of {tests.get('total', 0)}"]
    if mutation.get("total"):
        parts.append(f"mutants caught {mutation.get('killed')} of {mutation.get('total')}")
    cases = report.get("cases", [])
    parts.append(f"{sum(1 for c in cases if c.get('reached'))} of {len(cases)} logged requests "
                 "reach it")  # fmt: skip
    return ", ".join(parts)


def _verify(where: Places, root: Path) -> str | None:
    """The registry loads with it and its own tests pass, each in a fresh process here, on the
    tree written to: its ``src`` first on the path, so a copy of vesper is checked as itself."""
    import os

    python = sys.executable
    search = [str(root / "src"), os.environ.get("PYTHONPATH", "")]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in search if p)}
    loaded = subprocess.run(  # vesper's own interpreter and a fixed command
        [python, "-c", "from vesper.capabilities.registry import Registry; Registry.load()"],
        capture_output=True, text=True, cwd=root, timeout=300, check=False, env=env,
    )  # fmt: skip
    if loaded.returncode != 0:
        last = (loaded.stderr or loaded.stdout).strip().splitlines()[-1:] or ["?"]
        return f"the registry would not load with it ({last[0][:200]})"
    with tempfile.TemporaryDirectory(prefix="vesper-approve-") as scratch:
        tested = subprocess.run(  # vesper's own interpreter and a fixed command
            [python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--basetemp",
             str(Path(scratch) / "t"), str(where.tests)],
            capture_output=True, text=True, cwd=root, timeout=300, check=False, env=env,
        )  # fmt: skip
    if tested.returncode != 0:
        last = (tested.stdout or tested.stderr).strip().splitlines()[-1:] or ["?"]
        return f"its tests did not pass on this machine ({last[0][:200]})"
    return None


def _take_back(paths: list[Path], trash: Callable[[str], None] | None) -> None:
    send = trash or _send2trash
    for path in reversed(paths):
        if path.exists():
            send(str(path))


def _prune_versions(root: Path, capability_id: str, trash: Callable[[str], None] | None) -> None:
    folder = root / "manifests/capabilities/.versions"
    kept = sorted(p for p in folder.glob(f"{capability_id}-*") if p.is_dir())
    for old in kept[:-VERSIONS_KEPT]:
        (trash or _send2trash)(str(old))


def _send2trash(path: str) -> None:
    from send2trash import send2trash

    send2trash(path)


class _Remembering:
    """The embedder, each text embedded once: the golden set runs twice for one approval."""

    def __init__(self, embedder: Any) -> None:
        self._embedder = embedder
        self._seen: dict[str, Any] = {}

    def __getattr__(self, name: str) -> Any:
        return getattr(self._embedder, name)

    def embed(self, texts: Any) -> list[Any]:
        missing = [t for t in dict.fromkeys(texts) if t not in self._seen]
        if missing:
            for text, vector in zip(missing, self._embedder.embed(missing), strict=True):
                self._seen[text] = vector
        return [self._seen[t] for t in texts]
