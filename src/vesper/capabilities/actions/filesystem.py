"""File operations for ACTION handlers: make a folder, move, rename, send to the Recycle Bin.

These began as the operations ``fs.organise`` needs (the owner's scope for Phase 2 step 4)
and remain handler building blocks. Capabilities beyond the starter twelve are built on
them only under the owner's written decision of 2026-09-25
(``documents/capability-expansion.md``): ``fs.make_folder`` and ``fs.write_text`` use
``make_folder`` and ``create_file``.

Two phases, so what the person confirms is what runs:

``FilePlan`` — read-only. Each operation is validated against the disk *and* against
the changes planned before it: a folder planned earlier counts as existing, a file
planned to move away counts as gone, and a name already claimed by the plan counts as
taken. Nothing is overwritten, ever; a clash is refused while planning, when refusing
costs nothing.

``apply`` — performs the plan, in order, through the undo journal, which re-checks each
change against the disk as it is at that moment. A change that no longer fits (a file
deleted since planning, a name taken since) is skipped with its reason, and the rest
continue: every applied change is journalled and ``vesper undo`` reverses them all.

Refused outright, whatever the request: a drive root, Windows, Program Files,
ProgramData, the person's home folder itself, and vesper's own folder.

Tier 1 of the automation ladder: pathlib and the journal. No application is driven.
"""

import hashlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any, Literal

from vesper.core import paths
from vesper.safety.undo import UndoError

Operation = Literal["mkdir", "move", "trash", "create", "open", "edit"]

# A file vesper writes from typed text is never one Windows runs or a shell loads by itself.
# The text is the person's own, and the gate shows the file, but "write a batch file" is
# exactly the request a pasted instruction or a slip turns into a running program.
EXECUTABLE_SUFFIXES = frozenset({
    ".exe", ".com", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".wsf", ".scr", ".msi",
    ".lnk", ".reg", ".dll", ".jar", ".hta", ".cpl",
})  # fmt: skip
MAX_TEXT_BYTES = 200_000  # a note, not a data dump
MAX_EDIT_BYTES = 10_000_000  # the largest file an edit will rewrite (read whole, written whole)

_PROTECTED_TOP = frozenset(
    {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin"}
)


class PreconditionError(Exception):
    """A requested change cannot be planned safely. Nothing was planned or changed.

    The executor recognises refusals by this class name and reports them as a
    precondition the person can act on, not as a crash.
    """


PlanError = PreconditionError  # the name this module uses


@dataclass(frozen=True, slots=True)
class Change:
    operation: Operation
    target: Path  # mkdir: the new folder; move: the destination; trash: what goes
    source: Path | None = None  # move only
    content: bytes | None = None  # create only: exactly what is written, never overwriting
    size: int | None = None  # create only: the byte count, when the content itself is not held
    via: str | None = None  # open only: the application named (Excel, Word...), else the default
    note: str | None = None  # edit only: what changes inside the file, in words
    before_sha256: str | None = None  # edit only: the file as planned; a different file is refused
    # move and trash (W02): what was there when planned, (kind, size, modified ns); a file since
    # saved over or replaced is not the one the person said yes to. A folder: its kind only.
    seen: tuple[str, int, int] | None = None

    def describe(self) -> str:
        if self.operation == "mkdir":
            return f"make folder {self.target}"
        if self.operation == "trash":
            return f"send to the Recycle Bin {self.target}"
        if self.operation == "create":
            size = self.size if self.size is not None else len(self.content or b"")
            return f"create file {self.target} ({size} bytes)"
        if self.operation == "edit":
            return f"change {self.target}: {self.note or 'rewrite the file'}"
        if self.operation == "open":
            if str(self.target).lower().startswith("shell:appsfolder\\"):  # an app Start lists
                return f"start {self.via or 'the app'}"
            if self.target.suffix.lower() == ".exe":  # an application on its own
                return f"start {self.via or self.target.stem} ({self.target})"
            return f"open {self.target} with {self.via or 'its default program'}"
        source = self.source if self.source is not None else Path("?")
        if source.parent == self.target.parent:
            return f"rename {source} -> {self.target.name}"
        return f"move {source} -> {self.target}"

    def as_dict(self) -> dict[str, str | int | None]:
        entry: dict[str, str | int | None] = {
            "operation": self.operation,
            "target": str(self.target),
            "source": str(self.source) if self.source is not None else None,
        }
        if self.operation == "open":
            entry["via"] = self.via
        if self.operation in {"create", "edit"} and self.content is not None:
            # What the verifier re-derives from the disk: the size and the hash written.
            entry["bytes"] = len(self.content)
            entry["sha256"] = hashlib.sha256(self.content).hexdigest()
        if self.operation == "edit":
            entry["note"] = self.note
            entry["before_sha256"] = self.before_sha256
        return entry


@dataclass(slots=True)
class FilePlan:
    """An ordered list of changes, validated against the disk and against itself."""

    changes: list[Change] = field(default_factory=list)
    _created: set[Path] = field(default_factory=set)  # folders the plan makes
    _claimed: set[Path] = field(default_factory=set)  # paths the plan puts something at
    _vacated: set[Path] = field(default_factory=set)  # paths the plan takes something from
    _resolved: dict[Path, Path] = field(default_factory=dict)  # folder -> resolved folder
    # What the plan deliberately does not do, and why (fs.write_files: a file already there is
    # left alone, never overwritten). Shown with the result; nothing here is a change.
    left_alone: list[dict[str, str]] = field(default_factory=list)

    def as_trace_detail(self) -> dict[str, Any]:
        """For the request's ``plan_json``: the exact changes planned (paths, sizes, hashes;
        never file content), so a dry run is explained by what it would have done."""
        return {
            "changes": [change.as_dict() for change in self.changes],
            "left_alone": list(self.left_alone),
        }

    # ------------------------------------------------------------- operations
    def make_folder(self, path: Path) -> Change:
        path = _checked(path, self._resolved)
        if not self.is_dir(path.parent):
            raise PlanError(
                f"folder {path.parent} does not exist; vesper does not create it silently"
            )
        if self.exists(path):
            raise PlanError(f"{path} already exists")
        return self._add(Change("mkdir", path), created=path)

    def create_file(self, path: Path, content: bytes) -> Change:
        """A NEW file holding ``content``. Never overwrites; its folder must already exist."""
        path = _checked(path, self._resolved)
        if path.suffix.lower() in EXECUTABLE_SUFFIXES:
            raise PlanError(
                f"{path.name} would be a program or script Windows can run ({path.suffix}); "
                "vesper writes text and notes, not things that run"
            )
        if any(part.lower() == "startup" for part in path.parts):
            raise PlanError(f"{path} is in a Startup folder, where files run at every sign-in")
        if len(content) > MAX_TEXT_BYTES:
            raise PlanError(
                f"the text is {len(content):,} bytes; vesper writes notes up to "
                f"{MAX_TEXT_BYTES:,} bytes, not data dumps"
            )
        if not self.is_dir(path.parent):
            raise PlanError(
                f"folder {path.parent} does not exist; vesper does not create it silently"
            )
        if self.exists(path):
            raise PlanError(f"{path} already exists; creating a file never overwrites")
        return self._add(Change("create", path, content=content))

    def edit_file(self, path: Path, content: bytes, *, note: str) -> Change:
        """Replace an existing file's bytes with ``content``: this exact file, this exact edit.

        The plan records the hash of the file as it is now, and applying refuses if the file
        is a different one by then (the person saved something in Excel between the "yes" and
        the write). The write goes through the journal's ``overwrite``: a backup copy first,
        an atomic replace, and an undo that refuses to overwrite the person's later work.
        """
        path = _checked(path, self._resolved)
        if not path.is_file():
            raise PlanError(f"{path} is not a file; there is nothing to edit")
        if any(change.operation == "edit" and change.target == path for change in self.changes):
            raise PlanError(f"{path.name} is already being edited in this plan")
        if path.stat().st_size > MAX_EDIT_BYTES or len(content) > MAX_EDIT_BYTES:
            raise PlanError(
                f"{path.name} is over {MAX_EDIT_BYTES:,} bytes; vesper edits files it can hold "
                "whole, not large ones"
            )
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        return self._add(
            Change("edit", path, content=content, note=note, before_sha256=before), claim=False
        )

    def move(self, source: Path, destination: Path) -> Change:
        source = _checked(source, self._resolved)
        destination = _checked(destination, self._resolved)
        if not self.exists(source):
            raise PlanError(f"nothing to move: {source} does not exist")
        if destination == source:
            raise PlanError(f"{source} is already there")
        if destination.is_relative_to(source):
            raise PlanError(f"cannot move {source} into itself")
        if not self.is_dir(destination.parent):
            raise PlanError(
                f"folder {destination.parent} does not exist; vesper does not create it silently"
            )
        if self.exists(destination):
            raise PlanError(f"{destination} already exists; a move never overwrites")
        return self._add(
            Change("move", destination, source, seen=self._seen(source)), vacated=source
        )

    def rename(self, path: Path, new_name: str) -> Change:
        if not new_name or new_name in {".", ".."} or Path(new_name).name != new_name:
            raise PlanError(f"a new name must be a plain file name, not {new_name!r}")
        return self.move(path, Path(path).with_name(new_name))

    def trash(self, path: Path) -> Change:
        path = _checked(path, self._resolved)
        if not self.exists(path):
            raise PlanError(f"nothing to delete: {path} does not exist")
        return self._add(Change("trash", path, seen=self._seen(path)), vacated=path, claim=False)

    def _seen(self, path: Path) -> tuple[str, int, int] | None:
        """What is on the disk at ``path`` now, unless the plan itself puts it there first."""
        if path in self._claimed or path in self._created:
            return None
        return seen_now(path)

    # ------------------------------------------------------------- the plan's view of the disk
    def exists(self, path: Path) -> bool:
        if path in self._claimed or path in self._created:
            return True
        # The path, or a folder above it, planned to go away. A set lookup per ancestor:
        # scanning every vacated path made planning quadratic (11 s for 300 files).
        if path in self._vacated or any(parent in self._vacated for parent in path.parents):
            return False
        return path.exists()

    def is_dir(self, path: Path) -> bool:
        if path in self._created:
            return True
        return self.exists(path) and path.is_dir()

    def _add(
        self,
        change: Change,
        *,
        created: Path | None = None,
        vacated: Path | None = None,
        claim: bool = True,
    ) -> Change:
        self.changes.append(change)
        if created is not None:
            self._created.add(created)
        if vacated is not None:
            self._vacated.add(vacated)
            self._claimed.discard(vacated)
        if claim and change.operation in {"move", "create"}:
            self._claimed.add(change.target)
        return change


def seen_now(path: Path) -> tuple[str, int, int] | None:
    """(kind, size, modified ns) of a file; a folder's kind only, because its own times move
    whenever something is moved out of it, the plan's own earlier changes included."""
    try:
        if path.is_file():
            stat = path.stat()
            return ("file", stat.st_size, stat.st_mtime_ns)
        if path.is_dir():
            return ("folder", 0, 0)
    except OSError:
        return None
    return None


def _as_planned(change: Change, path: Path, doing: str) -> None:
    """Refuse to act on a confirmed target that changed since the plan (W02)."""
    if change.seen is not None and seen_now(path) != change.seen:
        raise UndoError(
            f"{path.name} was changed since it was planned (saved over or replaced?); "
            f"it was not {doing}"
        )


@dataclass(frozen=True, slots=True)
class Applied:
    change: Change
    undo_id: int


@dataclass(frozen=True, slots=True)
class Skipped:
    change: Change
    reason: str


def apply(plan: FilePlan, *, journal: Any, trace_id: str) -> tuple[list[Applied], list[Skipped]]:
    """Make exactly the planned changes, in order, each through the undo journal."""
    applied: list[Applied] = []
    skipped: list[Skipped] = []
    for change in plan.changes:
        try:
            if change.operation == "mkdir":
                entry = journal.make_dir(trace_id, change.target)
            elif change.operation == "create":
                if change.content is None:
                    raise UndoError(f"a planned file {change.target} has no content")
                content = change.content
                entry = journal.create_file(
                    trace_id, change.target, lambda handle, data=content: handle.write(data)
                )
            elif change.operation == "edit":
                if change.content is None or change.before_sha256 is None:
                    raise UndoError(f"a planned edit of {change.target} is incomplete")
                edited = change.content
                if not change.target.is_file():
                    raise UndoError(f"{change.target} is gone since it was planned")
                if hashlib.sha256(change.target.read_bytes()).hexdigest() != change.before_sha256:
                    raise UndoError(
                        f"{change.target.name} was changed since it was planned "
                        "(saved elsewhere?); nothing was overwritten"
                    )
                entry = journal.overwrite(
                    trace_id, change.target, lambda handle, data=edited: handle.write(data)
                )
            elif change.operation == "move":
                if change.source is None:
                    raise UndoError(f"a planned move to {change.target} has no source")
                _as_planned(change, change.source, "moved")
                entry = journal.move(trace_id, change.source, change.target)
            else:
                _as_planned(change, change.target, "sent to the Recycle Bin")
                entry = journal.trash(trace_id, change.target)
        except (UndoError, OSError) as error:
            skipped.append(Skipped(change, str(error)))
            continue
        applied.append(Applied(change, entry.id))
    return applied, skipped


def result_of(
    plan: FilePlan, applied: Sequence[Applied], skipped: Sequence[Skipped], journal: Any
) -> dict[str, Any]:
    """The output every file ACTION returns, which its checks re-derive from the disk."""
    return {
        "planned": len(plan.changes),
        "applied": [{**a.change.as_dict(), "undo_id": a.undo_id} for a in applied],
        "skipped": [{**s.change.as_dict(), "reason": s.reason} for s in skipped],
        "journal": str(journal.directory),
    }


class FileAction:
    """An ACTION handler built from a planning function. Calling it plans."""

    def __init__(
        self, planner: Callable[..., FilePlan], summary: Callable[..., dict] | None = None
    ):
        self.planner = planner
        self.summary = summary

    def __call__(self, **params: Any) -> FilePlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> FilePlan:
        return self.planner(**params)

    def apply(self, plan: FilePlan, *, journal: Any, trace_id: str) -> Mapping[str, Any]:
        applied, skipped = apply(plan, journal=journal, trace_id=trace_id)
        result = result_of(plan, applied, skipped, journal)
        if self.summary is not None:
            result |= self.summary(plan=plan, applied=applied, skipped=skipped)
        return result


# ---------------------------------------------------------------- guards
def _checked(path: Path, resolved_dirs: dict[Path, Path]) -> Path:
    """``path`` if vesper may change it; PlanError naming why not otherwise.

    The folder a path sits in is resolved (so a junction into a system folder is seen for
    what it is) once per plan; the name is appended unresolved, because moving a link
    moves the link. Resolving every path in full made planning 300 files take 2 s.
    """
    path = Path(path)
    if not path.is_absolute():
        raise PlanError(f"{path} is not a full path; vesper never guesses where a file is")
    if path == Path(path.anchor):
        raise PlanError(f"{path} is a drive root; vesper never reorganises a whole drive")
    parent = resolved_dirs.get(path.parent)
    if parent is None:
        parent = resolved_dirs[path.parent] = path.parent.resolve()
    resolved = parent / path.name
    if resolved == Path(resolved.anchor):
        raise PlanError(f"{path} is a drive root; vesper never reorganises a whole drive")
    top = resolved.relative_to(resolved.anchor).parts[0].lower()
    if top in _PROTECTED_TOP:
        raise PlanError(f"{path} is inside a system folder; vesper does not touch it")
    person_home, vesper_home = _homes()
    if resolved == person_home:
        raise PlanError(f"{path} is your home folder itself; choose a folder inside it")
    if vesper_home is not None and (
        resolved == vesper_home or resolved.is_relative_to(vesper_home)
    ):
        raise PlanError(f"{path} is inside vesper's own folder; vesper does not reorganise itself")
    return path


@cache
def _homes() -> tuple[Path, Path | None]:
    """The person's home folder and vesper's own, resolved once per process."""
    try:
        vesper_home: Path | None = paths.home().resolve()
    except paths.VesperHomeError:
        vesper_home = None
    return Path.home().resolve(), vesper_home
