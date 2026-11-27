"""The page's GitHub tab (2026-11-27, documents/github-tab.md; the owner chose mockup A, the
command centre, shown on the paired phone too, with the activity calendar).

What the tab shows is read here, never written: the owner's account in **one GraphQL query**
(``github.Session.query``: the read token, a query only) for the Overview, Pull requests, Issues
and Repositories; GitHub Actions' runs (REST, a few calls) only when the Actions tab opens; this
laptop's repositories with git's own reads (``core/gitrun``, no network); what vesper changed on
GitHub from the trace store and the undo journal. Read again at most once a minute unless the
owner presses Refresh; every read of GitHub writes one content-free trace row
(``maintenance.github_view``: counts, never a title).

**Nothing on the tab changes anything by itself.** Each button is the words of a request
("merge pr 7 on ada/tool") that the page sends through the request path, where the gate asks with
the exact change, exactly as typing them does; a token is typed at a terminal, a switch is a
command to copy. The tab's content is the owner's own account: HIGH, never offered to a model.
"""

import contextlib
import json
import re
import threading
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import CapabilityError, PreconditionError

CACHE_S = 60.0
COMMITS_CACHE_S = 600.0
SHOWN = 30
ISSUES_SHOWN = 20
CALENDAR_WEEKS = 26
RUNS_REPOS = 4  # the most recently pushed repositories whose Actions runs the tab reads
RUNS_EACH = 5

_ISSUE = """
fragment issue on Issue {
  number title url updatedAt
  author { login }
  comments { totalCount }
  labels(first: 5) { nodes { name } }
  repository { nameWithOwner isPrivate }
}"""

_REPO = """
fragment repo on Repository {
  nameWithOwner description url isPrivate isFork isArchived pushedAt stargazerCount
  primaryLanguage { name }
  pullRequests(states: OPEN) { totalCount }
  issues(states: OPEN) { totalCount }
  vulnerabilityAlerts(states: OPEN) { totalCount }
  defaultBranchRef { name target { ... on Commit {
    statusCheckRollup { state }
    history(first: 10) { nodes { statusCheckRollup { state } } }
  } } }
}"""


def dashboard_query() -> str:
    from vesper.capabilities.tools import ghaccount

    return (
        """query($onMine: String!, $authored: String!, $review: String!, $n: Int!,
                 $assigned: String!, $created: String!, $mentioned: String!, $merged: String!,
                 $i: Int!, $r: Int!) {
  viewer {
    login name
    contributionsCollection { contributionCalendar { totalContributions
      weeks { contributionDays { date contributionCount } } } }
    repositories(first: $r, ownerAffiliations: [OWNER],
                 orderBy: {field: PUSHED_AT, direction: DESC}) { totalCount nodes { ...repo } }
  }
  onMine: search(query: $onMine, type: ISSUE, first: $n) { issueCount nodes { ...pr } }
  authored: search(query: $authored, type: ISSUE, first: $n) { issueCount nodes { ...pr } }
  review: search(query: $review, type: ISSUE, first: $n) { issueCount nodes { ...pr } }
  assigned: search(query: $assigned, type: ISSUE, first: $i) { issueCount nodes { ...issue } }
  created: search(query: $created, type: ISSUE, first: $i) { issueCount nodes { ...issue } }
  mentioned: search(query: $mentioned, type: ISSUE, first: $i) { issueCount nodes { ...issue } }
  merged: search(query: $merged, type: ISSUE, first: 1) { issueCount }
}"""
        + ghaccount._PR  # noqa: SLF001 - the one fragment both reads share
        + _ISSUE
        + _REPO
    )


# ------------------------------------------------------------------ words and tones
GH_MARK = {"good": "✓", "bad": "✕", "cool": "›", "muted": "·", "warn": "!"}
TONES = {"good": "good", "bad": "bad", "warn": "warn", "cool": "cool", "muted": "muted"}
CHECKS = {
    "SUCCESS": ("✓ Passing", "good"),
    "FAILURE": ("✕ Failing", "bad"),
    "ERROR": ("✕ Failing", "bad"),
    "PENDING": ("› Running", "cool"),
    "EXPECTED": ("› Waiting", "cool"),
    "": ("No checks", "muted"),
}
REVIEW = {
    "APPROVED": ("✓ Approved", "good"),
    "CHANGES_REQUESTED": ("↺ Changes requested", "warn"),
    "REVIEW_REQUIRED": ("Review required", "warn"),
    "": ("No review required", "muted"),
}


def _ago(stamp: str, now: datetime | None = None) -> str:
    try:
        then = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return ""
    minutes = int(((now or datetime.now(UTC)) - then).total_seconds() // 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} min ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} h ago"
    if minutes < 60 * 24 * 60:
        return f"{minutes // 1440} days ago"
    return f"{minutes // (1440 * 30)} months ago"


def _page(url: Any) -> str:
    url = str(url or "")
    return url if url.startswith("https://github.com/") else ""


def _words(value: Any, limit: int = 160) -> str:
    return " ".join(str(value or "").split())[:limit]


def _about(text: Any, limit: int = 220) -> str:
    """A description in whole words, an ellipsis where it is cut."""
    words = _words(text, 4000)
    if len(words) <= limit:
        return words
    return words[:limit].rsplit(" ", 1)[0].rstrip(",.;:") + "…"


def _plural(count: int, word: str, words: str = "") -> str:
    return f"{count} {word if count == 1 else (words or word + 's')}"


def action(
    label: str, words: str, *, kind: str = "send", primary: bool = False, note: str = ""
) -> dict[str, Any]:
    """A button: ``send`` the words as a request (the gate asks for anything that changes), or
    ``fill`` the box with them for the owner to finish ("comment on pr 7 on ada/tool: ")."""
    return {"label": label, "words": words, "kind": kind, "primary": primary, "note": note}


# ------------------------------------------------------------------ pull requests
WHY_SHORT = {  # ghaccount.readiness's reasons, as a chip says them
    "it has merge conflicts": ("Conflicts", "bad"),
    "changes were requested": ("Changes requested", "bad"),
    "its checks failed": ("Checks failed", "bad"),
    "its checks are still running": ("Checks running", "cool"),
    "it needs an approving review": ("Needs a review", "warn"),
    "its branch is behind the base branch": ("Behind its base", "warn"),
    "the branch's rules block it": ("Blocked by rules", "bad"),
    "GitHub is still working out whether it can be merged": ("GitHub is checking", "cool"),
    "your account may not merge it": ("Not yours to merge", "muted"),
}


def _pr_view(pr: dict[str, Any], group: str, *, phone: bool) -> dict[str, Any]:
    review, review_tone = REVIEW.get(pr["review"], (pr["review"].title(), "muted"))
    checks, checks_tone = CHECKS.get(pr["checks"], (pr["checks"].title(), "muted"))
    if pr["draft"]:
        review, review_tone = "Draft", "muted"
    if group == "review":
        review, review_tone = "Your review asked", "warn"
    if pr["ready"]:
        merge, merge_tone = "✓ Ready to merge", "good"
    elif pr["draft"]:
        merge, merge_tone = "Draft: not ready", "muted"
    elif pr["why"] == "it has merge conflicts":
        merge, merge_tone = "Conflicts", "bad"
    else:  # why not yet, in a few words (2026-11-27: "Not yet" said nothing)
        merge, merge_tone = WHY_SHORT.get(pr["why"], ("Not yet", "muted"))
    on = f"pr {pr['number']} on {pr['repo']}"
    actions = [action("Summarize", f"summarize {on}")]
    may_merge = group != "review" and pr["permission"] in ("ADMIN", "MAINTAIN", "WRITE")
    if may_merge and not pr["draft"]:
        # Always there on a pull request the owner may merge (2026-11-27: "a merge button makes
        # it easy"): greyed with the reason until GitHub says it can merge. What cannot be taken
        # back is confirmed on the laptop only (api/remote.py): the phone's read says so (read()).
        merging = action("Merge…", f"merge {on}", primary=pr["ready"], note="laptop")
        if not pr["ready"]:
            merging["disabled"] = f"Not yet: {pr['why']}"
        actions.append(merging)
    if group == "review":
        actions.append(action("Review…", f"review {on}", kind="review", primary=True))
    if pr["draft"] and group != "review":
        actions.append(
            action("Mark ready…", f"mark pr {pr['number']} as ready for review on {pr['repo']}")
        )
    if pr["why"] == "its checks failed":
        actions.append(action("Why it failed", f"why did ci fail on {pr['repo']}"))
    return {
        "group": group,
        "title": pr["title"],
        "ref": f"{pr['repo']}#{pr['number']}",
        "repo": pr["repo"],
        "number": pr["number"],
        "by": pr["author"],
        "updated": _ago(pr["updated"] + "T00:00:00Z") if pr["updated"] else "",
        "diff": f"+{pr['additions']:,} −{pr['deletions']:,}",
        "url": pr["url"],
        "review": review,
        "review_tone": review_tone,
        "checks": checks,
        "checks_tone": checks_tone,
        "merge": merge,
        "merge_tone": merge_tone,
        "ready": pr["ready"],
        "draft": pr["draft"],
        "why": pr["why"],
        "actions": actions,
    }


def _issue_view(node: Any, group: str) -> dict[str, Any] | None:
    if not isinstance(node, dict) or not isinstance(node.get("number"), int):
        return None
    repo = str((node.get("repository") or {}).get("nameWithOwner") or "")
    number = int(node["number"])
    labels = [
        str(lb.get("name"))
        for lb in (node.get("labels") or {}).get("nodes") or []
        if isinstance(lb, dict) and lb.get("name")
    ]
    comments = int((node.get("comments") or {}).get("totalCount") or 0)
    on = f"issue {number} on {repo}"
    return {
        "group": group,
        "title": _words(node.get("title")),
        "ref": f"{repo}#{number}",
        "repo": repo,
        "number": number,
        "url": _page(node.get("url")),
        "detail": f"by {(node.get('author') or {}).get('login') or '?'} · "
        f"{_plural(comments, 'comment')} · updated {_ago(node.get('updatedAt') or '')}",
        "labels": labels[:4],
        "actions": [
            action("Read", f"read {on}"),
            action("Comment…", f"comment on {on}: ", kind="fill"),
            action("Close…", f"close {on}"),
        ],
    }


# ------------------------------------------------------------------ repositories, checks, activity
def _history(target: dict[str, Any]) -> list[str]:
    """The default branch's last commits' checks, oldest first: "y" passed, "n" failed, "r"
    running, "-" none."""
    marks = []
    for node in (target.get("history") or {}).get("nodes") or []:
        rollup = node.get("statusCheckRollup") if isinstance(node, dict) else None
        state = str(rollup.get("state") or "") if isinstance(rollup, dict) else ""
        marks.append(
            {"SUCCESS": "y", "FAILURE": "n", "ERROR": "n", "PENDING": "r", "EXPECTED": "r"}.get(
                state, "-"
            )
        )
    return list(reversed(marks))


def _repo_view(node: Any) -> dict[str, Any] | None:
    if not isinstance(node, dict) or not node.get("nameWithOwner"):
        return None
    branch = node.get("defaultBranchRef") if isinstance(node.get("defaultBranchRef"), dict) else {}
    target = branch.get("target") if isinstance(branch.get("target"), dict) else {}
    rollup = target.get("statusCheckRollup")
    state = str(rollup.get("state") or "") if isinstance(rollup, dict) else ""
    checks, tone = CHECKS.get(state, (state.title(), "muted"))
    alerts = node.get("vulnerabilityAlerts")
    name = str(node["nameWithOwner"])
    history = _history(target)
    return {
        "repo": name,
        "about": _about(node.get("description")),
        "url": _page(node.get("url")),
        "private": bool(node.get("isPrivate", True)),
        "fork": bool(node.get("isFork")),
        "archived": bool(node.get("isArchived")),
        "pushed": str(node.get("pushedAt") or ""),
        "pushed_ago": _ago(node.get("pushedAt") or ""),
        "stars": int(node.get("stargazerCount") or 0),
        "language": str((node.get("primaryLanguage") or {}).get("name") or ""),
        "prs": int((node.get("pullRequests") or {}).get("totalCount") or 0),
        "issues": int((node.get("issues") or {}).get("totalCount") or 0),
        "alerts": int(alerts.get("totalCount") or 0) if isinstance(alerts, dict) else None,
        "branch": str(branch.get("name") or ""),
        "state": state,
        "checks": checks,
        "checks_tone": tone,
        "history": history,
        "passed": f"{history.count('y')} of the last {len(history)} commits passed"
        if history
        else "no commits with checks",
        "actions": [
            action("Pull requests", f"show prs on {name}"),
            action("Issues", f"open issues on {name}"),
            action("Checks", f"check ci on {name}"),
            action("Release notes", f"release notes for {name}"),
        ],
    }


def activity(calendar: Any, merged: int, today: date | None = None) -> dict[str, Any]:
    """The last 26 weeks of contributions as levels 0-4 (GitHub's own quartiles are not given:
    the levels are this calendar's own, by rule), this week's count and the current streak."""
    days: list[tuple[str, int]] = []
    weeks = (calendar or {}).get("weeks") or [] if isinstance(calendar, dict) else []
    for week in weeks:
        for day in (week or {}).get("contributionDays") or []:
            if isinstance(day, dict) and day.get("date"):
                days.append((str(day["date"]), int(day.get("contributionCount") or 0)))
    today = today or datetime.now(UTC).date()
    days = [d for d in days if d[0] <= today.isoformat()]
    shown = days[-CALENDAR_WEEKS * 7 :]
    counts = sorted(c for _, c in shown if c)

    def level(count: int) -> int:
        if not count or not counts:
            return 0
        for n, cut in enumerate((0.25, 0.5, 0.75), start=1):
            if count <= counts[int(cut * (len(counts) - 1))]:
                return n
        return 4

    # columns of 7, Sunday first, as GitHub draws them; the first column padded
    padding = (date.fromisoformat(shown[0][0]).weekday() + 1) % 7 if shown else 0
    cells = [None] * padding + [{"date": d, "count": c, "level": level(c)} for d, c in shown]
    columns = [cells[i : i + 7] for i in range(0, len(cells), 7)]
    monday = today - timedelta(days=today.weekday())
    this_week = sum(c for d, c in days if d >= monday.isoformat())
    streak = 0
    for d, c in reversed(days):
        if c:
            streak += 1
        elif d != today.isoformat():  # today not yet contributed: the streak still stands
            break
    return {
        "weeks": columns,
        "this_week": this_week,
        "streak": streak,
        "merged_30": merged,
        "total": int((calendar or {}).get("totalContributions") or 0)
        if isinstance(calendar, dict)
        else 0,
    }


# ------------------------------------------------------------------ this laptop
def _folders() -> list[tuple[str, str]]:
    """The owner's projects' folders (memory/projects), and vesper's own repository."""
    from vesper.memory import projects

    folders: list[tuple[str, str]] = []
    with contextlib.suppress(Exception):
        store = projects.open_if_any(key=projects.store_key())
        if store is not None:
            with store:
                folders += [(p.name, p.root) for p in store.all() if p.root]
    own = Path(__file__).resolve().parents[3]
    if (own / ".git").exists():
        folders.append(("vesper", str(own)))
    return folders


def _local_repos() -> list[dict[str, Any]]:
    """Those folders that are git repositories: branch, how far from GitHub, what is changed
    (git's own reads; nothing leaves the machine)."""
    from vesper.core import gitrun

    seen: set[str] = set()
    rows = []
    for name, root in _folders():
        where = Path(root)
        key = str(where).lower()
        if key in seen or not where.is_dir():
            continue
        seen.add(key)
        try:
            out = gitrun.run(where, "status", "--porcelain=v1", "--branch", timeout=10)
        except Exception:  # noqa: BLE001, S112 - not a repository, or git cannot read it: left out
            continue
        lines = out.splitlines()
        head = lines[0][3:] if lines and lines[0].startswith("## ") else ""
        branch = head.split("...")[0].split(" ")[0] or "?"
        sync = "not on GitHub yet" if "..." not in head else "up to date with GitHub"
        if "[" in head:  # "[ahead 1, behind 2]", git's own words
            far = head[head.index("[") + 1 : head.rindex("]")]
            parts = []
            for word, said in (("ahead", "to push"), ("behind", "to pull")):
                found = re.search(rf"{word} (\d+)", far)
                if found:
                    parts.append(f"{_plural(int(found.group(1)), 'commit')} {said}")
            sync = ", ".join(parts) or far
        changed = [line for line in lines[1:] if line.strip()]
        untracked = sum(1 for line in changed if line.startswith("??"))
        modified = len(changed) - untracked
        parts = []
        if modified:
            parts.append(_plural(modified, "changed file"))
        if untracked:
            parts.append(_plural(untracked, "untracked file"))
        rows.append(
            {
                "name": name,
                "path": str(where),
                "branch": branch,
                "sync": sync,
                "changes": ", ".join(parts) or "nothing changed",
                "dirty": bool(modified),
                "actions": [
                    action("Changes", f"show my diff in {where}"),
                    action("Commit…", f"commit my changes in {where} as ''", kind="fill"),
                    action(
                        "Commit and push…",
                        f"commit and push my changes in {where} as ''",
                        kind="fill",
                    ),
                    action(
                        "Ship as a PR…",
                        f"commit, push and open a pull request in {where}",
                        primary=True,
                    ),
                    action("Pull", f"pull the latest changes in {where}"),
                ],
            }
        )
    return rows


# ------------------------------------------------------------------ the tab
class GitHubTab:
    """The tab's data, read at most once a minute (Refresh reads again)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._kept: dict[str, Any] | None = None
        self._at = 0.0
        self._actions: dict[str, Any] | None = None
        self._actions_at = 0.0

    def read(
        self, *, fresh: bool = False, phone: bool = False, record: Any = None, changed: Any = None
    ) -> dict[str, Any]:
        with self._lock:
            if fresh or self._kept is None or time.monotonic() - self._at > CACHE_S:
                self._kept = self._fetch(record)
                self._at = time.monotonic()
            found = json.loads(json.dumps(self._kept))  # each page gets its own copy
        found["read_ago"] = int(time.monotonic() - self._at)
        found["phone"] = phone
        found["local"] = [] if phone else _local_repos()  # this laptop's folders stay on it
        found["changed"] = changed() if changed is not None else []
        if phone:  # what cannot be taken back is said as the laptop's, on its button too
            for pr in found.get("prs", []):
                for act in pr["actions"]:
                    if act["note"] == "laptop":
                        act["label"] = "Merge on the laptop"
        return found

    def _fetch(self, record: Any) -> dict[str, Any]:
        from vesper.capabilities.tools import ghaccount, github
        from vesper.core.gitwords import PHRASES

        base: dict[str, Any] = {
            "read_at": time.time(),
            "state": "ok",
            "phrases": _phrases(),
            "all_phrases": [[g, list(p)] for g, p in PHRASES],
            "notices": _notices(),
        }
        with github.session() as gh:
            base["tokens"] = {
                "read": "stored" if gh.token is not None else "missing",
                "write": gh.can_write(),
            }
            base["commits_as"] = _commits_as()
            if gh.token is None:
                base["state"] = "no_token"
                return base
            since = (datetime.now(UTC) - timedelta(days=30)).date().isoformat()
            variables = {
                **ghaccount.SEARCHES,
                "n": SHOWN,
                "i": ISSUES_SHOWN,
                "r": ghaccount.REPOS_READ,
                "assigned": "is:issue is:open archived:false assignee:@me",
                "created": "is:issue is:open archived:false author:@me",
                "mentioned": "is:issue is:open archived:false mentions:@me",
                "merged": f"is:pr is:merged author:@me merged:>={since}",
            }
            try:
                data = gh.query(dashboard_query(), variables)
            except PreconditionError as error:
                refused = "refused" in str(error)
                base.update(state="refused" if refused else "error", error=str(error))
                base["tokens"]["read"] = "refused" if refused else base["tokens"]["read"]
                return base
            except CapabilityError as error:
                base.update(state="error", error=str(error))
                return base
        base["tokens"]["read"] = "works"
        found = self._shape(data)
        base.update(found)
        if record is not None:
            with contextlib.suppress(Exception):  # the tab shows either way
                record({k: base["counts"][k] for k in ("review", "ready", "failing", "assigned")})
        return base

    def _shape(self, data: dict[str, Any]) -> dict[str, Any]:
        from vesper.capabilities.tools import ghaccount

        viewer = data.get("viewer") if isinstance(data.get("viewer"), dict) else {}
        login = str(viewer.get("login") or "")
        lists: dict[str, list[dict[str, Any]]] = {}
        totals: dict[str, int] = {}
        for key in ("onMine", "review", "authored"):
            found = data.get(key) if isinstance(data.get(key), dict) else {}
            totals[key] = int(found.get("issueCount") or 0)
            rows = []
            for node in found.get("nodes") or []:
                pr = ghaccount._pr(node)  # noqa: SLF001 - one reader of a pull request
                if pr is not None:
                    pr["ready"], pr["why"] = ghaccount.readiness(pr)
                    rows.append(pr)
            lists[key] = rows
        review = ghaccount._without(lists["review"], lists["onMine"])  # noqa: SLF001
        own_here = [p for p in lists["onMine"] if p["author"] == login]
        others_here = [p for p in lists["onMine"] if p["author"] != login]
        prs = (
            [_pr_view(p, "review", phone=False) for p in review]
            + [_pr_view(p, "mine", phone=False) for p in own_here + lists["authored"]]
            + [_pr_view(p, "theirs", phone=False) for p in others_here]
        )
        issues = {}
        for key in ("assigned", "created", "mentioned"):
            found = data.get(key) if isinstance(data.get(key), dict) else {}
            issues[key] = [v for v in (_issue_view(n, key) for n in found.get("nodes") or []) if v]
        listing = viewer.get("repositories") if isinstance(viewer.get("repositories"), dict) else {}
        repos = [v for v in (_repo_view(n) for n in listing.get("nodes") or []) if v]
        since = (datetime.now(UTC) - timedelta(days=ghaccount.RECENT_DAYS)).isoformat()[:19]
        recent = [r for r in repos if not r["archived"] and r["pushed"][:19] >= since]
        failing = [r for r in recent if r["state"] in ("FAILURE", "ERROR")]
        alerts_known = [r["alerts"] for r in repos if r["alerts"] is not None]
        ready = [p for p in prs if p["ready"] and p["group"] != "review"]
        merged = int((data.get("merged") or {}).get("issueCount") or 0)
        calendar = (
            (viewer.get("contributionsCollection") or {}).get("contributionCalendar")
            if isinstance(viewer.get("contributionsCollection"), dict)
            else None
        )
        counts = {
            "review": len(review),
            "ready": len(ready),
            "failing": len(failing),
            "assigned": len(issues["assigned"]),
            "alerts": sum(alerts_known) if alerts_known else None,
            "prs": len(prs),
            "issues": len(issues["assigned"]),
            "repos": int(listing.get("totalCount") or len(repos)),
        }
        return {
            "login": login,
            "name": _words(viewer.get("name"), 80),
            "prs": prs,
            "issues": issues,
            "repos": repos,
            "ci": recent[:6],
            "counts": counts,
            "needs": _needs(prs, failing, issues["assigned"]),
            "activity": activity(calendar, merged),
            "_sensitivity": "HIGH",
        }

    def commits(self, *, fresh: bool = False) -> dict[str, Any]:
        """The owner's commits per day over the calendar's 26 weeks, for its hover (2026-11-27,
        the owner: "how many commits i did that day, just like GitHub"). GitHub's commit search
        sees private repositories, where the contribution graph's breakdown does not; up to ten
        requests, so read at most every ten minutes."""
        from vesper.capabilities.tools import ghaccount, github

        with self._lock:
            kept = getattr(self, "_commits", None)
            if fresh or kept is None or time.monotonic() - self._commits_at > COMMITS_CACHE_S:
                today = datetime.now().astimezone().date()
                first = today - timedelta(days=CALENDAR_WEEKS * 7 + 6)
                with github.session() as gh:
                    if gh.token is None:
                        return {"days": {}, "total": 0, "state": "no_token"}
                    days, _, total = ghaccount.commits_by_day(
                        gh, ghaccount._login(gh), first, today
                    )  # noqa: SLF001
                kept = {
                    "days": days,
                    "total": total,
                    "since": first.isoformat(),
                    "state": "ok",
                    "complete": total <= ghaccount.COMMITS_PAGE * ghaccount.COMMIT_PAGES,
                }
                self._commits, self._commits_at = kept, time.monotonic()
            return json.loads(json.dumps(kept))

    def actions(self, *, fresh: bool = False) -> dict[str, Any]:
        """The Actions tab: recent runs on the most recently pushed repositories, the newest
        failure with the lines that say why, and the workflows that can be started."""
        with self._lock:
            if fresh or self._actions is None or time.monotonic() - self._actions_at > CACHE_S:
                self._actions = _read_actions([r["repo"] for r in (self._kept or {}).get("ci", [])])
                self._actions_at = time.monotonic()
            return json.loads(json.dumps(self._actions))


def _needs(
    prs: list[dict[str, Any]], failing: list[dict[str, Any]], assigned: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """One list, the most urgent first: reviews asked of the owner, their pull requests whose
    checks failed, the default branches failing, their pull requests ready to merge, changes
    asked of them, then the issues assigned to them."""
    needs: list[dict[str, Any]] = []
    for pr in (p for p in prs if p["group"] == "review"):
        needs.append(
            {
                "kind": "Review asked of you",
                "tone": "warn",
                "mark": "!",
                "title": pr["title"],
                "ref": pr["ref"],
                "url": pr["url"],
                "detail": f"by {pr['by']} · {pr['updated']} · {pr['diff']}",
                "actions": pr["actions"],
            }
        )
    for pr in (p for p in prs if p["group"] == "mine" and p["why"] == "its checks failed"):
        needs.append(
            {
                "kind": "Checks failing on your PR",
                "tone": "bad",
                "mark": "✕",
                "title": pr["title"],
                "ref": pr["ref"],
                "url": pr["url"],
                "detail": pr["checks"],
                "actions": [
                    action("Show the log", f"show the ci logs on {pr['repo']}"),
                    action(
                        "Re-run failed…", f"rerun the failed ci jobs on {pr['repo']}", primary=True
                    ),
                ],
            }
        )
    for repo in failing:
        needs.append(
            {
                "kind": "Checks failing on " + (repo["branch"] or "the default branch"),
                "tone": "bad",
                "mark": "✕",
                "title": repo["repo"],
                "ref": repo["repo"],
                "url": repo["url"],
                "detail": f"{repo['passed']} · pushed {repo['pushed_ago']}",
                "actions": [
                    action("Why it failed", f"why did ci fail on {repo['repo']}"),
                    action(
                        "Re-run failed…",
                        f"rerun the failed ci jobs on {repo['repo']}",
                        primary=True,
                    ),
                ],
            }
        )
    for pr in (p for p in prs if p["group"] == "mine" and p["ready"]):
        needs.append(
            {
                "kind": "Ready to merge",
                "tone": "good",
                "mark": "✓",
                "title": pr["title"],
                "ref": pr["ref"],
                "url": pr["url"],
                "detail": f"{pr['checks']} · {pr['review']} · no conflict",
                "actions": pr["actions"],
            }
        )
    for pr in (p for p in prs if p["group"] == "mine" and p["why"] == "changes were requested"):
        needs.append(
            {
                "kind": "Changes requested",
                "tone": "warn",
                "mark": "↺",
                "title": pr["title"],
                "ref": pr["ref"],
                "url": pr["url"],
                "detail": f"updated {pr['updated']}",
                "actions": [action("Read it", f"read pr {pr['number']} on {pr['repo']}")],
            }
        )
    for pr in (p for p in prs if p["group"] == "mine" and p["why"] == "it has merge conflicts"):
        needs.append(
            {
                "kind": "Merge conflicts",
                "tone": "warn",
                "mark": "↯",
                "title": pr["title"],
                "ref": pr["ref"],
                "url": pr["url"],
                "detail": "resolve them on its branch",
                "actions": [action("Read it", f"read pr {pr['number']} on {pr['repo']}")],
            }
        )
    for issue in assigned[:5]:
        needs.append(
            {
                "kind": "Assigned to you",
                "tone": "cool",
                "mark": "○",
                "title": issue["title"],
                "ref": issue["ref"],
                "url": issue["url"],
                "detail": issue["detail"],
                "actions": issue["actions"][:2],
            }
        )
    return needs


def _read_actions(repos: list[str]) -> dict[str, Any]:
    from vesper.capabilities.tools import ghread, github

    runs: list[dict[str, Any]] = []
    failed: dict[str, Any] | None = None
    workflows: list[dict[str, Any]] = []
    with github.session() as gh:
        if gh.token is None:
            return {"runs": [], "failed": None, "workflows": [], "state": "no_token"}
        for repo in repos[:RUNS_REPOS]:
            try:
                listed = github.latest_runs(gh, repo, count=RUNS_EACH)
            except (PreconditionError, CapabilityError):
                continue
            for run in listed:
                state = github.run_state(run)
                tone = (
                    "good"
                    if run.get("conclusion") == "success"
                    else "bad"
                    if run.get("conclusion") in ("failure", "timed_out")
                    else "cool"
                    if run.get("status") != "completed"
                    else "muted"
                )
                runs.append(
                    {
                        "name": _words(run.get("name"), 80),
                        "repo": repo,
                        "branch": str(run.get("head_branch") or ""),
                        "state": f"{GH_MARK.get(tone, '·')} {state[:1].upper()}{state[1:]}",
                        "tone": tone,
                        "when": _ago(str(run.get("updated_at") or "")),
                        "at": str(run.get("updated_at") or ""),
                        "url": _page(run.get("html_url")),
                        "id": run.get("id"),
                    }
                )
                if failed is None and tone == "bad" and isinstance(run.get("id"), int):
                    failed = {
                        "repo": repo,
                        "name": _words(run.get("name"), 80),
                        "branch": str(run.get("head_branch") or ""),
                        "when": _ago(str(run.get("updated_at") or "")),
                        "url": _page(run.get("html_url")),
                        "jobs": github.failures(gh, repo, int(run["id"])),
                        "lines": github._error_lines(gh, repo, int(run["id"])),
                    }  # noqa: SLF001
        for repo in repos[:2]:
            try:
                found = gh.get(f"/repos/{repo}/actions/workflows", {"per_page": 20})
            except (PreconditionError, CapabilityError):
                continue
            for flow in found.get("workflows") or []:
                # only the repository's own workflows: GitHub's agents ("dynamic/...") are not one
                if (
                    isinstance(flow, dict)
                    and flow.get("state") == "active"
                    and str(flow.get("path") or "").startswith(".github/workflows/")
                ):
                    name = str(flow.get("name") or "")
                    if name.startswith(".github/"):
                        name = Path(name).stem
                    word = name.split()[0].lower() if name else "the"
                    workflows.append(
                        {
                            "name": name,
                            "repo": repo,
                            "action": action(
                                f"Run {name} on {repo}…", f"run the {word} workflow on {repo}"
                            ),
                        }
                    )
    runs.sort(key=lambda r: r["at"], reverse=True)
    if failed is not None:
        on = failed["repo"]
        failed["actions"] = [
            action("Show the whole log", f"show the ci logs on {on}"),
            action("Re-run the failed jobs…", f"rerun the failed ci jobs on {on}", primary=True),
            action("Tell me when it ends", f"tell me when ci finishes on {on}"),
            action("Cancel the run…", f"cancel the running ci on {on}"),
        ]
    del ghread  # imported for its log reader through github._error_lines
    return {"runs": runs[:15], "failed": failed, "workflows": workflows[:8], "state": "ok"}


TAB = GitHubTab()  # one per vesper ui: every page and the phone share what was read


def cached_counts() -> dict[str, Any] | None:
    """What the last read found, for the menu's line and the rail's note: never a read of
    GitHub (None before the tab was first opened, or when that read failed)."""
    kept = TAB._kept  # noqa: SLF001 - this module's own instance
    if not kept or kept.get("state") != "ok":
        return None
    return {"needs": len(kept.get("needs") or []), **(kept.get("counts") or {})}


def _phrases() -> list[str]:
    from vesper.core.gitwords import PHRASES

    wanted = (
        "do i have any prs to merge",
        "what's waiting for my review",
        "show my open prs",
        "check ci",
        "why did ci fail",
        "my issues",
        "show my repos",
        "what's happening on github",
    )
    every = {p for _, group in PHRASES for p in group}
    return [p for p in wanted if p in every]


def _notices() -> dict[str, Any]:
    enabled = False
    with contextlib.suppress(Exception):
        from vesper.triggers.store import TriggerStore

        enabled = TriggerStore().state("attention.github").enabled is True  # as the menu reads it
    return {
        "enabled": enabled,
        "command": "vesper triggers " + ("disable" if enabled else "enable") + " attention.github",
    }


def _commits_as() -> str:
    from vesper.core import gitrun

    with contextlib.suppress(Exception):
        return gitrun.identity()[0]
    return ""
