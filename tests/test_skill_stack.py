"""The dev-time skill and tool stack (.claude/stack.yaml, documents/skill-stack.md): every vendored
skill, MCP server and hook is what the registry says, pinned, licensed and unchanged."""

import importlib.util
import json
import re
import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("stack", REPO / ".claude" / "stack.py")
stack = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(stack)


def test_the_stack_is_exactly_what_its_registry_says():
    problems, _notes = stack.check()
    assert problems == []


def test_vendored_skills_are_pinned_licensed_and_named_as_their_folders():
    registry = stack.load()
    for name, source in registry["sources"].items():
        assert stack.SHA.match(source["commit"]), name
        assert (stack.THIRD / f"{name}.LICENSE").read_text(encoding="utf-8").strip()
    for skill in registry["skills"]:
        folder = stack.SKILLS / skill["id"]
        assert stack.frontmatter_name(folder / "SKILL.md") == skill["id"]
        assert skill["id"] not in stack.TAKEN_NAMES
        for pattern in skill.get("omit", []):
            assert not list(folder.glob(pattern)), (skill["id"], pattern)


def test_rewriting_hooks_skip_exactly_the_vendored_skills():
    """Pre-commit's ruff and whitespace fixers would rewrite third-party files; they skip those
    and nothing else under .claude/skills (vesper's own skills keep their hygiene)."""
    registry = stack.load()
    pattern = re.compile(stack.expected_exclude(registry))
    vendored = {skill["id"] for skill in registry["skills"]}
    for folder in stack.SKILLS.iterdir():
        if folder.is_dir():
            matched = bool(pattern.match(f".claude/skills/{folder.name}/SKILL.md"))
            assert matched == (folder.name in vendored), folder.name
    assert not pattern.match(".claude/stack.py")


def stack_block(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    assert text.count("<!-- skill-stack:start") == text.count("<!-- skill-stack:end -->") == 1
    return text[text.index("<!-- skill-stack:start") : text.index("<!-- skill-stack:end -->")]


def test_claude_and_codex_read_the_same_stack_rules_word_for_word():
    """Claude Code reads CLAUDE.md, Codex reads AGENTS.md: one project memory for both."""
    assert stack_block(REPO / "CLAUDE.md") == stack_block(REPO / "AGENTS.md")


def test_agents_md_fits_codex_project_doc_limit():
    """Codex reads at most 32 KiB of AGENTS.md by default (`project_doc_max_bytes`); CLAUDE.md
    is far over it, which is why AGENTS.md is the compact part every agent must hold."""
    assert len((REPO / "AGENTS.md").read_bytes()) < 32 * 1024


def test_every_skill_the_stack_rules_name_exists():
    """Single-word names too (`unsloth`, `autoresearch`): found in review, the first pattern
    needed a hyphen. The only other backticked words are a program and a server's name."""
    named = set(re.findall(r"`([a-z0-9]+(?:-[a-z0-9]+)*)`", stack_block(REPO / "CLAUDE.md")))
    folders = {p.name for p in stack.SKILLS.iterdir() if p.is_dir()}
    missing = {n for n in named if n not in folders | stack.TAKEN_NAMES | {"gh", "vesper"}}
    assert not missing, missing
    assert {"unsloth", "autoresearch"} <= named


def _assistant(*tools):
    parts = [{"type": "tool_use", "name": name, "input": given} for name, given in tools]
    return json.dumps({"type": "assistant", "message": {"content": parts}})


def test_a_headless_run_that_failed_is_never_read_as_an_answer():
    """Found on 2026-10-20: a usage limit ends a run in seconds with a result and no tool, and
    the first draft scored it "answered", so a negative case passed on a run that never ran."""
    vendored = {"systematic-debugging"}
    limit = json.dumps({"type": "result", "subtype": "success", "is_error": True,
                        "result": "Claude usage limit reached"})  # fmt: skip
    uses, ended, error = stack.read_stream([limit], vendored)
    assert (uses, ended) == ([], "error") and "usage limit" in error
    overloaded = json.dumps({"type": "result", "subtype": "error_during_execution"})
    assert stack.read_stream([overloaded], vendored)[1] == "error"
    answered = json.dumps({"type": "result", "subtype": "success", "is_error": False})
    assert stack.read_stream([answered], vendored) == ([], "answered", None)
    assert stack.read_stream(["not json"], vendored) == ([], "no result", None)


def test_a_headless_run_stops_at_the_first_stack_item_it_uses():
    vendored = {"systematic-debugging"}
    lines = [_assistant(("Skill", {"skill": "vesper-guardrails"})),
             _assistant(("Skill", {"skill": "systematic-debugging"})), "never read"]  # fmt: skip
    uses, ended, _ = stack.read_stream(lines, vendored)
    assert ended == "used a stack item" and [u["skill"] for u in uses][-1] == "systematic-debugging"
    mcp = [_assistant(("ToolSearch", {}), ("mcp__context7__query-docs", {"query": "x"}))]
    assert stack.read_stream(mcp, vendored)[1] == "used a stack item"
    busy = [_assistant(*[("Glob", {})] * 6)]
    assert stack.read_stream(busy, vendored)[1] == "six other tool uses"


def test_line_ends_never_change_a_text_files_hash(tmp_path):
    """Git keeps text as LF and Windows checks it out as CRLF: the same skill hashes the same on
    any machine, an edit still shows, and a binary file is hashed exactly as it is."""
    lf, crlf, edited = tmp_path / "lf.md", tmp_path / "crlf.md", tmp_path / "edited.md"
    lf.write_bytes(b"one\ntwo\n")
    crlf.write_bytes(b"one\r\ntwo\r\n")
    edited.write_bytes(b"one\ntwo!\n")
    assert stack.sha256(lf) == stack.sha256(crlf) != stack.sha256(edited)
    binary = tmp_path / "figure.pdf"
    binary.write_bytes(b"%PDF\0\r\n")
    other = tmp_path / "other.pdf"
    other.write_bytes(b"%PDF\0\n")
    assert stack.sha256(binary) != stack.sha256(other)


@pytest.fixture
def one_skill(tmp_path, monkeypatch):
    """A copy of one vendored skill and its manifest entry in a scratch folder."""
    registry = stack.load()
    skill = next(s for s in registry["skills"] if s["id"] == "verification-before-completion")
    shutil.copytree(stack.SKILLS / skill["id"], tmp_path / skill["id"])
    monkeypatch.setattr(stack, "SKILLS", tmp_path)
    manifest = json.loads(stack.MANIFEST.read_text(encoding="utf-8"))
    return skill, registry["sources"], {skill["id"]: manifest[skill["id"]]}, tmp_path / skill["id"]


def test_a_vendored_file_changed_after_vendoring_is_caught(one_skill):
    skill, sources, manifest, folder = one_skill
    assert stack.check_skill(skill, sources, manifest) == []
    (folder / "SKILL.md").write_bytes((folder / "SKILL.md").read_bytes() + b"\nedited\n")
    assert any("changed after vendoring" in p for p in stack.check_skill(skill, sources, manifest))


def test_a_file_that_is_not_from_the_source_is_caught(one_skill):
    skill, sources, manifest, folder = one_skill
    (folder / "extra.sh").write_bytes(b"echo hi\n")
    assert any("not from the source" in p for p in stack.check_skill(skill, sources, manifest))


def test_source_md_must_say_where_the_skill_came_from(one_skill):
    skill, sources, manifest, folder = one_skill
    text = (folder / "SOURCE.md").read_text(encoding="utf-8")
    assert sources[skill["source"]]["commit"] in text and skill["path"] in text
    (folder / "SOURCE.md").write_text(text.replace("byte-identical", "similar"), encoding="utf-8")
    assert any("SOURCE.md" in p for p in stack.check_skill(skill, sources, manifest))


# ------------------------------------------------------------------ vendoring and updating
GIT = shutil.which("git")
needs_git = pytest.mark.skipif(GIT is None, reason="git is not installed")


def _git(root: Path, *args: str) -> str:
    import subprocess

    done = subprocess.run([GIT, "-C", str(root), *args], check=True, capture_output=True,
                          text=True)  # fmt: skip
    return done.stdout.strip()


@pytest.fixture
def source(tmp_path, monkeypatch):
    """A scratch repository holding one skill, and the stack pointed at scratch folders."""
    repo = tmp_path / "source"
    skill = repo / "skills" / "demo-skill"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: demo-skill\ndescription: a demo\n---\nbody\n",
                                    encoding="utf-8")  # fmt: skip
    (skill / "big.md").write_text("left out\n", encoding="utf-8")
    (repo / "LICENSE").write_text("MIT, a demo\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "add", "skills", "LICENSE")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "x")
    registry = {
        "version": 1,
        "sources": {"demo": {"repo": "https://example.com/demo",
                             "commit": _git(repo, "rev-parse", "HEAD"),
                             "licence": "MIT", "licence_file": "LICENSE"}},
        "skills": [{"id": "demo-skill", "source": "demo", "path": "skills/demo-skill",
                    "tasks": ["demo"], "omit": ["big.md"], "why_omitted": "a test"}],
    }  # fmt: skip
    monkeypatch.setattr(stack, "load", lambda: registry)
    monkeypatch.setattr(stack, "SKILLS", tmp_path / "skills")
    monkeypatch.setattr(stack, "THIRD", tmp_path / "third")
    monkeypatch.setattr(stack, "MANIFEST", tmp_path / "third" / "manifest.json")
    (tmp_path / "skills").mkdir()
    return repo, registry


@needs_git
def test_vendor_copies_the_pinned_commit_and_leaves_out_what_is_omitted(source):
    repo, registry = source
    stack.vendor("demo", repo)
    copied = {p.name for p in (stack.SKILLS / "demo-skill").iterdir()}
    assert copied == {"SKILL.md", "SOURCE.md"}
    manifest = json.loads(stack.MANIFEST.read_text(encoding="utf-8"))
    assert stack.check_skill(registry["skills"][0], registry["sources"], manifest) == []


@needs_git
def test_vendor_refuses_a_checkout_at_another_commit(source):
    repo, registry = source
    registry["sources"]["demo"]["commit"] = "0" * 40
    with pytest.raises(SystemExit, match="not the registered"):
        stack.vendor("demo", repo)


@needs_git
@pytest.mark.parametrize("change", ["edited", "untracked"])
def test_vendor_refuses_a_checkout_that_is_not_its_commit(source, change):
    """Found in review: vendor copied the working tree, so an edit or a leftover file in the
    checkout was recorded as the source's own and passed `check` from then on."""
    repo, _registry = source
    skill = repo / "skills" / "demo-skill"
    if change == "edited":
        (skill / "SKILL.md").write_text("---\nname: demo-skill\n---\nchanged\n", encoding="utf-8")
    else:
        (skill / "extra.sh").write_text("echo hi\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="not exactly the commit"):
        stack.vendor("demo", repo)
    assert not (stack.SKILLS / "demo-skill").exists()


@needs_git
def test_update_checks_the_folders_are_gone_before_touching_the_registry(source, tmp_path,
                                                                         monkeypatch):  # fmt: skip
    """Found in review: update rewrote stack.yaml's commit, then vendor refused the folder that
    was still there, leaving the registry naming a commit nothing was copied from."""
    registry_file = tmp_path / "stack.yaml"
    registry_file.write_text("demo commit\n", encoding="utf-8")
    monkeypatch.setattr(stack, "REGISTRY", registry_file)
    (stack.SKILLS / "demo-skill").mkdir()

    def no_fetch(*args, **kwargs):
        raise AssertionError("fetched before checking the folders")

    monkeypatch.setattr(stack.subprocess, "run", no_fetch)
    with pytest.raises(SystemExit, match="Recycle Bin"):
        stack.update("demo", "1" * 40)
    assert registry_file.read_text(encoding="utf-8") == "demo commit\n"


# ------------------------------------------------------------------ the live trigger checks
def test_a_silent_headless_run_is_stopped_at_its_deadline():
    """Found in review: the deadline was checked only when a line arrived, so a run that went
    quiet was never stopped."""
    import io
    import os
    import time

    read_end, write_end = os.pipe()
    stream = io.TextIOWrapper(os.fdopen(read_end, "rb"), encoding="utf-8")
    started = time.perf_counter()
    try:
        assert list(stack.lines_until(stream, 0.5)) == []
        assert time.perf_counter() - started < 5
    finally:
        os.close(write_end)


@pytest.mark.parametrize(("expect", "used", "ended", "error", "verdict"), [
    ("none", [], "answered", None, True),
    ("none", [], "timeout", None, None),           # a run that never finished says nothing
    ("none", [], "error", "usage limit", None),
    ("none", ["unsloth"], "used a stack item", None, False),
    ("unsloth", ["unsloth"], "used a stack item", None, True),
    ("unsloth", [], "timeout", None, None),
    ("unsloth", [], "six other tool uses", None, False),
    (["unsloth", "peft-fine-tuning"], ["peft-fine-tuning"], "used a stack item", None, True),
])  # fmt: skip
def test_a_case_is_scored_inconclusive_when_the_run_did_not_finish(expect, used, ended, error,
                                                                  verdict):  # fmt: skip
    assert stack.score(expect, used, ended, error) is verdict


def test_headless_runs_have_no_shell_of_either_kind():
    command = stack.headless_command("a prompt", "haiku", "claude", None)
    denied = command[command.index("--disallowedTools") + 1].split(",")
    assert {"Bash", "PowerShell", "Edit", "Write", "NotebookEdit"} <= set(denied)


def test_codex_gets_every_skill_file_and_not_the_routing_readme(tmp_path, monkeypatch):
    """Found in review: the copy left out every nested README.md (nine vendored files)."""
    skills = tmp_path / "skills"
    (skills / "a-skill" / "references").mkdir(parents=True)
    (skills / "README.md").write_text("the routing table\n", encoding="utf-8")
    (skills / "a-skill" / "SKILL.md").write_text("skill\n", encoding="utf-8")
    (skills / "a-skill" / "references" / "README.md").write_text("part of it\n", encoding="utf-8")
    monkeypatch.setattr(stack, "SKILLS", skills)
    monkeypatch.setattr(stack, "CODEX_SKILLS", tmp_path / "agents" / "skills")
    stack.codex_sync()
    copied = tmp_path / "agents" / "skills"
    assert (copied / "a-skill" / "references" / "README.md").is_file()
    assert not (copied / "README.md").exists()


# ------------------------------------------------------------------ the checks themselves fail
def _copy(monkeypatch, tmp_path, name: str, attribute: str) -> Path:
    copy = tmp_path / name
    shutil.copyfile(getattr(stack, attribute), copy)
    monkeypatch.setattr(stack, attribute, copy)
    return copy


@pytest.mark.parametrize(("name", "value"), [
    ("CONTEXT7_API_KEY", "ctx7sk-a-real-key"), ("Authorization", "Bearer ctx7sk-a-real-key"),
    ("Authorization", "Bearer ${KEY} ctx7sk-a-real-key"), ("Authorization", "${KEY}x"),
])  # fmt: skip
def test_check_mcp_refuses_a_key_written_into_mcp_json(tmp_path, monkeypatch, name, value):
    copy = _copy(monkeypatch, tmp_path, "mcp.json", "MCP_JSON")
    data = json.loads(copy.read_text(encoding="utf-8"))
    data["mcpServers"]["context7"]["headers"] = {name: value}
    copy.write_text(json.dumps(data), encoding="utf-8")
    assert any("header" in p for p in stack.check_mcp(stack.load(), []))


@pytest.mark.parametrize(("name", "value"), [
    ("CONTEXT7_API_KEY", "${CONTEXT7_API_KEY}"), ("Authorization", "Bearer ${CONTEXT7_API_KEY}"),
])  # fmt: skip
def test_check_mcp_allows_a_key_kept_in_an_environment_variable(tmp_path, monkeypatch, name,
                                                                value):  # fmt: skip
    """The way to give Context7 a key without putting it in git: `${VAR}`, expanded by Claude
    Code from the owner's environment, alone or after `Bearer` (Context7's documented header,
    checked 2026-10-24: `Authorization: Bearer <key>`)."""
    copy = _copy(monkeypatch, tmp_path, "mcp.json", "MCP_JSON")
    data = json.loads(copy.read_text(encoding="utf-8"))
    data["mcpServers"]["context7"]["headers"] = {name: value}
    copy.write_text(json.dumps(data), encoding="utf-8")
    assert stack.check_mcp(stack.load(), []) == []


def test_check_mcp_reports_a_changed_playwright_command(tmp_path, monkeypatch):
    copy = _copy(monkeypatch, tmp_path, "mcp.json", "MCP_JSON")
    data = json.loads(copy.read_text(encoding="utf-8"))
    data["mcpServers"]["playwright"]["args"].remove("--isolated")
    copy.write_text(json.dumps(data), encoding="utf-8")
    assert any("playwright" in p for p in stack.check_mcp(stack.load(), []))


def test_check_hooks_reports_a_hook_removed_or_added(tmp_path, monkeypatch):
    copy = _copy(monkeypatch, tmp_path, "settings.json", "SETTINGS")
    data = json.loads(copy.read_text(encoding="utf-8"))
    data["hooks"]["PostToolUse"].pop()
    copy.write_text(json.dumps(data), encoding="utf-8")
    assert any("not wired" in p for p in stack.check_hooks(stack.load()))
    extra = {"matcher": "Read", "hooks": [{"type": "command", "command": "x"}]}
    data["hooks"]["PostToolUse"].append(extra)
    copy.write_text(json.dumps(data), encoding="utf-8")
    assert any("not in stack.yaml" in p for p in stack.check_hooks(stack.load()))


def test_check_precommit_reports_a_changed_exclusion(tmp_path, monkeypatch):
    copy = _copy(monkeypatch, tmp_path, "pre-commit.yaml", "PRECOMMIT")
    text = copy.read_text(encoding="utf-8").replace("|unsloth|", "|", 1)
    copy.write_text(text, encoding="utf-8")
    assert any("exclude must be" in p for p in stack.check_precommit(stack.load()))


def test_a_replaced_licence_is_caught(tmp_path, monkeypatch):
    """Found in review: a licence was checked only for being there, not for being the
    source's."""
    third = tmp_path / "third-party"
    shutil.copytree(stack.THIRD, third)
    monkeypatch.setattr(stack, "THIRD", third)
    monkeypatch.setattr(stack, "MANIFEST", third / "manifest.json")
    assert stack.check()[0] == []
    (third / "superpowers.LICENSE").write_text("All rights reserved.\n", encoding="utf-8")
    assert any("superpowers.LICENSE" in p for p in stack.check()[0])
