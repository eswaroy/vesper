# Where this skill came from

Copied by `.claude/stack.py vendor` from <https://github.com/huggingface/skills> at commit
`c3ff942be3e07116b475253f0a8fc4f54682c1a8`, folder `skills/huggingface-datasets`, under the Apache-2.0 licence
(`.claude/third-party/huggingface.LICENSE`). Every other file here is byte-identical
to that commit: `.claude/stack.py check` holds them to `.claude/third-party/manifest.json`.

Vesper's own rules come first wherever this skill disagrees with them (CLAUDE.md and the
vesper-guardrails skill): packages go into the project's `.venv`, never system-wide; models
and data come through vesper's pinned, checked paths; nothing is measured without a number.
