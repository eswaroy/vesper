"""Checks for the research radar (2026-10-17, feature 2 of the engineer features).

Re-derived from vesper's own store, never trusted from the result: what a digest listed is now
marked seen, each listing points at arXiv, Hugging Face's paper pages or a GitHub release, and
nothing is listed twice; a follow, an unfollow and the list match the store as it is now.
"""

from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check

_PAPER_PAGES = ("https://arxiv.org/abs/", "https://huggingface.co/papers/")
_RELEASE_PAGES = "https://github.com/"


def _store() -> Any:
    from vesper.memory import research

    return research.open_if_any(key=research.store_key())


@check("research_digest_holds")
def research_digest_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """research.digest: every paper and release listed is where it says, once, and is now
    marked seen in vesper's store (so the next digest does not list it again)."""
    papers = result.get("papers") or []
    releases = result.get("releases") or []
    if not isinstance(papers, list) or not isinstance(releases, list):
        return CheckResult.failed("the digest's papers and releases are not lists")
    keys = []
    for row in papers:
        if not str(row.get("url") or "").startswith(_PAPER_PAGES):
            return CheckResult.failed(f"a paper's page is not on arXiv or Hugging Face: {row}")
        keys.append(row.get("key"))
    for row in releases:
        if not str(row.get("url") or "").startswith(_RELEASE_PAGES):
            return CheckResult.failed(f"a release's page is not on GitHub: {row}")
        keys.append(row.get("key"))
    if len(set(keys)) != len(keys) or not all(isinstance(k, str) and k for k in keys):
        return CheckResult.failed("an item is listed twice, or without its key")
    if result.get("count") != len(keys):
        return CheckResult.failed(f"count {result.get('count')} but {len(keys)} listed")
    if keys:
        store = _store()
        if store is None:
            return CheckResult.failed("vesper's research store is not there")
        with store:
            unseen = store.unseen(keys)
        if unseen:
            return CheckResult.failed(f"{len(unseen)} listed item(s) were not marked seen")
    return CheckResult.ok(f"{len(papers)} paper(s) and {len(releases)} release(s), marked seen")


def _following_now() -> list[str] | None:
    store = _store()
    if store is None:
        return None
    with store:
        return [f.said() for f in store.follows()]


@check("research_follow_kept")
def research_follow_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """research.follow: the store holds what was followed, and the list said is the store's."""
    following = _following_now()
    if following is None:
        return CheckResult.failed("vesper's research store is not there")
    if result.get("followed") not in following:
        return CheckResult.failed(f"{result.get('followed')!r} is not followed in the store")
    if list(result.get("following") or []) != following:
        return CheckResult.failed("the list said is not what the store holds")
    return CheckResult.ok(f"followed: {result.get('followed')}")


@check("research_unfollowed")
def research_unfollowed(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """research.unfollow: the store no longer holds it, and the list said is the store's."""
    following = _following_now() or []
    if result.get("unfollowed") in following:
        return CheckResult.failed(f"{result.get('unfollowed')!r} is still followed")
    if list(result.get("following") or []) != following:
        return CheckResult.failed("the list said is not what the store holds")
    return CheckResult.ok(f"no longer followed: {result.get('unfollowed')}")


@check("research_topics_hold")
def research_topics_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """research.topics: the list is the store's, as it is now."""
    following = _following_now() or []
    if list(result.get("following") or []) != following:
        return CheckResult.failed("the list said is not what the store holds")
    return CheckResult.ok(f"{len(following)} followed")
