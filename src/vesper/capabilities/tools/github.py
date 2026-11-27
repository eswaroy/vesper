"""GitHub, read only (2026-10-17, feature 4 of the engineer features; documents/engineer-features.md
section 4): ``gh.ci_status``, ``gh.ci_watch``, ``gh.pull_requests``, ``gh.release_notes``, and
``repo.secrets_scan`` (local only: ``core/reposcan.py``).

**How it talks to GitHub**: its REST API, one JSON GET per call through ``web.request_json``: the
address passes the egress gate and the public-host check, **no redirect is ever followed** (so a
token never travels to another host), the answer is capped. Without a token GitHub allows this
machine 60 requests an hour and public repositories only; with one (``vesper secrets set
github_token``: a fine-grained token, read-only) 5,000 an hour, the owner's private repositories,
and the pull requests waiting for their review. The token is a ``SecretValue``, revealed only as
the Authorization header. **Nothing is ever written to GitHub**: no comment, merge or re-run.

**Which repository**: owner/name as written, or a local folder whose ``origin`` is on github.com
(read with the project's git; the address itself is never kept or shown), or, when the words name
neither, the active project's folder (feature 7: the owner said "switch to the atlas project";
the key scan takes it too). None of these is a question, never a guess.

**What leaves**: the repository's owner/name, and the run, pull request or release asked about, to
api.github.com. What comes back (titles, job and step names, release notes) is untrusted text:
shown, never run, never sent to a model.
"""

import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from vesper.capabilities.errors import CapabilityError, PreconditionError

API = "https://api.github.com"
HOST = "api.github.com"
VAULT_NAME = "github_token"  # the vault entry's name, never a value
ACCEPT = "application/vnd.github+json"
API_VERSION = "2022-11-28"
RUNS_SHOWN = 5
RUNS_READ = 30  # read, so that agents' sessions newer than the CI runs cannot hide them
JOBS_READ = 30
PRS_SHOWN = 15
NOTES_CHARS = 6000
_REPO = re.compile(r"[A-Za-z0-9][\w.-]{0,38}/[A-Za-z0-9][\w.-]{0,99}")
_ORIGIN = re.compile(
    r"^(?:https://(?:[^/@\s]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"(?P<owner>[A-Za-z0-9][\w.-]{0,38})/(?P<name>[A-Za-z0-9][\w.-]{0,99}?)(?:\.git)?/?$"
)

# Seams for the tests: the vault, an HTTP client per session, and the address resolver.
vault_factory: Any = None
client_factory: Any = None
resolver: Any = None


# ------------------------------------------------------------------ the session
def _default_vault() -> Any:
    from vesper.safety.secrets import SecretsVault

    return SecretsVault()


def _client() -> Any:
    if client_factory is not None:
        return client_factory()
    from vesper.capabilities.tools import web

    return web.open_client(ACCEPT)


def _token(vault: Any, name: str = VAULT_NAME) -> Any:
    """The stored token as a ``SecretValue``, or None (public reads only)."""
    try:
        if not vault.has(name):
            return None
        return vault.require([name])[name]
    except Exception:  # noqa: BLE001 - a vault that cannot be read: public reads only
        return None


from contextvars import ContextVar  # noqa: E402 - beside the session it belongs to

_REFUSED: ContextVar[bool] = ContextVar("vesper_github_token_refused", default=False)
# Words for the owner, not secrets (ruff's S105 reads any name with TOKEN in it as a password).
_REFUSED_WORDS = (
    "GitHub refused your stored token (it has expired or was revoked), and this needs one: make "
    "a new fine-grained token and store it with `vesper secrets set github_token`"
)
_NOTE_WORDS = (
    "(GitHub refused your stored token, so this was read without it: public repositories only. "
    "Store a new one with `vesper secrets set github_token`.)"
)
TOKEN_REFUSED = _REFUSED_WORDS  # noqa: S105 - a sentence for the owner, not a secret
TOKEN_NOTE = _NOTE_WORDS  # noqa: S105 - a sentence for the owner, not a secret
_NEEDS_WORDS = (
    "reading across your GitHub account needs a token: make a fine-grained, read-only one and "
    "store it with `vesper secrets set github_token` (`vesper github setup` shows how)"
)
NEEDS_TOKEN = _NEEDS_WORDS  # noqa: S105 - a sentence for the owner, not a secret


def token_noted(function: Any) -> Any:
    """A read's result says so when GitHub refused the stored token and it was read without it,
    so a dead token is never silent and never stops a public read (2026-11-27)."""
    import functools

    @functools.wraps(function)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        mark = _REFUSED.set(False)
        try:
            result = function(*args, **kwargs)
            if _REFUSED.get() and isinstance(result, dict):
                # in the words only: a field the spec does not declare fails its schema check
                # (2026-11-27: a "token_refused" key made every such read "did not work")
                for key in ("said", "note"):
                    if isinstance(result.get(key), str):
                        result[key] = f"{result[key]} {TOKEN_NOTE}".strip()
            return result
        finally:
            _REFUSED.reset(mark)

    return wrapper


WRITE_VAULT_NAME = "github_write_token"  # the write token's vault entry: never a value
WRITE_SETUP = (
    "vesper needs a GitHub token that may write before it changes anything on GitHub. Make a "
    "fine-grained token at https://github.com/settings/personal-access-tokens/new for the "
    "repositories you choose, with Contents, Pull requests, Issues and Actions set to "
    '"Read and write" (Metadata stays "Read"), then type `vesper secrets set '
    "github_write_token` and paste it there (never into a chat). `vesper github setup` shows "
    "these steps again."
)


class Session:
    """One GitHub session: a client, and the tokens that are stored.

    Reads use the read-only ``github_token`` first, else the write token (it reads too), else
    none (public repositories, 60 requests an hour). **A change uses the write token only**
    (``send``): without it nothing is sent and ``WRITE_SETUP`` says what to do."""

    def __init__(self, vault: Any = None, client: Any = None, resolve: Any = None) -> None:
        vault = vault if vault is not None else (vault_factory or _default_vault)()
        self.write_token = _token(vault, WRITE_VAULT_NAME)
        self.token = _token(vault) or self.write_token
        self.client = client if client is not None else _client()
        self.resolve = resolve if resolve is not None else resolver
        self._private: dict[str, bool] = {}

    def close(self) -> None:
        self.client.close()

    def __enter__(self) -> "Session":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _headers(self, token: Any) -> dict[str, str]:
        headers = {"Accept": ACCEPT, "X-GitHub-Api-Version": API_VERSION}
        if token is not None:
            headers["Authorization"] = f"Bearer {token.reveal()}"
        return headers

    def get(self, path: str, params: dict[str, Any] | None = None, *, shape: type = dict) -> Any:
        from vesper.capabilities.tools import web

        url = f"{API}{path}" + (f"?{urlencode(params)}" if params else "")
        try:
            return web.request_json(
                self.client, "GET", url, headers=self._headers(self.token),
                resolve=self.resolve, what="GitHub API", shape=shape,
            )  # fmt: skip
        except web.ServiceRefused as error:
            if error.status != 401 or self.token is None:
                raise _refused(error.status, self.token is not None, error.detail) from None
        # The stored token was refused (expired or revoked, 2026-11-27: found live): a public
        # repository needs none, so it is read without it, and the owner is told once
        # (``token_noted``). The rest of this session reads without it too.
        self.token = None
        _REFUSED.set(True)
        try:
            return web.request_json(
                self.client, "GET", url, headers=self._headers(None),
                resolve=self.resolve, what="GitHub API", shape=shape,
            )  # fmt: skip
        except web.ServiceRefused as error:
            if 400 <= error.status < 500:  # it needed the owner's token ("@me", code search)
                raise PreconditionError(TOKEN_REFUSED) from None
            raise _refused(error.status, False, error.detail) from None

    def query(self, text: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        """One GraphQL read with the read token (2026-11-27, the owner's whole account in one
        call: ``ghaccount``). GitHub answers GraphQL only to a signed-in account, so with no
        token, or one GitHub refuses, this says what to do. Data GitHub could give is kept when
        part of the answer is an error (a repository without the number asked, say)."""
        from vesper.capabilities.tools import web

        if not re.match(r"\s*(?:query\b|\{)", text) or re.search(r"\bmutation\b", text):
            # a read only: a GraphQL change goes through send(), with the write token
            raise CapabilityError("a GitHub read may only be a GraphQL query, never a mutation")
        if self.token is None:
            raise PreconditionError(NEEDS_TOKEN)
        try:
            answer = web.request_json(
                self.client, "POST", f"{API}/graphql",
                body={"query": text, "variables": variables or {}},
                headers=self._headers(self.token), resolve=self.resolve, what="GitHub API",
            )  # fmt: skip
        except web.ServiceRefused as error:
            if error.status == 401:
                self.token = None
                _REFUSED.set(True)
                raise PreconditionError(TOKEN_REFUSED) from None
            raise _refused(error.status, True, error.detail) from None
        data = answer.get("data") if isinstance(answer, dict) else None
        if not isinstance(data, dict):
            kinds = sorted({str(e.get("type") or "an error") for e in (answer or {}).get(
                "errors") or [] if isinstance(e, dict)})  # fmt: skip
            raise CapabilityError("GitHub could not answer the account read ("
                                  + (", ".join(kinds) or "no data") + ")")  # fmt: skip
        return data

    def can_write(self) -> bool:
        return self.write_token is not None

    def send(self, method: str, path: str, body: dict[str, Any] | None = None, *,
             repo: str = "", shape: type = dict) -> Any:  # fmt: skip
        """One change on GitHub with the write token. Every string in ``body`` passes the egress
        gate: at NORMAL for a public repository (what is written there is public), HIGH for a
        private one (the owner's own account, as Google is), never CRITICAL."""
        from vesper.capabilities.tools import web
        from vesper.safety.sensitivity import Sensitivity

        if self.write_token is None:
            raise PreconditionError(WRITE_SETUP)
        ceiling = Sensitivity.HIGH if repo and self.private(repo) else Sensitivity.NORMAL
        try:
            return web.request_json(
                self.client, method, f"{API}{path}", body=body,
                headers=self._headers(self.write_token), resolve=self.resolve,
                ceiling=ceiling, what="GitHub API", shape=shape,
            )  # fmt: skip
        except web.ServiceRefused as error:
            raise GitHubRefused(error.status, error.detail, write=True) from None

    def private(self, repo: str) -> bool:
        """Whether a repository is private; True when GitHub cannot say (question 5: unknown
        counts as private, so its code goes to the local model only)."""
        if repo not in self._private:
            try:
                self._private[repo] = bool(self.get(f"/repos/{repo}").get("private", True))
            except (PreconditionError, CapabilityError):
                self._private[repo] = True
        return self._private[repo]


class GitHubRefused(CapabilityError):
    """GitHub refused a change. ``status`` and ``detail`` (GitHub's own words, kept in memory)
    let a capability say what to do; ``str()`` is the plain-words reason."""

    def __init__(self, status: int, detail: str = "", *, write: bool = False) -> None:
        self.status, self.detail = status, detail
        super().__init__(refusal_words(status, detail, write=write))

    @property
    def remote_not_applied(self) -> bool:
        # GitHub's 4xx answers to a change are validations made before anything is written
        # (422, 409, 404, 403, 401); a 5xx may have half-happened, so it stays unclear.
        return 400 <= self.status < 500


_KNOWN = (  # GitHub's fixed messages, read into words a person can act on
    (re.compile(r"pull request already exists", re.I),
     "a pull request for this branch is already open; `show my pull requests` lists it"),
    (re.compile(r"no commits between", re.I),
     "the branch has no commits the base does not have: commit and push first"),
    (re.compile(r"not mergeable|merge conflict", re.I),
     "it cannot be merged as it is (a conflict, or a required check or review is missing)"),
    (re.compile(r"head branch was modified|sha .*does not match|head sha", re.I),
     "someone pushed to it after vesper read it; nothing was merged. Ask again to see it now"),
    (re.compile(r"protected branch|branch protection|required status check", re.I),
     "the branch is protected: GitHub's rules for it were not met"),
    (re.compile(r"already exists", re.I), "it already exists on GitHub"),
    (re.compile(r"resource not accessible by personal access token", re.I),
     "the write token does not allow this: give it the permission in GitHub's token settings"),
    (re.compile(r"must have admin rights|must have push access", re.I),
     "your account may not change this repository"),
    (re.compile(r"reference does not exist|branch not found", re.I),
     "that branch is not on GitHub"),
    (re.compile(r"validation failed", re.I), ""),
)  # fmt: skip


def refusal_words(status: int, detail: str = "", *, write: bool = False) -> str:
    """GitHub's refusal in words a person can act on (never its prose verbatim)."""
    for pattern, words in _KNOWN:
        if detail and pattern.search(detail) and words:
            return f"GitHub refused: {words}"
    if status == 401:
        name = WRITE_VAULT_NAME if write else VAULT_NAME
        return (f"GitHub refused the stored token (it may have expired): store a new one with "
                f"`vesper secrets set {name}`")  # fmt: skip
    if status in (403, 429):
        if write:
            return (
                "GitHub refused: the write token does not allow this, or its rate limit "
                "is reached. Check the token's repositories and permissions on GitHub"
            )
        return "GitHub refused: the token has no access to this, or its limit is reached"
    if status == 404:
        return (
            "GitHub has no such repository, pull request, issue or run, or the token "
            "cannot see it (a private repository needs a token with access to it)"
        )
    if status == 409:
        return (
            "GitHub refused: it changed since vesper read it, or it is in a state that forbids this"
        )
    if status == 422:
        return (
            "GitHub refused what was sent as invalid (a name, a branch or a field it does "
            "not accept)"
        )
    return f"GitHub answered {status}"


def _refused(status: int, with_token: bool, detail: str = "") -> Exception:
    if status == 403 and re.search(r"rate limit", detail or "", re.I) and not with_token:
        return PreconditionError("GitHub refused: without a token it allows 60 requests an hour; "
                                 "a read-only token (`vesper secrets set github_token`) allows "
                                 "5,000")  # fmt: skip
    if status == 401:
        return PreconditionError("GitHub refused the stored token: store a new one with `vesper "
                                 "secrets set github_token`")  # fmt: skip
    if status == 403 or status == 429:
        if with_token:
            return PreconditionError("GitHub refused: the token has no access to this, or its "
                                     "limit is reached; try again in a while")  # fmt: skip
        return PreconditionError("GitHub refused: without a token it allows 60 requests an hour; "
                                 "a read-only token (`vesper secrets set github_token`) allows "
                                 "5,000")  # fmt: skip
    if status == 404:
        return PreconditionError("GitHub has no such repository, run or release, or it is "
                                 "private (a token with access to it reads it)")  # fmt: skip
    return CapabilityError(f"GitHub answered {status}")


def session() -> Session:
    return Session()


def token_stored() -> bool:
    """Whether a GitHub token is in the vault (by name; never its value)."""
    try:
        vault = (vault_factory or _default_vault)()
        return bool(vault.has(VAULT_NAME))
    except Exception:  # noqa: BLE001 - a vault that cannot be read holds no token we can use
        return False


# ------------------------------------------------------------------ which repository
def origin_repo(folder: str) -> str:
    """owner/name of a local repository's origin on github.com; PreconditionError otherwise."""
    from vesper.core import reposcan

    where = Path(folder)
    if not where.is_absolute() or not where.is_dir():
        raise PreconditionError(f"{folder} is not a folder written out in full")
    try:
        top = reposcan.top_level(where)
        address = reposcan.git(top, "remote", "get-url", "origin").strip()
    except reposcan.RepoError:
        raise PreconditionError(f"{where} is not a git repository with an origin") from None
    found = _ORIGIN.match(address)
    if found is None:
        raise PreconditionError(f"{top}'s origin is not a repository on github.com")
    return f"{found.group('owner')}/{found.group('name')}"


def _active_project_folder() -> str | None:
    """The active project's folder (feature 7), the default when the words name no repository."""
    from vesper.memory import projects

    return projects.active_root()


ASK_REPO = ('say which repository: owner/name ("... on pallets/flask"), or its folder ("... in '
            'D:\\code\\app"), or ask from a terminal or VS Code inside it, or switch to a project '
            '("switch to the atlas project")')  # fmt: skip


def _in_front_repo() -> Path | None:
    """The folder in front (core/workfolder), when it is inside a git repository."""
    from vesper.core import reposcan, workfolder

    here = workfolder.in_front()
    if here is None:
        return None
    try:
        return reposcan.top_level(here)
    except reposcan.RepoError:
        return None


def local_repo(folder: str = "") -> Path:
    """The local repository a git request means: the folder written, else the folder in front,
    else the active project's; PreconditionError (what to say) otherwise. Never a guess."""
    from vesper.core import reposcan

    if folder:
        where = Path(folder)
        if not where.is_absolute() or not where.is_dir():
            raise PreconditionError(f"{folder} is not a folder written out in full")
        try:
            return reposcan.top_level(where)
        except reposcan.RepoError:
            raise PreconditionError(f"{where} is not inside a git repository") from None
    found = _in_front_repo()
    if found is not None:
        return found
    project = _active_project_folder()
    if project:
        try:
            return reposcan.top_level(Path(project))
        except reposcan.RepoError:
            # a question, never a stop (2026-11-27: the owner's active project is a plain folder)
            others = [name for name, _ in _project_repos()]
            switch = (" or switch to " + " or ".join(f"the {name} project" for name in others[:3])
                      if others else "")  # fmt: skip
            raise PreconditionError(
                f"your active project's folder {project} is not a git repository: say which "
                f'repository\'s folder ("... in D:\\code\\app"){switch}, or ask from a terminal '
                "or VS Code inside it"
            ) from None
    raise PreconditionError(ASK_REPO.replace('owner/name ("... on pallets/flask"), or ', ""))


def _project_repos() -> list[tuple[str, str]]:
    """The owner's projects whose folders are git repositories (names and folders, read here)."""
    from vesper.core import reposcan
    from vesper.memory import projects

    found: list[tuple[str, str]] = []
    try:
        store = projects.open_if_any(key=projects.store_key())
    except Exception:  # noqa: BLE001 - no store, or it cannot be opened: nothing to suggest
        return found
    if store is None:
        return found
    with store:
        for project in store.all():
            if not project.root:
                continue
            try:
                reposcan.top_level(Path(project.root))
            except (reposcan.RepoError, OSError):
                continue
            found.append((project.name, project.root))
    return found


def named_repo(repo: str = "", folder: str = "") -> str | None:
    """owner/name as written, else a folder's origin, else the folder in front's (a terminal's
    or VS Code's), else the active project's origin; None when nothing names one (the page and
    the phone have no folder in front: their reads go across the account, ``ghaccount``)."""
    repo = (repo or "").strip().strip("/")
    if repo:
        if not _REPO.fullmatch(repo):
            raise PreconditionError(f"{repo} is not a repository written as owner/name")
        return repo
    if folder:
        return origin_repo(folder)
    here = _in_front_repo()
    if here is not None:
        try:
            return origin_repo(str(here))
        except PreconditionError:
            pass  # a local repository with no GitHub origin: the active project may have one
    project = _active_project_folder()
    if project:
        return origin_repo(project)
    return None


def repo_of(repo: str = "", folder: str = "", *, number: int = 0, kind: str = "any") -> str:
    """The repository the words mean (``named_repo``). With nothing naming one but a number
    ("merge pr 134", said on the page), the one repository of the owner's where that number is
    (``ghaccount.repo_with_number``): exactly one, said by the plan or the answer; two or more
    are a question with each of them; none is ASK_REPO. Never a guess."""
    found = named_repo(repo, folder)
    if found is not None:
        return found
    if number and int(number) > 0:
        from vesper.capabilities.tools import ghaccount

        found = ghaccount.repo_with_number(int(number), kind)
        if found is not None:
            return found
    raise PreconditionError(ASK_REPO)


# ------------------------------------------------------------------ CI
_STATES = {"success": "passed", "failure": "failed", "cancelled": "was cancelled",
           "skipped": "was skipped", "timed_out": "timed out",
           "action_required": "needs approval", "neutral": "ended neutral",
           "stale": "went stale", "startup_failure": "failed to start"}  # fmt: skip


def run_state(run: dict[str, Any]) -> str:
    """A run's state in words: "passed", "failed", "running", "queued"."""
    if run.get("status") != "completed":
        return (
            "running" if run.get("status") == "in_progress" else str(run.get("status") or "queued")
        )
    return _STATES.get(str(run.get("conclusion") or ""), str(run.get("conclusion") or "ended"))


def _ago(stamp: str, now: float) -> str:
    try:
        then = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return ""
    minutes = max(0, int((now - then) // 60))
    if minutes < 60:
        return f"{minutes} min ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // 1440} days ago"


def _now() -> float:
    return time.time()


def agents_own(run: dict[str, Any]) -> bool:
    """A run GitHub started for one of its own agents (a Copilot session, a Dependabot update,
    default code scanning): listed beside the workflow runs, with no workflow file in the
    repository. It is not the repository's CI, and its "success" says nothing about the code."""
    return run.get("event") == "dynamic" or str(run.get("path") or "").startswith("dynamic/")


def listed_runs(gh: Session, repo: str, branch: str = "", count: int = RUNS_SHOWN) -> list[dict]:
    """The newest runs GitHub lists, agents' sessions included: ``RUNS_READ`` are read so that
    a few newer sessions cannot hide the repository's own runs."""
    params: dict[str, Any] = {"per_page": max(count, RUNS_READ)}
    if branch:
        params["branch"] = branch
    found = gh.get(f"/repos/{repo}/actions/runs", params)
    runs = found.get("workflow_runs")
    return [r for r in runs if isinstance(r, dict)] if isinstance(runs, list) else []


def latest_runs(gh: Session, repo: str, branch: str = "", count: int = RUNS_SHOWN) -> list[dict]:
    """The repository's own newest CI runs (never an agent's session: ``agents_own``)."""
    return [r for r in listed_runs(gh, repo, branch, count) if not agents_own(r)][:count]


def failures(gh: Session, repo: str, run_id: int) -> list[str]:
    """The jobs that failed in a run, each with its first failing step."""
    found = gh.get(f"/repos/{repo}/actions/runs/{run_id}/jobs",
                   {"per_page": JOBS_READ, "filter": "latest"})  # fmt: skip
    failed = []
    for job in found.get("jobs") or []:
        if not isinstance(job, dict) or job.get("conclusion") not in ("failure", "timed_out"):
            continue
        steps = [s for s in job.get("steps") or [] if isinstance(s, dict)]
        step = next((s.get("name") for s in steps if s.get("conclusion") == "failure"), None)
        name = " ".join(str(job.get("name") or "a job").split())[:120]
        failed.append(f"{name}: the step {step!r} failed" if step else f"{name} failed")
    return failed


def _days_old(run: dict[str, Any], now: float) -> int:
    """Whole days since a finished run was last updated; 0 when under a day or unreadable."""
    if run.get("status") != "completed":
        return 0
    stamp = str(run.get("updated_at") or run.get("run_started_at") or "")
    try:
        then = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0
    return max(0, int((now - then) // 86_400))


def _run_row(run: dict[str, Any], now: float) -> dict[str, Any]:
    name = " ".join(str(run.get("name") or "workflow").split())[:80]
    title = " ".join(str(run.get("display_title") or "").split())[:120]
    detail = f"{run_state(run)} on {run.get('head_branch') or '?'}"
    when = _ago(str(run.get("updated_at") or run.get("run_started_at") or ""), now)
    if when:
        detail += f"; {when}"
    if run.get("event"):
        detail += f"; on {run['event']}"
    url = str(run.get("html_url") or "")
    return {"title": f"{name}: {title}" if title else name,
            "url": url if url.startswith("https://github.com/") else "", "detail": detail,
            "run_id": run.get("id")}  # fmt: skip


@token_noted
def ci_status(repo: str = "", folder: str = "", branch: str = "", asked: str = "") -> dict:
    """The latest GitHub Actions runs of a repository, and why the latest failed if it did; with
    no repository named (the page, the phone), the checks on the default branch of every
    repository the owner pushed to lately (``ghaccount.ci_everywhere``, a token needed)."""
    target = named_repo(repo, folder)
    if target is None:
        from vesper.capabilities.tools import ghaccount

        with session() as gh:
            if gh.token is None:
                raise PreconditionError(ASK_REPO_OR_TOKEN)
            return ghaccount.ci_everywhere(gh=gh, lead=ACROSS)
    now = _now()
    with session() as gh:
        listed = listed_runs(gh, target, branch)
        runs = [r for r in listed if not agents_own(r)][:RUNS_SHOWN]
        if not runs:
            where = f" on the branch {branch}" if branch else ""
            note = f"{target} has no GitHub Actions runs{where}."
            if listed:  # only agents' sessions: saying "passed" of one would be a false report
                names = sorted({" ".join(str(r.get("name") or "an agent").split())[:60]
                                for r in listed})  # fmt: skip
                count = f"the {len(listed)} runs" if len(listed) > 1 else "the one run"
                note = (f"{target} has no CI runs{where}: {count} GitHub lists "
                        f"{'are' if len(listed) > 1 else 'is'} its own agents' "
                        f"session{'s' if len(listed) > 1 else ''} ({', '.join(names[:3])}), not a "
                        "workflow of the repository.")  # fmt: skip
            return {"repo": target, "runs": [], "failed": [], "note": note,
                    "said": f"{target} has no CI runs{where}."}  # fmt: skip
        latest = runs[0]
        failed = []
        errors: list[str] = []
        if latest.get("conclusion") in ("failure", "timed_out") and isinstance(
            latest.get("id"), int
        ):
            failed = failures(gh, target, latest["id"])
            errors = _error_lines(gh, target, latest["id"])
    state = run_state(latest)
    workflow = " ".join(str(latest.get("name") or "the workflow").split())[:80]
    note = (f"The latest run on {target} ({workflow}, on {latest.get('head_branch') or '?'}) "
            f"{state}.")  # fmt: skip
    if failed:
        note += " " + "; ".join(failed[:5]) + "."
    if errors:
        note += " The log says:"
    age = _days_old(latest, now)
    if age:  # "passed" of a run weeks old is not "passing now"
        note += f" That run ended {age} day{'' if age == 1 else 's'} ago."
    nxt = []
    if failed:
        nxt = [
            f"show the ci logs on {target}",
            f"rerun the failed ci jobs on {target}",
            f"tell me when ci finishes on {target}",
        ]
    elif latest.get("status") != "completed":
        nxt = [f"tell me when ci finishes on {target}"]
    return {"repo": target, "runs": [_run_row(r, now) for r in runs], "failed": failed,
            "errors": errors, "state": state, "note": note, "said": note,
            "next": nxt}  # fmt: skip


def _error_lines(gh: Session, repo: str, run_id: int, limit: int = 8) -> list[str]:
    """The failing job's error lines (2026-11-27): "why did CI fail" answered with what the log
    says, when a token lets vesper read it (GitHub hands logs only to a signed-in account).
    Anything that goes wrong reading it is left out: the failed jobs are said either way."""
    if gh.token is None:
        return []
    from vesper.capabilities.tools import ghread

    try:
        jobs = gh.get(f"/repos/{repo}/actions/runs/{run_id}/jobs", {"filter": "latest"})
        bad = [j for j in jobs.get("jobs") or [] if isinstance(j, dict)
               and j.get("conclusion") in ("failure", "timed_out")
               and isinstance(j.get("id"), int)]  # fmt: skip
        if not bad:
            return []
        lines, found = ghread._log_excerpt(ghread.log_text(gh, repo, int(bad[0]["id"])))
    except (PreconditionError, CapabilityError):
        return []
    return lines[:limit] if found else []


@token_noted
def ci_watch(repo: str = "", folder: str = "", branch: str = "", asked: str = "",
             number: int = 0) -> dict:  # fmt: skip
    """Be told when the run going now ends (the CI alarm, ``core/alarms.GitHubCiAlarm``); with
    a pull request's number, the run on its head commit (2026-11-27: "tell me when pr 12 is
    green")."""
    from vesper.memory import ciwatch

    target = repo_of(repo, folder, number=number, kind="pr") if number else repo_of(repo, folder)
    now = _now()
    with session() as gh:
        if number:
            pr = gh.get(f"/repos/{target}/pulls/{int(number)}")
            sha = str((pr.get("head") or {}).get("sha") or "")
            found = gh.get(f"/repos/{target}/actions/runs", {"head_sha": sha, "per_page": 20})
            runs = [r for r in found.get("workflow_runs") or []
                    if isinstance(r, dict) and not agents_own(r)]  # fmt: skip
        else:
            runs = latest_runs(gh, target, branch, count=10)
    going = [r for r in runs if r.get("status") != "completed" and isinstance(r.get("id"), int)]
    if number and not going:
        last = runs[0] if runs else None
        said = (
            f"No check is running on pull request #{number} now; the latest {run_state(last)}."
            if last
            else f"No checks have run on pull request #{number}."
        )
        return {"repo": target, "watching": [], "note": said, "said": said}
    if not going:
        last = runs[0] if runs else None
        said = (f"No run is going on {target} now; the latest {run_state(last)}"
                f"{' ' + _ago(str(last.get('updated_at') or ''), now) if last else ''}. Ask again "
                "once a run has started." if last else f"{target} has no CI runs.")  # fmt: skip
        return {"repo": target, "watching": [], "note": said, "said": said}
    run = going[0]
    workflow = " ".join(str(run.get("name") or "the workflow").split())[:80]
    with ciwatch.WatchStore(key=ciwatch.store_key()) as store:
        watch, new = store.watch(repo=target, run_id=int(run["id"]), workflow=workflow,
                                 branch=str(run.get("head_branch") or ""),
                                 url=str(run.get("html_url") or ""))  # fmt: skip
        watching = [w.said() for w in store.active()]
    said = (f"I'll tell you when {workflow} on {target} ends." if new
            else f"Already watching {workflow} on {target}.")  # fmt: skip
    result: dict[str, Any] = {"repo": target, "watching": watching, "note": said, "said": said}
    if new:  # forgetting a request that started no watch must leave the first one alone
        result["watch_id"] = watch.id
    return result


# ------------------------------------------------------------------ pull requests
def _pr_row(item: dict[str, Any], repo: str = "") -> dict[str, Any]:
    number = item.get("number")
    title = " ".join(str(item.get("title") or "").split())[:160]
    user = item.get("user") if isinstance(item.get("user"), dict) else {}
    where = repo or str(item.get("repository_url") or "").removeprefix(f"{API}/repos/")
    parts = [f"{where}#{number}", f"by {user.get('login') or '?'}"]
    updated = str(item.get("updated_at") or "")[:10]
    if updated:
        parts.append(f"updated {updated}")
    if item.get("draft"):
        parts.append("a draft")
    url = str(item.get("html_url") or "")
    return {"title": title, "url": url if url.startswith("https://github.com/") else "",
            "detail": "; ".join(parts), "number": number}  # fmt: skip


ACROSS = "No repository was named, so across your GitHub account: "
ASK_REPO_OR_TOKEN = (
    ASK_REPO + "; or store a read-only token (`vesper secrets set github_token`) and vesper "
    "reads across your whole account"
)


@token_noted
def pull_requests(repo: str = "", folder: str = "", scope: str = "repo", asked: str = "") -> dict:
    """Open pull requests: a repository's; or across the owner's account (2026-11-27, with a
    token: ``ghaccount``): "account" (on their repositories, theirs elsewhere, their reviews,
    each with whether it can be merged now), "mine", "review". A repository scope with nothing
    naming a repository (the page, the phone) reads across the account and says so."""
    from vesper.capabilities.tools import ghaccount

    if scope not in ("repo", "review", "mine", "account"):
        raise PreconditionError(f"{scope!r} is not which pull requests: repo, account, review or "
                                "mine")  # fmt: skip
    with session() as gh:
        if scope != "repo":
            if gh.token is None:
                raise PreconditionError(NEEDS_TOKEN)
            return ghaccount.pull_requests(scope, gh=gh)
        target = named_repo(repo, folder)
        if target is None:
            if gh.token is None:
                raise PreconditionError(ASK_REPO_OR_TOKEN)
            return ghaccount.pull_requests("account", gh=gh, lead=ACROSS)
        listing = {"state": "open", "sort": "updated", "direction": "desc",
                   "per_page": PRS_SHOWN}  # fmt: skip
        items = gh.get(f"/repos/{target}/pulls", listing, shape=list)
        rows = [_pr_row(i, target) for i in items if isinstance(i, dict)]
    count = len(rows)
    said = (f"{count} pull request{'s' if count != 1 else ''} open on {target}"
            + (": " + "; ".join(r["title"] for r in rows[:3]) + "." if rows else "."))  # fmt: skip
    nxt = [f"read pr {r['number']} on {target}" for r in rows[:1] if r.get("number")]
    return {"scope": scope, "repo": target, "results": rows, "count": count, "said": said,
            "next": nxt}  # fmt: skip


# ------------------------------------------------------------------ release notes
@token_noted
def release_notes(repo: str = "", folder: str = "", tag: str = "", asked: str = "") -> dict:
    """A release's notes: the one named by its version, else the latest."""
    target = repo_of(repo, folder)
    with session() as gh:
        if tag:
            release = None
            for name in dict.fromkeys([tag, tag if tag.startswith("v") else f"v{tag}"]):
                try:
                    release = gh.get(f"/repos/{target}/releases/tags/{quote(name, safe='')}")
                    break
                except PreconditionError:
                    continue
            if release is None:
                raise PreconditionError(f"{target} has no release named {tag}")
        else:
            release = gh.get(f"/repos/{target}/releases/latest")
    name = str(release.get("tag_name") or tag or "?")
    body = str(release.get("body") or "").strip()
    cut = len(body) > NOTES_CHARS
    notes = (body[:NOTES_CHARS].rsplit("\n", 1)[0] + "\n\n(cut here: the rest is on its page)"
             if cut else body) or "(no notes were written for it)"  # fmt: skip
    published = str(release.get("published_at") or "")[:10]
    url = str(release.get("html_url") or "")
    first = next((line.strip(" #*-") for line in body.splitlines() if line.strip(" #*-")), "")
    said = f"{target} {name}" + (f", released {published}" if published else "") + "."
    if first:
        said += f" It opens: {first[:200]}"
    title = " ".join(str(release.get("name") or "").split())
    return {"repo": target, "release": name, "name": title,
            "published": published, "prerelease": bool(release.get("prerelease")),
            "url": url if url.startswith("https://github.com/") else "", "notes": notes,
            "said": said}  # fmt: skip


# ------------------------------------------------------------------ keys in a local repository
def secrets_scan(folder: str = "", asked: str = "") -> dict:
    """Where the tracked files of a local repository seem to hold keys or passwords: the place
    and the kind, never the value (``core/reposcan.py``). Nothing leaves the machine."""
    from vesper.core import reposcan

    folder = folder or _active_project_folder() or ""
    where = Path(folder)
    if not folder or not where.is_absolute() or not where.is_dir():
        raise PreconditionError('say which repository, by its folder: "scan D:\\code\\app for '
                                'keys", or switch to a project first')  # fmt: skip
    try:
        top = reposcan.top_level(where)
        found = reposcan.scan(top)
    except reposcan.RepoError:
        raise PreconditionError(f"{where} is not in a git repository") from None
    outside = found.outside_tests
    listed = [f.describe() for f in outside] + [f.describe() for f in found.findings if f.in_test]
    if outside:
        said = (f"{len(outside)} place{'s' if len(outside) != 1 else ''} outside the tests in "
                f"{top.name} look like keys or passwords; check them and rotate any that are "
                "real.")  # fmt: skip
    elif found.findings:
        said = (f"Nothing outside the tests in {top.name}; {len(found.findings)} in test or "
                "example files (often made up on purpose).")  # fmt: skip
    else:
        said = f"No keys or passwords found in {top.name}'s {found.files} tracked files."
    return {"repo": str(top), "files": found.files, "skipped": found.skipped,
            "findings": listed[:200], "outside_tests": len(outside),
            "in_tests": len(found.findings) - len(outside), "said": said}  # fmt: skip


# ------------------------------------------------------------------ what leaves
def repo_egress(repo: str = "", folder: str = "", **_: object) -> list[tuple[str, str]]:
    if repo:
        which = repo
    elif folder:
        which = "the repository's owner/name (from its folder's origin)"
    else:
        which = ("the owner/name of the repository in front or the active project's (from its "
                 "folder's origin), or, with none, searches across your account with your "
                 "token")  # fmt: skip
    return [(f"{which}, and the run, pull request or release asked about", HOST)]


def review_egress(repo: str = "", folder: str = "", scope: str = "repo",
                  **_: object) -> list[tuple[str, str]]:  # fmt: skip
    if scope in ("review", "mine", "account") or not (repo or folder):
        # no repository named: the folder in front's, else the searches across the account
        return [("the repository's owner/name, or, when none is named, searches for the open "
                 "pull requests that are yours, with your token", HOST)]  # fmt: skip
    return repo_egress(repo, folder)
