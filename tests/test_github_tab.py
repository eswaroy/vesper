"""The page's GitHub tab (documents/github-tab.md; the owner chose board A, on the phone too, with
the activity calendar): api/githubview.py against a recorded GitHub (GraphQL and REST, every
request kept), and the page's script wired as the other views are. Never GitHub itself."""

import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from fakes import InMemoryBackend
from test_github_account import TOKEN, pr, public, repo
from vesper.api import githubview
from vesper.api.server import STATIC
from vesper.capabilities.tools import github
from vesper.core import gitwords, reposcan
from vesper.safety.secrets import SecretsVault


def calendar(days: int = 60, every: int = 3) -> dict:
    start = datetime.now(UTC).date() - timedelta(days=days - 1)
    week, weeks = [], []
    for n in range(days):
        day = start + timedelta(days=n)
        week.append({"date": day.isoformat(), "contributionCount": (n % every == 0) * (n % 7 + 1)})
        if len(week) == 7:
            weeks.append({"contributionDays": week})
            week = []
    if week:
        weeks.append({"contributionDays": week})
    return {"totalContributions": 99, "weeks": weeks}


def repo_node(name, **fields):
    node = repo(name, **fields)
    node["vulnerabilityAlerts"] = {"totalCount": 1 if name.endswith("site") else 0}
    target = node["defaultBranchRef"]["target"]
    target["history"] = {
        "nodes": [{"statusCheckRollup": {"state": s}} for s in ("SUCCESS", "FAILURE", "SUCCESS")]
    }
    return node


def issue(repo_name, number, title):
    return {
        "number": number,
        "title": title,
        "url": f"https://github.com/{repo_name}/issues/{number}",
        "updatedAt": "2026-11-26T10:00:00Z",
        "author": {"login": "bob"},
        "comments": {"totalCount": 2},
        "labels": {"nodes": [{"name": "bug"}]},
        "repository": {"nameWithOwner": repo_name, "isPrivate": False},
    }


class Hub:
    """GitHub, recorded: the tab's one GraphQL read, Actions' runs and workflows (REST)."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.on_mine = [
            pr("ada/tool", 7, "Add retries"),
            pr("ada/tool", 8, "Rework the parser", mergeable="CONFLICTING", state="DIRTY"),
            pr("ada/tool", 10, "Try caching", draft=True),
        ]
        self.review = [pr("bob/lib", 9, "Fix the cache", author="bob")]
        self.authored = [pr("carol/app", 4, "Ml model", checks="FAILURE", permission="READ")]
        self.assigned = [issue("ada/tool", 3, "Crash on empty input")]
        self.repos = [repo_node("ada/tool"), repo_node("ada/site", checks="FAILURE")]
        self.status = 200

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path == "/graphql":
            if self.status != 200:
                return httpx.Response(self.status, json={"message": "Bad credentials"})

            def found(nodes):
                return {"issueCount": len(nodes), "nodes": nodes}

            return httpx.Response(
                200,
                json={
                    "data": {
                        "viewer": {
                            "login": "ada",
                            "name": "Ada",
                            "contributionsCollection": {"contributionCalendar": calendar()},
                            "repositories": {"totalCount": 32, "nodes": self.repos},
                        },
                        "onMine": found(self.on_mine),
                        "authored": found(self.authored),
                        "review": found(self.review),
                        "assigned": found(self.assigned),
                        "created": found([]),
                        "mentioned": found([]),
                        "merged": {"issueCount": 5},
                    }
                },
            )
        if path.endswith("/actions/runs"):
            name = path.split("/")[3]
            conclusion = "failure" if name == "site" else "success"
            return httpx.Response(
                200,
                json={
                    "workflow_runs": [
                        {
                            "id": 50 if name == "site" else 40,
                            "name": "tests",
                            "status": "completed",
                            "conclusion": conclusion,
                            "head_branch": "main",
                            "html_url": f"https://github.com/ada/{name}/actions/runs/1",
                            "updated_at": "2026-11-27T09:00:00Z",
                        }
                    ]
                },
            )
        if path.endswith("/actions/runs/50/jobs"):
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 77,
                            "name": "test (3.12)",
                            "conclusion": "failure",
                            "steps": [{"name": "pytest", "conclusion": "failure"}],
                        }
                    ]
                },
            )
        if path.endswith("/actions/jobs/77/logs"):
            return httpx.Response(
                302,
                headers={"location": "https://productionresultssa1.blob.core.windows.net/l?sig=x"},
            )
        if request.url.host != "api.github.com":
            return httpx.Response(200, content=b"FAILED tests/test_x.py::test_y - assert 1 == 2\n")
        if path.endswith("/actions/workflows"):
            return httpx.Response(
                200,
                json={
                    "workflows": [
                        {
                            "id": 1,
                            "name": "tests",
                            "state": "active",
                            "path": ".github/workflows/tests.yml",
                        }
                    ]
                },
            )
        return httpx.Response(404, json={"message": "Not Found"})


@pytest.fixture
def hub(monkeypatch):
    recorded = Hub()
    transport = httpx.MockTransport(recorded.handle)
    vault = SecretsVault(backend=InMemoryBackend())
    vault.set(github.VAULT_NAME, TOKEN)
    monkeypatch.setattr(github, "vault_factory", lambda: vault)
    monkeypatch.setattr(github, "client_factory", lambda: httpx.Client(transport=transport))
    monkeypatch.setattr(github, "resolver", public)
    monkeypatch.setattr("vesper.capabilities.tools.web._addresses", public)
    monkeypatch.setattr(githubview, "_folders", lambda: [])
    monkeypatch.setattr(githubview, "_commits_as", lambda: "ada")
    monkeypatch.setattr(
        githubview,
        "_notices",
        lambda: {"enabled": False, "command": "vesper triggers enable attention.github"},
    )
    return recorded


def everything(found) -> list[dict]:
    acts = [a for n in found["needs"] for a in n["actions"]]
    acts += [a for p in found["prs"] for a in p["actions"]]
    acts += [a for group in found["issues"].values() for i in group for a in i["actions"]]
    acts += [a for r in found["repos"] for a in r["actions"]]
    acts += [a for r in found["local"] for a in r["actions"]]
    return acts


# ------------------------------------------------------------------ what the tab shows
def test_the_tab_reads_the_account_once_and_says_what_needs_the_owner(hub):
    rows = []
    found = githubview.GitHubTab().read(record=rows.append)
    assert len(hub.requests) == 1  # one GraphQL query for every tab but Actions
    assert found["state"] == "ok" and found["login"] == "ada"
    assert found["tokens"] == {"read": "works", "write": False}
    assert found["counts"] == {
        "review": 1,
        "ready": 1,
        "failing": 1,
        "assigned": 1,
        "alerts": 1,
        "prs": 5,
        "issues": 1,
        "repos": 32,
    }
    kinds = [n["kind"] for n in found["needs"]]
    assert kinds == [
        "Review asked of you",
        "Checks failing on your PR",
        "Checks failing on main",
        "Ready to merge",
        "Merge conflicts",
        "Assigned to you",
    ]
    assert rows == [{"review": 1, "ready": 1, "failing": 1, "assigned": 1}]  # counts only
    assert found["_sensitivity"] == "HIGH"


def test_a_pull_requests_state_is_said_by_rule(hub):
    found = githubview.GitHubTab().read()
    by_number = {p["number"]: p for p in found["prs"]}
    assert (by_number[7]["merge"], by_number[7]["merge_tone"]) == ("✓ Ready to merge", "good")
    assert by_number[8]["merge"] == "Conflicts" and by_number[10]["merge"] == "Draft: not ready"
    assert by_number[9]["review"] == "Your review asked"
    assert [a["label"] for a in by_number[7]["actions"]] == ["Summarize", "Merge…"]
    assert [a["label"] for a in by_number[9]["actions"]] == ["Summarize", "Review…"]
    assert by_number[4]["group"] == "mine" and "Merge…" not in [
        a["label"] for a in by_number[4]["actions"]
    ]


def test_a_merge_not_yet_possible_is_a_button_that_says_why(hub):
    # 2026-11-27, the owner: "it's better to have a button merge also so that it will be easy"
    found = githubview.GitHubTab().read()
    by_number = {p["number"]: p for p in found["prs"]}
    ready = next(a for a in by_number[7]["actions"] if a["label"] == "Merge…")
    assert "disabled" not in ready
    blocked = next(a for a in by_number[8]["actions"] if a["label"] == "Merge…")
    assert blocked["disabled"].startswith("Not yet: ") and "onflict" in blocked["disabled"]
    script = (Path(STATIC) / "github.js").read_text(encoding="utf-8")
    assert "act.disabled" in script  # drawn disabled, the reason as its title


def test_what_to_say_next_is_buttons_that_ask_it():
    from vesper.capabilities.spec import SCHEMA_DISPLAYS

    assert "asks" in SCHEMA_DISPLAYS
    script = (Path(STATIC) / "app.js").read_text(encoding="utf-8")
    assert "function askChip" in script and "requestSubmit" in script


def test_every_button_is_words_vesper_reads_as_the_capability_meant(hub, tmp_path, monkeypatch):
    folder = tmp_path / "app"
    folder.mkdir()
    reposcan.git(folder, "init", "--quiet")
    monkeypatch.setattr(githubview, "_folders", lambda: [("app", str(folder))])
    found = githubview.GitHubTab().read()
    assert found["local"] and found["local"][0]["branch"]
    meant = {
        "Summarize": "gh.pr_summarize",
        "Merge…": "gh.pr_merge",
        "Show the log": "gh.ci_logs",
        "Re-run failed…": "gh.ci_rerun",
        "Why it failed": "gh.ci_status",
        "Read it": "gh.pr_read",
        "Read": "gh.issue_read",
        "Comment…": "gh.comment",
        "Close…": "gh.set_state",
        "Pull requests": "gh.pull_requests",
        "Issues": "gh.issues",
        "Checks": "gh.ci_status",
        "Release notes": "gh.release_notes",
        "Changes": "git.diff",
        "Commit…": "git.commit",
        "Commit and push…": "git.commit_and_push",
        "Ship as a PR…": "git.ship",
        "Pull": "git.pull",
        "Mark ready…": "gh.pr_update",
    }
    seen = set()
    for act in everything(found):
        words = act["words"]
        if act["kind"] == "fill":  # the owner finishes them: a message, a comment
            words = words.replace("''", "'fix the parser'") + (
                "" if "''" in act["words"] else "done"
            )
        if act["kind"] == "review":
            words = words.replace("review", "approve", 1)
            assert gitwords.capability(words) == "gh.pr_review", words
            continue
        assert gitwords.capability(words) == meant[act["label"]], (act["label"], words)
        seen.add(act["label"])
    assert {"Merge…", "Summarize", "Commit…", "Ship as a PR…", "Comment…"} <= seen


def test_review_offers_approve_changes_and_a_comment_in_vespers_words():
    script = (Path(STATIC) / "github.js").read_text(encoding="utf-8")
    for words in (
        "approve pr 9 on bob/lib",
        "request changes on pr 9 on bob/lib: add tests",
        "comment on pr 9 on bob/lib: thanks",
    ):
        assert gitwords.capability(words) in ("gh.pr_review", "gh.comment")
    assert "`approve ${on}`" in script and "`request changes on ${on}: `" in script


def test_the_phone_says_a_merge_is_the_laptops_and_never_reads_this_laptops_folders(
    hub, monkeypatch
):
    monkeypatch.setattr(githubview, "_folders", lambda: [("vesper", str(Path.cwd()))])
    found = githubview.GitHubTab().read(phone=True)
    labels = [a["label"] for p in found["prs"] for a in p["actions"]]
    assert "Merge on the laptop" in labels and "Merge…" not in labels
    assert found["local"] == [] and found["phone"] is True


def test_the_tab_is_read_at_most_once_a_minute_unless_refreshed(hub):
    tab = githubview.GitHubTab()
    tab.read()
    tab.read()
    assert len(hub.requests) == 1
    tab.read(fresh=True)
    assert len(hub.requests) == 2
    assert githubview.cached_counts() is None or "needs" in githubview.cached_counts()


def test_no_token_and_a_refused_token_are_said_and_nothing_is_read(hub, monkeypatch):
    monkeypatch.setattr(github, "vault_factory", lambda: SecretsVault(backend=InMemoryBackend()))
    found = githubview.GitHubTab().read()
    assert found["state"] == "no_token" and hub.requests == []
    monkeypatch.setattr(github, "vault_factory", lambda: _vault())
    hub.status = 401
    found = githubview.GitHubTab().read()
    assert found["state"] == "refused" and found["tokens"]["read"] == "refused"


def _vault():
    vault = SecretsVault(backend=InMemoryBackend())
    vault.set(github.VAULT_NAME, TOKEN)
    return vault


def test_the_actions_tab_reads_runs_the_failure_and_its_lines(hub):
    tab = githubview.GitHubTab()
    tab.read()
    found = tab.actions()
    assert [r["repo"] for r in found["runs"]] == ["ada/tool", "ada/site"]
    assert found["failed"]["repo"] == "ada/site" and found["failed"]["jobs"]
    assert any("assert 1 == 2" in line for line in found["failed"]["lines"])
    assert [a["label"] for a in found["failed"]["actions"]][1] == "Re-run the failed jobs…"
    for act in found["failed"]["actions"] + [w["action"] for w in found["workflows"]]:
        assert gitwords.capability(act["words"]) is not None, act["words"]


def test_the_activity_calendar_is_columns_of_seven_with_a_streak():
    today = date(2026, 11, 27)
    days = [
        {"date": (today - timedelta(days=n)).isoformat(), "contributionCount": c}
        for n, c in enumerate([0, 3, 2, 0, 5, 1])
    ]  # today 0: yesterday's streak stands
    found = githubview.activity(
        {"totalContributions": 11, "weeks": [{"contributionDays": list(reversed(days))}]},
        merged=2,
        today=today,
    )
    assert found["streak"] == 2 and found["merged_30"] == 2 and found["total"] == 11
    assert all(len(week) <= 7 for week in found["weeks"])
    levels = [c["level"] for week in found["weeks"] for c in week if c]
    assert levels[-1] == 0 and max(levels) == 4


# ------------------------------------------------------------------ the page
def _static(name: str) -> str:
    return (Path(STATIC) / name).read_text(encoding="utf-8")


def test_the_tab_is_a_view_in_the_work_group_and_its_script_is_loaded():
    assert 'github: { title: "GitHub", open: () => showGitHub() }' in _static("views.js")
    assert re.search(r'\["Work", \[[^\]]*"github"', _static("menu.js"))
    parts = _static("load.js")
    assert parts.index('"spaces"') < parts.index('"github"') < parts.index('"menu"')
    assert 'id="i-branch"' in _static("index.html")
    assert ".gh-page" in _static("style.css")


def test_a_github_change_is_asked_as_what_it_is_not_as_a_change_to_files():
    # 2026-11-27, seen over the GitHub tab: starring a repository asked "Make this change to your
    # files?"
    from types import SimpleNamespace

    from vesper.api.present import approval

    def gate(capability, *writes):
        return SimpleNamespace(capability=capability, writes=writes, acts=(), opens=(), sends=())

    assert approval(gate("gh.star", "star pallets/flask")) == (
        "Star pallets/flask on GitHub?",
        "Make the change",
        "Don't change it",
    )
    long = "merge pull request #134 into main on eswaroy/vesper (squash, at 866687f, the head read)"
    assert approval(gate("gh.pr_merge", long))[0] == "Make this change on GitHub?"
    assert approval(gate("git.switch", "switch to the branch dev"))[0] == (
        "Switch to the branch dev in your repository?"
    )
    assert approval(gate("fs.write_text", "change C:/x/notes.md: text"))[0] == "Change notes.md?"


def test_no_windows_path_in_the_pages_scripts_loses_its_backslashes():
    # 2026-11-27, seen on the phone-sized page: "D:\code\atlas" in a JS string showed as
    # "D:codeatlas" (\c and \a are escapes that drop the backslash)
    for script in Path(STATIC).glob("*.js"):
        text = script.read_text(encoding="utf-8")
        single = re.findall(r"[\"'`][^\"'`\n]*\b[A-Za-z]:\\(?!\\)[A-Za-z][^\"'`\n]*[\"'`]", text)
        assert not single, (script.name, single[:2])


def test_a_question_asked_from_a_page_is_shown_over_it_and_the_tab_hears_the_end():
    app = _static("app.js")
    assert 'document.body.classList.contains("paged")' in app[app.index("function placeSheet") :]
    assert "githubEnded(" in app[app.index("function showResult") :]
    script = _static("github.js")
    assert '"/api/request"' in script  # the request path itself: the gate asks there
    assert "innerHTML" not in script  # text from GitHub is always text
