# Contributing to vesper

Thank you for looking. Vesper is a personal project with one maintainer, but issues and pull
requests are welcome. It is licensed under [Apache 2.0](LICENSE); by sending a contribution you
agree it is licensed the same way.

## Before you start

- **Open an issue first** for anything bigger than a small fix, so we can agree on the approach
  before you spend time on it. Vesper has firm design rules (below), and a change that breaks one
  will not be merged however good it is.
- **Windows 11 and Python 3.12 only.** Actions use COM, UI Automation and other Windows APIs.
- Set up as in the README's [quick start](README.md#quick-start). Everything stays in the project
  folder: packages in `.venv/`, programs in `tools/`. Never install anything system-wide.

## The rules a change must keep

The [design rules](README.md#design-rules) in short:

1. **Instrument before you build.** A new code path writes to the trace store.
2. **Verifier before router.** A capability names the checks that prove its result.
3. **Least powerful sufficient technology.** A rule before a small model, a small model before a
   large one. Name why a model call is needed.
4. **One contract for everything executable.** A capability is a YAML spec plus a handler, in the
   same commit (`vesper capabilities check` must pass).
5. **Nothing on the always-run path takes more than 50 ms or calls a generative model.**
6. **Every change is reversible or confirmed.** Files change only through the undo journal.
7. **Generated code is untrusted** until sandboxed, tested and approved by a person.
8. **Measure or do not ship.** A change to routing, thresholds, prompts or models comes with a
   `vesper eval` result (`--record`), and it must not add a wrong decision.
9. **The capability factory writes capabilities, never core logic.**

## Privacy and secrets

- **Never commit a key, token or password.** Keys live in Windows Credential Manager
  (`vesper secrets set NAME`); code gets them only through `SecretsVault`.
- **Never commit personal data**: no real mail, calendar entries, chat history or traces. Tests
  use synthetic data and temporary folders, never your own files.
- Anything sent to a hosted model goes through `core/providers.stream_chat` and its egress gate.

## Making the change

- **Tests first.** `.venv\Scripts\python.exe -m pytest` must pass, offline, with no real model,
  microphone, Docker or account.
- **Lint.** `.venv\Scripts\ruff.exe check .` and `.venv\Scripts\pre-commit.exe run --all-files`.
  Do not silence a rule with `noqa` unless you write the reason on the same line.
- **One change per pull request**, against `main`, with what it does, how you checked it, and
  any measurement.
- **Docs follow the code.** If behaviour changes, update the document in `documents/` that
  describes it.

## Reporting a security problem

Please do not open a public issue for something that could leak data or let a request bypass
the confirmation gate. Use GitHub's private vulnerability reporting on this repository instead.
