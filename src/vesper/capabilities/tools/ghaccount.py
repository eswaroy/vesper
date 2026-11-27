"""The owner's whole GitHub account in one read (2026-11-27, documents/github-tab.md).

The owner asked "do i have any pr's in my github to merge" on the page and got "say which
repository": every read then looked at one repository, and the page has no folder in front. Now
a read that names no repository, and the page's GitHub tab, read across the account with **one
GraphQL query each** (``github.Session.query``: the read token, POST to api.github.com/graphql
through ``web.request_json``, the egress gate, no redirect). GraphQL answers only a signed-in
account, so without a working token each says what to do.

What is read: the open pull requests on the owner's repositories, the ones they opened on other
repositories, and the ones waiting for their review, each with what GitHub says about merging it
(``readiness``: by rule, from GitHub's own fields, never a model); the owner's repositories
pushed most recently, with the checks on each default branch; and, for a number said with no
repository ("merge pr 134"), the one repository of theirs that has it.

Everything read is the owner's own account, so every result here is marked HIGH: kept on this
machine, never offered to a hosted model, withheld by the MCP server. Titles are other people's
words: shown, never followed.
"""

from datetime import UTC, date, datetime, timedelta
from typing import Any

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import github

PRS_READ = 30
REPOS_READ = 12  # the most recently pushed: 30 took 4.5 s live, the checks rollup costs
RECENT_DAYS = 30
SAID_SHOWN = 3
# The searches, all with the read token's own account as "@me" (GitHub resolves it).
SEARCHES = {
    "onMine": "is:pr is:open archived:false user:@me",
    "authored": "is:pr is:open archived:false author:@me -user:@me",
    "review": "is:pr is:open archived:false review-requested:@me",
}

_PR = """
fragment pr on PullRequest {
  number title url isDraft updatedAt additions deletions
  author { login }
  repository { nameWithOwner isPrivate viewerPermission }
  reviewDecision mergeable mergeStateStatus
  commits(last: 1) { nodes { commit { oid statusCheckRollup { state } } } }
}"""

PRS_QUERY = (
    """query($onMine: String!, $authored: String!, $review: String!, $n: Int!) {
  viewer { login }
  onMine: search(query: $onMine, type: ISSUE, first: $n) { issueCount nodes { ...pr } }
  authored: search(query: $authored, type: ISSUE, first: $n) { issueCount nodes { ...pr } }
  review: search(query: $review, type: ISSUE, first: $n) { issueCount nodes { ...pr } }
}"""
    + _PR
)

REPOS_QUERY = """query($n: Int!) {
  viewer { login repositories(first: $n, ownerAffiliations: [OWNER],
                              orderBy: {field: PUSHED_AT, direction: DESC}) {
    totalCount
    nodes {
      nameWithOwner description url isPrivate isFork isArchived pushedAt stargazerCount
      primaryLanguage { name }
      pullRequests(states: OPEN) { totalCount }
      issues(states: OPEN) { totalCount }
      defaultBranchRef { name target { ... on Commit { oid statusCheckRollup { state } } } }
    }
  } }
}"""

# The checks alone (gh.ci_status across the account): the full listing's counts made it 6 s live
CHECKS_QUERY = """query($n: Int!) {
  viewer { login repositories(first: $n, ownerAffiliations: [OWNER],
                              orderBy: {field: PUSHED_AT, direction: DESC}) {
    totalCount
    nodes { nameWithOwner url isPrivate isArchived pushedAt
            defaultBranchRef { name target { ... on Commit { statusCheckRollup { state } } } } }
  } }
}"""

NUMBERED_QUERY = """query($n: Int!, $q: String!) {
  viewer { repositories(first: 50, ownerAffiliations: [OWNER, COLLABORATOR, ORGANIZATION_MEMBER],
                        orderBy: {field: PUSHED_AT, direction: DESC}) {
    nodes { nameWithOwner item: issueOrPullRequest(number: $n) {
      __typename ... on PullRequest { state } ... on Issue { state } } }
  } }
  elsewhere: search(query: $q, type: ISSUE, first: 50) { nodes {
    __typename
    ... on PullRequest { number state repository { nameWithOwner } }
    ... on Issue { number state repository { nameWithOwner } } } }
}"""


# ------------------------------------------------------------------ small readers
def _words(value: Any, limit: int = 160) -> str:
    return " ".join(str(value or "").split())[:limit]


def _short(text: Any, limit: int) -> str:
    """In whole words, an ellipsis where it is cut."""
    words = _words(text, 4000)
    if len(words) <= limit:
        return words
    return words[:limit].rsplit(" ", 1)[0].rstrip(",.;:") + "…"


def _page(url: Any) -> str:
    url = str(url or "")
    return url if url.startswith("https://github.com/") else ""


def _plural(count: int, word: str, words: str = "") -> str:
    return f"{count} {word if count == 1 else (words or word + 's')}"


def _commit(node: dict[str, Any]) -> dict[str, Any]:
    nodes = ((node.get("commits") or {}).get("nodes") or []) if isinstance(node, dict) else []
    first = nodes[0] if nodes and isinstance(nodes[0], dict) else {}
    commit = first.get("commit")
    return commit if isinstance(commit, dict) else {}


def _rollup(commit: dict[str, Any]) -> str:
    rollup = commit.get("statusCheckRollup")
    return str(rollup.get("state") or "") if isinstance(rollup, dict) else ""


def _pr(node: Any) -> dict[str, Any] | None:
    if not isinstance(node, dict) or not isinstance(node.get("number"), int):
        return None
    repo = node.get("repository") if isinstance(node.get("repository"), dict) else {}
    commit = _commit(node)
    return {
        "repo": str(repo.get("nameWithOwner") or ""),
        "number": int(node["number"]),
        "title": _words(node.get("title")),
        "url": _page(node.get("url")),
        "draft": bool(node.get("isDraft")),
        "updated": str(node.get("updatedAt") or "")[:10],
        "author": str((node.get("author") or {}).get("login") or "?"),
        "private": bool(repo.get("isPrivate", True)),
        "permission": str(repo.get("viewerPermission") or ""),
        "review": str(node.get("reviewDecision") or ""),
        "mergeable": str(node.get("mergeable") or ""),
        "merge_state": str(node.get("mergeStateStatus") or ""),
        "checks": _rollup(commit),
        "head_sha": str(commit.get("oid") or ""),
        "additions": int(node.get("additions") or 0),
        "deletions": int(node.get("deletions") or 0),
    }


CHECKS_WORDS = {"SUCCESS": "checks passed", "FAILURE": "checks failed", "ERROR": "checks failed",
                "PENDING": "checks running", "EXPECTED": "checks waiting to start",
                "": "no checks"}  # fmt: skip
REVIEW_WORDS = {"APPROVED": "approved", "CHANGES_REQUESTED": "changes requested",
                "REVIEW_REQUIRED": "review required", "": "no review required"}  # fmt: skip
_MAY_MERGE = ("ADMIN", "MAINTAIN", "WRITE")


def readiness(pr: dict[str, Any]) -> tuple[bool, str]:
    """Whether a pull request can be merged now, and if not, the first reason, by rule from
    GitHub's own fields (the order is what the owner would fix first)."""
    if pr["draft"]:
        return False, "it is a draft"
    if pr["mergeable"] == "CONFLICTING" or pr["merge_state"] == "DIRTY":
        return False, "it has merge conflicts"
    if pr["review"] == "CHANGES_REQUESTED":
        return False, "changes were requested"
    if pr["checks"] in ("FAILURE", "ERROR"):
        return False, "its checks failed"
    if pr["checks"] in ("PENDING", "EXPECTED"):
        return False, "its checks are still running"
    if pr["review"] == "REVIEW_REQUIRED":
        return False, "it needs an approving review"
    if pr["merge_state"] == "BEHIND":
        return False, "its branch is behind the base branch"
    if pr["merge_state"] == "BLOCKED":
        return False, "the branch's rules block it"
    if pr["mergeable"] == "UNKNOWN" or pr["merge_state"] == "UNKNOWN":
        return False, "GitHub is still working out whether it can be merged"
    if pr["permission"] and pr["permission"] not in _MAY_MERGE:
        return False, "your account may not merge it"
    return True, "ready to merge"


# ------------------------------------------------------------------ pull requests
def overview(gh: Any, shown: int = PRS_READ) -> dict[str, Any]:
    """The account's open pull requests in one query: on the owner's repositories, theirs on
    other repositories, and the ones waiting for their review (each list whole; the "account"
    listing shows one in two lists once, ``_without``)."""
    data = gh.query(PRS_QUERY, {**SEARCHES, "n": shown})
    login = str((data.get("viewer") or {}).get("login") or "")
    lists: dict[str, list[dict[str, Any]]] = {}
    totals: dict[str, int] = {}
    for key, name in (("onMine", "on_mine"), ("review", "review"), ("authored", "authored")):
        found = data.get(key) if isinstance(data.get(key), dict) else {}
        totals[name] = int(found.get("issueCount") or 0)
        rows = []
        for node in found.get("nodes") or []:
            pr = _pr(node)
            if pr is None:
                continue
            pr["ready"], pr["why"] = readiness(pr)
            rows.append(pr)
        lists[name] = rows
    return {"login": login, **lists, "totals": totals}


def _without(rows: list[dict[str, Any]], *earlier: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``rows`` less the pull requests already in an earlier list (shown once, in the first)."""
    seen = {(p["repo"], p["number"]) for listing in earlier for p in listing}
    return [p for p in rows if (p["repo"], p["number"]) not in seen]


def _row(pr: dict[str, Any], where: str) -> dict[str, Any]:
    parts = [f"{pr['repo']}#{pr['number']}", where, pr["why"], f"by {pr['author']}"]
    parts.append(f"{CHECKS_WORDS.get(pr['checks'], 'checks: ' + pr['checks'].lower())}")
    if pr["updated"]:
        parts.append(f"updated {pr['updated']}")
    parts.append(f"+{pr['additions']} -{pr['deletions']}")
    return {"title": pr["title"], "url": pr["url"], "detail": "; ".join(parts),
            "repo": pr["repo"], "number": pr["number"], "ready": pr["ready"]}  # fmt: skip


def _named(pr: dict[str, Any]) -> str:
    return f'{pr["repo"]}#{pr["number"]} "{pr["title"][:70]}"'


def _on_mine_words(rows: list[dict[str, Any]], total: int) -> str:
    if not rows:
        return "No pull request is open on your repositories."
    ready = [p for p in rows if p["ready"]]
    waiting = [p for p in rows if not p["ready"]]
    said = f"On your repositories, {_plural(total, 'pull request')} open"
    if ready:
        said += (f"; {len(ready)} {'is' if len(ready) == 1 else 'are'} ready to merge: "
                 + "; ".join(_named(p) for p in ready[:SAID_SHOWN]))  # fmt: skip
    if waiting:
        said += ("; not yet: " if ready else ", none ready to merge: ") + "; ".join(
            f"{_named(p)} ({p['why']})" for p in waiting[:SAID_SHOWN])  # fmt: skip
    return said + "."


def _review_words(rows: list[dict[str, Any]], total: int) -> str:
    if not rows:
        return "None waits for your review."
    verb = "waits" if total == 1 else "wait"
    return (f"{_plural(total, 'pull request')} {verb} for your review: "
            + "; ".join(_named(p) for p in rows[:SAID_SHOWN]) + ".")  # fmt: skip


def _authored_words(rows: list[dict[str, Any]], total: int) -> str:
    if not rows:
        return ""
    lead = ("One of yours is open on another repository: " if total == 1
            else f"{total} of yours are open on other repositories: ")  # fmt: skip
    return lead + "; ".join(f"{_named(p)} ({p['why']})" for p in rows[:SAID_SHOWN]) + "."


def pull_requests(scope: str = "account", *, gh: Any = None, lead: str = "") -> dict[str, Any]:
    """``gh.pull_requests`` across the account: "account" (everything open that concerns the
    owner), "mine" (the ones they opened, anywhere), "review" (waiting for their review)."""
    if gh is None:
        with github.session() as opened:
            return pull_requests(scope, gh=opened, lead=lead)
    found = overview(gh)
    login, totals = found["login"], found["totals"]
    on_mine, review, authored = found["on_mine"], found["review"], found["authored"]
    if scope == "review":
        rows = [_row(p, "your review is asked") for p in review]
        said = _review_words(review, totals["review"])
        nxt = [f"summarize pr {p['number']} on {p['repo']}" for p in review[:2]]
    elif scope == "mine":
        own = [p for p in on_mine if p["author"] == login] + authored
        rows = [_row(p, "yours") for p in own]
        ready = [p for p in own if p["ready"]]
        if not own:
            said = "You have no pull request open."
        else:
            said = (f"You have {_plural(len(own), 'pull request')} open: " + "; ".join(
                f"{_named(p)} ({p['why']})" for p in own[:SAID_SHOWN]) + ".")  # fmt: skip
        nxt = [f"merge pr {p['number']} on {p['repo']}" for p in ready[:2]]
    else:
        review = _without(review, on_mine)
        authored = _without(authored, on_mine, review)
        rows = ([_row(p, "on your repository") for p in on_mine]
                + [_row(p, "your review is asked") for p in review]
                + [_row(p, "yours, on another repository") for p in authored])  # fmt: skip
        parts = [_on_mine_words(on_mine, totals["on_mine"]),
                 _authored_words(authored, totals["authored"]),
                 _review_words(review, totals["review"])]  # fmt: skip
        said = " ".join(p for p in parts if p)
        nxt = [f"merge pr {p['number']} on {p['repo']}" for p in on_mine if p["ready"]][:2]
        nxt += [f"summarize pr {p['number']} on {p['repo']}" for p in review[:1]]
        nxt += [f"read pr {p['number']} on {p['repo']}" for p in authored if not p["ready"]][:1]
    return {"scope": scope, "repo": "", "results": rows, "count": len(rows),
            "said": (lead + said).strip(), "next": nxt, "login": login,
            "counts": {"on_mine": totals["on_mine"], "review": totals["review"],
                       "authored": totals["authored"],
                       "ready": sum(1 for p in on_mine if p["ready"])},
            "_sensitivity": "HIGH"}  # fmt: skip


# ------------------------------------------------------------------ repositories and checks
def repositories(gh: Any, shown: int = REPOS_READ, *, checks_only: bool = False) -> dict:
    """The owner's repositories, the most recently pushed first, each with its default branch's
    checks (GitHub's rollup of the head commit), open pull requests and issues; with
    ``checks_only`` the lighter read of the checks alone (counts come back as 0)."""
    data = gh.query(CHECKS_QUERY if checks_only else REPOS_QUERY, {"n": shown})
    viewer = data.get("viewer") if isinstance(data.get("viewer"), dict) else {}
    listing = viewer.get("repositories") if isinstance(viewer.get("repositories"), dict) else {}
    rows = []
    for node in listing.get("nodes") or []:
        if not isinstance(node, dict) or not node.get("nameWithOwner"):
            continue
        branch = node.get("defaultBranchRef") if isinstance(node.get("defaultBranchRef"),
                                                            dict) else {}  # fmt: skip
        target = branch.get("target") if isinstance(branch.get("target"), dict) else {}
        rows.append({
            "repo": str(node["nameWithOwner"]),
            "about": _words(node.get("description"), 200),
            "url": _page(node.get("url")),
            "private": bool(node.get("isPrivate", True)),
            "fork": bool(node.get("isFork")),
            "archived": bool(node.get("isArchived")),
            "pushed": str(node.get("pushedAt") or ""),
            "stars": int(node.get("stargazerCount") or 0),
            "language": str((node.get("primaryLanguage") or {}).get("name") or ""),
            "prs": int((node.get("pullRequests") or {}).get("totalCount") or 0),
            "issues": int((node.get("issues") or {}).get("totalCount") or 0),
            "branch": str(branch.get("name") or ""),
            "checks": _rollup(target),
        })  # fmt: skip
    return {"login": str(viewer.get("login") or ""), "total": int(listing.get("totalCount") or 0),
            "repos": rows}  # fmt: skip


def _ago(stamp: str) -> str:
    try:
        then = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return ""
    minutes = int((datetime.now(UTC) - then).total_seconds() // 60)
    if minutes < 60:
        return f"{max(minutes, 0)} min ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // 1440} days ago"


@github.token_noted
def my_repos(asked: str = "") -> dict[str, Any]:
    """``gh.repos``: the owner's repositories, the most recently pushed first."""
    with github.session() as gh:
        if gh.token is None:
            raise PreconditionError(github.NEEDS_TOKEN)
        found = repositories(gh)
    rows = []
    for repo in found["repos"]:
        parts = [repo["repo"], "private" if repo["private"] else "public"]
        if repo["fork"]:
            parts.append("a fork")
        if repo["archived"]:
            parts.append("archived")
        if repo["language"]:
            parts.append(repo["language"])
        parts.append(f"{repo['stars']} stars")
        parts.append(_plural(repo["prs"], "open pull request"))
        parts.append(_plural(repo["issues"], "open issue"))
        parts.append(CHECKS_WORDS.get(repo["checks"], repo["checks"].lower()))
        if repo["pushed"]:
            parts.append(f"pushed {_ago(repo['pushed'])}".strip())
        rows.append({"title": repo["repo"] + (f": {repo['about']}" if repo["about"] else ""),
                     "url": repo["url"], "detail": "; ".join(parts)})  # fmt: skip
    total = found["total"]
    if not rows:
        said = "You have no repositories of your own on GitHub."
    else:
        names = ", ".join(r["repo"] for r in found["repos"][:SAID_SHOWN])
        said = (f"You have {_plural(total, 'repository', 'repositories')} on GitHub"
                + (f"; the {len(rows)} most recently pushed are shown" if total > len(rows) else "")
                + f". The latest: {names}.")  # fmt: skip
    first = found["repos"][0]["repo"] if found["repos"] else ""
    nxt = [f"show prs on {first}", f"check ci on {first}"] if first else []
    return {"said": said, "results": rows, "count": len(rows), "total": total, "next": nxt,
            "_sensitivity": "HIGH"}  # fmt: skip


def _recent(rows: list[dict[str, Any]], days: int = RECENT_DAYS) -> list[dict[str, Any]]:
    since = (datetime.now(UTC) - timedelta(days=days)).isoformat()[:19]
    return [r for r in rows if not r["archived"] and r["pushed"][:19] >= since]


def ci_everywhere(*, gh: Any = None, lead: str = "") -> dict[str, Any]:
    """``gh.ci_status`` with no repository named: the checks on the default branch of every
    repository the owner pushed to in the last 30 days."""
    if gh is None:
        with github.session() as opened:
            return ci_everywhere(gh=opened, lead=lead)
    recent = _recent(repositories(gh, checks_only=True)["repos"])
    if not recent:
        said = (lead + f"None of your repositories was pushed to in the last {RECENT_DAYS} "
                "days.").strip()  # fmt: skip
        return {"repo": "", "runs": [], "failed": [], "note": said, "said": said,
                "_sensitivity": "HIGH"}  # fmt: skip
    groups: dict[str, list[str]] = {"passing": [], "failing": [], "running": [], "none": []}
    rows = []
    for repo in recent:
        state = repo["checks"]
        key = ("passing" if state == "SUCCESS" else "failing" if state in ("FAILURE", "ERROR")
               else "running" if state in ("PENDING", "EXPECTED") else "none")  # fmt: skip
        groups[key].append(repo["repo"])
        rows.append({"title": repo["repo"], "url": repo["url"],
                     "detail": f"{repo['branch'] or 'default branch'}: "
                               f"{CHECKS_WORDS.get(state, state.lower())}; pushed "
                               f"{repo['pushed'][:10]}"})  # fmt: skip
    parts = []
    if groups["passing"]:
        parts.append(f"{len(groups['passing'])} passing")
    if groups["failing"]:
        parts.append(f"{len(groups['failing'])} failing ({', '.join(groups['failing'][:4])})")
    if groups["running"]:
        parts.append(f"{len(groups['running'])} running ({', '.join(groups['running'][:4])})")
    if groups["none"]:
        parts.append(f"{len(groups['none'])} without checks")
    count = _plural(len(recent), "repository", "repositories")
    said = (f"the checks on the default branch of your {count} pushed to in the last "
            f"{RECENT_DAYS} days: " + ", ".join(parts) + ".")  # fmt: skip
    nxt = [f"why did ci fail on {name}" for name in groups["failing"][:2]]
    said = (lead + said) if lead else said[0].upper() + said[1:]
    return {"repo": "", "runs": rows, "failed": groups["failing"], "note": said, "said": said,
            "next": nxt, "_sensitivity": "HIGH"}  # fmt: skip


def failing_repo(gh: Any) -> str | None:
    """The most recently pushed of the owner's repositories whose default branch's checks
    failed, for "why did ci fail" with no repository named; None when none failed."""
    for repo in _recent(repositories(gh, checks_only=True)["repos"]):
        if repo["checks"] in ("FAILURE", "ERROR"):
            return repo["repo"]
    return None


# ------------------------------------------------------------------ a number with no repository
def repo_with_number(number: int, kind: str = "any") -> str | None:
    """The one repository of the owner's (owned, a collaborator's, an organisation's; then the
    open items that involve them elsewhere) holding ``#number``: an open one before a closed
    one. Two or more are a question naming each; none (or no token) is None."""
    with github.session() as gh:
        if gh.token is None:
            return None
        query = "is:open involves:@me -user:@me" + (" is:pr" if kind == "pr" else "")
        try:
            data = gh.query(NUMBERED_QUERY, {"n": int(number), "q": query})
        except CapabilityError:
            return None
    wanted = ("PullRequest",) if kind == "pr" else ("PullRequest", "Issue")
    found: dict[str, str] = {}
    listing = ((data.get("viewer") or {}).get("repositories") or {}).get("nodes") or []
    for node in listing:
        item = node.get("item") if isinstance(node, dict) else None
        if isinstance(item, dict) and item.get("__typename") in wanted:
            found[str(node.get("nameWithOwner"))] = str(item.get("state") or "")
    for node in (data.get("elsewhere") or {}).get("nodes") or []:
        if (isinstance(node, dict) and node.get("number") == int(number)
                and node.get("__typename") in wanted):  # fmt: skip
            repo = str((node.get("repository") or {}).get("nameWithOwner") or "")
            if repo:
                found.setdefault(repo, str(node.get("state") or ""))
    open_ones = sorted(r for r, state in found.items() if state == "OPEN")
    candidates = open_ones or sorted(found)
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        what = "pull request" if kind == "pr" else "number"
        raise PreconditionError(
            f"{what} #{number} is on more than one of your repositories ("
            + ", ".join(candidates[:5])
            + f'): say which, "... #{number} on {candidates[0]}"'
        )
    return None


# ------------------------------------------------------------------ the owner's own activity
# 2026-11-27: "how many commits i did today and how many pr's i merged on github" was answered
# with a list of open pull requests. Commits come from GitHub's commit search (it sees the owner's
# private repositories; the contribution graph's own breakdown hides them as "restricted"), pull
# requests from the issue search, each over the period the words say, in the owner's own time.
COMMITS_PAGE = 100
COMMIT_PAGES = 10  # GitHub's search gives at most 1,000 results


def period(words: str, today: date | None = None) -> tuple[str, date, date]:
    """The period the words say, by rule: (how it is said, first day, last day), both whole local
    days; the last 30 days when they say none."""
    import re

    today = today or datetime.now().astimezone().date()
    text = (words or "").lower()
    monday = today - timedelta(days=today.weekday())
    if re.search(r"\btoday\b|\bso\s+far\s+today\b", text):
        return "today", today, today
    if re.search(r"\byesterday\b", text):
        day = today - timedelta(days=1)
        return "yesterday", day, day
    if re.search(r"\blast\s+week\b", text):
        return "last week", monday - timedelta(days=7), monday - timedelta(days=1)
    if re.search(r"\b(?:this|the)\s+week\b", text):
        return "this week", monday, today
    first = today.replace(day=1)
    if re.search(r"\blast\s+month\b", text):
        end = first - timedelta(days=1)
        return "last month", end.replace(day=1), end
    if re.search(r"\b(?:this|the)\s+month\b", text):
        return "this month", first, today
    if re.search(r"\b(?:this|the)\s+year\b", text):
        return "this year", today.replace(month=1, day=1), today
    found = re.search(r"\b(?:last|past)\s+(\d{1,3})\s+days?\b", text)
    if found and 0 < int(found.group(1)) <= 366:
        n = int(found.group(1))
        return f"in the last {n} days", today - timedelta(days=n - 1), today
    return "in the last 30 days", today - timedelta(days=29), today


def _bounds(first: date, last: date) -> str:
    """A search range of whole local days, with this machine's offset (GitHub reads UTC else)."""
    offset = datetime.now().astimezone().strftime("%z")
    offset = f"{offset[:3]}:{offset[3:]}"
    return f"{first.isoformat()}T00:00:00{offset}..{last.isoformat()}T23:59:59{offset}"


def commits_by_day(
    gh: Any, login: str, first: date, last: date, repo: str = ""
) -> tuple[dict[str, int], dict[str, int], int]:
    """The owner's commits GitHub's search finds between two days (default branches, private
    repositories too): per local day, per repository, and the total GitHub counts."""
    days: dict[str, int] = {}
    repos: dict[str, int] = {}
    total = 0
    only = f" repo:{repo}" if repo else ""
    for page in range(1, COMMIT_PAGES + 1):
        found = gh.get("/search/commits", {
            "q": f"author:{login} author-date:{_bounds(first, last)}{only}", "sort": "author-date",
            "order": "desc", "per_page": COMMITS_PAGE, "page": page})  # fmt: skip
        total = int(found.get("total_count") or 0)
        items = [i for i in found.get("items") or [] if isinstance(i, dict)]
        for item in items:
            stamp = str(((item.get("commit") or {}).get("author") or {}).get("date") or "")
            if stamp:
                days[stamp[:10]] = days.get(stamp[:10], 0) + 1  # the author's own day
            name = str((item.get("repository") or {}).get("full_name") or "")
            if name:
                repos[name] = repos.get(name, 0) + 1
        if len(items) < COMMITS_PAGE or page * COMMITS_PAGE >= total:
            break
    return days, repos, total


def _login(gh: Any) -> str:
    return str(gh.get("/user").get("login") or "")


@github.token_noted
def activity_report(asked: str = "", repo: str = "") -> dict[str, Any]:
    """``gh.activity``: how many commits the owner made and pull requests they opened and merged
    over a period, from GitHub's own searches; the repositories and merged titles listed."""
    label, first, last = period(asked)
    repo = (repo or "").strip().strip("/")
    if repo and not github._REPO.fullmatch(repo):  # noqa: SLF001 - one rule for owner/name
        raise PreconditionError(f"{repo} is not a repository written as owner/name")
    only = f" repo:{repo}" if repo else ""
    with github.session() as gh:
        if gh.token is None:
            raise PreconditionError(github.NEEDS_TOKEN)
        login = _login(gh)
        days, repos, commits = commits_by_day(gh, login, first, last, repo)
        merged = gh.get("/search/issues", {"q": f"is:pr is:merged author:@me merged:"
                                                f"{_bounds(first, last)}{only}", "per_page": 10,
                                           "sort": "updated"})  # fmt: skip
        created = f"is:pr author:@me created:{_bounds(first, last)}{only}"
        opened = gh.get("/search/issues", {"q": created, "per_page": 1})
    merged_n = int(merged.get("total_count") or 0)
    opened_n = int(opened.get("total_count") or 0)
    where = ", ".join(f"{name} {n}" for name, n in sorted(repos.items(), key=lambda kv: -kv[1])[:4])
    said = (f"{label[:1].upper()}{label[1:]}" + (f", on {repo}," if repo else "")
            + f" you made {_plural(commits, 'commit')}"
            + (f" ({where})" if where else "") + f", opened {_plural(opened_n, 'pull request')} "
            f"and merged {_plural(merged_n, 'pull request')}.")  # fmt: skip
    titles = [i for i in merged.get("items") or [] if isinstance(i, dict)]
    if titles:
        said += " Merged: " + "; ".join(
            f'{str(i.get("repository_url") or "").rsplit("/", 2)[-2]}/'
            f'{str(i.get("repository_url") or "").rsplit("/", 1)[-1]}#{i.get("number")} '
            f'"{_short(i.get("title"), 60)}"' for i in titles[:3]) + "."  # fmt: skip
    if commits > COMMITS_PAGE * COMMIT_PAGES:
        said += " (GitHub's search lists at most 1,000 commits: the repositories are from those.)"
    rows = [{"title": name, "url": f"https://github.com/{name}",
             "detail": f"{_plural(n, 'commit')} {label}"} for name, n in
            sorted(repos.items(), key=lambda kv: -kv[1])]  # fmt: skip
    for item in titles:
        repo = str(item.get("repository_url") or "").removeprefix(f"{github.API}/repos/")
        rows.append({"title": _words(item.get("title")), "url": _page(item.get("html_url")),
                     "detail": f"{repo}#{item.get('number')}; merged "
                               f"{str(item.get('closed_at') or '')[:10]}"})  # fmt: skip
    return {"said": said, "results": rows, "count": len(rows), "period": label,
            "counts": {"commits": commits, "opened": opened_n, "merged": merged_n},
            "days": days, "_sensitivity": "HIGH"}  # fmt: skip


def account_egress(**_: object) -> list[tuple[str, str]]:
    return [("searches for the pull requests and repositories that are yours, with your token",
             github.HOST)]  # fmt: skip
