"""``git.status``, ``git.diff``, ``git.log``, ``git.branches``: a local repository, read
(2026-11-27, documents/github-expert.md).

Which repository: the folder written, else the folder in front (a terminal's or VS Code's), else
the active project's (``github.local_repo``). Everything is read with the project's MinGit
through ``core/gitrun`` (no hooks, no fsmonitor, the owner's config filtered). Nothing leaves the
machine and no model reads any of it; a diff and commit subjects pass the redactor, so a key in a
change is shown as ``[REDACTED:...]``, never as itself.

Each result says what it found in a sentence first, then the detail, and (``next``) what the
person can ask for next, in words vesper reads ("commit my changes as '...'").
"""

import re
from pathlib import Path, PurePosixPath
from typing import Any

from vesper.capabilities.errors import PreconditionError
from vesper.core import gitrun

PATCH_CHARS = 24_000
FILES_SHOWN = 200
LOG_DEFAULT = 10
LOG_MAX = 100


def _repo(folder: str) -> Path:
    from vesper.capabilities.tools.github import local_repo

    return local_repo(folder)


def _git(repo: Path, *args: str) -> str:
    try:
        return gitrun.run(repo, *args)
    except gitrun.GitError as error:
        raise PreconditionError(str(error)) from None


def _redact(text: str) -> str:
    from vesper.safety.redaction import Redactor

    return Redactor().redact(text)


def _inside(repo: Path, path: str) -> str:
    """``path`` as git names it inside ``repo`` (forward slashes); refused when it leaves it."""
    raw = path.strip().strip("'\"").replace("\\", "/")
    candidate = Path(raw)
    if candidate.is_absolute():
        try:
            raw = candidate.resolve().relative_to(repo.resolve()).as_posix()
        except ValueError:
            raise PreconditionError(f"{path} is not inside {repo.name}") from None
    parts = PurePosixPath(raw).parts
    if not parts or ".." in parts or raw.startswith("/"):
        raise PreconditionError(f"{path} is not a path inside {repo.name}")
    return PurePosixPath(*parts).as_posix()


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def head(repo: Path) -> str:
    try:
        return gitrun.run(repo, "rev-parse", "--verify", "--quiet", "HEAD").strip()
    except gitrun.GitError:
        return ""  # a repository with no commit yet


def github_of(repo: Path) -> str:
    """owner/name of the repository's origin on github.com, or "" (a local-only repository)."""
    from vesper.capabilities.tools.github import _ORIGIN

    try:
        url = gitrun.remote_url(repo)
    except gitrun.GitError:
        return ""
    found = _ORIGIN.match(url)
    return f"{found.group('owner')}/{found.group('name')}" if found else ""


def in_progress(repo: Path) -> str:
    """A merge, rebase, cherry-pick or revert left half done, in words; "" when none."""
    git_dir = Path(_git(repo, "rev-parse", "--absolute-git-dir").strip())
    for name, words in (("MERGE_HEAD", "a merge"), ("rebase-merge", "a rebase"),
                        ("rebase-apply", "a rebase"), ("CHERRY_PICK_HEAD", "a cherry-pick"),
                        ("REVERT_HEAD", "a revert")):  # fmt: skip
        if (git_dir / name).exists():
            return words
    return ""


# ------------------------------------------------------------------ git.status
def _status_entries(repo: Path) -> dict[str, Any]:
    out = _git(repo, "status", "--porcelain=v2", "--branch", "-z", "--untracked-files=normal")
    found: dict[str, Any] = {"branch": "", "upstream": "", "ahead": 0, "behind": 0}
    for name in ("staged", "unstaged", "untracked", "conflicts"):
        found[name] = []
    items = out.split("\0")
    index = 0
    while index < len(items):
        line = items[index]
        index += 1
        if line.startswith("# branch.head "):
            found["branch"] = line.split(" ", 2)[2]
        elif line.startswith("# branch.upstream "):
            found["upstream"] = line.split(" ", 2)[2]
        elif line.startswith("# branch.ab "):
            ahead, behind = line.split(" ")[2:4]
            found["ahead"], found["behind"] = int(ahead.lstrip("+")), int(behind.lstrip("-"))
        elif line.startswith(("1 ", "2 ")):
            fields = line.split(" ", 8 if line.startswith("1") else 9)
            xy, path = fields[1], fields[-1]
            if line.startswith("2 "):
                index += 1  # the original path follows a rename
            if xy[0] != ".":
                found["staged"].append(path)
            if xy[1] != ".":
                found["unstaged"].append(path)
        elif line.startswith("u "):
            found["conflicts"].append(line.split(" ", 10)[-1])
        elif line.startswith("? "):
            found["untracked"].append(line[2:])
    return found


def status(asked: str = "", folder: str = "") -> dict[str, Any]:
    """The branch, how it stands against its upstream, and what is changed, in a sentence."""
    repo = _repo(folder)
    found = _status_entries(repo)
    branch = found["branch"]
    detached = branch in ("(detached)", "")
    said = [f"In {repo.name} you are on {'no branch (a detached HEAD)' if detached else branch}"]
    if found["upstream"]:
        ahead, behind = found["ahead"], found["behind"]
        if ahead or behind:
            parts = [f"{_plural(n, 'commit')} {side}"
                     for n, side in ((ahead, "ahead"), (behind, "behind")) if n]  # fmt: skip
            said[0] += f", {' and '.join(parts)} of {found['upstream']}"
        else:
            said[0] += f", up to date with {found['upstream']} (as of the last fetch)"
    elif not detached:
        said[0] += ", not pushed to GitHub yet"
    said[0] += "."
    changed = sorted(set(found["staged"]) | set(found["unstaged"]))
    pending = in_progress(repo)
    if pending:
        said.append(f"{pending.capitalize()} is under way; finish or abort it in your terminal.")
    if found["conflicts"]:
        said.append(f"{_plural(len(found['conflicts']), 'file')} have conflicts to resolve.")
    if changed or found["untracked"]:
        detail = f"{_plural(len(changed) + len(found['untracked']), 'file')} changed"
        bits = []
        if found["staged"]:
            bits.append(f"{len(found['staged'])} staged")
        if found["untracked"]:
            bits.append(f"{len(found['untracked'])} new")
        said.append(detail + (f" ({', '.join(bits)})" if bits else "") + ".")
    else:
        said.append("Nothing to commit: the working tree is clean.")
    last = _git(repo, "log", "-1", "--format=%h%x00%s%x00%cr").strip() if head(repo) else ""
    if last:
        sha, subject, when = (last.split("\0") + ["", "", ""])[:3]
        said.append(f"Last commit {when}: {_redact(subject)[:120]} ({sha}).")
    nxt: list[str] = []
    if changed or found["untracked"]:
        nxt += ["show my diff", "commit my changes as 'describe the change'"]
    if found["ahead"] or (not found["upstream"] and head(repo) and not detached):
        nxt.append("push my branch")
    if found["behind"]:
        nxt.append("pull the latest changes")
    if not changed and not found["untracked"] and found["upstream"] and not found["ahead"]:
        nxt.append("open a pull request")
    files = ([f"{p} (staged)" for p in found["staged"]]
             + [f"{p} (changed, not staged)" for p in found["unstaged"] if p not in found["staged"]]
             + [f"{p} (new, not tracked)" for p in found["untracked"]]
             + [f"{p} (conflict)" for p in found["conflicts"]])  # fmt: skip
    return {
        "said": " ".join(said), "repo": str(repo), "branch": branch,
        "upstream": found["upstream"], "ahead": found["ahead"], "behind": found["behind"],
        "staged": found["staged"], "unstaged": found["unstaged"], "untracked": found["untracked"],
        "conflicts": found["conflicts"], "files": files[:FILES_SHOWN],
        "clean": not (changed or found["untracked"] or found["conflicts"]),
        "in_progress": pending, "next": nxt, "head": head(repo), "github": github_of(repo),
    }  # fmt: skip


# ------------------------------------------------------------------ git.diff
def _numstat(text: str) -> list[dict[str, Any]]:
    files = []
    for line in text.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        added, removed, path = parts
        binary = added == "-"
        files.append({"path": path, "added": 0 if binary else int(added),
                      "removed": 0 if binary else int(removed), "binary": binary})  # fmt: skip
    return files


def diff(asked: str = "", folder: str = "", path: str = "", staged: bool = False,
         against: str = "") -> dict[str, Any]:  # fmt: skip
    """What changed: the files with their counts, and the patch (redacted, capped)."""
    repo = _repo(folder)
    selection: list[str] = []
    if against:
        if not re.fullmatch(r"[A-Za-z0-9][\w./-]{0,99}", against):
            raise PreconditionError(f"{against} is not a branch or commit vesper reads")
        # the work as it is now (committed on this branch or not) against the branch named
        selection = ["--cached", against] if staged else [against]
    elif staged:
        selection = ["--cached"]
    elif head(repo):
        selection = ["HEAD"]  # everything not committed yet, staged or not: what "my diff" means
    paths = ["--", _inside(repo, path)] if path else []
    numstat = _numstat(_git(repo, "diff", "--numstat", "--no-renames", *selection, *paths))
    patch = _git(repo, "diff", "--no-color", "--no-ext-diff", "--no-textconv", *selection,
                 *paths)  # fmt: skip
    patch = _redact(patch)
    cut = len(patch) > PATCH_CHARS
    if cut:
        patch = patch[:PATCH_CHARS].rsplit("\n", 1)[0] + "\n... (cut here: ask for one file)"
    what = (f"against {against}" if against else "staged for the next commit" if staged
            else "not committed yet")  # fmt: skip
    if not numstat:
        said = f"No changes {what} in {repo.name}" + (f" for {path}" if path else "") + "."
    else:
        added = sum(f["added"] for f in numstat)
        removed = sum(f["removed"] for f in numstat)
        named = ", ".join(f"{f['path']} (+{f['added']} -{f['removed']})" for f in numstat[:4])
        more = f" and {len(numstat) - 4} more" if len(numstat) > 4 else ""
        said = (f"{_plural(len(numstat), 'file')} changed {what}, +{added} -{removed}: "
                f"{named}{more}.")  # fmt: skip
    if not staged and not against and not path:
        untracked = _status_entries(repo)["untracked"]
        if untracked:
            said += (f" {_plural(len(untracked), 'new file')} not tracked yet "
                     f"({', '.join(untracked[:3])}) are not in a diff until added.")  # fmt: skip
    rows = [f"{f['path']}: " + ("binary" if f["binary"] else f"+{f['added']} -{f['removed']}")
            for f in numstat[:FILES_SHOWN]]  # fmt: skip
    return {"said": said, "repo": str(repo), "files": numstat[:FILES_SHOWN], "changes": rows,
            "patch": patch, "cut": cut, "head": head(repo)}  # fmt: skip


# ------------------------------------------------------------------ git.log
_SINCE = {"today": "midnight", "yesterday": "yesterday.midnight", "this week": "1.week.ago"}


def log(asked: str = "", folder: str = "", count: int = 0, since: str = "",
        path: str = "") -> dict[str, Any]:  # fmt: skip
    """The newest commits (of one file, or since a day), each with its page on GitHub."""
    repo = _repo(folder)
    if not head(repo):
        return {"said": f"{repo.name} has no commits yet.", "repo": str(repo), "results": [],
                "count": 0, "head": ""}  # fmt: skip
    limit = max(1, min(int(count or LOG_DEFAULT), LOG_MAX))
    args = ["log", f"-n{limit}", "--format=%H%x00%h%x00%an%x00%ar%x00%s"]
    if since:
        args.append(f"--since={_SINCE.get(since, since)}")
    if path:
        args += ["--", _inside(repo, path)]
    origin = github_of(repo)
    rows = []
    for line in _git(repo, *args).splitlines():
        full, short, author, when, subject = (line.split("\0") + [""] * 5)[:5]
        rows.append({
            "title": _redact(subject)[:200] or "(no message)",
            "detail": f"{short} by {author}, {when}",
            "url": f"https://github.com/{origin}/commit/{full}" if origin else "",
            "sha": full,
        })  # fmt: skip
    scope = (f" of {path}" if path else "") + (f" {since}" if since else "")
    if rows:
        said = (f"The last {_plural(len(rows), 'commit')}{scope} on {repo.name}; the newest: "
                f"{rows[0]['title']} ({rows[0]['detail']}).")  # fmt: skip
    else:
        said = f"No commits{scope} on {repo.name}."
    return {"said": said, "repo": str(repo), "results": rows, "count": len(rows),
            "head": head(repo)}  # fmt: skip


# ------------------------------------------------------------------ git.branches
def branches(asked: str = "", folder: str = "") -> dict[str, Any]:
    """The local branches, the current one first, each with what it tracks and how it stands."""
    repo = _repo(folder)
    out = _git(repo, "for-each-ref", "refs/heads", "--sort=-committerdate",
               "--format=%(HEAD)%00%(refname:short)%00%(upstream:short)%00%(upstream:track)"
               "%00%(committerdate:relative)")  # fmt: skip
    rows = []
    for line in out.splitlines():
        current, name, upstream, track, when = (line.split("\0") + [""] * 5)[:5]
        detail = [f"last commit {when}" if when else "no commits"]
        if upstream:
            detail.append(f"tracks {upstream}" + (f" {track}" if track else ""))
        else:
            detail.append("not on GitHub")
        rows.append({"title": f"{name} (current)" if current == "*" else name, "url": "",
                     "detail": "; ".join(detail), "current": current == "*"})  # fmt: skip
    rows.sort(key=lambda r: not r["current"])
    names = [r["title"] for r in rows]
    if rows:
        count = f"{len(rows)} branch{'es' if len(rows) != 1 else ''}"
        said = (f"{count} in {repo.name}: " + ", ".join(names[:8])
                + ("..." if len(names) > 8 else "") + ".")  # fmt: skip
    else:
        said = f"{repo.name} has no branches yet."
    return {"said": said, "repo": str(repo), "results": rows, "count": len(rows),
            "head": head(repo)}  # fmt: skip
