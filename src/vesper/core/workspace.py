"""The task workspace: typed artifacts, ``$ref`` resolution, checkpoints, delivery.

A task that runs several capabilities passes values between them here, never as
bare strings. Four rules carry the design:

- **Artifacts are typed and immutable.** Each has a type taken from the producing
  capability's output schema, and a name is bound once. Rebinding a name mid-task is
  how a later step silently reads a value an earlier step never produced.
- **A reference is a whole value** — ``"$contract_text"``, never text spliced into a
  longer string — and it is type-checked against the consuming parameter before
  the step runs.
- **Checkpoints are atomic and trust nothing on resume.** Every file artifact is
  recorded with its SHA-256; a resumed task re-hashes them, and a file that changed
  or vanished invalidates the step that produced it and everything downstream.
- **Sensitivity only rises.** An artifact derived from a CRITICAL input is CRITICAL.

``deliver`` hands a file to the place the person chose and never overwrites: an
existing name gets a numbered sibling, and the file is created with exclusive
creation, so even a file appearing at the same moment is not clobbered. Every
delivery goes through the undo journal, which it requires: ``vesper undo`` takes it back.

Checkpoints hold real values because a resumed task needs them. NORMAL state is local and
plaintext under ``data/tasks/``. HIGH and CRITICAL checkpoint JSON and spills are authenticated-
encrypted with the trace-store key; without that key they are refused before a copy is written.
"""

import hashlib
import json
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from vesper.core.enums import Sensitivity

CHECKPOINT_FILE = "checkpoint.json"
CHECKPOINT_VERSION = 1
SPILL_BYTES = 256_000  # inline values larger than this are written to their own file
_REFERENCE = re.compile(r"\$([a-z_][a-z0-9_]*)")
_HASH_CHUNK = 1 << 20
_SENSITIVITY_ORDER = (Sensitivity.NORMAL, Sensitivity.HIGH, Sensitivity.CRITICAL)
STEP_STATES = frozenset(
    {
        "planned",
        "approved",
        "running",
        "effect_observed",
        "verified",
        "waiting",
        "failed",
        "completed",
    }
)


class ArtifactType(StrEnum):
    FILE = "file"  # a path to a file on disk
    TEXT = "text"
    NUMBER = "number"
    BOOLEAN = "boolean"
    JSON = "json"  # a list or mapping


# Output-schema type -> artifact type.
_FROM_SCHEMA = {
    "file": ArtifactType.FILE,
    "string": ArtifactType.TEXT,
    "integer": ArtifactType.NUMBER,
    "number": ArtifactType.NUMBER,
    "boolean": ArtifactType.BOOLEAN,
    "array": ArtifactType.JSON,
    "object": ArtifactType.JSON,
}

# Input-schema type -> artifact types it accepts. A string parameter accepts a file
# artifact (it receives the path); nothing else converts implicitly.
_ACCEPTS = {
    "file": {ArtifactType.FILE},
    "string": {ArtifactType.TEXT, ArtifactType.FILE},
    "integer": {ArtifactType.NUMBER},
    "number": {ArtifactType.NUMBER},
    "boolean": {ArtifactType.BOOLEAN},
    "array": {ArtifactType.JSON},
    "object": {ArtifactType.JSON},
}


class WorkspaceError(ValueError):
    """A reference, binding or checkpoint problem. Carries every problem found."""

    def __init__(self, problems: Iterable[str]) -> None:
        self.problems = tuple(problems)
        super().__init__("; ".join(self.problems))


def artifact_type_for(schema_type: str | None) -> ArtifactType:
    return _FROM_SCHEMA.get(schema_type or "", ArtifactType.JSON)


def accepts(parameter_type: str | None, artifact_type: ArtifactType) -> bool:
    return artifact_type in _ACCEPTS.get(parameter_type or "", set(ArtifactType))


def references_in(value: Any) -> list[str]:
    """Artifact names a parameter value refers to, including inside lists and mappings."""
    if isinstance(value, str):
        match = _REFERENCE.fullmatch(value)
        return [match.group(1)] if match else []
    if isinstance(value, Mapping):
        return [name for item in value.values() for name in references_in(item)]
    if isinstance(value, list | tuple):
        return [name for item in value for name in references_in(item)]
    return []


def raise_sensitivity(*levels: Sensitivity | str | None) -> Sensitivity:
    """The highest of the given levels. Derived data is never less sensitive."""
    present = [Sensitivity(level) for level in levels if level is not None]
    return max(present, key=_SENSITIVITY_ORDER.index) if present else Sensitivity.NORMAL


@dataclass(frozen=True, slots=True)
class Artifact:
    name: str
    type: ArtifactType
    value: Any  # a path string for FILE
    produced_by: str  # a capability id, or "input" for the task's own parameters
    step_id: str | None
    sensitivity: Sensitivity
    sha256: str | None = None  # FILE only: the content when it was bound
    # D1: the capability ids whose outside reading (a page, mail, a document, an MCP answer)
    # this value carries; empty for the request's own values (core/flow.py).
    outside: tuple[str, ...] = ()

    @property
    def size_bytes(self) -> int:
        if self.type is ArtifactType.FILE:
            path = Path(self.value)
            return path.stat().st_size if path.is_file() else 0
        return len(json.dumps(self.value, ensure_ascii=False, default=str).encode("utf-8"))


class Workspace:
    """The artifacts of one task, and its checkpoint on disk."""

    def __init__(self, task_id: str, root: Path, *, key: Any = None) -> None:
        self.task_id = task_id
        self.root = root
        self._key = key
        self.artifacts: dict[str, Artifact] = {}
        self.completed: list[str] = []  # step ids, in completion order
        self.inputs: dict[str, Any] = {}
        self.metadata: dict[str, Any] = {}
        self.step_states: dict[str, str] = {}

    # ------------------------------------------------------------------ binding
    def bind(
        self,
        name: str,
        value: Any,
        *,
        artifact_type: ArtifactType,
        produced_by: str,
        step_id: str | None,
        sensitivity: Sensitivity,
        outside: tuple[str, ...] = (),
    ) -> Artifact:
        if name in self.artifacts:
            raise WorkspaceError([f"artifact ${name} is already bound; artifacts are immutable"])
        problem = _type_problem(name, artifact_type, value)
        if problem:
            raise WorkspaceError([problem])
        digest = _sha256(Path(value)) if artifact_type is ArtifactType.FILE else None
        artifact = Artifact(
            name=name,
            type=artifact_type,
            value=str(value) if artifact_type is ArtifactType.FILE else value,
            produced_by=produced_by,
            step_id=step_id,
            sensitivity=Sensitivity(sensitivity),
            sha256=digest,
            outside=tuple(outside),
        )
        self.artifacts[name] = artifact
        return artifact

    def resolve(self, params: Mapping[str, Any], input_schema: Mapping[str, Any]) -> dict[str, Any]:
        """Replace every ``$name`` with its artifact's value, checking types.

        Raises WorkspaceError listing every unresolved or mistyped reference.
        """
        properties: Mapping[str, Any] = input_schema.get("properties", {})
        problems: list[str] = []

        def substitute(value: Any, parameter: str, expected: str | None) -> Any:
            if isinstance(value, str) and (match := _REFERENCE.fullmatch(value)):
                artifact = self.artifacts.get(match.group(1))
                if artifact is None:
                    problems.append(f"{parameter}: ${match.group(1)} is not bound")
                    return value
                if expected is not None and not accepts(expected, artifact.type):
                    problems.append(
                        f"{parameter}: ${artifact.name} is {artifact.type}, "
                        f"but the parameter expects {expected}"
                    )
                return artifact.value
            if isinstance(value, Mapping):
                return {key: substitute(item, parameter, None) for key, item in value.items()}
            if isinstance(value, list | tuple):
                return [substitute(item, parameter, None) for item in value]
            return value

        resolved = {
            name: substitute(value, name, properties.get(name, {}).get("type"))
            for name, value in params.items()
        }
        if problems:
            raise WorkspaceError(problems)
        return resolved

    def sensitivity_of(self, names: Iterable[str]) -> Sensitivity:
        return raise_sensitivity(*(self.artifacts[name].sensitivity for name in names))

    # ------------------------------------------------------------------ checkpoints
    def checkpoint(self) -> Path:
        """Write the workspace atomically: a crash mid-write leaves the old checkpoint."""
        declared = _declared_sensitivity(self.metadata)
        protected_state = declared is not Sensitivity.NORMAL or any(
            artifact.sensitivity is not Sensitivity.NORMAL for artifact in self.artifacts.values()
        )
        if protected_state and self._key is None:
            raise WorkspaceError(
                ["sensitive task state needs the protected checkpoint key; nothing was written"]
            )
        self.root.mkdir(parents=True, exist_ok=True)
        spill_dir = self.root / "artifacts"
        artifacts = []
        for artifact in self.artifacts.values():
            record = asdict(artifact)
            record["type"] = str(artifact.type)
            record["sensitivity"] = str(artifact.sensitivity)
            record["outside"] = list(artifact.outside)
            if artifact.type in {ArtifactType.TEXT, ArtifactType.JSON}:
                encoded = json.dumps(artifact.value, ensure_ascii=False)
                if len(encoded.encode("utf-8")) > SPILL_BYTES:
                    spill_dir.mkdir(exist_ok=True)
                    spill = spill_dir / f"{artifact.name}.json"
                    _write_state(
                        spill,
                        encoded,
                        key=self._key if protected_state else None,
                        aad=f"task:{self.task_id}:artifact:{spill.name}".encode(),
                    )
                    record["value"] = None
                    record["spilled"] = spill.name
            artifacts.append(record)

        document = {
            "version": CHECKPOINT_VERSION,
            "task_id": self.task_id,
            "inputs": self.inputs,
            "completed": self.completed,
            "metadata": self.metadata,
            "step_states": self.step_states,
            "artifacts": artifacts,
        }
        path = self.root / CHECKPOINT_FILE
        _write_state(
            path,
            json.dumps(document, ensure_ascii=False, indent=1, default=str),
            key=self._key if protected_state else None,
            aad=b"checkpoint",
        )
        return path

    @classmethod
    def load(cls, root: Path, *, key: Any = None) -> "Workspace":
        """Read a checkpoint. File artifacts are re-verified by the caller (``stale``)."""
        path = root / CHECKPOINT_FILE
        protected_on_disk = _state_is_protected(path)
        document = json.loads(_read_state(path, key=key, aad=b"checkpoint"))
        if document.get("version") != CHECKPOINT_VERSION:
            raise WorkspaceError([f"checkpoint {path} has an unsupported version"])
        workspace = cls(document["task_id"], root, key=key)
        workspace.inputs = document["inputs"]
        workspace.completed = list(document["completed"])
        workspace.metadata = dict(document.get("metadata") or {})
        declared = _declared_sensitivity(workspace.metadata)
        workspace.step_states = dict(document.get("step_states") or {})
        unknown = sorted(set(workspace.step_states.values()) - STEP_STATES)
        if unknown:
            raise WorkspaceError([f"checkpoint has unknown step state(s): {', '.join(unknown)}"])
        for record in document["artifacts"]:
            value = record["value"]
            if record.get("spilled"):
                spill_name = record["spilled"]
                if not isinstance(spill_name, str) or Path(spill_name).name != spill_name:
                    raise WorkspaceError(["checkpoint artifact has an unsafe spill name"])
                spill = root / "artifacts" / spill_name
                if protected_on_disk and not _state_is_protected(spill):
                    raise WorkspaceError(["a protected checkpoint has an unprotected spill"])
                value = json.loads(
                    _read_state(
                        spill,
                        key=key,
                        aad=f"task:{workspace.task_id}:artifact:{spill.name}".encode(),
                    )
                )
            workspace.artifacts[record["name"]] = Artifact(
                name=record["name"],
                type=ArtifactType(record["type"]),
                value=value,
                produced_by=record["produced_by"],
                step_id=record["step_id"],
                sensitivity=Sensitivity(record["sensitivity"]),
                sha256=record.get("sha256"),
                outside=_outside_of(record),
            )
        sensitive = declared is not Sensitivity.NORMAL or any(
            artifact.sensitivity is not Sensitivity.NORMAL
            for artifact in workspace.artifacts.values()
        )
        if sensitive and not protected_on_disk:
            raise WorkspaceError(
                ["a plaintext checkpoint contains sensitive state; start a protected task instead"]
            )
        return workspace

    def stale(self) -> list[str]:
        """File artifacts that vanished or changed since they were bound."""
        changed = []
        for artifact in self.artifacts.values():
            if artifact.type is not ArtifactType.FILE:
                continue
            path = Path(artifact.value)
            if not path.is_file() or _sha256(path) != artifact.sha256:
                changed.append(artifact.name)
        return changed

    def discard_step(self, step_id: str) -> None:
        """Forget a step's outputs so it can run again."""
        for name in [n for n, a in self.artifacts.items() if a.step_id == step_id]:
            del self.artifacts[name]
        if step_id in self.completed:
            self.completed.remove(step_id)


# ---------------------------------------------------------------------- delivery
@dataclass(frozen=True, slots=True)
class Delivery:
    """A file handed to the person, recorded in the undo journal before it was written."""

    source: Path
    destination: Path
    sha256: str
    undo_id: int  # the journal row: `vesper undo` takes the copy back
    created: bool = True  # always a new file: delivery never overwrites


def deliver(
    source: Path,
    destination_dir: Path,
    name: str | None = None,
    *,
    journal: Any,
    trace_id: str,
) -> Delivery:
    """Copy a file artifact into a folder the person chose, never overwriting.

    ``destination_dir`` must be an existing absolute folder: a missing one is a question
    for the person, never created here. If the name is taken, ``report.docx`` becomes
    ``report (1).docx``, ``report (2).docx`` and so on. Every copy goes through the undo
    journal (``journal.create_file``), which records it before writing and creates the
    file exclusively, so ``vesper undo`` can take it back and a file appearing between
    the check and the write is still not overwritten.
    """
    from vesper.safety.undo import UndoError

    source = Path(source)
    destination_dir = Path(destination_dir)
    if not destination_dir.is_absolute():
        raise WorkspaceError([f"destination must be a full path, not {str(destination_dir)!r}"])
    if not destination_dir.is_dir():
        raise WorkspaceError([f"destination folder does not exist: {destination_dir}"])
    if not source.is_file():
        raise WorkspaceError([f"nothing to deliver: {source} is not a file"])

    base = Path(name or source.name)
    if base.name != str(base):
        raise WorkspaceError([f"delivery name must be a plain file name, not {name!r}"])

    def copy(target: Any) -> None:
        with source.open("rb") as origin:
            while chunk := origin.read(_HASH_CHUNK):
                target.write(chunk)

    for number in range(10_000):
        candidate = destination_dir / (
            base.name if number == 0 else f"{base.stem} ({number}){base.suffix}"
        )
        if candidate.exists():
            continue
        try:
            entry = journal.create_file(trace_id, candidate, copy)
        except UndoError:
            continue  # taken between the check and the write: try the next name
        return Delivery(
            source=source, destination=candidate, sha256=entry.after_sha256, undo_id=entry.id
        )
    raise WorkspaceError([f"could not find a free name for {base.name} in {destination_dir}"])


# ---------------------------------------------------------------------- helpers
def _type_problem(name: str, artifact_type: ArtifactType, value: Any) -> str | None:
    checks = {
        ArtifactType.FILE: lambda v: isinstance(v, str | Path) and Path(v).is_file(),
        ArtifactType.TEXT: lambda v: isinstance(v, str),
        ArtifactType.NUMBER: lambda v: isinstance(v, int | float) and not isinstance(v, bool),
        ArtifactType.BOOLEAN: lambda v: isinstance(v, bool),
        ArtifactType.JSON: lambda v: isinstance(v, list | dict),
    }
    if checks[artifact_type](value):
        return None
    if artifact_type is ArtifactType.FILE:
        return f"artifact ${name} should be a file on disk, got {value!r}"
    return f"artifact ${name} should be {artifact_type}, got {type(value).__name__}"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_HASH_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _declared_sensitivity(metadata: Mapping[str, Any]) -> Sensitivity:
    """The task-level label persisted in resume metadata, fail-closed when malformed."""
    raw = metadata.get("sensitivity", Sensitivity.NORMAL)
    try:
        return Sensitivity(raw)
    except (TypeError, ValueError):
        raise WorkspaceError([f"checkpoint declares an unknown sensitivity: {raw!r}"]) from None


def _state_is_protected(path: Path) -> bool:
    from vesper.safety.protected import sealed

    return sealed(path.read_bytes())


def _write_state(path: Path, text: str, *, key: Any, aad: bytes) -> None:
    from vesper.safety.protected import seal

    value = text.encode("utf-8")
    if key is not None:
        value = seal(value, key, aad=aad)
    temporary = path.with_name(f".{path.name}.tmp")
    with temporary.open("wb") as handle:
        handle.write(value)
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def _read_state(path: Path, *, key: Any, aad: bytes) -> str:
    from vesper.safety.protected import ProtectionError, open_sealed, sealed

    value = path.read_bytes()
    if sealed(value):
        if key is None:
            raise WorkspaceError(["protected task state needs the protected checkpoint key"])
        try:
            value = open_sealed(value, key, aad=aad)
        except ProtectionError as error:
            raise WorkspaceError([str(error)]) from None
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError:
        raise WorkspaceError([f"checkpoint {path} is not valid protected or UTF-8 state"]) from None


def _outside_of(record: Mapping[str, Any]) -> tuple[str, ...]:
    """A checkpointed artifact's label (D1); a step result saved before labels existed is taken
    as read from outside, since nothing says it was not."""
    from vesper.core.flow import UNKNOWN

    if "outside" in record:
        return tuple(str(source) for source in record["outside"] or ())
    return () if record.get("produced_by") == "input" else (UNKNOWN,)
