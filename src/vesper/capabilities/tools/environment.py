"""Diagnosing environment errors: ``env.diagnose_error``.

The strongest evidence behind any starter capability (126 questions across 42
conversations, 32 months — ``documents/starter-twelve-swaps.md``): a terminal error
about the *environment* rather than the code. A module "not found" although it is
installed, a command "not recognized", a port already taken, a push rejected, a
Windows path breaking a string literal.

This is the thing a hosted chat model structurally cannot do. It cannot see which
interpreter is active, whether a package is installed *in that* interpreter, what
resolves a command, or which branch is behind. vesper runs on the machine where the
error happened, so it reads the answer instead of guessing it.

Two rules are binding, and both come from the swap record:

- **Diagnose, never fix.** Every fact is read-only: an interpreter path, a
  ``find_spec`` probe, a PATH lookup, a socket test, the contents of ``.git``. Fix
  commands are *returned as text*, never run. Running one is ACTION work behind a
  confirmation gate, which Phase 1 does not have.
- **Triggers first.** Pasted tracebacks embed far from short phrasings (43 embedding
  matches against 126 trigger matches), so the error-signature regexes in the spec
  are the primary route here, not a shortcut.

Facts are structured, not prose, because the verifier re-checks each one against the
machine. A diagnosis that says "pandas is not installed in .venv" is either true of
this machine right now or it is a failed run.
"""

import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path

WINDOWS = os.name == "nt"
PROBE_TIMEOUT_S = 15


def diagnose_error(error_text: str, project_path: str = "") -> dict:
    """Classify a pasted error, collect the local facts, and say what would fix it."""
    project = Path(project_path).resolve() if project_path else Path.cwd()
    interpreter = venv_interpreter(project)

    for signature, pattern, build in _RULES:
        match = pattern.search(error_text)
        if match:
            summary, facts, fixes = build(match, project, interpreter)
            return {
                "signature": signature,
                "summary": summary,
                "facts": facts,
                "fix_commands": fixes,
                "interpreter": str(interpreter),
            }

    return {
        "signature": "unrecognised",
        "summary": (
            "This error does not match any signature this tool recognises, so nothing "
            "is claimed about it. The interpreter below is the one this project would use."
        ),
        "facts": [_interpreter_fact(interpreter)],
        "fix_commands": [],
        "interpreter": str(interpreter),
    }


# ---------------------------------------------------------------- read-only probes
# Shared with the verifier, which re-runs them against the returned claims. They are
# the only things here that touch the machine, and none of them changes it.
def probe_package(interpreter: Path, package: str) -> bool:
    """Is ``package`` importable by *that* interpreter? The whole point of the tool."""
    if not _IMPORT_NAME.fullmatch(package) or not interpreter.is_file():
        return False
    code = "import importlib.util as u, sys; sys.exit(0 if u.find_spec(sys.argv[1]) else 1)"
    try:
        completed = subprocess.run(  # absolute interpreter path, argument list, no shell
            [str(interpreter), "-c", code, package],
            capture_output=True,
            timeout=PROBE_TIMEOUT_S,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


def probe_command(command: str) -> str | None:
    """What a command name resolves to, or None. Looked up, never run."""
    return shutil.which(command)


def probe_port(port: int) -> bool:
    """Is the port taken? Tested by binding it and letting go, so nothing is held."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if not WINDOWS:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return True
    return False


def probe_git(project: Path) -> dict:
    """Branch, upstream and whether the two point at the same commit.

    Read out of ``.git`` directly. Running ``git`` here would risk a network fetch,
    and this tool never reaches the network.
    """
    folders = _git_folders(project)
    if folders is None:
        return {"repository": False}
    own, common = folders
    try:
        head = (own / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return {"repository": False}
    if not head.startswith("ref: "):
        return {"repository": True, "detached": True}
    ref = head[5:].strip()
    # The whole name: "feat/x" is one branch (2026-10-24: the text after the last slash was
    # taken, so its upstream was never found and a push to a stray branch was suggested).
    branch = ref.removeprefix("refs/heads/")
    local = _git_ref(common, ref)
    upstream = _upstream(common, branch)
    remote_commit = _git_ref(common, upstream[2]) if upstream else None
    return {
        "repository": True,
        "detached": False,
        "branch": branch,
        "upstream": upstream[1] if upstream else None,
        "remote": upstream[0] if upstream else None,
        "local_commit": local,
        "remote_commit": remote_commit,
        "diverged": bool(local and remote_commit and local != remote_commit),
    }


def _git_folders(project: Path) -> tuple[Path, Path] | None:
    """The repository's own folder (HEAD) and its common one (refs, packed-refs, config).

    The same folder for an ordinary checkout. In a git worktree ``.git`` is a file,
    ``gitdir: <the worktree's folder>``, and that folder's ``commondir`` names the shared one
    (2026-10-24; found 2026-10-07: a worktree was "not a repository")."""
    git = project / ".git"
    if git.is_dir():
        return git, git
    try:
        pointer = git.read_text(encoding="utf-8").strip() if git.is_file() else ""
    except OSError:
        return None
    if not pointer.startswith("gitdir:"):
        return None
    own = Path(pointer[len("gitdir:") :].strip())
    own = own if own.is_absolute() else project / own
    if not (own / "HEAD").is_file():
        return None
    try:
        shared = (own / "commondir").read_text(encoding="utf-8").strip()
    except OSError:
        return own, own
    common = Path(shared) if Path(shared).is_absolute() else own / shared
    return own, common if common.is_dir() else own


def venv_interpreter(project: Path) -> Path:
    """The interpreter this project would use: its own .venv, else the running one."""
    candidate = project / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")
    return candidate if candidate.is_file() else Path(sys.executable)


# ---------------------------------------------------------------- signature rules
def _module_not_found(match: re.Match, project: Path, interpreter: Path) -> tuple:
    package = match.group("package").split(".")[0]
    installed = probe_package(interpreter, package)
    facts = [
        _interpreter_fact(interpreter),
        {
            "kind": "package_present" if installed else "package_missing",
            "subject": package,
            "interpreter": str(interpreter),
            "statement": (
                f"{package} is {'installed' if installed else 'not installed'} in {interpreter}"
            ),
        },
    ]
    if installed:
        summary = (
            f"{package} *is* installed in {interpreter}, so the code that failed ran under a "
            "different interpreter. That is the mismatch to fix, not the package."
        )
        fixes = [
            f'{_quote(interpreter)} -c "import {package}, sys; print(sys.executable)"',
            f"{_quote(interpreter)} -m <your module>   # run it with this interpreter",
        ]
    else:
        summary = (
            f"{package} is not installed in the interpreter this project uses ({interpreter})."
        )
        fixes = [f"{_quote(interpreter)} -m pip install {package}"]
    return summary, facts, fixes


def _not_recognized(match: re.Match, project: Path, interpreter: Path) -> tuple:
    command = match.group("command").strip().strip("'\"")
    resolved = probe_command(command)
    facts = [
        {
            "kind": "command_found" if resolved else "command_missing",
            "subject": command,
            "resolved": resolved,
            "statement": (
                f"{command} resolves to {resolved}" if resolved else f"{command} is not on PATH"
            ),
        }
    ]
    if resolved:
        summary = (
            f"{command} is on PATH now ({resolved}). The shell that failed had a different "
            "PATH — usually a terminal opened before the installation, or a different user."
        )
        fixes = ["# open a new terminal and try again"]
    else:
        summary = f"{command} is not on PATH, so no shell on this machine can run it by name."
        fixes = [
            f"where {command}" if WINDOWS else f"command -v {command}",
            f"# install {command}, or call it by its full path",
        ]
    if command in {"python", "pip"} and interpreter.is_file():
        fixes.append(f"{_quote(interpreter)} -m pip --version   # this project's interpreter")
    return summary, facts, fixes


def _port_in_use(match: re.Match, project: Path, interpreter: Path) -> tuple:
    named = _first(match, "port", "port2")
    port = int(named) if named else 0
    if not port:
        return (
            "A socket address is already in use, but the error does not name the port.",
            [],
            ["netstat -ano" if WINDOWS else "lsof -i -P -n"],
        )
    busy = probe_port(port)
    facts = [
        {
            "kind": "port_busy" if busy else "port_free",
            "subject": port,
            "statement": f"port {port} is {'in use' if busy else 'free'} on 127.0.0.1",
        }
    ]
    if busy:
        summary = f"Port {port} is held by another process right now."
        fixes = (
            [f"netstat -ano | findstr :{port}", 'tasklist /FI "PID eq <pid>"']
            if WINDOWS
            else [f"lsof -i :{port}"]
        )
        fixes.append("# then stop that process, or start yours on a different port")
    else:
        summary = (
            f"Port {port} is free now, so whatever held it has stopped. Starting again should "
            "work; if it fails again, something restarts and takes the port back."
        )
        fixes = []
    return summary, facts, fixes


def _git_rejected(match: re.Match, project: Path, interpreter: Path) -> tuple:
    state = probe_git(project)
    facts = [
        {
            "kind": "git_state",
            "subject": str(project),
            "state": state,
            "statement": _git_statement(state, project),
        }
    ]
    if not state.get("repository"):
        return (
            f"The push was rejected, but {project} is not a git repository, so the command "
            "must have run somewhere else. Run this from the repository.",
            facts,
            [],
        )
    branch = state.get("branch") or "your branch"
    # The summary must not outrun the facts: nothing here fetches, so what is known is
    # what .git already records. Saying "the remote is ahead" when the local refs agree
    # would be a claim the verifier can refute.
    if state.get("detached"):
        summary = (
            "HEAD is detached, so there is no branch to push. Check out a branch first, and "
            "the commits made here will need moving onto it."
        )
        return summary, facts, ["git switch -c <branch-name>"]
    if not state.get("upstream"):
        summary = (
            f"{branch} has no upstream branch configured, so git does not know what this push "
            "should fast-forward from."
        )
        return summary, facts, [f"git push -u origin {branch}"]
    if state.get("diverged"):
        summary = (
            f"{branch} and its upstream already point at different commits in this repository: "
            "the remote has work this branch does not, and git refuses to overwrite it."
        )
    else:
        summary = (
            f"{branch} and its last-fetched upstream agree here, so the remote moved after the "
            "last fetch. Git refuses a push that would drop those newer commits."
        )
    remote = state.get("remote") or "origin"
    upstream = state["upstream"]
    target = branch if upstream == branch else f"{branch}:{upstream}"
    fixes = [
        f"git pull --rebase {remote} {upstream}",
        f"git push {remote} {target}",
        "# never git push --force to a shared branch: it deletes the other commits",
    ]
    return summary, facts, fixes


def _path_escape(match: re.Match, project: Path, interpreter: Path) -> tuple:
    summary = (
        "A Windows path in a string literal is being read as escape sequences: \\U, \\n and "
        '\\t inside "C:\\Users\\..." are not the characters you typed.'
    )
    fixes = [
        r'path = r"C:\Users\you\project"        # a raw string',
        r'path = "C:/Users/you/project"         # forward slashes work on Windows',
        r'path = Path("C:/Users/you/project")   # better still',
    ]
    return summary, [], fixes


def _file_not_found(match: re.Match, project: Path, interpreter: Path) -> tuple:
    raw = _first(match, "path", "path2").strip().strip("'\"")
    if not raw:
        return (
            "A file the program opened does not exist, and the error does not name it. A "
            f"relative path is resolved from the working directory, which is {project}.",
            [_directory_fact(project)],
            [
                f"dir {_quote(project)}" if WINDOWS else f"ls -la {_quote(project)}",
                "# print the path just before opening it, and pass an absolute one",
            ],
        )
    target = Path(raw)
    resolved = target if target.is_absolute() else (project / target)
    exists = resolved.exists()
    facts = [
        {
            "kind": "path_present" if exists else "path_missing",
            "subject": str(resolved),
            "statement": f"{resolved} {'exists' if exists else 'does not exist'}",
        }
    ]
    if exists:
        summary = (
            f"{resolved} does exist, so the program was looking from a different working "
            f"directory. A relative path means 'from wherever the program was started'."
        )
        fixes = [f"# pass the absolute path: {resolved}"]
    else:
        summary = f"{resolved} does not exist. The path, not the code, is what is wrong."
        parent = resolved.parent
        state = "exists" if parent.exists() else "does not exist either"
        summary += f" Its parent {parent} {state}."
        fixes = [f"dir {_quote(parent)}" if WINDOWS else f"ls -la {_quote(parent)}"]
    return summary, facts, fixes


def _permission(match: re.Match, project: Path, interpreter: Path) -> tuple:
    raw = _first(match, "path", "path2").strip().strip("'\"")
    facts = [_directory_fact(project)]
    summary = (
        "Access was denied. On Windows that is usually another program holding the file "
        "open, or a path that needs an elevated terminal — rarely file permissions."
    )
    fixes = ["# close any program holding the file, then try again"]
    if raw:
        target = Path(raw)
        resolved = target if target.is_absolute() else (project / target)
        is_dir = resolved.is_dir()
        facts.append(
            {
                "kind": "path_present" if resolved.exists() else "path_missing",
                "subject": str(resolved),
                "statement": f"{resolved} {'exists' if resolved.exists() else 'does not exist'}",
            }
        )
        if is_dir:
            summary = (
                f"{resolved} is a directory, and the code opened it as a file. That is reported "
                "as a permission error on Windows, which sends people looking for the wrong thing."
            )
            fixes = ["# open a file inside the directory, not the directory itself"]
        else:
            summary = (
                f"Access to {resolved} was denied. On Windows this is usually another program "
                "holding the file open (Excel, Word, an editor), not file permissions."
            )
            fixes = ["# close any program holding the file, then try again"]
    return summary, facts, fixes


def _java_env(match: re.Match, project: Path, interpreter: Path) -> tuple:
    value = os.environ.get("JAVA_HOME", "")
    java = probe_command("java")
    exists = bool(value) and Path(value).is_dir()
    facts = [
        {
            "kind": "env_var_set" if value else "env_var_missing",
            "subject": "JAVA_HOME",
            "value": value,
            "statement": f"JAVA_HOME is {'set to ' + value if value else 'not set'}",
        },
        {
            "kind": "command_found" if java else "command_missing",
            "subject": "java",
            "resolved": java,
            "statement": f"java resolves to {java}" if java else "java is not on PATH",
        },
    ]
    if not value:
        summary = "JAVA_HOME is not set in this environment, and the tool that failed needs it."
    elif not exists:
        summary = f"JAVA_HOME is set to {value}, which is not a directory on this machine."
    else:
        summary = (
            f"JAVA_HOME is set to {value} and it exists, so the failing process did not inherit "
            "it — usually a terminal or service started before it was set."
        )
    fixes = ["# set JAVA_HOME to the JDK directory, then open a new terminal"]
    if java:
        fixes.append(f"# java currently resolves to {java}")
    return summary, facts, fixes


def _venv_activation(match: re.Match, project: Path, interpreter: Path) -> tuple:
    exists = interpreter.is_file()
    facts = [_interpreter_fact(interpreter)]
    summary = (
        "PowerShell's execution policy is blocking the activation script. Activation is only "
        "a convenience, though: calling the interpreter by path does the same thing and needs "
        "no policy change."
    )
    fixes = [f"{_quote(interpreter)} -m pip --version"] if exists else []
    fixes.append("Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned")
    return summary, facts, fixes


_IMPORT_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*")

# Each signature is a regex over the *pasted error*, not over a phrasing of a request.
_RULES: tuple[tuple[str, re.Pattern[str], object], ...] = (
    (
        "module_not_found",
        re.compile(
            r"(?:ModuleNotFoundError|ImportError):\s*No module named\s*['\"]?(?P<package>[\w.]+)"
        ),
        _module_not_found,
    ),
    (
        "not_recognized",
        re.compile(
            r"['\"]?(?P<command>[\w.\-]+)['\"]?\s*(?::\s*command not found"
            r"|is not recognized as (?:an|the name of a) internal or external command"
            r"|is not recognized as the name of a cmdlet)"
        ),
        _not_recognized,
    ),
    (
        "port_in_use",
        re.compile(
            r"(?:Address already in use|EADDRINUSE|Only one usage of each socket address"
            r"|port\s*(?P<port2>\d{2,5})\s*(?:is )?(?:already )?in use)"
            r"(?:[^\n]*?(?::|port\s*)(?P<port>\d{2,5}))?",
            re.IGNORECASE,
        ),
        _port_in_use,
    ),
    (
        "git_rejected",
        re.compile(
            r"!\s*\[rejected\]|Updates were rejected because|failed to push some refs",
            re.IGNORECASE,
        ),
        _git_rejected,
    ),
    (
        "path_escape",
        re.compile(
            r"(?:\(unicode error\)\s*)?['\"]?unicodeescape['\"]?\s*codec can't decode"
            r"|SyntaxError:.*\\U[Xx]?[^\s]*truncated"
            r"|SyntaxWarning: invalid escape sequence",
            re.IGNORECASE,
        ),
        _path_escape,
    ),
    (
        "file_not_found",
        re.compile(
            r"FileNotFoundError:\s*\[Errno 2\][^:]*:\s*['\"](?P<path>[^'\"]+)['\"]"
            r"|No such file or directory:\s*['\"](?P<path2>[^'\"]+)['\"]"
            # The corpus's commonest form names no path at all.
            r"|FileNotFoundError:\s*\[WinError 2\]|The system cannot find the file specified"
        ),
        _file_not_found,
    ),
    (
        "permission",
        re.compile(
            r"PermissionError:\s*\[Errno 13\][^:]*(?::\s*['\"](?P<path>[^'\"]+)['\"])?"
            r"|\[WinError 5\]\s*Access is denied[^:]*(?::\s*['\"](?P<path2>[^'\"]+)['\"])?"
            # Java and Hadoop report it bare, in brackets, with the path before it.
            r"|\(Access is denied\)",
            re.IGNORECASE,
        ),
        _permission,
    ),
    (
        "java_env",
        re.compile(
            r"JAVA_HOME is not set|JAVA_HOME environment variable is not (?:set|defined)"
            r"|Error: JAVA_HOME",
            re.IGNORECASE,
        ),
        _java_env,
    ),
    (
        "venv_activation",
        re.compile(
            r"cannot be loaded because running scripts is disabled on this system"
            r"|UnauthorizedAccess.*Activate\.ps1",
            re.IGNORECASE,
        ),
        _venv_activation,
    ),
)

SIGNATURES = tuple(signature for signature, _, _ in _RULES)


# ---------------------------------------------------------------- helpers
def _first(match: re.Match, *names: str) -> str:
    """The first of several alternative capture groups that matched; "" if none did."""
    groups = match.groupdict()
    return next((groups[name] for name in names if groups.get(name)), "")


def _directory_fact(project: Path) -> dict:
    exists = project.is_dir()
    return {
        "kind": "path_present" if exists else "path_missing",
        "subject": str(project),
        "statement": f"the working directory is {project}",
    }


def _interpreter_fact(interpreter: Path) -> dict:
    exists = interpreter.is_file()
    return {
        "kind": "path_present" if exists else "path_missing",
        "subject": str(interpreter),
        "statement": f"this project's interpreter is {interpreter}",
    }


def _git_ref(git: Path, ref: str) -> str | None:
    loose = git / ref
    if loose.is_file():
        return loose.read_text(encoding="utf-8").strip() or None
    packed = git / "packed-refs"
    if not packed.is_file():
        return None
    for line in packed.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith(("#", "^")):
            continue
        commit, _, name = line.partition(" ")
        if name.strip() == ref:
            return commit
    return None


def _upstream(git: Path, branch: str) -> tuple[str, str, str] | None:
    """The branch's upstream as (remote, its branch name there, the remote-tracking ref), read
    out of .git/config rather than by running git. Names keep their slashes."""
    config = git / "config"
    if not config.is_file():
        return None
    remote = None
    merge = None
    in_branch = False
    for raw in config.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("["):
            in_branch = line.lower().replace('"', "") == f"[branch {branch}]".lower()
            continue
        if not in_branch:
            continue
        key, _, value = line.partition("=")
        if key.strip() == "remote":
            remote = value.strip()
        elif key.strip() == "merge":
            merge = value.strip()
    if not remote or not merge:
        return None
    name = merge.removeprefix("refs/heads/")
    return remote, name, f"refs/remotes/{remote}/{name}"


def _git_statement(state: dict, project: Path) -> str:
    if not state.get("repository"):
        return f"{project} is not a git repository"
    if state.get("detached"):
        return f"{project} is on a detached HEAD"
    branch = state.get("branch")
    if not state.get("upstream"):
        return f"{branch} has no upstream branch configured"
    if state.get("diverged"):
        return f"{branch} and its upstream point at different commits"
    return f"{branch} and its upstream point at the same commit"


def _quote(path: Path | str) -> str:
    text = str(path)
    return f'"{text}"' if " " in text else text
