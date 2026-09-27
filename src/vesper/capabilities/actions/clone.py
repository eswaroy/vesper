"""``gh.clone`` — a public GitHub repository, cloned into a folder the person chose (Phase 4).

The owner's wish list placed clones in Phase 4 as jobs (plan section 33, rev 4): "clone is an
ACTION into a folder the person chose, undoable; ``git`` resolved through ``KNOWN_BINARIES``,
never ``PATH``; repository contents are untrusted input: never executed, never installed".

Two phases, as every ACTION:

- **Plan (read-only)**: the repository must be public and exist (its GitHub metadata, fetched
  through ``web.get``: the egress gate on every hop), its size under ``max_mb``; the folder must
  exist and pass the file actions' guards (no drive root, system folder, home folder itself or
  vesper's own folder); ``<folder>/<name>`` must not exist. The gate shows exactly that:
  "clone github.com/owner/name (N MB) into C:\\...\\name".
- **Apply (a job)**: ``git clone`` into vesper's own run folder
  (``data/runs/<trace id>/<name>``), then **one journalled move** puts the finished clone at the
  confirmed path. Nothing appears in the person's folder until the clone is complete and
  checked, and ``vesper undo`` moves it back out in one step.

``git`` is MinGit from ``tools/git`` (checksum-verified). Its own HTTP stack is the written
exception to "every fetch through ``web.get``", constrained so it cannot go around the gate: the
one address (``https://github.com/<owner>/<name>.git``) passes ``web.check_outgoing`` (the
egress gate and a public host) before git starts; only ``https`` is allowed
(``protocol.allow=never``, ``protocol.https.allow=always``); **redirects are off**
(``http.followRedirects=false``); no credential helper, no terminal prompt, no system or global
git configuration (so none of the person's credentials or settings are used); no submodules;
hooks point at an empty folder; symlinks are checked out as plain files. A clone runs no code
from the repository, and vesper never builds, installs or opens anything in it.

Cancelling kills git's process tree at the next check (half a second); the partial clone stays
in vesper's run folder, never in the person's.
"""

import json
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import PlanError, _checked

MAX_MB_DEFAULT = 2048
CLONE_TIMEOUT_S = 30 * 60
_STOP_POLL_S = 0.5
_REPO_ID = re.compile(r"^[A-Za-z0-9][\w.-]{0,38}/[A-Za-z0-9][\w.-]{0,99}$")
_PERCENT = re.compile(r"(Receiving objects|Resolving deltas|Updating files):\s+(\d+)%")
_CREATE_NO_WINDOW = 0x08000000


class Cancelled(Exception):  # noqa: N818 - the executor recognises it by this name
    """The job was cancelled while cloning: nothing reached the person's folder."""


@dataclass(frozen=True, slots=True)
class CloneChange:
    """What the gate shows: the one new folder the clone becomes."""

    target: Path
    repo: str
    size_mb: float
    operation: str = "clone"

    def describe(self) -> str:
        return f"clone github.com/{self.repo} ({self.size_mb:,.0f} MB) into {self.target}"

    def as_dict(self) -> dict[str, Any]:
        return {"operation": "clone", "target": str(self.target), "repo": self.repo,
                "size_mb": self.size_mb}  # fmt: skip


@dataclass(slots=True)
class ClonePlan:
    repo: str
    folder: Path
    target: Path
    size_mb: float
    default_branch: str
    changes: list[CloneChange] = field(default_factory=list)

    def as_trace_detail(self) -> dict[str, Any]:
        return {"changes": [c.as_dict() for c in self.changes], "branch": self.default_branch}

    def as_job(self) -> dict[str, Any]:
        """Everything the worker needs to apply exactly this plan later (the job row)."""
        return {"repo": self.repo, "folder": str(self.folder), "target": str(self.target),
                "size_mb": self.size_mb, "default_branch": self.default_branch}  # fmt: skip

    @classmethod
    def from_job(cls, data: dict[str, Any]) -> "ClonePlan":
        plan = cls(data["repo"], Path(data["folder"]), Path(data["target"]),
                   float(data["size_mb"]), str(data["default_branch"]))  # fmt: skip
        plan.changes = [CloneChange(plan.target, plan.repo, plan.size_mb)]
        return plan


def clone_egress(repo: str, **_: object) -> list[tuple[str, str]]:
    return [(f"the repository name {repo!r} (its metadata, then git's requests for it)",
             "github.com")]  # fmt: skip


class CloneAction:
    """The ACTION handler: calling it plans (read-only), ``apply`` clones and places."""

    cancellable = True  # the executor hands a job's stop check to apply

    def __init__(self, repo_info=None) -> None:
        self._repo_info = repo_info  # tests inject a fake; None: the real GitHub lookup

    def __call__(self, **params: Any) -> ClonePlan:
        return self.plan(**params)

    def plan(self, repo: str, folder: str, max_mb: float = MAX_MB_DEFAULT) -> ClonePlan:
        if not _REPO_ID.match(repo):
            raise PlanError(f"{repo!r} is not an owner/name repository")
        base = _checked(Path(folder), {})
        if not base.is_dir():
            raise PlanError(f"folder {base} does not exist; vesper does not create it silently")
        name = repo.split("/")[1]
        target = base / name
        if target.exists():
            raise PlanError(f"{target} already exists; a clone never goes into or over it")
        info = self._lookup(repo)
        if str(info.get("id", "")).lower() != repo.lower():
            raise PlanError(f"GitHub answered for {info.get('id')}, not {repo} (renamed?)")
        size_mb = float(info.get("size_kb") or 0) / 1024
        if size_mb > max_mb:
            raise PlanError(f"{repo} is about {size_mb:,.0f} MB, over the {max_mb:,.0f} MB allowed")
        plan = ClonePlan(
            repo, base, target, round(size_mb, 1), str(info.get("default_branch") or "")
        )
        plan.changes = [CloneChange(target, repo, plan.size_mb)]
        return plan

    def from_job(self, data: dict[str, Any]) -> ClonePlan:
        return ClonePlan.from_job(data)

    def apply(
        self, plan: ClonePlan, *, journal: Any, trace_id: str, should_stop: Any = None
    ) -> dict[str, Any]:
        from vesper.core.binaries import resolve_binary
        from vesper.core.paths import data_dir

        work = data_dir() / "runs" / trace_id
        work.mkdir(parents=True, exist_ok=True)
        staging = work / plan.target.name
        if staging.exists():
            raise PlanError(f"a clone from an earlier attempt is still at {staging}")
        url = f"https://github.com/{plan.repo}.git"
        from vesper.capabilities.tools import web

        web.check_outgoing(url)  # the one address git will use: gate, then a public host
        git = resolve_binary("git")
        _run_git(git, url, staging, work, should_stop)
        commit = _git_out(git, staging, "rev-parse", "HEAD")
        files = sum(1 for p in staging.rglob("*") if p.is_file() and ".git" not in p.parts)
        entry = journal.move(trace_id, staging, plan.target)  # the one change to their folder
        change = {"operation": "move", "source": str(staging), "target": str(plan.target),
                  "undo_id": entry.id}  # fmt: skip
        return {
            "planned": 1,
            "applied": [change],
            "skipped": [],
            "journal": str(journal.directory),
            "repo": plan.repo,
            "path": str(plan.target),
            "commit": commit,
            "files": files,
        }

    def _lookup(self, repo: str) -> dict[str, Any]:
        if self._repo_info is not None:
            return self._repo_info(repo)
        from vesper.capabilities.errors import CapabilityError, PreconditionError
        from vesper.capabilities.tools.lookup import gh_repo_facts

        try:
            return gh_repo_facts(repo)
        except (PreconditionError, CapabilityError) as error:
            raise PlanError(str(error)) from None


def _run_git(git: Path, url: str, staging: Path, work: Path, should_stop: Any) -> None:
    no_hooks = work / "no-hooks"
    no_hooks.mkdir(exist_ok=True)
    empty_config = work / "empty-gitconfig"
    empty_config.write_text("", encoding="utf-8")
    command = [
        str(git),
        "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
        "-c", "http.followRedirects=false", "-c", "credential.helper=",
        "-c", f"core.hooksPath={no_hooks}", "-c", "core.symlinks=false",
        "-c", "core.fsmonitor=false", "-c", "submodule.recurse=false",
        "clone", "--no-recurse-submodules", "--progress", "--", url, str(staging),
    ]  # fmt: skip
    environment = {
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "TEMP": str(work), "TMP": str(work), "HOME": str(work),
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(empty_config),
        "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never",
    }  # fmt: skip
    process = subprocess.Popen(  # noqa: S603 - a fixed program and argument list, no shell
        command, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE, creationflags=_CREATE_NO_WINDOW,
    )  # fmt: skip
    tail: list[str] = []
    reader = threading.Thread(target=_read_progress, args=(process, work, tail), daemon=True)
    reader.start()
    deadline = time.monotonic() + CLONE_TIMEOUT_S
    while process.poll() is None:
        if should_stop is not None and should_stop():
            _kill_tree(process)
            raise Cancelled("stopped on request")
        if time.monotonic() > deadline:
            _kill_tree(process)
            raise PlanError(f"the clone did not finish within {CLONE_TIMEOUT_S // 60} minutes")
        time.sleep(_STOP_POLL_S)
    reader.join(5)
    if process.returncode != 0 or not (staging / ".git").is_dir():
        said = " ".join(tail[-2:])[:300] or f"git exited with {process.returncode}"
        raise PlanError(f"git could not clone {url}: {said}")


def _read_progress(process: subprocess.Popen, work: Path, tail: list[str]) -> None:
    """git's progress lines (``\\r``-separated) into ``progress.json`` for ``vesper jobs``."""
    buffer = b""
    last = 0.0
    if process.stderr is None:
        return
    for chunk in iter(lambda: process.stderr.read(256), b""):
        buffer += chunk
        *lines, buffer = re.split(rb"[\r\n]", buffer)
        for raw in lines:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            tail.append(line)
            del tail[:-5]
            found = _PERCENT.search(line)
            if found and time.monotonic() - last >= 1.0:
                last = time.monotonic()
                progress = {"pct": int(found.group(2)), "message": found.group(1).lower()}
                (work / "progress.json").write_text(json.dumps(progress), encoding="utf-8")


def _git_out(git: Path, repo: Path, *args: str) -> str:
    result = subprocess.run(  # noqa: S603 - a fixed program and argument list, no shell
        [str(git), "-C", str(repo), *args], capture_output=True, text=True, check=False,
        env={"SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), "GIT_CONFIG_NOSYSTEM": "1"},
        creationflags=_CREATE_NO_WINDOW, timeout=60,
    )  # fmt: skip
    return result.stdout.strip()


def _kill_tree(process: subprocess.Popen) -> None:
    taskkill = Path(os.environ.get("SYSTEMROOT", "C:/Windows")) / "System32" / "taskkill.exe"
    subprocess.run(  # noqa: S603 - a fixed system program
        [str(taskkill), "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False,
        creationflags=_CREATE_NO_WINDOW,
    )  # fmt: skip
    process.wait(10)


clone = CloneAction()
