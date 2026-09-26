"""``fs.make_folder`` and ``fs.write_text`` — make a new folder, or a new text file, where asked.

Added on the owner's written decision of 2026-09-25 (``documents/capability-expansion.md``):
"create a folder wherever I ask" and "write some text somewhere I ask" are requests a person
types, so they are capabilities, not only handler building blocks.

Both are tier 1 of the automation ladder (``pathlib`` and the undo journal, no application)
and both make **new things only**:

- a folder that already exists is a refusal, and so is a missing parent folder: vesper does
  not build a tree from a mistyped path, it says which folder is missing;
- a file that already exists is a refusal: creating never overwrites, and changing an
  existing file is a different capability with a different gate.

Plan, then apply exactly that plan: the gate shows the folder or the file (with its size)
before anything happens, and ``vesper undo`` removes it again (a created file only if the
person has not edited it since).
"""

from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import FileAction, FilePlan, PlanError

TEXT_ENCODING = "utf-8"  # no byte-order mark: every editor reads it


def plan_make_folder(path: str) -> FilePlan:
    """The one folder that makes ``path`` exist; refused if it is there or its parent is not."""
    plan = FilePlan()
    plan.make_folder(Path(path))
    return plan


def plan_write_text(path: str, content: str) -> FilePlan:
    """The one new file holding ``content``; refused if it is there or its folder is not."""
    if not isinstance(content, str):
        raise PlanError("the text to write must be text")
    if not content.strip():
        raise PlanError("there is no text to write; vesper does not create an empty file by guess")
    plan = FilePlan()
    plan.create_file(Path(path), content.encode(TEXT_ENCODING))
    return plan


# fs.write_files (Phase 3): several NEW text files in one existing folder, for a composite's
# last step (project.scaffold_docs). Documents only, by name and extension; a file that is
# already there is left alone and said so, never overwritten; nothing outside the folder.
DOC_SUFFIXES = frozenset({".md", ".txt", ".rst"})
MAX_FILES = 10


def plan_write_files(folder: str, files: Any) -> FilePlan:
    """One new file per name in ``files`` (name -> text) inside ``folder``; existing ones kept."""
    if not isinstance(files, dict) or not files:
        raise PlanError("there are no files to write")
    if len(files) > MAX_FILES:
        raise PlanError(f"{len(files)} files at once; vesper writes at most {MAX_FILES} this way")
    base = Path(folder)
    plan = FilePlan()
    for name, text in files.items():
        leaf = Path(str(name))
        if leaf.name != str(name) or str(name) in {".", ".."}:
            raise PlanError(f"{name!r} is not a plain file name; files go only inside {base}")
        if leaf.suffix.lower() not in DOC_SUFFIXES:
            raise PlanError(f"{name} is not a document ({', '.join(sorted(DOC_SUFFIXES))})")
        if not isinstance(text, str) or not text.strip():
            raise PlanError(f"there is no text for {name}")
        target = base / leaf.name
        if target.exists():
            plan.left_alone.append(
                {"target": str(target), "reason": "already there; kept as it is"}
            )
            continue
        plan.create_file(target, text.encode(TEXT_ENCODING))
    if not plan.changes:
        raise PlanError(f"every file is already in {base}; vesper never overwrites them")
    return plan


def _written_many(plan: FilePlan, applied: list, skipped: list) -> dict[str, Any]:
    return {
        "created": sum(1 for a in applied if a.change.operation == "create"),
        "paths": [str(a.change.target) for a in applied if a.change.operation == "create"],
        "left_alone": list(plan.left_alone),  # always present: a composite binds it
    }


def _made_folders(plan: FilePlan, applied: list, skipped: list) -> dict[str, Any]:
    return {"folders_created": sum(1 for a in applied if a.change.operation == "mkdir")}


def _written_files(plan: FilePlan, applied: list, skipped: list) -> dict[str, Any]:
    return {"created": sum(1 for a in applied if a.change.operation == "create")}


make_folder = FileAction(plan_make_folder, _made_folders)
write_text = FileAction(plan_write_text, _written_files)
write_files = FileAction(plan_write_files, _written_many)
