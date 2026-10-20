"""The dev-time skill and tool stack, held to .claude/stack.yaml (documents/skill-stack.md).

Run from the repository with the project's Python:

    .venv/Scripts/python.exe .claude/stack.py check
    .venv/Scripts/python.exe .claude/stack.py vendor SOURCE CHECKOUT  # from a reviewed checkout
    .venv/Scripts/python.exe .claude/stack.py update SOURCE COMMIT    # fetch it, then vendor
    .venv/Scripts/python.exe .claude/stack.py install-tools          # Playwright MCP into tools/
    .venv/Scripts/python.exe .claude/stack.py codex-sync             # mirror skills for Codex
    .venv/Scripts/python.exe .claude/stack.py usage [--days N]       # which skills and tools ran

`check` is what tests/test_skill_stack.py runs. Nothing here is part of vesper's package: vesper
never imports it, and no `vesper` command changes (the PowerShell parity check is untouched).
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CLAUDE = ROOT / ".claude"
REGISTRY = CLAUDE / "stack.yaml"
SKILLS = CLAUDE / "skills"
THIRD = CLAUDE / "third-party"
MANIFEST = THIRD / "manifest.json"
SETTINGS = CLAUDE / "settings.json"
MCP_JSON = ROOT / ".mcp.json"
PRECOMMIT = ROOT / ".pre-commit-config.yaml"
TOOL_SOURCE = CLAUDE / "tools" / "playwright-mcp"  # package.json and its lockfile, committed
TOOL_HOME = ROOT / "tools" / "playwright-mcp"  # where they are installed (gitignored)
USAGE_LOG = ROOT / "data" / "devtools" / "tool-usage.jsonl"
CODEX_SKILLS = ROOT / ".agents" / "skills"

# Pre-commit hooks that rewrite files: vendored skills stay byte-identical, so these skip them.
REWRITING_HOOKS = ("ruff-check", "ruff-format", "end-of-file-fixer", "trailing-whitespace")
# Skills Claude Code already has here (built in, or synced from claude.ai): never shadowed.
TAKEN_NAMES = frozenset({
    "artifact-capabilities", "artifact-design", "artifact-diagramming", "built-in-browser",
    "chrome-browser", "claude-api", "code-review", "computer-use", "dataviz", "deep-research",
    "docs", "docx", "fewer-permission-prompts", "google-workspace", "import-memory", "init",
    "keybindings-help", "loop", "morning", "pdf", "plugin-authoring", "pptx", "run", "schedule",
    "security-review", "setup-writing-style", "simplify", "skill-creator", "update-config", "xlsx",
})  # fmt: skip
SHA = re.compile(r"^[0-9a-f]{40}$")
ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PLAYWRIGHT_ARGS = ("--browser", "chrome", "--headless", "--isolated")


def load() -> dict:
    return yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    """A text file hashed with LF line ends, a binary one (a NUL byte) as it is: git keeps text as
    LF and may check it out with CRLF, and the same content must hash the same either way."""
    data = path.read_bytes()
    if b"\0" not in data:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def frontmatter_name(skill_md: Path) -> str:
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    match = re.match(r"^---\s*\r?\n(.*?)\r?\n---", text, re.S)
    if not match:
        return ""
    try:
        data = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError:
        found = re.search(r"(?m)^name:\s*(.+)$", match.group(1))
        return found.group(1).strip().strip("'\"") if found else ""
    return str(data.get("name", "")).strip()


def omitted(relative: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatchcase(relative, pattern) for pattern in patterns)


def source_md(skill: dict, source: dict) -> str:
    """The one file added to a vendored skill: where it came from and what was left out."""
    lines = [
        "# Where this skill came from",
        "",
        f"Copied by `.claude/stack.py vendor` from <{source['repo']}> at commit",
        f"`{source['commit']}`, folder `{skill['path']}`, under the {source['licence']} licence",
        f"(`.claude/third-party/{skill['source']}.LICENSE`). "
        "Every other file here is byte-identical",
        "to that commit: `.claude/stack.py check` holds them to "
        "`.claude/third-party/manifest.json`.",
    ]
    if skill.get("omit"):
        names = ", ".join(f"`{name}`" for name in skill["omit"])
        lines += ["", f"Left out: {names}. Why: {skill['why_omitted']}."]
    lines += [
        "",
        "Vesper's own rules come first wherever this skill disagrees with them (CLAUDE.md and the",
        "vesper-guardrails skill): packages go into the project's `.venv`, "
        "never system-wide; models",
        "and data come through vesper's pinned, checked paths; "
        "nothing is measured without a number.",
        "",
    ]
    return "\n".join(lines)


def expected_exclude(registry: dict) -> str:
    names = sorted(skill["id"] for skill in registry["skills"])
    return r"^\.claude/skills/(" + "|".join(names) + ")/"


def playwright_command() -> tuple[str, list[str]]:
    cli = "tools/playwright-mcp/node_modules/@playwright/mcp/cli.js"
    return "node", [cli, *PLAYWRIGHT_ARGS, "--output-dir", "data/devtools/playwright"]


# ------------------------------------------------------------------ check
def check() -> tuple[list[str], list[str]]:
    """(problems, notes). A problem fails `check` and the test; a note is said and passes."""
    problems: list[str] = []
    notes: list[str] = []
    registry = load()
    if registry.get("version") != 1:
        problems.append("stack.yaml: version must be 1")
    sources = registry.get("sources", {})
    for name, source in sources.items():
        for key in ("repo", "commit", "licence", "licence_file"):
            if not source.get(key):
                problems.append(f"source {name}: {key} missing")
        if not SHA.match(str(source.get("commit", ""))):
            problems.append(f"source {name}: commit must be a full 40-character SHA")
        if not (THIRD / f"{name}.LICENSE").is_file():
            problems.append(f"source {name}: .claude/third-party/{name}.LICENSE missing")
    for reference in registry.get("references", []):
        if not SHA.match(str(reference.get("commit", ""))) or not reference.get("why"):
            problems.append(f"reference {reference.get('repo')}: needs a full commit and a why")

    ids = [item["id"] for group in ("skills", "mcp", "hooks") for item in registry.get(group, [])]
    for duplicate in sorted({i for i in ids if ids.count(i) > 1}):
        problems.append(f"id {duplicate} is registered twice")

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    vendored = {skill["id"] for skill in registry.get("skills", [])}
    for extra in sorted(set(manifest) - vendored):
        problems.append(f"manifest lists {extra}, which stack.yaml does not")
    for skill in registry.get("skills", []):
        problems += check_skill(skill, sources, manifest)

    seen: dict[str, str] = {}
    for folder in sorted(p for p in SKILLS.iterdir() if p.is_dir()):
        skill_md = folder / "SKILL.md"
        if not skill_md.is_file():
            problems.append(f".claude/skills/{folder.name}: no SKILL.md")
            continue
        name = frontmatter_name(skill_md)
        if name != folder.name:
            problems.append(f".claude/skills/{folder.name}: SKILL.md names itself {name!r}")
        if name in TAKEN_NAMES:
            problems.append(f"skill {name} would shadow a skill Claude Code already has")
        if name in seen:
            problems.append(f"skill name {name} used by {seen[name]} and {folder.name}")
        seen[name] = folder.name

    problems += check_mcp(registry, notes)
    problems += check_hooks(registry)
    problems += check_precommit(registry)
    return problems, notes


def check_skill(skill: dict, sources: dict, manifest: dict) -> list[str]:
    problems = []
    sid = skill["id"]
    if not ID.match(sid):
        return [f"skill id {sid!r}: lower case words joined by hyphens only"]
    if skill.get("source") not in sources:
        return [f"skill {sid}: unknown source {skill.get('source')!r}"]
    if not skill.get("tasks"):
        problems.append(f"skill {sid}: no tasks")
    if skill.get("omit") and not skill.get("why_omitted"):
        problems.append(f"skill {sid}: files left out without a reason")
    folder = SKILLS / sid
    if not folder.is_dir():
        return [*problems, f"skill {sid}: .claude/skills/{sid} missing (run `stack.py vendor`)"]
    expected = manifest.get(sid)
    if not expected:
        return [*problems, f"skill {sid}: not in the manifest"]
    present = {p.relative_to(folder).as_posix(): p for p in folder.rglob("*") if p.is_file()}
    added = present.pop("SOURCE.md", None)
    if added is None:
        problems.append(f"skill {sid}: SOURCE.md missing")
    elif added.read_text(encoding="utf-8") != source_md(skill, sources[skill["source"]]):
        problems.append(f"skill {sid}: SOURCE.md is not what stack.yaml says (re-vendor it)")
    for relative in sorted(set(present) - set(expected)):
        problems.append(f"skill {sid}: {relative} is not from the source")
    for relative in sorted(set(expected) - set(present)):
        problems.append(f"skill {sid}: {relative} is missing")
    for relative in sorted(set(present) & set(expected)):
        if sha256(present[relative]) != expected[relative]:
            problems.append(f"skill {sid}: {relative} was changed after vendoring")
        if omitted(relative, skill.get("omit", [])):
            problems.append(f"skill {sid}: {relative} should have been left out")
    return problems


def check_mcp(registry: dict, notes: list[str]) -> list[str]:
    problems = []
    servers = {}
    if MCP_JSON.exists():
        servers = json.loads(MCP_JSON.read_text(encoding="utf-8")).get("mcpServers", {})
    project = {m["id"]: m for m in registry.get("mcp", []) if m.get("scope") == "project"}
    if set(servers) != set(project):
        problems.append(f".mcp.json has {sorted(servers)}, stack.yaml {sorted(project)}")
    for sid, item in project.items():
        server = servers.get(sid)
        if server is None:
            continue
        if item["transport"] == "http":
            if server.get("type") != "http" or server.get("url") != item["url"]:
                problems.append(f".mcp.json {sid}: not the registered {item['url']} over http")
            if server.get("headers"):
                problems.append(f".mcp.json {sid}: no headers (a key would be a secret in git)")
        elif sid == "playwright":
            command, args = playwright_command()
            if server.get("command") != command or server.get("args") != args:
                problems.append(f".mcp.json playwright: expected {command} {' '.join(args)}")
            locked = json.loads((TOOL_SOURCE / "package.json").read_text(encoding="utf-8"))
            if locked.get("dependencies", {}).get(item["package"]) != str(item["version"]):
                problems.append(f".claude/tools/playwright-mcp pins another {item['package']}")
            installed = TOOL_HOME / "node_modules" / "@playwright" / "mcp" / "package.json"
            if not installed.exists():
                notes.append("playwright: not installed here (`stack.py install-tools`)")
                continue
            version = json.loads(installed.read_text(encoding="utf-8")).get("version")
            if version != str(item["version"]):
                problems.append(f"playwright: tools/ holds {version} (`stack.py install-tools`)")
    return problems


def check_hooks(registry: dict) -> list[str]:
    problems = []
    settings = json.loads(SETTINGS.read_text(encoding="utf-8")) if SETTINGS.exists() else {}
    wired = {
        (event, entry.get("matcher", ""), hook.get("command", ""))
        for event, entries in settings.get("hooks", {}).items()
        for entry in entries
        for hook in entry.get("hooks", [])
    }
    expected = set()
    for hook in registry.get("hooks", []):
        if not (ROOT / hook["script"]).is_file():
            problems.append(f"hook {hook['id']}: {hook['script']} missing")
        command = hook_command(hook["script"])
        expected.add((hook["event"], hook["matcher"], command))
    for missing in sorted(expected - wired):
        problems.append(f"settings.json: hook not wired: {missing[0]} {missing[1]!r}")
    for extra in sorted(wired - expected):
        problems.append(f"settings.json: hook not in stack.yaml: {extra[0]} {extra[1]!r}")
    return problems


def hook_command(script: str) -> str:
    return f'"$CLAUDE_PROJECT_DIR/.venv/Scripts/python.exe" -I -S "$CLAUDE_PROJECT_DIR/{script}"'


def check_precommit(registry: dict) -> list[str]:
    config = yaml.safe_load(PRECOMMIT.read_text(encoding="utf-8"))
    hooks = {hook["id"]: hook for repo in config.get("repos", []) for hook in repo.get("hooks", [])}
    want = expected_exclude(registry)
    problems = []
    for hook_id in REWRITING_HOOKS:
        if hooks.get(hook_id, {}).get("exclude") != want:
            problems.append(f".pre-commit-config.yaml {hook_id}: exclude must be {want}")
    return problems


# ------------------------------------------------------------------ vendoring
def vendor(source_name: str, checkout: Path) -> None:
    registry = load()
    source = registry["sources"][source_name]
    head = subprocess.run(["git", "-C", str(checkout), "rev-parse", "HEAD"], capture_output=True,
                          text=True, check=True).stdout.strip()  # fmt: skip
    if head != source["commit"]:
        raise SystemExit(f"{checkout} is at {head}, not the registered {source['commit']}")
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    THIRD.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(checkout / source["licence_file"], THIRD / f"{source_name}.LICENSE")
    for skill in (s for s in registry["skills"] if s["source"] == source_name):
        origin = checkout / skill["path"]
        target = SKILLS / skill["id"]
        if target.exists():
            raise SystemExit(f"{target} exists: remove it first (to the Recycle Bin), then vendor")
        hashes = {}
        for path in sorted(p for p in origin.rglob("*") if p.is_file()):
            relative = path.relative_to(origin).as_posix()
            if omitted(relative, skill.get("omit", [])):
                continue
            (target / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target / relative)
            hashes[relative] = sha256(path)
        (target / "SOURCE.md").write_bytes(source_md(skill, source).encode("utf-8"))
        manifest[skill["id"]] = hashes
        sys.stdout.write(f"vendored {skill['id']}: {len(hashes)} files\n")
    MANIFEST.write_bytes((json.dumps(manifest, indent=1, sort_keys=True) + "\n").encode("utf-8"))


def update(source_name: str, commit: str) -> None:
    """Fetch exactly `commit` into a scratch folder outside the repository, then vendor it. The
    old folders must be sent to the Recycle Bin first; the diff is then reviewed like any change."""
    if not SHA.match(commit):
        raise SystemExit("give the full 40-character commit")
    registry = load()
    old = registry["sources"][source_name]["commit"]
    repo = registry["sources"][source_name]["repo"]
    with tempfile.TemporaryDirectory(prefix="stack-") as scratch:
        work = Path(scratch)
        steps = (
            ["init", "-q"],
            ["remote", "add", "origin", repo],
            ["fetch", "-q", "--depth", "1", "origin", commit],
            ["checkout", "-q", "FETCH_HEAD"],
        )
        for step in steps:
            subprocess.run(["git", "-c", "core.hooksPath=", "-C", str(work), *step], check=True)
        text = REGISTRY.read_text(encoding="utf-8")
        REGISTRY.write_bytes(text.replace(old, commit).encode("utf-8"))
        vendor(source_name, work)


def install_tools() -> None:
    """Playwright MCP, exactly as locked in .claude/tools/playwright-mcp, into tools/ (project
    local, npm's cache beside it, no install scripts run)."""
    TOOL_HOME.mkdir(parents=True, exist_ok=True)
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(TOOL_SOURCE / name, TOOL_HOME / name)
    npm = shutil.which("npm")  # npm.cmd on Windows: found by name, run by its full path
    if npm is None:
        raise SystemExit("npm is not installed (Node.js 18 or newer)")
    cache = str(TOOL_HOME / ".npm-cache")
    command = [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund", "--cache", cache]
    subprocess.run(command, cwd=TOOL_HOME, check=True)


def codex_sync() -> None:
    """Codex reads skills from .agents/skills (the Agent Skills layout); this mirrors every skill
    there. The mirror is gitignored and rebuilt whole, the old one sent to the Recycle Bin."""
    from send2trash import send2trash

    if CODEX_SKILLS.exists():
        send2trash(str(CODEX_SKILLS))
    shutil.copytree(SKILLS, CODEX_SKILLS, ignore=shutil.ignore_patterns("README.md"))
    sys.stdout.write(f"mirrored {sum(1 for p in CODEX_SKILLS.iterdir() if p.is_dir())} skills\n")


def usage(days: float) -> None:
    if not USAGE_LOG.exists():
        sys.stdout.write("nothing logged yet\n")
        return
    since = time.time() - days * 86400
    counts: Counter[str] = Counter()
    for line in USAGE_LOG.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("ts", 0) >= since:
            counts[row.get("name", "?")] += 1
    registry = load()
    known = [s["id"] for s in registry["skills"]] + [f"mcp__{m['id']}" for m in registry["mcp"]]
    for name, count in counts.most_common():
        sys.stdout.write(f"{count:5}  {name}\n")
    unused = [k for k in known if not any(n == k or n.startswith(k + "__") for n in counts)]
    sys.stdout.write(f"unused in {days:g} days: {', '.join(unused) or 'none'}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="stack.py", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    vendor_cmd = commands.add_parser("vendor")
    vendor_cmd.add_argument("source")
    vendor_cmd.add_argument("checkout", type=Path)
    update_cmd = commands.add_parser("update")
    update_cmd.add_argument("source")
    update_cmd.add_argument("commit")
    commands.add_parser("install-tools")
    commands.add_parser("codex-sync")
    usage_cmd = commands.add_parser("usage")
    usage_cmd.add_argument("--days", type=float, default=30)
    args = parser.parse_args(argv)
    if args.command == "check":
        problems, notes = check()
        for note in notes:
            sys.stdout.write(f"note: {note}\n")
        for problem in problems:
            sys.stdout.write(f"PROBLEM: {problem}\n")
        sys.stdout.write("stack ok\n" if not problems else f"{len(problems)} problem(s)\n")
        return 1 if problems else 0
    if args.command == "vendor":
        vendor(args.source, args.checkout)
    elif args.command == "update":
        update(args.source, args.commit)
    elif args.command == "install-tools":
        install_tools()
    elif args.command == "codex-sync":
        codex_sync()
    elif args.command == "usage":
        usage(args.days)
    return 0


if __name__ == "__main__":
    sys.exit(main())
