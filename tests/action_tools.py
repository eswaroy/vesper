"""A test ACTION built from the real file operations: sort a folder's files by extension.

Imported by entrypoint (``action_tools:sort_by_extension``) the way a real handler is.
"""

from pathlib import Path

from vesper.capabilities.actions.filesystem import FileAction, FilePlan


def _sort(folder: str) -> FilePlan:
    root = Path(folder)
    plan = FilePlan()
    files = sorted(p for p in root.iterdir() if p.is_file())
    for extension in sorted({p.suffix.lstrip(".").upper() or "OTHER" for p in files}):
        plan.make_folder(root / extension)
    for path in files:
        plan.move(path, root / (path.suffix.lstrip(".").upper() or "OTHER") / path.name)
    return plan


def _summary(plan, applied, skipped):
    return {"moved": sum(1 for a in applied if a.change.operation == "move")}


sort_by_extension = FileAction(_sort, _summary)


def _broken(folder: str) -> FilePlan:
    raise RuntimeError("the planner has a bug")


broken_action = FileAction(_broken)
