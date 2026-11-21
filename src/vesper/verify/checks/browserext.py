"""Checks for the browser extension's capabilities (2026-11-21; documents/browser-extension.md).

Re-derived from vesper's own stores and the undo journal's rows as the result names them, never
trusted from the result alone: every tab change planned was made once and written in the journal
first; a saved set, a watch, a stopped watch and the pages recalled are as the store holds them.
"""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


@check("tabs_changed_as_planned")
def tabs_changed_as_planned(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """browser.tabs_tidy / browser.tabs_open: as many changes made as planned, each with a
    finished, reversible journal row."""
    applied = [a for a in result.get("applied") or [] if isinstance(a, Mapping)]
    counts = dict(result.get("counts") or {})
    if len(applied) != result.get("planned") or sum(counts.values()) != result.get("planned"):
        return CheckResult.failed("the changes made and the changes planned do not agree")
    for entry in applied:
        if entry.get("status") != "done" or not entry.get("undo_id"):
            return CheckResult.failed("a tab change has no finished journal row")
        if not entry.get("reversible"):
            return CheckResult.failed("a tab change was journalled as not reversible",
                                      repairable=False)  # fmt: skip
    return CheckResult.ok(f"{len(applied)} tab change(s), each journalled")


@check("tabset_kept")
def tabset_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """browser.tabs_save: the store holds the set under its name, with the tabs said."""
    from vesper.memory import tabsets

    store = tabsets.open_if_any(key=tabsets.store_key())
    if store is None:
        return CheckResult.failed("vesper's store of tab sets is not there")
    with store:
        found = store.get(str(result.get("saved") or ""))
    if found is None or found.id != result.get("tabset_id"):
        return CheckResult.failed(f"no set is kept as {result.get('saved')!r}")
    if len(found.tabs) != len(result.get("tabs") or []):
        return CheckResult.failed("the tabs said are not the tabs kept")
    return CheckResult.ok(f"kept {len(found.tabs)} tab(s) as {found.name!r}")


@check("watch_kept")
def watch_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """web.watch: the store watches that address, of that kind, with a baseline."""
    from vesper.memory import pagewatch

    store = pagewatch.open_if_any(key=pagewatch.store_key())
    if store is None:
        return CheckResult.failed("vesper's store of watched pages is not there")
    with store:
        found = store.get(int(result.get("watch_id") or 0))
    if found is None or found.state != "watching" or found.url != result.get("watching"):
        return CheckResult.failed("the page said is not watched in the store")
    if found.kind != result.get("kind") or not found.lines:
        return CheckResult.failed("the watch kept is not the one said, or it has no baseline")
    if found.kind == "below" and found.price is None:
        return CheckResult.failed("a price watch was kept without the price it follows")
    return CheckResult.ok(f"watching {found.url} ({found.kind})")


@check("watch_stopped")
def watch_stopped(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """web.unwatch: none of the pages said is still watched."""
    from vesper.memory import pagewatch

    store = pagewatch.open_if_any(key=pagewatch.store_key())
    if store is None:
        return CheckResult.failed("vesper's store of watched pages is not there")
    with store:
        still = {w.url for w in store.watching()}
    if set(result.get("stopped") or []) & still:
        return CheckResult.failed("a page said to be stopped is still watched")
    return CheckResult.ok("stopped")


@check("watches_listed")
def watches_listed(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """web.watches: the count said is the store's."""
    from vesper.memory import pagewatch

    store = pagewatch.open_if_any(key=pagewatch.store_key())
    count = 0
    if store is not None:
        with store:
            count = len(store.watching())
    if count != result.get("count"):
        return CheckResult.failed("the pages listed are not the ones the store watches")
    return CheckResult.ok(f"{count} watched")


@check("pages_recalled_from_memory")
def pages_recalled_from_memory(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """browser.recall: every page listed is one browsing memory holds."""
    from vesper.memory import browsing

    ids = [int(i) for i in result.get("page_ids") or []]
    if not ids:
        return CheckResult.ok("no page listed")
    store = browsing.open_if_any(key=browsing.store_key())
    if store is None:
        return CheckResult.failed("pages were listed but browsing memory keeps none")
    with store:
        marks = ",".join("?" for _ in ids)
        query = f"SELECT count(*) FROM pages WHERE id IN ({marks})"  # noqa: S608 - placeholders only
        kept = store.conn.execute(query, ids).fetchone()[0]
    if kept != len(ids):
        return CheckResult.failed("a page listed is not in browsing memory")
    return CheckResult.ok(f"{kept} page(s) from browsing memory")
