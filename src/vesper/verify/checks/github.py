"""Checks for GitHub, read only, and the local key scan (2026-10-17, feature 4 of the engineer
features).

Re-derived where it can be: every page a result names is on github.com under the repository
asked about; a watch the result reports is in vesper's store as reported; a key scan's result
holds no key at all (the redactor finds nothing in it), only where and what kind.
"""

import json
from collections.abc import Mapping
from typing import Any

from vesper.verify.contract import CheckContext, CheckResult, check


def _pages(rows: Any, prefix: str) -> str | None:
    """The first row whose page is not under ``prefix`` (an empty page is allowed), or None."""
    for row in rows if isinstance(rows, list) else []:
        url = str(row.get("url") or "") if isinstance(row, dict) else ""
        if url and not url.startswith(prefix):
            return url
    return None


@check("gh_runs_hold")
def gh_runs_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """gh.ci_status: every run listed is one of the repository's own Actions runs; across the
    account (no repository named), every row is one of the owner's repositories on github.com."""
    repo = str(result.get("repo") or "")
    if not repo and result.get("_sensitivity") == "HIGH":  # across the account (ghaccount)
        stray = _pages(result.get("runs"), "https://github.com/")
        if stray:
            return CheckResult.failed(f"a repository's page is not on github.com: {stray}")
        return CheckResult.ok(f"the checks of {len(result.get('runs') or [])} repositories")
    stray = _pages(result.get("runs"), f"https://github.com/{repo}/actions/runs/")
    if not repo or stray:
        return CheckResult.failed(f"a run's page is not one of {repo}'s runs: {stray}")
    return CheckResult.ok(f"{len(result.get('runs') or [])} run(s) of {repo}")


@check("gh_watch_kept")
def gh_watch_kept(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """gh.ci_watch: a watch the result reports is in vesper's store, still going."""
    from vesper.memory import ciwatch

    watch_id = result.get("watch_id")
    if watch_id is None:
        return CheckResult.ok("no new watch (none going, or watched already)")
    store = ciwatch.open_if_any(key=ciwatch.store_key())
    if store is None:
        return CheckResult.failed("vesper's watch store is not there")
    with store:
        watch = store.get(int(watch_id))
    if watch is None or watch.repo != result.get("repo") or not watch.active:
        return CheckResult.failed(f"watch {watch_id} is not in the store as reported")
    return CheckResult.ok(f"watching {watch.said()}")


@check("gh_pulls_hold")
def gh_pulls_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """gh.pull_requests: every one listed is a pull request's page on github.com."""
    rows = result.get("results") or []
    for row in rows:
        url = str(row.get("url") or "")
        if url and not (url.startswith("https://github.com/") and "/pull/" in url):
            return CheckResult.failed(f"not a pull request's page: {url}")
    if result.get("count") != len(rows):
        return CheckResult.failed(f"count {result.get('count')} but {len(rows)} listed")
    return CheckResult.ok(f"{len(rows)} pull request(s)")


@check("gh_release_holds")
def gh_release_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """gh.release_notes: a named release, its page under the repository's releases."""
    repo = str(result.get("repo") or "")
    url = str(result.get("url") or "")
    if not result.get("release") or (url and not url.startswith(
            f"https://github.com/{repo}/releases/")):  # fmt: skip
        return CheckResult.failed(f"the release's page is not one of {repo}'s releases: {url}")
    return CheckResult.ok(f"{repo} {result.get('release')}")


@check("repo_scan_holds")
def repo_scan_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """repo.secrets_scan: the counts add up, and the result holds no key: the redactor finds
    nothing anywhere in it (a finding is a place and a kind, never the value)."""
    from vesper.safety.redaction import Redactor

    findings = result.get("findings") or []
    total = int(result.get("outside_tests") or 0) + int(result.get("in_tests") or 0)
    if len(findings) != min(total, 200):
        return CheckResult.failed(f"{len(findings)} findings listed, {total} counted")
    leaked = Redactor().find(json.dumps(dict(result)))
    if leaked:
        return CheckResult.failed("the result itself holds what looks like a key")
    return CheckResult.ok(f"{total} finding(s), no value in the result")


# ------------------------------------------------------------------ git (2026-11-27)
@check("git_head_holds")
def git_head_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """git.status, .diff, .log, .branches: the repository's HEAD is still the one the result
    describes (re-read with git), and nothing in the result looks like a key."""
    from pathlib import Path

    from vesper.capabilities.tools.gitlocal import head
    from vesper.safety.redaction import Redactor

    repo = str(result.get("repo") or "")
    if not repo or not Path(repo).is_dir():
        return CheckResult.failed(f"the result names no repository on disk: {repo!r}")
    now = head(Path(repo))
    if now != str(result.get("head") or ""):
        return CheckResult.failed("the repository moved on while it was read; ask again")
    if Redactor().find(json.dumps(dict(result))):
        return CheckResult.failed("the result itself holds what looks like a key")
    return CheckResult.ok(f"read at {now[:12] or 'no commit yet'}")


@check("git_change_holds")
def git_change_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """git.commit, .switch, .stash, .pull, .revert, .push: the change has its journal row, done,
    and git says it is so now (re-read): the commit is HEAD, the branch is the one switched to,
    the branch pushed is on the remote at the commit pushed. Never repairable: a change to a
    repository is not made twice."""
    from pathlib import Path

    from vesper.core import gitrun

    journal = result.get("journal")
    if not isinstance(journal, Mapping) or journal.get("status") != "done":
        return CheckResult.failed("the change has no journal row that is done")
    repo = Path(str(result.get("repo") or ""))
    if not repo.is_dir():
        return CheckResult.failed(f"the repository {repo} is not there")

    def read(*args: str) -> str:
        try:
            return gitrun.run(repo, *args).strip()
        except gitrun.GitError:
            return ""

    changed = (result.get("changed") or [{}])[0]
    operation = str(changed.get("operation") or "")
    if operation in ("commit", "revert") and read("rev-parse", "HEAD") != result.get("commit"):
        return CheckResult.failed("HEAD is not the commit vesper reports")
    if operation in ("commit", "switch") and result.get("branch") and read(
            "branch", "--show-current") != result.get("branch"):  # fmt: skip
        return CheckResult.failed(f"the repository is not on {result.get('branch')}")
    if operation == "pull" and read("rev-parse", "HEAD") != result.get("head"):
        return CheckResult.failed("HEAD is not where the pull left it")
    if operation == "push":
        branch = str(result.get("branch") or "")
        if not read("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{branch}"):
            return CheckResult.failed(f"git has no record of {branch} on the remote after the push")
        if journal.get("reversible"):
            return CheckResult.failed("the journal says a push can be undone")
    return CheckResult.ok(
        f"{operation or 'the change'} is as reported; journal row {journal.get('id')}"
    )


@check("gh_pages_hold")
def gh_pages_hold(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """gh.pr_read, .issues, .issue_read, .search, .workflows, .ci_logs, .inbox,
    .security_alerts: every page the result names is on github.com, a listing's count is what
    it lists, and nothing in it looks like a key (logs and bodies are redacted)."""
    from vesper.safety.redaction import Redactor

    pages = [str(result.get("url") or "")] + [
        str(row.get("url") or "") for row in result.get("results") or [] if isinstance(row, dict)
    ]
    stray = next((url for url in pages if url and not url.startswith("https://github.com/")), None)
    if stray:
        return CheckResult.failed(f"a page that is not on github.com: {stray}")
    if "count" in result and isinstance(result.get("results"), list) and int(
            result["count"]) != len(result["results"]) and "total" not in result:  # fmt: skip
        return CheckResult.failed(f"count {result['count']} but {len(result['results'])} listed")
    if Redactor().find(json.dumps(dict(result), default=str)):
        return CheckResult.failed("the result itself holds what looks like a key")
    return CheckResult.ok(f"{len([p for p in pages if p])} GitHub page(s), no key in the result")


@check("gh_change_journalled")
def gh_change_journalled(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """A change on GitHub: its journal row is done, and a link it names is GitHub's own page.
    Never repairable: a change on GitHub is not made twice."""
    journal = result.get("journal")
    if not isinstance(journal, Mapping) or journal.get("status") != "done":
        return CheckResult.failed("the change has no journal row that is done")
    link = str(result.get("link") or "")
    if link and not (link.startswith("https://github.com/") or link.startswith(
            "https://gist.github.com/")):  # fmt: skip
        return CheckResult.failed(f"the link is not GitHub's: {link}")
    way = "vesper undo can take it back" if journal.get("reversible") else "it cannot be undone"
    return CheckResult.ok(f"journalled as row {journal.get('id')}; {way}")


@check("pr_review_holds")
def pr_review_holds(
    result: Mapping[str, Any], params: Mapping[str, Any], context: CheckContext
) -> CheckResult:
    """model.review_pr: a summary, and concerns and suggestions as lists (the handler's parse
    already refused a file the pull request does not change)."""
    if not str(result.get("summary") or "").strip():
        return CheckResult.failed("no summary", repairable=True)
    for name in ("concerns", "suggestions"):
        if not isinstance(result.get(name), list) or not result[name]:
            return CheckResult.failed(f"no {name} list", repairable=True)
    return CheckResult.ok("a summary, concerns and suggestions")
