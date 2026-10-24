# AGENTS.md: vesper, for Codex and any other coding agent

vesper is the owner's personal AI layer on this Windows laptop: a capability router over
deterministic tools, OS actions and a tiered model pool, with verification and two
self-extension loops. Not a chatbot and not an LLM wrapper: models are one of three execution
backends.

**CLAUDE.md is the full instruction file** (about 176 KB, too large for an agent's project-doc
limit), and `documents/` holds every decision and running handover. This file is what every agent
must hold; before changing a subsystem, read its paragraph in CLAUDE.md, its skill in
`.claude/skills/` and its handover in `documents/`. The same skills are mirrored for Codex by
`.venv/Scripts/python.exe .claude/stack.py codex-sync` (into `.agents/skills`, gitignored).

## The nine invariants

1. Instrument before you build: untraced code does not ship.
2. Verifier before router: quality is bounded by verification, not routing.
3. Least powerful sufficient technology: deterministic > discriminative > small generative > frontier.
4. One contract for everything executable: TOOL, ACTION, MODEL and COMPOSITE differ only in their handler.
5. Nothing on the always-run path exceeds 50 ms or calls a generative model.
6. Every mutation is reversible or confirmed: no remembered choices for irreversible operations.
7. Generated code is untrusted until sandboxed, tested and approved by the owner.
8. Measure or do not ship: no change lands without a golden-set number (`vesper eval`).
9. The factory generates capabilities, never core logic.

## Environment

- Windows 11, Python 3.12, the orchestrator runs Windows-native; Docker/WSL2 only as the sandbox
  for untrusted code.
- Every dependency is project-local: Python packages in `.venv/` (always
  `.venv/Scripts/python.exe`), programs in `tools/`. Never install anything system-wide. vesper's
  code resolves programs through `core/binaries.KNOWN_BINARIES`, never `PATH`.
- Models: Gemini (Google AI Studio) first, Groq second, a local Qwen3.5-2B third; every call goes
  through `core/providers.stream_chat`, behind the egress gate. Keys live only in Windows
  Credential Manager (`vesper secrets set NAME`), never in files, environment variables,
  arguments or git.
- A new model provider is a `ProviderConfig` in `core/provider_config.py` with a measurement and
  the owner's yes; it shares vesper's one memory by construction (`tests/test_memory_across_models.py`).

## Never

- Read or print `data/eval/held-out/`, `data/reports/`, the content of `exported_data/`, or the
  owner's own untracked files (`capabilities_improvements.txt`, `cap's and their (commands)`,
  `run.txt`, `commands.txt`, `wakeupword/`); never stage or commit them. Never print the owner's
  request text from their stores: counts and ids only.
- Guess a file path that is written to or deleted: ask.
- Delete with `os.remove`/`shutil.rmtree` (send2trash), run a shell string, `eval`, or silence a
  lint rule without a written reason on the same line.
- Loosen a safety posture as a convenience: enabling or promoting triggers, remote access, the
  owner check, Google sign-in, a confirmation remembered. Those are typed by the owner.
- Under-classify sensitivity or side effects: over-classify.

## Git

- Commit only as `eswaroy <rangaeswar890@gmail.com>`, with explicit paths (never `git add -A`),
  one small commit per change, ending with a `Co-Authored-By:` line for the model doing the work.
- Pull requests go through GitHub's REST API (there is no `gh` here); merging is the owner's.

## Before saying done

- `.venv/Scripts/python.exe -m pytest -q`, `.venv/Scripts/ruff.exe check src tests`,
  `.venv/Scripts/ruff.exe format --check src tests`, `.venv/Scripts/pre-commit.exe run --files ...`.
- `.venv/Scripts/vesper.exe capabilities check` for a spec; `.venv/Scripts/vesper.exe eval` for
  anything that changes routing, thresholds, prompts, models or the golden set.
- `.venv/Scripts/python.exe .claude/stack.py check` for anything under `.claude/`.
- Timing on battery is an upper bound; never loosen a timing test.

<!-- skill-stack:start (word for word in AGENTS.md too; tests/test_skill_stack.py compares them) -->
## Skill & Tool Stack (working on this repository)

The registry is `.claude/stack.yaml`; `documents/skill-stack.md` says what each item is and why, and `.venv/Scripts/python.exe .claude/stack.py check` holds every file to it. **Vesper's own rules come first**: no third-party skill overrides CLAUDE.md or `vesper-guardrails` (packages only into `.venv` or `tools/`, models and data only through vesper's pinned, checked paths, a measured number before any claim).

**Invoke the matching skill before acting, not after** (Claude Code: the Skill tool; Codex: the same SKILL.md under `.agents/skills`): `test-driven-development` before writing implementation code, `systematic-debugging` before proposing a fix for a bug or a failing test, `verification-before-completion` before saying work is done, fixed or passing, and the research, fine-tuning or paper skill below whenever the task is its topic.

| Task | Use |
|---|---|
| Any vesper work | `vesper-guardrails`, then the routing table in `.claude/skills/README.md` |
| A library or framework's API (Transformers, TRL, PEFT, Unsloth, vLLM, Playwright, ...) | Context7 (`mcp__context7__*`) before writing the code: only library names and the question leave, never private content |
| Implementing | `test-driven-development` |
| A bug, a failing test, anything unexpected | `systematic-debugging` |
| Before saying done, fixed or passing | `verification-before-completion`, plus what the change needs here (golden set, parity check, the page's browser checks) |
| Review | the built-in `/code-review` and `/security-review` |
| A web page | `frontend-design` (vesper's page follows `documents/ui-frontend-decision.md` first); browser automation only through Playwright MCP (`mcp__playwright__*`: the installed Chrome, headless, an in-memory profile) |
| Fine-tuning or post-training any model | first the library's skill: `unsloth`, `peft-fine-tuning`, `fine-tuning-with-trl`, `grpo-rl-training`; `ml-training` adds vesper's own rules only when the model is part of vesper; GPU runs on Kaggle through vesper |
| Evaluating models; datasets | `evaluating-llms-harness`; `huggingface-datasets` |
| Research | ideas: `brainstorming-research-ideas`, `creative-thinking-for-research`; techniques: `model-merging`, `knowledge-distillation`, `long-context`, `model-pruning`, `moe-training`, `speculative-decoding`; interpretability: `transformer-lens-interpretability`, `sparse-autoencoder-training`, `nnsight-remote-interpretability`, `pyvene-interventions`; experiment loops: `autoresearch`; papers: `ml-paper-writing`, `academic-plotting` (its diagrams call Gemini with a key from the environment: NORMAL content only, never vesper's vaulted key) |
| arXiv, Hugging Face and GitHub reads | the `vesper` MCP server (`mcp__vesper__*`); pull requests through GitHub's REST API (there is no `gh` here) |
| A new skill | `skill-creator`; a third-party one only through `.claude/stack.py` (a pinned commit, reviewed, licensed) |

Hooks (Claude Code's): a Bash or PowerShell command that names the owner's private paths, searches or globs the whole tree, or stages files wholesale is refused; ruff reports after every Python edit; skill and MCP use is logged as names only (`.claude/stack.py usage`). Codex has none of these hooks, slash commands or MCP servers unless configured in its own settings: there the same rules are the agent's own to keep, and a review is of the diff by hand. Whichever model answers in vesper, it is given the same memory (`tests/test_memory_across_models.py`). Codex reads `AGENTS.md` and, after `.claude/stack.py codex-sync`, the same skills.
<!-- skill-stack:end -->
