<div align="center">

<img src="src/vesper/api/static/icon.svg" width="88" alt="vesper">

# vesper

**A personal AI assistant for Windows that proves its work.**

Ask in plain words. Vesper picks the simplest thing that can do the job, shows you<br>
any change before making it, checks the result, and keeps a record you can undo.

[![ci](https://github.com/eswaroy/vesper/actions/workflows/ci.yml/badge.svg)](https://github.com/eswaroy/vesper/actions/workflows/ci.yml)
[![Licence: Apache 2.0](https://img.shields.io/badge/licence-Apache%202.0-blue)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white)
![Windows 11](https://img.shields.io/badge/windows-11-0078D4)
![258 capabilities](https://img.shields.io/badge/capabilities-258-8A63D2)
![10,895 tests passed](https://img.shields.io/badge/tests-10%2C895%20passed-2ea44f)
![Wrong actions on the golden set: 0](https://img.shields.io/badge/wrong%20actions%20on%20golden%20set-0-2ea44f)

[What it does](#what-it-can-do) ·
[How it works](#how-it-works) ·
[Safety](#safety-and-privacy) ·
[Results](#how-well-it-works) ·
[Quick start](#quick-start) ·
[Development](#development) ·
[Documents](#documents)

<br>

<img src="documents/assets/vesper-page.png" width="880" alt="The vesper page: a question, its checked answer, and links to why it was done, the receipt and a rating">

<sub>The page on your own machine (<code>vesper ui</code>). Exact arithmetic answered this one, its check passed, and no AI model was involved.</sub>

</div>

<br>

## What vesper is

Most assistants hand every request to a language model and trust what comes back. Vesper works
the other way round. It is **a router over 258 capabilities**: tested tools, actions on your
computer, and short chains of both. A language model is called only when nothing simpler will do.

```text
vesper> what is 17.5% of 2480                      exact arithmetic, no model
vesper> set B3 to 45 in budget.xlsx                shows the change, asks, can be undone
vesper> brief me before my next meeting            calendar, decisions, reminders and mail, cited
vesper> what did I decide about the schema?        your own files, with citations
vesper> is ci passing on owner/repo                GitHub, read only
vesper> every weekday at 8am, is ci passing on owner/repo and tell me only when it changes
vesper> why are B-trees good for databases?        a model answers
vesper> :why                                       why it did what it did
vesper> :undo                                      takes the last change back
```

<table>
<tr>
<td width="33%" valign="top">

**🔍 Done means checked**

Every capability names the checks that test its own result. Your goal is judged separately from
the steps, so vesper says "Partly done" when that is the truth.

</td>
<td width="33%" valign="top">

**↩️ Changes can be undone**

File changes are backed up in an undo journal. What cannot be undone, such as sending mail,
always asks first.

</td>
<td width="33%" valign="top">

**🔒 Private stays private**

One gate reads every message before it reaches a model. Private ones are answered on your
machine, or not at all.

</td>
</tr>
<tr>
<td valign="top">

**⚡ Rules before models**

Rules and a small local model match a request in about 5 ms. If they cannot place it, a larger
model may read it. Two that fit are a question to you, never a guess.

</td>
<td valign="top">

**🧾 Nothing is a black box**

Every request leaves a local record. `:why` shows why it went the way it did, from what was
stored at the time.

</td>
<td valign="top">

**📏 Measured or not shipped**

Ideas that miss their target stay off, and [this page says which](#tried-measured-and-left-off).
Every routing score is kept in the repository.

</td>
</tr>
</table>

## What it can do

| Area | Some of what you can ask for |
|---|---|
| **Files and documents** | Convert, search and organise files. Edit Word and Excel precisely. Compare documents. Draft reports, slides and study notes |
| **Mail and people** | Search and sort Gmail, draft, reply and send. Follow who still owes you an answer |
| **Time** | Google Calendar, reminders by time or place, commitments, meeting briefs, a morning briefing |
| **Web and browser** | Search, read and summarise pages, carry out multi-step browser tasks, watch a page for changes |
| **Apps and Windows** | Open any installed app, click and type by name, Wi-Fi, Bluetooth, volume, brightness |
| **Git and GitHub** | Commit, push, pull requests, reviews, issues, CI logs, releases, a scan for leaked keys |
| **AI engineering** | Kaggle training runs, experiments, datasets, GPU memory estimates, evals for your own LLM apps |
| **Research** | arXiv and Hugging Face search, papers explained, a research radar, source-backed briefs |
| **Your knowledge** | Your files, your past conversations, facts you asked it to keep, a library of books and papers |
| **Learning** | Practice in maths, Python, ML and Telugu, marked by rules or a sandbox, never by a model |
| **Itself** | Notices what it could not do and proposes new tools, which run only after you approve them |

Of the 258, 148 are tools, 79 are actions, 17 are chains of steps and 14 are model steps. You can
ask for 232 of them directly; the other 26 run only inside a larger task.

<details>
<summary><b>Every capability you can ask for</b></summary>

<br>

Written as `family`: what it can do. Together, a family and a name make the id, such as
`fs.organise`.

| Area | Capabilities |
|---|---|
| **Files and documents** | `fs`: make\_folder, organise, search, write\_text<br>`file`: ask<br>`doc`: check\_report, compare, compose, convert<br>`docx`: append\_text, create\_from\_markdown, replace\_text<br>`xlsx`: add\_total, analyze, create, read, reconcile, set\_cell<br>`pptx`: create\_from\_markdown<br>`deck`: compose<br>`pdf`: extract\_text, index\_and\_rename<br>`text`: diff\_and\_merge<br>`image`: ask<br>`notes`: compose<br>`calc`: evaluate<br>`office`: new\_document<br>`humanize`: apply, lint |
| **Mail and people** | `mail`: attach, check\_reply, compose, detach, reply, revise, show\_draft, stop\_reply, track\_reply<br>`gmail`: draft, read, search, send, triage<br>`contacts`: google\_search, lookup<br>`inbox`: add, list<br>`social`: post\_bluesky<br>`telegram`: send\_file |
| **Time** | `calendar`: agenda<br>`gcal`: block\_focus, cancel\_event, create\_event, free\_slots, move\_event<br>`reminders`: cancel, complete, create, from\_mail, list, snooze<br>`commitments`: book, capture, create, decide, list, plan, update<br>`tasks`: sync\_google<br>`meeting`: prepare<br>`briefing`: give |
| **Web and browser** | `web`: fetch\_clean, search, unwatch, watch, watches<br>`browser`: act, open\_result, open\_url, read\_page, recall, search, summarize, tabs\_open, tabs\_save, tabs\_tidy, task<br>`reference`: lookup |
| **Apps and Windows** | `app`: allow, forget, open, search<br>`ui`: click, type\_text<br>`settings`: open<br>`system`: control, power\_status |
| **Git and GitHub** | `git`: branches, commit, commit\_and\_push, diff, log, pull, push, revert, ship, stash, status, switch<br>`gh`: activity, assign, branch\_delete, ci\_cancel, ci\_logs, ci\_rerun, ci\_status, ci\_watch, clone, comment, fork, gist\_create, inbox, issue\_create, issue\_read, issues, labels, pr\_checkout, pr\_create, pr\_merge, pr\_read, pr\_review, pr\_summarize, pr\_update, pull\_requests, release\_create, release\_notes, repo\_create, repo\_info, repos, search, search\_repos, security\_alerts, set\_state, star, workflow\_run, workflows<br>`repo`: secrets\_scan |
| **Code** | `code`: agent\_result, apply\_agent\_changes, context\_bundle, delegate, validate\_agent\_changes<br>`build`: answer, apply, approve, propose, show, start, status, stop<br>`env`: diagnose\_error |
| **AI engineering** | `data`: analyze, convert, inspect, split<br>`ml`: memory\_estimate<br>`hf`: dataset\_info, download, model\_info, search<br>`kaggle`: quota, run, status<br>`experiments`: compare, observe, recipe, register, start<br>`evals`: results |
| **Research** | `arxiv`: search<br>`paper`: download, fetch<br>`research`: brief, digest, follow, topics, unfollow |
| **Knowledge and memory** | `knowledge`: add, add\_paper, list, remove, search, status<br>`corpus`: reindex<br>`memory`: remember<br>`project`: current, decisions, log\_decision, scaffold\_docs, standup, switch |
| **Learning** | `learn`: add\_library, add\_material, add\_paper, adjust, answer, correct, explain, goal, history, plan, practice, progress, schedule |
| **Vesper itself** | `routine`: run<br>`orders`: list, propose, stop<br>`triggers`: demote, disable, enable, list, pause, promote, resume<br>`mode`: current, switch<br>`jobs`: list<br>`gaps`: list<br>`factory`: proposals<br>`models`: list<br>`mcp`: call |

</details>

### Ways in

Every way in uses the same request path, so the checks and the record are the same. What differs
is how much you can approve from there.

| Way in | Start it with | It can approve |
|---|---|---|
| Terminal | `vesper` | Everything |
| Web page, this machine only | `vesper ui` | Everything |
| Tray and hotkey | `vesper tray` | Everything |
| VS Code | `vesper vscode setup` | Everything |
| Voice, with a wake word | `vesper voice` | All but the riskiest |
| Your phone, over your own Tailscale | `vesper remote on` | All but the riskiest |
| Your own Telegram bot | `vesper telegram setup` | All but the riskiest |
| Signal's Note to Self | `vesper signal setup` | All but the riskiest |
| Other AI agents, over MCP | `vesper mcp serve` | Nothing: read-only tools |
| Schedules and triggers | `vesper core start` | Nothing: nobody is there to ask |

The riskiest actions, such as sending mail, posting or pushing code, always ask at the laptop. A
browser extension for Chrome and Edge adds a side panel, and lets vesper read and act on the page
you are on.

<div align="center">

<img src="documents/assets/vesper-phone.png" width="240" alt="The vesper page on a phone, with the same question answered">

<sub>The same page on a phone</sub>

</div>

## How it works

```mermaid
flowchart LR
    A(["Your words"]) --> B{"Does a<br/>capability fit?"}
    B -- "yes" --> C["Show the plan, ask if needed,<br/>run it, check it"]
    B -- "two fit" --> Q["Ask you which,<br/>then the same"]
    B -- "no: a question" --> M["Your files, trusted sources,<br/>then a model"]
    B -- "no: a task" --> W["The wish list"]
    W ~~~ X["  "]:::hide
    classDef hide fill:none,stroke:none
```

When nothing clearly fits, a model may read the request and suggest a capability. What it suggests
is held to the same rules, and asks before it sends, keeps or changes anything. A task vesper
cannot do goes on a wish list, so no model gets to pretend it was done.

Every path ends in the record, and every file change in the undo journal.

### What happens in between

| Stage | What vesper does | Why it is built that way |
|---|---|---|
| **Choosing** | Patterns, then a local embedding model (bge-small, on the CPU), with measured cut-offs | Choosing the wrong action is worse than choosing none |
| **Filling in** | Files, dates and names come from your words. A missing path is a question | A guessed path can destroy a file |
| **Planning** | For a bigger job, a model proposes 2 to 6 steps. Rules check every one and rehearse the plan before you are asked | A model can suggest, but only rules decide what runs |
| **Running** | Reviewed code in its own process. Generated code in a sealed Docker container | Only code a person has read runs on the machine itself |
| **Checking** | Re-reads the file, the calendar or the sent message | A step saying "done" is not evidence |
| **Remembering** | Databases on your own disk, encrypted once you run `vesper store encrypt`, and a command that forgets a request | It is your data |

### The models

| Order | Model | Where it runs | What it may see |
|---|---|---|---|
| 1 | Gemini 3.5 Flash-Lite | Google, free tier | Ordinary requests only |
| 2 | GPT-OSS 120B | Groq, free tier | Ordinary requests only |
| 3 | Qwen3.5 2B | Your machine, through llama.cpp | Anything |
| Optional | A paid model you choose, for "think hard" | Its provider | Ordinary requests only, inside a monthly cap |

Models are fixed to exact versions and changed only on a new measurement. The local one runs
under hard limits on graphics memory, RAM and temperature, and stops itself when it reaches
one.

**Answers from your own material** combine keyword search and meaning search, and cite what they
used. Library passages are shown word for word. When you ask about past conversations, only the
local model reads them.

<details>
<summary><b>More engineering worth a look</b></summary>

<br>

| What | How | Read more |
|---|---|---|
| Tracking where data came from | What a step read outside your machine stays marked, and a later step that would act on it asks first | [information-flow.md](documents/information-flow.md) |
| Forced output shapes | A grammar holds the small model to valid output: usable readings went from 128 to 139 of 139 | [constrained-output.md](documents/constrained-output.md) |
| Prompt reuse | Reusing the shared start of a prompt cut the local model's first word from 2.68 s to 0.44 s | [prefix-reuse.md](documents/prefix-reuse.md) |
| One model per machine | Every vesper process shares one loaded model instead of fighting over the card | [one-model-per-machine.md](documents/one-model-per-machine.md) |
| A safe code interpreter | Model-written pandas runs sealed, after you have seen the code | [code-interpreter.md](documents/code-interpreter.md) |
| Crash recovery | After an interruption it checks what really happened before trying again | [durable-recovery.md](documents/durable-recovery.md) |
| Writing its own tools | Finds a repeated gap, writes a tool and tests, and waits for your approval | [engineer-features.md](documents/engineer-features.md) |

</details>

## Safety and privacy

<div align="center">

<img src="documents/assets/vesper-gate.png" width="820" alt="The confirmation gate: the exact folder it will make, that nothing leaves the laptop, and that undo puts it back">

<sub>The confirmation gate: what will change, what will be sent, and how to take it back</sub>

</div>

<br>

```mermaid
flowchart LR
    W(["Words going<br/>to a model"]) --> G{"Egress gate"}
    G -- "ordinary" --> H["Hosted models"]
    G -- "private" --> L["The local model,<br/>or refused"]
    L ~~~ X["  "]:::hide
    classDef hide fill:none,stroke:none
```

"Private" means identifiers such as card numbers, ID numbers, keys, emails and phone numbers, and
personal matters such as health, money, legal trouble and relationships. When unsure, the gate is
built to say private.

| Promise | How it is kept |
|---|---|
| **Nothing unexpected leaves** | Every model call goes through one function and its gate. Web addresses and other outgoing text are checked too |
| **No silent changes to your files** | Vesper's actions on your files are planned, shown and journalled |
| **Some things always ask** | Sending mail, posting or pushing code cannot be approved by voice, from your phone, by a schedule, or in advance |
| **Pasted text cannot quietly take over** | When pasted words or a model chose the action, vesper asks before it sends, keeps or changes anything |
| **Generated code is untrusted** | It runs in a container with no network, and becomes a tool only when you approve it by typing |
| **Keys are never in files** | They live in Windows Credential Manager, and never reach a trace or a prompt |
| **You can check it** | `vesper ledger verify` shows whether any record was altered. Planted decoys raise an alarm if anything private tries to leave |
| **You can erase it** | `vesper forget --trace ID` removes one request from every store it touched |

**Risky features are off until you type the command.**

<details>
<summary><b>The switches</b></summary>

<br>

| What | Command |
|---|---|
| Start vesper when you sign in | `vesper core startup on` |
| The page from your phone | `vesper remote on` |
| Telegram and Signal | `vesper telegram on`, `vesper signal on` |
| A spoken morning briefing | `vesper briefing morning 08:00` |
| Alerts before calendar events | `vesper google alerts on` |
| Telugu speech | `vesper voice language on te` |
| Interrupting vesper while it talks | `vesper voice interrupt on` |
| Remembering pages you visit | `vesper browser memory on` |
| Safe upkeep while the laptop is idle | `vesper nightshift on` |
| Running likely reads before you ask | `vesper anticipate on` |
| Sending identifiers sealed, with stand-ins | `vesper envelopes on` |
| Decoy identifiers | `vesper canaries plant` |

</details>

## How well it works

Vesper's own tests come with a warning: **a score on a test you wrote is an upper bound**. So here
is the same measure on requests that were not used to tune the rules.

| Choosing what to do | Right | Wrong action |
|---|---|---|
| Golden set: 1,229 requests the rules were developed against | **96.5%** | **0** |
| Fresh set: 107 new requests, many of them look-alikes | **83.2%** | **7 (6.5%)** |

Expect real use to feel closer to the second row. None of those seven could have changed your
files or posted anything without asking first.

| Other measures | Result |
|---|---|
| Automated tests | 10,895 passed, 16 skipped |
| Attack suite: pasted text, files and tools trying to take over | 597 attacks, **0 succeeded** |
| Telegram channel attacks | 65 cases as expected, and all 15 safety rules shown to matter by switching each one off |
| Choosing a capability | 5.3 ms typical, 8.8 ms at the 95th percentile |
| Finding the right library passage in the first five | 96.9% of 96 questions |
| Data questions answered with sandboxed code | 14 and 13 of 15, in two runs |
| Whole workflows with AI models off, some interrupted on purpose | 37 of 105 finished. None was falsely called done, though 3 claims lacked full evidence. No change was made without approval |

Measured on one laptop between 2026-11-09 and 2026-12-11; speeds are on mains power. No attack
succeeding is evidence about those attacks. It does not mean prompt injection is solved.

### Tried, measured and left off

Each of these was built, missed a target set beforehand, and stayed off.

| Idea | What happened |
|---|---|
| [A small model trained to read requests](documents/local-reader.md) | 2 of its 5 picks on fresh requests were wrong. The target was none |
| [A second ranking stage for search](documents/reranking.md) | Best answer first in 64.5% of cases, up from 48.4%, but the target was 65% and it added about 2 s |
| [A second checker for cited answers](documents/entailment-checker.md) | 88.4% of shown sentences correct, against a target of 95% |
| [Hearing when you have finished speaking](documents/end-of-turn.md) | At best 73% of paused requests heard whole. Today's simple rule manages 92% |
| [Picking your voice out of a noisy room](documents/voice-isolation.md) | No better than leaving the sound alone when the other voice was quieter |
| [Faster speech recognition](documents/speech-recognition.md) | Quicker, but less accurate on Indian English, and it once ran the wrong thing |
| [Looser limits on when to act](documents/calibrated-thresholds.md) | Not enough evidence that it would stay safe, so nothing changed |

## Quick start

**You need** Windows 11 and Git. 16 GB of RAM is recommended; a graphics card is optional.
Everything installs inside the project folder, with no administrator rights.

```powershell
git clone https://github.com/eswaroy/vesper.git
cd vesper
.\setup.ps1
```

`setup.ps1` finds Python 3.12 (or offers to install it for you with winget), puts vesper's
packages in `.venv`, then runs `vesper setup`. That fetches the tools and the local model sized
to your machine, each file from a fixed address and checked against its pinned SHA-256 before
use. It shows the plan and asks first. `.\setup.ps1 -Profile minimal` skips the local model.
If PowerShell refuses to run scripts, use
`powershell -ExecutionPolicy Bypass -File .\setup.ps1` (the script never changes that setting).

**Then take the tour**, offline and with no key, in a folder of its own:

```powershell
.venv\Scripts\Activate.ps1
vesper demo
```

<img src="documents/assets/vesper-demo.gif" width="880" alt="vesper demo: an exact answer checked, the decision explained, a change asked about then undone, a cell edit restored byte for byte, a card number kept on the machine, a request it cannot do said plainly, and the receipt">

<sub><code>vesper demo --check --picture documents/assets/vesper-demo.gif</code> drew this from the
tour's own output, on a machine with the minimal profile.</sub>

**Add free keys so it can answer questions.** Get one from
[Google AI Studio](https://aistudio.google.com/apikey) and one from
[Groq](https://console.groq.com/keys). What you type is hidden and goes to Windows Credential
Manager. Without a key, the local model answers.

```powershell
vesper secrets set gemini_api_key
vesper secrets set groq_api_key
```

**Open it:** `vesper ui` for the page, or `vesper` for the prompt. `vesper setup --status` says
what works now and how to add the rest; `.\setup.ps1 -Update` brings a folder up to date.

<details>
<summary><b>By hand, without setup.ps1</b></summary>

<br>

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[tools,desktop]"
.venv\Scripts\vesper.exe setup --plan
.venv\Scripts\vesper.exe setup
```

`vesper setup --profile minimal|standard|full` chooses how much; `--verify` checks every
installed file against its pin again; `--outside` lists what vesper keeps outside this folder.

</details>

### Add the parts you want

| For | Do this |
|---|---|
| Gmail and Google Calendar | Store your own OAuth client as `google_client_id` and `google_client_secret`, then `vesper google auth` |
| Web search | `vesper secrets set tavily_api_key` |
| GitHub | `vesper github setup` walks you through the tokens |
| Converting documents, and voice | `.\setup.ps1 -Profile full` (LibreOffice, speech to text and its packages) |
| Private answers, after a minimal setup | `vesper setup --local-model` (llama.cpp and Qwen3.5 2B, sized to your machine) |
| Voice, beyond speech to text | `pip install -e ".[voice,tts,interrupt]"`, then `vesper voice setup`. The wake-word files are not included |
| Data analysis and self-written tools | Docker Desktop, then `vesper factory setup` and `vesper analysis setup` |
| The browser | `vesper browser setup` |
| VS Code | `vesper vscode setup` |
| Encrypting what vesper stores | `vesper store encrypt`, which first has you save a recovery key |

`vesper health` tests what works on your machine and says what is missing.

<details>
<summary><b>Commands worth knowing</b></summary>

<br>

| Command | What it does |
|---|---|
| `vesper "..." --dry-run` | Shows the plan and changes nothing |
| `vesper trace`, `vesper trace ID --explain` | Recent requests, and why one went the way it did |
| `vesper trace --receipt` | What ran, what changed, what left, and how to undo it |
| `vesper undo --list` | Everything that can be taken back |
| `vesper gaps` | What you asked for that vesper cannot do yet |
| `vesper corpus add PATH` | Index a folder of your files |
| `vesper knowledge add PATH` | Add a book or paper to the library |
| `vesper orders` | Your standing orders, waiting for approval or running |
| `vesper connectors` | What each connected account lets vesper do |
| `vesper cost` | What models cost this month, against the budget |
| `vesper backup run` | Copy the encrypted stores to a folder you chose |
| `vesper scoreboard` | Every quality number, with where it came from |

</details>

## Development

```powershell
.venv\Scripts\python.exe -m pytest        # the whole suite, up to an hour
.venv\Scripts\ruff.exe check .            # lint; some safety rules live here
.venv\Scripts\vesper.exe eval             # the golden set: fails on any new wrong action
.venv\Scripts\vesper.exe eval --attacks   # the attack suite: fails on any breach
```

The suite needs no internet, account, microphone or Docker. On every pull request, CI runs the
lint, capability checks, golden set, attack suite and core safety tests, and it runs the whole
suite weekly.

### Adding a capability

A capability is one YAML file and one Python function, added together. This is
[a real one](src/vesper/capabilities/specs/tools/power_status.yaml), shortened:

```yaml
id: system.power_status
class: TOOL                              # or ACTION, MODEL, COMPOSITE
intent:
  description: Say whether this laptop is on battery, and how much charge is left
  examples: [how much battery do I have left, is my laptop plugged in]
  anti_examples: [how do I improve my battery life, turn on battery saver]
side_effects: NONE                       # what it could change
confirmation: AUTO                       # AUTO, CONFIRM or ALWAYS_CONFIRM
verifier:                                # how the result is proved
  - output_matches_schema
  - power_status_matches_os
handler:
  entrypoint: vesper.capabilities.tools.power:power_status
```

`vesper capabilities check` validates every one. Vesper will not start with a broken capability.

### Design rules

| # | Rule | Meaning |
|---|---|---|
| 1 | Record before you build | Code that leaves no trace does not ship |
| 2 | Checker before router | Nothing is routed to work that cannot be checked |
| 3 | The simplest thing that works | Rules, then small models, then large ones |
| 4 | One contract for everything | Tools, actions, models and chains share one spec format |
| 5 | Keep the common path fast | Nothing that always runs may take over 50 ms or call a chat model |
| 6 | Undo or ask | Every change can be reversed or is confirmed |
| 7 | Generated code is untrusted | Sandboxed, tested, then approved by a person |
| 8 | Measure or do not ship | A behaviour change comes with a number |
| 9 | Self-written code stays at the edge | Vesper may write tools, never its own core |

### Where things are

| Path | What is there |
|---|---|
| `src/vesper/core/` | The request path: resolver, router, executor, planner, voice |
| `src/vesper/capabilities/` | The capabilities: specs and the code behind them |
| `src/vesper/safety/` | The egress and confirmation gates, undo, sandbox, secrets |
| `src/vesper/verify/` | The checks that prove results |
| `src/vesper/memory/` | Traces, your files, conversations, the library |
| `src/vesper/eval/` | Test sets, the attack suite, recorded results |
| `src/vesper/api/`, `cli/` | The web page, the extensions, the command line |
| `src/vesper/factory/`, `triggers/`, `jobs/` | Self-written tools, events, background work |
| `src/vesper/triage/`, `training/` | The embedding model, and models trained from it |
| `documents/` | Designs, decisions and measurements |

## Limitations

- **It is made for one person on one Windows computer.** Setup is one PowerShell script for
  Windows 11; there is no support for other systems.
- **It will not out-think a top model.** Open questions go to free models, with a 2B model as
  the private fallback. The paid option has not been measured.
- **English works best.** Telugu is read by rules, with an optional translator whose results
  have had little review by a native speaker.
- **Some features have not been used for real.** Telegram, Signal, the Android app, changes on
  GitHub and the coding-agent build loop have been tested mainly against stand-ins.
- **Library explanations can be wrong.** In a hand check, 83% to 90% of shown sentences were
  right. Trust the quoted passage over the explanation.

## Documents

| Topic | Start here |
|---|---|
| The whole design | [Complete plan](documents/personal-ai-layer-complete-plan.md) · [Roadmap](documents/world-class-assistant-roadmap.md) · [Current work](documents/top-tier-implementation.md) |
| Safety | [Confirmation gate](documents/confirmation-gate.md) · [Sensitivity gate](documents/sensitivity-gate.md) · [Undo journal](documents/undo-journal.md) · [Task authority](documents/task-authority.md) |
| Proof | [Ledger](documents/ledger.md) · [Canaries](documents/canaries.md) · [Sealed envelopes](documents/envelopes.md) · [Night adversary](documents/night-adversary.md) |
| Your data | [Data lifecycle](documents/data-lifecycle.md) · [Backups](documents/backups.md) · [Conversation memory](documents/conversation-memory.md) |
| Ways in | [The page](documents/ui-frontend-decision.md) · [Browser](documents/browser-extension.md) · [Telegram](documents/telegram-channel.md) · [Phone](documents/phone-continuity.md) · [Voice](documents/voice-languages.md) |
| Work | [GitHub](documents/github-expert.md) · [Meetings](documents/meetings.md) · [Research](documents/research-briefs.md) · [Experiments](documents/reproducible-experiments.md) · [Documents](documents/document-workflows.md) |
| Measurement | [Golden set](documents/golden-set-phase-1.md) · [Scoreboard](documents/scoreboard.md) · [Latency](documents/latency-budgets.md) |

## Contributing and licence

Vesper is a personal project with one maintainer. Issues and pull requests are welcome:
[CONTRIBUTING.md](CONTRIBUTING.md) covers setup, the rules a change must keep, and how to report
a security problem privately. Licensed under [Apache 2.0](LICENSE).
