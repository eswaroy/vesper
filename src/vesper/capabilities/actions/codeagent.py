"""``code.delegate`` and ``code.apply_agent_changes``: handing coding work to Claude Code, and
taking its changes (2026-10-16, feature 3 of the engineer features: "have claude code fix issue 12
in D:\\code\\vesper").

**code.delegate** (an ACTION run as a job). Plan (read-only): the folder must be in a git
repository; its last commit is what the agent gets (uncommitted changes are said to be left out);
the task's words pass the egress gate at NORMAL (they go to Anthropic with the code the agent
reads); the repository's tracked files are scanned for keys (``core/reposcan.py``), and any found
outside test files makes the gate ask every time, listing each one. Apply: that commit is cloned
bare into vesper's own work folder (``agentruns.work_root()/<trace id>/git``, outside vesper's
folder; the owner's repository is never touched) and checked out beside it into a plain folder
with no git folder in it (``.../repo``), and Claude Code, the owner's own installation, works
there headless:

- ``--tools Read,Edit,Write,Glob,Grep,NotebookEdit``: it can read and edit files, and nothing
  else: no shell, no commands, no web, so nothing it writes ever runs (invariant 7);
- ``--permission-mode acceptEdits``: edits inside the copy only (headless, anything that would
  need a yes is refused, reading outside the copy included); ``--settings``: every hook off (the
  owner's own too: a hook could run what the agent wrote) and vesper's own folder and the copy's
  git folder denied to it, read or written; ``--strict-mcp-config`` (no MCP server);
  ``--setting-sources user`` (the repository's own settings, hooks and CLAUDE.md files, and those
  of the folders above the copy, are not loaded: the agent is told to read the repository's
  CLAUDE.md itself); ``--disable-slash-commands``, ``--no-session-persistence``;
- a time limit (``AGENT_TIMEOUT_S``); the job's cancel stops it (the process tree), and a Windows
  job object ends it with vesper.

Then its changes are read with git, from the git folder beside the copy (``add -A``,
``diff --cached`` with external diffs and text conversion off), after checking that the agent
made no git folder in the copy (a nested repository's settings could run a command) and that the
git folder's settings are as they were: the files changed, the lines added and removed, the patch
kept in ``data/agents/<trace id>/changes.patch``, and the agent's own summary. Nothing is tested
by running it: running code an agent wrote waits for the Docker sandbox (feature 10).

**code.apply_agent_changes** (an ACTION, CONFIRM, reversible). Each changed file is written into
the owner's repository through the undo journal (``vesper undo`` takes it all back), only when the
owner's file is still exactly what the agent started from (a file they changed since is a
conflict, and nothing is written); line endings follow the owner's file. Never vesper's own
folder (vesper does not change its own code: its patch is for the owner to apply), never files
Windows runs (``.ps1``, ``.bat``, ``.exe``...), never ``.git``.
"""

import contextlib
import hashlib
import json
import os
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import EXECUTABLE_SUFFIXES, PlanError

SERVICE = "Claude Code"
AGENT_TIMEOUT_S = 30 * 60
MAX_REPO_MB = 500
MAX_PATCH_BYTES = 20 * 1_048_576
AGENT_TOOLS = "Read,Edit,Write,Glob,Grep,NotebookEdit"
RULES = (
    "You are working for vesper, the owner's assistant, in a copy of their repository. You can "
    "read and edit files here and nothing else: no commands, no web. First read the "
    "repository's CLAUDE.md if it has one (it is not loaded for you) and follow its conventions. "
    "Make the change asked, keep it focused, and end with a short summary: what you changed, and "
    "anything you could not do or check."
)
_STOP_POLL_S = 0.5
_CREATE_NO_WINDOW = 0x08000000

# A seam for the tests: the agent's process. None runs the real Claude Code.
launch: Any = None


@dataclass(frozen=True, slots=True)
class AgentChange:
    """What the gate shows for a hand-over."""

    operation: str
    text: str
    service: str = SERVICE
    effect: str = ("it sends the task, and the code Claude Code reads, to Anthropic under your "
                   "Claude plan")  # fmt: skip
    undo: str = ("nothing of yours changes: the agent works in vesper's own copy, and its changes "
                 "reach your repository only if you apply them")  # fmt: skip
    always_ask: str = ""  # keys found in the repository: the gate asks every time

    def describe(self) -> str:
        return self.text

    def as_dict(self) -> dict[str, Any]:
        return {"operation": self.operation, "target": SERVICE}


@dataclass(slots=True)
class DelegatePlan:
    repo: Path
    base: str
    task: str
    uncommitted: int
    findings: list[str] = field(default_factory=list)  # where keys seem to be (never the values)
    changes: list[AgentChange] = field(default_factory=list)
    acceptance: dict[str, Any] = field(default_factory=dict)

    def as_trace_detail(self) -> dict[str, Any]:
        """For ``plan_json``: which commit and how many findings; never the task or the code."""
        task_sha256 = hashlib.sha256(self.task.encode()).hexdigest()
        found = len(self.findings)
        return {"agent": {"base": self.base, "uncommitted": self.uncommitted,
                          "key_findings": found, "task_sha256": task_sha256,
                          "acceptance_sha256": hashlib.sha256(json.dumps(
                              self.acceptance, sort_keys=True).encode()).hexdigest()}}  # fmt: skip

    def as_job(self) -> dict[str, Any]:
        return {"repo": str(self.repo), "base": self.base, "task": self.task,
                "uncommitted": self.uncommitted, "findings": self.findings,
                "acceptance": self.acceptance}  # fmt: skip

    @classmethod
    def from_job(cls, data: dict[str, Any]) -> "DelegatePlan":
        plan = cls(Path(data["repo"]), str(data["base"]), str(data["task"]),
                   int(data["uncommitted"]), list(data.get("findings") or []))  # fmt: skip
        plan.acceptance = dict(data.get("acceptance") or {})
        plan.changes = [_change(plan)]
        return plan


def _check_task(task: str) -> None:
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

    result = EgressGate(Redactor()).classify(task)
    if exceeds(result.level, Sensitivity.NORMAL):
        kinds = ", ".join(sorted(set(result.kinds))) or "private details"
        raise PlanError(f"the task holds {kinds}, so vesper does not send it to Claude Code; "
                        "say it without them")  # fmt: skip


def _change(plan: DelegatePlan) -> AgentChange:
    left_out = (f"; {plan.uncommitted} uncommitted change(s) are left out" if plan.uncommitted
                else "")  # fmt: skip
    text = (f"copy {plan.repo} at commit {plan.base[:10]} (your last commit{left_out}) into "
            f"vesper's own folder, and have Claude Code work on it: \"{plan.task}\". It may read "
            "and edit files in that copy only: no commands, no web, no other tools; up to "
            f"{AGENT_TIMEOUT_S // 60} minutes")  # fmt: skip
    asks = ""
    if plan.acceptance:
        text += (
            f"; acceptance: {len(plan.acceptance['tests'])} committed test file(s), "
            f"at least {plan.acceptance['min_passed']} passing tests in the offline "
            f"container; allowed paths: {', '.join(plan.acceptance['allowed_paths'])}"
        )
    outside = [f for f in plan.findings if "(a test or example file)" not in f]
    if outside:
        listed = "; ".join(outside[:5]) + (f"; and {len(outside) - 5} more" if len(outside) > 5
                                           else "")  # fmt: skip
        asks = (f"{len(outside)} line(s) in the repository look like keys, and the agent may "
                f"read them: {listed}")  # fmt: skip
    return AgentChange("delegate", text, always_ask=asks)


def plan_delegate(
    task: str = "", folder: str = "", asked: str = "", acceptance: str = ""
) -> DelegatePlan:
    from vesper.core import reposcan
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    task = " ".join(str(task or "").split())
    if not task:
        raise PlanError("say what the coding agent should do")
    if not folder:
        raise PlanError('say which repository, by its folder: "... in D:\\code\\project"')
    where = Path(folder)
    if not where.is_absolute():
        raise PlanError(f"{folder} is not a full path; vesper never guesses where a repository is")
    if not where.is_dir():
        raise PlanError(f"{where} is not a folder")
    _check_task(task)
    try:
        resolve_binary("claude_code")
    except BinaryUnavailableError as error:
        raise PlanError(
            f"Claude Code is not installed where vesper looks for it ({error})"
        ) from None
    try:
        top = reposcan.top_level(where)
        base = reposcan.git(top, "rev-parse", "HEAD").strip()
        status = reposcan.git(top, "status", "--porcelain")
        tracked = reposcan.tracked_files(top)
    except reposcan.RepoError as error:
        raise PlanError(f"{where} is not in a git repository with a commit ({error})") from None
    size = sum((top / name).stat().st_size for name in tracked if (top / name).is_file())
    if size > MAX_REPO_MB * 1_048_576:
        raise PlanError(f"its tracked files are {size // 1_048_576} MB, over the {MAX_REPO_MB} MB "
                        "a copy may take")  # fmt: skip
    found = reposcan.scan(top, tracked)
    if any(f.kind == "canary" for f in found.findings):  # S2: never copied out with a canary
        from vesper.safety import canaries

        raise PlanError(canaries.stop_repository("code.delegate"))
    plan = DelegatePlan(top, base, task, len([s for s in status.splitlines() if s.strip()]),
                        [f.describe() for f in found.findings])  # fmt: skip
    plan.changes = [_change(plan)]
    if acceptance:
        from vesper.core.code_acceptance import contract

        plan.acceptance = contract(acceptance, plan.repo, plan.base)
        plan.changes = [_change(plan)]
    return plan


# ------------------------------------------------------------------ the agent's run
def _git(gitdir: Path, copy: Path, *args: str) -> str:
    """git on the agent's copy, from its git folder beside it (never one found in the copy)."""
    from vesper.core import reposcan

    no_hooks = gitdir.parent / "no-hooks"
    return reposcan.git(copy, "--git-dir", str(gitdir), "--work-tree", str(copy),
                        "-c", f"core.hooksPath={no_hooks}", "-c", "core.autocrlf=false",
                        "-c", "core.symlinks=false", "-c", "submodule.recurse=false",
                        *args)  # fmt: skip


def _clone(repo: Path, base: str, copy: Path, gitdir: Path) -> None:
    """``base`` of ``repo`` into ``copy``: that one commit fetched shallow into a bare ``gitdir``
    beside it, then checked out into ``copy``, which holds the files and no git folder. No
    history: the agent cannot use it, and a full clone of vesper's own repository took 16 s of
    the 21 a hand-over cost (3,745 object files copied, then written out), a shallow one 4 s."""
    from vesper.core.binaries import resolve_binary

    work = gitdir.parent
    no_hooks = work / "no-hooks"
    no_hooks.mkdir(parents=True, exist_ok=True)
    git = [str(resolve_binary("git")), "-c", "protocol.allow=never",
           "-c", "protocol.file.allow=always", "-c", f"core.hooksPath={no_hooks}",
           "-c", "core.symlinks=false", "-c", "core.fsmonitor=false",
           "-c", "core.autocrlf=false"]  # fmt: skip
    environment = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
                   "HOME": str(work)}  # fmt: skip
    steps = [
        [*git, "init", "--quiet", "--bare", str(gitdir)],
        [*git, "--git-dir", str(gitdir), "fetch", "--quiet", "--depth=1", "--no-tags",
         "--no-write-fetch-head", "--no-recurse-submodules", "--", str(repo), base],
    ]  # fmt: skip
    for command in steps:
        done = subprocess.run(  # noqa: S603 - a fixed program and argument list, no shell
            command, env=environment, capture_output=True, timeout=600,
            stdin=subprocess.DEVNULL, creationflags=_CREATE_NO_WINDOW, check=False,
        )  # fmt: skip
        if done.returncode != 0:
            said = done.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["?"]
            raise PlanError(f"the copy could not be made: {said[0][:200]}")
    copy.mkdir()
    _git(gitdir, copy, "checkout", "--quiet", "-f", "-B", "vesper-agent", base)


# What the copy's git folder holds that could make git run a command: checked before and after.
_CONTROL = ("config", "commondir", "info/attributes", "info/exclude", "objects/info/alternates")


def _control_digest(gitdir: Path) -> str:
    digest = hashlib.sha256()
    for name in _CONTROL:
        found = gitdir / name
        digest.update(name.encode() + b"\0")
        digest.update(found.read_bytes() if found.is_file() else b"(none)")
    return digest.hexdigest()


def _git_folder_in(copy: Path) -> str:
    """A git folder or file the agent made in the copy, relative (``""`` when there is none)."""
    for folder, folders, files in os.walk(copy):
        for name in folders + files:
            if name.lower() == ".git":
                return Path(folder, name).relative_to(copy).as_posix()
    return ""


def _rule_path(place: Path) -> str:
    """An absolute folder in Claude Code's permission-rule form (``//c/Users/...`` on Windows)."""
    posix = place.resolve().as_posix()
    if len(posix) > 1 and posix[1] == ":":
        return f"//{posix[0].lower()}{posix[2:]}"
    return "/" + posix


def settings_for(gitdir: Path | None) -> dict[str, Any]:
    """Claude Code's settings for one run (passed with ``--settings``): every hook off, and
    vesper's own folder and the copy's git folder denied to it, read or written."""
    from vesper.core.paths import home

    places = [home()] + ([gitdir] if gitdir is not None else [])
    deny = [f"{tool}({_rule_path(place)}/**)" for place in places for tool in ("Read", "Edit")]
    return {"disableAllHooks": True, "permissions": {"deny": deny}}


def command_for(task: str, gitdir: Path | None = None, acceptance: dict | None = None) -> list[str]:
    """Claude Code's exact command line: headless, reading and editing files only."""
    from vesper.core.binaries import resolve_binary

    rules = RULES
    if acceptance:
        rules += "\nOwner acceptance contract (additional constraints): " + json.dumps(
            {k: v for k, v in acceptance.items() if k != "snapshots"}, allow_nan=False
        )
    return [str(resolve_binary("claude_code")), "-p", task, "--output-format", "json",
            "--permission-mode", "acceptEdits", "--tools", AGENT_TOOLS, "--strict-mcp-config",
            "--setting-sources", "user", "--settings", json.dumps(settings_for(gitdir)),
            "--disable-slash-commands", "--no-session-persistence",
            "--append-system-prompt", rules]  # fmt: skip


def _kill_tree(process: subprocess.Popen) -> None:
    from vesper.core.processes import kill_tree

    kill_tree(process)


def _contain(pid: int) -> Any:
    """A Windows job that ends the agent, and what it started, when vesper ends; nothing is
    capped (core/processes.py)."""
    from vesper.core.processes import contain

    return contain(pid)


def _release(job: Any) -> None:
    """Closing the job ends anything the agent left running."""
    from vesper.core.processes import release

    release(job)


def _run_claude(
    command: list[str], cwd: Path, should_stop: Any, timeout_s: float
) -> tuple[int, str, str]:
    """Claude Code in ``cwd``: (exit code, its JSON answer, its last error lines)."""
    from vesper.capabilities.actions.clone import Cancelled

    process = subprocess.Popen(  # noqa: S603 - the owner's Claude Code, an argument list, no shell
        command, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, creationflags=_CREATE_NO_WINDOW,
    )  # fmt: skip
    job = _contain(process.pid)
    out: list[bytes] = []
    err: list[bytes] = []
    readers = [
        threading.Thread(
            target=lambda s=stream, sink=sink: sink.append(s.read()), daemon=True
        )  # fmt: skip
        for stream, sink in ((process.stdout, out), (process.stderr, err))
        if stream
    ]
    for reader in readers:
        reader.start()
    try:
        deadline = time.monotonic() + timeout_s
        while process.poll() is None:
            if should_stop is not None and should_stop():
                _kill_tree(process)
                raise Cancelled("stopped on request")
            if time.monotonic() > deadline:
                _kill_tree(process)
                raise PlanError(f"Claude Code did not finish within {int(timeout_s // 60)} minutes")
            time.sleep(_STOP_POLL_S)
    finally:
        _release(job)
    for reader in readers:
        reader.join(5)
    stdout = b"".join(out).decode("utf-8", "replace")
    stderr = b"".join(err).decode("utf-8", "replace").strip().splitlines()[-3:]
    return process.returncode or 0, stdout, " ".join(stderr)[:400]


def changed_files(gitdir: Path, copy: Path) -> list[dict[str, Any]]:
    """The agent's changes in the copy: path, status (added, modified, deleted), lines."""
    _git(gitdir, copy, "add", "--all")
    numstat = _git(gitdir, copy, "diff", "--cached", "--numstat", "--no-renames",
                   "--no-ext-diff", "--no-textconv", "-z")  # fmt: skip
    statuses = _git(gitdir, copy, "diff", "--cached", "--name-status", "--no-renames", "-z")
    status_of: dict[str, str] = {}
    parts = [p for p in statuses.split("\0") if p]
    for code, path in zip(parts[0::2], parts[1::2], strict=False):
        status_of[path] = {"A": "added", "D": "deleted"}.get(code[:1], "modified")
    files = []
    for entry in numstat.split("\0"):
        if not entry.strip():
            continue
        added, removed, path = entry.split("\t", 2)
        files.append({"path": path, "status": status_of.get(path, "modified"),
                      "added": int(added) if added.isdigit() else 0,
                      "removed": int(removed) if removed.isdigit() else 0,
                      "binary": added == "-"})  # fmt: skip
    return files


class DelegateAction:
    """``code.delegate``: calling it plans; ``apply`` runs the agent once, as a job."""

    cancellable = True  # the executor hands a job's stop check to apply

    def __call__(self, **params: Any) -> DelegatePlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> DelegatePlan:
        return plan_delegate(**params)

    def from_job(self, data: dict[str, Any]) -> DelegatePlan:
        return DelegatePlan.from_job(data)

    def apply(self, plan: DelegatePlan, *, journal: Any, trace_id: str,
              should_stop: Any = None) -> dict[str, Any]:  # fmt: skip
        from vesper.memory import agentruns

        work = agentruns.work_root() / trace_id
        copy, gitdir = work / "repo", work / "git"
        patch_file = agentruns.patch_path(trace_id)
        change = plan.changes[0].as_dict() if plan.changes else {"operation": "delegate"}
        if work.exists():  # a job tried again after vesper stopped mid-run: never a second agent
            with agentruns.AgentStore(key=agentruns.store_key()) as runs:
                for earlier in runs.for_trace(trace_id):
                    if earlier.state == "working":
                        runs.finish(earlier.id, state="failed",
                                    summary="vesper stopped while the agent worked")  # fmt: skip
            reason = f"an earlier attempt's copy is still at {work}; ask again to start afresh"
            return {"planned": 1, "worked": [], "skipped": [{**change, "reason": reason}]}
        work.mkdir(parents=True)
        try:
            _clone(plan.repo, plan.base, copy, gitdir)
        except (PlanError, OSError, subprocess.TimeoutExpired) as error:
            return {"planned": 1, "worked": [], "skipped": [{**change, "reason": str(error)}]}
        with agentruns.AgentStore(key=agentruns.store_key()) as runs:
            run_id = runs.add(repo=str(plan.repo), base=plan.base, task=plan.task,
                              copy=str(copy), trace_id=trace_id)  # fmt: skip
        digest = _control_digest(gitdir)
        with agentruns.AgentStore(key=agentruns.store_key()) as runs:
            runs.set_acceptance(run_id, {"plan": plan.acceptance, "git_control": digest})
        state, summary, cost, turns, files = "failed", "", None, None, []
        try:
            runner = launch or _run_claude
            command = command_for(plan.task, gitdir, plan.acceptance)
            code, stdout, stderr = runner(command, copy, should_stop,
                                          AGENT_TIMEOUT_S)  # fmt: skip
            answer = _answer(stdout)
            summary = str(answer.get("result") or "")[:20_000]
            cost = answer.get("total_cost_usd") if isinstance(answer.get("total_cost_usd"),
                                                              int | float) else None  # fmt: skip
            turns = answer.get("num_turns")
            made = _git_folder_in(copy)
            if code != 0 or answer.get("is_error"):
                summary = summary or stderr or f"Claude Code ended with code {code}"
            elif made:
                summary = (f"the agent made a git folder in the copy ({made}), so its work is not "
                           "read (a repository's settings there could run a command)")  # fmt: skip
            elif _control_digest(gitdir) != digest:
                summary = ("the copy's git settings changed while the agent worked, so its work "
                           "is not read (a setting there can run a command)")  # fmt: skip
            else:
                files = changed_files(gitdir, copy)
                patch = _git(gitdir, copy, "diff", "--cached", "--no-ext-diff", "--no-textconv",
                             "--no-renames", "--binary")  # fmt: skip
                if len(patch.encode()) <= MAX_PATCH_BYTES:
                    patch_file.parent.mkdir(parents=True, exist_ok=True)
                    patch_file.write_bytes(patch.encode("utf-8"))
                state = "done"
        except Exception as error:  # noqa: BLE001 - recorded with the run, then raised for the job
            with agentruns.AgentStore(key=agentruns.store_key()) as runs:
                stopped = type(error).__name__ == "Cancelled"
                runs.finish(run_id, state="stopped" if stopped else "failed",
                            summary=str(error)[:500])  # fmt: skip
            raise
        with agentruns.AgentStore(key=agentruns.store_key()) as runs:
            runs.finish(run_id, state=state, summary=summary, files=files, cost_usd=cost)
        worked = {**change, "agent_run_id": run_id, "files": len(files),
                  "added": sum(f["added"] for f in files),
                  "removed": sum(f["removed"] for f in files)}  # fmt: skip
        result: dict[str, Any] = {
            "planned": 1, "worked": [worked] if state == "done" else [],
            "skipped": [] if state == "done" else [{**change, "reason": summary[:300]}],
            "agent_run_id": run_id, "summary": summary, "files": files,
            "patch": str(patch_file) if state == "done" and patch_file.is_file() else "",
            "cost_usd": cost, "turns": turns,
            "acceptance": "pending",
        }  # fmt: skip
        return result


def _answer(stdout: str) -> dict[str, Any]:
    """Claude Code's JSON answer (the last JSON object it printed)."""
    for line in reversed([line for line in stdout.strip().splitlines() if line.strip()]):
        with contextlib.suppress(ValueError):
            found = json.loads(line)
            if isinstance(found, dict):
                return found
    with contextlib.suppress(ValueError):
        found = json.loads(stdout)
        if isinstance(found, dict):
            return found
    return {}


def delegate_egress(task: str = "", folder: str = "", **_: object) -> list[tuple[str, str]]:
    return [(f"the task \"{task}\" and the code Claude Code reads from a copy of the repository "
             "(through your Claude Code, under your plan)", "api.anthropic.com")]  # fmt: skip


# ------------------------------------------------------------------ taking the changes
@dataclass(frozen=True, slots=True)
class FileChange:
    operation: str  # "edit" | "create" | "mkdir" | "trash"
    target: Path
    content: bytes | None = None
    before_sha256: str | None = None  # edit, trash: the owner's file as planned
    note: str = ""

    def describe(self) -> str:
        if self.operation == "mkdir":
            return f"make folder {self.target}"
        if self.operation == "trash":
            return f"send to the Recycle Bin {self.target} (the agent deleted it)"
        if self.operation == "create":
            return f"create file {self.target} ({self.note})"
        return f"change {self.target} ({self.note})"

    def as_dict(self) -> dict[str, Any]:
        entry: dict[str, Any] = {"operation": self.operation, "target": str(self.target)}
        if self.content is not None:
            entry["bytes"] = len(self.content)
            entry["sha256"] = hashlib.sha256(self.content).hexdigest()
        if self.before_sha256:
            entry["before_sha256"] = self.before_sha256
        return entry


@dataclass(slots=True)
class ApplyPlan:
    run_id: int
    repo: Path
    changes: list[FileChange] = field(default_factory=list)
    left_alone: list[dict[str, str]] = field(default_factory=list)
    acceptance_bindings: dict[str, Any] = field(default_factory=dict)

    def as_trace_detail(self) -> dict[str, Any]:
        return {"changes": [c.as_dict() for c in self.changes], "left_alone": self.left_alone,
                "agent_run_id": self.run_id}  # fmt: skip


def _base_bytes(repo: Path, base: str, path: str) -> bytes:
    from vesper.core.binaries import resolve_binary

    command = [str(resolve_binary("git")), "-c", "core.fsmonitor=false", "-c", "core.hooksPath=",
               "-C", str(repo), "cat-file", "blob", f"{base}:{path}"]  # fmt: skip
    environment = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_CONFIG_GLOBAL": os.devnull}  # fmt: skip
    done = subprocess.run(  # noqa: S603 - a fixed program and argument list, no shell
        command, env=environment, capture_output=True, timeout=60, stdin=subprocess.DEVNULL,
        creationflags=_CREATE_NO_WINDOW, check=False,
    )  # fmt: skip
    if done.returncode != 0:
        raise PlanError(f"git could not read {path} at {base[:10]}")
    return done.stdout


def _same_text(a: bytes, b: bytes) -> bool:
    return a.replace(b"\r\n", b"\n") == b.replace(b"\r\n", b"\n")


def _like_owner(content: bytes, owner: bytes | None) -> bytes:
    """The agent's bytes in the owner's line endings (a CRLF checkout stays CRLF)."""
    if owner is not None and b"\r\n" in owner:
        return content.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return content


def plan_apply(asked: str = "", run: int = 0) -> ApplyPlan:
    from vesper.capabilities.actions.filesystem import _checked  # noqa: PLC2701 - one path guard
    from vesper.memory import agentruns

    store = agentruns.open_if_any(key=agentruns.store_key())
    if store is None:
        raise PlanError("no coding agent has finished work here yet")
    with store:
        chosen = store.get(run) if run else store.latest(states=("done",))
    if chosen is None or chosen.state != "done":
        raise PlanError("no coding agent's finished work is waiting to be applied")
    from vesper.core.code_acceptance import require_passed

    try:
        require_passed(chosen)
    except ValueError as error:
        raise PlanError(str(error)) from None
    repo, copy = Path(chosen.repo), Path(chosen.copy)
    if not copy.is_dir():
        raise PlanError(f"the agent's copy is gone ({copy}); its changes cannot be read")
    plan = ApplyPlan(chosen.id, repo)
    plan.acceptance_bindings = dict(chosen.validation["bindings"])
    resolved: dict[Path, Path] = {}
    made: set[Path] = set()
    for entry in chosen.files:
        relative = str(entry["path"])
        parts = Path(relative).parts
        if ".." in parts or parts[:1] == (".git",) or Path(relative).is_absolute():
            plan.left_alone.append({"target": relative, "reason": "outside the repository"})
            continue
        target = repo / relative
        binary = bool(entry.get("binary"))  # bytes as they are: no line endings to follow
        if target.suffix.lower() in EXECUTABLE_SUFFIXES:
            plan.left_alone.append({"target": relative, "reason": "a file Windows runs: apply "
                                    "it yourself from the patch"})  # fmt: skip
            continue
        try:
            _checked(target, resolved)
        except PlanError as error:
            raise PlanError(f"{error}: review the patch and apply it yourself") from None
        status = entry.get("status")
        owner = target.read_bytes() if target.is_file() else None
        if status == "added":
            if target.exists():
                raise PlanError(f"{relative} exists in your repository now: a conflict, nothing "
                                "is written")  # fmt: skip
            content = (copy / relative).read_bytes()
            missing = []
            parent = target.parent
            while not parent.exists() and parent not in made and parent != repo:
                missing.append(parent)
                parent = parent.parent
            for folder in reversed(missing):
                plan.changes.append(FileChange("mkdir", folder))
                made.add(folder)
            plan.changes.append(FileChange("create", target, content,
                                           note=f"+{entry.get('added', 0)} lines"))  # fmt: skip
            continue
        base = _base_bytes(repo, chosen.base, relative)
        unchanged = owner == base if binary else owner is not None and _same_text(owner, base)
        if owner is None or not unchanged:
            raise PlanError(f"{relative} changed in your repository since the agent started: a "
                            "conflict, nothing is written")  # fmt: skip
        before = hashlib.sha256(owner).hexdigest()
        if status == "deleted":
            plan.changes.append(FileChange("trash", target, before_sha256=before))
            continue
        content = (copy / relative).read_bytes()
        if not binary:
            content = _like_owner(content, owner)
        note = f"+{entry.get('added', 0)} -{entry.get('removed', 0)} lines"
        plan.changes.append(FileChange("edit", target, content, before, note))
    if not plan.changes:
        raise PlanError("the agent's work changes nothing that can be applied here")
    require_passed(chosen)
    return plan


def write_changes(changes: list[FileChange], journal: Any, trace_id: str
                  ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # fmt: skip
    """Each change through the undo journal, re-checking at the last moment: (applied, skipped)."""
    from vesper.safety.undo import UndoError

    applied, skipped = [], []
    for change in changes:
        try:
            if change.operation == "mkdir":
                entry = journal.make_dir(trace_id, change.target)
            elif change.operation == "create":
                data = change.content or b""
                entry = journal.create_file(trace_id, change.target,
                                            lambda handle, d=data: handle.write(d))  # fmt: skip
            else:
                if not change.target.is_file():
                    raise UndoError(f"{change.target} is gone since it was planned")
                now = hashlib.sha256(change.target.read_bytes()).hexdigest()
                if now != change.before_sha256:
                    raise UndoError(f"{change.target.name} was changed since it was planned; "
                                    "nothing was overwritten")  # fmt: skip
                if change.operation == "trash":
                    entry = journal.trash(trace_id, change.target)
                else:
                    data = change.content or b""
                    entry = journal.overwrite(
                        trace_id, change.target, lambda handle, d=data: handle.write(d)
                    )
        except (UndoError, OSError) as error:
            skipped.append({**change.as_dict(), "reason": str(error)})
            continue
        applied.append({**change.as_dict(), "undo_id": entry.id})
    return applied, skipped


class ApplyAction:
    """``code.apply_agent_changes``: calling it plans; ``apply`` writes through the journal."""

    def __call__(self, **params: Any) -> ApplyPlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> ApplyPlan:
        return plan_apply(**params)

    def apply(self, plan: ApplyPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        from vesper.core.code_acceptance import require_passed
        from vesper.memory import agentruns

        with agentruns.AgentStore(key=agentruns.store_key()) as runs:
            chosen = runs.get(plan.run_id)
        if chosen is None or chosen.state != "done":
            raise PlanError("the coding handoff is no longer waiting for application")
        require_passed(chosen)
        if chosen.validation["bindings"] != plan.acceptance_bindings:
            raise PlanError("the acceptance contract changed after review; review a fresh plan")

        applied, skipped = write_changes(plan.changes, journal, trace_id)
        if applied and not skipped:
            with agentruns.AgentStore(key=agentruns.store_key()) as runs:
                runs.mark_applied(plan.run_id)
        return {"planned": len(plan.changes), "applied": applied, "skipped": skipped,
                "journal": str(journal.directory), "left_alone": plan.left_alone,
                "agent_run_id": plan.run_id}  # fmt: skip


delegate = DelegateAction()
apply_changes = ApplyAction()
