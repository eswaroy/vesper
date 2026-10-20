# Where this skill came from

Copied by `.claude/stack.py vendor` from <https://github.com/anthropics/skills> at commit
`dbd4588f9e1033efb41dad4bef2f7947c8993d44`, folder `skills/frontend-design`, under the Apache-2.0 licence
(`.claude/third-party/anthropic-skills.LICENSE`). Every other file here is byte-identical
to that commit: `.claude/stack.py check` holds them to `.claude/third-party/manifest.json`.

Vesper's own rules come first wherever this skill disagrees with them (CLAUDE.md and the
vesper-guardrails skill): packages go into the project's `.venv`, never system-wide; models
and data come through vesper's pinned, checked paths; nothing is measured without a number.
