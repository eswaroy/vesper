"""Checks for the dataset and model toolbox (2026-10-17, feature 8 of the engineer features).

Re-derived from the files and the formula, never trusted from the result: an inspection's row
count is counted again (files up to ``RECOUNT_BYTES``); a split's parts are read back, hold every
row once and each row where its hash sends it; a conversion's file reads back row for row as the
source; a memory estimate is computed again from the inputs it states.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

RECOUNT_BYTES = 200 * 1024**2


def _datasets() -> Any:
    from vesper.capabilities.tools import datasets

    return datasets


@check("dataset_inspection_holds")
def dataset_inspection_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """data.inspect: the rows said are the file's rows (counted again up to 200 MB)."""
    datasets = _datasets()
    path = Path(str(result.get("path") or ""))
    if not path.is_file():
        return CheckResult.failed(f"{path} is not there")
    if path.stat().st_size > RECOUNT_BYTES:
        return CheckResult.ok("over 200 MB: not counted twice")
    rows = sum(1 for _ in datasets.read_rows(path, datasets.format_of(path)))
    if rows != result.get("rows"):
        return CheckResult.failed(f"the file holds {rows} rows, not {result.get('rows')}")
    duplicates = result.get("duplicates") or 0
    if not 0 <= duplicates < max(1, rows):
        return CheckResult.failed("the duplicate count does not fit the rows")
    return CheckResult.ok(f"{rows} rows, counted again")


@check("split_holds")
def split_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """data.split: every row of the source is in exactly one part, the part its hash sends it to,
    and the parts hold the counts said."""
    from vesper.capabilities.actions.datasets import part_of

    datasets = _datasets()
    shares = tuple(result.get("shares") or ())
    seen: dict[bytes, int] = {}
    total = 0
    for index, change in enumerate(result.get("applied") or []):
        target = Path(str(change.get("target")))
        if not target.is_file():
            return CheckResult.failed(f"{target.name} is not there")
        rows = 0
        for row in datasets.read_rows(target, datasets.format_of(target)):
            rows += 1
            key = datasets.row_key(row)
            if part_of(key, shares) != index:
                return CheckResult.failed(f"a row in {target.name} belongs to another part")
            if seen.get(key, index) != index:
                return CheckResult.failed("a row is in two parts")
            seen[key] = index
        if rows != change.get("rows"):
            return CheckResult.failed(f"{target.name} holds {rows} rows, not {change.get('rows')}")
        total += rows
    if total != result.get("rows"):
        return CheckResult.failed(f"the parts hold {total} rows, the source {result.get('rows')}")
    return CheckResult.ok(f"{total} rows in {len(result.get('applied') or [])} disjoint parts")


@check("conversion_holds")
def conversion_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """data.convert: the new file reads back, row for row, as the source."""
    from vesper.capabilities.actions.datasets import _cell

    datasets = _datasets()
    applied = result.get("applied") or []
    if len(applied) != 1:
        return CheckResult.failed("a conversion writes one file")
    target = Path(str(applied[0].get("target")))
    source = Path(str(result.get("source") or ""))
    if not target.is_file() or not source.is_file():
        return CheckResult.failed("the source or the new file is not there")
    flat = datasets.format_of(target) in ("csv", "tsv") or datasets.format_of(source) in (
        "csv", "tsv")  # fmt: skip
    new = datasets.read_rows(target, datasets.format_of(target))
    rows = 0
    for old in datasets.read_rows(source, datasets.format_of(source)):
        rows += 1
        written = next(new, None)
        if written is None:
            return CheckResult.failed(f"the new file ends at row {rows}")
        if flat:  # a CSV cell holds text: compare as the cell would hold each value
            same = all(_cell(old.get(k)) == _cell(written.get(k)) for k in set(old) | set(written))
        else:
            same = old == written
        if not same:
            return CheckResult.failed(f"row {rows} differs in the new file")
    if next(new, None) is not None:
        return CheckResult.failed("the new file holds more rows than the source")
    return CheckResult.ok(f"{rows} rows, the same in both")


@check("memory_estimate_holds")
def memory_estimate_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """ml.memory_estimate: each estimate is the formula's own for the inputs it states."""
    from vesper.capabilities.tools import gpumemory

    estimates = result.get("estimates") or []
    if not estimates:
        return CheckResult.failed("no estimate was made")
    for given in estimates:
        again = gpumemory.estimate(
            given["params_b"], given["method"], given["precision"], tokens=given["tokens"],
            batch=given["batch"], layers=given["layers"], hidden=given["hidden"],
            shape_from=given["shape_from"], gpu=given["gpu"], gpu_gb=given["gpu_gb"],
        ).as_result()  # fmt: skip
        if again["total_gb"] != given["total_gb"] or again["verdict"] != given["verdict"]:
            return CheckResult.failed(f"the {given['method']} estimate is not the formula's")
    return CheckResult.ok(f"{len(estimates)} estimate(s), recomputed")
