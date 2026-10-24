# The skill and tool stack

*Branch `feat/skill-stack`, from `origin/main` at `cee2215`, 2026-10-20 (checked against the system
clock). The owner's mission "Evaluate, install, and deeply integrate a skill & tool stack into this
assistant", Phases 0-5. The registry is `.claude/stack.yaml`; this file says what is in it and why.*

## 1. What this is, and what it is not

The mission assumed the assistant calls Claude and Codex. Read in the code first (Phase 0), it does
not:

- vesper's models are Gemini and Groq (their OpenAI-compatible APIs, `core/providers.py`) and the
  local Qwen3.5-2B; no Anthropic or OpenAI API anywhere;
- Claude appears only in `code.delegate`, which runs the owner's Claude Code headless and isolated
  on purpose (`--setting-sources user`, `--disable-slash-commands`, `--strict-mcp-config`, file
  tools only, a copy outside the repository): no skill, setting or MCP server of this repository
  reaches it, and that stays so (the owner's answer, 2026-10-20);
- Codex is not installed; the word "codex" in a request names Claude Code (`core/agentwords.py`).

So the stack is for **working on this repository**: Claude Code now, Codex when the owner adopts
it. vesper's own runtime registry stays its capability specs (one contract for everything
executable; a second registry would drift from it). One runtime requirement came with the owner's
answers and is pinned (section 5): with several model providers later (Claude, OpenAI), every
model shares the same memory.

## 2. Decisions (Phase 1, with the owner's answers of 2026-10-20)

Score = gain x3 + fit x2 - overlap - context - risk (each 0-5).

| Candidate | Verdict | Score | What, exactly | Why |
|---|---|---|---|---|
| obra/superpowers | **Accepted in part; the working-method driver** | 14 | `systematic-debugging`, `test-driven-development`, `verification-before-completion` | Markdown only, MIT, fills real gaps. Its planning, review, worktree and subagent skills overlap vesper's own process and the built-in `/code-review` |
| garrytan/gstack | Rejected | 1 | | Bun, unsigned binaries (Smart App Control), a Chromium download, `~/.gstack` state and a default-on Stop hook, update checks and Codex/OpenAI sends on by default; its `/codex` needs Codex |
| anthropics/skills | **Accepted in part** | 10 | `frontend-design` | `skill-creator` and the document skills were already synced here (the plugin would collide); `mcp-builder` assumes the MCP SDKs vesper does not use; `webapp-testing` would be a second browser path |
| Orchestra AI-Research-SKILLs | **Accepted in part** | 13 | 20 skills: fine-tuning (`unsloth`, `peft-fine-tuning`, `fine-tuning-with-trl`, `grpo-rl-training`), `evaluating-llms-harness`, papers (`ml-paper-writing`, `academic-plotting`), ideation (2), emerging techniques (6), interpretability (4), `autoresearch` | The owner's research direction; chosen for a Kaggle T4, never whole categories. The owner added emerging techniques, interpretability and autoresearch |
| huggingface/skills | **Accepted in part** | 7 | `huggingface-datasets` | The Dataset Viewer is new; `hf-cli` would bypass vesper's pinned, safetensors-only downloads; the trainer needs HF Jobs (no Pro account: the owner) |
| karpathy/autoresearch | Reference | 10 | Pinned in `stack.yaml` | Needs an H100-class GPU; this laptop has a 2 GB MX450. The `autoresearch` skill describes the loop; a loop on Kaggle T4s through vesper waits for the owner's Kaggle token and a decision |
| upstash/context7 | **Accepted** | 20 | Remote MCP over HTTP, no key | Current library docs; nothing installed; only library names and questions leave |
| microsoft/playwright-mcp | **Accepted: the one browser path** | 12 | `@playwright/mcp` 0.0.83, locked, in `tools/` | The Chrome already installed, headless, an in-memory profile; vision tools off |
| github/github-mcp-server | Rejected | -2 | | The owner's `vesper` MCP server already reads GitHub; pull requests go through the REST API; it would add a credential and about 40 tools |
| oraios/serena | Reference | 4 | | Large repository, but one language where search finds symbols at once; needs `uv` (not installed), GPL-3.0 |
| thedotmack/claude-mem | Rejected, both layers | -5 | | Claude Code already keeps this repository's memory, vesper has its own (encrypted); its default observer is a hosted third party, hooks on every prompt and tool call |
| affaan-m/everything-claude-code | Reference: three patterns ported | 12 | The private-path guard, ruff after each edit, the tool-use log | Rewritten in Python; nothing copied |
| travisvn/awesome-claude-skills | Reference | | | A discovery list |
| morluto/rea, gsd-build/get-shit-done, ndpvt-web/arxiv-claude-skills, K-Dense-AI/claude-scientific-skills | Rejected | <=0 | | macOS only; skips planning and review; 651 generated skills over vesper's own arXiv tools; no scientific data here |

## 3. What is installed, and where

All at project scope, in git, reproducible on a fresh clone (Playwright needs one command).

| Item | Where | Pinned to | Licence |
|---|---|---|---|
| 25 skills | `.claude/skills/<id>/` (each with a `SOURCE.md`) | superpowers `bb92a777`, anthropics/skills `dbd4588f`, Orchestra `773a5294`, huggingface/skills `c3ff942b` (full SHAs in `stack.yaml`) | MIT, Apache-2.0, MIT, Apache-2.0 (`.claude/third-party/*.LICENSE`) |
| File hashes | `.claude/third-party/manifest.json` | sha256, text hashed with LF line ends | |
| Context7 | `.mcp.json` (`type: http`) | the service | MIT (client) |
| Playwright MCP | `.mcp.json`; `.claude/tools/playwright-mcp/` (package.json and lockfile, integrity hashes); installed into `tools/playwright-mcp` | 0.0.83 (3 packages) | Apache-2.0 |
| vesper's own MCP server | the owner's user scope (`claude mcp add`) | this repository | |
| Hooks | `.claude/hooks/*.py`, wired in `.claude/settings.json` | this repository | |
| Codex's copy of the skills | `.agents/skills/` (gitignored), from `stack.py codex-sync` | | |

Left out of the copies, each said in the skill's `SOURCE.md`: Unsloth's two documentation dumps
(1,094 KB and 825 KB, over the 500 KB file limit; Context7 serves the same docs, current) and three
compiled example papers in `ml-paper-writing` (rebuilt from the `.tex` beside them). Ruff and the
four pre-commit hooks that rewrite files skip the vendored folders (the pattern is generated from
the registry and checked); the security hooks still read them, and passed.

**Reviewed before copying** (Phase 2): every chosen folder's files, sizes, scripts and patterns
(pipe-to-shell, deletions, `eval`/`exec`, environment reads, telemetry, global installs). Nothing
runs on install. Of note: `systematic-debugging` ships a test-bisection shell script, the GRPO
skill an example reward library that runs model-written code with `exec` (an example, never run
by vesper), and `academic-plotting` draws diagrams through Gemini with a key from an environment
variable (NORMAL content only; never vesper's vaulted key).

## 4. How each piece is used

- **Claude Code** reads `.claude/skills/` (descriptions listed, bodies loaded when used), `.mcp.json`
  (both servers enabled in `.claude/settings.json`; Context7's two read-only tools allowed without
  asking, Playwright's asked as usual) and the hooks. CLAUDE.md's "Skill & Tool Stack" section is
  the routing table; `.claude/skills/README.md` the load order.
- **Codex**, when adopted, reads `AGENTS.md` (7.7 KB, under its 32 KiB project-doc limit;
  CLAUDE.md is about 176 KB) and the skills copied by `codex-sync` (nested READMEs inside a skill
  are kept; only the top-level routing README is left out). The stack section is the same text in
  both files (a test compares them), so both agents share one project memory: CLAUDE.md,
  AGENTS.md and `documents/`. The hooks, slash commands and MCP servers are Claude Code's; the
  shared section says so, and that under Codex the same rules are the agent's own to keep.
- **vesper itself** loads none of it. Its runtime registry is its capability specs; adding a
  docs-lookup capability through Context7's API, or an experiment loop on Kaggle, would each be
  an ordinary capability with its own decision.
- **The skill listing's budget**: Claude Code lists every skill's name, and drops the least-used
  descriptions past a budget of 1% of the model's context window. Before this branch the owner's
  Opus session listed 8.2k tokens of skills; 25 more would have pushed vesper's own rarely used
  skills' descriptions out. `.claude/settings.json` sets `skillListingBudgetFraction` to 0.015
  (15k tokens on a 1M context).

**Hooks** (patterns from everything-claude-code, stdlib Python, the project's `.venv`):

- `guard-private-reads` (before every Bash and PowerShell command): refuses, with the reason, a
  command that names one of the owner's never-read paths; one that sweeps the whole tree (a
  recursive `grep` or `rg` over `.` or no folder, a top-level glob handed to a reader such as
  `cat *.txt` or `Get-Content *.txt`, `findstr /s`, `Get-ChildItem -Recurse` piped into a reader);
  and one that stages wholesale (`git add -A`, `.`, `./`, `--all`, `:/`, `git stage .`,
  `commit -a`, in any flag order). Text being written (a quoted heredoc feeding `git commit -F -`,
  `cat >` or `tee`) and quoted words are not commands; a heredoc fed to Python or a shell is read
  as one. **Its limit**: it reads the command's words, so a path built while the command runs (a
  variable, a string joined inside a script) passes. It is a guard against slips, not a boundary;
  the boundary is the owner's files staying out of git and out of every prompt. The file tools
  are held by deny rules in `.claude/settings.json`: checked live with decoys, Read, Grep and
  Glob were refused, and a repo-wide Grep skipped the denied file while finding an undenied
  control; a test keeps the deny list and the guard's list in step. Playwright's two tools that
  run code in its own process or send a local file to a page (`browser_run_code_unsafe`,
  `browser_file_upload`) are denied.
- `ruff-after-edit`: the project's ruff on a Python file just written, reported back, never
  rewritten. It fired on its own commit's test file, and several times since.
- `log-tool-use`: the name and time of each skill or MCP tool used, never its input, in
  `data/devtools/tool-usage.jsonl`; `stack.py usage` lists what ran and what never did.

Measured on battery (upper bounds), 20 runs each: the guard p50 208 ms (p95 221), ruff on a
Python file 434 ms (507), the log 206 ms (238). Almost all of it is the venv's launcher starting
Python (the base interpreter alone: 133 ms; `grep.exe`: 48 ms).

## 5. One memory, whichever model answers

The owner (2026-10-20): with keys for several models later (Claude, OpenAI's Codex models), they
must share one memory and context. Read in the code (one fix, below): the orchestrator builds a model
answer's messages once, before the provider order is chosen (the persona, facts the person asked
to keep, the conversation so far, related earlier exchanges, their words), and the cascade sends
that same tuple to every rung (`core/orchestrator.py`, `_answer_with_model`); conversation memory
decides what may go to a hosted model by tier (hosted, specialist, frontier), never by provider.
`tests/test_memory_across_models.py` pins it: Gemini refuses, Groq fails, a stand-in paid frontier
provider answers, and all three were sent identical messages with the memory in them. Adding
Claude or an OpenAI model is a `ProviderConfig` (prices, a measurement, the owner's yes), never a
second memory.

**Found in review and fixed (2026-10-24, `_conversation_context`)**: whether every earlier turn's
words may be used was decided from the request's level alone ("above NORMAL means only the local
model can answer"). True for today's ladder, where Gemini and Groq take NORMAL only; wrong for a
paid provider later allowed HIGH content, which would then have been sent turns only this
machine ever saw. It is now decided from the rungs' own ceilings: every turn's words are used only
when no hosted rung may receive the request. Today's ladder behaves exactly as before; five cases
in `tests/test_memory_across_models.py` hold it, including a stand-in frontier provider with a
HIGH ceiling.

## 6. Verification (Phase 4)

Reproduce with `.venv/Scripts/python.exe .claude/stack.py verify [--live] --claude vscode`; each
run writes its report to `data/devtools/verify-<time>.json`.

**Discovery: 32 of 32** (the 2026-10-24 runs): the registry, every file and hash; the 25 skills
listed by Claude Code itself; Context7 and Playwright connected at project scope and vesper's
own server at user scope; the three hooks wired.

**Triggers, live**: 17 cases in `.claude/stack-triggers.yaml`, 14 that should reach a named
stack item and 3 that should reach none. Each is one headless Claude Code run (2.1.304, Haiku,
the listing budget 0.075 so that every description is listed), with no shell, no file writes
and only the project's MCP servers, stopped at the first stack item used. A run that errors or
times out before using anything is inconclusive, never a pass.

| Run | Passed | Failed | Inconclusive | Missed |
|---|---|---|---|---|
| 2026-10-24 09:55 | 14 | 3 | 0 | systematic-debugging (searched the code instead), interpretability (answered from memory), autoresearch (explored the repository) |
| 2026-10-24 15:10 (the harness after review) | 15 | 2 | 0 | frontend-design (answered, 96 s), interpretability (answered) |

All 3 negative cases passed in both runs. Haiku's choice varies from run to run: three cases
flipped between these two runs. Interpretability is the only case Haiku missed both times. Each
case Haiku missed in any run was run again on Opus, the model the owner works with: systematic-
debugging, autoresearch, interpretability, test-driven-development, verification, model-merging,
evaluation, the paper and fine-tuning all used their skill. (Fine-tuning passed only after
CLAUDE.md's row said to load the library's skill first.) frontend-design passed on Haiku in the
first run. Runs on 2026-10-20 (10, 9 and 12 of 17) are not comparable: that harness read an
errored run as an answer. The "invoke the matching skill before acting" sentence was added
after them.

**Context**: the owner's `/context` before this branch showed about 101k tokens always loaded
(CLAUDE.md 68.7k, skills 8.2k). Measured headless on Opus, as the first prompt's input tokens:
`main` 110,871 and this branch 114,716, so **+3,845 (+3.5%)**. About 0.45k of that is the
auto-memory index, which the measured `main` worktree lacked, leaving about +3.4k for the stack
itself. The review's wording since then adds about 1 KB to CLAUDE.md (about 0.25k tokens). The
skill listing's budget rose from 1% to 1.5% of the context window (section 4).

**Tests**: `tests/test_skill_stack.py` covers the registry and every check made to fail,
vendoring from a clean, dirty or wrong checkout, update's order, the live harness's scoring,
deadline and denied tools, the Codex mirror and the MCP header rule.
`tests/test_skill_stack_hooks.py` runs each hook as Claude Code does: 40 commands refused and 24
near misses allowed across both shells, and the deny list and the guard kept in step.
`tests/test_memory_across_models.py` covers one memory for every provider and the ceiling rule of
section 5. Together: 117 passed. The whole suite on 2026-10-24, plugged in: 5,286 passed, 5
skipped, none failed (9 min 26 s). `vesper eval` is unchanged from its last record: routing
94.5%, recall@1 95.2%, false dispatch 0.0%, 0 wrong. The memory fix changes nothing that the
golden set routes; it changes what context a provider with a HIGH ceiling would be given, and
today's ladder has no such provider.

**Hooks, live**: the guard refused this session's own commands that named a private file (the
work then used folder-scoped commands); ruff reported intermediate states of files written here
many times; the log holds names and times only (`stack.py usage`: 20 items used in 30 days,
12 not yet).

## 7. Commands

| What | Command |
|---|---|
| Hold every file to the registry | `.venv/Scripts/python.exe .claude/stack.py check` (also `tests/test_skill_stack.py`) |
| Discovery, and the live trigger cases | `.venv/Scripts/python.exe .claude/stack.py verify [--live] [--claude PATH\|vscode]` (`vscode`: the newest Claude Code inside the VS Code extension; report in `data/devtools/`; exit 1 on a failed case, 2 when only inconclusive ones) |
| Install Playwright MCP on a fresh clone | `.venv/Scripts/python.exe .claude/stack.py install-tools` |
| Update a source | send its skill folders to the Recycle Bin, then `.venv/Scripts/python.exe .claude/stack.py update SOURCE COMMIT`; review the diff like any change; `check`; commit |
| Codex's copy of the skills | `.venv/Scripts/python.exe .claude/stack.py codex-sync` |
| What was used | `.venv/Scripts/python.exe .claude/stack.py usage --days 30` |

**Rolling back.** Before the merge, nothing on `main` has changed: closing the pull request is
the whole rollback. After it, `git revert -m 1 <merge commit>` takes the stack out in one commit;
one piece alone is its own commit (skills, MCP, hooks, the guard's fixes, the memory fix and its
tests, the stack tool's fixes, the instruction files, this record; `git log --oneline` on the
branch lists them), reverted the same way. Then `stack.py check` and the tests. By hand:

- one skill: its `stack.yaml` entry, its folder to the Recycle Bin, its manifest entry, and the
  pre-commit pattern regenerated (`check` prints the one it expects);
- an MCP server: its `.mcp.json` entry, its `stack.yaml` entry and `enabledMcpjsonServers`;
  Playwright's install is `tools/playwright-mcp` alone (to the Recycle Bin; nothing else written);
- a hook: its entry in `.claude/settings.json` and in `stack.yaml`, its script to the Recycle Bin;
- what was made outside git: `.agents/skills` (Codex's copy) and `data/devtools/` (the tool-use
  log and the verify reports), each to the Recycle Bin.

## 8. Known limits

- Codex is not installed, so nothing here was verified with Codex.
- The live trigger checks run on Haiku (section 6); the cases Haiku missed were run on Opus too.
- The `claude` on PATH (`%USERPROFILE%\.local\bin\claude.exe`, which `code.delegate` also runs) is
  2.1.92, from 2026-04-05; the VS Code extension the owner works in is 2.1.304 (it moved from
  2.1.301 during this work, which is why `verify --claude vscode` finds the newest itself).
  Updating the PATH one (`claude update`) is the owner's.
- Context7 without a key has lower rate limits. With one, the owner sets `CONTEXT7_API_KEY` in
  their environment and adds `"headers": {"Authorization": "Bearer ${CONTEXT7_API_KEY}"}` to its
  `.mcp.json` entry (Context7's documented header, checked 2026-10-24; Claude Code expands the
  variable at start). `stack.py check` accepts a header only when its value is such a `${NAME}`
  reference, alone or after `Bearer`, so a key itself can never be committed.
- Each hook costs about 0.2 s on battery (section 4).
- The guard reads words, not intent (section 4): a path built at run time passes it.
