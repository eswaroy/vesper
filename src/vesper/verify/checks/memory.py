"""Checks for memory.remember: the fact is re-read from the store, never the handler's word."""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


def open_facts() -> Any:
    """The store the capability wrote (tests replace this)."""
    from vesper.memory.facts import FactStore, store_key

    return FactStore(key=store_key())


@check("fact_is_kept")
def fact_is_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    text = str(result.get("remembered") or "")
    wanted = result.get("fact_id") or result.get("already")
    if not text or not isinstance(wanted, int):
        return CheckResult.failed("the result names no fact kept")
    with open_facts() as store:
        fact = next((f for f in store.all() if f.id == wanted), None)
    if fact is None:
        return CheckResult.failed(f"fact {wanted} is not in the store")
    if fact.text.casefold() != text.casefold():
        return CheckResult.failed("the stored fact is not the words remembered")
    if params.get("fact"):
        from vesper.core.memorywords import parse
        from vesper.memory.facts import FactError

        try:
            wanted_statement = parse(str(params["fact"]))
        except FactError:
            return CheckResult.failed("the requested statement/scope is ambiguous")
        if fact.text.casefold() != wanted_statement.text.casefold():
            return CheckResult.failed("the stored words differ from the explicit statement")
        if wanted_statement.replaces is not None:
            if fact.replaces != wanted_statement.replaces:
                return CheckResult.failed("the wrong version was replaced")
        elif fact.project_id != wanted_statement.project_id:
            return CheckResult.failed("the stored statement has a different scope")
    return CheckResult.ok(f"fact {wanted} is kept, word for word")
