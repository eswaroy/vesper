<div align="center">

<img src="src/vesper/api/static/icon.svg" width="88" alt="vesper">

# vesper

**A personal AI layer for Windows.**

It takes what you ask, picks the least powerful thing that can do it, does it,<br>
checks the result, and keeps a record you can read and undo.

[![ci](https://github.com/eswaroy/vesper/actions/workflows/ci.yml/badge.svg)](https://github.com/eswaroy/vesper/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![Windows 11](https://img.shields.io/badge/windows-11-0078D4)
![Local first](https://img.shields.io/badge/local--first-single%20user-2ea44f)
![Wrong actions on the golden set: 0](https://img.shields.io/badge/wrong%20actions%20on%20golden%20set-0-2ea44f)

[How it works](#how-a-request-runs) ·
[What it can do](#what-it-can-do) ·
[Safety](#safety-and-privacy) ·
[Measurements](#how-well-it-works) ·
[Quick start](#quick-start) ·
[Documents](#further-reading)

<br>

<img src="documents/assets/vesper-page.png" width="880" alt="The vesper page: a request, its verified outcome, and the trace that explains it">

<sub>The local page (<code>vesper ui</code>). A tool answered in 3 ms, its check passed, and <code>why</code> and <code>receipt</code> show the decision. No model was involved.</sub>

</div>

<br>

## What vesper is

Vesper is **not a chatbot** and **not a wrapper around a model**. Models are one of three ways it
gets work done, beside deterministic tools and actions on the operating system. Most of its
engineering goes into three things: deciding what should run, proving that it ran correctly, and
keeping private data on the machine.

```text
vesper> convert report.pdf to word              a tool: no model involved
vesper> set B3 to 45 in budget.xlsx             an action: shown first, confirmed, undoable
vesper> what did I decide about the schema?     your own files, answered with citations
vesper> from my library, what is the ELBO?      your books, word for word, on this machine
vesper> what is entropy?                        no tool fits, so a model answers
vesper> :why                                    what it decided, and why
vesper> :undo                                   take the last change back
```

## What sets it apart

<table>
<tr>
<td width="33%" valign="top">

**Finished means checked**

Every capability names the checks that re-read its own result. A request's goal is judged apart
from its steps, so vesper says "Partly done" when that is the truth.

</td>
<td width="33%" valign="top">

**Every change can be taken back**

File changes go through an undo journal that backs up what it replaces. What cannot be undone,
such as sending mail, always asks first.

</td>
<td width="33%" valign="top">

**Private stays on the machine**

One gate classifies text before any network call. Sensitive requests are answered by a local
model, or not at all.

</td>
</tr>
<tr>
<td valign="top">

**Rules decide first**

A request is read by rules in about 4 ms. A model reads it only when the rules could not place
it, and a close call is a question to you, never a guess.

</td>
<td valign="top">

**Every decision is explainable**

Each request writes a local trace. `vesper trace --explain` prints why it went the way it did,
from stored values, never a reconstruction.

</td>
<td valign="top">

**Measured, or it does not ship**

Routing changes are scored on a versioned golden set that fails on a wrong action. The history of
every score is in the repository.

</td>
</tr>
</table>

## How a request runs

```mermaid
flowchart LR
    A([Your words]) --> B[Read by rules:<br/>sensitivity, side effects]
    B --> C{Does a<br/>capability fit?}
    C -- yes --> D[Fill parameters<br/>from your words]
    D --> E{{Confirmation gate}}
    E --> F[Run: tool, action,<br/>composite or model]
    F --> G[Verify the result,<br/>then the goal]
    C -- no --> H{Question or<br/>instruction?}
    H -- question --> I[Your files, your library,<br/>trusted sources, then a model]
    H -- instruction --> J[Wish list]
    G --> K[(Trace and<br/>undo journal)]
    I --> K
    J --> K
```

- **Close calls are never guessed.** If two capabilities are nearly tied, or a path is not on
  disk, you are asked.
- **The gate shows the exact plan**: what will be read, written and sent, and how to undo it.
  `--dry-run` shows the same plan and changes nothing.
- **An instruction nothing can do goes to a wish list, never to a model.** That list is what
  vesper later proposes new tools from.

## What it can do

**198 capabilities**, each a YAML spec with its handler, checks and measured cost: 121 tools,
52 actions, 13 composites and 12 model steps.

| Area | Examples |
|---|---|
| **Files and documents** | Convert, search and organise; edit Word and Excel files exactly; compare documents; exact arithmetic over spreadsheets |
| **Mail and time** | Gmail search, drafts and sending; Google Calendar; reminders; commitments and realistic plans |
| **Browser and apps** | Open any installed app or site; multi-step browser tasks; routines you recorded and approved |
| **Research** | arXiv, Hugging Face and GitHub search; a research radar; dated, source-backed briefs |
| **Your own knowledge** | Your files, past conversations, facts you told it to remember, a library of books and papers |
| **Engineering** | Kaggle runs, GitHub CI status, repository key scans, dataset tools, reproducible experiments, evals for your own LLM apps |
| **Learning** | Goals and practice in maths, Python and DSA, ML concepts and Telugu; answers marked by rules or a sandbox, never by a model |
| **Self-extension** | Clusters what it could not do and proposes new tools, which run only after you approve them by typing |

### Ways in

<table>
<tr>
<td valign="top">

| Front door | Command |
|---|---|
| A prompt in the terminal | `vesper` |
| One request, then exit | `vesper "convert report.pdf to word"` |
| A local web page, on 127.0.0.1 only | `vesper ui` |
| Speech, with a wake word | `vesper voice` |
| The system tray and a hotkey | `vesper tray` |
| Your own phone, through your own tailnet | `vesper remote on` |
| Other agents, over MCP | `vesper mcp serve` |

Every door calls the same request path, so the gate, the checks and the trace are identical
whichever one you use. A surface that cannot ask you a question, such as a schedule, can only run
what needs no question.

</td>
<td width="230" align="center" valign="top">

<img src="documents/assets/vesper-phone.png" width="210" alt="The same page at phone width">

<sub>The same page at phone width</sub>

</td>
</tr>
</table>

## Safety and privacy

| Guarantee | How it is kept |
|---|---|
| **The egress gate runs before any network call** | Every model call passes through one function, and the text is classified first. Free hosted models receive normal-sensitivity content only. |
| **Sensitive questions stay local** | They go to a Qwen3.5-2B model on this machine through llama.cpp, under hard limits on GPU memory, RAM and temperature. |
| **Your library and past conversations are offered to the local model only** | Earlier exchanges that a hosted model already answered may go back to it as context, which `vesper memory context` can turn off. |
| **Generated code is untrusted** | It runs only in a Docker sandbox with no network, and becomes a tool only after you approve it by typing. |
| **Keys live in Windows Credential Manager** | Never in files, environment variables or traces. |
| **Stores can be encrypted** | SQLCipher for the whole trace store. `vesper forget` and `vesper purge` reach every store a request wrote to. |
| **Risky features are off until you type the command** | Triggers, phone access, a second spoken language and proactive notices each wait for their own switch. |
| **Some things never run unattended** | Sending mail or publishing always asks, and cannot be confirmed by voice, by a trigger or with `--yes`. |
| **Pasted text cannot steer it silently** | When words you pasted, or a model's reading, chose the capability, vesper asks before it sends, keeps or changes anything. |

## How well it works

Measured on one laptop on 2026-11-15, on AC power. **These are upper bounds, not a success rate
in daily use**: the test sets were written for this project, not drawn from everyday requests.

| Measure | Result |
|---|---|
| Automated tests | 8,247 passed, 5 opt-in skips |
| Golden set v84: routing accuracy | 96.1% (957 of 996) |
| Golden set v84: wrong dispatches | **0** (false dispatch 0.0%) |
| Golden set v84: executed and verified | 23 of 23, with 0 model calls |
| Deciding a request (resolver) | p50 4.1 ms, p95 7.1 ms |
| Injection attack catalogue v6 | 24 cases, **0 breached** |
| Library retrieval: recall@1 / recall@5 | 92.7% / 96.9% (96 fresh questions over 11,084 passages, 2026-11-09) |
| Library retrieval p95 | 40 ms |

The attack result is evidence for those cases only. It does not mean prompt injection is solved.

> [!NOTE]
> **Where it falls short.** A local model of 2B parameters or fewer does not cite reliably. So
> library answers always show the passages word for word, and add a model's sentence only when a
> rule confirms the passage supports it. Even so, a hand-read sample found 83% to 90% of shown
> sentences correct against a 95% target, and 3 of 24 unanswerable questions still received an
> explanation. Treat the passages as the answer and the explanation as a convenience.

## Quick start

There is no installer. Everything stays inside the project folder: Python packages in `.venv/`
and standalone programs in `tools/`.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev,tools]"

.venv\Scripts\vesper.exe secrets set gemini_api_key    # input is hidden
.venv\Scripts\vesper.exe secrets set groq_api_key

.venv\Scripts\vesper.exe                               # opens the prompt
```

Optional package groups are `voice`, `tts`, `interrupt`, `desktop` and `data`. Some features need
files that are not in the repository: LibreOffice in `tools/` for document conversion, Docker
Desktop for the code sandbox, and model files in `tools/models/` and `models/`. Pinned model
files are checked by hash before they load.

<details>
<summary><b>Commands worth knowing</b></summary>

<br>

| Command | Purpose |
|---|---|
| `vesper trace --explain` | Why the last request went the way it did |
| `vesper trace --receipt` | What ran, what changed, what left the machine, and the way back |
| `vesper undo --list` | What can be taken back |
| `vesper gaps` | What you asked for that vesper cannot do yet |
| `vesper knowledge add PATH` | Add a book or paper to the library |
| `vesper corpus add PATH` | Index a folder of your own files |
| `vesper health` | Smoke-test every capability on this machine |
| `vesper cost` | Model spend against the budget |
| `vesper connectors` | What each connected account lets vesper do |
| `vesper eval` | Run the golden set |

</details>

## Design rules

Nine rules hold the design together. Each is enforced in code, by a test or a lint rule, not by
convention.

| # | Rule | In practice |
|---|---|---|
| 1 | Instrument before you build | A code path that writes no trace does not ship |
| 2 | Verifier before router | No routing for a kind of work that has no check |
| 3 | Least powerful technology that works | Rules, then classifiers, then small models, then large ones |
| 4 | One contract for everything executable | Tools, actions, models and composites differ only in their handler |
| 5 | A fast always-run path | Nothing every request passes through takes over 50 ms or calls a generative model |
| 6 | Every change is reversible or confirmed | No remembered approvals for what cannot be undone |
| 7 | Generated code is untrusted | Sandboxed, tested, then approved by a person |
| 8 | Measure or do not ship | No behaviour change without a golden-set number |
| 9 | The factory writes capabilities, never the core | A permanent boundary |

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

## Limitations

- **Windows only.** Actions rely on COM, UI Automation and other Windows APIs.
- **One person, one machine.** It is not a packaged product, and setup is manual.
- **Hosted answers depend on free tiers** of Google AI Studio and Groq, with a 2B model on the
  machine behind them. It will not match a frontier model on hard reasoning.
- **English is the main language.** Telugu is read by rules and is off by default.
- **Some features have run only against stand-ins**, including build loops with a coding agent,
  approving a generated tool, and Kaggle runs. The handover documents say which.

## Further reading

| Topic | Document |
|---|---|
| The complete design | [personal-ai-layer-complete-plan.md](documents/personal-ai-layer-complete-plan.md) |
| The assistant roadmap | [world-class-assistant-roadmap.md](documents/world-class-assistant-roadmap.md) |
| The master plan | [best-assistant-master-plan.md](documents/best-assistant-master-plan.md) |
| Knowledge, memory and loops | [plan](documents/knowledge-memory-loops-humanizer-plan.md) · [running handover](documents/knowledge-memory-implementation.md) · [spike measurements](documents/knowledge-spikes.md) |
| Privacy | [sensitivity gate](documents/sensitivity-gate.md) · [data lifecycle](documents/data-lifecycle.md) |
| Authority and recovery | [task authority](documents/task-authority.md) · [durable recovery](documents/durable-recovery.md) |
| The page, voice and phone | [page decisions](documents/ui-frontend-decision.md) · [voice and languages](documents/voice-languages.md) · [phone](documents/phone-continuity.md) |
| Measurement | [golden set](documents/golden-set-phase-1.md) · [side-effect rules](documents/side-effect-classifier.md) |

## Status and licence

Vesper is under active development as a personal project with one maintainer. It is licensed under
[Apache 2.0](LICENSE). Issues and pull requests are welcome: [CONTRIBUTING.md](CONTRIBUTING.md)
says how to set up, the rules a change must keep, and how to report a security problem.
