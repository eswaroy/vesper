"""core/gitwords: one grammar for every git and GitHub request (documents/github-expert.md).

It names exactly one capability and its values, by rule, or nothing. The negatives are requests
that look like git but are not (a meeting pushed, two PDFs merged, a decision committed to)."""

import pytest

from vesper.core import gitwords

CASES = [
    # local git: reading
    ("git status", "git.status", {}),
    ("what's changed in my repo", "git.status", {}),
    ("do I have any uncommitted changes", "git.status", {}),
    ("which branch am I on", "git.status", {}),
    ("is my branch behind origin", "git.status", {}),
    ("show my diff", "git.diff", {}),
    ("show the staged changes", "git.diff", {"staged": True}),
    ("what did I change in src/app.py", "git.diff", {"path": "src/app.py"}),
    ("diff against main", "git.diff", {"against": "main"}),
    ("show the last 5 commits", "git.log", {"count": 5}),
    ("git log", "git.log", {}),
    ("commit history of readme.md", "git.log", {"path": "readme.md"}),
    ("what did I commit today", "git.log", {"since": "today"}),
    ("list my branches", "git.branches", {}),
    ("what branches do I have", "git.branches", {}),
    # local git: changing
    ("commit my changes", "git.commit", {"all": True}),
    (
        "commit everything with message 'fix the parser'",
        "git.commit",
        {"message": "fix the parser", "all": True},
    ),
    (
        'commit readme.md as "update the readme"',
        "git.commit",
        {"message": "update the readme", "paths": ["readme.md"]},
    ),
    ("commit: fix typo in docs", "git.commit", {"message": "fix typo in docs"}),
    ("git commit -m 'add tests'", "git.commit", {"message": "add tests"}),
    ("commit and push my changes", "git.commit_and_push", {"all": True}),
    (
        "commit and push with message 'bump version'",
        "git.commit_and_push",
        {"message": "bump version"},
    ),
    ("commit, push and open a pull request", "git.ship", {}),
    ("ship my changes as a pr titled 'Faster search'", "git.ship", {"title": "Faster search"}),
    ("push my branch", "git.push", {}),
    ("push my changes to github", "git.push", {}),
    ("git push", "git.push", {}),
    ("push the feature-x branch", "git.push", {"branch": "feature-x"}),
    ("git pull", "git.pull", {}),
    ("pull the latest changes from github", "git.pull", {}),
    ("update my branch from origin", "git.pull", {}),
    ("switch to branch dev", "git.switch", {"branch": "dev", "create": False}),
    ("create a branch called fix-login", "git.switch", {"branch": "fix-login", "create": True}),
    (
        "make a new branch feature/search",
        "git.switch",
        {"branch": "feature/search", "create": True},
    ),
    ("checkout main", "git.switch", {"branch": "main", "create": False}),
    ("stash my changes", "git.stash", {"op": "save"}),
    ("pop my stash", "git.stash", {"op": "pop"}),
    ("revert the last commit", "git.revert", {"commit": ""}),
    ("revert commit a1b2c3d", "git.revert", {"commit": "a1b2c3d"}),
    # pull requests
    ("open a pull request", "gh.pr_create", {}),
    ("raise a pr for this branch", "gh.pr_create", {}),
    (
        "create a draft pr titled 'WIP search'",
        "gh.pr_create",
        {"title": "WIP search", "draft": True},
    ),
    ("open a pr into dev", "gh.pr_create", {"base": "dev"}),
    ("show pr 12", "gh.pr_read", {"number": 12}),
    (
        "what's in pull request #45 on pallets/flask",
        "gh.pr_read",
        {"number": 45, "repo": "pallets/flask"},
    ),
    ("is pr 12 ready to merge", "gh.pr_read", {"number": 12}),
    ("https://github.com/ada/tool/pull/7", "gh.pr_read", {"number": 7, "repo": "ada/tool"}),
    ("summarize pr 12", "gh.pr_summarize", {"number": 12}),
    (
        "review pull request 45 on pallets/flask",
        "gh.pr_summarize",
        {"number": 45, "repo": "pallets/flask"},
    ),
    ("merge pr 12", "gh.pr_merge", {"number": 12, "method": "merge"}),
    ("squash and merge pr 12", "gh.pr_merge", {"number": 12, "method": "squash"}),
    (
        "merge pull request 12 on astral-sh/uv and delete the branch",
        "gh.pr_merge",
        {"number": 12, "repo": "astral-sh/uv", "delete_branch": True},
    ),
    ("rebase and merge pr 3", "gh.pr_merge", {"number": 3, "method": "rebase"}),
    ("approve pr 12", "gh.pr_review", {"number": 12, "event": "APPROVE"}),
    (
        "request changes on pr 12: please add tests",
        "gh.pr_review",
        {"number": 12, "event": "REQUEST_CHANGES", "body": "please add tests"},
    ),
    ("mark pr 12 as ready for review", "gh.pr_update", {"number": 12, "ready": "ready"}),
    ("convert pr 12 to a draft", "gh.pr_update", {"number": 12, "ready": "draft"}),
    ("rename pr 12 to 'Faster search'", "gh.pr_update", {"number": 12, "title": "Faster search"}),
    ("checkout pr 12", "gh.pr_checkout", {"number": 12}),
    ("check out pull request 9 locally", "gh.pr_checkout", {"number": 9}),
    # issues and both
    ("show issue 7", "gh.issue_read", {"number": 7}),
    ("what is issue #7 on ada/tool about", "gh.issue_read", {"number": 7, "repo": "ada/tool"}),
    ("my issues", "gh.issues", {"scope": "assigned"}),
    ("open issues on pallets/flask", "gh.issues", {"scope": "repo", "repo": "pallets/flask"}),
    ("issues I opened", "gh.issues", {"scope": "created"}),
    ("list the bug issues on ada/tool", "gh.issues", {"labels": ["bug"]}),
    (
        "open an issue on ada/tool: the parser crashes on empty input",
        "gh.issue_create",
        {"title": "the parser crashes on empty input", "repo": "ada/tool"},
    ),
    ("create an issue titled 'Add dark mode'", "gh.issue_create", {"title": "Add dark mode"}),
    ("file a bug: login fails", "gh.issue_create", {"title": "login fails", "labels": ["bug"]}),
    (
        "comment on pr 12: looks good to me",
        "gh.comment",
        {"number": 12, "body": "looks good to me"},
    ),
    ("comment on issue 7 saying fixed in v2", "gh.comment", {"number": 7, "body": "fixed in v2"}),
    ("close issue 7", "gh.set_state", {"number": 7, "state": "closed"}),
    ("close pr 12", "gh.set_state", {"number": 12, "state": "closed"}),
    ("reopen issue 7", "gh.set_state", {"number": 7, "state": "open"}),
    (
        "close issue 7 as not planned",
        "gh.set_state",
        {"number": 7, "state": "closed", "reason": "not_planned"},
    ),
    ("label issue 7 as bug", "gh.labels", {"number": 7, "labels": ["bug"], "remove": False}),
    (
        "add the labels bug and urgent to pr 12",
        "gh.labels",
        {"number": 12, "labels": ["bug", "urgent"]},
    ),
    (
        "remove the label wip from pr 12",
        "gh.labels",
        {"number": 12, "labels": ["wip"], "remove": True},
    ),
    ("assign issue 7 to ada", "gh.assign", {"number": 7, "people": ["ada"], "role": "assignee"}),
    ("assign me to issue 7", "gh.assign", {"number": 7, "people": ["@me"]}),
    (
        "ask ada and bob to review pr 12",
        "gh.assign",
        {"number": 12, "people": ["ada", "bob"], "role": "reviewer"},
    ),
    (
        "request a review from ada on pr 12",
        "gh.assign",
        {"number": 12, "people": ["ada"], "role": "reviewer"},
    ),
    (
        "search github issues for memory leak",
        "gh.search",
        {"kind": "issues", "query": "memory leak"},
    ),
    (
        "search the code on github for load_dataset",
        "gh.search",
        {"kind": "code", "query": "load_dataset"},
    ),
    # Actions
    ("show the ci logs", "gh.ci_logs", {}),
    ("show me the error from the failed build on ada/tool", "gh.ci_logs", {"repo": "ada/tool"}),
    (
        "rerun the failed ci jobs on astral-sh/ruff",
        "gh.ci_rerun",
        {"repo": "astral-sh/ruff", "failed_only": True},
    ),
    ("re-run ci", "gh.ci_rerun", {"failed_only": False}),
    ("cancel the running ci", "gh.ci_cancel", {}),
    ("list the workflows on ada/tool", "gh.workflows", {}),
    ("run the deploy workflow on ada/tool", "gh.workflow_run", {"workflow": "deploy"}),
    (
        "trigger the release workflow on branch dev",
        "gh.workflow_run",
        {"workflow": "release", "ref": "dev"},
    ),
    # repositories
    ("create a github repo for this project", "gh.repo_create", {"private": True}),
    (
        "publish this folder to github as a public repo called atlas",
        "gh.repo_create",
        {"private": False, "name": "atlas"},
    ),
    ("fork pallets/flask", "gh.fork", {"repo": "pallets/flask"}),
    ("star pallets/flask", "gh.star", {"undo": False}),
    ("unstar pallets/flask", "gh.star", {"undo": True}),
    ("delete the branch fix-login on github", "gh.branch_delete", {"branch": "fix-login"}),
    ("delete the remote branch old-ui", "gh.branch_delete", {"branch": "old-ui"}),
    ("create a release v1.2.0", "gh.release_create", {"tag": "v1.2.0", "draft": True}),
    ("publish release v2.0 on ada/tool", "gh.release_create", {"tag": "v2.0", "draft": False}),
    ("make a gist of D:\\code\\snippet.py", "gh.gist_create", {"public": False}),
    ("what's happening on github", "gh.inbox", {}),
    ("my github notifications", "gh.inbox", {}),
    ("dependabot alerts on ada/tool", "gh.security_alerts", {"repo": "ada/tool"}),
    # the existing tools, read by the same grammar
    ("is ci passing on huggingface/transformers", "gh.ci_status", {}),
    ("check ci", "gh.ci_status", {}),
    ("ci status", "gh.ci_status", {}),
    ("why did the build fail on ada/tool", "gh.ci_status", {}),
    ("tell me when ci finishes on pallets/flask", "gh.ci_watch", {}),
    ("tell me when pr 12 is green", "gh.ci_watch", {"number": 12}),
    ("list open pull requests for astral-sh/uv", "gh.pull_requests", {"scope": "repo"}),
    ("what's waiting for my review", "gh.pull_requests", {"scope": "review"}),
    ("show my open prs", "gh.pull_requests", {"scope": "mine"}),
    ("show prs", "gh.pull_requests", {"scope": "repo"}),
    ("release notes for ollama/ollama v0.12.0", "gh.release_notes", {"tag": "v0.12.0"}),
    # found by the spec-example check (2026-11-27): a listing is never a create, and "private"
    # holds no "pr"
    ("open pull requests on pallets/flask", "gh.pull_requests", {"scope": "repo"}),
    ("make a private repository on github for my code", "gh.repo_create", {"private": True}),
    ("get the failing job's logs", "gh.ci_logs", {}),
]

NOT_GIT = [
    "commit to the plan for next week",
    "I can't commit to that",
    "push the meeting to friday",
    "push me to finish the essay",
    "pull the latest numbers from the sheet",
    "merge these two pdfs",
    "merge report.docx and notes.docx",
    "close the window",
    "close word",
    "label this photo",
    "assign the task to sam",
    "a fork in the road",
    "star wars",
    "what does git rebase do",
    "how do I open a pull request",
    "how to squash commits in git",
    "explain what a pull request is",
    "review my essay",
    "summarize this pdf",
    "check my email",
    "status of my order",
    "what changed in the news today",
    "switch to excel",
    "switch to the atlas project",
    "checkout the cart on amazon",
    "create a release form for the event",
    "open an issue of the magazine",
    "approve the budget",
    "cancel my subscription",
    "show me the logs",
    "rerun the experiment",
    "run the deploy script",
    "write release notes for v2",
    "how's the build of the slide deck going",
    "remember that I pushed the deadline",
    "what did I decide about the parser",
    "comment on this paragraph",
    "is the build of the deck done",
    "fix issue 12",
    "have claude code fix issue 12 in D:\\code\\app",
]


@pytest.mark.parametrize(("text", "capability", "values"), CASES)
def test_names_the_capability_and_its_values(text, capability, values):
    found = gitwords.parse(text)
    assert found is not None, text
    assert found[0] == capability, (text, found)
    for key, value in values.items():
        assert found[1].get(key) == value, (text, key, found[1])
    assert found[1].get("asked"), text


@pytest.mark.parametrize("text", NOT_GIT)
def test_leaves_everything_else(text):
    assert gitwords.parse(text) is None, (text, gitwords.parse(text))


def test_courtesy_and_case_do_not_matter():
    assert gitwords.capability("Can you please COMMIT MY CHANGES?") == "git.commit"
    assert gitwords.capability("hey vesper, push my branch") == "git.push"


def test_a_folder_written_is_left_to_the_folder_reader():
    found = gitwords.parse("commit my changes in D:\\code\\app with message 'x y'")
    assert found is not None and found[0] == "git.commit"
    assert found[1]["message"] == "x y"


def test_a_body_after_a_blank_line_is_the_comment():
    found = gitwords.parse("comment on pr 12:\n\nThanks!\nThis fixes it.")
    assert found is not None and found[0] == "gh.comment"
    assert found[1]["body"] == "Thanks!\nThis fixes it."


def test_it_is_fast():
    import time

    started = time.perf_counter()
    for _ in range(200):
        for text, _, _ in CASES[:40]:
            gitwords.parse(text)
    per_call_ms = (time.perf_counter() - started) * 1000 / (200 * 40)
    assert per_call_ms < 1.0, per_call_ms


def test_every_phrase_the_help_shows_is_read():
    """`vesper github help`, the page and VS Code show gitwords.PHRASES: each must be read."""
    unread = [
        p for _, phrases in gitwords.PHRASES for p in phrases if gitwords.capability(p) is None
    ]
    assert unread == []


def test_every_capability_the_grammar_names_has_a_gate():
    assert set(gitwords.GATES.values()) == set(gitwords.CAPABILITIES)
