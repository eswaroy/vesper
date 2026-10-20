# Where this skill came from

Copied by `.claude/stack.py vendor` from <https://github.com/obra/superpowers> at commit
`bb92a77741419a4ab5f06e711a283343f1ada0c3`, folder `skills/verification-before-completion`, under the MIT licence
(`.claude/third-party/superpowers.LICENSE`). Every other file here is byte-identical
to that commit: `.claude/stack.py check` holds them to `.claude/third-party/manifest.json`.

Vesper's own rules come first wherever this skill disagrees with them (CLAUDE.md and the
vesper-guardrails skill): packages go into the project's `.venv`, never system-wide; models
and data come through vesper's pinned, checked paths; nothing is measured without a number.
