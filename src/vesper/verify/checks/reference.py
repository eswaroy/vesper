"""The check for ``reference.lookup`` (2026-10-24, the trusted sources).

The sources cannot be asked again to compare (they may have changed, and a check sends nothing
off the machine), so the result is held to its own promises: the words asked, only the sources
chosen, every link on that source's own site over https, every result with the source's text.
"""

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from vesper.verify.contract import CheckContext, CheckResult, check

# Where each wired source's links point (its pages, not its API's host). OpenAlex links a
# work's DOI, which may be any publisher's: any https address.
LINK_HOSTS = {
    "wikipedia": "en.wikipedia.org", "wiktionary": "en.wiktionary.org", "nist": "physics.nist.gov",
    "pubchem": "pubchem.ncbi.nlm.nih.gov", "sep": "plato.stanford.edu", "openalex": None,
    "medlineplus": "medlineplus.gov", "worldbank": "data.worldbank.org",
}  # fmt: skip


@check("reference_results_hold")
def reference_results_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """For the words asked, from the sources chosen, each link on its source's own site."""
    items = result.get("results")
    if not isinstance(items, list):
        return CheckResult.failed("results is not a list")
    problems = []
    if result.get("query") != " ".join(str(params.get("query") or "").split()):
        problems.append("the results are for other words than the ones asked")
    if result.get("count") != len(items):
        problems.append(f"reports {result.get('count')} results, holds {len(items)}")
    chosen = result.get("sources")
    if not isinstance(chosen, list) or not chosen:
        problems.append("no source is named as asked")
        chosen = []
    if params.get("source") and chosen != [params["source"]]:
        problems.append(f"{params['source']} was asked, {chosen} answered")
    if not str(result.get("said") or "").strip():
        problems.append("nothing is said")
    for position, item in enumerate(items, start=1):
        if not isinstance(item, Mapping):
            problems.append(f"result {position} is not a record")
            continue
        source = item.get("source")
        if source not in chosen or source not in LINK_HOSTS:
            problems.append(f"result {position} comes from {source!r}, which was not asked")
            continue
        if not str(item.get("title") or "").strip() or not str(item.get("detail") or "").strip():
            problems.append(f"result {position} has no title or no text")
        parts = urlsplit(str(item.get("url") or ""))
        host = LINK_HOSTS[source]
        if parts.scheme != "https" or not parts.hostname:
            problems.append(f"result {position} is not an https address")
        elif host is not None and parts.hostname != host:
            problems.append(f"result {position} links outside {host}")
    if problems:
        return CheckResult.failed("; ".join(problems[:5]), repairable=False)
    return CheckResult.ok(f"{len(items)} result(s) from {', '.join(chosen)}, each on its own site")
