"""Checks for ``factory.proposals`` (2026-10-18, feature 10 of the engineer features): what it says
is what vesper's factory store holds, read again, and it quotes no request's words.
"""

import re
from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

_GROUP = re.compile(r"^group (\d+): ")
_PROPOSAL = re.compile(r"^proposal (\d+): ")


@check("factory_proposals_hold")
def factory_proposals_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """Every group and proposal named is in the store, every one in the store is named, and the
    counts said are the store's own."""
    from vesper.factory import gaps, store

    factory = store.open_if_any(key=store.store_key())
    groups = factory.groups() if factory is not None else []
    kept = factory.proposals() if factory is not None else []
    if factory is not None:
        factory.close()
    named_groups = [int(m.group(1)) for line in result.get("groups", [])
                    if (m := _GROUP.match(str(line)))]  # fmt: skip
    named_proposals = [int(m.group(1)) for line in result.get("proposals", [])
                       if (m := _PROPOSAL.match(str(line)))]  # fmt: skip
    if sorted(named_groups) != sorted(g.id for g in groups):
        return CheckResult.failed("the groups said are not the ones the factory holds")
    if sorted(named_proposals) != sorted(p.id for p in kept):
        return CheckResult.failed("the proposals said are not the ones the factory holds")
    ready = sum(1 for g in groups if g.status == store.OPEN and gaps.actionable(g))
    waiting = sum(1 for p in kept if p.status == store.VALIDATED)
    if result.get("ready") != ready or result.get("waiting") != waiting:
        return CheckResult.failed("the counts said are not the factory's own")
    return CheckResult.ok(f"{len(groups)} group(s) and {len(kept)} proposal(s), as stored")
