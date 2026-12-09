"""Scanning a git repository's tracked files for keys and passwords, by rules (2026-10-16, the
engineer features: before a repository is handed to a coding agent, and ``repo.secrets_scan``).

What is read: the files git tracks (``git ls-files``, the project's MinGit, read-only: never
anything git ignores, so ``data/`` and ``.env`` files kept out of git are never read), each at
most ``MAX_FILE_BYTES``, binary files skipped. What is found: everything the redactor knows (key
formats by prefix, ``NAME_PASSWORD=...`` assignments, connection-string passwords, private keys),
by file and line. The value itself is never kept, printed or returned: only where it is and what
kind.

A finding in a test, fixture or example file is marked as such: test suites carry made-up keys on
purpose (vesper's own does, assembled at runtime or plainly fake). It is still listed.
"""

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

MAX_FILE_BYTES = 1_000_000
MAX_FILES = 20_000
_TESTISH = re.compile(
    r"(?i)(?:^|/)(?:tests?|testing|fixtures?|examples?|samples?|spec|__tests__|mocks?)/"
    r"|(?:^|/)(?:test_[^/]*|[^/]*_test\.[^/]+|[^/]*\.example|[^/]*\.sample|conftest\.py)$"
)
_CREATE_NO_WINDOW = 0x08000000


@dataclass(frozen=True, slots=True)
class Finding:
    path: str  # relative to the repository, with forward slashes
    line: int
    kind: str  # the redactor's name for it: "openai_key", "assigned_secret", ...

    @property
    def in_test(self) -> bool:
        return bool(_TESTISH.search(self.path))

    def describe(self) -> str:
        where = " (a test or example file)" if self.in_test else ""
        return f"{self.path}:{self.line}: looks like {self.kind.replace('_', ' ')}{where}"


@dataclass(slots=True)
class Scan:
    findings: list[Finding]
    files: int  # files read
    skipped: int  # binary or too large

    @property
    def outside_tests(self) -> list[Finding]:
        return [f for f in self.findings if not f.in_test]


class RepoError(RuntimeError):
    """The folder is not a git repository, or git could not list it."""


def git(repo: Path, *args: str, timeout: float = 60.0) -> str:
    """One read-only git command in ``repo`` (the project's MinGit; hooks, fsmonitor and any
    pager off; no system or global config)."""
    from vesper.core.binaries import resolve_binary

    command = [str(resolve_binary("git")), "-c", "core.fsmonitor=false", "-c", "core.pager=",
               "-c", "core.hooksPath=", "--no-pager", "-C", str(repo), *args]  # fmt: skip
    import os

    environment = {"SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), "GIT_CONFIG_NOSYSTEM": "1",
                   "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
                   "HOME": os.environ.get("USERPROFILE", ""),
                   "USERPROFILE": os.environ.get("USERPROFILE", "")}  # fmt: skip
    try:
        done = subprocess.run(  # noqa: S603 - a fixed program and argument list, no shell
            command, env=environment, capture_output=True, timeout=timeout,
            stdin=subprocess.DEVNULL, creationflags=_CREATE_NO_WINDOW, check=False,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RepoError(f"git could not run in {repo}: {type(error).__name__}") from None
    if done.returncode != 0:
        said = done.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
        raise RepoError(f"git refused in {repo}: {said[0][:200]}")
    return done.stdout.decode("utf-8", "replace")


def top_level(folder: Path) -> Path:
    """The repository ``folder`` is in (its top), or RepoError when it is not in one."""
    return Path(git(folder, "rev-parse", "--show-toplevel").strip())


def tracked_files(repo: Path) -> list[str]:
    listed = git(repo, "ls-files", "-z").split("\0")
    return [name for name in listed if name][:MAX_FILES]


# An assignment's value, or a connection string's password, counts only when it looks like one:
# long enough, of more than one kind of character, and not a name (`CLIENT_SECRET =
# "google_client_secret"` names a vault entry; measured on vesper's own repository, every one of
# the 32 assignment findings outside its tests was such a name or a placeholder).
_VALUED_KINDS = frozenset({"assigned_secret", "connection_password"})
# A name is words: each part between ".", "_" and "-" letters with at most two digits after them
# ("google_client_secret", "session.vault.has", "api_key_v2"). A random mix ("Zx81kQ0pLm2Nb7Vc")
# is not. A passphrase of words ("hunter-not-real") reads as a name too: the assignment rule's
# trade-off, kept small because keys by their prefixes are always found.
_A_NAME = re.compile(r"[A-Za-z]+\d{0,2}(?:[._\-]+[A-Za-z]+\d{0,2})*[._\-]*")
# Code, not a value: a call, an index, a literal of another kind ("secrets.token_urlsafe(32)",
# "answer.get(", "vault.require([...])" were 20 of the 22 left after the name rule).
_CODE = re.compile(r"[()\[\]{}]")
# Lines worth searching: a key's prefix, or a word a secret is named by. The whole file is never
# searched by the slow patterns (the assignment one took 6.6 s over vesper's 7 MB of tracked text).
_TRIGGER = re.compile(  # matched against the lower-cased line
    r"pass|pwd|secret|token|key|://|bearer|sk-|xai-|r8_|1//|aiza|gsk_|gh[pousr]_|akia|"
    r"hf_|github_pat_|gocspx|ya29\."
)
_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")


def secret_like(value: str) -> bool:
    import math
    from collections import Counter

    value = value.strip("'\"`")  # quotes and markdown's backticks are not the value
    if len(value) < 10 or _A_NAME.fullmatch(value) or _CODE.search(value):
        return False
    classes = sum(bool(re.search(p, value)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z\d]"))
    counts = Counter(value)
    entropy = -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())
    return classes >= 2 and entropy >= 3.0


def _value_of(kind: str, matched: str) -> str:
    if kind == "connection_password":  # scheme://user:PASSWORD@ -> the password
        return matched.rsplit("@", 1)[0].rsplit(":", 1)[-1]
    return matched


def scan(repo: Path, files: list[str] | None = None, *, redactor=None) -> Scan:
    """Every place in the tracked files that holds what looks like a key or a password. Only
    lines holding a trigger are searched, each pattern only where its own literal is (every
    pattern over every line took 23 s on vesper's own repository)."""
    from vesper.safety import canaries
    from vesper.safety.redaction import Redactor

    redactor = redactor or Redactor()
    names = tracked_files(repo) if files is None else files
    watching = canaries.planted() is not None  # S2: a planted canary is a finding too
    findings: list[Finding] = []
    read = skipped = 0
    for name in names:
        path = repo / name
        try:
            if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
                skipped += 1
                continue
            data = path.read_bytes()
        except OSError:
            skipped += 1
            continue
        if b"\0" in data[:8192]:
            skipped += 1
            continue
        read += 1
        text = data.decode("utf-8", "replace")
        relative = name.replace("\\", "/")
        if watching and canaries.sighted(text):
            findings.extend(Finding(relative, number, "canary")
                            for number, line in enumerate(text.split("\n"), start=1)
                            if canaries.sighted(line))  # fmt: skip
        for match in _PRIVATE_KEY.finditer(text):  # a key spans lines: searched whole
            line_of = text.count("\n", 0, match.start()) + 1
            findings.append(Finding(relative, line_of, "private_key"))
        lowered = text.lower().split("\n")  # a case-blind regex was 6x slower (5.2 s)
        for number, line in enumerate(text.split("\n"), start=1):
            if number > len(lowered) or not _TRIGGER.search(lowered[number - 1]):
                continue
            for kind, value in _line_secrets(line, redactor):
                if kind in _VALUED_KINDS and not secret_like(_value_of(kind, value)):
                    continue
                findings.append(Finding(relative, number, kind))
    return Scan(sorted(set(findings), key=lambda f: (f.path, f.line)), read, skipped)


# Each key format's own literal, lower-cased: a pattern runs only on a line holding it.
_PREFIX = {
    "anthropic_key": ("sk-ant-",), "openai_key": ("sk-",), "google_api_key": ("aiza",),
    "groq_key": ("gsk_",), "xai_key": ("xai-",),
    "github_token": ("ghp_", "gho_", "ghu_", "ghs_", "ghr_"), "aws_access_key": ("akia",),
    "bearer_token": ("bearer",), "google_client_secret": ("gocspx-",),
    "google_access_token": ("ya29.",), "google_refresh_token": ("1//",),
    "huggingface_token": ("hf_",), "replicate_token": ("r8_",),
    "github_fine_grained_token": ("github_pat_",), "telegram_bot_token": (":",),
}  # fmt: skip
_NAMED_BY = ("pass", "pwd", "secret", "token", "key")


def _line_secrets(line: str, redactor: object) -> list[tuple[str, str]]:
    """(kind, matched text) for one line: the redactor's own patterns, each tried only where its
    literal appears (the same findings as ``Redactor.find``, in a fraction of the time)."""
    from vesper.safety import redaction

    low = line.lower()
    found: list[tuple[str, str]] = []
    for name, pattern in redaction._PATTERNS:  # noqa: SLF001 - the redactor's own patterns
        prefixes = _PREFIX.get(name)
        if prefixes is None or not any(p in low for p in prefixes):
            continue
        found.extend((name, m.group()) for m in pattern.finditer(line))
    if "://" in low and "@" in line:
        conn = redaction._CONNECTION_PASSWORD  # noqa: SLF001
        found.extend(("connection_password", m.group()) for m in conn.finditer(line))
    if ("=" in line or ":" in line) and any(w in low for w in _NAMED_BY):
        assigned = redaction._ASSIGNED_SECRET  # noqa: SLF001
        found.extend(("assigned_secret", m.group(3)) for m in assigned.finditer(line))
    for name, value in getattr(redactor, "_known", ()):  # values from the vault, when given
        if value in line:
            found.append((name, value))
    return found
