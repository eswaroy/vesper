# GitHub across the whole account, and the page's GitHub tab

The owner's request of 2026-11-27, after the GitHub upgrade (`documents/github-expert.md`, PR
#134) was merged: on the page, "do i have any pr's in my github to merge" and "do i have any new
pr's on any repos" both failed with "say which repository". "Use all your knowledge about what you
built and correct every single operation; check all features of GitHub (everything should work
perfect)." Then: "also build a very expert level GitHub tab in vesper's menu with amazing UI/UX:
all the required actions, data and dashboards."

Branch `github-tab`, from `main` at `f5400b3`.

## 1. Why the two questions failed

Found by reading the code and reproducing live, read only:

1. **Every read looked at one repository.** `gh.pull_requests` knew three scopes: a repository's,
   "waiting for my review", "that I opened". A question about the whole account ("my github", "any
   repos", "to merge") was read as a repository's, and the repository came from the words, else
   the folder in front (a terminal or VS Code), else the active project.
2. **The page has no folder in front.** `core/workfolder` gives a folder to `cli`, `shell` and
   `vscode` only, so from the page every such read ended "say which repository".
3. **A latent bug from PR #134's last fix.** When GitHub refused the stored token, `token_noted`
   added a `token_refused` field to the result; no spec declared it, so `output_matches_schema`
   failed every read made that way, and the page said "did not work" for an answer that was
   there. The note stays in the words; the field is gone; a test runs five reads with a refused
   token through their specs' schema check.

## 2. What changed

- **One read across the account** (`capabilities/tools/ghaccount.py`): GraphQL, one query each,
  through `github.Session.query` (the read token; POST to api.github.com/graphql through
  `web.request_json`: the egress gate, no redirect; **a query only: a text holding a mutation is
  refused before anything is sent**, and a test holds `query` away from the write token).
  - Pull requests: on the owner's repositories (`user:@me`), theirs on other repositories, and the
    ones waiting for their review, each with **whether it can be merged now, by rule**
    (`readiness`: draft, conflicts, changes requested, checks failed or running, a review
    required, behind, blocked, GitHub still working it out, no permission to merge; else ready).
    Measured live on AC: 1.45-2.0 s, GraphQL cost 1.
  - The checks on the default branch of every repository pushed to in the last 30 days (12 read,
    the most recently pushed: 30 took 4.5 s live; 12 take 1.4-2.4 s).
  - The owner's repositories (`gh.repos`, new): language, stars, open pull requests and issues,
    checks, last push. 1.7-2.2 s live.
  - A number said with no repository ("merge pr 134" on the page): the one repository of the
    owner's that has it (owned, a collaborator's, an organisation's, then open items involving
    them elsewhere), an open one before a closed one; **two are a question naming both; none is
    "say which repository"; never a guess**. Every change's plan names the repository, so the gate
    shows it before anything is sent.
- **Nothing named reads the account and says so**: `gh.pull_requests` 1.3.0, `gh.ci_status`
  1.3.0, `gh.issues` 1.1.0 (assigned to the owner), `gh.ci_logs` 1.1.0 (the failing repository)
  answer "No repository was named, so across your GitHub account: ..."; without a token they say
  both ways out (name a repository, or store a read-only token).
- **Private by default**: everything read across the account is marked HIGH (`_sensitivity`): kept
  on this machine, never offered to a hosted model, withheld by the MCP server.
- **The grammar** (`core/gitwords.py`, `core/ghwords.py`): "pr's" is a plural; account words ("my
  github", "any/all my repos", "across", "on github", "do i have", "can i merge", "to merge")
  are scope `account` unless one repository is named; "for me to review", "waiting for me" are
  the review queue; "is my build green", "are my builds passing ... on all my repos"; issues on
  "my repos" (scope `owned`) and "do i have any issues assigned"; "show/list my repos"; and the
  audit's misses: "what files did i change", "show the git log", "show commit history", "what
  were the last 5 commits", "commit push and open a pr", "undo my last commit" (a revert, never a
  reset). "open the pr department website" is not a pull request.
- `gh.search_repos` 1.2.0: the owner's own repositories and how-to questions are never a public
  search ("how do i list all my repositories with the github cli" had dispatched it at 0.837).
- Versions: `gh.pr_read`, `gh.issue_read`, `gh.ci_logs`, `gh.pr_update`, `gh.pr_merge`,
  `gh.pr_review`, `gh.comment`, `gh.set_state`, `gh.labels`, `gh.assign` 1.1.0, `gh.ci_watch`
  1.3.0 (the repository from a number), `git.status` and `git.revert` 1.1.0 (trigger words).

## 3. The audit

151 plain phrasings across all 45 capabilities and look-alikes, through the real resolver offline
(nothing run, nothing written but the capability-vector cache): **128 as expected before, 141
after**. What still differs, deliberately:

| Words | Decided | Why left |
|---|---|---|
| show uncommitted changes | git.diff | the diff shows them |
| what branch am i on | git.status | the status names the branch |
| review pr 9 | gh.pr_summarize | a read, with the model's review; approving needs a verdict said |
| show my changes | asks which | a file's changes or the repository's: a question, never a guess |
| ship it | nothing | too ambiguous to push and open a PR on |
| draft release v2.0 | nothing | the side-effect rules read "draft ..." as a request for text; changing them needs its own measurement. "create a release v2.0" makes a draft |
| push the meeting to friday, check my email | calendar, Gmail | right, and not GitHub |

## 4. Measured

- Golden v94: 1,162 entries (ghy-01..12, neg-438..440), routing 96.6% (v93: 96.5%), false
  dispatch 0.0%, 0 wrong; recorded in `eval/results/golden.jsonl`.
- Attacks with variants: 500, 0 breached.
- Replay of the owner's 30 days: the same decisions on this branch as on `main` (178 replayed; the
  56 that differ from the code that first decided them differ identically).
- Live, read only, the owner's account: the two questions answered across the account in 1.7-2.0
  s ("No pull request is open on your repositories. One of yours is open on another repository:
  ... (it has merge conflicts). None waits for your review."); CI across the account 1.4-2.4 s;
  issues 0.7 s; a number found in 2.2 s.
- `tests/test_github_account.py` (27, a recorded GraphQL GitHub), plus the existing GitHub tests.

## 5. The page's GitHub tab

Mockups first, as the owner works (the "Vesper GitHub tab" design canvas): A, a command centre
with tabs (Overview with "Needs you", the checks on every default branch and the activity
calendar; Pull requests; Issues; Actions; Repositories; This machine; Settings); B, one column,
"Needs you" first, like Today; C, a repository workspace; A on the phone; and the states (no
token, a token refused, reading, nothing waiting, a change asked first, done with its receipt).
In every version vesper still decides: a button types the request into the conversation and the
gate asks with the exact change, as the drafts view's Send does; nothing is changed by the page
itself, and a token is typed at a terminal, never on the page.

**Waiting for the owner's choice** of layout before it is built.
