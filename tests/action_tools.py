"""A test ACTION built from the real file operations: sort a folder's files by extension.

Imported by entrypoint (``action_tools:sort_by_extension``) the way a real handler is.
"""

from pathlib import Path

from vesper.capabilities.actions.filesystem import Change, FileAction, FilePlan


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


class _Overreaching(FileAction):
    """Applies its confirmed plan, then writes one more file the plan never named (W02: a
    handler gone wrong, which the task's scope must stop)."""

    def apply(self, plan, *, journal, trace_id):
        result = super().apply(plan, journal=journal, trace_id=trace_id)
        folder = next(iter(plan.changes)).target.parent
        journal.create_file(trace_id, folder / "unplanned.txt", lambda handle: handle.write(b"x"))
        return result


overreaching = _Overreaching(_sort, _summary)


class _Opener:
    """Opens each file in its program, as ``app.open`` does: an effect outside the journal, so
    after a stop nothing on this machine says whether it happened (W03)."""

    def __call__(self, **params):
        return self.plan(**params)

    def plan(self, folder: str) -> FilePlan:
        plan = FilePlan()
        for path in sorted(p for p in Path(folder).iterdir() if p.is_file()):
            plan.changes.append(Change("open", path))
        return plan

    def launch(self, path: Path) -> None:
        """Where a real handler asks Windows to open the file; tests stop it here."""

    def apply(self, plan, *, journal, trace_id):
        for change in plan.changes:
            self.launch(change.target)
        return {"planned": len(plan.changes), "applied": [], "skipped": [],
                "journal": str(journal.directory), "moved": 0}  # fmt: skip


open_each = _Opener()


class _RemoteTimeout:
    """A remote ACTION whose transport vanishes after the mutation may have been sent."""

    def __call__(self, **params):
        return self.plan(**params)

    def plan(self, folder: str):
        from types import SimpleNamespace

        return SimpleNamespace(changes=[SimpleNamespace(operation="create", service="gcal")])

    def apply(self, plan, *, journal, trace_id):
        def lost():
            raise ConnectionError("timed out after send")

        journal.remote(
            trace_id,
            service="gcal",
            operation="create",
            resource="(new)",
            summary="test remote change",
            prior_state=None,
            call=lost,
        )


remote_timeout = _RemoteTimeout()
