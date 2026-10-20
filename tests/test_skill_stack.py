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
    named = set(re.findall(r"`([a-z0-9]+(?:-[a-z0-9]+)+)`", stack_block(REPO / "CLAUDE.md")))
    folders = {p.name for p in stack.SKILLS.iterdir() if p.is_dir()}
    missing = {n for n in named if n not in folders | stack.TAKEN_NAMES}
    assert not missing, missing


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
