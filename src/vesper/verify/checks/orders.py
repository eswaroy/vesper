"""Checks for standing orders (2026-11-22; capabilities/tools/orders.py). Re-read from vesper's
own store, never trusted from the result alone."""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


def _store() -> Any:
    from vesper.memory import orders

    return orders.open_if_any(key=orders.store_key())


@check("order_is_kept")
def order_is_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """orders.propose: the store holds the order said, pending, with its schedule."""
    store = _store()
    if store is None:
        return CheckResult.failed("vesper's store of standing orders is not there")
    with store:
        found = store.get(int(result.get("order_id") or 0))
    if found is None or found.request != result.get("request"):
        return CheckResult.failed("the order said is not the order kept")
    if found.state != "pending" or found.said != result.get("when"):
        return CheckResult.failed("an order is kept pending, at the time said", repairable=False)
    return CheckResult.ok(f"order {found.id} kept, waiting for approval")


@check("orders_listed")
def orders_listed(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """orders.list: the count said is the store's."""
    store = _store()
    count = 0
    if store is not None:
        with store:
            count = len(store.listed())
    if count != result.get("count"):
        return CheckResult.failed("the orders listed are not the ones kept")
    return CheckResult.ok(f"{count} listed")


@check("order_is_stopped")
def order_is_stopped(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """orders.stop: the order said is stopped in the store."""
    store = _store()
    if store is None:
        return CheckResult.failed("vesper's store of standing orders is not there")
    with store:
        found = store.get(int(result.get("stopped") or 0))
    if found is None or found.state != "stopped":
        return CheckResult.failed("the order said to be stopped is not stopped")
    return CheckResult.ok(f"order {found.id} stopped")
