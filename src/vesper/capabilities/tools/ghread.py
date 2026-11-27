"""GitHub, read in depth (2026-11-27, documents/github-expert.md): ``gh.pr_read``,
``gh.issues``, ``gh.issue_read``, ``gh.search``, ``gh.workflows``, ``gh.ci_logs``, ``gh.inbox``,
``gh.security_alerts``.

Every call is a GET through ``github.Session`` (the egress gate, public hosts, no redirect
followed, capped), with the read-only token when one is stored. The one written exception is a
job's log, which GitHub hands out as a redirect to signed storage (``web.signed_text``: the
redirect only from api.github.com, only to GitHub's log hosts, fetched with no token).

What comes back (titles, bodies, comments, logs) was written by other people: it is shown to the
owner, redacted where it holds a key, and never run, never followed as an instruction. Each
result says what it found in a sentence first and what the owner can ask next.
"""

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import github

BODY_CHARS = 1_500
COMMENT_CHARS = 500
COMMENTS_SHOWN = 10
FILES_SHOWN = 30
LIST_SHOWN = 20
LOG_LINES = 40
PATCH_CHARS = 16_000
_LOG_HOST = re.compile(r"^(?:[\w-]+\.)*actions\.githubusercontent\.com$|^productionresultssa\d{1,3}"
                       r"\.blob\.core\.windows\.net$", re.I)  # fmt: skip
_FAILURE = re.compile(
    r"##\[error\]|\berror\b|\bfailed\b|\bfailure\b|traceback|assertionerror|exception|"
    r"\bpanic\b|exit code [1-9]|npm err!|E\s{3}\w", re.I,
)  # fmt: skip


def _marked(function: Any) -> Any:
    """A read's result marked with its privacy (``_sensitivity``, read by the request path, the
    composite runner and the MCP server): HIGH for a private repository's (question 5: unknown is
    private), for the owner's own listings, and for a search made with the owner's token (it can
    reach their private repositories); NORMAL otherwise. A result already marked keeps its mark."""
    import functools

    @functools.wraps(function)
    @github.token_noted
    def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
        result = function(*args, **kwargs)
        if "_sensitivity" in result:
            return result
        with github.session() as gh:
            if function.__name__ == "inbox" or kwargs.get("scope", "repo") != "repo" or (
                    function.__name__ == "search" and gh.token is not None):  # fmt: skip
                private = True
            else:
                repo = str(result.get("repo") or "")
                private = bool(repo) and gh.private(repo)
        result["_sensitivity"] = "HIGH" if private else "NORMAL"
        return result

    return wrapper


def _redact(text: str) -> str:
    from vesper.safety.redaction import Redactor

    return Redactor().redact(text)


def _clean(text: Any, limit: int) -> str:
    words = _redact(str(text or "")).strip()
    return words if len(words) <= limit else words[:limit].rsplit(" ", 1)[0] + " ..."


def _date(stamp: Any) -> str:
    return str(stamp or "")[:10]


def _ago(stamp: Any) -> str:
    try:
        then = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return ""
    minutes = int((datetime.now(UTC) - then).total_seconds() // 60)
    if minutes < 60:
        return f"{max(minutes, 0)} min ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // 1440} days ago"


def _page(url: Any) -> str:
    url = str(url or "")
    return url if url.startswith("https://github.com/") else ""


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _need_number(number: Any, what: str) -> int:
    try:
        value = int(number)
    except (TypeError, ValueError):
        value = 0
    if value <= 0:
        raise PreconditionError(f'say which {what} by its number: "{what} 12" or "#12"')
    return value


# ------------------------------------------------------------------ one pull request
_MERGEABLE = {
    "clean": "GitHub says it can be merged",
    "has_hooks": "GitHub says it can be merged",
    "unstable": (
        "it can be merged, though GitHub says not every check has passed (some may "
        "still be waiting to run)"
    ),
    "dirty": "it has merge conflicts to resolve first",
    "blocked": "it is blocked: a required review or check is missing",
    "behind": "its branch is behind the base branch: update it first",
    "draft": "it is a draft: mark it ready for review first",
}


def checks_of(gh: Any, repo: str, sha: str) -> dict[str, Any]:
    """The check runs and statuses on a commit: counts, and the ones not passing by name. A token
    without the "Checks" permission is refused the check runs of a private repository (2026-11-27,
    found live: the owner's merge failed before asking); GitHub's own summary of them (the
    GraphQL rollup, readable without it) is said then, with what would give the names."""
    try:
        runs = gh.get(f"/repos/{repo}/commits/{sha}/check-runs", {"per_page": 100}).get(
            "check_runs") or []  # fmt: skip
        status = gh.get(f"/repos/{repo}/commits/{sha}/status").get("statuses") or []
    except PreconditionError:
        return _rolled_up(gh, repo, sha)
    passed = failed = pending = 0
    bad: list[str] = []
    for run in runs:
        if not isinstance(run, dict):
            continue
        name = " ".join(str(run.get("name") or "a check").split())[:80]
        if run.get("status") != "completed":
            pending += 1
        elif run.get("conclusion") in ("success", "neutral", "skipped"):
            passed += 1
        else:
            failed += 1
            bad.append(f"{name}: {run.get('conclusion')}")
    for item in status:
        if not isinstance(item, dict):
            continue
        state = item.get("state")
        name = " ".join(str(item.get("context") or "a status").split())[:80]
        if state == "success":
            passed += 1
        elif state == "pending":
            pending += 1
        else:
            failed += 1
            bad.append(f"{name}: {state}")
    return {"passed": passed, "failed": failed, "pending": pending, "failing": bad}


_ROLLUP = """query($owner: String!, $name: String!, $sha: GitObjectID!) {
  repository(owner: $owner, name: $name) { object(oid: $sha) { ... on Commit {
    statusCheckRollup { state contexts(first: 1) { totalCount } } } } }
}"""
_NAMES = "their names need the read token's Checks permission: vesper github setup"


def _rolled_up(gh: Any, repo: str, sha: str) -> dict[str, Any]:
    """GitHub's one verdict on a commit's checks, when the checks themselves cannot be read."""
    owner, _, name = repo.partition("/")
    try:
        data = gh.query(_ROLLUP, {"owner": owner, "name": name, "sha": sha})
        commit = (data.get("repository") or {}).get("object") or {}
        rollup = commit.get("statusCheckRollup") or {}
    except (PreconditionError, CapabilityError):
        rollup = {}
    state = str(rollup.get("state") or "")
    total = int((rollup.get("contexts") or {}).get("totalCount") or 0)
    found = {"passed": 0, "failed": 0, "pending": 0, "failing": []}
    if state == "SUCCESS":
        found["passed"] = total
        said = f"Checks: GitHub says all {total} passed ({_NAMES})."
    elif state in ("FAILURE", "ERROR"):
        found["failed"] = max(total, 1)
        said = f"Checks: GitHub says some of {total} failed ({_NAMES})."
    elif state in ("PENDING", "EXPECTED"):
        found["pending"] = max(total, 1)
        said = f"Checks: GitHub says they are still running ({_NAMES})."
    elif rollup:
        said = "No checks ran on it."
    else:
        said = f"Checks: not readable with this token ({_NAMES})."
    found["summary"] = said
    return found


def _checks_words(found: dict[str, Any]) -> str:
    if found.get("summary"):
        return str(found["summary"])
    total = found["passed"] + found["failed"] + found["pending"]
    if not total:
        return "No checks ran on it."
    parts = [f"{found['passed']} passed"]
    if found["failed"]:
        parts.append(f"{found['failed']} failed ({', '.join(found['failing'][:3])})")
    if found["pending"]:
        parts.append(f"{found['pending']} still running")
    return "Checks: " + ", ".join(parts) + "."


def reviews_of(gh: Any, repo: str, number: int) -> dict[str, str]:
    """Each reviewer's latest verdict: APPROVED, CHANGES_REQUESTED or COMMENTED."""
    found = gh.get(f"/repos/{repo}/pulls/{number}/reviews", {"per_page": 100}, shape=list)
    latest: dict[str, str] = {}
    for review in found:
        verdicts = ("APPROVED", "CHANGES_REQUESTED", "COMMENTED", "DISMISSED")
        if isinstance(review, dict) and review.get("state") in verdicts:
            login = str((review.get("user") or {}).get("login") or "?")
            if review["state"] != "COMMENTED" or login not in latest:
                latest[login] = review["state"]
    return latest


@_marked
def pr_read(asked: str = "", repo: str = "", folder: str = "", number: int = 0) -> dict[str, Any]:
    """One pull request: who, from where to where, its size, its checks, its reviews, and
    whether GitHub says it can be merged."""
    number = _need_number(number, "pull request")
    target = github.repo_of(repo, folder, number=number, kind="pr")
    with github.session() as gh:
        pr = gh.get(f"/repos/{target}/pulls/{number}")
        sha = str((pr.get("head") or {}).get("sha") or "")
        checks = checks_of(gh, target, sha) if sha else {"passed": 0, "failed": 0, "pending": 0,
                                                         "failing": []}  # fmt: skip
        reviews = reviews_of(gh, target, number)
        files = gh.get(f"/repos/{target}/pulls/{number}/files", {"per_page": FILES_SHOWN},
                       shape=list)  # fmt: skip
        private = gh.private(target)
    patch = _redact("\n".join(f"--- {f.get('filename')}\n{f.get('patch') or '(binary or large)'}"
                              for f in files if isinstance(f, dict)))[:PATCH_CHARS]  # fmt: skip
    title = " ".join(str(pr.get("title") or "").split())[:200]
    author = str((pr.get("user") or {}).get("login") or "?")
    head, base = (pr.get("head") or {}).get("ref"), (pr.get("base") or {}).get("ref")
    if pr.get("merged"):
        state = f"merged {_ago(pr.get('merged_at'))}".strip()
    elif pr.get("state") == "closed":
        state = "closed without merging"
    else:
        state = "a draft" if pr.get("draft") else "open"
    said = [f"Pull request #{number} on {target}, \"{title}\" by {author}: {state}, from {head} "
            f"into {base}."]  # fmt: skip
    said.append(f"{_plural(int(pr.get('commits') or 0), 'commit')}, "
                f"{_plural(int(pr.get('changed_files') or 0), 'file')} changed "
                f"(+{pr.get('additions') or 0} -{pr.get('deletions') or 0}).")  # fmt: skip
    if pr.get("state") == "open":
        said.append(_checks_words(checks))
        approved = sorted(login for login, s in reviews.items() if s == "APPROVED")
        changes = sorted(login for login, s in reviews.items() if s == "CHANGES_REQUESTED")
        if approved or changes:
            parts = ([f"approved by {', '.join(approved)}"] if approved else []) + (
                [f"changes requested by {', '.join(changes)}"] if changes else [])  # fmt: skip
            said.append("Reviews: " + "; ".join(parts) + ".")
        else:
            said.append("No reviews yet.")
        waiting = [str(r.get("login")) for r in pr.get("requested_reviewers") or []
                   if isinstance(r, dict)]  # fmt: skip
        if waiting:
            said.append(f"Waiting on {', '.join(waiting)} to review.")
        merge = "draft" if pr.get("draft") else str(pr.get("mergeable_state") or "unknown")
        said.append(_MERGEABLE.get(merge, "GitHub is still working out whether it can be merged")
                    .capitalize() + ".")  # fmt: skip
    rows = [f"{f.get('filename')}: {f.get('status')} (+{f.get('additions', 0)} "
            f"-{f.get('deletions', 0)})" for f in files if isinstance(f, dict)]  # fmt: skip
    nxt = []
    if pr.get("state") == "open":
        on = f"pr {number} on {target}"  # the page has no folder in front: the repository is said
        nxt = [f"summarize {on}", f"comment on {on}: ...", f"checkout {on}"]  # fmt: skip
        if pr.get("draft"):
            nxt.insert(0, f"mark pr {number} as ready for review on {target}")
        elif str(pr.get("mergeable_state")) in ("clean", "has_hooks", "unstable"):
            nxt.insert(0, f"merge {on}")
    return {
        "said": " ".join(said), "repo": target, "number": number, "title": title,
        "url": _page(pr.get("html_url")), "state": str(pr.get("state") or ""),
        "draft": bool(pr.get("draft")), "merged": bool(pr.get("merged")),
        "head": head or "", "base": base or "", "head_sha": sha,
        "mergeable_state": str(pr.get("mergeable_state") or ""), "checks": checks,
        "reviews": reviews, "files": rows, "body": _clean(pr.get("body"), BODY_CHARS),
        "next": nxt, "patch": patch,
        # question 5: a private repository's code goes to the local model only (gh.pr_summarize)
        "_sensitivity": "HIGH" if private else "NORMAL",
    }  # fmt: skip


# ------------------------------------------------------------------ issues
def _issue_row(item: dict[str, Any], repo: str = "") -> dict[str, Any]:
    where = repo or str(item.get("repository_url") or "").removeprefix(f"{github.API}/repos/")
    labels = [str(lb.get("name")) for lb in item.get("labels") or [] if isinstance(lb, dict)]
    parts = [f"{where}#{item.get('number')}", f"by {(item.get('user') or {}).get('login') or '?'}"]
    if item.get("comments"):
        parts.append(_plural(int(item["comments"]), "comment"))
    if labels:
        parts.append("labels: " + ", ".join(labels[:5]))
    parts.append(f"updated {_date(item.get('updated_at'))}")
    return {"title": " ".join(str(item.get("title") or "").split())[:160],
            "url": _page(item.get("html_url")), "detail": "; ".join(parts)}  # fmt: skip


@_marked
def issues(asked: str = "", repo: str = "", folder: str = "", scope: str = "repo",
           labels: list[str] | None = None) -> dict[str, Any]:  # fmt: skip
    """Open issues: a repository's (by label too), or the ones assigned to, opened by or
    mentioning the owner (a token needed for those)."""
    if scope not in ("repo", "assigned", "created", "mentioned", "owned"):
        raise PreconditionError(f"{scope!r} is not which issues")
    lead = ""
    if scope == "repo" and github.named_repo(repo, folder) is None:
        # nothing names a repository (the page, the phone): the ones assigned to the owner
        if not github.token_stored():
            raise PreconditionError(github.ASK_REPO_OR_TOKEN)
        scope, lead = "assigned", github.ACROSS
    with github.session() as gh:
        if scope != "repo":
            if gh.token is None:
                raise PreconditionError("your own issues need a GitHub token: `vesper secrets set "
                                        "github_token` (fine-grained, read-only)")  # fmt: skip
            who = {"assigned": "assignee:@me", "created": "author:@me",
                   "mentioned": "mentions:@me", "owned": "user:@me"}[scope]  # fmt: skip
            query = f"is:issue is:open archived:false {who}"
            if labels:
                query += "".join(f' label:"{label}"' for label in labels)
            found = gh.get("/search/issues", {"q": query, "sort": "updated",
                                              "per_page": LIST_SHOWN})  # fmt: skip
            items = [i for i in found.get("items") or [] if isinstance(i, dict)]
            rows = [_issue_row(i) for i in items]
            target = ""
            what = {"assigned": "assigned to you", "created": "that you opened",
                    "mentioned": "that mention you",
                    "owned": "open on your repositories"}[scope]  # fmt: skip
        else:
            target = github.repo_of(repo, folder)
            params: dict[str, Any] = {"state": "open", "sort": "updated", "per_page": LIST_SHOWN}
            if labels:
                params["labels"] = ",".join(labels)
            items = gh.get(f"/repos/{target}/issues", params, shape=list)
            items = [i for i in items if isinstance(i, dict) and "pull_request" not in i]
            rows = [_issue_row(i, target) for i in items]
            what = f"open on {target}" + (f" labelled {', '.join(labels)}" if labels else "")
    listed = ": " + "; ".join(r["title"] for r in rows[:3]) + "." if rows else "."
    said = f"{lead}{_plural(len(rows), 'issue')} {what}{listed}"
    result = {"said": said, "repo": target, "scope": scope, "results": rows, "count": len(rows)}
    if scope != "repo":
        result["_sensitivity"] = "HIGH"  # the owner's own listing, whichever way it was asked
    return result


@_marked
def issue_read(asked: str = "", repo: str = "", folder: str = "", number: int = 0) -> dict:
    """One issue with its newest comments (or a pull request's conversation, if #N is one)."""
    number = _need_number(number, "issue")
    target = github.repo_of(repo, folder, number=number)
    with github.session() as gh:
        issue = gh.get(f"/repos/{target}/issues/{number}")
        comments = gh.get(f"/repos/{target}/issues/{number}/comments", {"per_page": 100},
                          shape=list) if issue.get("comments") else []  # fmt: skip
    kind = "pull request" if "pull_request" in issue else "issue"
    title = " ".join(str(issue.get("title") or "").split())[:200]
    author = str((issue.get("user") or {}).get("login") or "?")
    state = str(issue.get("state") or "")
    if state == "closed":
        reason = issue.get("state_reason")
        state = f"closed{' as ' + str(reason).replace('_', ' ') if reason else ''}"
    labels = [str(lb.get("name")) for lb in issue.get("labels") or [] if isinstance(lb, dict)]
    who = [str(a.get("login")) for a in issue.get("assignees") or [] if isinstance(a, dict)]
    said = f'{kind.capitalize()} #{number} on {target}, "{title}" by {author}: {state}.'
    if labels:
        said += f" Labels: {', '.join(labels)}."
    said += f" Assigned to {', '.join(who)}." if who else " Nobody is assigned."
    said += f" {_plural(int(issue.get('comments') or 0), 'comment')}."
    shown = [c for c in comments if isinstance(c, dict)][-COMMENTS_SHOWN:]
    rows = [f"{(c.get('user') or {}).get('login') or '?'} ({_date(c.get('created_at'))}): "
            f"{_clean(c.get('body'), COMMENT_CHARS)}" for c in shown]  # fmt: skip
    nxt = [f"comment on {'pr' if kind != 'issue' else 'issue'} {number} on {target}: ..."]
    nxt.append(
        f"{'reopen' if issue.get('state') == 'closed' else 'close'} issue {number} on {target}"
    )
    if not who:
        nxt.append(f"assign me to issue {number} on {target}")
    return {"said": said, "repo": target, "number": number, "kind": kind, "title": title,
            "url": _page(issue.get("html_url")), "state": str(issue.get("state") or ""),
            "labels": labels, "assignees": who, "body": _clean(issue.get("body"), BODY_CHARS),
            "comments": rows, "next": nxt}  # fmt: skip


@_marked
def search(asked: str = "", repo: str = "", folder: str = "", kind: str = "issues",
           query: str = "") -> dict[str, Any]:  # fmt: skip
    """Search GitHub's issues, pull requests or code (code needs a token: GitHub's own rule)."""
    words = " ".join((query or "").split())
    if not words:
        raise PreconditionError('say what to look for: "search github issues for memory leak"')
    scope = ""
    if repo or folder:
        scope = f" repo:{github.repo_of(repo, folder)}"
    with github.session() as gh:
        if kind == "code":
            if gh.token is None:
                raise PreconditionError(
                    "GitHub searches code only for a signed-in account: "
                    "`vesper secrets set github_token` (read-only)"
                )
            found = gh.get("/search/code", {"q": words + scope, "per_page": LIST_SHOWN})
            rows = [{"title": str(i.get("path") or ""), "url": _page(i.get("html_url")),
                     "detail": str((i.get("repository") or {}).get("full_name") or "")}
                    for i in found.get("items") or [] if isinstance(i, dict)]  # fmt: skip
        else:
            is_kind = "is:pr" if kind == "prs" else "is:issue"
            found = gh.get("/search/issues", {"q": f"{words} {is_kind}{scope}", "per_page":
                                              LIST_SHOWN})  # fmt: skip
            rows = [_issue_row(i) for i in found.get("items") or [] if isinstance(i, dict)]
    total = int(found.get("total_count") or len(rows))
    label = {"code": "code result", "prs": "pull request"}.get(kind, "issue")
    said = (f"{_plural(total, label)} on GitHub for \"{words}\"{scope.replace(' repo:', ' in ')}"
            + (f"; the first {len(rows)} shown." if total > len(rows) else "."))  # fmt: skip
    return {"said": said, "kind": kind, "query": words, "results": rows, "count": len(rows),
            "total": total}  # fmt: skip


# ------------------------------------------------------------------ Actions
@_marked
def workflows(asked: str = "", repo: str = "", folder: str = "") -> dict[str, Any]:
    """The repository's workflows, each with its newest run's state."""
    target = github.repo_of(repo, folder)
    with github.session() as gh:
        found = gh.get(f"/repos/{target}/actions/workflows", {"per_page": 100})
        runs = gh.get(f"/repos/{target}/actions/runs", {"per_page": 50}).get("workflow_runs") or []
    latest: dict[Any, dict[str, Any]] = {}
    for run in runs:
        if isinstance(run, dict) and run.get("workflow_id") not in latest:
            latest[run.get("workflow_id")] = run
    rows = []
    for flow in found.get("workflows") or []:
        if not isinstance(flow, dict):
            continue
        run = latest.get(flow.get("id"))
        detail = [str(flow.get("path") or ""), "enabled" if flow.get("state") == "active"
                  else str(flow.get("state") or "")]  # fmt: skip
        if run:
            detail.append(f"latest {github.run_state(run)} {_ago(run.get('updated_at'))}".strip())
        title = str(flow.get("name") or "")
        if title.startswith(".github/"):  # a workflow with no name: GitHub names it by its path
            title = Path(title).stem
        rows.append({"title": title, "url": _page(flow.get("html_url")),
                     "detail": "; ".join(d for d in detail if d)})  # fmt: skip
    said = (f"{_plural(len(rows), 'workflow')} on {target}: "
            + ", ".join(r["title"] for r in rows[:6]) + "." if rows
            else f"{target} has no GitHub Actions workflows.")  # fmt: skip
    return {
        "said": said,
        "repo": target,
        "results": rows,
        "count": len(rows),
        "next": [f"run the {rows[0]['title'].split()[0].lower()} workflow on {target}"]
        if rows
        else [],
    }


def _log_excerpt(text: str) -> tuple[list[str], bool]:
    """The lines that say what failed, with a line before and after; else the last lines."""
    lines = [re.sub(r"^\d{4}-\d\d-\d\dT[\d:.]+Z\s?", "", line).rstrip()
             for line in text.splitlines()]  # fmt: skip
    keep: list[int] = []
    for index, line in enumerate(lines):
        if _FAILURE.search(line) and not re.search(r"\b0 (?:failed|errors?)\b", line, re.I):
            keep += [index - 1, index, index + 1]
    chosen = sorted({i for i in keep if 0 <= i < len(lines)})
    if not chosen:
        return [_redact(line) for line in lines[-LOG_LINES:] if line.strip()], False
    picked = [_redact(lines[i]) for i in chosen if lines[i].strip()]
    return picked[-LOG_LINES:], True


@_marked
def ci_logs(asked: str = "", repo: str = "", folder: str = "", run: int = 0) -> dict[str, Any]:
    """What a failed run's failing job said: the error lines from its log (redacted). With no
    repository named (the page), the owner's most recently pushed repository whose default
    branch's checks failed (``ghaccount.failing_repo``), said by name."""
    target = github.named_repo(repo, folder)
    with github.session() as gh:
        if gh.token is None:
            raise PreconditionError(
                "GitHub hands out logs only to a signed-in account: `vesper "
                "secrets set github_token` (read-only, Actions: read)"
            )
        if target is None:
            from vesper.capabilities.tools import ghaccount

            target = ghaccount.failing_repo(gh)
            if target is None:
                return {"said": github.ACROSS + "no default branch of your repositories pushed "
                        "to lately has failing checks.", "repo": "", "lines": [], "url": "",
                        "_sensitivity": "HIGH"}  # fmt: skip
        if run:
            chosen = gh.get(f"/repos/{target}/actions/runs/{int(run)}")
        else:
            runs = github.latest_runs(gh, target, count=10)
            failed = [r for r in runs if r.get("conclusion") in ("failure", "timed_out")]
            if not failed:
                state = github.run_state(runs[0]) if runs else "none"
                return {"said": f"No failed run on {target} lately (the latest: {state}).",
                        "repo": target, "lines": [], "url": ""}  # fmt: skip
            chosen = failed[0]
        jobs = gh.get(f"/repos/{target}/actions/runs/{chosen['id']}/jobs", {"filter": "latest"})
        bad = [j for j in jobs.get("jobs") or [] if isinstance(j, dict)
               and j.get("conclusion") in ("failure", "timed_out")]  # fmt: skip
        if not bad:
            return {"said": f"The run {chosen.get('id')} on {target} has no failed job to read.",
                    "repo": target, "lines": [], "url": _page(chosen.get("html_url"))}  # fmt: skip
        job = bad[0]
        text = log_text(gh, target, int(job["id"]))
    lines, found = _log_excerpt(text)
    step = next((s.get("name") for s in job.get("steps") or []
                 if isinstance(s, dict) and s.get("conclusion") == "failure"), None)  # fmt: skip
    name = " ".join(str(job.get("name") or "a job").split())[:100]
    said = (f"{name} failed on {target}" + (f" at the step {step!r}" if step else "")
            + (". The lines that say why:" if found else ". Its last lines:"))  # fmt: skip
    return {"said": said, "repo": target, "job": name, "step": step or "", "lines": lines,
            "url": _page(job.get("html_url")),
            "next": [f"rerun the failed ci jobs on {target}"] if lines else []}  # fmt: skip


def log_text(gh: Any, repo: str, job_id: int) -> str:
    """A job's log, through GitHub's signed redirect (question 6), with no token sent there."""
    from urllib.parse import urlsplit

    from vesper.capabilities.tools import web

    url = f"{github.API}/repos/{repo}/actions/jobs/{job_id}/logs"
    probe = gh.client.request("GET", url, headers=gh._headers(gh.token), follow_redirects=False)
    host = (urlsplit(probe.headers.get("location", "")).hostname or "").lower()
    if probe.status_code >= 400:
        raise github.GitHubRefused(probe.status_code)
    if not _LOG_HOST.match(host):
        raise CapabilityError("GitHub kept the log somewhere vesper does not fetch from")
    return web.signed_text(gh.client, url, headers=gh._headers(gh.token), signed_hosts=(host,),
                           resolve=gh.resolve)  # fmt: skip


# ------------------------------------------------------------------ the owner's inbox
@_marked
def inbox(asked: str = "") -> dict[str, Any]:
    """What on GitHub waits on the owner: reviews asked of them, their open pull requests,
    issues assigned to them, and this week's mentions (searches; a token needed)."""
    with github.session() as gh:
        if gh.token is None:
            raise PreconditionError("your GitHub inbox needs a token: `vesper secrets set "
                                    "github_token` (fine-grained, read-only)")  # fmt: skip
        week = datetime.now(UTC).date().toordinal() - 7
        since = datetime.fromordinal(week).date().isoformat()
        asks = {
            "review": "is:pr is:open archived:false review-requested:@me",
            "mine": "is:pr is:open archived:false author:@me",
            "assigned": "is:issue is:open archived:false assignee:@me",
            "mentions": f"is:open archived:false mentions:@me updated:>={since}",
        }
        found = {name: [i for i in gh.get("/search/issues", {"q": q, "sort": "updated",
                                                             "per_page": 10}).get("items") or []
                        if isinstance(i, dict)] for name, q in asks.items()}  # fmt: skip
    rows = []
    for name, label in (("review", "waits for your review"), ("mine", "yours, open"),
                        ("assigned", "assigned to you"), ("mentions", "mentions you")):  # fmt: skip
        for item in found[name]:
            row = _issue_row(item)
            row["detail"] = f"{label}; {row['detail']}"
            rows.append(row)
    drafts = sum(1 for i in found["mine"] if i.get("draft"))
    said = (f"{_plural(len(found['review']), 'pull request')} wait for your review; you have "
            f"{len(found['mine'])} open ({drafts} draft{'s' if drafts != 1 else ''}); "
            f"{_plural(len(found['assigned']), 'issue')} assigned to you; "
            f"{_plural(len(found['mentions']), 'mention')} this week.")  # fmt: skip
    return {"said": said, "results": rows[:40], "count": len(rows),
            "counts": {k: len(v) for k, v in found.items()}}  # fmt: skip


@_marked
def security_alerts(asked: str = "", repo: str = "", folder: str = "") -> dict[str, Any]:
    """A repository's open Dependabot and secret-scanning alerts (never a secret's value)."""
    target = github.repo_of(repo, folder)
    rows: list[dict[str, Any]] = []
    unread: list[str] = []
    with github.session() as gh:
        if gh.token is None:
            raise PreconditionError("security alerts need a GitHub token with 'Dependabot alerts' "
                                    "and 'Secret scanning alerts' read")  # fmt: skip
        for kind, path in (("dependabot", "dependabot/alerts"),
                           ("secret scanning", "secret-scanning/alerts")):  # fmt: skip
            try:
                items = gh.get(f"/repos/{target}/{path}", {"state": "open", "per_page": 30},
                               shape=list)  # fmt: skip
            except PreconditionError:
                unread.append(kind)
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                if kind == "dependabot":
                    advisory = item.get("security_advisory") or {}
                    package = ((item.get("dependency") or {}).get("package") or {}).get("name")
                    rows.append({"title": f"{package}: {advisory.get('summary') or ''}"[:160],
                                 "url": _page(item.get("html_url")),
                                 "detail": f"dependabot; {advisory.get('severity') or '?'} "
                                           f"severity"})  # fmt: skip
                else:  # the value of a found secret is never read, kept or shown
                    rows.append(
                        {
                            "title": str(item.get("secret_type_display_name") or "a secret"),
                            "url": _page(item.get("html_url")),
                            "detail": "secret scanning; rotate it, then close the alert",
                        }
                    )
    said = f"{_plural(len(rows), 'open alert')} on {target}."
    if unread:
        said += (f" Not read: {', '.join(unread)} (not switched on for the repository, or the "
                 "token lacks the permission).")  # fmt: skip
    return {"said": said, "repo": target, "results": rows, "count": len(rows)}


# ------------------------------------------------------------------ what leaves
def read_egress(repo: str = "", folder: str = "", **_: object) -> list[tuple[str, str]]:
    return github.repo_egress(repo, folder)


def search_egress(query: str = "", repo: str = "", **_: object) -> list[tuple[str, str]]:
    return [(f'the words "{query}"' + (f" and {repo}" if repo else ""), github.HOST)]


def inbox_egress(**_: object) -> list[tuple[str, str]]:
    return [("searches for what names you, with your token", github.HOST)]


def review_egress(title: str = "", **_: object) -> list[tuple[str, str]]:
    """model.review_pr: the pull request's text and diff go to the model ladder, a public
    repository's only (a private one's reaches the local model alone: question 5)."""
    from vesper.core.model_registry import remote_hosts

    said = (
        f'the pull request "{title}": its description and diff (a public repository\'s '
        "only; a private one's stays on this machine)"
    )
    return [(said, ", ".join(remote_hosts()))]


# ------------------------------------------------------------------ the morning, and notices
def morning_line() -> str:
    """The morning briefing's GitHub sentence (2026-11-27): counts only, never a title (the
    briefing is spoken, and a title of a private repository is the owner's). "" without a token
    or when nothing waits."""
    with github.session() as gh:
        if gh.token is None:
            return ""
        asks = {"review": "is:pr is:open archived:false review-requested:@me",
                "assigned": "is:issue is:open archived:false assignee:@me"}  # fmt: skip
        counts = {name: int(gh.get("/search/issues", {"q": q, "per_page": 1}).get(
            "total_count") or 0) for name, q in asks.items()}  # fmt: skip
    said = []
    if counts["review"]:
        verb = "waits" if counts["review"] == 1 else "wait"
        said.append(f"{_plural(counts['review'], 'pull request')} {verb} for your review")
    if counts["assigned"]:
        verb = "is" if counts["assigned"] == 1 else "are"
        said.append(f"{_plural(counts['assigned'], 'issue')} {verb} assigned to you")
    return ("On GitHub, " + " and ".join(said) + ".") if said else ""


MY_PRS_CHECKED = 5  # the owner's newest open pull requests, looked at each round


def notices(now: float) -> list[dict[str, Any]]:
    """What the GitHub attention source says (``core/attention_sources``, off until the owner
    enables ``attention.github``): a review asked of the owner; and on their own newest open pull
    requests, an approval, changes requested, and checks that failed on the head commit. Each is
    keyed so it is said once (a new head commit is a new key). Repository and number only, never
    a title: a notice can reach the lock screen."""
    found: list[dict[str, Any]] = []
    with github.session() as gh:
        if gh.token is None:
            return []
        reviews = gh.get("/search/issues", {"q": "is:pr is:open archived:false "
                                            "review-requested:@me", "per_page": 10})  # fmt: skip
        for item in reviews.get("items") or []:
            if not isinstance(item, dict):
                continue
            repo = str(item.get("repository_url") or "").removeprefix(f"{github.API}/repos/")
            number = item.get("number")
            who = (item.get("user") or {}).get("login") or "someone"
            found.append(
                {
                    "key": f"github:review:{repo}#{number}",
                    "kind": "github.review",
                    "title": "A review is asked of you",
                    "body": f"{who} asks you to review pull request #{number} on {repo}.",
                }
            )
        mine = gh.get(
            "/search/issues",
            {
                "q": "is:pr is:open archived:false author:@me",
                "sort": "updated",
                "per_page": MY_PRS_CHECKED,
            },
        )
        for item in (mine.get("items") or [])[:MY_PRS_CHECKED]:
            if not isinstance(item, dict):
                continue
            repo = str(item.get("repository_url") or "").removeprefix(f"{github.API}/repos/")
            number = int(item.get("number") or 0)
            try:
                pr = gh.get(f"/repos/{repo}/pulls/{number}")
                verdicts = reviews_of(gh, repo, number)
                sha = str((pr.get("head") or {}).get("sha") or "")
                checks = checks_of(gh, repo, sha) if sha else {"failed": 0, "pending": 0}
            except (PreconditionError, CapabilityError):
                continue
            for login, state in sorted(verdicts.items()):
                if state == "APPROVED":
                    found.append({"key": f"github:approved:{repo}#{number}:{login}:{sha[:12]}",
                                  "kind": "github.approved", "title": "Your pull request is "
                                  "approved", "body": f"{login} approved pull request #{number} "
                                  f"on {repo}."})  # fmt: skip
                elif state == "CHANGES_REQUESTED":
                    found.append({"key": f"github:changes:{repo}#{number}:{login}:{sha[:12]}",
                                  "kind": "github.changes", "title": "Changes asked on your pull "
                                  "request", "body": f"{login} asked for changes on pull request "
                                  f"#{number} on {repo}."})  # fmt: skip
            if checks.get("failed") and not checks.get("pending"):
                found.append({"key": f"github:ci:{repo}#{number}:{sha[:12]}", "kind": "github.ci",
                              "title": "Checks failed on your pull request",
                              "body": f"Checks failed on pull request #{number} on {repo}. Say "
                                      f"'show the ci logs on {repo}'."})  # fmt: skip
    return found
