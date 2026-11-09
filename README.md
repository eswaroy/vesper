# vesper

**A personal AI layer for Windows.** Vesper takes what you ask, decides the least powerful thing
that can do it, does it, checks the result, and keeps a record you can read and undo.

Windows 11 · Python 3.12 · local-first · single user

Vesper is not a chatbot and not a wrapper around a model. Models are one of three ways it gets work
done, alongside deterministic tools and actions on the operating system. Most of its engineering
goes into deciding what should run, proving that it ran correctly, and keeping private data on the
machine.

```text
vesper> convert report.pdf to word              a tool: no model involved
vesper> set B3 to 45 in budget.xlsx             an action: shown first, confirmed, undoable
vesper> what did I decide about the schema?     your own files, answered with citations
vesper> from my library, what is the ELBO?      your books, word for word, on this machine
vesper> what is entropy?                        no tool fits, so a model answers
vesper> :why                                    what it decided, and why
vesper> :undo                                   take the last change back
```

## How a request runs

```mermaid
flowchart LR
    A[Your words] --> B[Read by rules:<br/>sensitivity and side effects]
    B --> C{Does a capability fit?}
    C -- yes --> D[Fill parameters<br/>from your words]
    D --> E[Confirmation gate]
    E --> F[Run: tool, action,<br/>composite or model]
    F --> G[Verify the result]
    C -- no --> H{Question or instruction?}
    H -- question --> I[Your files, your library,<br/>trusted sources, then a model]
    H -- instruction --> J[Wish list]
    G --> K[(Trace and undo journal)]
    I --> K
    J --> K
```

Close calls are never guessed: if two capabilities are nearly tied, or a path is not on disk, you
are asked. Requests are recorded in a local trace store, which is what `:why` reads.

## Principles

| Principle | What it means in the code |
|---|---|
| Least powerful technology that works | Rules before classifiers, small models before large ones |
| Verify, do not trust | Each capability names the checks that re-read its result |
| Every change is reversible or confirmed | File changes go through an undo journal; what cannot be undone always asks |
| Generated code is untrusted | It runs only in a network-less Docker sandbox, and you approve it by typing |
| Measure or do not ship | Routing changes are scored on a versioned golden set |
| Rules decide first | A model reads a request only when the rules could not place it |

## What it can do

186 capabilities, each a YAML spec with its handler, checks and cost: 114 tools, 48 actions,
13 composites and 11 model steps. A sample:

| Area | Examples |
|---|---|
| Files and documents | Convert, search, organise; edit Word and Excel files; compare documents; exact arithmetic over spreadsheets |
| Mail and time | Gmail search, drafts and sending; Google Calendar; reminders; commitments and plans |
| Browser and apps | Open any installed app or site; multi-step browser tasks; routines you recorded |
| Research | arXiv, Hugging Face and GitHub search; a research radar; dated, source-backed briefs |
| Your own knowledge | Your files, past conversations, facts you told it to remember, a library of books and papers |
| Engineering | Kaggle runs, GitHub CI status, repository key scans, dataset tools, reproducible experiments, evals for your own LLM apps |
| Learning | Goals and practice in maths, Python and DSA, ML concepts and Telugu; answers marked by rules or a sandbox, never by a model |
| Self-extension | Clusters what it could not do and proposes new tools for your approval |

You can reach it from a terminal (`vesper`), a one-shot command (`vesper "..."`), a local web page
(`vesper ui`), speech (`vesper voice`, in English and optionally Telugu), the system tray
(`vesper tray`), and other agents over MCP (`vesper mcp serve`).

## Privacy and control

- **The egress gate runs before any network call.** Every model call passes through one function,
  and text is classified first. Free hosted models receive normal-sensitivity content only.
- **Sensitive questions stay local.** They go to a Qwen3.5-2B model running on this machine through
  llama.cpp, under hard limits on GPU memory, RAM and temperature.
- **Your library and your past-conversation index are only offered to the local model.** Earlier
  exchanges that a hosted model already answered may go back to it as context, a setting you can
  turn off with `vesper memory context`.
- **Keys live in Windows Credential Manager,** never in files, environment variables or traces.
- **Stores can be encrypted** with SQLCipher, and `vesper forget` and `vesper purge` reach every
  store a request wrote to.
- **Risky features are off until you type the command** that enables them, including triggers, phone
  access and answering ordinary questions from the library.
- **Some things never run unattended.** Sending mail or publishing always asks, and cannot be
  confirmed by voice or by a trigger.

## Quick start

There is no installer. Everything stays inside the project folder: Python packages in `.venv/` and
standalone programs in `tools/`.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev,tools]"

.venv\Scripts\vesper.exe secrets set gemini_api_key    # input is hidden
.venv\Scripts\vesper.exe secrets set groq_api_key

.venv\Scripts\vesper.exe                               # opens the prompt
```

Optional package groups are `voice`, `tts`, `interrupt`, `desktop` and `data`. Some features need
files that are not in the repository: LibreOffice in `tools/` for document conversion, Docker Desktop
for the code sandbox, and model files in `tools/models/` and `models/`. Pinned model files are
checked by hash before they load.

### Commands worth knowing

| Command | Purpose |
|---|---|
| `vesper trace --explain` | Why the last request went the way it did |
| `vesper undo --list` | What can be taken back |
| `vesper gaps` | What you asked for that vesper cannot do yet |
| `vesper knowledge add PATH` | Add a book or paper to the library |
| `vesper corpus add PATH` | Index a folder of your own files |
| `vesper health` | Smoke-test every capability on this machine |
| `vesper cost` | Model spend against the budget |
| `vesper connectors` | What each connected account lets vesper do |
| `vesper eval` | Run the golden set |

## How well it works

All figures were measured on one laptop on 2026-11-09, on AC power. **They are upper bounds, not a
success rate in daily use:** the test sets were written for this project, not drawn from everyday
requests.

| Measure | Result |
|---|---|
| Automated tests | 7,753 passed, 5 opt-in skips |
| Golden set v77: routing accuracy | 95.8% (900 of 939) |
| Golden set v77: wrong dispatches | 0 (false dispatch 0.0%) |
| Injection attack catalogue | 23 cases, 0 breached |
| Library retrieval: recall@1 / recall@5 | 92.7% / 96.9% (96 fresh questions over 11,084 passages) |
| Library retrieval p95 | 40 ms |
| Local library answer p50 / p95 | 6.0 s / 10.9 s |

The attack result is evidence for those cases only, and does not mean prompt injection is solved.

**Where it falls short.** A local model of 2B parameters or fewer does not cite reliably: in a
measured comparison, the best one had 43% of its sentences supported by the passages it cited.
So library answers always show the passages word for word, and add a model sentence only when a
rule confirms the passage supports it. Even so, a hand-read sample of 30 shown sentences found 83%
to 90% correct, against a 95% target, and 3 of 24 unanswerable questions still received an
explanation. Treat the passages as the answer and the explanation as a convenience.

## Limitations

- Windows only: actions rely on COM, UI Automation and other Windows APIs.
- Built for one person and one machine. It is not a packaged product, and setup is manual.
- Hosted answers depend on the free tiers of Google AI Studio and Groq.
- English is the main language. Telugu is read by rules and is off by default.
- Several features have been tested only against stand-ins, including phone access over a real
  tailnet and handing work to a coding agent. The handover documents say which.

## Project layout

| Path | Holds |
|---|---|
| `src/vesper/core/` | The request path: resolver, router, confirmation gate, executor |
| `src/vesper/capabilities/` | Capability specs and handlers |
| `src/vesper/safety/` | Sensitivity rules, undo journal, sandbox, secrets |
| `src/vesper/verify/` | The checks each capability names |
| `src/vesper/memory/` | Traces, corpus, conversations, knowledge library |
| `src/vesper/eval/` | Golden sets, attack catalogue, recorded results |
| `src/vesper/api/`, `src/vesper/cli/` | The web page and the command line |
| `src/vesper/factory/`, `src/vesper/triggers/`, `src/vesper/jobs/` | Self-extension, events, background work |
| `documents/` | Plans, decisions, measurements and handovers |

## Further reading

- [Complete design](documents/personal-ai-layer-complete-plan.md)
- [Assistant roadmap](documents/world-class-assistant-roadmap.md)
- [Knowledge, memory and loops plan](documents/knowledge-memory-loops-humanizer-plan.md)
- [Running handover for that plan](documents/knowledge-memory-implementation.md)
- [Spike measurements](documents/knowledge-spikes.md)
- [Sensitivity gate](documents/sensitivity-gate.md) and [data lifecycle](documents/data-lifecycle.md)

## Status and licence

Vesper is under active development as a personal project, and outside contributions are not being
sought. No open-source licence has been granted, so all rights are reserved.
