"""``data.split`` and ``data.convert``: new dataset files beside the one the owner names
(2026-10-17, feature 8 of the engineer features; documents/engineer-features.md section 8).

Two phases, as every ACTION:

- **Plan (read-only)**: the file is read once (``capabilities/tools/datasets.read_rows``), its
  rows counted and its hash kept; the new files' names are computed beside it and must not exist.
  The gate shows each new file and how many rows it gets.
- **Apply**: the file must hash as it did when planned (else nothing is written: it changed
  since), and each new file is written through the undo journal's ``create_file``, so ``vesper
  undo`` takes them back in one step. The source is never touched.

**A split is decided by each row's content hash** (blake2b over the row with its keys sorted,
salted with ``SALT``): the same file splits the same way on any machine and in any row order, and
**an exact duplicate always lands in the same part**, so a test row is never also a training row
(``documents/bootstrap-analysis.md``'s rule for vesper's own splits).
"""

import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import PlanError, _checked
from vesper.safety.undo import UndoError

SALT = b"vesper-split-1"
MAX_ACTION_BYTES = 500 * 1024**2
PARTS = {2: ("train", "test"), 3: ("train", "validation", "test")}


def _tools() -> Any:
    from vesper.capabilities.tools import datasets

    return datasets


def _source(path: str) -> tuple[Path, str]:
    datasets = _tools()
    from vesper.capabilities.errors import PreconditionError

    try:
        where, fmt = datasets._checked(path)  # noqa: SLF001 - one reader's checks for both
    except PreconditionError as error:
        raise PlanError(str(error)) from None
    if where.stat().st_size > MAX_ACTION_BYTES:
        raise PlanError(f"{where.name} is over 500 MB; vesper writes copies of at most that")
    _checked(where.parent / "x", {})  # the folder may be changed (never a system folder)
    return where, fmt


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def ratios(text: str) -> tuple[float, ...]:
    """ "90/10" -> (0.9, 0.1); "80/10/10" -> (0.8, 0.1, 0.1). Percentages that add to 100."""
    parts = [p for p in text.replace("-", "/").replace(":", "/").split("/") if p.strip()]
    try:
        values = [float(p.strip().rstrip("%")) for p in parts]
    except ValueError:
        raise PlanError(f"{text!r} is not a split like 90/10 or 80/10/10") from None
    if len(values) not in PARTS or any(v <= 0 for v in values) or abs(sum(values) - 100) > 0.5:
        raise PlanError(f"{text!r}: two or three parts, each above 0, adding to 100")
    return tuple(v / 100 for v in values)


def part_of(key: bytes, shares: tuple[float, ...]) -> int:
    """Which part a row goes to, by its content hash alone."""
    point = int.from_bytes(hashlib.blake2b(SALT + key, digest_size=8).digest(), "big") / 2**64
    edge = 0.0
    for index, share in enumerate(shares):
        edge += share
        if point < edge:
            return index
    return len(shares) - 1


# ------------------------------------------------------------------ writing rows
def _cell(value: Any) -> str:
    """A value in a CSV cell: text as is, numbers and true/false as JSON writes them, lists and
    objects as JSON text, nothing as an empty cell."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def write_rows(handle: Any, rows: Any, fmt: str, columns: list[str]) -> int:
    """Rows to a binary handle in ``fmt``; how many were written."""
    import csv

    if fmt == "parquet":
        try:
            import pyarrow as pa  # noqa: PLC0415 - optional, only for Parquet
            import pyarrow.parquet as pq  # noqa: PLC0415
        except ImportError:
            raise PlanError(_tools().PARQUET_HINT) from None
        table = pa.Table.from_pylist(list(rows))
        pq.write_table(table, handle)
        return table.num_rows
    text = io.TextIOWrapper(handle, encoding="utf-8", newline="")
    written = 0
    try:
        if fmt in ("csv", "tsv"):
            writer = csv.writer(text, delimiter="\t" if fmt == "tsv" else ",")
            writer.writerow(columns)
            for row in rows:
                writer.writerow([_cell(row.get(c)) for c in columns])
                written += 1
        elif fmt == "jsonl":
            for row in rows:
                text.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                written += 1
        else:
            text.write("[")
            for row in rows:
                text.write(("\n" if not written else ",\n") + json.dumps(
                    row, ensure_ascii=False, default=str))  # fmt: skip
                written += 1
            text.write("\n]\n")
        text.flush()
    finally:
        text.detach()
    return written


def _columns(path: Path, fmt: str) -> tuple[int, list[str], int, dict[str, set[str]]]:
    """(rows, every column in first-seen order, columns holding lists or objects, each column's
    kinds of value: text, number, true/false, list, object; an empty value is none of them)."""
    datasets = _tools()
    reading = datasets.Reading()
    order: dict[str, None] = {}
    nested: set[str] = set()
    kinds: dict[str, set[str]] = {}
    rows = 0
    for row in datasets.read_rows(path, fmt, reading):
        rows += 1
        for name, value in row.items():
            order.setdefault(str(name), None)
            if isinstance(value, (list, dict)):
                nested.add(str(name))
            kind = datasets._kind(value)  # noqa: SLF001 - one reading of a value's kind
            if kind != "empty":
                kinds.setdefault(str(name), set()).add(kind)
    for name in reading.columns:
        order.setdefault(name, None)
    return rows, list(order), len(nested), kinds


# ------------------------------------------------------------------ the plans
@dataclass(frozen=True, slots=True)
class NewFile:
    target: Path
    rows: int
    what: str
    operation: str = "create"

    def describe(self) -> str:
        return (
            f"create {self.target} ({self.rows:,} row{'s' if self.rows != 1 else ''}, {self.what})"
        )

    def as_dict(self) -> dict[str, Any]:
        return {"operation": "create", "target": str(self.target), "rows": self.rows,
                "what": self.what}  # fmt: skip


@dataclass(slots=True)
class DataPlan:
    source: Path
    fmt: str
    sha256: str
    rows: int
    columns: list[str]
    to: str = ""
    shares: tuple[float, ...] = ()
    nested: int = 0
    changes: list[NewFile] = field(default_factory=list)

    def as_trace_detail(self) -> dict[str, Any]:
        return {"changes": [c.as_dict() for c in self.changes], "rows": self.rows,
                "format": self.fmt, "to": self.to, "shares": list(self.shares)}  # fmt: skip


def _free(target: Path) -> None:
    if target.exists():
        raise PlanError(f"{target} already exists; vesper never writes over a file")


class SplitAction:
    """data.split: calling it plans (read-only); ``apply`` writes the parts."""

    def __call__(self, **params: Any) -> DataPlan:
        return self.plan(**params)

    def plan(self, path: str, ratios: str = "90/10", asked: str = "") -> DataPlan:
        source, fmt = _source(path)
        shares = globals()["ratios"](ratios)
        datasets = _tools()
        counts = [0] * len(shares)
        rows = 0
        columns: dict[str, None] = {}
        reading = datasets.Reading()
        for row in datasets.read_rows(source, fmt, reading):
            rows += 1
            counts[part_of(datasets.row_key(row), shares)] += 1
            for name in row:
                columns.setdefault(str(name), None)
        for name in reading.columns:
            columns.setdefault(name, None)
        names = PARTS[len(shares)]
        empty = [names[i] for i, count in enumerate(counts) if not count]
        if empty:
            raise PlanError(f"the {' and '.join(empty)} part would hold no rows: {rows:,} rows "
                            f"are too few for {ratios}")  # fmt: skip
        plan = DataPlan(source, fmt, _sha256(source), rows, list(columns), shares=shares)
        for name, count, share in zip(names, counts, shares, strict=True):
            target = source.with_name(f"{source.stem}-{name}{source.suffix}")
            _free(target)
            plan.changes.append(NewFile(target, count, f"the {name} part, {share:.0%} asked"))
        return plan

    def apply(self, plan: DataPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        _unchanged(plan)
        datasets = _tools()
        applied = []
        for index, change in enumerate(plan.changes):
            _free(change.target)

            def write(handle: Any, index: int = index) -> None:
                rows = (row for row in datasets.read_rows(plan.source, plan.fmt)
                        if part_of(datasets.row_key(row), plan.shares) == index)  # fmt: skip
                write_rows(handle, rows, plan.fmt, plan.columns)

            entry = _create(journal, trace_id, change.target, write)
            applied.append({"operation": "create", "target": str(change.target),
                            "undo_id": entry.id, "rows": change.rows,
                            "sha256": _sha256(change.target)})  # fmt: skip
        return {"planned": len(plan.changes), "applied": applied, "skipped": [],
                "journal": str(journal.directory), "source": str(plan.source),
                "rows": plan.rows, "shares": list(plan.shares), "salt": SALT.decode(),
                "said": f"Split {plan.source.name} ({plan.rows:,} rows) into "
                        + ", ".join(f"{Path(a['target']).name} ({a['rows']:,})"
                                    for a in applied) + "."}  # fmt: skip


class ConvertAction:
    """data.convert: calling it plans (read-only); ``apply`` writes the converted file."""

    def __call__(self, **params: Any) -> DataPlan:
        return self.plan(**params)

    def plan(self, path: str, to: str = "", asked: str = "") -> DataPlan:
        source, fmt = _source(path)
        datasets = _tools()
        to = to.lower().strip()
        if to not in datasets.EXTENSIONS:
            raise PlanError(f"{to!r} is not a dataset format ({', '.join(datasets.EXTENSIONS)})")
        if to == fmt:
            raise PlanError(f"{source.name} is already {to}")
        rows, columns, nested, kinds = _columns(source, fmt)
        if to == "parquet":  # one type a column: refused here, before the gate, never after
            mixed = [f"{name} ({' and '.join(sorted(found))})" for name, found in kinds.items()
                     if len(found) > 1]  # fmt: skip
            if mixed:
                raise PlanError(
                    f"Parquet holds one type a column, and {', '.join(mixed[:3])} mix them; "
                    "convert to jsonl, which keeps each value as it is"
                )
        target = source.with_name(source.stem + datasets.EXTENSIONS[to])
        _free(target)
        what = f"{fmt} to {to}"
        if nested and to in ("csv", "tsv"):
            what += (
                f"; {nested} column{'s' if nested != 1 else ''} of lists or objects written "
                "as JSON text"
            )
        plan = DataPlan(source, fmt, _sha256(source), rows, columns, to=to, nested=nested)
        plan.changes.append(NewFile(target, rows, what))
        return plan

    def apply(self, plan: DataPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        _unchanged(plan)
        datasets = _tools()
        change = plan.changes[0]
        _free(change.target)

        def write(handle: Any) -> None:
            write_rows(handle, datasets.read_rows(plan.source, plan.fmt), plan.to, plan.columns)

        entry = _create(journal, trace_id, change.target, write)
        return {"planned": 1, "applied": [{"operation": "create", "target": str(change.target),
                                           "undo_id": entry.id, "rows": plan.rows,
                                           "sha256": _sha256(change.target)}],
                "skipped": [], "journal": str(journal.directory), "source": str(plan.source),
                "rows": plan.rows, "to": plan.to,
                "said": f"Converted {plan.source.name} ({plan.rows:,} rows) to "
                        f"{change.target.name}."}  # fmt: skip


def _unchanged(plan: DataPlan) -> None:
    if not plan.source.is_file() or _sha256(plan.source) != plan.sha256:
        raise PlanError(f"{plan.source.name} changed since it was planned; nothing was written")


def _create(journal: Any, trace_id: str, target: Path, write: Any) -> Any:
    try:
        return journal.create_file(trace_id, target, write)
    except (OSError, UndoError) as error:
        raise PlanError(f"could not write {target.name}: {error}") from None


split = SplitAction()
convert = ConvertAction()
