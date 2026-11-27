"""git for the GitHub upgrade (2026-11-27, documents/github-expert.md section 3).

Every git command a git or GitHub capability runs goes through ``run`` (or ``push``/``fetch``):

- **the program** is the project's MinGit (``KNOWN_BINARIES["git"]``), never one found on ``PATH``;
- **no system config**, and the owner's global config **filtered** (``KEPT``: who commits, line
  endings, HTTP settings; never a credential helper, an ``insteadOf`` rewrite, an alias, a pager or
  a program to run), written for the one command into a private temporary file;
- **nothing of the environment** but what git and the owner's hooks need (``GIT_*`` variables of
  the caller, such as ``GIT_DIR``, never reach it);
- **reads** never run hooks or fsmonitor; **writes** say so (``write=True``), and only a write
  asked with ``hooks=True`` runs the repository's own hooks (``git commit``: the owner's answer to
  question 3), with a time limit, in a job object;
- **the network** (``push``, ``fetch``) only to ``https://github.com/owner/name``
  (``check_remote``), redirects off, no credential helper, no prompt, and the token as a one-call
  ``http.extraHeader`` in ``GIT_CONFIG_*`` environment variables: never on the command line,
  never in a file.
"""

import base64
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

READ_TIMEOUT_S = 60.0
WRITE_TIMEOUT_S = 120.0
HOOK_TIMEOUT_S = 300.0  # a repository's pre-commit hooks (lint, format) on a large change
NETWORK_TIMEOUT_S = 300.0
OUTPUT_LINES = 12  # a refusal keeps git's (or a hook's) last lines, redacted
_CREATE_NO_WINDOW = 0x08000000

# The owner's global settings vesper keeps (lower case, as git reports them): what makes a commit
# the owner's (identity, line endings) and how their HTTP is set up. Nothing that runs a program,
# rewrites an address or supplies a credential.
KEPT = frozenset({
    "user.name", "user.email", "core.autocrlf", "core.eol", "core.safecrlf",
    "core.quotepath", "http.postbuffer", "http.version", "init.defaultbranch",
    "i18n.commitencoding", "i18n.logoutputencoding",
})  # fmt: skip
_GITHUB_REMOTE = re.compile(
    r"^https://github\.com/(?P<owner>[A-Za-z0-9][\w.-]{0,38})/(?P<name>[A-Za-z0-9][\w.-]{0,99}?)"
    r"(?:\.git)?/?$"
)


class GitError(RuntimeError):
    """git refused, or could not run. ``output`` is its last lines (redacted), for the person."""

    def __init__(self, said: str, output: str = "") -> None:
        super().__init__(said)
        self.output = output


@dataclass(frozen=True, slots=True)
class Done:
    """A finished command: its output, and git's own messages (a push reports on stderr)."""

    stdout: str
    stderr: str


# ------------------------------------------------------------------ the owner's config
def owner_config_path() -> Path:
    """The owner's global git config (a seam: tests point it at a scratch file)."""
    home = os.environ.get("USERPROFILE") or os.environ.get("HOME") or ""
    return Path(home) / ".gitconfig"


def _git() -> Path:
    from vesper.core.binaries import resolve_binary

    return Path(resolve_binary("git"))


def _bare_environment() -> dict[str, str]:
    environment = {
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TERMINAL_PROMPT": "0",
        "GCM_INTERACTIVE": "never",
        "GIT_ASKPASS": "",
        "SSH_ASKPASS": "",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
    }
    for name in ("USERPROFILE", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA", "COMSPEC", "PATHEXT"):
        if os.environ.get(name):
            environment[name] = os.environ[name]
    environment["HOME"] = os.environ.get("USERPROFILE", "")
    return environment


def filtered_config() -> dict[str, str]:
    """The owner's global settings vesper keeps (``KEPT``), read with git itself."""
    source = owner_config_path()
    if not source.is_file():
        return {}
    environment = _bare_environment()
    environment["GIT_CONFIG_GLOBAL"] = os.devnull
    try:
        done = subprocess.run(  # noqa: S603 - a fixed program and argument list, no shell
            [str(_git()), "config", "--file", str(source), "--list", "-z"],
            env=environment, capture_output=True, timeout=READ_TIMEOUT_S,
            stdin=subprocess.DEVNULL, creationflags=_CREATE_NO_WINDOW, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return {}
    kept: dict[str, str] = {}
    for item in done.stdout.decode("utf-8", "replace").split("\0"):
        key, _, value = item.partition("\n")
        if key.lower() in KEPT:
            kept[key.lower()] = value
    return kept


def identity() -> tuple[str, str]:
    """Who a commit is made as: the owner's ``user.name`` and ``user.email``."""
    kept = filtered_config()
    return kept.get("user.name", ""), kept.get("user.email", "")


def _config_text(kept: dict[str, str]) -> str:
    sections: dict[str, list[str]] = {}
    for key, value in kept.items():
        section, _, name = key.partition(".")
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        sections.setdefault(section, []).append(f'\t{name} = "{escaped}"')
    return "".join(
        f"[{section}]\n" + "\n".join(lines) + "\n" for section, lines in sections.items()
    )


# ------------------------------------------------------------------ running git
_READ_OVERRIDES = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=NUL", "-c", "core.pager=",
                   "-c", "credential.helper=", "-c", "protocol.allow=never")  # fmt: skip
_WRITE_OVERRIDES = ("-c", "core.fsmonitor=false", "-c", "core.pager=", "-c", "credential.helper=",
                    "-c", "protocol.allow=never", "-c", "gc.auto=0")  # fmt: skip


def _redacted_tail(text: str) -> str:
    from vesper.safety.redaction import Redactor

    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    return Redactor().redact("\n".join(lines[-OUTPUT_LINES:]))


def execute(
    repo: Path,
    *args: str,
    write: bool = False,
    hooks: bool = False,
    extra_env: dict[str, str] | None = None,
    overrides: tuple[str, ...] = (),
    timeout: float | None = None,
    stdin: bytes | None = None,
) -> Done:
    """One git command in ``repo``; ``GitError`` when git refuses or cannot run."""
    if hooks and not write:
        raise ValueError("hooks run only for a write")
    environment = _bare_environment()
    if hooks:  # the owner's hooks find their own programs as they do from the owner's terminal
        environment["PATH"] = os.environ.get("PATH", "")
    environment.update(extra_env or {})
    base = _WRITE_OVERRIDES if write else _READ_OVERRIDES
    if write and not hooks:
        base = (*base, "-c", "core.hooksPath=NUL")
    limit = timeout or (HOOK_TIMEOUT_S if hooks else WRITE_TIMEOUT_S if write else READ_TIMEOUT_S)
    with tempfile.TemporaryDirectory(prefix="vesper-git-") as private:
        config = Path(private) / "gitconfig"
        config.write_text(_config_text(filtered_config()), encoding="utf-8")
        environment["GIT_CONFIG_GLOBAL"] = str(config)
        command = [str(_git()), *base, *overrides, "--no-pager", "-C", str(repo), *args]
        process = subprocess.Popen(  # noqa: S603 - a fixed program and argument list, no shell
            command, env=environment, stdin=subprocess.PIPE if stdin is not None else
            subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=_CREATE_NO_WINDOW,
        )  # fmt: skip
        from vesper.core import processes

        job = processes.contain(process.pid) if hooks or write else None
        try:
            out, err = process.communicate(stdin, timeout=limit)
        except subprocess.TimeoutExpired:
            processes.kill_tree(process)
            raise GitError(f"git did not finish within {int(limit)} s in {repo}") from None
        except OSError as error:
            raise GitError(f"git could not run in {repo}: {type(error).__name__}") from None
        finally:
            processes.release(job)
    stdout = out.decode("utf-8", "replace")
    stderr = err.decode("utf-8", "replace")
    if process.returncode != 0:
        tail = _redacted_tail(stderr + "\n" + stdout)
        last = tail.splitlines()[-1] if tail else f"git exited with {process.returncode}"
        raise GitError(f"git refused: {last[:300]}", output=tail)
    return Done(stdout, stderr)


def run(repo: Path, *args: str, write: bool = False, hooks: bool = False,
        timeout: float | None = None, stdin: bytes | None = None) -> str:  # fmt: skip
    """One git command's output. A command that changes the repository needs ``write=True``."""
    if not write and _writes(args):
        raise ValueError(f"git {args[0]} changes the repository: call it with write=True")
    return execute(Path(repo), *args, write=write, hooks=hooks, timeout=timeout,
                   stdin=stdin).stdout  # fmt: skip


_WRITING_COMMANDS = frozenset({
    "add", "commit", "switch", "checkout", "branch", "reset", "restore", "stash", "merge",
    "rebase", "revert", "cherry-pick", "pull", "push", "fetch", "tag", "rm", "mv", "init",
    "clean", "am", "apply", "update-ref", "remote", "config", "gc", "worktree", "clone",
})  # fmt: skip
# Read-only forms of those commands: listing stashes, branches, remotes, tags; reading a setting.
_READ_FORMS = {
    "stash": ("list", "show"), "branch": ("--list", "-a", "-r", "-v", "-vv", "--show-current",
                                         "--contains", "--merged", "--no-merged", "--format"),
    "remote": ("get-url", "-v", "show"), "config": ("--get", "--get-all", "--list", "-l"),
    "tag": ("--list", "-l"), "worktree": ("list",),
}  # fmt: skip


def _writes(args: tuple[str, ...]) -> bool:
    if not args or args[0] not in _WRITING_COMMANDS:
        return False
    allowed = _READ_FORMS.get(args[0], ())
    return not (len(args) > 1 and any(a.split("=")[0] in allowed for a in args[1:2]))


# ------------------------------------------------------------------ the network
def check_remote(url: str) -> str:
    """The protocol git may use for ``url``: only https to a repository on github.com."""
    found = _GITHUB_REMOTE.match(url or "")
    if found is None:
        raise GitError(
            "vesper pushes and fetches only over https to a repository on github.com "
            f"(https://github.com/owner/name), not {_shown(url)}"
        )
    return "https"


def _shown(url: str) -> str:
    return re.sub(r"//[^/@]+@", "//", url or "(no address)")[:120]


def github_url(repo: str) -> str:
    return f"https://github.com/{repo}.git"


def auth_environment(token: str) -> dict[str, str]:
    """The token for one git call, as GitHub's own checkout action passes it."""
    encoded = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {encoded}",
    }


def remote_url(repo: Path, remote: str = "origin", *, push: bool = False) -> str:
    """The address git would really use for ``remote`` (``insteadOf`` rewrites expanded)."""
    args = ("remote", "get-url", *(("--push",) if push else ()), remote)
    try:
        return execute(Path(repo), *args).stdout.strip()
    except GitError:
        raise GitError(f"{Path(repo).name} has no remote called {remote}") from None


def _network(repo: Path, url: str, args: tuple[str, ...], token: Any, *, hooks: bool) -> Done:
    protocol = check_remote(url)
    if protocol == "https":
        from vesper.capabilities.tools import web

        try:
            web.check_outgoing(url)
        except Exception as error:  # noqa: BLE001 - the gate's or the host check's refusal
            raise GitError(f"{_shown(url)} was not reached: {error}") from None
    secret = token.reveal() if hasattr(token, "reveal") else token
    extra = auth_environment(str(secret)) if secret else {}
    overrides = ("-c", "protocol.allow=never", "-c", f"protocol.{protocol}.allow=always",
                 "-c", "http.followRedirects=false", "-c", "submodule.recurse=false")  # fmt: skip
    return execute(repo, *args, write=True, hooks=hooks, extra_env=extra, overrides=overrides,
                   timeout=NETWORK_TIMEOUT_S)  # fmt: skip


def _plain_branch(branch: str) -> str:
    if not branch or branch.startswith("-") or any(c in branch for c in ":*?[\\ ~^"):
        raise GitError(f"{branch!r} is not a branch vesper pushes")
    return branch


def push(repo: Path, branch: str, *, token: Any, remote: str = "origin") -> Done:
    """``git push -u`` of one branch to the remote's checked address: never forced, never a tag,
    never another branch. The repository's pre-push hook runs, as it does for the owner."""
    branch = _plain_branch(branch)
    url = remote_url(repo, remote, push=True)
    refspec = f"refs/heads/{branch}:refs/heads/{branch}"
    done = _network(Path(repo), url, ("push", "--porcelain", "-u", remote, refspec), token,
                    hooks=True)  # fmt: skip
    return done


def fetch(repo: Path, *refspecs: str, token: Any, remote: str = "origin") -> Done:
    """``git fetch`` of named refs from the remote's checked address (never tags)."""
    for refspec in refspecs:
        if not refspec or refspec.startswith("-"):
            raise GitError(f"{refspec!r} is not something vesper fetches")
    url = remote_url(repo, remote)
    return _network(Path(repo), url, ("fetch", "--no-tags", "--quiet", remote, *refspecs), token,
                    hooks=False)  # fmt: skip
