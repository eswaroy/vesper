"""The dev-time skill and tool stack, held to .claude/stack.yaml (documents/skill-stack.md).

Run from the repository with the project's Python:

    .venv/Scripts/python.exe .claude/stack.py check
    .venv/Scripts/python.exe .claude/stack.py vendor SOURCE CHECKOUT  # from a reviewed checkout
    .venv/Scripts/python.exe .claude/stack.py update SOURCE COMMIT    # fetch it, then vendor
    .venv/Scripts/python.exe .claude/stack.py install-tools          # Playwright MCP into tools/
    .venv/Scripts/python.exe .claude/stack.py codex-sync             # mirror skills for Codex
    .venv/Scripts/python.exe .claude/stack.py usage [--days N]       # which skills and tools ran
    .venv/Scripts/python.exe .claude/stack.py verify [--live]        # discovery; --live: triggers

`check` is what tests/test_skill_stack.py runs. Nothing here is part of vesper's package: vesper
never imports it, and no `vesper` command changes (the PowerShell parity check is untouched).
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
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
TRIGGERS = CLAUDE / "stack-triggers.yaml"
REPORTS = ROOT / "data" / "devtools"
TASKKILL = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"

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
LICENCES = "_licences"  # the manifest's entry for each source's licence hash
# An MCP header's only allowed value: an environment variable, alone or after "Bearer "
ENV_REFERENCE = re.compile(r"(?:Bearer )?\$\{[A-Za-z_][A-Za-z0-9_]*\}")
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
    licences = manifest.get(LICENCES, {})
    for name in sources:
        copy = THIRD / f"{name}.LICENSE"
        if copy.is_file() and sha256(copy) != licences.get(name):
            problems.append(f"source {name}: .claude/third-party/{name}.LICENSE is not the one "
                            "vendored (re-vendor it)")  # fmt: skip
    vendored = {skill["id"] for skill in registry.get("skills", [])}
    for extra in sorted(set(manifest) - vendored - {LICENCES}):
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
            for name, value in (server.get("headers") or {}).items():
                if not ENV_REFERENCE.fullmatch(str(value)):
                    problems.append(f".mcp.json {sid}: header {name} must be a ${{VARIABLE}} "
                                    "reference (a key written here would be in git)")  # fmt: skip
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
def _git(checkout: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(checkout), *args], capture_output=True, text=True,
                          check=True)  # fmt: skip
    return done.stdout.strip()


def _refuse_existing(skills: list[dict]) -> None:
    """Every folder a source's skills go into must be gone (sent to the Recycle Bin) first."""
    present = [str(SKILLS / s["id"]) for s in skills if (SKILLS / s["id"]).exists()]
    if present:
        raise SystemExit(f"send these to the Recycle Bin first, then vendor: {', '.join(present)}")


def vendor(source_name: str, checkout: Path) -> None:
    """Copy a source's registered skills from a checkout that is exactly the pinned commit: the
    right HEAD, and nothing edited, added or ignored under the paths copied (found in review:
    the working tree was copied, so a dirty checkout became the record)."""
    registry = load()
    source = registry["sources"][source_name]
    skills = [s for s in registry["skills"] if s["source"] == source_name]
    _refuse_existing(skills)
    head = _git(checkout, "rev-parse", "HEAD")
    if head != source["commit"]:
        raise SystemExit(f"{checkout} is at {head}, not the registered {source['commit']}")
    paths = [s["path"] for s in skills] + [source["licence_file"]]
    status = ["status", "--porcelain", "--ignored", "--untracked-files=all", "--", *paths]
    dirty = _git(checkout, *status)
    if dirty:
        count = len(dirty.splitlines())
        raise SystemExit(f"{checkout} is not exactly the commit {head[:12]}: "
                         f"{count} changed, added or ignored file(s)")  # fmt: skip
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    THIRD.mkdir(parents=True, exist_ok=True)
    licence = THIRD / f"{source_name}.LICENSE"
    shutil.copyfile(checkout / source["licence_file"], licence)
    manifest.setdefault(LICENCES, {})[source_name] = sha256(licence)
    for skill in skills:
        origin = checkout / skill["path"]
        target = SKILLS / skill["id"]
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
    _refuse_existing([s for s in registry["skills"] if s["source"] == source_name])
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
    # Only the routing table at the top is left out; a skill's own README.md is part of it.
    top = Path(SKILLS)

    def routing_table(folder: str, names: list[str]) -> list[str]:
        return ["README.md"] if Path(folder) == top else []

    shutil.copytree(SKILLS, CODEX_SKILLS, ignore=routing_table)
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


# ------------------------------------------------------------------ verification
def connected_servers() -> dict[str, bool]:
    """`claude mcp list` (it starts each server and asks it), as name -> connected."""
    claude = shutil.which("claude")
    if claude is None:
        return {}
    listed = subprocess.run([claude, "mcp", "list"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", cwd=ROOT, timeout=180)  # fmt: skip
    found = {}
    for line in listed.stdout.splitlines():
        match = re.match(r"^([\w .-]+?): .* - (.*)$", line)
        if match:
            found[match.group(1).strip()] = "Connected" in match.group(2)
    return found


def stack_item(use: dict, vendored: set[str]) -> str | None:
    """The stack item a tool use is, or None (vesper's own skills, built-in tools)."""
    if use["tool"] == "Skill" and use.get("skill") in vendored:
        return use["skill"]
    if use["tool"].startswith(("mcp__context7__", "mcp__playwright__")):
        return "mcp__" + use["tool"].split("__")[1]
    return None


def run_case(prompt: str, model: str, vendored: set[str], timeout: float = 180,
             claude: str | None = None, budget: float | None = None) -> dict:  # fmt: skip
    """One prompt through headless Claude Code here: its tool choices until a stack item is
    used, it answers, it does six other things, or time runs out; then the process tree ends.
    No shell, no file writes, only the project's MCP servers (never the owner's vesper server).
    ``budget`` sets the skill listing's share of the model's context window for the run."""
    command = headless_command(prompt, model, claude or shutil.which("claude"), budget)
    started = time.perf_counter()
    pipes = {"stdout": subprocess.PIPE, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
    process = subprocess.Popen(command, cwd=ROOT, text=True, encoding="utf-8", errors="replace",
                               **pipes)  # fmt: skip
    try:
        uses, ended, error = read_stream(lines_until(process.stdout, timeout), vendored)
    finally:
        if process.poll() is None:
            subprocess.run([str(TASKKILL), "/T", "/F", "/PID", str(process.pid)],
                           capture_output=True, check=False)  # fmt: skip
    seconds = round(time.perf_counter() - started, 1)
    if ended == "no result":
        if seconds >= timeout:
            ended = "timeout"
        else:
            ended, error = "error", f"ended with no result (exit {process.wait(10)})"
    return {"uses": uses, "ended": ended, "error": error, "seconds": seconds}


def headless_command(prompt: str, model: str, claude: str, budget: float | None) -> list[str]:
    """Headless Claude Code for one trigger case: no shell of either kind, no file writes, only
    the project's MCP servers (found in review: the first draft left it the PowerShell tool)."""
    command = [claude, "-p", prompt, "--model", model, "--output-format", "stream-json",
               "--verbose", "--no-session-persistence", "--strict-mcp-config", "--mcp-config",
               str(MCP_JSON), "--disallowedTools",
               "Bash,PowerShell,Edit,Write,NotebookEdit"]  # fmt: skip
    if budget is not None:
        command += ["--settings", json.dumps({"skillListingBudgetFraction": budget})]
    return command


def lines_until(stream, seconds: float):
    """The stream's lines until ``seconds`` have passed, whether or not lines keep coming: a
    thread reads, so a run that goes silent never holds the caller past its deadline (found in
    review: the deadline was only looked at when a line arrived)."""
    arrived: queue.Queue = queue.Queue()

    def pump() -> None:
        for line in stream:
            arrived.put(line)
        arrived.put(None)

    threading.Thread(target=pump, daemon=True).start()
    deadline = time.perf_counter() + seconds
    while (left := deadline - time.perf_counter()) > 0:
        try:
            line = arrived.get(timeout=left)
        except queue.Empty:
            return
        if line is None:
            return
        yield line


def score(expect, used: list[str], ended: str, error: str | None) -> bool | None:
    """True pass, False fail, None inconclusive: a run that failed or timed out before using
    anything says nothing either way (found in review: a timed-out negative case "passed")."""
    wanted = set(expect) if isinstance(expect, list) else {expect}
    if used:
        return wanted != {"none"} and bool(set(used) & wanted)
    if error or ended == "timeout":
        return None
    return wanted == {"none"}


def read_stream(lines, vendored: set[str]) -> tuple[list, str, str | None]:
    """A headless run's stream-json lines, read until a stack item is used, it answers or it does
    six other things: (tool uses, how it ended, the error if it failed); "no result" when the
    lines stop first."""
    uses: list[dict] = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "result":
            # A usage limit, an overload or an API error also ends in a result, within seconds
            # and with no tool used: never read as an answer (found on 2026-10-20: six cases
            # "answered" in 3.5 s each, the negatives among them "passing").
            if event.get("is_error") or event.get("subtype") != "success":
                said = str(event.get("result", ""))[:160]
                return uses, "error", f"{event.get('subtype')}: {said}"
            return uses, "answered", None
        if event.get("type") != "assistant":
            continue
        for part in event.get("message", {}).get("content", []):
            if part.get("type") == "tool_use":
                given = part.get("input") or {}
                uses.append({"tool": part.get("name", ""), "skill": given.get("skill")})
        if any(stack_item(u, vendored) for u in uses):
            return uses, "used a stack item", None
        if len([u for u in uses if u["tool"] not in ("Skill", "ToolSearch")]) >= 6:
            return uses, "six other tool uses", None
    return uses, "no result", None


def resolve_claude(given: str | None) -> str | None:
    """The Claude Code to run: a path, or "vscode" for the newest binary the VS Code extension
    ships (it updates itself, so its folder's version changes), or None for the one on PATH."""
    if given != "vscode":
        return given
    extensions = Path(os.environ.get("USERPROFILE", "")) / ".vscode" / "extensions"
    found = extensions.glob("anthropic.claude-code-*/resources/native-binary/claude.exe")
    newest = max(found, key=lambda p: p.stat().st_mtime, default=None)
    if newest is None:
        raise SystemExit("no Claude Code VS Code extension found")
    return str(newest)


def verify(live: bool, claude: str | None = None) -> int:
    claude = resolve_claude(claude)
    problems, notes = check()
    registry = load()
    servers = connected_servers()
    rows = [("registry, files and hashes", not problems, f"{len(problems)} problem(s)")]
    for skill in registry["skills"]:
        listed = (SKILLS / skill["id"] / "SKILL.md").is_file()
        rows.append((f"skill {skill['id']}", listed, "listed"))
    for item in registry["mcp"]:
        rows.append((f"mcp {item['id']} ({item['scope']})", servers.get(item["id"], False),
                     "connected" if servers.get(item["id"]) else "not connected"))  # fmt: skip
    for hook in registry["hooks"]:
        rows.append((f"hook {hook['id']}", (ROOT / hook["script"]).is_file(), "wired"))
    report: dict = {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "discovery": rows, "cases": []}
    for name, ok, how in rows:
        sys.stdout.write(f"{'PASS' if ok else 'FAIL'}  {name}: {how}\n")
    failed = sum(1 for _, ok, _ in rows if not ok)
    passed = inconclusive = 0
    if live:
        triggers = yaml.safe_load(TRIGGERS.read_text(encoding="utf-8"))
        vendored = {s["id"] for s in registry["skills"]}
        for case in triggers["cases"]:
            expect = case["expect"]
            wanted = set(expect) if isinstance(expect, list) else {expect}
            result = run_case(case["prompt"], triggers["model"], vendored, claude=claude,
                              budget=triggers.get("budget_fraction"))  # fmt: skip
            used = [item for u in result["uses"] if (item := stack_item(u, vendored))]
            ok = score(expect, used, result["ended"], result["error"])
            passed += ok is True
            failed += ok is False
            inconclusive += ok is None
            report["cases"].append({**case, **result, "used": used, "pass": ok})
            said = f"used {used or 'nothing'} ({result['ended']}, {result['seconds']} s)"
            if result["error"]:
                said += f" [{result['error']}]"
            verdict = {True: "PASS", False: "FAIL", None: "INCONCLUSIVE"}[ok]
            sys.stdout.write(f"{verdict}  expect {'/'.join(sorted(wanted))}: {said}\n")
    REPORTS.mkdir(parents=True, exist_ok=True)
    path = REPORTS / f"verify-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(report, indent=1), encoding="utf-8")
    counts = f"{passed} passed, {failed} failed, {inconclusive} inconclusive" if live else ""
    where = path.relative_to(ROOT).as_posix()
    sys.stdout.write(f"{counts or f'{failed} failed'}; report {where}\n")
    return 1 if failed else 2 if inconclusive else 0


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
    verify_cmd = commands.add_parser("verify")
    verify_cmd.add_argument("--live", action="store_true", help="also run the trigger cases")
    verify_cmd.add_argument("--claude", help="a Claude Code binary, or 'vscode' (default: on PATH)")
    args = parser.parse_args(argv)
    if args.command == "verify":
        return verify(args.live, args.claude)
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
