# Where this skill came from

Copied by `.claude/stack.py vendor` from <https://github.com/Orchestra-Research/AI-Research-SKILLs> at commit
`773a52944ba4747a18bd4ae9ade53fff041adcbc`, folder `03-fine-tuning/unsloth`, under the MIT licence
(`.claude/third-party/orchestra.LICENSE`). Every other file here is byte-identical
to that commit: `.claude/stack.py check` holds them to `.claude/third-party/manifest.json`.

Left out: `references/llms-full.md`, `references/llms-txt.md`. Why: two copies of Unsloth's documentation, 1,094 KB and 825 KB, over the repository's 500 KB file limit (SKILL.md still names llms-txt.md); Context7 serves the same docs, current.

Vesper's own rules come first wherever this skill disagrees with them (CLAUDE.md and the
vesper-guardrails skill): packages go into the project's `.venv`, never system-wide; models
and data come through vesper's pinned, checked paths; nothing is measured without a number.
