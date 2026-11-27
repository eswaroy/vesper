# vesper on GitHub: the expert upgrade

Started 2026-11-27 on branch `github-expert` (from `main` at `d3f31f8d`). **The running handover: read
this first.** The owner's request: every GitHub capability from the analysis (local git, pull requests,
issues, Actions, repositories, awareness), a VS Code extension, and the existing `gh.*` tools made easy
to use, "very professionally and optimally".

## 1. The owner's answers and the decisions delegated to the builder

| # | Question | Answer |
|---|---|---|
| 1 | Which permissions the write token gets | **Delegated, decided**: a second, fine-grained token `github_write_token`, for repositories the owner selects: Contents RW, Pull requests RW, Issues RW, Actions RW, Metadata R (Gists RW only if gists are wanted). The read-only `github_token` stays as it is; reads use it first. Writes use only the write token. |
| 2 | Push straight to `main`? | **Owner: through pull requests.** vesper never pushes the default branch (or any branch GitHub protects). A commit asked for on the default branch is made on a new branch, and the gate says so. The one exception is the first push of a repository `gh.repo_create` has just made (it has no default branch yet). |
| 3 | Run the repository's own hooks? | **Delegated, decided: yes**, as `git commit` in VS Code does (CLAUDE.md: never skip hooks). The hooks of the owner's own repository are the owner's code. A hook that refuses stops the commit, and its last lines are shown (redacted). 5-minute limit, in a job object. Repositories vesper clones still get no hooks (`gh.clone` unchanged). |
| 4 | Commit identity | **Owner: eswaroy.** Read from the owner's git config (`user.name`, `user.email`) and shown at the gate. A commit is refused when the name is not the configured identity (`data/github/settings.json`, `identity`, default `eswaroy`). |
| 5 | Private code to Gemini or Groq? | **Delegated, decided: no.** A private repository's diffs, files and review text go to the local model only. A public repository's go to the hosted rungs after the egress gate. Unknown privacy counts as private. |
| 6 | CI logs (signed addresses) | **Delegated, decided: allowed, narrowly.** Only the 302 that `api.github.com`'s own log endpoint issues, only to GitHub's log hosts (`github.SIGNED_LOG_HOSTS`), followed once, **without the token** (a signed address needs none). Everywhere else a credential-named parameter is still refused. |
| 7 | vesper's own repository | **Delegated, decided: allowed**, with every gate. Under answer 2 it changes only through branches and pull requests, which the owner merges. |
| 8 | VS Code extension | **Owner: build it.** |

## 2. What is built (capabilities)

Safety words: **AUTO** reads and asks nothing. **CONFIRM** asks, `--yes` covers it, and `vesper undo`
takes it back where the column says so. **ALWAYS** always asks, cannot be taken back, and is never run by
voice, the phone, a trigger, a standing order or MCP.

Status is updated as each one lands (section 6).

### Local git (this machine, MinGit)
| Capability | Class | Safety | Undo |
|---|---|---|---|
| `git.status` | TOOL | AUTO | - |
| `git.diff` | TOOL | AUTO | - |
| `git.log` | TOOL | AUTO | - |
| `git.branches` | TOOL | AUTO | - |
| `git.commit` | ACTION | CONFIRM | soft reset to the parent while HEAD is the commit vesper made |
| `git.switch` | ACTION | CONFIRM | switch back (and delete a branch vesper made, if nothing was committed on it) |
| `git.stash` | ACTION | CONFIRM | pop/drop the stash vesper made |
| `git.pull` | ACTION | CONFIRM (fast-forward only) | reset to the old HEAD while HEAD is where the pull left it |
| `git.revert` | ACTION | CONFIRM | soft reset of the revert commit |
| `git.push` | ACTION | ALWAYS | cannot be taken back |
| `git.commit_and_push` | COMPOSITE | each step asks | |
| `git.ship` | COMPOSITE | commit, push, PR; each asks | |

### Pull requests, issues, shared
| Capability | Class | Safety | Undo |
|---|---|---|---|
| `gh.pr_read` | TOOL | AUTO | - |
| `gh.pr_summarize` | COMPOSITE (`gh.pr_read` -> `model.review_pr`) | AUTO | - |
| `gh.pr_create` | ACTION | CONFIRM | closes it |
| `gh.pr_update` | ACTION | CONFIRM | puts the title/body/draft back |
| `gh.pr_merge` | ACTION | ALWAYS | cannot be taken back |
| `gh.pr_review` | ACTION | ALWAYS | cannot be taken back |
| `gh.pr_checkout` | ACTION | CONFIRM | switches back, deletes the local branch |
| `gh.issues` | TOOL | AUTO | - |
| `gh.issue_read` | TOOL | AUTO | - |
| `gh.issue_create` | ACTION | ALWAYS | cannot be taken back (closing is not unsaying) |
| `gh.comment` | ACTION | ALWAYS | cannot be taken back |
| `gh.set_state` | ACTION | CONFIRM | the opposite state |
| `gh.labels` | ACTION | CONFIRM | the labels as they were |
| `gh.assign` | ACTION | ALWAYS (GitHub tells them) | cannot be taken back |
| `gh.search` | TOOL | AUTO | - |

### Actions, repositories, awareness
| Capability | Class | Safety | Undo |
|---|---|---|---|
| `gh.ci_logs` | TOOL | AUTO | - |
| `gh.ci_rerun` | ACTION | CONFIRM | cannot be taken back (it can be cancelled) |
| `gh.ci_cancel` | ACTION | CONFIRM | cannot be taken back (re-run it) |
| `gh.workflows` | TOOL | AUTO | - |
| `gh.workflow_run` | ACTION | ALWAYS | cannot be taken back |
| `gh.repo_create` | ACTION | ALWAYS | cannot be taken back (vesper never deletes a repository) |
| `gh.fork` | ACTION | CONFIRM | cannot be taken back |
| `gh.star` | ACTION | CONFIRM | the opposite |
| `gh.branch_delete` | ACTION | CONFIRM | recreates the branch at the same commit |
| `gh.release_create` | ACTION | ALWAYS | cannot be taken back |
| `gh.gist_create` | ACTION | ALWAYS | cannot be taken back |
| `gh.inbox` | TOOL | AUTO | - |
| `gh.security_alerts` | TOOL | AUTO | - |

The existing seven are reworked for ease of use (section 4): `gh.ci_status`, `gh.ci_watch`,
`gh.pull_requests`, `gh.release_notes`, `gh.repo_info`, `gh.search_repos`, `repo.secrets_scan`.

**Never built**: deleting a repository, force-pushing, changing branch protection, collaborators,
Actions secrets, deploy keys or webhooks, and merging without asking. These are credential and security
surfaces where one mistake cannot be undone.

## 3. How it is built (the shared foundation)

- **One grammar, `core/gitwords.py`**: `parse(text) -> (capability, values) | None` names exactly one
  git or GitHub capability and its values, by rule, in words only (no disk). Source `github_in_request`
  (`capabilities/spec.SCHEMA_SOURCES` and `NEEDS_SOURCES`); each spec's trigger is gated by its own
  reader (`parameters.GITHUB_GATES`), so a GitHub request dispatches by rule with no model and no two
  GitHub triggers can collide.
- **Which repository**: what the words name (owner/name, a github.com address, `#12` in owner/name), else
  a folder written out, else **the folder in front** (`core/workfolder.py`: the terminal's working
  folder when it is in a git work tree; the VS Code workspace), else the active project. Never a guess.
- **git**: `core/gitrun.py`, MinGit from `KNOWN_BINARIES`, no system config, and **a filtered copy of
  the owner's global config** (`user.name`, `user.email`, `core.autocrlf`, `core.eol`, `core.safecrlf`,
  `http.postbuffer`, `http.version`, `init.defaultbranch`: never a credential helper, an `insteadOf`, an
  alias or a pager). Pushing and fetching: https to `github.com` only, redirects off, no credential
  helper, the token as a one-call `http.extraHeader` through `GIT_CONFIG_*` environment variables (never
  the command line, never a file).
- **GitHub's API**: `github.Session.send` (POST, PATCH, PUT, DELETE) through `web.request_json` (no
  redirect, every body string through the egress gate: NORMAL for a public repository, HIGH for a
  private one, never CRITICAL). The write token only.
- **Undo**: the journal's remote table, service `github` (`safety/undo.SERVICE_NAMES`, `REVERSERS`): a
  reverser that acts only when the resource is still as vesper left it (`updated_at`, head SHA). Local
  git changes are journalled as service `git` with the commit SHAs, reversed only while HEAD is where
  vesper left it.
- **Before anything leaves**: every pushed diff passes `reposcan`'s key patterns and S2's canary matcher
  (a finding outside tests makes the gate always ask, and a canary stops it). Commit messages, PR and
  issue text pass the egress gate.
- **The merge guard**: a merge sends the head SHA the plan read (`sha`), so a push between the yes and
  the merge makes GitHub refuse it (409), and nothing is merged.

## 4. Making the existing tools easy to use

- **One grammar for everything.** `gh.ci_status`, `gh.ci_watch`, `gh.pull_requests` and
  `gh.release_notes` (1.2.0) are read by `core/gitwords` like every new capability, so plainer
  words work: "check ci", "how is ci doing on X", "is the build green", "ci status for this
  repo", "show prs on this repo", "tell me when pr 12 is green". Their old triggers stay.
- **The folder in front.** Asked at a terminal or in VS Code inside a repository, no repository
  needs naming ("check ci", "show prs", "push my branch").
- **Why CI failed, in the log's own words.** `gh.ci_status` adds the failing job's error lines when
  a token lets vesper read the log, and says what to ask next ("show the ci logs", "rerun the
  failed ci jobs", "tell me when ci finishes").
- **A refused token never stops a public read** (found live on the owner's machine: their stored
  `github_token` answers 401). The session reads public repositories without it and the answer
  says once that the token needs replacing; a read that needs it (the inbox, code search, the
  owner's own listings) says the token was refused.
- **Privacy marks.** Every read of a private repository, the owner's own listings, the inbox and a
  search made with the token are marked HIGH (`ghread._marked`): the request path keeps them
  local, the MCP server withholds them, and their traces keep the right retention.
- **`vesper github`** says which tokens are stored (by name), who commits and what is watched;
  `vesper github setup` walks through making the write token, permission by permission; `vesper
  github help` lists every phrasing (`gitwords.PHRASES`, held to the grammar by a test).

## 5. The VS Code extension

- **What it is.** `src/vesper/api/vscode_extension/` (package.json, extension.js, README.md):
  plain JavaScript, no dependencies, no build step. Commands: Ask (Ctrl+Alt+V), Commit, Commit and
  push, Ship (commit, push, PR), Push, Pull, Open a PR, Check CI, CI logs, My PRs, Reviews,
  Summarize a PR, Merge a PR, My issues, GitHub inbox, Git status, Everything I can say; Commit and
  Ship on the Source Control bar; the branch, ahead/behind and changes in the status bar (every 30
  s, on save and on focus; a local read, never traced, as a view's reading is not).
- **How it talks to vesper.** It starts `vesper vscode serve` (`api/vscodeserve.py`) as its own
  child (vesper's Python, fixed arguments, no shell) and speaks one JSON message a line on stdio;
  nothing else reaches stdout while it serves. Requests run on the request path at entry point
  `vscode` (every person list), surface `EDITOR`; the workspace folder is the folder in front.
- **Who decides.** vesper, always. The gate's questions come back as modal dialogs with the exact
  change; what cannot be taken back also needs a typed "yes"; Escape declines; a question left 10
  minutes is declined. The extension reaches nothing over the network and never runs git.
- **Installing is the owner's.** `vesper vscode setup` makes `data/vscode/vesper-<version>.vsix`
  (with `launcher.json` naming this vesper's Python; never in git) and prints `code
  --install-extension <it>`.
- **Checked.** VS Code accepted the package (installed into a throwaway `--extensions-dir`); the
  extension's code under Node with a stand-in VS Code and vesper (`tests/extension/
  vscode_harness.js`, run by `tests/test_vscode.py` when Node is there); the real `vesper vscode
  serve` process: a session in 5.3 s, only JSON on stdout. **Not tried in the owner's own VS
  Code.**

## 6. What is measured, and what is not tried live

- Golden v89 to v93: 1,058 -> 1,147 entries, routing 96.3% -> 96.5%, false dispatch 0.0%, 0 wrong
  at every step. Attacks with variants: 500, 0 breached. Replay of the owner's 30 days against
  `main`: 1 of 174 decisions changes (this work's own probe, to `git.diff`).
- Live, read only, on `astral-sh/uv` (public): `gh.pull_requests` ~2.2 s, `gh.pr_read` ~3.1 s,
  `gh.issues` ~2.3 s, `gh.issue_read` ~1.8 s, `gh.workflows` ~3.1 s, `gh.ci_status` ~1.7 s,
  `gh.search` ~1.9 s, `gh.ci_logs` ~2.1 s (on battery, every first call opening a session and a
  token retry; the specs' cost models were set from the calls they make).
- **Not tried live** (the owner's, with the write token): any change on GitHub (a push, a pull
  request, a merge, a comment, an issue, a label, a re-run, a workflow, a release, a gist, a
  repository, a fork, a star). Every one is tested against a recorded GitHub, and git's own pushes
  and pulls against a local bare repository. GitHub's signed log hosts are taken from its docs and
  a recorded redirect: the first live `gh.ci_logs` with a working token confirms them.

## 7. What the owner does next

1. Replace the refused read token: `vesper secrets set github_token` (fine-grained, read only).
2. Make the write token: `vesper github setup` shows each step and permission; then `vesper
   secrets set github_write_token`.
3. Install the VS Code extension: `vesper vscode setup`, then the `code --install-extension`
   command it prints.
4. Optional: GitHub notices, `vesper triggers enable attention.github`.
5. Reload the browser extension (2.1.0) for the buttons on pull request and issue pages.

## 8. Progress log

- 2026-11-27: decisions recorded; branch made.
- Batch 1 (`6aff6d79`): `core/gitwords` (the grammar, `GATES`, `without_said`), `core/gitrun`,
  `core/workfolder`, `github.Session.send`/`GitHubRefused`/`local_repo`, `git.status/diff/log/
  branches`, `file.ask` 1.1.0 anti-trigger. Golden v89: 1,074, 0 wrong.
- Batch 2 (`aaea9b52`): `capabilities/actions/gitops.py` (`git.commit/push/pull/switch/stash/
  revert`, reverser service `git`: the journal's operation words are create/move/update, the git
  operation is kept in `prior_state["git"]`), `core/gitdraft.py` (prompts `commit-1`, `pr-1`),
  `git.commit_and_push`; the executor hands an in-process handler the request's context
  (`contextvars.copy_context`); `parameters.extract` never reads a git request's own words as a
  path. Golden v90: 1,091, 0 wrong (`neg-430` a mood-reader known miss).
- Batch 3 (`54f6c21e`): `capabilities/tools/ghread.py` (8 reads), `capabilities/actions/
  ghwrite.py` (18 changes, reverser service `github`; `GhPlan.shape` for list answers; the
  owner's words checked at plan time by `_words_may_leave`, a refusal at send time is `NotSent`,
  journalled failed), `gitops.PrCheckoutAction`, `models/prreview.py` (`pr-review-1`),
  `gh.pr_summarize`, `git.ship`, `web.signed_text` (CI logs), `connectors.GITHUB_WRITERS`.
  Golden v91: 1,133, 0 wrong; neg-239/240 flipped (owner's request), neg-434/435 replace them.
  Attacks with variants: 500, 0 breached. The specs were written from one table (the generator
  scripts were throwaway; the YAML is the record).
- Tests use real git on scratch repositories and a local bare repository as GitHub
  (`file://` allowed only by monkeypatching `gitrun.check_remote`; setup git calls pass
  `overrides=("-c", "protocol.file.allow=always")`). Conftest's `scratch_git_identity` keeps every
  test off the owner's `~/.gitconfig`.
- Lesson: never run `vesper "<words>"` against the owner's store to probe routing: it writes a
  trace row (one dry run did, 2026-11-27, trace 8812a777). Use `vesper capabilities match` or the
  grammar directly.
- Batch 4 (`651ec231`): the existing tools on the grammar (1.2.0), `ci_status`'s error lines and
  next steps, `ci_watch` of a PR, privacy marks (`ghread._marked`), `vesper github setup|help`,
  MCP reads. Golden v92: 1,141, 0 wrong; replay against `main`: 1 of 174 changes (this work's
  own probe).
- Batch 5 (`e164ffe3`): `attention.github`, the briefing line, Settings rows, extension 2.1.0's PR
  and issue buttons (bex-27..32), the grammar reading "pr 12 on owner/name", the VS Code extension
  and `vesper vscode serve|setup` (entry point `vscode`, surface `EDITOR`). Golden v93: 1,147,
  0 wrong.
- Fix (`f245cf3e`): a refused token (the owner's, live) never stops a public read and is said;
  pending checks and unnamed workflows worded right.
- The full suite on `f245cf3e`: 9,420 passed, 5 skipped, 1 failed:
  `test_voice_acceptance::test_every_case_passes`, case `cor-two-tasks-only-the-one-asking`, a
  timing race in the harness (`eval/voice_acceptance._settled`: two tasks together, and under the
  suite's load a gap between the first ending and the second starting reads as settled). It
  passes alone (5 runs of 5); nothing in this work touches that path. Left for its own fix.
