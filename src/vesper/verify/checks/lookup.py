"""Checks for the read-only search and metadata tools (arXiv, Hugging Face, GitHub).

The listing cannot be fetched again to compare (it may have changed, and a check must not send
anything off the machine), so these hold the output to its own promises: a well-formed list no
longer than was asked, every link on the source's own host, and a metadata record that is the
one asked for.
"""

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from vesper.verify.contract import CheckContext, CheckResult, check

HOSTS = {"arxiv": "arxiv.org", "huggingface": "huggingface.co", "github": "github.com"}


def _on_host(url: Any, host: str) -> bool:
    parts = urlsplit(str(url or ""))
    return parts.scheme == "https" and (
        parts.hostname == host or (parts.hostname or "").endswith("." + host)
    )


@check("listing_holds")
def listing_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """A list of results with titles and links on the source's host, no more than asked for."""
    host = HOSTS.get(str(result.get("source")))
    if host is None:
        return CheckResult.failed(f"unknown source {result.get('source')!r}")
    items = result.get("results")
    if not isinstance(items, list):
        return CheckResult.failed("results is not a list")
    problems = []
    if result.get("count") != len(items):
        problems.append(f"reports {result.get('count')} results, holds {len(items)}")
    limit = int(params.get("max_results", 10))
    if len(items) > limit:
        problems.append(f"{len(items)} results, more than the {limit} asked for")
    for position, item in enumerate(items, start=1):
        if not isinstance(item, Mapping) or not str(item.get("title") or "").strip():
            problems.append(f"result {position} has no title")
        elif not _on_host(item.get("url"), host):
            problems.append(f"result {position} links outside {host}")
    if problems:
        return CheckResult.failed("; ".join(problems[:5]), repairable=False)
    return CheckResult.ok(f"{len(items)} result(s), every link on {host}")


@check("web_results_hold")
def web_results_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """web.search (2026-10-09): results come from anywhere, so no host is fixed; each must be an
    ordinary web address, once, with a title, no more than asked for, for the words asked."""
    items = result.get("results")
    if not isinstance(items, list):
        return CheckResult.failed("results is not a list")
    problems = []
    asked = " ".join(str(params.get("query") or "").split())
    if result.get("query") != asked:
        problems.append("the results are for other words than the ones asked")
    if result.get("count") != len(items):
        problems.append(f"reports {result.get('count')} results, holds {len(items)}")
    limit = int(params.get("max_results", 5))
    if len(items) > limit:
        problems.append(f"{len(items)} results, more than the {limit} asked for")
    seen: set[str] = set()
    for position, item in enumerate(items, start=1):
        if not isinstance(item, Mapping) or not str(item.get("title") or "").strip():
            problems.append(f"result {position} has no title")
            continue
        url = str(item.get("url") or "")
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            problems.append(f"result {position} is not an ordinary web address")
        elif url in seen:
            problems.append(f"result {position} repeats an address")
        seen.add(url)
    if problems:
        return CheckResult.failed("; ".join(problems[:5]), repairable=False)
    return CheckResult.ok(f"{len(items)} result(s), each an ordinary web address, once")


@check("record_is_the_one_asked")
def record_is_the_one_asked(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """The metadata is for the owner/name requested, and links to it on its own host."""
    asked = str(params.get("repo") or params.get("model") or "")
    host = "github.com" if "repo" in params else "huggingface.co"
    got = str(result.get("id") or "")
    if got.casefold() != asked.casefold():
        return CheckResult.failed(
            f"the answer is for {got!r}, not {asked!r} (it may have been renamed; ask for "
            f"{got!r} to see it)",
            repairable=False,
        )
    if not _on_host(result.get("url"), host):
        return CheckResult.failed(f"its link is not on {host}", repairable=False)
    negative = [k for k in ("stars", "forks", "downloads", "likes") if int(result.get(k, 0)) < 0]
    if negative:
        return CheckResult.failed(f"negative counts: {', '.join(negative)}", repairable=False)
    return CheckResult.ok(f"the record for {got}, linked on {host}")


@check("page_was_read")
def page_was_read(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """browser.read_page: there is text, its counts are its own, the excerpt is its opening,
    and it is no longer than the cap (said to be cut when it was)."""
    from vesper.capabilities.tools.browser import MAX_CHARACTERS

    text = result.get("text")
    if not isinstance(text, str) or not text.strip():
        return CheckResult.failed("no text was read from the page")
    problems = []
    if result.get("characters") != len(text):
        problems.append(f"reports {result.get('characters')} characters, holds {len(text)}")
    if result.get("words") != len(text.split()):
        problems.append(f"reports {result.get('words')} words, holds {len(text.split())}")
    if len(text) > MAX_CHARACTERS:
        problems.append(f"{len(text)} characters, more than the {MAX_CHARACTERS} kept")
    excerpt = str(result.get("excerpt") or "").removesuffix(" ...")
    if not text.startswith(excerpt.rstrip()):
        problems.append("the excerpt is not the page's opening")
    if problems:
        return CheckResult.failed("; ".join(problems))
    cut = " (cut at the cap)" if result.get("cut") else ""
    return CheckResult.ok(f"{result.get('words')} words read from {result.get('title')!r}{cut}")
