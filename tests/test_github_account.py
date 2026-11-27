"""The owner's whole GitHub account in one read (documents/github-tab.md): ``ghaccount`` against a
recorded GitHub GraphQL API (one MockTransport answering by the query's shape, every request
kept) and an in-memory vault with a stand-in token. Never GitHub itself.

The owner asked on the page "do i have any pr's in my github to merge" and got "say which
repository": these hold the answer across the account, what it says, and that it stays private."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

from fakes import InMemoryBackend
from vesper.capabilities.actions import ghwrite
from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import ghaccount, ghread, github
from vesper.safety.secrets import SecretsVault

TOKEN = "github_pat_" + "11ACCOUNT000000000000000_" + "a" * 50


def public(host, port):
    return ["93.184.216.34"]


def pr(repo, number, title, *, author="ada", draft=False, review=None, mergeable="MERGEABLE",
       state="CLEAN", checks="SUCCESS", permission="ADMIN"):  # fmt: skip
    return {"number": number, "title": title, "url": f"https://github.com/{repo}/pull/{number}",
            "isDraft": draft, "updatedAt": "2026-11-26T10:00:00Z", "additions": 12,
            "deletions": 3, "author": {"login": author},
            "repository": {"nameWithOwner": repo, "isPrivate": True,
                           "viewerPermission": permission},
            "reviewDecision": review, "mergeable": mergeable, "mergeStateStatus": state,
            "commits": {"nodes": [{"commit": {"oid": "f" * 40,
                                              "statusCheckRollup": {"state": checks}
                                              if checks else None}}]}}  # fmt: skip


def repo(name, *, pushed_days=1, checks="SUCCESS", archived=False):
    pushed = (datetime.now(UTC) - timedelta(days=pushed_days)).isoformat().replace("+00:00", "Z")
    return {"nameWithOwner": name, "description": "A tool", "url": f"https://github.com/{name}",
            "isPrivate": False, "isFork": False, "isArchived": archived, "pushedAt": pushed,
            "stargazerCount": 3, "primaryLanguage": {"name": "Python"},
            "pullRequests": {"totalCount": 2}, "issues": {"totalCount": 1},
            "defaultBranchRef": {"name": "main", "target": {
                "statusCheckRollup": {"state": checks} if checks else None}}}  # fmt: skip


class GraphQL:
    """GitHub's GraphQL endpoint, recorded: answers by which query was sent."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.on_mine = [pr("ada/tool", 7, "Add retries"),
                        pr("ada/tool", 8, "Rework the parser", mergeable="CONFLICTING",
                           state="DIRTY")]  # fmt: skip
        self.review = [pr("bob/lib", 9, "Fix the cache", author="bob")]
        self.authored = [pr("carol/app", 4, "Ml model", checks="FAILURE", permission="READ")]
        self.repos = [
            repo("ada/tool"),
            repo("ada/site", checks="FAILURE"),
            repo("ada/old", pushed_days=90),
            repo("ada/frozen", archived=True),
        ]
        self.numbered: dict[str, dict] = {}
        self.status = 200
        self.errors_only = False

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path != "/graphql" or request.method != "POST":
            return httpx.Response(404, json={"message": "Not Found"})
        if self.status != 200:
            return httpx.Response(self.status, json={"message": "Bad credentials"})
        if self.errors_only:
            return httpx.Response(200, json={"errors": [{"type": "FORBIDDEN", "message": "no"}]})
        query = json.loads(request.content)["query"]
        if "onMine:" in query:

            def found(nodes):
                return {"issueCount": len(nodes), "nodes": nodes}

            return httpx.Response(200, json={"data": {
                "viewer": {"login": "ada"}, "onMine": found(self.on_mine),
                "authored": found(self.authored), "review": found(self.review)}})  # fmt: skip
        if "issueOrPullRequest" in query:
            nodes = [{"nameWithOwner": name, "item": item} for name, item in self.numbered.items()]
            return httpx.Response(200, json={
                "data": {"viewer": {"repositories": {"nodes": nodes}},
                         "elsewhere": {"nodes": []}},
                "errors": [{"type": "NOT_FOUND", "message": "Could not resolve"}]})  # fmt: skip
        listing = {"totalCount": 32, "nodes": self.repos}
        return httpx.Response(
            200, json={"data": {"viewer": {"login": "ada", "repositories": listing}}}
        )


@pytest.fixture
def hub(monkeypatch):
    recorded = GraphQL()
    transport = httpx.MockTransport(recorded.handle)
    vault = SecretsVault(backend=InMemoryBackend())
    vault.set(github.VAULT_NAME, TOKEN)
    monkeypatch.setattr(github, "vault_factory", lambda: vault)
    monkeypatch.setattr(github, "client_factory", lambda: httpx.Client(transport=transport))
    monkeypatch.setattr(github, "resolver", public)
    monkeypatch.setattr("vesper.capabilities.tools.web._addresses", public)
    monkeypatch.setattr(github, "_in_front_repo", lambda: None)
    monkeypatch.setattr(github, "_active_project_folder", lambda: None)
    return recorded


@pytest.fixture
def no_token(hub, monkeypatch):
    monkeypatch.setattr(github, "vault_factory", lambda: SecretsVault(backend=InMemoryBackend()))
    return hub


def schema_problems(capability, result):
    from vesper.capabilities.registry import Registry
    from vesper.verify.checks.schema import output_matches_schema

    spec = Registry.load().get(capability)
    verdict = output_matches_schema(result, {}, SimpleNamespace(spec=spec))
    return "" if verdict.passed else verdict.detail


# ------------------------------------------------------------------ readiness, by rule
@pytest.mark.parametrize(
    ("fields", "ready", "why"),
    [
        ({}, True, "ready to merge"),
        ({"draft": True}, False, "it is a draft"),
        ({"mergeable": "CONFLICTING", "state": "DIRTY"}, False, "it has merge conflicts"),
        ({"review": "CHANGES_REQUESTED"}, False, "changes were requested"),
        ({"checks": "FAILURE"}, False, "its checks failed"),
        ({"checks": "PENDING"}, False, "its checks are still running"),
        ({"review": "REVIEW_REQUIRED"}, False, "it needs an approving review"),
        ({"state": "BEHIND"}, False, "its branch is behind the base branch"),
        ({"state": "BLOCKED"}, False, "the branch's rules block it"),
        ({"mergeable": "UNKNOWN", "state": "UNKNOWN"}, False, "GitHub is still working out"),
        ({"permission": "READ"}, False, "your account may not merge it"),
        ({"checks": None, "review": "APPROVED"}, True, "ready to merge"),
    ],
)
def test_whether_a_pull_request_can_be_merged_is_read_by_rule(fields, ready, why):
    found = ghaccount._pr(pr("ada/tool", 1, "t", **fields))
    assert ghaccount.readiness(found)[0] is ready
    assert ghaccount.readiness(found)[1].startswith(why)


# ------------------------------------------------------------------ pull requests
def test_the_owners_question_is_answered_across_the_account(hub):
    found = github.pull_requests(scope="account", asked="do i have any pr's in my github to merge")
    said = found["said"]
    assert said.startswith("On your repositories, 2 pull requests open; 1 is ready to merge: "
                           'ada/tool#7 "Add retries"; not yet: ada/tool#8')  # fmt: skip
    assert "(it has merge conflicts)" in said
    assert 'One of yours is open on another repository: carol/app#4 "Ml model"' in said
    assert '1 pull request waits for your review: bob/lib#9 "Fix the cache"' in said
    assert found["next"][0] == "merge pr 7 on ada/tool"
    assert found["counts"] == {"on_mine": 2, "review": 1, "authored": 1, "ready": 1}
    assert found["_sensitivity"] == "HIGH"  # the owner's own account: never a hosted model's
    assert schema_problems("gh.pull_requests", found) == ""
    sent = json.loads(hub.requests[0].content)
    assert sent["variables"]["onMine"] == "is:pr is:open archived:false user:@me"
    assert hub.requests[0].headers["authorization"] == f"Bearer {TOKEN}"
    assert len(hub.requests) == 1  # one query for all of it


def test_nothing_named_on_the_page_reads_the_account_and_says_so(hub):
    found = github.pull_requests(asked="do i have any new pr's on any repos")
    assert found["said"].startswith("No repository was named, so across your GitHub account: ")


def test_a_pull_request_in_two_lists_is_listed_once(hub):
    hub.review.append(hub.on_mine[0])
    found = ghaccount.pull_requests("account")
    keys = [(r["repo"], r["number"]) for r in found["results"]]
    assert len(keys) == len(set(keys)) == 4


def test_mine_are_the_ones_the_owner_opened_anywhere(hub):
    hub.on_mine[1]["author"] = {"login": "dan"}  # someone else's pull request on ada's repository
    found = ghaccount.pull_requests("mine")
    assert [r["number"] for r in found["results"]] == [7, 4]
    assert found["next"] == ["merge pr 7 on ada/tool"]


def test_nothing_open_says_so_plainly(hub):
    hub.on_mine, hub.review, hub.authored = [], [], []
    found = ghaccount.pull_requests("account")
    assert found["said"] == ("No pull request is open on your repositories. None waits for your "
                             "review.")  # fmt: skip
    assert found["results"] == [] and found["count"] == 0


def test_the_account_needs_a_token_and_says_how(no_token):
    with pytest.raises(PreconditionError, match="vesper secrets set github_token"):
        github.pull_requests(scope="account")
    with pytest.raises(PreconditionError, match="say which repository.*or store a read-only"):
        github.pull_requests()  # nothing named and no token: both ways out are said


def test_a_token_github_refuses_is_said(hub):
    hub.status = 401
    with pytest.raises(PreconditionError, match="GitHub refused your stored token"):
        github.pull_requests(scope="account")


def test_an_answer_with_no_data_is_a_failure_never_an_empty_listing(hub):
    hub.errors_only = True
    with pytest.raises(CapabilityError, match="FORBIDDEN"):
        github.pull_requests(scope="account")


# ------------------------------------------------------------------ checks and repositories
def test_ci_with_nothing_named_reads_every_recent_default_branch(hub):
    found = github.ci_status(asked="is ci green on all my repos")
    assert found["said"] == (
        "No repository was named, so across your GitHub account: the checks on the default "
        "branch of your 2 repositories pushed to in the last 30 days: 1 passing, 1 failing "
        "(ada/site)."
    )
    assert [r["title"] for r in found["runs"]] == ["ada/tool", "ada/site"]  # not old, not archived
    assert found["next"] == ["why did ci fail on ada/site"]
    assert schema_problems("gh.ci_status", found) == ""


def test_ci_logs_with_nothing_named_finds_the_failing_repository(hub, monkeypatch):
    asked = []
    monkeypatch.setattr(ghread, "log_text", lambda gh, r, job: asked.append(r) or "")
    monkeypatch.setattr(github, "latest_runs", lambda gh, r, count=10: asked.append(r) or [])
    found = ghread.ci_logs()
    assert asked == ["ada/site"] and "ada/site" in found["said"]


def test_the_owners_repositories_are_listed(hub):
    found = ghaccount.my_repos(asked="show my repos")
    assert found["said"].startswith(
        "You have 32 repositories on GitHub; the 4 most recently "
        "pushed are shown. The latest: ada/tool, ada/site, ada/old."
    )
    assert "Python; 3 stars; 2 open pull requests; 1 open issue; checks passed" in (
        found["results"][0]["detail"])  # fmt: skip
    assert found["next"] == ["show prs on ada/tool", "check ci on ada/tool"]
    assert schema_problems("gh.repos", found) == ""


# ------------------------------------------------------------------ a number, no repository
def test_a_number_said_alone_finds_the_one_repository_that_has_it(hub):
    hub.numbered = {"ada/tool": {"__typename": "PullRequest", "state": "OPEN"},
                    "ada/site": {"__typename": "PullRequest", "state": "MERGED"}}  # fmt: skip
    assert github.repo_of(number=134, kind="pr") == "ada/tool"  # the open one first
    assert ghwrite._repo("", "", 134, "pr") == "ada/tool"  # a merge's plan names it at the gate


def test_a_number_in_two_repositories_is_a_question_never_a_pick(hub):
    hub.numbered = {"ada/tool": {"__typename": "PullRequest", "state": "OPEN"},
                    "ada/site": {"__typename": "PullRequest", "state": "OPEN"}}  # fmt: skip
    with pytest.raises(PreconditionError, match="more than one of your repositories"):
        github.repo_of(number=5, kind="pr")


def test_an_issue_is_not_a_pull_request(hub):
    hub.numbered = {"ada/tool": {"__typename": "Issue", "state": "OPEN"}}
    with pytest.raises(PreconditionError, match="say which repository"):
        github.repo_of(number=5, kind="pr")
    assert github.repo_of(number=5) == "ada/tool"


def test_a_number_and_no_token_asks_for_the_repository(no_token):
    with pytest.raises(PreconditionError, match="say which repository"):
        github.repo_of(number=5, kind="pr")
