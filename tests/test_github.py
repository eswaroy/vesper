"""GitHub, read only (2026-10-17, feature 4 of the engineer features): gh.ci_status, gh.ci_watch,
gh.pull_requests, gh.release_notes, repo.secrets_scan, and the CI alarm.

Never GitHub itself and never the owner's vault: a MockTransport answers by path, a vault in
memory holds a test token or none (conftest's never_the_owners_github)."""

import json
import re
from types import SimpleNamespace

import httpx
import pytest

from fakes import InMemoryBackend
from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import github
from vesper.core import alarms, ghwords, reposcan
from vesper.memory import ciwatch
from vesper.safety.secrets import SecretsVault

TOKEN = (
    "github_pat_"
    + "11ABCDEFG0123456789_"
    + "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUV"
)
FAKE_KEY = "sk-" + "proj" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"  # assembled: no key-shaped literal


def public(host, port):
    return ["93.184.216.34"]  # a public address; nothing is resolved for real


def run(run_id, status="completed", conclusion="success", name="tests", branch="main"):
    return {
        "id": run_id,
        "name": name,
        "display_title": f"commit {run_id}",
        "status": status,
        "conclusion": conclusion if status == "completed" else None,
        "head_branch": branch,
        "event": "push",
        "html_url": f"https://github.com/ada/tool/actions/runs/{run_id}",
        "updated_at": "2026-10-17T08:00:00Z",
        "run_started_at": "2026-10-17T07:55:00Z",
    }


class GitHub:
    """GitHub's API, recorded: answers by path, every request kept."""

    def __init__(self):
        self.runs = [run(3, conclusion="failure"), run(2), run(1)]
        self.jobs = {
            3: [
                {"name": "lint", "conclusion": "success", "steps": []},
                {
                    "name": "test (3.12)",
                    "conclusion": "failure",
                    "steps": [
                        {"name": "checkout", "conclusion": "success"},
                        {"name": "pytest", "conclusion": "failure"},
                    ],
                },
            ]
        }
        self.pulls = [
            {
                "number": 7,
                "title": "Add retries",
                "user": {"login": "ada"},
                "updated_at": "2026-10-16T10:00:00Z",
                "draft": False,
                "html_url": "https://github.com/ada/tool/pull/7",
            }
        ]
        self.search = [
            {
                "number": 9,
                "title": "Fix the parser",
                "user": {"login": "bob"},
                "repository_url": "https://api.github.com/repos/bob/lib",
                "updated_at": "2026-10-15T10:00:00Z",
                "html_url": "https://github.com/bob/lib/pull/9",
            }
        ]
        self.releases = {
            "v0.12.0": {
                "tag_name": "v0.12.0",
                "name": "v0.12.0",
                "body": "## Highlights\n- faster decoding\n- fewer bugs",
                "published_at": "2026-10-15T10:00:00Z",
                "html_url": "https://github.com/ada/tool/releases/tag/v0.12.0",
            }
        }
        self.status: dict[str, int] = {}
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        for pattern, status in self.status.items():
            if re.search(pattern, path):
                return httpx.Response(status, json={"message": "no"})
        if m := re.fullmatch(r"/repos/[^/]+/[^/]+/actions/runs/(\d+)/jobs", path):
            return httpx.Response(200, json={"jobs": self.jobs.get(int(m.group(1)), [])})
        if m := re.fullmatch(r"/repos/[^/]+/[^/]+/actions/runs/(\d+)", path):
            found = next((r for r in self.runs if r["id"] == int(m.group(1))), None)
            return httpx.Response(200, json=found) if found else httpx.Response(404, json={})
        if re.fullmatch(r"/repos/[^/]+/[^/]+/actions/runs", path):
            return httpx.Response(200, json={"workflow_runs": self.runs})
        if re.fullmatch(r"/repos/[^/]+/[^/]+/pulls", path):
            return httpx.Response(200, json=self.pulls)
        if path == "/search/issues":
            return httpx.Response(200, json={"items": self.search})
        if path == "/graphql":  # the account read (ghaccount): self.search as each search's nodes
            nodes = [{"number": i["number"], "title": i["title"], "url": i["html_url"],
                      "isDraft": False, "updatedAt": i["updated_at"], "additions": 1,
                      "deletions": 0, "author": i["user"],
                      "repository": {"nameWithOwner": i["repository_url"].split("/repos/")[1],
                                     "isPrivate": False, "viewerPermission": "WRITE"},
                      "reviewDecision": None, "mergeable": "MERGEABLE",
                      "mergeStateStatus": "CLEAN", "commits": {"nodes": []}}
                     for i in self.search]  # fmt: skip
            found = {"issueCount": len(nodes), "nodes": nodes}
            empty = {"issueCount": 0, "nodes": []}
            return httpx.Response(200, json={"data": {
                "viewer": {"login": "ada"}, "onMine": empty, "authored": found,
                "review": found}})  # fmt: skip
        if path.endswith("/releases/latest"):
            return httpx.Response(200, json=next(iter(self.releases.values())))
        if m := re.fullmatch(r"/repos/[^/]+/[^/]+/releases/tags/(.+)", path):
            found = self.releases.get(m.group(1))
            return httpx.Response(200, json=found) if found else httpx.Response(404, json={})
        return httpx.Response(404, json={})

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self.handle), follow_redirects=False)

    def headers(self):
        return [r.headers.get("authorization") for r in self.requests]


def vault(token=None):
    found = SecretsVault(InMemoryBackend())
    if token:
        found.set("github_token", token)
    return found


@pytest.fixture
def gh(monkeypatch):
    service = GitHub()
    monkeypatch.setattr(github, "client_factory", service.client)
    monkeypatch.setattr(github, "resolver", public)
    monkeypatch.setattr(github, "vault_factory", lambda: vault())
    return service


@pytest.fixture
def with_token(monkeypatch, gh):
    monkeypatch.setattr(github, "vault_factory", lambda: vault(TOKEN))
    return gh


def git(repo, *args):
    return reposcan.git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *args)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "tool"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_bytes(b"x = 1\n")
    git(root, "init", "--quiet")
    git(root, "add", "--all")
    git(root, "commit", "--quiet", "-m", "start")
    git(root, "remote", "add", "origin", "https://github.com/ada/tool.git")
    return root


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(
    ("words", "ci", "watch"),
    [
        ("is CI passing on huggingface/transformers", True, False),
        ("did the build pass on D:\\code\\app", True, False),
        ("why did CI fail on vllm-project/vllm", True, False),
        ("did the tests pass on my branch", True, False),
        ("tell me when CI finishes on pallets/flask", False, True),
        ("let me know when the build on D:\\code\\app is done", False, True),
        ("is the build of the deck done", False, False),
        ("are the tests passing", False, False),
        ("tell me when dinner is ready", False, False),
        ("tell me when ggml-org/llama.cpp has a new release", False, False),
    ],
)
def test_ci_and_watching_are_told_apart(words, ci, watch):
    assert (ghwords.ci_asked(words) is not None) is ci
    assert (ghwords.ci_watch_asked(words) is not None) is watch


@pytest.mark.parametrize(
    ("words", "listed", "scope"),
    [
        ("open pull requests on pallets/flask", True, "repo"),
        ("any new PRs on a/b", True, "repo"),
        ("what's waiting for my review", True, "review"),
        ("which PRs need my review", True, "review"),
        ("show me my open pull requests", True, "mine"),
        # 2026-11-27, the owner's own words on the page: across the account, never one repository
        ("do i have any pr's in my github to merge", True, "account"),
        ("do i have any new pr's on any repos", True, "account"),
        ("any pull requests on my repos", True, "account"),
        ("which prs can i merge", True, "account"),
        ("show all open prs across my repositories", True, "account"),
        ("any prs to merge on pallets/flask", True, "repo"),
        ("any prs for me to review", True, "review"),
        ("how do I open a pull request", False, None),
        ("create a pull request for my fix", False, None),
        ("review my pull request for bugs", False, None),
        ("open a PR on pallets/flask", False, None),
    ],
)
def test_a_listing_of_pull_requests_is_never_making_one(words, listed, scope):
    assert (ghwords.prs_asked(words) is not None) is listed
    if listed:
        assert ghwords.pr_scope(words) == scope


@pytest.mark.parametrize(
    ("words", "asked", "tag"),
    [
        ("release notes for vllm-project/vllm", True, None),
        ("what changed in vllm-project/vllm v0.12.0", True, "v0.12.0"),
        ("release notes for pallets/flask version 3.1", True, "3.1"),
        ("changelog of the latest ollama/ollama release", True, None),
        ("write release notes for my app", False, None),
        ("what's new in my research areas", False, None),
    ],
)
def test_release_notes_and_their_version(words, asked, tag):
    assert (ghwords.notes_asked(words) is not None) is asked
    assert ghwords.tag(words) == tag


@pytest.mark.parametrize(
    ("words", "scan", "branch"),
    [
        ("scan D:\\code\\app for leaked keys", True, None),
        ("are there api keys committed in D:\\code\\app", True, None),
        ("search D:\\code for password", False, None),
        ("check the weather for tomorrow", False, None),
        ("is ci passing on the dev branch of a/b", False, "dev"),
        ("is ci green on branch main", False, "main"),
        ("is ci passing on my branch", False, None),
    ],
)
def test_the_key_scan_and_the_branch(words, scan, branch):
    assert (ghwords.scan_asked(words) is not None) is scan
    assert ghwords.branch(words) == branch


# ------------------------------------------------------------------ which repository
def test_a_folder_is_its_origin_on_github(repo, tmp_path):
    assert github.repo_of(folder=str(repo / "src")) == "ada/tool"
    git(repo, "remote", "set-url", "origin", "git@github.com:ada/tool.git")
    assert github.origin_repo(str(repo)) == "ada/tool"
    git(repo, "remote", "set-url", "origin", "https://gitlab.com/ada/tool.git")
    with pytest.raises(PreconditionError, match="not a repository on github.com"):
        github.origin_repo(str(repo))
    with pytest.raises(PreconditionError, match="not a git repository"):
        github.origin_repo(str(tmp_path))
    with pytest.raises(PreconditionError, match="say which repository"):
        github.repo_of()
    with pytest.raises(PreconditionError, match="owner/name"):
        github.repo_of("not a repo")


# ------------------------------------------------------------------ CI
def test_the_latest_run_and_why_it_failed(gh):
    found = github.ci_status(repo="ada/tool")
    assert found["state"] == "failed" and found["failed"] == [
        "test (3.12): the step 'pytest' failed"
    ]
    assert found["note"].startswith("The latest run on ada/tool (tests, on main) failed.")
    assert [r["detail"].split(";")[0] for r in found["runs"]] == [
        "failed on main",
        "passed on main",
        "passed on main",
    ]
    assert gh.headers() == [None, None]  # no token stored: nothing sent but the request


def test_a_token_is_sent_as_a_header_and_never_shown(with_token):
    found = github.ci_status(repo="ada/tool")
    assert with_token.headers()[0] == f"Bearer {TOKEN}"
    assert TOKEN not in json.dumps(found)


def test_github_refusals_are_said_with_what_to_do(gh):
    gh.status[r"/actions/runs$"] = 403
    with pytest.raises(PreconditionError, match="60 requests an hour"):
        github.ci_status(repo="ada/tool")
    gh.status[r"/actions/runs$"] = 404
    with pytest.raises(PreconditionError, match="no such repository"):
        github.ci_status(repo="ada/tool")
    gh.status[r"/actions/runs$"] = 301
    with pytest.raises(CapabilityError, match="redirected"):  # never followed: a token stays home
        github.ci_status(repo="ada/tool")


def test_no_runs_is_said(gh):
    gh.runs = []
    assert github.ci_status(repo="ada/tool")["note"] == "ada/tool has no GitHub Actions runs."


def agent_run(run_id, status="completed"):
    """A run GitHub starts for its own agents (Copilot's sessions, Dependabot's updates): listed
    beside the workflow runs, with no workflow file in the repository."""
    return {
        **run(run_id, status=status, name="Copilot cloud agent"),
        "event": "dynamic",
        "path": "dynamic/copilot-swe-agent/copilot",
    }


def test_an_agent_s_session_is_not_ci(gh):
    """Found on vesper's own repository (2026-11-14): it has no workflow, and a Copilot session
    that ended well five weeks before was reported as "CI passed"."""
    gh.runs = [agent_run(9), agent_run(8)]
    found = github.ci_status(repo="ada/tool")
    assert found["runs"] == [] and "state" not in found
    assert found["note"] == (
        "ada/tool has no CI runs: the 2 runs GitHub lists are its own agents' sessions "
        "(Copilot cloud agent), not a workflow of the repository."
    )
    assert found["said"] == "ada/tool has no CI runs."


def test_ci_is_read_past_an_agent_s_newer_session(gh):
    gh.runs = [agent_run(9), run(3, conclusion="failure"), run(2)]
    found = github.ci_status(repo="ada/tool")
    assert found["state"] == "failed" and [r["run_id"] for r in found["runs"]] == [3, 2]
    assert found["note"].startswith("The latest run on ada/tool (tests, on main) failed.")


def test_an_old_latest_run_says_its_age(gh, monkeypatch):
    at = 1_792_224_000.0  # 2026-10-17 08:00:00 UTC, when the recorded runs were updated
    monkeypatch.setattr(github, "_now", lambda: at + 3 * 3600)
    assert "ago" not in github.ci_status(repo="ada/tool")["note"]  # today's run: nothing added
    monkeypatch.setattr(github, "_now", lambda: at + 34 * 86_400)
    found = github.ci_status(repo="ada/tool")
    assert found["note"].endswith("That run ended 34 days ago.") and found["said"] == found["note"]


def test_an_agent_s_session_is_never_watched(gh):
    gh.runs = [agent_run(9, status="in_progress"), run(4)]
    nothing = github.ci_watch(repo="ada/tool")
    assert nothing["watching"] == []
    assert nothing["said"].startswith("No run is going on ada/tool now; the latest passed")


# ------------------------------------------------------------------ watching a run
def test_a_run_going_is_watched_once(gh):
    gh.runs = [run(5, status="in_progress"), run(4)]
    first = github.ci_watch(repo="ada/tool")
    assert first["said"] == "I'll tell you when tests on ada/tool ends." and "watch_id" in first
    again = github.ci_watch(repo="ada/tool")
    assert again["said"].startswith("Already watching") and "watch_id" not in again
    gh.runs = [run(6)]
    nothing = github.ci_watch(repo="ada/tool")
    assert nothing["said"].startswith("No run is going on ada/tool now; the latest passed")


class Told:
    def __init__(self):
        self.shown, self.said, self.rows = [], [], []


def alarm(told, **kw):
    return alarms.GitHubCiAlarm(
        show=lambda t, s: told.shown.append(s),
        say=told.said.append,
        trace=told.rows.append,
        settings=lambda: {"enabled": True, "voice": True},
        session=github.session,
        **kw,
    )


def test_the_alarm_says_an_end_once_with_the_failed_jobs(gh):
    gh.runs = [run(3, status="in_progress")]
    github.ci_watch(repo="ada/tool")
    told = Told()
    assert alarm(told).check() == []  # still going: nothing said
    gh.runs = [run(3, conclusion="failure")]
    said = alarm(told).check()
    assert said == ["Tests on ada/tool on main failed. test (3.12): the step 'pytest' failed."]
    assert told.said == said and told.rows[0].executed == "maintenance.github_alert"
    assert "ada/tool" not in json.dumps(told.rows[0].params_json)  # the row is content-free
    assert alarm(Told()).check() == []  # claimed: another front door says nothing


def test_the_alarm_reads_nothing_without_a_watch_or_when_off(gh):
    told = Told()
    assert alarm(told).check() == [] and gh.requests == []
    gh.runs = [run(3, status="in_progress")]
    github.ci_watch(repo="ada/tool")
    quiet = alarms.GitHubCiAlarm(
        show=lambda t, s: None, settings=lambda: {"enabled": False, "voice": True}
    )
    before = len(gh.requests)
    assert quiet.check() == [] and len(gh.requests) == before


def test_a_watch_stops_by_itself_after_hours(gh):
    gh.runs = [run(3, status="in_progress")]
    github.ci_watch(repo="ada/tool")
    later = alarm(Told(), clock=lambda: 10**12)
    assert later.check() == [
        f"Tests on ada/tool on main was still going after "
        f"{ciwatch.MAX_HOURS} hours, so I stopped watching it."
    ]


def test_a_private_name_is_never_said(gh):
    with ciwatch.WatchStore() as store:
        store.watch(repo="ada/tool", run_id=3, workflow="deploy ada@example.com", branch="main")
    gh.runs = [run(3)]
    assert alarm(Told()).check() == ["A CI run you watched passed."]


# ------------------------------------------------------------------ pull requests
def test_a_repository_s_open_pull_requests(gh):
    found = github.pull_requests(repo="ada/tool")
    assert found["count"] == 1 and found["results"][0]["detail"].startswith("ada/tool#7; by ada")
    assert found["said"] == "1 pull request open on ada/tool: Add retries."


def test_my_review_queue_needs_a_token(gh, monkeypatch):
    with pytest.raises(PreconditionError, match="needs a token"):
        github.pull_requests(scope="review")
    monkeypatch.setattr(github, "vault_factory", lambda: vault(TOKEN))
    found = github.pull_requests(scope="review")
    assert found["results"][0]["detail"].startswith("bob/lib#9; your review is asked")
    sent = json.loads(gh.requests[-1].content)
    assert "review-requested:@me" in sent["variables"]["review"]
    assert gh.requests[-1].headers["authorization"] == f"Bearer {TOKEN}"
    mine = github.pull_requests(scope="mine")
    assert mine["said"].startswith("You have 1 pull request open: bob/lib#9")
    assert found["_sensitivity"] == mine["_sensitivity"] == "HIGH"  # the owner's own listing


def test_nothing_naming_a_repository_reads_across_the_account(with_token):
    # 2026-11-27, the owner on the page: "do i have any pr's in my github to merge" failed with
    # "say which repository"; the page has no folder in front
    found = github.pull_requests()
    assert found["said"].startswith("No repository was named, so across your GitHub account:")
    assert "No pull request is open on your repositories." in found["said"]


def test_nothing_naming_a_repository_and_no_token_says_both_ways(gh):
    with pytest.raises(PreconditionError, match="say which repository.*or store a read-only"):
        github.pull_requests()


# ------------------------------------------------------------------ release notes
def test_release_notes_by_version_or_the_latest(gh):
    latest = github.release_notes(repo="ada/tool")
    assert latest["release"] == "v0.12.0" and "faster decoding" in latest["notes"]
    assert latest["said"] == "ada/tool v0.12.0, released 2026-10-15. It opens: Highlights"
    named = github.release_notes(repo="ada/tool", tag="0.12.0")  # "v" tried when it is missing
    assert named["release"] == "v0.12.0"
    with pytest.raises(PreconditionError, match="no release named 9.9"):
        github.release_notes(repo="ada/tool", tag="9.9")


def test_long_notes_are_cut_with_a_word(gh):
    gh.releases["v0.12.0"]["body"] = "\n".join(f"- change {i}" for i in range(2000))
    notes = github.release_notes(repo="ada/tool")["notes"]
    assert len(notes) <= github.NOTES_CHARS + 60 and notes.endswith("the rest is on its page)")


# ------------------------------------------------------------------ the key scan
def test_the_scan_says_where_never_what(repo):
    (repo / "config.py").write_text(f'API_KEY = "{FAKE_KEY}"\n', encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_x.py").write_text(f'KEY = "{FAKE_KEY}"\n', encoding="utf-8")
    git(repo, "add", "--all")
    git(repo, "commit", "--quiet", "-m", "keys")
    found = github.secrets_scan(folder=str(repo / "src"))
    assert found["outside_tests"] >= 1 and found["in_tests"] >= 1
    assert found["findings"][0].startswith("config.py:1: looks like")
    assert FAKE_KEY not in json.dumps(found)
    from vesper.verify.checks.github import repo_scan_holds

    assert repo_scan_holds(found, {}, None).passed
    assert not repo_scan_holds({**found, "findings": [FAKE_KEY]}, {}, None).passed


def test_the_scan_needs_a_repository(tmp_path):
    with pytest.raises(PreconditionError, match="not in a git repository"):
        github.secrets_scan(folder=str(tmp_path))
    with pytest.raises(PreconditionError, match="say which repository"):
        github.secrets_scan(folder="")


# ------------------------------------------------------------------ the checks, forget, command
def test_the_checks(gh):
    from vesper.verify.checks.github import (
        gh_pulls_hold,
        gh_release_holds,
        gh_runs_hold,
        gh_watch_kept,
    )

    status = github.ci_status(repo="ada/tool")
    assert gh_runs_hold(status, {}, None).passed
    stray = {**status, "runs": [{"url": "https://github.com/eve/other/actions/runs/1"}]}
    assert not gh_runs_hold(stray, {}, None).passed
    pulls = github.pull_requests(repo="ada/tool")
    assert gh_pulls_hold(pulls, {}, None).passed
    assert not gh_pulls_hold({**pulls, "count": 5}, {}, None).passed
    notes = github.release_notes(repo="ada/tool")
    assert gh_release_holds(notes, {}, None).passed
    assert not gh_release_holds(
        {**notes, "url": "https://github.com/eve/x/releases/1"}, {}, None
    ).passed
    gh.runs = [run(8, status="in_progress")]
    watch = github.ci_watch(repo="ada/tool")
    assert gh_watch_kept(watch, {}, None).passed
    assert not gh_watch_kept({**watch, "watch_id": 999}, {}, None).passed


def test_forget_reaches_a_watch(gh):
    from vesper.safety.derived import remove_all, stores

    gh.runs = [run(8, status="in_progress")]
    watch = github.ci_watch(repo="ada/tool")
    assert remove_all(stores(), [json.dumps(watch)], None) == {"CI runs it watched": 1}
    with ciwatch.WatchStore() as store:
        assert store.all() == []


def test_the_command(capsys, gh, monkeypatch):
    from vesper.cli.main import main

    assert main(["github"]) == 0
    gh.runs = [run(8, status="in_progress")]
    github.ci_watch(repo="ada/tool")
    monkeypatch.setattr(github, "vault_factory", lambda: vault(TOKEN))
    assert main(["github"]) == 0
    assert main(["github", "alerts", "off", "--voice", "off"]) == 0
    out = capsys.readouterr().out
    assert "Reading: no token" in out and "Reading: a token is stored" in out
    assert "tests on ada/tool on main  [watching]" in out and TOKEN not in out
    assert alarms.read_github_alerts() == {"enabled": False, "voice": False}


def test_a_json_list_is_read_only_when_asked_for():
    from vesper.capabilities.tools import web

    def answer(request):
        return httpx.Response(200, json=[1, 2])

    client = httpx.Client(transport=httpx.MockTransport(answer))
    url = "https://api.github.com/repos/a/b/pulls"
    assert web.request_json(client, "GET", url, resolve=public, shape=list) == [1, 2]
    with pytest.raises(CapabilityError, match="unexpected answer"):
        web.request_json(client, "GET", url, resolve=public)


def test_the_specs_load_and_ask_nothing():
    from vesper.capabilities.registry import Registry

    registry = Registry.load()
    for capability in (
        "gh.ci_status",
        "gh.ci_watch",
        "gh.pull_requests",
        "gh.release_notes",
        "repo.secrets_scan",
    ):
        spec = registry.get(capability)
        assert str(spec.confirmation) in ("AUTO", "Confirmation.AUTO") and not spec.requires_secrets


def test_spoken_results(gh):
    from vesper.core.voice import spoken_result

    status = github.ci_status(repo="ada/tool")
    assert spoken_result(status) == status["said"]
    pulls = github.pull_requests(repo="ada/tool")
    assert spoken_result(pulls).startswith("I found 1. The first is Add retries")
    assert SimpleNamespace  # imported for the alarm's fakes in other tests
