# Capability specs

One YAML file per capability, validated by `vesper.capabilities.spec` at load.
Subdirectory is organisational only — `class:` inside the file decides behaviour.

| Directory | Holds |
|---|---|
| `tools/` | `class: TOOL` — deterministic code |
| `actions/` | `class: ACTION` — OS and application operations |
| `composites/` | `class: COMPOSITE` — a plan over other capabilities |

**Specs are code.** They live in git, get reviewed, and have tests. Write one with
the `capability-authoring` skill; it carries the annotated template, the current
starter twelve, and the checklist.

A spec and its handler land together: `load_specs()` parses the file, and the
registry then calls `check_handlers()`, which imports every `handler.entrypoint`.
A spec whose handler does not exist yet fails startup, so do not commit one alone.

Superseded versions are copied to `capabilities/.versions/` for rollback. The
loader skips any dot directory, so they never register twice.
