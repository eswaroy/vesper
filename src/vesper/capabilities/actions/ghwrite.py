"""Changes on GitHub (2026-11-27, documents/github-expert.md): pull requests (create, update,
merge, review), issues (create), both (comment, close/reopen, labels, assign), Actions (re-run,
cancel, start a workflow), repositories (create, fork, star, delete a branch), releases, gists.

ACTIONs in two phases. **The plan** reads GitHub as it is now (the pull request, its checks, the
labels, the branch) and shows exactly what will change, who GitHub will tell, and whether
``vesper undo`` can take it back. **Apply** makes that one change with the write token
(``github.Session.send``: every string sent passes the egress gate, NORMAL for a public
repository, HIGH for a private one), through the undo journal's ``remote`` primitive under the
service ``github``: the row is written before the call, and a GitHub refusal (a 4xx: nothing
was written) marks it failed.

**What cannot be taken back is said and always asked** (ALWAYS_CONFIRM in its spec): a merge, a
review, a comment, an issue, an assignment or a review request (GitHub tells people), a workflow
started, a repository made or forked, a release, a gist. **What can be** is undone only while it
is as vesper left it: a pull request vesper opened is closed, a title put back, a state reversed,
labels restored, a star taken back, a deleted branch made again at the same commit.

**The merge guard**: a merge sends the head commit the plan read, so a push between the owner's
yes and the merge makes GitHub refuse it (409), and nothing is merged.
"""

import base64
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

from vesper.capabilities.actions.filesystem import PlanError
from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import github

SERVICE = "GitHub"
BODY_SHOWN = 600
GIST_MAX_BYTES = 1_000_000


# ------------------------------------------------------------------ what the gate shows
@dataclass(frozen=True, slots=True)
class GhChange:
    operation: str
    said: str
    effect: str = ""
    undo: str = ""
    irreversible: str = ""
    always_ask: str = ""
    notifies: int = 0
    service: str = SERVICE

    @property
    def target(self) -> Path:
        return Path(SERVICE)

    def describe(self) -> str:
        return self.said

    def as_dict(self) -> dict[str, Any]:
        return {"operation": self.operation, "target": SERVICE, "notifies": self.notifies}


@dataclass(slots=True)
class GhPlan:
    operation: str
    repo: str
    changes: list[GhChange] = field(default_factory=list)
    method: str = ""
    path: str = ""
    body: dict[str, Any] | None = None
    resource: str = ""
    prior: dict[str, Any] = field(default_factory=dict)
    detail: dict[str, Any] = field(default_factory=dict)
    reversible: bool = False
    calls: list[Any] = field(default_factory=list)
    shape: type = dict  # what GitHub answers: an object, or a list (the labels endpoint)

    def as_trace_detail(self) -> dict[str, Any]:
        """Which repository and item, and how many are told; never the words sent."""
        sent = repr(sorted((self.body or {}).items())) if self.body else ""
        return {"github": {
            "operation": self.operation, "repo": self.repo,
            "number": self.detail.get("number"), "notifies": sum(c.notifies for c in self.changes),
            "body_sha256": hashlib.sha256(sent.encode()).hexdigest() if sent else None,
        }}  # fmt: skip


def _session() -> Any:
    return github.session()


def _writer(gh: Any) -> None:
    if not gh.can_write():
        raise PlanError(github.WRITE_SETUP)


def _repo(repo: str, folder: str, number: int = 0, kind: str = "any") -> str:
    """The repository the words mean; with only a number said ("merge pr 134" on the page), the
    one repository of the owner's that has it (``github.repo_of``): the plan names it, so the
    gate shows which before anything is sent."""
    try:
        return github.repo_of(repo, folder, number=number, kind=kind)
    except PreconditionError as error:
        raise PlanError(str(error)) from None


def _read(call: Any) -> Any:
    try:
        return call()
    except (PreconditionError, CapabilityError) as error:
        raise PlanError(str(error)) from None


def _number(number: Any, what: str) -> int:
    try:
        value = int(number)
    except (TypeError, ValueError):
        value = 0
    if value <= 0:
        raise PlanError(f'say which {what} by its number: "{what} 12" or "#12"')
    return value


def _viewer(gh: Any) -> str:
    return str(_read(lambda: gh.get("/user")).get("login") or "")


def _words_may_leave(gh: Any, repo: str, *texts: str) -> None:
    """The owner's words for GitHub, checked at plan time, so the gate never offers to send
    what the egress gate would refuse: NORMAL for a public repository, HIGH for a private one."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

    ceiling = Sensitivity.HIGH if repo and gh.private(repo) else Sensitivity.NORMAL
    gate = EgressGate(Redactor())
    for text in texts:
        if not text:
            continue
        found = gate.classify(text)
        if exceeds(found.level, ceiling):
            kinds = ", ".join(sorted({f.kind.replace("_", " ") for f in found.findings})) or "it"
            where = "a private" if ceiling is Sensitivity.HIGH else "a public"
            raise PlanError(f"the words hold what never goes to {where} repository on GitHub "
                            f"({kinds}); take it out and ask again")  # fmt: skip


class NotSent(CapabilityError):
    """The egress gate refused the words before anything was sent: nothing was made."""

    remote_not_applied = True


def _excerpt(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= BODY_SHOWN else text[:BODY_SHOWN] + " ..."


def _item(gh: Any, repo: str, number: int) -> tuple[dict[str, Any], str]:
    """The issue or pull request #N, and which it is ("pull request" or "issue")."""
    found = _read(lambda: gh.get(f"/repos/{repo}/issues/{number}"))
    return found, "pull request" if "pull_request" in found else "issue"


_JOURNAL_WORDS = {"pr_create": "create", "issue_create": "create", "comment": "create",
                  "review": "create", "repo_create": "create", "fork": "create",
                  "release_create": "create", "gist_create": "create", "workflow_run": "create",
                  "rerun": "create", "pr_update": "update", "set_state": "update",
                  "labels": "update", "assign": "update", "star": "update", "merge": "update",
                  "cancel": "cancel", "branch_delete": "cancel"}  # fmt: skip


def _apply(plan: GhPlan, journal: Any, trace_id: str, *, after: Any = None) -> tuple[dict, Any]:
    """The one call, journalled; ``after(answer)`` names what vesper left (for undo)."""
    answer: dict[str, Any] = {}

    def change() -> dict[str, Any]:
        from vesper.safety.sensitivity import EgressBlockedError

        with _session() as gh:
            if gh.write_token is None:
                raise NotSent(github.WRITE_SETUP)
            try:
                got = gh.send(plan.method, plan.path, plan.body, repo=plan.repo,
                              shape=plan.shape)  # fmt: skip
            except (EgressBlockedError, PreconditionError) as error:
                # the egress gate and the host check refuse before any byte leaves
                raise NotSent(f"nothing was sent: {error}") from None
        answer.update(got if isinstance(got, dict) else {})
        left = after(answer) if after else {}
        return {"resource": left.get("resource") or plan.resource or plan.repo, **left}

    entry = journal.remote(
        trace_id, service="github", operation=_JOURNAL_WORDS[plan.operation],
        resource=plan.resource or plan.repo, summary=plan.changes[0].said[:200],
        prior_state={**plan.prior, "gh": plan.operation, "repo": plan.repo},
        call=change, reversible=plan.reversible,
    )  # fmt: skip
    return answer, entry


def _result(plan: GhPlan, done: str, entry: Any, **extra: Any) -> dict[str, Any]:
    from vesper.core import taskloop

    out = {"done": done, "repo": plan.repo,
           "changed": [{"operation": plan.operation, "number": plan.detail.get("number")}],
           "journal": {"id": entry.id, "status": entry.status, "reversible": entry.reversible},
           **extra}  # fmt: skip
    record = taskloop.model_record(plan.calls) if plan.calls else None
    if record is not None:
        out["_model"] = record
    return out


class _Action:
    def __call__(self, **params: Any) -> GhPlan:
        return self.plan(**params)

    def plan(self, **params: Any) -> GhPlan:
        raise NotImplementedError


_CANNOT = "it cannot be taken back: GitHub has shown it to everyone who can see the repository"


# ------------------------------------------------------------------ pull requests
class PrCreate(_Action):
    """``gh.pr_create``: from the branch the owner is on (pushed) into the default branch, or
    the base said. Title and description theirs when said, else drafted from the commits and
    the diff at plan time (a private repository's by the local model only)."""

    plans_with_models = True

    def plan(self, asked: str = "", repo: str = "", folder: str = "", title: str = "",
             body: str = "", draft: bool = False, base: str = "", models: Any = None,
             **_: object) -> GhPlan:  # fmt: skip
        from vesper.capabilities.actions import gitops
        from vesper.capabilities.tools.gitlocal import _redact
        from vesper.core import gitdraft, gitrun

        try:
            local = github.local_repo(folder)
        except PreconditionError as error:
            raise PlanError(str(error)) from None
        target = repo or _repo("", str(local))
        head = gitops.current_branch(local)
        if not head:
            raise PlanError("you are on a detached HEAD: switch to the branch to propose")
        with _session() as gh:
            _writer(gh)
            info = _read(lambda: gh.get(f"/repos/{target}"))
            into = base or str(info.get("default_branch") or "main")
            if head == into:
                raise PlanError(
                    f"you are on {into}, the branch a pull request goes into: commit "
                    'on a new branch first ("commit my changes" makes one)'
                )
            owner = target.split("/", 1)[0]
            open_ones = _read(lambda: gh.get(f"/repos/{target}/pulls", {
                "head": f"{owner}:{head}", "state": "open"}, shape=list))  # fmt: skip
            if open_ones:
                raise PlanError(
                    f"a pull request from {head} is already open: "
                    f"#{open_ones[0].get('number')} {open_ones[0].get('html_url')}"
                )
            local_head = gitops._head_of(local, head)
            try:
                theirs = gitrun.run(local, "rev-parse", "--verify", "--quiet",
                                    f"refs/remotes/origin/{head}").strip()  # fmt: skip
            except gitrun.GitError:
                theirs = ""
            if not theirs:
                raise PlanError(f"{head} is not on GitHub yet: say 'push my branch' first (or "
                                "'commit, push and open a pull request')")  # fmt: skip
            if theirs != local_head:
                raise PlanError(f"{head} has commits GitHub does not have: say 'push my branch' "
                                "first")  # fmt: skip
            compare = _read(
                lambda: gh.get(
                    f"/repos/{target}/compare/{quote(into, safe='')}...{quote(head, safe='')}"
                )
            )
            commits = [c for c in compare.get("commits") or [] if isinstance(c, dict)]
            if not commits:
                raise PlanError(f"{head} has no commits that {into} does not have")
            private = gh.private(target)
        subjects = [str((c.get("commit") or {}).get("message") or "").splitlines()[0]
                    for c in commits]  # fmt: skip
        files = [{"path": f.get("filename"), "added": f.get("additions", 0),
                  "removed": f.get("deletions", 0)} for f in compare.get("files") or []
                 if isinstance(f, dict)]  # fmt: skip
        patch = _redact("\n".join(str(f.get("patch") or "") for f in compare.get("files") or []
                                  if isinstance(f, dict)))  # fmt: skip
        calls: list[Any] = []
        drafted = "you"
        if not title:
            title, drafted_body, drafted = gitdraft.pr_text(head, subjects, files, patch,
                                                            models=models, private=private,
                                                            calls=calls)  # fmt: skip
            body = body or drafted_body
        with _session() as gh:
            _words_may_leave(gh, target, title, body)
        note = {"model": " (title and description drafted from the commits and the diff by a "
                         "model)", "commit": " (titled from its one commit)",
                "rule": " (titled from the branch name)"}.get(drafted, "")  # fmt: skip
        said = (f"open a {'draft ' if draft else ''}pull request on {target}, {head} into {into}: "
                f"\"{title}\"{note}; {len(commits)} commit(s)"
                + (f". Description: {_excerpt(body)}" if body else ""))  # fmt: skip
        change = GhChange("pr_create", said, effect="anyone who can see the repository sees it, "
                          "and its watchers are told", undo="vesper undo closes it")  # fmt: skip
        return GhPlan("pr_create", target, [change], "POST", f"/repos/{target}/pulls",
                      {"title": title, "head": head, "base": into, "body": body, "draft": draft},
                      detail={"head": head, "base": into}, reversible=True,
                      calls=calls)  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        answer, entry = _apply(plan, journal, trace_id, after=lambda a: {
            "resource": f"{plan.repo}#{a.get('number')}", "number": a.get("number"),
            "head_sha": (a.get("head") or {}).get("sha")})  # fmt: skip
        number = answer.get("number")
        done = (
            f"Opened pull request #{number} on {plan.repo}: {plan.body['title']}. "
            f"vesper undo closes it. Say 'is pr {number} ready to merge' to follow it."
        )
        return _result(plan, done, entry, number=number, link=str(answer.get("html_url") or ""))


class PrUpdate(_Action):
    """``gh.pr_update``: a new title, or ready for review / back to a draft."""

    def plan(self, asked: str = "", repo: str = "", folder: str = "", number: int = 0,
             title: str = "", ready: str = "", **_: object) -> GhPlan:  # fmt: skip
        number = _number(number, "pull request")
        target = _repo(repo, folder, number, "pr")
        with _session() as gh:
            _writer(gh)
            pr = _read(lambda: gh.get(f"/repos/{target}/pulls/{number}"))
        if pr.get("state") != "open":
            raise PlanError(
                f"pull request #{number} is {pr.get('state')}: only an open one changes"
            )
        if title:
            with _session() as gh:
                _words_may_leave(gh, target, title)
            said = f'rename pull request #{number} on {target} to "{title}"'
            return GhPlan("pr_update", target, [GhChange("pr_update", said,
                          undo="vesper undo puts the old title back")],  # fmt: skip
                          "PATCH", f"/repos/{target}/pulls/{number}", {"title": title},
                          resource=f"{target}#{number}", prior={"title": pr.get("title")},
                          detail={"number": number}, reversible=True)  # fmt: skip
        if ready not in ("ready", "draft"):
            raise PlanError("say what to change: a new title, 'mark it ready for review', or "
                            "'convert it to a draft'")  # fmt: skip
        is_draft = bool(pr.get("draft"))
        if (ready == "ready") != is_draft:
            raise PlanError(
                f"pull request #{number} is already "
                f"{'ready for review' if ready == 'ready' else 'a draft'}"
            )
        mutation = ("markPullRequestReadyForReview" if ready == "ready"
                    else "convertPullRequestToDraft")  # fmt: skip
        query = (f"mutation($id: ID!) {{ {mutation}(input: {{pullRequestId: $id}}) "
                 "{ pullRequest { number isDraft } } }")  # fmt: skip
        said = (f"mark pull request #{number} on {target} ready for review (its reviewers are "
                "told)" if ready == "ready" else
                f"turn pull request #{number} on {target} back into a draft")  # fmt: skip
        change = GhChange("pr_update", said, undo="vesper undo changes it back",
                          notifies=len(pr.get("requested_reviewers") or []) if ready == "ready"
                          else 0)  # fmt: skip
        return GhPlan("pr_update", target, [change], "POST", "/graphql",
                      {"query": query, "variables": {"id": pr.get("node_id")}},
                      resource=f"{target}#{number}", prior={"draft": is_draft,
                                                            "node_id": pr.get("node_id")},
                      detail={"number": number, "ready": ready},
                      reversible=ready == "draft")  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        _answer, entry = _apply(
            plan,
            journal,
            trace_id,
            after=lambda a: {
                "title": (plan.body or {}).get("title"),
                "draft": plan.detail.get("ready") == "draft",
            },
        )
        n = plan.detail["number"]
        now = "ready for review" if plan.detail.get("ready") == "ready" else "a draft again"
        done = (f"Pull request #{n} renamed." if "title" in (plan.body or {})
                else f"Pull request #{n} is {now}.")  # fmt: skip
        return _result(plan, done + (" vesper undo changes it back." if plan.reversible else ""),
                       entry)  # fmt: skip


_METHOD_SETTINGS = {"merge": "allow_merge_commit", "squash": "allow_squash_merge",
                    "rebase": "allow_rebase_merge"}  # fmt: skip


class PrMerge(_Action):
    """``gh.pr_merge``: only an open, ready pull request GitHub says can be merged; the head
    commit the plan read is sent, so a later push makes GitHub refuse."""

    def plan(
        self,
        asked: str = "",
        repo: str = "",
        folder: str = "",
        number: int = 0,
        method: str = "merge",
        delete_branch: bool = False,
        **_: object,
    ) -> GhPlan:
        from vesper.capabilities.tools import ghread

        number = _number(number, "pull request")
        target = _repo(repo, folder, number, "pr")
        with _session() as gh:
            _writer(gh)
            pr = _read(lambda: gh.get(f"/repos/{target}/pulls/{number}"))
            info = _read(lambda: gh.get(f"/repos/{target}"))
            sha = str((pr.get("head") or {}).get("sha") or "")
            checks = _read(lambda: ghread.checks_of(gh, target, sha)) if sha else {}
        if pr.get("merged"):
            raise PlanError(f"pull request #{number} is merged already")
        if pr.get("state") != "open":
            raise PlanError(f"pull request #{number} is closed: reopen it first")
        if pr.get("draft"):
            raise PlanError(f"pull request #{number} is a draft: say 'mark pr {number} as ready "
                            "for review' first")  # fmt: skip
        state = str(pr.get("mergeable_state") or "unknown")
        if state in ("dirty", "blocked", "behind"):
            raise PlanError(f"pull request #{number} cannot be merged now: "
                            f"{ghread._MERGEABLE[state]}")  # fmt: skip
        if state == "unknown" or pr.get("mergeable") is None:
            raise PlanError("GitHub is still working out whether it can be merged: ask again in "
                            "a moment")  # fmt: skip
        allowed = [m for m, key in _METHOD_SETTINGS.items() if info.get(key, True)]
        if method not in allowed:
            raise PlanError(f"{target} does not allow a {method} merge; it allows: "
                            f"{', '.join(allowed)}")  # fmt: skip
        title = " ".join(str(pr.get("title") or "").split())
        head = str((pr.get("head") or {}).get("ref") or "")
        base = str((pr.get("base") or {}).get("ref") or "")
        same_repo = ((pr.get("head") or {}).get("repo") or {}).get("full_name") == target
        words = {"merge": "merge", "squash": "squash and merge", "rebase": "rebase and merge"}
        said = (
            f'{words[method]} pull request #{number} on {target}, "{title}", {head} into '
            f"{base}. {ghread._checks_words(checks) if checks else ''}"
            + (f" Then delete the branch {head}." if delete_branch and same_repo else "")
        )
        caution = ("not every check passed: " + ", ".join(checks.get("failing", [])[:3])
                   if state == "unstable" else "")  # fmt: skip
        change = GhChange("merge", said.strip(), effect=f"{base} on GitHub gets the change",
                          irreversible="a merge cannot be unmerged; undoing it is a new revert "
                          "pull request", always_ask=caution)  # fmt: skip
        return GhPlan("merge", target, [change], "PUT", f"/repos/{target}/pulls/{number}/merge",
                      {"merge_method": method, "sha": sha}, resource=f"{target}#{number}",
                      detail={"number": number, "head": head, "base": base,
                              "delete": bool(delete_branch and same_repo)})  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        answer, entry = _apply(plan, journal, trace_id, after=lambda a: {"sha": a.get("sha")})
        if not answer.get("merged"):
            raise CapabilityError("GitHub did not say the pull request was merged")
        n = plan.detail["number"]
        done = (
            f"Merged pull request #{n} into {plan.detail['base']} ({str(answer.get('sha'))[:7]})."
        )
        if plan.detail.get("delete"):
            branch = plan.detail["head"]
            # the branch's commit is the head the merge was guarded with (plan.body's sha)
            delete = GhPlan("branch_delete", plan.repo, [GhChange(
                "branch_delete", f"delete the branch {branch} on {plan.repo}")], "DELETE",
                f"/repos/{plan.repo}/git/refs/heads/{quote(branch)}", None,
                resource=f"{plan.repo}:{branch}",
                prior={"branch": branch, "sha": (plan.body or {}).get("sha")},
                reversible=True)  # fmt: skip
            _apply(delete, journal, trace_id)
            done += f" Deleted the branch {branch} (vesper undo makes it again)."
        done += " A merge cannot be taken back."
        return _result(plan, done, entry, merged=True, sha=str(answer.get("sha") or ""))


class PrReview(_Action):
    """``gh.pr_review``: approve, request changes (with the owner's reason), or comment."""

    def plan(self, asked: str = "", repo: str = "", folder: str = "", number: int = 0,
             event: str = "APPROVE", body: str = "", **_: object) -> GhPlan:  # fmt: skip
        number = _number(number, "pull request")
        target = _repo(repo, folder, number, "pr")
        if event not in ("APPROVE", "REQUEST_CHANGES", "COMMENT"):
            raise PlanError(f"{event!r} is not a review")
        if event != "APPROVE" and not body:
            raise PlanError('say why: "request changes on pr 12: please add tests"')
        with _session() as gh:
            _writer(gh)
            pr = _read(lambda: gh.get(f"/repos/{target}/pulls/{number}"))
            me = _viewer(gh)
            _words_may_leave(gh, target, body)
        if (pr.get("user") or {}).get("login") == me and event != "COMMENT":
            raise PlanError("GitHub does not let anyone approve or request changes on their own "
                            "pull request")  # fmt: skip
        if pr.get("state") != "open":
            raise PlanError(f"pull request #{number} is {pr.get('state')}")
        verb = {"APPROVE": "approve", "REQUEST_CHANGES": "request changes on",
                "COMMENT": "review with a comment"}[event]  # fmt: skip
        said = f"{verb} pull request #{number} on {target} as {me}" + (
            f", saying: {_excerpt(body)}" if body else "")  # fmt: skip
        author = 1 if (pr.get("user") or {}).get("login") != me else 0
        change = GhChange("review", said, irreversible=_CANNOT, notifies=author)
        payload: dict[str, Any] = {"event": event, "commit_id": (pr.get("head") or {}).get("sha")}
        if body:
            payload["body"] = body
        return GhPlan("review", target, [change], "POST",
                      f"/repos/{target}/pulls/{number}/reviews", payload,
                      resource=f"{target}#{number}", detail={"number": number})  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        answer, entry = _apply(plan, journal, trace_id)
        done = (f"Reviewed pull request #{plan.detail['number']} ({answer.get('state')}). A "
                "review cannot be taken back.")  # fmt: skip
        return _result(plan, done, entry, link=str(answer.get("html_url") or ""))


# ------------------------------------------------------------------ issues and both
class IssueCreate(_Action):
    """``gh.issue_create``: an issue with the owner's own title (and body, labels)."""

    def plan(self, asked: str = "", repo: str = "", folder: str = "", title: str = "",
             body: str = "", labels: list[str] | None = None, **_: object) -> GhPlan:  # fmt: skip
        target = _repo(repo, folder)
        if not title:
            raise PlanError("say the issue's title: \"open an issue on owner/name: the parser "
                            "crashes on empty input\"")  # fmt: skip
        with _session() as gh:
            _writer(gh)
            _words_may_leave(gh, target, title, body)
        payload: dict[str, Any] = {"title": title}
        if body:
            payload["body"] = body
        if labels:
            payload["labels"] = list(labels)
        said = (f"open an issue on {target}: \"{title}\"" + (f" ({', '.join(labels)})"
                if labels else "") + (f". Body: {_excerpt(body)}" if body else ""))  # fmt: skip
        change = GhChange("issue_create", said, irreversible=_CANNOT + " (closing it later does "
                          "not unsay it)", notifies=1)  # fmt: skip
        return GhPlan("issue_create", target, [change], "POST", f"/repos/{target}/issues",
                      payload)  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        answer, entry = _apply(plan, journal, trace_id, after=lambda a: {
            "resource": f"{plan.repo}#{a.get('number')}"})  # fmt: skip
        done = f"Opened issue #{answer.get('number')} on {plan.repo}: {plan.body['title']}."
        return _result(plan, done, entry, number=answer.get("number"),
                       link=str(answer.get("html_url") or ""))  # fmt: skip


class Comment(_Action):
    """``gh.comment``: the owner's words, as written, on an issue or a pull request."""

    def plan(self, asked: str = "", repo: str = "", folder: str = "", number: int = 0,
             body: str = "", kind: str = "", **_: object) -> GhPlan:  # fmt: skip
        number = _number(number, "issue or pull request")
        target = _repo(repo, folder, number, "any")
        if not body:
            raise PlanError('say the comment: "comment on pr 12: looks good to me"')
        with _session() as gh:
            _writer(gh)
            item, what = _item(gh, target, number)
            _words_may_leave(gh, target, body)
        said = f'comment on {what} #{number} on {target} ("{item.get("title")}"): {body}'
        change = GhChange("comment", said, irreversible=_CANNOT + ", and its participants are "
                          "told", notifies=1)  # fmt: skip
        return GhPlan("comment", target, [change], "POST",
                      f"/repos/{target}/issues/{number}/comments", {"body": body},
                      resource=f"{target}#{number}", detail={"number": number})  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        answer, entry = _apply(plan, journal, trace_id)
        done = f"Commented on #{plan.detail['number']}. A comment cannot be taken back here."
        return _result(plan, done, entry, link=str(answer.get("html_url") or ""))


class SetState(_Action):
    """``gh.set_state``: close or reopen an issue or a pull request."""

    def plan(
        self,
        asked: str = "",
        repo: str = "",
        folder: str = "",
        number: int = 0,
        state: str = "closed",
        reason: str = "",
        kind: str = "",
        **_: object,
    ) -> GhPlan:
        number = _number(number, "issue or pull request")
        target = _repo(repo, folder, number, "any")
        if state not in ("closed", "open"):
            raise PlanError(f"{state!r} is not a state")
        with _session() as gh:
            _writer(gh)
            item, what = _item(gh, target, number)
        if item.get("state") == state:
            raise PlanError(f"{what} #{number} is {state} already")
        if what == "pull request" and (item.get("pull_request") or {}).get("merged_at"):
            raise PlanError(f"pull request #{number} is merged: it stays closed")
        payload: dict[str, Any] = {"state": state}
        if what == "issue" and state == "closed" and reason in ("completed", "not_planned"):
            payload["state_reason"] = reason
        path = (f"/repos/{target}/pulls/{number}" if what == "pull request"
                else f"/repos/{target}/issues/{number}")  # fmt: skip
        verb = "close" if state == "closed" else "reopen"
        said = f'{verb} {what} #{number} on {target} ("{item.get("title")}")' + (
            f" as {reason.replace('_', ' ')}" if "state_reason" in payload else ""
        )
        change = GhChange("set_state", said, undo=f"vesper undo "
                          f"{'reopens' if state == 'closed' else 'closes'} it")  # fmt: skip
        return GhPlan("set_state", target, [change], "PATCH", path, payload,
                      resource=f"{target}#{number}", prior={"state": item.get("state"),
                                                            "path": path},
                      detail={"number": number, "state": state}, reversible=True)  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        answer, entry = _apply(plan, journal, trace_id, after=lambda a: {
            "state": a.get("state"), "updated_at": a.get("updated_at")})  # fmt: skip
        done = (f"#{plan.detail['number']} is {answer.get('state') or plan.detail['state']} now. "
                "vesper undo changes it back.")  # fmt: skip
        return _result(plan, done, entry)


class Labels(_Action):
    """``gh.labels``: add labels to, or take them off, an issue or a pull request."""

    def plan(
        self,
        asked: str = "",
        repo: str = "",
        folder: str = "",
        number: int = 0,
        labels: list[str] | None = None,
        remove: bool = False,
        **_: object,
    ) -> GhPlan:
        number = _number(number, "issue or pull request")
        target = _repo(repo, folder, number, "any")
        wanted = [label for label in labels or [] if label]
        if not wanted:
            raise PlanError('say which labels: "label issue 7 as bug"')
        with _session() as gh:
            _writer(gh)
            item, what = _item(gh, target, number)
            known = {
                str(lb.get("name")).lower()
                for lb in _read(
                    lambda: gh.get(f"/repos/{target}/labels", {"per_page": 100}, shape=list)
                )
                if isinstance(lb, dict)
            }
        now = [str(lb.get("name")) for lb in item.get("labels") or [] if isinstance(lb, dict)]
        lowered = {n.lower() for n in now}
        if remove:
            missing = [label for label in wanted if label.lower() not in lowered]
            if missing:
                raise PlanError(f"{what} #{number} has no label {', '.join(missing)}")
            after = [n for n in now if n.lower() not in {w.lower() for w in wanted}]
        else:
            after = now + [label for label in wanted if label.lower() not in lowered]
            if after == now:
                raise PlanError(f"{what} #{number} has those labels already")
        new = [label for label in wanted if label.lower() not in known and not remove]
        said = (
            f"{'take' if remove else 'put'} the label{'s' if len(wanted) > 1 else ''} "
            f"{', '.join(wanted)} {'off' if remove else 'on'} {what} #{number} on {target}"
            + (f" ({', '.join(new)} new to the repository: GitHub makes it)" if new else "")
        )
        change = GhChange("labels", said, undo="vesper undo puts its labels back as they were")
        return GhPlan("labels", target, [change], "PUT", f"/repos/{target}/issues/{number}/labels",
                      {"labels": after}, resource=f"{target}#{number}", prior={"labels": now},
                      detail={"number": number}, reversible=True, shape=list)  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        _answer, entry = _apply(plan, journal, trace_id, after=lambda a: {
            "labels": (plan.body or {}).get("labels")})  # fmt: skip
        labels = ", ".join((plan.body or {}).get("labels") or []) or "none"
        return _result(plan, f"#{plan.detail['number']}'s labels: {labels}. vesper undo puts "
                       "them back.", entry)  # fmt: skip


class Assign(_Action):
    """``gh.assign``: assign people to an issue or pull request, or ask them for a review.
    GitHub tells each of them, so it always asks."""

    def plan(
        self,
        asked: str = "",
        repo: str = "",
        folder: str = "",
        number: int = 0,
        people: list[str] | None = None,
        role: str = "assignee",
        **_: object,
    ) -> GhPlan:
        number = _number(number, "issue or pull request")
        target = _repo(repo, folder, number, "any")
        if not people:
            raise PlanError('say who, by their GitHub name: "assign issue 7 to ada"')
        with _session() as gh:
            _writer(gh)
            item, what = _item(gh, target, number)
            me = _viewer(gh) if "@me" in people else ""
        names = [me if p == "@me" else p for p in people]
        if role == "reviewer":
            if what != "pull request":
                raise PlanError(f"#{number} is an issue: reviews are asked on pull requests")
            path, payload = (f"/repos/{target}/pulls/{number}/requested_reviewers",
                             {"reviewers": names})  # fmt: skip
            said = f"ask {', '.join(names)} to review pull request #{number} on {target}"
        else:
            path, payload = f"/repos/{target}/issues/{number}/assignees", {"assignees": names}
            said = f"assign {', '.join(names)} to {what} #{number} on {target}"
        told = len([n for n in names if n != me])
        change = GhChange("assign", said, irreversible="GitHub tells them at once", notifies=told)
        return GhPlan("assign", target, [change], "POST", path, payload,
                      resource=f"{target}#{number}", detail={"number": number})  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        _answer, entry = _apply(plan, journal, trace_id)
        return _result(plan, f"Done: {plan.changes[0].said}.", entry)


# ------------------------------------------------------------------ Actions
def _latest_run(gh: Any, repo: str, *, going: bool) -> dict[str, Any]:
    runs = github.latest_runs(gh, repo, count=10)
    if going:
        found = [r for r in runs if r.get("status") != "completed"]
        if not found:
            raise PlanError(f"no run is going on {repo} now")
        return found[0]
    if not runs:
        raise PlanError(f"{repo} has no GitHub Actions runs")
    return runs[0]


class CiRerun(_Action):
    """``gh.ci_rerun``: the latest run again (its failed jobs only, when it failed and the words
    say so). Spends the repository's Actions minutes; it can be cancelled, not taken back."""

    def plan(self, asked: str = "", repo: str = "", folder: str = "", failed_only: bool = False,
             **_: object) -> GhPlan:  # fmt: skip
        target = _repo(repo, folder)
        with _session() as gh:
            _writer(gh)
            run = _read(lambda: _latest_run(gh, target, going=False))
        if run.get("status") != "completed":
            raise PlanError(f"the latest run on {target} is still {github.run_state(run)}")
        failed = run.get("conclusion") in ("failure", "timed_out", "cancelled")
        only = failed_only or failed
        name = " ".join(str(run.get("name") or "the workflow").split())
        which = "its failed jobs" if only and failed else "all of it"
        said = f"run {name} on {target} again ({which}), on {run.get('head_branch')}"
        path = f"/repos/{target}/actions/runs/{run['id']}/" + (
            "rerun-failed-jobs" if only and failed else "rerun")  # fmt: skip
        change = GhChange("rerun", said, effect="it uses the repository's Actions minutes",
                          irreversible="a run started cannot be unstarted; 'cancel the running "
                          "ci' stops it")  # fmt: skip
        return GhPlan("rerun", target, [change], "POST", path, {}, resource=f"{target}:run",
                      detail={"run": run["id"]})  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        _answer, entry = _apply(plan, journal, trace_id)
        return _result(plan, "Started again. Say 'tell me when ci finishes' to hear how it ends.",
                       entry)  # fmt: skip


class CiCancel(_Action):
    """``gh.ci_cancel``: the run going now, stopped."""

    def plan(self, asked: str = "", repo: str = "", folder: str = "", **_: object) -> GhPlan:
        target = _repo(repo, folder)
        with _session() as gh:
            _writer(gh)
            run = _read(lambda: _latest_run(gh, target, going=True))
        name = " ".join(str(run.get("name") or "the workflow").split())
        said = f"cancel {name} on {target}, {github.run_state(run)} on {run.get('head_branch')}"
        change = GhChange("cancel", said, irreversible="a cancelled run is not resumed; 're-run "
                          "ci' starts it again")  # fmt: skip
        return GhPlan("cancel", target, [change], "POST",
                      f"/repos/{target}/actions/runs/{run['id']}/cancel", {},
                      resource=f"{target}:run", detail={"run": run["id"]})  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        _answer, entry = _apply(plan, journal, trace_id)
        return _result(plan, "Cancelled. Say 're-run ci' to start it again.", entry)


class WorkflowRun(_Action):
    """``gh.workflow_run``: start a workflow that says it may be started by hand
    (``workflow_dispatch``), on the default branch or the one named."""

    def plan(self, asked: str = "", repo: str = "", folder: str = "", workflow: str = "",
             ref: str = "", **_: object) -> GhPlan:  # fmt: skip
        target = _repo(repo, folder)
        if not workflow:
            raise PlanError('say which workflow: "run the deploy workflow on owner/name"')
        with _session() as gh:
            _writer(gh)
            flows = _read(lambda: gh.get(f"/repos/{target}/actions/workflows",
                                         {"per_page": 100})).get("workflows") or []  # fmt: skip
            low = workflow.lower()
            found = [f for f in flows if isinstance(f, dict) and (
                str(f.get("name") or "").lower() == low or Path(str(f.get("path") or "")).stem
                .lower() == low or str(f.get("name") or "").lower().startswith(low))]  # fmt: skip
            if len(found) != 1:
                names = ", ".join(str(f.get("name")) for f in (found or flows)[:8])
                raise PlanError(f"{'no' if not found else 'more than one'} workflow on {target} "
                                f"is called {workflow}: {names}")  # fmt: skip
            flow = found[0]
            branch = ref or str(_read(lambda: gh.get(f"/repos/{target}")).get("default_branch"))
            content = _read(lambda: gh.get(f"/repos/{target}/contents/{flow['path']}",
                                           {"ref": branch}))  # fmt: skip
        text = base64.b64decode(str(content.get("content") or "")).decode("utf-8", "replace")
        if "workflow_dispatch" not in text:
            raise PlanError(f"{flow.get('name')} cannot be started by hand: its file has no "
                            "workflow_dispatch trigger")  # fmt: skip
        said = f"start the workflow {flow.get('name')} on {target}, on {branch}"
        change = GhChange("workflow_run", said, effect="it runs with the repository's secrets and "
                          "minutes, as its file says", irreversible="a run started cannot be "
                          "unstarted ('cancel the running ci' stops it)")  # fmt: skip
        return GhPlan("workflow_run", target, [change], "POST",
                      f"/repos/{target}/actions/workflows/{flow['id']}/dispatches",
                      {"ref": branch}, resource=f"{target}:workflow",
                      detail={"workflow": flow.get("name"), "ref": branch})  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        _answer, entry = _apply(plan, journal, trace_id)
        return _result(plan, f"Started {plan.detail['workflow']} on {plan.detail['ref']}. Say "
                       "'tell me when ci finishes' to hear how it ends.", entry)  # fmt: skip


# ------------------------------------------------------------------ repositories
class RepoCreate(_Action):
    """``gh.repo_create``: a new GitHub repository (private unless said) for the local one in
    front, its ``origin`` set, and its current branch pushed (the one push to a default branch
    vesper makes: the repository has no default branch until then)."""

    def plan(self, asked: str = "", folder: str = "", name: str = "", private: bool = True,
             **_: object) -> GhPlan:  # fmt: skip
        from vesper.capabilities.actions import gitops
        from vesper.core import gitrun

        try:
            local = github.local_repo(folder)
        except PreconditionError as error:
            if folder or not name:
                raise PlanError(str(error)) from None
            # no repository in front (the page, the phone) and a name said: made on GitHub
            # alone, with a README so it has a default branch (2026-11-27 audit)
            return self._on_github_alone(name, private)
        try:
            gitrun.remote_url(local)
            raise PlanError(f"{local.name} has an origin already: it is on a server")
        except gitrun.GitError:
            pass
        branch = gitops.current_branch(local)
        if not branch or not gitops._head_of(local, branch):
            raise PlanError(f"{local.name} has no commit yet: say 'commit my changes' first")
        title = name or local.name
        import re

        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", title):
            raise PlanError(f"{title!r} is not a name GitHub allows: letters, digits, . _ -")
        with _session() as gh:
            _writer(gh)
            me = _viewer(gh)
            try:
                gh.get(f"/repos/{me}/{title}")
                raise PlanError(f"{me}/{title} exists already on GitHub")
            except PreconditionError:
                pass
        said = (f"make the {'private' if private else 'PUBLIC'} repository {me}/{title} on "
                f"GitHub, set it as {local.name}'s origin, and push {branch} to it")  # fmt: skip
        change = GhChange(
            "repo_create",
            said,
            effect="the code on "
            + branch
            + (
                " is visible to anyone"
                if not private
                else " is visible to you and those you invite"
            ),
            irreversible="vesper never deletes a repository; that is done on GitHub's own page",
        )
        return GhPlan("repo_create", f"{me}/{title}", [change], "POST", "/user/repos",
                      {"name": title, "private": bool(private), "auto_init": False},
                      detail={"folder": str(local), "branch": branch})  # fmt: skip

    def _on_github_alone(self, title: str, private: bool) -> GhPlan:
        import re

        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", title):
            raise PlanError(f"{title!r} is not a name GitHub allows: letters, digits, . _ -")
        with _session() as gh:
            _writer(gh)
            me = _viewer(gh)
            try:
                gh.get(f"/repos/{me}/{title}")
                raise PlanError(f"{me}/{title} exists already on GitHub")
            except PreconditionError:
                pass
        said = (f"make the {'private' if private else 'PUBLIC'} repository {me}/{title} on "
                "GitHub with a README; nothing is pushed (no repository on this machine is in "
                "front: to publish one, ask in its folder)")  # fmt: skip
        change = GhChange(
            "repo_create",
            said,
            effect="an empty repository, visible "
            + ("to anyone" if not private else "to you and those you invite"),
            irreversible="vesper never deletes a repository; that is done on GitHub's own page",
        )
        return GhPlan("repo_create", f"{me}/{title}", [change], "POST", "/user/repos",
                      {"name": title, "private": bool(private), "auto_init": True},
                      detail={})  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        from vesper.core import gitrun

        answer, entry = _apply(plan, journal, trace_id)
        if not plan.detail.get("folder"):
            done = (f"Made {plan.repo} on GitHub, with a README. It cannot be taken back by "
                    "vesper.")  # fmt: skip
            return _result(plan, done, entry, link=str(answer.get("html_url") or ""))
        local = Path(plan.detail["folder"])
        url = gitrun.github_url(plan.repo)
        gitrun.run(local, "remote", "add", "origin", url, write=True)
        with _session() as gh:
            token = gh.write_token
        gitrun.push(local, plan.detail["branch"], token=token)
        done = (f"Made {plan.repo} on GitHub and pushed {plan.detail['branch']} to it. It cannot "
                "be taken back by vesper.")  # fmt: skip
        return _result(plan, done, entry, link=str(answer.get("html_url") or ""))


class Fork(_Action):
    """``gh.fork``: a copy of the repository under the owner's account."""

    def plan(self, asked: str = "", repo: str = "", **_: object) -> GhPlan:
        if not repo:
            raise PlanError('say which repository: "fork pallets/flask"')
        with _session() as gh:
            _writer(gh)
            info = _read(lambda: gh.get(f"/repos/{repo}"))
            me = _viewer(gh)
        said = f"fork {repo} into your account as {me}/{info.get('name')}"
        change = GhChange(
            "fork",
            said,
            effect="a copy under your account",
            irreversible=("vesper never deletes a repository; that is done on GitHub's own page"),
        )
        return GhPlan("fork", repo, [change], "POST", f"/repos/{repo}/forks", {})

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        answer, entry = _apply(plan, journal, trace_id)
        done = f"Forked {plan.repo} as {answer.get('full_name')}. Say 'clone {answer.get('full_name')} into ...' to work on it."  # noqa: E501 - one sentence
        return _result(plan, done, entry, link=str(answer.get("html_url") or ""))


class Star(_Action):
    """``gh.star``: star or unstar a repository."""

    def plan(self, asked: str = "", repo: str = "", undo: bool = False, **_: object) -> GhPlan:
        if not repo:
            raise PlanError('say which repository: "star pallets/flask"')
        with _session() as gh:
            _writer(gh)
            _read(lambda: gh.get(f"/repos/{repo}"))
        verb = "unstar" if undo else "star"
        change = GhChange(
            "star", f"{verb} {repo}", undo=f"vesper undo {'stars' if undo else 'unstars'} it"
        )
        return GhPlan("star", repo, [change], "DELETE" if undo else "PUT",
                      f"/user/starred/{repo}", None, resource=repo,
                      prior={"starred": bool(undo)}, reversible=True)  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        _answer, entry = _apply(plan, journal, trace_id)
        done = f"{'Unstarred' if plan.method == 'DELETE' else 'Starred'} {plan.repo}."
        return _result(plan, done, entry)


class BranchDelete(_Action):
    """``gh.branch_delete``: a branch on GitHub, never the default one, never a protected one,
    never one an open pull request comes from. vesper undo makes it again at the same commit."""

    def plan(self, asked: str = "", repo: str = "", folder: str = "", branch: str = "",
             **_: object) -> GhPlan:  # fmt: skip
        target = _repo(repo, folder)
        if not branch:
            raise PlanError("say which branch")
        with _session() as gh:
            _writer(gh)
            info = _read(lambda: gh.get(f"/repos/{target}"))
            if branch == info.get("default_branch"):
                raise PlanError(f"{branch} is {target}'s default branch: vesper never deletes it")
            found = _read(lambda: gh.get(f"/repos/{target}/branches/{quote(branch, safe='')}"))
            if found.get("protected"):
                raise PlanError(f"{branch} is protected on GitHub: vesper never deletes it")
            owner = target.split("/", 1)[0]
            open_ones = _read(lambda: gh.get(f"/repos/{target}/pulls", {
                "head": f"{owner}:{branch}", "state": "open"}, shape=list))  # fmt: skip
        if open_ones:
            raise PlanError(f"pull request #{open_ones[0].get('number')} comes from {branch} and "
                            "is open: merge or close it first")  # fmt: skip
        sha = str((found.get("commit") or {}).get("sha") or "")
        change = GhChange(
            "branch_delete",
            f"delete the branch {branch} on {target} (at {sha[:7]})",
            undo="vesper undo makes it again at the same commit",
        )
        return GhPlan("branch_delete", target, [change], "DELETE",
                      f"/repos/{target}/git/refs/heads/{quote(branch)}", None,
                      resource=f"{target}:{branch}", prior={"branch": branch, "sha": sha},
                      reversible=True)  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        _answer, entry = _apply(plan, journal, trace_id)
        return _result(plan, f"Deleted {plan.prior['branch']} on {plan.repo}. vesper undo makes "
                       "it again.", entry)  # fmt: skip


class ReleaseCreate(_Action):
    """``gh.release_create``: a release with GitHub's own notes from the merged pull requests;
    a draft unless the words say publish."""

    def plan(self, asked: str = "", repo: str = "", folder: str = "", tag: str = "",
             title: str = "", draft: bool = True, prerelease: bool = False,
             **_: object) -> GhPlan:  # fmt: skip
        target = _repo(repo, folder)
        if not tag:
            raise PlanError('say the version: "create a release v1.2.0"')
        with _session() as gh:
            _writer(gh)
            try:
                gh.get(f"/repos/{target}/releases/tags/{quote(tag, safe='')}")
                raise PlanError(f"{target} has a release {tag} already")
            except PreconditionError:
                pass
            info = _read(lambda: gh.get(f"/repos/{target}"))
        branch = str(info.get("default_branch") or "main")
        kind = "pre-release" if prerelease else "release"
        said = (f"{'draft' if draft else 'publish'} the {kind} {tag} on {target} from {branch}"
                + (f", titled \"{title}\"" if title else "") + ", with notes GitHub writes from "
                "the merged pull requests")  # fmt: skip
        change = GhChange("release_create", said, effect=("a draft only you see until you publish "
                          "it" if draft else f"the tag {tag} and the release are public"),
                          irreversible="vesper never deletes a release or a tag")  # fmt: skip
        return GhPlan("release_create", target, [change], "POST", f"/repos/{target}/releases",
                      {"tag_name": tag, "name": title or tag, "target_commitish": branch,
                       "draft": bool(draft), "prerelease": bool(prerelease),
                       "generate_release_notes": True})  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        answer, entry = _apply(plan, journal, trace_id)
        state = "drafted" if plan.body and plan.body.get("draft") else "published"
        return _result(plan, f"Release {plan.body['tag_name']} {state} on {plan.repo}.", entry,
                       link=str(answer.get("html_url") or ""))  # fmt: skip


class GistCreate(_Action):
    """``gh.gist_create``: a file of the owner's as a gist (secret unless said). The file must
    hold no key (the redactor's patterns) and pass the egress gate at NORMAL: a secret gist is
    still readable by anyone with its address."""

    def plan(self, asked: str = "", file: str = "", public: bool = False, **_: object) -> GhPlan:
        from vesper.safety.redaction import Redactor
        from vesper.safety.sensitivity import EgressGate, Sensitivity, exceeds

        path = Path(file) if file else None
        if path is None or not path.is_absolute() or not path.is_file():
            raise PlanError("name the file, written out in full: \"make a gist of "
                            "D:\\code\\snippet.py\"")  # fmt: skip
        if path.stat().st_size > GIST_MAX_BYTES:
            raise PlanError("the file is over 1 MB: a gist is for a snippet")
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            raise PlanError(f"{path.name} is not a text file vesper can read") from None
        if Redactor().find(text):
            raise PlanError(f"{path.name} holds what looks like a key or a password: take it out "
                            "first")  # fmt: skip
        found = EgressGate(Redactor()).classify(text)
        if exceeds(found.level, Sensitivity.NORMAL):
            raise PlanError(f"{path.name} holds something personal or an identifier, which never "
                            "goes into a gist")  # fmt: skip
        with _session() as gh:
            _writer(gh)
        said = (f"share {path.name} ({len(text.splitlines())} lines) as a "
                f"{'public' if public else 'secret'} gist")  # fmt: skip
        change = GhChange("gist_create", said, effect=("anyone can find it" if public else
                          "anyone with its address can read it"),
                          irreversible="vesper never deletes a gist")  # fmt: skip
        return GhPlan("gist_create", "gist", [change], "POST", "/gists",
                      {"files": {path.name: {"content": text}}, "public": bool(public),
                       "description": path.name})  # fmt: skip

    def apply(self, plan: GhPlan, *, journal: Any, trace_id: str) -> dict[str, Any]:
        answer, entry = _apply(plan, journal, trace_id)
        return _result(plan, f"Shared as a gist: {answer.get('html_url')}", entry,
                       link=str(answer.get("html_url") or ""))  # fmt: skip


pr_create = PrCreate()
pr_update = PrUpdate()
pr_merge = PrMerge()
pr_review = PrReview()
issue_create = IssueCreate()
comment = Comment()
set_state = SetState()
labels = Labels()
assign = Assign()
ci_rerun = CiRerun()
ci_cancel = CiCancel()
workflow_run = WorkflowRun()
repo_create = RepoCreate()
fork = Fork()
star = Star()
branch_delete = BranchDelete()
release_create = ReleaseCreate()
gist_create = GistCreate()


# ------------------------------------------------------------------ vesper undo
class Reverser:
    """Takes back a change vesper made on GitHub, only while it is as vesper left it."""

    def _op(self, entry: Any) -> str:
        return str((entry.prior_state or {}).get("gh") or entry.operation)

    def describe(self, entry: Any) -> str:
        return {"pr_create": "close the pull request", "pr_update": "change it back",
                "set_state": "put its state back", "labels": "put its labels back",
                "star": "take the star back", "branch_delete": "make the branch again"}.get(
            self._op(entry), "take it back")  # fmt: skip

    def _number_path(self, entry: Any) -> tuple[str, str]:
        repo, _, number = str(entry.resource).partition("#")
        return repo, number

    def check(self, entry: Any) -> str:
        prior, after = entry.prior_state or {}, entry.after_state or {}
        op = self._op(entry)
        with _session() as gh:
            if op in ("pr_create", "pr_update", "set_state", "labels"):
                repo, number = self._number_path(entry)
                item = gh.get(f"/repos/{repo}/issues/{number}")
                if op == "pr_create" and item.get("state") != "open":
                    return "it is not open any more"
                if op == "set_state" and item.get("state") != after.get("state"):
                    return "its state changed since vesper changed it"
                if op == "labels":
                    now = sorted(str(lb.get("name")) for lb in item.get("labels") or [])
                    if now != sorted(after.get("labels") or []):
                        return "its labels changed since vesper changed them"
                if op == "pr_update" and "title" in after and item.get("title") != after["title"]:
                    return "its title changed since vesper changed it"
            if op == "branch_delete":
                try:
                    gh.get(f"/repos/{prior['repo']}/branches/{quote(prior['branch'], safe='')}")
                    return "a branch by that name is on GitHub again"
                except PreconditionError:
                    return ""
        return ""

    def reverse(self, entry: Any) -> dict[str, Any] | None:
        prior = entry.prior_state or {}
        op = self._op(entry)
        repo, number = self._number_path(entry)
        with _session() as gh:
            if op == "pr_create":
                gh.send("PATCH", f"/repos/{repo}/pulls/{number}", {"state": "closed"}, repo=repo)
            elif op == "set_state":
                gh.send("PATCH", prior["path"], {"state": prior["state"]}, repo=repo)
            elif op == "labels":
                gh.send("PUT", f"/repos/{repo}/issues/{number}/labels",
                        {"labels": prior.get("labels") or []}, repo=repo, shape=list)  # fmt: skip
            elif op == "pr_update" and "title" in prior:
                gh.send("PATCH", f"/repos/{repo}/pulls/{number}", {"title": prior["title"]},
                        repo=repo)  # fmt: skip
            elif op == "pr_update":
                mutation = ("convertPullRequestToDraft" if prior.get("draft")
                            else "markPullRequestReadyForReview")  # fmt: skip
                gh.send("POST", "/graphql", {"query": f"mutation($id: ID!) {{ {mutation}(input: "
                        "{pullRequestId: $id}) { clientMutationId } }",
                        "variables": {"id": prior.get("node_id")}}, repo=repo)  # fmt: skip
            elif op == "star":
                target = prior["repo"]
                gh.send("PUT" if prior.get("starred") else "DELETE", f"/user/starred/{target}",
                        None, repo=target)  # fmt: skip
            elif op == "branch_delete":
                gh.send("POST", f"/repos/{prior['repo']}/git/refs",
                        {"ref": f"refs/heads/{prior['branch']}", "sha": prior["sha"]},
                        repo=prior["repo"])  # fmt: skip
        return None


def reverser() -> Reverser:
    return Reverser()


# ------------------------------------------------------------------ what leaves
def write_egress(repo: str = "", folder: str = "", **_: object) -> list[tuple[str, str]]:
    which = repo or "the repository (from its folder's origin)"
    return [(f"the change asked for on {which}, with your write token", github.HOST)]


def words_egress(repo: str = "", folder: str = "", body: str = "", title: str = "",
                 **_: object) -> list[tuple[str, str]]:  # fmt: skip
    said = " and ".join(p for p in ((f'"{title}"' if title else ""), ("your words" if body else ""))
                        if p) or "the change asked for"  # fmt: skip
    which = repo or "the repository (from its folder's origin)"
    return [(f"{said}, posted on {which}, with your write token", github.HOST)]


def gist_egress(file: str = "", **_: object) -> list[tuple[str, str]]:
    return [(f"the whole of {Path(file).name if file else 'the file'}", "api.github.com")]
