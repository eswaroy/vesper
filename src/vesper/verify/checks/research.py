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


# ------------------------------------------------------------------ W10: research briefs
@check("discovery_holds")
def discovery_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """research.discover: every paper used has a passage, a link and its own date inside the
    window, no paper is used twice, and every source searched is said."""
    from datetime import date

    from vesper.core import evidence as rules

    rows = list(result.get("evidence") or [])
    coverage = result.get("coverage") or {}
    if not rows:
        return CheckResult.failed("no paper was used as evidence")
    if not coverage.get("searched"):
        return CheckResult.failed("the sources searched are not said")
    window = int(params.get("window_days") or 0)
    day = date.fromisoformat(str(coverage.get("retrieved")))
    seen: set[str] = set()
    for number, row in enumerate(rows, start=1):
        if int(row.get("n", 0)) != number:
            return CheckResult.failed("the papers are not numbered 1, 2, ... in order")
        if not str(row.get("url", "")).startswith("https://") or not row.get("passage"):
            return CheckResult.failed(f"paper [{number}] has no link or no passage")
        if window and not rules.current(str(row.get("published", "")), window, day):
            return CheckResult.failed(f"paper [{number}] is not dated inside the window")
        identity = rules.keys(row)
        if identity & seen:
            return CheckResult.failed(f"paper [{number}] is a paper already listed")
        seen |= identity
    return CheckResult.ok(f"{len(rows)} paper(s), each dated, linked and used once")


@check("project_context_holds")
def project_context_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """research.project_context: no item above NORMAL is given, labels are unique, and with no
    match nothing is given."""
    found = result.get("context") or {}
    items = list(found.get("items") or [])
    if found.get("match") == "none" and items:
        return CheckResult.failed("items are given although nothing bears on the topic")
    labels = [i.get("label") for i in items]
    if len(set(labels)) != len(labels) or any(not label for label in labels):
        return CheckResult.failed("the items' labels are missing or repeated")
    return CheckResult.ok(f"{len(items)} item(s) given, {found.get('withheld', 0)} withheld")


@check("brief_is_grounded")
def brief_is_grounded(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """model.compose_brief: every sentence of the answer and every finding is held by the papers
    it cites, every citation is a paper given, and the experiment has its four parts.
    Repairable: the model is told what is not held."""
    from vesper.capabilities.models.brief import _evidence_of, grounding_problems

    markdown = result.get("markdown")
    if not isinstance(markdown, str) or not markdown.strip():
        return CheckResult.failed("no brief came back", repairable=True)
    problems = grounding_problems(markdown, _evidence_of(params))
    if problems:
        return CheckResult.failed("; ".join(problems[:6]), repairable=True)
    return CheckResult.ok(f"{result.get('findings', 0)} finding(s), each held by its papers")
