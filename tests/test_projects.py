"""The owner's projects (2026-10-17, feature 7 of the engineer features): project.switch,
project.log_decision, project.decisions, project.standup, and the active project as the default
for GitHub's reads and the key scan.

Scratch stores only (conftest's never_the_owners_projects); repositories are scratch ones made
with the project's MinGit."""

import json
from datetime import datetime

import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import projects
from vesper.core import projectwords as pw
from vesper.core import reposcan
from vesper.memory.projects import ProjectStore


def git(repo, *args):
    return reposcan.git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *args)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "atlas"
    root.mkdir()
    (root / "app.py").write_bytes(b"x = 1\n")
    git(root, "init", "--quiet")
    git(root, "add", "--all")
    git(root, "commit", "--quiet", "-m", "start the atlas app")
    git(root, "remote", "add", "origin", "https://github.com/ada/atlas.git")
    return root


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "name"), [
    ("switch to the atlas project", "atlas"), ("work on project atlas", "atlas"),
    ("set my current project to web app", "web app"),
    ("start a project called atlas in D:\\code\\atlas", "atlas"),
    ("switch to excel", None), ("switch to this project", None), ("start a new project", None),
])  # fmt: skip
def test_switching_needs_the_word_project(words, name):
    assert pw.switch(words) == name


@pytest.mark.parametrize(("words", "found"), [
    ("log a decision: we use bge-small", ("we use bge-small", None)),
    ("decision: keep the floor at 0.76", ("keep the floor at 0.76", None)),
    ("record a decision for atlas: ship on friday", ("ship on friday", "atlas")),
    ("we decided to take the day off", None), ("what did I decide about embeddings", None),
])  # fmt: skip
def test_a_decision_is_logged_only_when_asked(words, found):
    assert pw.decision(words) == found


@pytest.mark.parametrize(("words", "listed", "standup"), [
    ("list the project's decisions", True, False), ("project decisions about x", True, False),
    ("what decisions did we log for this project", True, False),
    ("show the decisions for web app", True, False), ("show my logged decisions", True, False),
    ("what did I decide about embeddings", False, False), ("give me a standup", False, True),
    ("what decisions should I make about my career", False, False),
    ("tell me the decisions for the election", False, False),
    ("tell me about the supreme court decisions on privacy", False, False),
    ("project status", False, True), ("stand up straight", False, False),
    ("what's the status of my order", False, False), ("standup for atlas", False, True),
    ("find me a standup comedy show", False, False), ("best standup desk", False, False),
    ("what is a standup meeting", False, False), ("how do I run a good standup", False, False),
])  # fmt: skip
def test_the_decisions_and_the_standup_are_asked_for(words, listed, standup):
    assert (pw.decisions_asked(words) is not None) is listed
    assert (pw.standup_asked(words) is not None) is standup


@pytest.mark.parametrize(("words", "asked"), [
    ("what did we decide about the embedder", ("the embedder", None)),
    ("what did I decide about embeddings?", ("embeddings", None)),
    ("what did we decide on the database for the atlas project", ("the database", "atlas")),
    ("what was our decision on caching", ("caching", None)),
    ("did we decide anything about the release date", ("the release date", None)),
    ("what did we decide about it", None), ("what did I decide", None),
    ("what did you decide", None), ("what did I decide to eat yesterday", None),
])  # fmt: skip
def test_what_was_decided_is_asked(words, asked):
    assert pw.decided_about(words) == asked


def test_what_was_decided_is_read_from_the_log(repo, tmp_path):
    assert projects.decided_answer("the embedder") is None  # no store: nothing to say
    projects.switch("atlas", str(repo))
    projects.log_decision("we keep bge-small as the embedder")
    projects.log_decision("ship the beta on friday")
    said = projects.decided_answer("the embedder")
    assert said.startswith("You logged this for atlas: we keep bge-small as the embedder (")
    assert projects.decided_answer("the tokenizer") is None  # the files answer it, as before
    (tmp_path / "web").mkdir()
    projects.switch("web", str(tmp_path / "web"))  # active, with nothing about it: any project
    assert "for atlas" in projects.decided_answer("the embedder")
    projects.log_decision("the embedder runs on the gpu")
    two = projects.decided_answer("embedder")
    assert two.startswith("You logged this for web: the embedder runs on the gpu")
    assert projects.decided_answer("the embedder", project="atlas").startswith(
        "You logged this for atlas"
    )
    assert projects.decided_answer("the embedder", project="nope") is None


def test_what_was_decided_is_answered_by_rule_before_any_model(tmp_path, repo, monkeypatch):
    from test_interpreter import nothing
    from test_request_path import RealisticEmbedder
    from test_self_knowledge import GUESS, ask, guessing
    from vesper.capabilities.registry import Registry
    from vesper.core.resolver import Resolver

    monkeypatch.setattr(Resolver, "resolve", lambda self, text, vector, **kw: nothing())
    registry = Registry.load(embedder=RealisticEmbedder())
    projects.switch("atlas", str(repo))
    projects.log_decision("we keep bge-small as the embedder")
    recorder = guessing()
    outcome, row = ask(tmp_path, registry, "what did we decide about the embedder?", recorder)
    assert recorder.requests == [] and outcome.status == "answered"
    assert "we keep bge-small as the embedder" in outcome.reply and GUESS not in outcome.reply
    assert row["executed"] is None  # a rule wrote it: never the answer cache's
    assert row["decision_detail"]["interpreter"]["notes"] == ["rule: decisions_logged"]
    outcome, _ = ask(tmp_path, registry, "what did we decide about the tokenizer", guessing())
    assert "decisions_logged" not in str(outcome)  # nothing logged about it: as before


@pytest.mark.parametrize(("words", "scope"), [
    ("search my project for TODO", ""), ("grep my project for print statements", ""),
    ("search for flaky in this project", ""),
    ("find files named config in the atlas project", "atlas"),
    ("find the readme in project vesper", "vesper"),
    ("find files in the web app project", "web app"),
    ("search the project plan for dates", None), ("search my documents for the invoice", None),
    ("find notes about the project kickoff", None),
])  # fmt: skip
def test_a_search_scoped_to_a_project(words, scope):
    assert pw.search_scope(words) == scope


def test_the_search_reads_the_projects_folder(repo):
    from vesper.capabilities.registry import Registry
    from vesper.core.parameters import extract

    spec = Registry.load().get("fs.search")
    found = extract(spec, "search my project for TODO")
    assert "folder" in found.missing and "no project is active" in " ".join(found.problems)
    projects.switch("atlas", str(repo))
    found = extract(spec, "search my project for TODO")
    assert found.params == {"query": "TODO", "folder": str(repo)}
    found = extract(spec, "find files named config in the atlas project")
    assert found.params == {"query": "config", "folder": str(repo)}
    found = extract(spec, "search the web app project for retries")
    assert "vesper has no project called web app" in " ".join(found.problems)
    found = extract(spec, f"search {repo} for TODO")  # a folder written out still wins
    assert found.params["folder"] == str(repo)


@pytest.mark.parametrize(("words", "asked"), [
    ("which project am I on", True), ("what is my current project", True),
    ("list my projects", True), ("what projects do I have", True),
    ("which project are we working on", True), ("what's my active project", True),
    ("what projects do I have on github", False), ("show my github projects", False),
    ("list my repos", False), ("what is a project manager", False),
    ("which project should I start first", False), ("list projects that use pytorch", False),
])  # fmt: skip
def test_which_project_is_asked_for(words, asked):
    assert (pw.current_asked(words) is not None) is asked


def test_which_project_is_said_from_the_store(repo, tmp_path):
    from vesper.verify.checks.projects import projects_hold

    empty = projects.current()
    assert empty["count"] == 0 and empty["said"].startswith("No project yet.")
    assert projects_hold(empty, {}, None).passed
    projects.switch("atlas", str(repo))
    (tmp_path / "web").mkdir()
    projects.switch("web", str(tmp_path / "web"))
    projects.log_decision("ship it", project="atlas")
    found = projects.current()
    assert found["active"] == "web" and found["projects"] == [
        f"atlas: {repo}, 1 decision",
        f"web (active): {tmp_path / 'web'}, 0 decisions",
    ]
    assert found["said"] == f"You're working on web ({tmp_path / 'web'}). Also kept: atlas."
    assert projects_hold(found, {}, None).passed
    assert not projects_hold({**found, "active": "atlas"}, {}, None).passed
    assert not projects_hold({**found, "projects": found["projects"][:1]}, {}, None).passed


@pytest.mark.parametrize(("words", "project"), [
    ("standup for atlas", "atlas"), ("standup for the web app", "web app"),
    ("status of the web app project", "web app"), ("project vesper standup", "vesper"),
    ("show the decisions for the atlas project", "atlas"),
    ("decisions for atlas about embeddings", "atlas"),
    ("what did I do on this project yesterday", None), ("a standup for my current project", None),
    ("list the project's decisions", None), ("project decisions about embeddings", None),
])  # fmt: skip
def test_the_project_a_question_names(words, project):
    assert pw.project_ref(words) == project


@pytest.mark.parametrize(("words", "topic"), [
    ("project decisions about embeddings", "embeddings"),
    ("decisions about the tokenizer for atlas", "the tokenizer"),
    ("decisions about running in production", "running in production"),
    ("list the project's decisions", None),
])  # fmt: skip
def test_what_the_decisions_are_about(words, topic):
    assert pw.about(words) == topic


@pytest.mark.parametrize(("capability", "words", "expected"), [
    ("project.switch", "start a project called atlas in {repo}",
     {"name": "atlas", "folder": "{repo}"}),
    ("project.switch", "please switch to the atlas project", {"name": "atlas"}),
    ("project.log_decision", "record a decision for atlas: ship on friday",
     {"text": "ship on friday", "project": "atlas"}),
    ("project.decisions", "show the decisions for atlas about embeddings",
     {"project": "atlas", "about": "embeddings"}),
    ("project.standup", "give me a standup for the web app", {"project": "web app"}),
])  # fmt: skip
def test_the_specs_read_the_words(capability, words, expected, repo):
    from vesper.capabilities.registry import Registry
    from vesper.core.parameters import extract, named_in_request

    spec = Registry.load().get(capability)
    words = words.format(repo=repo)
    found = extract(spec, words)
    for name, value in expected.items():
        assert found.params.get(name) == value.format(repo=repo)
    assert all(named_in_request(spec, need, words) for need in spec.intent.needs)
    assert not found.missing


def test_the_needs_hold_back_look_alikes():
    from vesper.capabilities.registry import Registry
    from vesper.core.parameters import named_in_request

    registry = Registry.load()
    for capability, words in (("project.switch", "switch to excel"),
                              ("project.log_decision", "we decided to take the day off"),
                              ("project.decisions", "what decisions should I make about my career"),
                              ("project.standup", "what is a standup meeting")):  # fmt: skip
        spec = registry.get(capability)
        assert not all(named_in_request(spec, need, words) for need in spec.intent.needs)


# ------------------------------------------------------------------ switching
def test_a_project_is_started_with_its_folder_then_switched_to(repo, tmp_path):
    with pytest.raises(PreconditionError, match="say its folder"):
        projects.switch("atlas")
    started = projects.switch("atlas", str(repo))
    assert started["created"] and isinstance(started["project_id"], int)
    other = tmp_path / "web"
    other.mkdir()
    projects.switch("web", str(other))
    back = projects.switch("Atlas")
    assert not back["created"] and "project_id" not in back and back["before"] == "web"
    assert back["said"] == f"Working on atlas ({repo})."
    with pytest.raises(PreconditionError, match="already the project atlas"):
        projects.switch("other name", str(repo))
    with pytest.raises(PreconditionError, match="written out in full"):
        projects.switch("rel", "atlas")


# ------------------------------------------------------------------ decisions
def test_decisions_are_logged_for_the_active_project_or_one_named(repo, tmp_path):
    with pytest.raises(PreconditionError, match="no project is active"):
        projects.log_decision("we use bge-small")
    projects.switch("atlas", str(repo))
    first = projects.log_decision("we use bge-small for embeddings")
    assert first["project"] == "atlas" and isinstance(first["decision_id"], int)
    (tmp_path / "web").mkdir()
    projects.switch("web", str(tmp_path / "web"))
    named = projects.log_decision("keep the floor at 0.76", project="atlas")
    assert named["project"] == "atlas" and named["count"] == 2
    with pytest.raises(PreconditionError, match="never keeps a card number"):
        projects.log_decision("the card is 4111 1111 1111 1111")
    listed = projects.decisions(project="atlas")
    assert [r.split(": ", 1)[1] for r in listed["decisions"]] == [
        "keep the floor at 0.76",
        "we use bge-small for embeddings",
    ]
    about = projects.decisions(project="atlas", about="embeddings")
    assert about["count"] == 1 and about["said"].startswith("1 decision about embeddings")
    assert projects.decisions()["said"] == "No decision is logged for web."


# ------------------------------------------------------------------ the standup
@pytest.mark.parametrize(("today", "since"), [
    ("2026-10-19", "2026-10-16"),  # a Monday: since Friday
    ("2026-10-20", "2026-10-19"),  # a Tuesday: since Monday
    ("2026-10-18", "2026-10-16"),  # a Sunday: since Friday
    ("2026-10-17", "2026-10-16"),  # a Saturday: since Friday
])  # fmt: skip
def test_the_last_working_day(today, since):
    found = projects.last_working_day(datetime.fromisoformat(f"{today}T09:30:00"))
    assert found == datetime.fromisoformat(f"{since}T00:00:00")


def test_the_standup_reads_this_machine_only(repo):
    from vesper.memory import agentruns

    projects.switch("atlas", str(repo))
    (repo / "app.py").write_bytes(b"x = 2\n")
    git(repo, "commit", "--quiet", "-am", "fix the tokenizer")
    (repo / "notes.md").write_bytes(b"draft\n")  # uncommitted
    projects.log_decision("ship the beta on friday")
    with agentruns.AgentStore() as runs:
        runs.add(repo=str(repo), base="0" * 40, task="add retries", copy="c", trace_id="")
    found = projects.standup()
    assert found["commit_count"] == 2 and found["commits"][0].endswith("fix the tokenizer")
    assert found["uncommitted"] == 1 and found["decisions"] == ["ship the beta on friday"]
    assert found["agents"] == ["add retries (working)"]
    assert found["said"].startswith("On atlas since ")
    assert "2 commits, the latest 'fix the tokenizer'; 1 uncommitted change" in found["said"]


def test_a_private_subject_is_never_said(repo):
    projects.switch("atlas", str(repo))
    (repo / "app.py").write_bytes(b"x = 3\n")
    git(repo, "commit", "--quiet", "-am", "email ana@example.com the results")
    found = projects.standup()
    assert "ana@example.com" not in found["said"] and found["commit_count"] == 2


def test_a_folder_that_is_not_a_repository_is_said(tmp_path):
    plain = tmp_path / "notes"
    plain.mkdir()
    projects.switch("notes", str(plain))
    found = projects.standup()
    assert found["commit_count"] == 0 and found["commits"] == []
    assert "its folder is not a git repository, so no commits were read" in found["said"]


def test_a_repository_with_no_commit_yet(tmp_path):
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    git(fresh, "init", "--quiet")
    (fresh / "a.txt").write_bytes(b"a\n")
    projects.switch("fresh", str(fresh))
    found = projects.standup()
    assert found["commit_count"] == 0 and found["uncommitted"] == 1
    assert "0 commits; 1 uncommitted change" in found["said"]


# ------------------------------------------------------------------ the active project as a default
def test_the_active_project_is_the_default_repository_for_github_and_the_scan(repo):
    from vesper.capabilities.tools import github

    with pytest.raises(PreconditionError, match="switch to a project"):
        github.repo_of()
    said = github.repo_egress()[0][0]
    assert "the active project's (from its folder's origin)" in said
    assert "searches across your account" in said  # 2026-11-27: the account read, when none
    projects.switch("atlas", str(repo))
    assert github.repo_of() == "ada/atlas"
    assert github.repo_of("pallets/flask") == "pallets/flask"  # what is said wins
    scanned = github.secrets_scan()
    assert scanned["repo"] == str(repo.resolve()) or scanned["repo"] == str(repo)
    assert github.repo_egress(repo="ada/atlas")[0][0].startswith("ada/atlas, and")


# ------------------------------------------------------------------ the checks, forget, the command
def test_the_checks_read_the_store_back(repo):
    from vesper.verify.checks.projects import (
        decision_is_logged,
        decisions_hold,
        project_is_active,
        standup_holds,
    )

    switched = projects.switch("atlas", str(repo))
    assert project_is_active(switched, {}, None).passed
    assert not project_is_active({**switched, "project": "web"}, {}, None).passed
    logged = projects.log_decision("we use bge-small")
    assert decision_is_logged(logged, {}, None).passed
    assert not decision_is_logged({**logged, "decision": "something else"}, {}, None).passed
    listed = projects.decisions()
    assert decisions_hold(listed, {}, None).passed
    assert not decisions_hold({**listed, "decisions": ["17 Oct 2026: invented"]}, {}, None).passed
    assert standup_holds(projects.standup(), {}, None).passed


def test_forget_reaches_a_project_and_a_decision(repo):
    from vesper.safety.derived import remove_all, stores

    made = projects.switch("atlas", str(repo))
    logged = projects.log_decision("we use bge-small")
    removed = remove_all(stores(), [json.dumps(logged)], None)
    assert removed == {"projects and decisions it made": 1}
    remove_all(stores(), [json.dumps(made)], None)
    with ProjectStore() as store:
        assert store.all() == [] and store.active() is None


def test_the_command(capsys, repo):
    from vesper.cli.main import main

    assert main(["projects"]) == 0
    assert main(["projects", "switch", "atlas", str(repo)]) == 0
    assert main(["projects", "decisions"]) == 0
    assert main(["projects", "standup"]) == 0
    assert main(["projects", "switch", "nope"]) == 1
    out = capsys.readouterr().out
    assert "No project yet" in out and "Started the project atlas" in out
    assert "No decision is logged for atlas." in out and "On atlas since" in out
    assert "Not done: vesper has no project called nope" in out


def test_removing_a_project_asks_and_leaves_its_folder(monkeypatch, capsys, repo):
    from vesper.cli.main import main

    projects.switch("atlas", str(repo))
    projects.log_decision("ship it")
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert main(["projects", "remove", "atlas"]) == 0
    assert "Kept." in capsys.readouterr().out and projects.current()["count"] == 1
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    assert main(["projects", "remove", "Atlas"]) == 0
    assert "Forgot the project atlas" in capsys.readouterr().out
    assert projects.current()["count"] == 0 and (repo / "app.py").is_file()
    assert main(["projects", "remove", "atlas", "--yes"]) == 1


def test_the_morning_briefing_says_the_active_projects_standup(repo):
    from vesper.core import morning

    assert projects.morning_line() == ""  # no project: nothing said
    projects.switch("atlas", str(repo))
    line = projects.morning_line()
    assert line.startswith("On atlas since ")
    assert "1 commit, the latest 'start the atlas app'" in line
    day = morning.gather(offline=True, project=lambda: line)
    assert day.project == line and line in morning.compose(day)
    assert "atlas" not in morning.summary(day)  # the notification holds counts only


def test_spoken(repo):
    from vesper.core.voice import spoken_result

    projects.switch("atlas", str(repo))
    found = projects.standup()
    assert spoken_result(found) == found["said"]
