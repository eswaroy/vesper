"""``git.commit``, ``git.switch``, ``git.stash``, ``git.pull``, ``git.revert``, ``git.push``:
changing a local repository, and pushing it (2026-11-27, documents/github-expert.md).

ACTIONs in two phases, like every ACTION here. **The plan** reads, and changes nothing: the
repository (the folder written, the folder in front, or the active project), the branch, the
files, the message, who the commit is made as, and what cannot be taken back. The gate shows all
of it. **Apply** makes exactly that change, once, through the undo journal's ``remote``
primitive under the service ``git``: the row (with HEAD and the branch as they were) is
written before git runs.

**The owner's rules** (question 2, 3 and 4 of the record):
- **the default branch changes only through pull requests**: a commit asked for on it is made on
  a new branch (named from the message), and the gate says so; a push of it is refused;
- **the repository's own hooks run** (a commit's pre-commit and commit-msg, a push's pre-push),
  as they do from the owner's terminal; a hook that refuses stops the change, its last lines are
  shown, and nothing is left half-made;
- **every commit is made as the owner** (``eswaroy``, read from their git config; refused when the
  configured identity is someone else).

**Before a push leaves**: the change it carries passes the redactor's key patterns (a key outside
the tests makes the gate always ask, naming where) and S2's canary matcher (a canary stops it).
A push is IRREVERSIBLE and ALWAYS_CONFIRM: what reached GitHub has been seen.

**``vesper undo``** (``Reverser``, service ``git``) takes back a commit (soft reset: the changes
stay, staged), a revert or a pull (back to the old HEAD, local changes kept), a switch (back to
the branch before; a branch vesper made and nobody committed on is deleted) and a stash (popped
again), each only while the repository is exactly as vesper left it. A push is never undone.
"""

import contextlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import CapabilityError
from vesper.core import gitrun

SERVICE = "your git repository"
FILES_SHOWN = 20
IDENTITY = "eswaroy"  # the owner's answer to question 4; data/github/settings.json may say who


# ------------------------------------------------------------------ settings and helpers
def settings() -> dict[str, Any]:
    from vesper.memory import ciwatch

    path = ciwatch.default_dir() / "settings.json"
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def expected_identity() -> str:
    return str(settings().get("identity") or IDENTITY)


def _repo(folder: str) -> Path:
    from vesper.capabilities.errors import PreconditionError
    from vesper.capabilities.tools.github import local_repo

    try:
        return local_repo(folder)
    except PreconditionError as error:
        raise PlanError(str(error)) from None


def _git(repo: Path, *args: str) -> str:
    try:
        return gitrun.run(repo, *args)
    except gitrun.GitError as error:
        raise PlanError(str(error)) from None


def _head(repo: Path) -> str:
    from vesper.capabilities.tools.gitlocal import head

    return head(repo)


def current_branch(repo: Path) -> str:
    return _git(repo, "branch", "--show-current").strip()


def default_branch(repo: Path) -> str:
    """The branch GitHub treats as the default: origin's HEAD when git knows it, else main or
    master when one exists, else ""."""
    try:
        found = gitrun.run(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD").strip()
        if found:
            return found.rsplit("/", 1)[-1]
    except gitrun.GitError:
        pass
    for name in ("main", "master"):
        try:
            gitrun.run(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}")
            return name
        except gitrun.GitError:
            continue
    return ""


def branch_exists(repo: Path, name: str, *, remote: bool = False) -> bool:
    ref = f"refs/remotes/origin/{name}" if remote else f"refs/heads/{name}"
    try:
        gitrun.run(repo, "rev-parse", "--verify", "--quiet", ref)
        return True
    except gitrun.GitError:
        return False


def valid_branch(repo: Path, name: str) -> str:
    if not name or name.startswith("-"):
        raise PlanError(f"{name!r} is not a branch name")
    try:
        return gitrun.run(repo, "check-ref-format", "--branch", name).strip()
    except gitrun.GitError:
        raise PlanError(f"{name!r} is not a name git allows for a branch") from None


def _hooks(repo: Path, *names: str) -> list[str]:
    """Which of the repository's hooks git will run (by name), for the gate."""
    configured = ""
    try:  # the repository's own setting (vesper's reads override it with NUL, so ask the file)
        git_config = Path(_git(repo, "rev-parse", "--absolute-git-dir").strip()) / "config"
        configured = gitrun.run(repo, "config", "--file", str(git_config), "--get",
                                "core.hooksPath").strip()  # fmt: skip
    except gitrun.GitError:
        configured = ""
    git_dir = Path(_git(repo, "rev-parse", "--absolute-git-dir").strip())
    folder = (repo / configured) if configured and not Path(configured).is_absolute() else (
        Path(configured) if configured else git_dir / "hooks")  # fmt: skip
    return [name for name in names if (folder / name).is_file()]


def _findings(text: str) -> list[str]:
    """Where a change seems to hold a key, by kind (never the value), outside test files."""
    from vesper.core import reposcan
    from vesper.safety.redaction import Redactor

    found: list[str] = []
    redactor = Redactor()
    path = ""
    for line in text.splitlines():
        if line.startswith("+++ b/"):
            path = line[6:]
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        for kind, _start, _end in redactor.find(line[1:]):
            if not reposcan.Finding(path, 0, kind).in_test:
                found.append(f"{path}: looks like {kind.replace('_', ' ')}")
    return list(dict.fromkeys(found))[:10]


# ------------------------------------------------------------------ what the gate shows
@dataclass(frozen=True, slots=True)
class GitChange:
    operation: str  # commit | switch | stash | pop | pull | revert | push
    repo: str
    said: str
    effect: str = ""
    undo: str = ""
    irreversible: str = ""
    always_ask: str = ""
    service: str = SERVICE

    @property
    def target(self) -> Path:
        return Path(self.repo)

    def describe(self) -> str:
        return self.said

    def as_dict(self) -> dict[str, Any]:
        return {"operation": self.operation, "target": self.repo}


@dataclass(slots=True)
class GitPlan:
    operation: str
    repo: str
    changes: list[GitChange] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)  # what apply needs
    calls: list[Any] = field(default_factory=list)  # model calls made while planning

    def as_trace_detail(self) -> dict[str, Any]:
        """Counts and names git itself prints; never a message's words."""
        import hashlib

        message = str(self.detail.get("message") or "")
        return {"git": {
            "operation": self.operation, "branch": self.detail.get("branch"),
            "new_branch": self.detail.get("new_branch") or None,
            "files": len(self.detail.get("files") or []),
            "commits": len(self.detail.get("commits") or []),
            "message_sha256": hashlib.sha256(message.encode()).hexdigest() if message else None,
            "drafted_by": self.detail.get("drafted_by"),
        }}  # fmt: skip


class GitRefused(CapabilityError):
    """git refused the change (a hook, a conflict, a branch moved) and nothing was left made."""

    remote_not_applied = True


class _Action:
    operation = ""

    def __call__(self, **params: Any) -> GitPlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> GitPlan:
        raise NotImplementedError

    def _journal(self, plan: GitPlan, journal: Any, trace_id: str, summary: str,
                 prior: dict[str, Any], call: Any, *, reversible: bool = True) -> Any:  # fmt: skip
        # The journal's own words for a change (create, move, update, cancel); the git operation
        # itself is kept in the saved state, where the reverser reads it.
        journalled = _JOURNAL_WORDS[plan.operation]
        return journal.remote(trace_id, service="git", operation=journalled,
                              resource=plan.repo, summary=summary,
                              prior_state={**prior, "git": plan.operation},
                              call=call, reversible=reversible)  # fmt: skip


_JOURNAL_WORDS = {"commit": "create", "revert": "create", "push": "create", "switch": "move",
                  "pull": "update", "stash": "update", "pop": "update"}  # fmt: skip


def _git_operation(entry: Any) -> str:
    return str((entry.prior_state or {}).get("git") or entry.operation)


def _result(plan: GitPlan, done: str, entry: Any, **extra: Any) -> dict[str, Any]:
    from vesper.core import taskloop

    out = {"done": done, "repo": plan.repo,
           "changed": [{"operation": plan.operation, **{k: v for k, v in extra.items()
                                                       if not k.startswith("_")}}],
           "journal": {"id": entry.id, "status": entry.status, "reversible": entry.reversible},
           **extra}  # fmt: skip
    record = taskloop.model_record(plan.calls) if plan.calls else None
    if record is not None:
        out["_model"] = record
    return out


# ------------------------------------------------------------------ git.commit
def _changed_files(repo: Path) -> tuple[list[str], list[str]]:
    from vesper.capabilities.tools.gitlocal import _status_entries

    found = _status_entries(repo)
    if found["conflicts"]:
        raise PlanError(f"{len(found['conflicts'])} file(s) have conflicts: resolve them first "
                        "(git status lists them)")  # fmt: skip
    changed = sorted(set(found["staged"]) | set(found["unstaged"]) | set(found["untracked"]))
    return changed, found["staged"]


def _patch_for(repo: Path, files: list[str]) -> tuple[list[dict[str, Any]], str]:
    """The files' counts and the patch of what would be committed (new files included)."""
    from vesper.capabilities.tools.gitlocal import _numstat

    base = ["HEAD"] if _head(repo) else ["--cached"]
    tracked = _numstat(_git(repo, "diff", "--numstat", "--no-renames", *base, "--", *files))
    patch = _git(repo, "diff", "--no-color", "--no-ext-diff", *base, "--", *files)
    known = {f["path"] for f in tracked}
    for name in files:
        if name in known:
            continue
        path = repo / name
        try:
            text = path.read_text(encoding="utf-8")[:4000] if path.is_file() and \
                path.stat().st_size < 1_000_000 else ""  # fmt: skip
        except (OSError, UnicodeDecodeError):
            text = ""
        lines = text.splitlines()
        tracked.append({"path": name, "added": len(lines), "removed": 0, "binary": not text})
        patch += f"\n+++ b/{name}\n" + "\n".join(f"+{line}" for line in lines)
    return tracked, patch  # as it is: the caller looks for keys in it, then redacts it


class CommitAction(_Action):
    """``git.commit``: stage the files (all of the changes, or the ones named) and commit them."""

    operation = "commit"
    plans_with_models = True

    def plan(self, asked: str = "", folder: str = "", message: str = "",
             paths: list[str] | None = None, all: bool = True,  # noqa: A002 - the grammar's word
             models: Any = None, **_: object) -> GitPlan:  # fmt: skip
        from vesper.capabilities.tools.gitlocal import _inside, in_progress
        from vesper.core import gitdraft

        repo = _repo(folder)
        name, email = gitrun.identity()
        expected = expected_identity()
        if not name or not email:
            raise PlanError("your git config has no user.name and user.email: set them with "
                            "`git config --global user.name ...` first")  # fmt: skip
        if name != expected:
            raise PlanError(f"commits are made as {expected}, and your git config says {name}: "
                            "say who commits in data/github/settings.json (identity)")  # fmt: skip
        pending = in_progress(repo)
        if pending:
            raise PlanError(f"{pending} is under way in {repo.name}: finish it in your terminal")
        changed, staged = _changed_files(repo)
        if paths:
            files = [_inside(repo, p) for p in paths]
            missing = [f for f in files if f not in changed]
            if missing:
                raise PlanError(f"{', '.join(missing)} {'has' if len(missing) == 1 else 'have'} "
                                "no changes to commit")  # fmt: skip
        else:
            files = changed
        if not files:
            raise PlanError(f"nothing to commit in {repo.name}: the working tree is clean")
        branch = current_branch(repo)
        from vesper.capabilities.tools.gitlocal import _redact

        stats, raw = _patch_for(repo, files)
        found = _findings(raw)  # before redaction, or no key could ever be found
        patch = _redact(raw)
        calls: list[Any] = []
        drafted_by = "you"
        if not message:
            from vesper.capabilities.tools.gitlocal import github_of

            private = _private(github_of(repo))
            message, drafted_by = gitdraft.commit_message(stats, patch, models=models,
                                                          private=private, calls=calls)  # fmt: skip
        message = message.strip()
        if len(message) > 5000:
            raise PlanError("the commit message is over 5,000 characters")
        default = default_branch(repo)
        new_branch = ""
        if not branch or branch == default:
            new_branch = valid_branch(repo, gitdraft.slug(message.splitlines()[0]))
            while branch_exists(repo, new_branch):
                new_branch = valid_branch(
                    repo,
                    f"{new_branch}-2"
                    if not new_branch[-1].isdigit()
                    else new_branch[:-1] + str(int(new_branch[-1]) + 1),
                )
        on = new_branch or branch
        shown = ", ".join(files[:FILES_SHOWN]) + (f" and {len(files) - FILES_SHOWN} more"
                                                   if len(files) > FILES_SHOWN else "")  # fmt: skip
        summary = message.splitlines()[0][:120]
        said = f'commit {len(files)} file(s) in {repo.name} on {on} as {name}: "{summary}"'
        notes = []
        if new_branch:
            notes.append(f"{branch or 'a detached HEAD'} changes only through pull requests, so "
                         f"this goes on a new branch, {new_branch}")  # fmt: skip
        if drafted_by == "model":
            notes.append("the message was drafted from your diff by a model; say 'commit ... as "
                         "\"...\"' to give your own")  # fmt: skip
        elif drafted_by == "rule":
            notes.append("the message was made from the file names; say 'commit ... as \"...\"' "
                         "to give your own")  # fmt: skip
        hooks = _hooks(repo, "pre-commit", "commit-msg", "prepare-commit-msg")
        if hooks:
            notes.append(f"your repository's {', '.join(hooks)} hook{'s' if len(hooks) > 1 else ''}"
                         " run first and may refuse it")  # fmt: skip
        change = GitChange(
            "commit", str(repo), said + (f" ({'; '.join(notes)})" if notes else "") + f": {shown}",
            effect=f"a commit on {on}, on this machine only (nothing leaves until a push)",
            undo="vesper undo takes the commit back and leaves your changes staged",
            always_ask=("the change holds what looks like a key: " + "; ".join(found)) if found
            else "",
        )  # fmt: skip
        detail = {"files": files, "message": message, "branch": branch, "new_branch": new_branch,
                  "head": _head(repo), "staged_before": staged, "drafted_by": drafted_by,
                  "identity": name}  # fmt: skip
        return GitPlan("commit", str(repo), [change], detail, calls)

    def apply(self, plan: GitPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        repo = Path(plan.repo)
        d = plan.detail
        if _head(repo) != d["head"] or current_branch(repo) != d["branch"]:
            raise GitRefused("the repository moved on after vesper read it; nothing was "
                             "committed. Ask again to see it as it is now")  # fmt: skip
        left: dict[str, Any] = {}

        def commit() -> dict[str, Any]:
            created = False
            try:
                if d["new_branch"]:
                    gitrun.run(repo, "switch", "-q", "-c", d["new_branch"], write=True)
                    created = True
                gitrun.run(repo, "add", "-A", "--", *d["files"], write=True)
                gitrun.execute(repo, "commit", "-q", "-F", "-", "--", *d["files"], write=True,
                               hooks=True, stdin=d["message"].encode("utf-8"))  # fmt: skip
            except gitrun.GitError as error:
                _put_back(repo, d, created)
                said = str(error)
                if error.output:
                    said += f"\n{error.output}"
                raise GitRefused(f"the commit was refused, and nothing was left changed: {said}") \
                    from None  # fmt: skip
            head = _head(repo)
            left.update({"resource": str(repo), "head": head, "branch": current_branch(repo)})
            return dict(left)

        prior = {"head": d["head"], "branch": d["branch"], "new_branch": d["new_branch"]}
        entry = self._journal(plan, journal, trace_id, f"a commit in {repo.name}", prior, commit)
        short = left["head"][:7]
        where = f" on the new branch {d['new_branch']}" if d["new_branch"] else f" on {d['branch']}"
        done = (f"Committed {len(d['files'])} file(s){where} ({short}): "
                f"{d['message'].splitlines()[0]}. vesper undo takes it back; say 'push my branch' "
                "to send it to GitHub.")  # fmt: skip
        return _result(plan, done, entry, commit=left["head"], branch=left["branch"],
                       new_branch=d["new_branch"], files=d["files"])  # fmt: skip


def _put_back(repo: Path, detail: dict[str, Any], created: bool) -> None:
    """After a refused commit: the index as it was for the files vesper added, and the branch."""
    added = [f for f in detail["files"] if f not in set(detail.get("staged_before") or [])]
    try:
        if added and detail.get("head"):
            gitrun.run(repo, "reset", "-q", "--", *added, write=True)
        elif added:
            gitrun.run(repo, "rm", "-q", "--cached", "--", *added, write=True)
        if created:
            gitrun.run(repo, "switch", "-q", detail["branch"], write=True)
            gitrun.run(repo, "branch", "-q", "-D", detail["new_branch"], write=True)
    except gitrun.GitError:
        pass  # what is left is said by git status; the commit itself was not made


def _private(repo: str) -> bool:
    """Question 5: a repository GitHub does not say is public is private."""
    if not repo:
        return True
    from vesper.capabilities.tools import github

    try:
        with github.session() as gh:
            return gh.private(repo)
    except Exception:  # noqa: BLE001 - no network, no vault: unknown counts as private
        return True


# ------------------------------------------------------------------ git.switch
class SwitchAction(_Action):
    """``git.switch``: to a branch that exists (or one on GitHub, tracked), or a new one."""

    operation = "switch"

    def plan(self, asked: str = "", folder: str = "", branch: str = "", create: bool = False,
             **_: object) -> GitPlan:  # fmt: skip
        repo = _repo(folder)
        name = valid_branch(repo, branch)
        now = current_branch(repo)
        if name == now:
            raise PlanError(f"you are already on {name}")
        local = branch_exists(repo, name)
        remote = branch_exists(repo, name, remote=True)
        if create and (local or remote):
            raise PlanError(f"a branch called {name} already exists: say 'switch to branch {name}'")
        if not create and not local and not remote:
            raise PlanError(f"{repo.name} has no branch called {name}: say 'create a branch called "
                            f"{name}' to make one")  # fmt: skip
        making = create or (not local and remote)
        said = (f"make the branch {name} from {now or 'HEAD'} and switch to it" if create else
                f"switch {repo.name} to {name}, tracking origin/{name}" if making else
                f"switch {repo.name} from {now or 'a detached HEAD'} to {name}")  # fmt: skip
        change = GitChange("switch", str(repo), said + "; uncommitted changes come along, and git "
                           "refuses if they would be overwritten",
                           undo="vesper undo switches back" + (" and deletes the new branch if "
                                                               "nothing was committed on it"
                                                               if making else ""))  # fmt: skip
        return GitPlan(
            "switch",
            str(repo),
            [change],
            {"branch": now, "to": name, "create": making, "head": _head(repo)},
        )

    def apply(self, plan: GitPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        repo = Path(plan.repo)
        d = plan.detail
        left: dict[str, Any] = {}

        def switch() -> dict[str, Any]:
            try:
                args = ["switch", "-q", *(("-c",) if d["create"] and not branch_exists(
                    repo, d["to"], remote=True) else ()), d["to"]]  # fmt: skip
                gitrun.run(repo, *args, write=True)
            except gitrun.GitError as error:
                raise GitRefused(f"git did not switch: {error}") from None
            left.update({"resource": str(repo), "branch": d["to"], "head": _head(repo)})
            return dict(left)

        prior = {"branch": d["branch"], "created": d["create"], "head": d["head"]}
        entry = self._journal(plan, journal, trace_id, f"a switch to {d['to']}", prior, switch)
        done = (f"Now on {d['to']}" + (" (a new branch)" if d["create"] else "") + ". vesper undo "
                f"switches back to {d['branch'] or 'where you were'}.")  # fmt: skip
        return _result(plan, done, entry, branch=d["to"], created=d["create"])


# ------------------------------------------------------------------ git.stash
class StashAction(_Action):
    """``git.stash``: put the uncommitted changes away (new files too), or bring them back."""

    operation = "stash"

    def plan(self, asked: str = "", folder: str = "", op: str = "save", **_: object) -> GitPlan:
        repo = _repo(folder)
        if op == "pop":
            listed = _git(repo, "stash", "list", "--format=%gd%x00%s").strip().splitlines()
            if not listed:
                raise PlanError(f"{repo.name} has nothing stashed")
            ref, subject = (listed[0].split("\0") + [""])[:2]
            change = GitChange("pop", str(repo), f"bring back the newest stash in {repo.name} "
                               f"({subject[:80]}) and drop it from the stash list",
                               undo="say 'stash my changes' to put them away again")  # fmt: skip
            top = _git(repo, "rev-parse", "refs/stash").strip()
            return GitPlan("pop", str(repo), [change], {"stash": top, "count": len(listed)})
        changed, _ = _changed_files(repo)
        if not changed:
            raise PlanError(f"nothing to stash in {repo.name}: the working tree is clean")
        change = GitChange("stash", str(repo), f"put away {len(changed)} changed file(s) in "
                           f"{repo.name} (new files too), leaving the working tree clean",
                           undo="vesper undo brings them back")  # fmt: skip
        return GitPlan("stash", str(repo), [change], {"files": changed, "head": _head(repo)})

    def apply(self, plan: GitPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        from datetime import datetime

        repo = Path(plan.repo)
        left: dict[str, Any] = {}

        def stash() -> dict[str, Any]:
            try:
                if plan.operation == "pop":
                    gitrun.run(repo, "stash", "pop", "-q", write=True)
                else:
                    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
                    gitrun.run(repo, "stash", "push", "-q", "-u", "-m", f"vesper {stamp}",
                               write=True)  # fmt: skip
                    left["stash"] = gitrun.run(repo, "rev-parse", "refs/stash").strip()
            except gitrun.GitError as error:
                raise GitRefused(f"git did not {'pop' if plan.operation == 'pop' else 'stash'}: "
                                 f"{error}") from None  # fmt: skip
            left["resource"] = str(repo)
            return dict(left)

        reversible = plan.operation == "stash"
        entry = self._journal(plan, journal, trace_id, f"a stash in {repo.name}", dict(plan.detail),
                              stash, reversible=reversible)  # fmt: skip
        done = ("Brought the stashed changes back." if plan.operation == "pop" else
                f"Put {len(plan.detail['files'])} changed file(s) away. vesper undo brings them "
                "back; so does 'pop my stash'.")  # fmt: skip
        return _result(plan, done, entry)


# ------------------------------------------------------------------ git.pull
class PullAction(_Action):
    """``git.pull``: fetch the branch's upstream from GitHub and fast-forward to it (never a
    merge commit, never a rebase: when both sides moved, the owner decides in their terminal)."""

    operation = "pull"

    def plan(self, asked: str = "", folder: str = "", **_: object) -> GitPlan:
        repo = _repo(folder)
        branch = current_branch(repo)
        if not branch:
            raise PlanError("you are on a detached HEAD: switch to a branch first")
        try:
            upstream = gitrun.run(repo, "rev-parse", "--abbrev-ref",
                                  f"{branch}@{{upstream}}").strip()  # fmt: skip
        except gitrun.GitError:
            raise PlanError(f"{branch} does not track a branch on GitHub yet: push it first") \
                from None  # fmt: skip
        remote, _, theirs = upstream.partition("/")
        url = gitrun.remote_url(repo, remote)
        try:
            gitrun.check_remote(url)
        except gitrun.GitError as error:
            raise PlanError(str(error)) from None
        change = GitChange("pull", str(repo), f"fetch {upstream} from GitHub and bring {branch} "
                           "up to it (fast-forward only: refused if both have new commits)",
                           undo="vesper undo puts the branch back where it was; your uncommitted "
                           "changes are kept")  # fmt: skip
        return GitPlan(
            "pull",
            str(repo),
            [change],
            {"branch": branch, "remote": remote, "theirs": theirs, "head": _head(repo)},
        )

    def apply(self, plan: GitPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        from vesper.capabilities.tools import github

        repo = Path(plan.repo)
        d = plan.detail
        with github.session() as gh:
            token = gh.write_token or gh.token
        left: dict[str, Any] = {}

        def pull() -> dict[str, Any]:
            try:
                gitrun.fetch(repo, f"refs/heads/{d['theirs']}:refs/remotes/{d['remote']}/"
                             f"{d['theirs']}", token=token, remote=d["remote"])  # fmt: skip
                gitrun.run(repo, "merge", "--ff-only", "-q", f"{d['remote']}/{d['theirs']}",
                           write=True)  # fmt: skip
            except gitrun.GitError as error:
                said = str(error)
                if "not possible to fast-forward" in (error.output + said).lower() or \
                        "diverg" in (error.output + said).lower():  # fmt: skip
                    said = (f"{d['branch']} and {d['remote']}/{d['theirs']} both have new "
                            "commits: merge or rebase them in your terminal")  # fmt: skip
                raise GitRefused(f"nothing was pulled: {said}") from None
            left.update({"resource": str(repo), "head": _head(repo), "branch": d["branch"]})
            return dict(left)

        entry = self._journal(plan, journal, trace_id, f"a pull into {d['branch']}",
                              {"head": d["head"], "branch": d["branch"]}, pull)  # fmt: skip
        moved = d["head"] != left["head"]
        count = _git(repo, "rev-list", "--count", f"{d['head']}..{left['head']}").strip() if (
            moved and d["head"]) else "0"  # fmt: skip
        theirs = f"{d['remote']}/{d['theirs']}"
        done = (f"{d['branch']} is up to date with {theirs}: {count} new commit(s) brought in. "
                "vesper undo puts it back." if moved else
                f"{d['branch']} was already up to date with {theirs}.")  # fmt: skip
        return _result(plan, done, entry, head=left["head"], commits=int(count))


# ------------------------------------------------------------------ git.revert
class RevertAction(_Action):
    """``git.revert``: a new commit that undoes one (the last, or one named by its id)."""

    operation = "revert"

    def plan(self, asked: str = "", folder: str = "", commit: str = "", **_: object) -> GitPlan:
        repo = _repo(folder)
        target = commit or "HEAD"
        try:
            sha = gitrun.run(repo, "rev-parse", "--verify", f"{target}^{{commit}}").strip()
        except gitrun.GitError:
            raise PlanError(f"{repo.name} has no commit {commit or '(none yet)'}") from None
        parents = _git(repo, "rev-list", "--parents", "-n1", sha).split()
        if len(parents) > 2:
            raise PlanError("that is a merge commit: revert it in your terminal, choosing the side")
        changed, _ = _changed_files(repo)
        if changed:
            raise PlanError(f"{repo.name} has uncommitted changes: commit or stash them first")
        subject = _git(repo, "log", "-1", "--format=%s", sha).strip()
        branch = current_branch(repo)
        change = GitChange("revert", str(repo), f"make a new commit on {branch} that undoes "
                           f"{sha[:7]} (\"{subject[:100]}\")",
                           effect="a commit on this machine only", undo="vesper undo takes the "
                           "revert commit back")  # fmt: skip
        return GitPlan("revert", str(repo), [change], {"commit": sha, "head": _head(repo),
                                                       "branch": branch})  # fmt: skip

    def apply(self, plan: GitPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        repo = Path(plan.repo)
        d = plan.detail
        left: dict[str, Any] = {}

        def revert() -> dict[str, Any]:
            try:
                gitrun.run(repo, "revert", "--no-edit", d["commit"], write=True, hooks=True)
            except gitrun.GitError as error:
                with contextlib.suppress(gitrun.GitError):
                    gitrun.run(repo, "revert", "--abort", write=True)
                raise GitRefused(f"the revert was refused and taken back: {error}") from None
            left.update({"resource": str(repo), "head": _head(repo), "branch": d["branch"]})
            return dict(left)

        entry = self._journal(plan, journal, trace_id, f"a revert of {d['commit'][:7]}",
                              {"head": d["head"], "branch": d["branch"]}, revert)  # fmt: skip
        done = (f"Reverted {d['commit'][:7]} with a new commit ({left['head'][:7]}). vesper undo "
                "takes it back.")  # fmt: skip
        return _result(plan, done, entry, commit=left["head"])


# ------------------------------------------------------------------ git.push
def _push_range(repo: Path, branch: str) -> tuple[str, list[str]]:
    """What a push of ``branch`` would send: the base it is measured from, and the commits."""
    try:
        upstream = gitrun.run(repo, "rev-parse", "--verify", "--quiet",
                              f"refs/remotes/origin/{branch}").strip()  # fmt: skip
    except gitrun.GitError:
        upstream = ""
    if upstream:
        listed = _git(repo, "rev-list", "--reverse", f"{upstream}..{branch}").split()
        return upstream, listed
    listed = _git(repo, "rev-list", "--reverse", branch, "--not", "--remotes=origin").split()
    base = ""
    if listed:
        first_parent = _git(repo, "rev-list", "--parents", "-n1", listed[0]).split()[1:2]
        base = first_parent[0] if first_parent else ""
    return base, listed


class PushAction(_Action):
    """``git.push``: one branch, never the default one, never forced, never a tag."""

    operation = "push"

    def plan(self, asked: str = "", folder: str = "", branch: str = "", **_: object) -> GitPlan:
        from vesper.capabilities.tools import github
        from vesper.capabilities.tools.gitlocal import _redact, github_of

        repo = _repo(folder)
        name = branch or current_branch(repo)
        if not name:
            raise PlanError("you are on a detached HEAD: switch to a branch, or name one")
        if not branch_exists(repo, name):
            raise PlanError(f"{repo.name} has no branch called {name}")
        default = default_branch(repo)
        if name == default:
            raise PlanError(f"{name} is the default branch, which changes only through pull "
                            "requests: commit on a new branch (\"commit my changes\" makes one) "
                            "and push that")  # fmt: skip
        url = gitrun.remote_url(repo, push=True)
        try:
            gitrun.check_remote(url)
        except gitrun.GitError as error:
            raise PlanError(str(error)) from None
        target = github_of(repo) or url
        with github.session() as gh:
            if not gh.can_write():
                raise PlanError(github.WRITE_SETUP)
        base, commits = _push_range(repo, name)
        if not commits:
            raise PlanError(f"{name} has nothing GitHub does not have already")
        subjects = [_redact(s) for s in _git(repo, "log", "--format=%s", "--reverse",
                                             f"-n{len(commits)}", name).splitlines()]  # fmt: skip
        patch = _git(repo, "diff", "--no-color", "--no-ext-diff",
                     *((f"{base}..{name}",) if base else (name,)))  # fmt: skip
        from vesper.safety import canaries

        canaries.watch(patch, path="git.push", destination="github.com")  # a canary stops it here
        found = _findings(patch)
        hooks = _hooks(repo, "pre-push")
        shown = "; ".join(subjects[-5:])
        said = f"push {name} to GitHub ({target}): {len(commits)} commit(s), {shown}" + (
            ". Your repository's pre-push hook runs first" if hooks else ""
        )
        change = GitChange(
            "push", str(repo), said,
            effect=f"the commits on {name} reach {target} on GitHub, where anyone who can see the "
            "repository can read them",
            irreversible="what reached GitHub has been seen, and vesper never force-pushes to take "
            "it back",
            always_ask=("the commits hold what looks like a key: " + "; ".join(found)) if found
            else "",
        )  # fmt: skip
        return GitPlan("push", str(repo), [change], {"branch": name, "commits": commits,
                                                     "github": github_of(repo)})  # fmt: skip

    def apply(self, plan: GitPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        from vesper.capabilities.tools import github

        repo = Path(plan.repo)
        d = plan.detail
        if _head_of(repo, d["branch"]) != d["commits"][-1]:
            raise GitRefused(f"{d['branch']} moved on after vesper read it; nothing was pushed. "
                             "Ask again to see what would be pushed now")  # fmt: skip
        with github.session() as gh:
            token = gh.write_token
        if token is None:
            raise GitRefused(github.WRITE_SETUP)

        def push() -> dict[str, Any]:
            try:
                gitrun.push(repo, d["branch"], token=token)
            except gitrun.GitError as error:
                text = (str(error) + " " + error.output).lower()
                if "rejected" in text or "non-fast-forward" in text or "fetch first" in text:
                    raise GitRefused(
                        f"GitHub refused the push: {d['branch']} on GitHub has commits "
                        "this one does not; pull the latest changes first"
                    ) from None
                if "hook" in text:
                    raise GitRefused(f"your pre-push hook refused it: {error.output or error}") \
                        from None  # fmt: skip
                raise
            return {"resource": str(repo), "branch": d["branch"], "head": d["commits"][-1]}

        entry = self._journal(plan, journal, trace_id, f"a push of {d['branch']}",
                              {"branch": d["branch"]}, push, reversible=False)  # fmt: skip
        repo_name = d["github"]
        link = f"https://github.com/{repo_name}/pull/new/{d['branch']}" if repo_name else ""
        done = (f"Pushed {len(d['commits'])} commit(s) of {d['branch']} to GitHub. Say 'open a "
                "pull request' to propose them" + (f" ({link})" if link else "") + ". A push "
                "cannot be taken back.")  # fmt: skip
        return _result(plan, done, entry, branch=d["branch"], commits=len(d["commits"]), link=link)


def _head_of(repo: Path, branch: str) -> str:
    try:
        return gitrun.run(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}").strip()
    except gitrun.GitError:
        return ""


class PrCheckoutAction(_Action):
    """``gh.pr_checkout``: a pull request's head fetched into a local branch ``pr-N`` and
    switched to, to try it here. vesper undo switches back and deletes that branch."""

    operation = "switch"

    def plan(self, asked: str = "", folder: str = "", repo: str = "", number: int = 0,
             **_: object) -> GitPlan:  # fmt: skip
        from vesper.capabilities.errors import PreconditionError
        from vesper.capabilities.tools import github
        from vesper.capabilities.tools.gitlocal import github_of

        local = _repo(folder)
        target = repo or github_of(local)
        if not target:
            raise PlanError(f"{local.name}'s origin is not on GitHub")
        if int(number or 0) <= 0:
            raise PlanError('say which pull request by its number: "checkout pr 12"')
        try:
            with github.session() as gh:
                pr = gh.get(f"/repos/{target}/pulls/{int(number)}")
        except PreconditionError as error:
            raise PlanError(str(error)) from None
        name = valid_branch(local, f"pr-{int(number)}")
        if branch_exists(local, name):
            raise PlanError(f"{local.name} has a branch {name} already: say 'switch to branch "
                            f"{name}'")  # fmt: skip
        now = current_branch(local)
        title = " ".join(str(pr.get("title") or "").split())[:100]
        change = GitChange("switch", str(local), f"fetch pull request #{number} (\"{title}\") from "
                           f"{target} into a new branch {name} and switch {local.name} to it",
                           undo=f"vesper undo switches back to {now or 'where you were'} and "
                           f"deletes {name}")  # fmt: skip
        return GitPlan("switch", str(local), [change], {
            "branch": now, "to": name, "create": True, "head": _head(local),
            "number": int(number), "sha": str((pr.get("head") or {}).get("sha") or ""),
        })  # fmt: skip

    def apply(self, plan: GitPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        from vesper.capabilities.tools import github

        repo = Path(plan.repo)
        d = plan.detail
        with github.session() as gh:
            token = gh.write_token or gh.token
        left: dict[str, Any] = {}

        def checkout() -> dict[str, Any]:
            try:
                gitrun.fetch(repo, f"refs/pull/{d['number']}/head:refs/heads/{d['to']}",
                             token=token)  # fmt: skip
                gitrun.run(repo, "switch", "-q", d["to"], write=True)
            except gitrun.GitError as error:
                with contextlib.suppress(gitrun.GitError):
                    if _head_of(repo, d["to"]) and current_branch(repo) != d["to"]:
                        gitrun.run(repo, "branch", "-q", "-D", d["to"], write=True)
                raise GitRefused(f"the pull request was not checked out: {error}") from None
            left.update({"resource": str(repo), "branch": d["to"], "head": _head(repo)})
            return dict(left)

        prior = {"branch": d["branch"], "created": True, "head": d["head"], "made_at": left.get(
            "head") or d["sha"]}  # fmt: skip
        entry = self._journal(plan, journal, trace_id, f"pull request #{d['number']} checked out",
                              prior, checkout)  # fmt: skip
        done = (f"On {d['to']} now, pull request #{d['number']} as it is on GitHub. vesper undo "
                f"switches back to {d['branch'] or 'where you were'}.")  # fmt: skip
        return _result(plan, done, entry, branch=d["to"], created=True)


commit = CommitAction()
switch = SwitchAction()
pr_checkout = PrCheckoutAction()
stash = StashAction()
pull = PullAction()
revert = RevertAction()
push = PushAction()


# ------------------------------------------------------------------ vesper undo
class Reverser:
    """Takes back a local git change, only while the repository is as vesper left it."""

    def describe(self, entry: Any) -> str:
        return {
            "commit": "take the commit back (your changes stay, staged)",
            "revert": "take the revert commit back",
            "pull": "put the branch back where it was before the pull",
            "switch": "switch back to the branch before",
            "stash": "bring the stashed changes back",
        }.get(_git_operation(entry), "take it back")

    def check(self, entry: Any) -> str:
        repo = Path(entry.resource)
        after = entry.after_state or {}
        if not repo.is_dir():
            return f"{repo} is not there any more"
        try:
            if _git_operation(entry) == "stash":
                top = gitrun.run(repo, "rev-parse", "--verify", "--quiet", "refs/stash").strip()
                return (
                    "" if top == after.get("stash") else "the stash vesper made is not the newest"
                )
            now_branch = gitrun.run(repo, "branch", "--show-current").strip()
            now_head = _head(repo)
        except gitrun.GitError:
            return f"{repo.name} could not be read"
        if now_branch != after.get("branch") or now_head != after.get("head"):
            return (f"{repo.name} has moved on since (a new commit, or another branch); it is left "
                    "as it is")  # fmt: skip
        return ""

    def reverse(self, entry: Any) -> dict[str, Any] | None:
        repo = Path(entry.resource)
        prior = entry.prior_state or {}
        if _git_operation(entry) == "commit":
            target = prior.get("head") or ""
            if target:
                gitrun.run(repo, "reset", "-q", "--soft", target, write=True)
            else:  # the first commit of a repository: nothing to reset to
                gitrun.run(repo, "update-ref", "-d", "HEAD", write=True)
            if prior.get("new_branch"):
                gitrun.run(repo, "switch", "-q", prior["branch"], write=True)
                gitrun.run(repo, "branch", "-q", "-D", prior["new_branch"], write=True)
        elif _git_operation(entry) in ("revert", "pull"):
            gitrun.run(repo, "reset", "-q", "--keep", prior["head"], write=True)
        elif _git_operation(entry) == "switch":
            gitrun.run(repo, "switch", "-q", prior["branch"], write=True)
            made = (entry.after_state or {}).get("branch")
            start = prior.get("made_at") or prior.get("head")  # a pull request's head, or HEAD
            if prior.get("created") and made and _head_of(repo, made) == start:
                gitrun.run(repo, "branch", "-q", "-D", made, write=True)
        elif _git_operation(entry) == "stash":
            gitrun.run(repo, "stash", "pop", "-q", write=True)
        return None


def reverser() -> Reverser:
    return Reverser()


# ------------------------------------------------------------------ what leaves
def push_egress(folder: str = "", branch: str = "", **_: object) -> list[tuple[str, str]]:
    return [("the branch's commits (code, messages, your name and email as the author)",
             "github.com")]  # fmt: skip


def pull_egress(folder: str = "", **_: object) -> list[tuple[str, str]]:
    return [("the repository's name and the branch asked for", "github.com")]
