# Where this skill came from

Copied by `.claude/stack.py vendor` from <https://github.com/Orchestra-Research/AI-Research-SKILLs> at commit
`773a52944ba4747a18bd4ae9ade53fff041adcbc`, folder `20-ml-paper-writing/ml-paper-writing`, under the MIT licence
(`.claude/third-party/orchestra.LICENSE`). Every other file here is byte-identical
to that commit: `.claude/stack.py check` holds them to `.claude/third-party/manifest.json`.

Left out: `templates/colm2025/colm2025_conference.pdf`, `templates/iclr2026/iclr2026_conference.pdf`, `templates/icml2026/example_paper.pdf`. Why: three compiled example papers (about 517 KB together), each rebuilt from the .tex beside it; the small figure icml_numpapers.pdf, which the ICML example includes, is kept.

Vesper's own rules come first wherever this skill disagrees with them (CLAUDE.md and the
vesper-guardrails skill): packages go into the project's `.venv`, never system-wide; models
and data come through vesper's pinned, checked paths; nothing is measured without a number.
