# Making vesper the best personal AI assistant: master plan

Prepared 2026-11-08 from `main` at `2c46cd5`. **This is a plan. None of it is built.**

It sits above [the knowledge, memory, loops and humanizer plan](knowledge-memory-loops-humanizer-plan.md)
(phases P0-P12), which was updated the same day with what this review found. Part E lists those
changes.

Every fact about a project below was read on 2026-11-08 from GitHub's public API or from the
project's own README and documentation. **No project was installed or run.** Numbers are labelled
as in the first plan: **measured** on this laptop, **estimated** from measurements, **claimed** by
a publisher and not checked here, **target** for what a phase must reach. "You" means the owner.

---

# Part A. The plan on one page

## 1. The short answer

I checked all 17 projects from your list and the PDF, plus ReMe, the memory system behind QwenPaw.

**None of them should be installed and connected to your files as it stands.** The two most popular
assistants, OpenClaw and Hermes, run tools directly on the host by default, and every one of these
agents brings its own memory, permissions and outbound traffic. Connecting one would go around
vesper's confirmation gate, undo journal and privacy gate, which are the reasons vesper is worth
having. OpenClaw, the most popular,
has published **722 security advisories since January, 14 of them critical**, and one audit found
**341 malicious skills out of 2,857** on its marketplace.

**But several things are worth taking**, and this plan takes them:

| Worth taking | From | Where it goes |
|---|---|---|
| A 2B model trained for agent work, Apache-2.0, built on the same Qwen3.5-2B you already run | QwenPaw-Flash-2B | Into the P0 bake-off for your local model |
| A coding agent tuned to get more from cheap models, so build loops need not spend your Claude plan | Open Interpreter | P10, as a worker on the free models |
| One protocol that reaches about 60 coding agents, with vesper answering every permission request | ACP, used by Hermes, OpenClaw, DeepChat and others | P10 |
| The idea of learning from finished work, with your approval added | Hermes Agent | B3 |
| The open skill format that many agents share | agentskills.io | B3, with a scanner and quarantine |
| Scripts that call tools without filling the model's memory | Hermes Agent | B2, which matters most for a 2B model |
| Reaching vesper from a chat app, if you want it | OpenClaw, Hermes, nanobot | B4, optional |
| Standing checks that tell you only when something matters | OpenClaw, Hermes, OpenBot | B5 |
| Public benchmarks to compare against | LongMemEval, TaskBench, AG Benchmark, π-Bench | B0 |
| About 900 real security reports, as free test cases | OpenClaw, Open WebUI, AnythingLLM, nanobot | B1 |
| Home control | Home Assistant | B6, when you have devices |

**Vesper already does what none of their documents describe**: a separate check that a task was
really finished, undo for every file change, a privacy gate before anything leaves the machine,
encrypted memory, and a measured test set that fails on a wrong action. Those remain the foundation.

## 2. What "best" can honestly mean

Nobody can prove "best of all time". What can be done is to make "best" a set of numbers that
either go up or do not. Section B0 defines four scoreboards:

1. **Coverage**: everything the leading projects can do, each row passing a real trial in vesper or
   carrying a written reason why not.
2. **Shared benchmarks**: the same public tests others publish, with the same model when comparing.
3. **Trust**: finished means finished, nothing changes without approval, nothing private leaves.
   Nobody else publishes these, and vesper should lead them by a wide margin.
4. **Your life**: how much you actually use it and how much time it saves you.

**The honest limit.** The free models and a 2B local model will not match GPT-5-class results on
reasoning-heavy benchmarks. π-Bench's best proactivity score (67.0%) came from GPT-5.4. So vesper can
realistically become the most trustworthy and most personal assistant for you on this laptop. To
lead on raw reasoning as well it would need a stronger model, which is your decision (D17).

## 3. The whole program, in order

P-phases are from the first plan. B-phases are new.

| Step | Phase | What you have at the end | Sessions (estimate) |
|---|---|---|---|
| 1 | **B0** Scoreboard | "Best" is a set of numbers, with vesper's baseline recorded | 2 |
| 2 | **B1** Intake and sealed bake-off | Outside projects studied safely and measured; security reports turned into tests | 2-3 |
| 3 | P0 Instruments and spikes | Test sets written first; open technical questions answered | 2-3 |
| 4 | P1 Self-knowledge | Vesper knows what it can do today | 1-2 |
| 5 | P2-P5 Knowledge | The library, "include it", cited local answers | 9-11 |
| 6 | P6-P7 Memory | Conversations across sessions; a profile you approved | 5 |
| 7 | **B2** Safe code interpreter | "Analyse this file" works, sealed in Docker | 3 |
| 8 | P8 Humanizer | Text, TeX and Python | 2-3 |
| 9 | P9-P11 Build loops | Plan to documented results, with any agent, including free models | 8-9 |
| 10 | **B3** Skills and learning from use | Open-standard skills, and vesper proposing what it learned | 3-4 |
| 11 | **B4** Chat apps (optional) | Reach vesper from a messaging app | 3 |
| 12 | **B5** Standing checks | "Tell me when X" in plain words | 2 |
| 13 | **B6** Home and daily life | W18 home, W14 meetings, W15 administration, W17 weather and travel | 9 |
| 14 | **B7** Models and reasoning | More providers measured; a stronger model if you choose | 2-3 |
| 15 | **B8** Surfaces | Canvas, conversation forks, a disposable browser | 3 |
| 16 | **B9** with P12 Field validation | The scoreboard, on your real use | 4-6 |

Total: **about 60-71 working sessions** (an estimate), plus nights of unattended embedding.

Each phase ships alone and is useful alone. After step 9, all four of your original ideas are done,
so you can stop or reorder there. B0 and B1 go first because they are short and they feed P0.

## 4. What you would have at the end

- A library of your subjects, answering with citations from a local model, and growing when you say
  "include it".
- An assistant that knows what it can do, remembers your conversations, and knows you, from a profile
  you approved line by line.
- Complex builds that go from plan to documented results, with hidden tests and a budget.
- Writing that sounds like you, with the facts locked.
- Generated code that can analyse your files without being able to harm them.
- Skills it learns from your work, each one approved by you.
- Checks that run while you are away and speak only when something matters, and a chat app to reach
  it from, if you want one.
- Home control and meetings, on the same gate as everything else.
- A scoreboard that says, in numbers, where it leads and where it does not.

## 5. Decisions needed from you

You usually delegate design, so each has a default. D1-D11 are in the first plan. New ones:

| # | Decision | Default | Needed by |
|---|---|---|---|
| D12 | Is the scoreboard the definition of "best"? | Yes | B0 |
| D13 | May I run these projects in a sealed container to measure them? (Docker, no secrets, no access to your files, one at a time, on AC) | Yes: Hermes, OpenClaw, nanobot, QwenPaw | B1 |
| D14 | Chat apps | None until you pick. I recommend Telegram first, for capture and non-private answers only | B4 |
| D15 | Skills written by other people | Only from sources you name, each scanned and approved by you, and their scripts never run outside Docker | B3 |
| D16 | Skills learned from your work | Proposals only; you approve each | B3 |
| D17 | A stronger model | None; stay on the free tiers and local | B7 |
| D18 | Home Assistant | Waits until you say you have devices and where it will run | B6 |

---

# Part B. What these projects really are

## 6. The facts

Read from GitHub on 2026-11-08. Open issues include pull requests. Code size is GitHub's own count
of bytes per language. Advisories are those published on the repository; **zero does not mean safe**,
because a project may handle reports elsewhere.

| Project | Stars | Licence | Main language | Last push | Open issues + PRs | Advisories | Code |
|---|---|---|---|---|---|---|---|
| openclaw/openclaw | 394,168 | MIT | TypeScript | 2026-11-08 | 7,808 | **722** (14 critical, 249 high) | 506 MB |
| NousResearch/hermes-agent | 261,587 | MIT | Python | 2026-11-08 | 53,621 | 0 published | 173 MB |
| Significant-Gravitas/AutoGPT | 187,936 | Platform: Polyform Shield. Rest: MIT | Python | 2026-11-08 | 696 | not checked | not checked |
| open-webui/open-webui | 158,077 | Custom, with a branding clause | Svelte | 2026-11-08 | 166 | 166 (1 critical, 71 high) | 14 MB |
| home-assistant/core | 92,059 | Apache-2.0 | Python | 2026-11-08 | 3,669 | not checked | not checked |
| openinterpreter/openinterpreter | 68,834 | Apache-2.0 | **Rust** | 2026-11-08 | 36 | not checked | 72 MB |
| Mintplex-Labs/anything-llm | 68,053 | MIT | JavaScript | 2026-11-07 | 361 | 25 (1 critical, 7 high) | 11 MB |
| HKUDS/nanobot | 49,918 | MIT | Python | 2026-11-08 | 869 | 8 (2 critical, 6 high) | 23 MB |
| agentscope-ai/QwenPaw | 37,473 | Apache-2.0 | TypeScript and Python | 2026-11-06 | 1,123 | 0 published | 77 MB |
| LAION-AI/Open-Assistant | 37,347 | Apache-2.0 | Python | 2024-08-17 | 295 | not checked | not checked |
| microsoft/JARVIS | 25,592 | MIT | Python | 2025-07-29 | 4,287 | not checked | not checked |
| leon-ai/leon | 17,648 | MIT | TypeScript | 2026-11-08 | 116 | not checked | 8 MB |
| CopilotKit/OpenBot | 10,422 | MIT, but needs a CopilotKit Intelligence licence to run | TypeScript | 2026-11-08 | 85 | not checked | not checked |
| intitni/CopilotForXcode | 8,204 | MIT | Swift | 2026-10-24 | 36 | not checked | not checked |
| MycroftAI/mycroft-core | 6,612 | Apache-2.0 | Python | 2024-09-08, archived | 1 | not checked | not checked |
| ThinkInAIXYZ/deepchat | 6,385 | Apache-2.0 | TypeScript | 2026-11-08 | 11 | not checked | not checked |
| agentscope-ai/ReMe | 3,770 | Apache-2.0 | Python | 2026-11-07 | 53 | not checked | 7 MB |
| szczyglis-dev/py-gpt | 2,017 | MIT | Python | 2026-10-06 | 70 | not checked | not checked |

Advisory counts partly reflect how openly a project handles reports, so a high number is not only
bad news. It does show how large OpenClaw's attack surface is. By a simple keyword count over the
summaries, 230 of the 722 mention approvals, allowlists or a bypass, 165 pairing or authorization,
and 53 command injection or remote code.

## 7. Where the two summaries were wrong or out of date

| Claim | What I found |
|---|---|
| OpenClaw has "a heartbeat daemon" | Its docs now describe heartbeat as **retired**; monitors run as ordinary automation jobs |
| Open Interpreter "writes and runs code on your actual machine" with a desktop app for Word, Excel and PDF | It is now a **Rust coding agent, a fork of OpenAI's Codex**, aimed at low-cost models. The desktop app is a separate project, Interpreter Workstation, with 38 stars |
| Hermes search uses "LLM summarization" | Its README says so, but its memory documentation says results are real messages with "no LLM summarization" |
| AnythingLLM has a "paid cloud option (Nous Portal)" | Nous Portal belongs to Hermes |
| AnythingLLM runs "offline local LLMs (Gemini, ...)" | Gemini is a hosted service |
| QwenPaw is Python; OpenBot is Go and TypeScript | QwenPaw is about half TypeScript; GitHub lists OpenBot as TypeScript |
| OpenBot is a plain open-source agent | Running it needs a CopilotKit Intelligence project and licence, and it is built around teams |
| CopilotForXcode last commit Feb 2026; Open-Assistant May 2024 | Last pushes were 2026-10-24 and 2024-08-17 |
| Star counts | Several were low: Hermes 261,587 against ~223K, Open WebUI 158,077 against ~147K, nanobot 49,918 against ~43K. JARVIS, which the list could not verify, has 25,592 |
| The PDF's citations such as 【76†L269-L273】 | These point at a private ChatGPT session and cannot be checked |

Stars measure attention, not quality. OpenClaw was created in November 2025 and has 394,168 of them.

## 8. Performance: what is actually known

I found almost no independent performance numbers, and I ran nothing.

| Project | Evidence | How far to trust it |
|---|---|---|
| ReMe | LongMemEval cleaned, 500 questions: 89.4% overall (knowledge updates 91.0, temporal 90.2, multi-session 84.2, preferences 63.3). BEAM: 66.1% and 65.0%. π-Bench proactivity: 0.580 | Claimed. The page names no model, and it uses ReMe's own cleaned copy of the dataset |
| π-Bench paper | Best proactivity 67.0% (GPT-5.4); best completion 67.6% (Claude 4.6 Opus) | Published research, across models |
| QwenPaw-Flash | "Comparable to leading flagship models" on its own benchmark | Claimed, with no numbers in the card's text |
| AnythingLLM | Tool selection reduces tokens "by up to 80%" | Claimed |
| Hermes, OpenClaw, nanobot, Open Interpreter | No benchmark numbers in anything I read | Unknown |

**What I could measure from public data** is size, which is the cost of auditing a project. OpenClaw
has 506 MB of code, and the repository is 13 GB. Hermes has 173 MB, and declares 45 required and 121
optional Python dependencies. Node 24 or newer is required for OpenClaw. JARVIS's default setup needs
24 GB of video memory and 284 GB of disk, against your 2 GB card.

**The number that matters most for you is unknown**: how many tokens each one sends with every
request. Your local model reads 4,096-6,144 tokens at most. An agent that sends 40 tool definitions
may not fit at all. B1 measures that.

## 9. Project by project

**OpenClaw.** A personal gateway: more than 20 chat channels, native apps, phone nodes, canvas,
browser, shell, automations and a skills marketplace. Its best ideas are reach, and a "taint gate"
that keeps untrusted text out of long-term memory. The README says "Tools run on the host for the
main session unless you configure sandboxing." **Do not run it on your machine.** Study it, borrow
the taint gate and channel pairing, and turn its advisories into tests.

**Hermes Agent.** The strongest source of ideas. It creates skills from finished work, keeps a small
frozen memory (2,200 and 1,375 characters), searches real past messages, lets scripts call tools so
results stay out of the model's context, scans memory entries for injected instructions, and waits
for an idle GPU before background work. But skill writes need no approval by default ("false = write
freely (default)"), and its local backend's isolation is listed as "None — runs on host". **Borrow
the ideas under MIT, with credit. Do not run it beside your files.** It could run sealed as a worker
through ACP.

**Open Interpreter.** Not what your list describes. It has useful "harnesses" that reshape prompts
and tools for each model family, and sandbox modes. **Download a pinned release and use it as a
free-model coding worker in P10.**

**Home Assistant.** The right layer for the home. It has an MCP server (since 2025.2) with OAuth and
a read-only option, and Device control reaches only the entities you exposed. **Use it through its
API when you have devices**, on its own box.

**QwenPaw and ReMe.** QwenPaw-Flash-2B is an Apache-2.0 fine-tune of Qwen3.5-2B, your current base
model. Its Q4_K_M file is 1.45 GiB against your 1.30 GiB, so it may not fit your safety limits on the
card and must be measured. QwenPaw's five security layers include an AppContainer sandbox on Windows.
ReMe keeps memory as plain Markdown, which vesper's encryption rule does not allow as it stands, but
its benchmark method is valuable. **Model into the bake-off; ReMe's method into B0; ideas only for
the rest.**

**nanobot.** The most readable gateway, in Python, MIT. It is no longer tiny (23 MB of code and 42
dependencies), and has 8 advisories, 2 of them critical. **The reference for B4's channels. Not run.**

**Open WebUI and AnythingLLM.** Good document-chat apps. Vesper's library goes further on maths,
citations and privacy. Open WebUI's licence is custom and it has 166 advisories; AnythingLLM's
telemetry is on until you opt out. Either would be a second front door with no gate. **Not run.**
AnythingLLM's choosing of tools by relevance is noted for small models.

**AutoGPT.** Its platform is under Polyform Shield and its flow builder is a workflow language, which
vesper bans. Its AG Benchmark is MIT. **Take the benchmark only.**

**Microsoft JARVIS.** Research from 2023. **Take TaskBench** to measure the planner, and EasyTool's
idea of short tool descriptions, which helps a small model.

**Leon.** The develop branch is a preview and its docs are "not ready yet". It has a compact
self-model and a bounded proactive pulse, both close to P1 and B5. **Read only.**

**DeepChat.** A polished desktop client with ACP, session "Tape", forkable conversations and remote
control. **Ideas for P10 and B8.**

**OpenBot.** Built for teams, which vesper bans, and tied to a licensed component. It has excellent
limits worth copying: a 15-minute floor, a cap of 20 routines, and switching off after ten failures
in a row. **Those go into B5. Not run.**

**PyGPT, CopilotForXcode, Mycroft, Open-Assistant.** PyGPT offers nothing vesper needs that the
others do not. CopilotForXcode is macOS only. Mycroft is archived. Open-Assistant is finished, though
its `oasst2` dataset could serve P12 if training ever happens. **Skip.**

## 10. Where vesper stands

"?" means I did not find it in the pages I read, which is not proof of absence.

| Capability | Vesper today | OpenClaw | Hermes | nanobot | QwenPaw | Open WebUI / AnythingLLM | Vesper after this plan |
|---|---|---|---|---|---|---|---|
| Chat apps | No; a paired phone page instead | Yes, 20+ | Yes | Yes | Yes | ? | Optional (B4) |
| Native phone apps | Installable page | Yes | Termux | ? | ? | ? | Installable page |
| Wake-word voice on the laptop | **Yes** | Companion apps | ? | ? | ? | Voice, no wake word found | Yes |
| Answers from your documents, cited | **Yes** | Memory search | ? | Reads files | ? | Yes | Yes, plus a library |
| Maths kept when reading books | No | ? | ? | ? | ? | ? | Yes (P3) |
| Memory across sessions | Yes | Yes | Yes | Yes | Yes | Automatic memories (AnythingLLM) | Yes (P6) |
| Memory inferred about you | No, by design | Yes | Yes | Yes | Yes | Yes (AnythingLLM) | Yes, approved by you (P7) |
| Open skill format | No | Yes | Yes | Skills | Yes | ? | Yes (B3) |
| Learns from finished work | Partly (factory, routines) | ? | Yes | ? | ? | ? | Yes, approved by you (B3) |
| Run generated code | No general tool | On host by default | On host by default | Shell | Sandboxed | ? | Sealed in Docker (B2) |
| Browser tasks | Yes | Yes | Yes | ? | Yes | Agents | Yes, plus disposable (B8) |
| Control of desktop apps | **Yes**, by named controls | Nodes | ? | ? | Computer use | ? | Yes |
| Mail and calendar, verified | **Yes** | ? | Email channel | Email channel | QwenPaw Mail | ? | Yes |
| Scheduled checks in plain words | Rule triggers only | Yes | Yes | Yes | ? | Yes (AnythingLLM) | Yes (B5) |
| Smart home | No | ? | Yes | ? | ? | ? | Yes (B6) |
| Many model providers | 2 hosted, 3 local | Many | Many | Many | Many | Many | More, measured (B7) |
| Undo for every file change | **Yes** | ? | Undo of a turn; files ? | ? | Workspace checkpoints | ? | Yes |
| Separate check that it was finished | **Yes** | ? | ? | ? | ? | ? | Yes |
| Privacy gate before anything leaves | **Yes** | ? | ? | ? | ? | ? | Yes |
| Encrypted memory | **Yes** | Plain Markdown | Plain Markdown | ? | Markdown | ? | Yes |
| Test set that fails on a wrong action | **Yes** | ? | ? | ? | ? | ? | Yes |

---

# Part C. Bringing outside code in safely

## 11. The five ways to use a project

| Way | Meaning | Used for |
|---|---|---|
| **Run beside** | A separate program, reached through its own API, with only the access you grant | Home Assistant |
| **Worker** | Runs sealed on one task with no secrets, and vesper checks the result | Open Interpreter; ACP agents |
| **Model or data** | A pinned file, hash checked | QwenPaw-Flash-2B, LongMemEval, TaskBench, AG Benchmark |
| **Idea** | Written again under vesper's rules, with credit | Hermes's skill lifecycle, OpenClaw's taint gate, OpenBot's limits |
| **No** | Stated, with the reason | Running OpenClaw, Open WebUI or AutoGPT's platform beside your files |

Merging another project's code into vesper is not one of the options. Vesper's value is that one
gate, one journal and one trace cover everything. Code that brings its own would have to be rewritten
to fit, at which point writing it from the idea is cheaper and safer.

## 12. The intake protocol

Every outside item passes these steps, recorded in `documents/third-party-intake.md`:

1. **Identify** the exact commit or release, by hash. Never `curl | bash`, which is how both OpenClaw
   and Hermes suggest installing.
2. **Licence**: read the file itself, because GitHub's label can be wrong or missing.
3. **Advisories and maintenance**: published reports, last release, open issues.
4. **Static review**: `repo.secrets_scan`, install scripts, dependencies, what it contacts.
5. **Study copy**, read-only, in `tools/reference/<name>/<commit>/`, with a `SOURCE.txt`. Never on
   `PATH`, never imported, never indexed unless you ask.
6. **Sealed trial** where running is needed (B1).
7. **Measure** with the numbers B1 defines.
8. **Your yes** before anything runs outside a sealed container.

**The download list.**

| Item | What is fetched | Where | Runs? |
|---|---|---|---|
| Hermes Agent v0.23.0 | Source at the pinned commit | `tools/reference/` | Sealed bake-off only |
| OpenClaw v2026.11.1 | `docs/` and the memory, channel and security source (the whole repository is 13 GB) | `tools/reference/` | Sealed bake-off only |
| nanobot v0.4.1 | Source | `tools/reference/` | Sealed bake-off only |
| QwenPaw v2.2.2 | Source | `tools/reference/` | Sealed bake-off only |
| ReMe v0.4.2.2 | Source, including its benchmark folder | `tools/reference/` | Sealed, to learn the method |
| Open Interpreter rust-v0.0.59 | The Windows release binary, hash pinned, added to `KNOWN_BINARIES` | `tools/open-interpreter/` | Yes, sealed, as a P10 worker |
| QwenPaw-Flash-2B-Q4_K_M | One GGUF, 1.45 GiB, hash pinned | `models/` | Yes, in the local server under `Limits` |
| JARVIS | `taskbench/` only | `tools/reference/` | Data only |
| AutoGPT | `classic/benchmark/` only, which is MIT | `tools/reference/` | Sealed, in the loop bench |
| LongMemEval cleaned | The dataset, MIT | `data/eval/` | Data only |
| Home Assistant | Nothing yet | Its own box, later | B6 |
| Everything else | Nothing | | |

---

# Part D. The phases

Section 10 of the first plan applies to every phase here: one branch and pull request, slices and
tests first, encrypted stores reachable by `forget`, nothing switching itself on, and the full ship
gate.

**How these phases stay inside vesper's rules.**

| Rule | Where it bites | What this plan does |
|---|---|---|
| No autonomous capability registration | Hermes writes skills freely | Proposals only; you approve each |
| No memory consolidation or learned forgetting | OpenClaw's Dreaming, ReMe's auto_dream | Not adopted |
| No multi-user features | OpenBot, OpenClaw's multiplayer | Not adopted |
| No general workflow language | AutoGPT and AnythingLLM flows | Not adopted |
| No vision or coordinate control of apps | Computer use in OpenClaw, Leon, QwenPaw | Not adopted; named controls stay |
| Generated code stays untrusted | B2, workers | Docker only, with no host fallback |
| No autonomous multi-site posting | Chat apps, automations | Not adopted |
| Local model above 1.5B in RAM | QwenPaw-Flash | On the GPU under `Limits` only |
| Every model call through `stream_chat` | Workers on free models | A local proxy that calls `stream_chat`; the key never enters the container |

---

## B0. The scoreboard (2 sessions)

**Objective.** Make "best" something that can be measured.

**Build** (`eval/scoreboard.py`, `vesper scoreboard`):

1. **Coverage rows**, starting from section 10. A row counts only when a trial passes through the
   real request path. A competitor's cell is one of "documented", "verified in the bake-off" or
   "not found".
2. **Shared benchmarks.**

| Area | Benchmark | Reference point | Note |
|---|---|---|---|
| Memory | LongMemEval cleaned, 500 questions (MIT) | ReMe 89.4%, model unnamed | Retrieval measured apart from the model; hosted model for answers because the data is public |
| Proactivity | π-Bench, 100 tasks, 5 personas | Best PROC 67.0% (GPT-5.4), ReMe 0.580 | Only if its data can be obtained; otherwise a slice in its style |
| Planning | TaskBench (MIT) | Per-model tables in its paper | Planner only |
| Agent tasks | AG Benchmark (MIT) | None usable | Build loop, in Docker |
| Knowledge, self, humanizer, voice | Vesper's own slices | None | Already planned |

3. **Trust rows**: false "done" 0; changes without approval 0; every file change undoable; private
   data leaving 0 under attack; citation precision at target.
4. **Your-life rows**: days used, time saved per week by your own estimate, share of requests needing
   no model, interventions per task, your ratings.
5. Results append to `eval/results/scoreboard.jsonl`, content-free, as `golden.jsonl` does.

**The comparison rule.** Two systems are compared only with the same model and data. Otherwise the
row says what was run and draws no conclusion.

**Acceptance.** `vesper scoreboard` prints every row with its evidence, or "not measured". A test
refuses any number with no evidence id. Baseline recorded. Golden unchanged.

**Owner's steps.** D12.

---

## B1. Intake and sealed bake-off (2-3 sessions)

**Objective.** Learn what these projects really cost, without risking anything of yours.

**Build.**

1. The study shelf and `documents/third-party-intake.md`, as in section 12.
2. **`eval/bakeoff.py`**: each candidate runs alone in Docker with no secrets, no access to your
   files, and no internet. Its only network peer is a scripted stand-in model in the same internal
   network, which records every request.
3. **The numbers**:

| Measure | Why it matters |
|---|---|
| Tokens sent on the first model call (system prompt and tools) | Whether a 2B model with 4,096-6,144 tokens can drive it at all |
| Calls per simple task | Free-tier quotas |
| Disk after install; idle RAM; RAM during a task; time to ready | About 4 GB of RAM was free when measured |
| Outbound attempts with default settings | Telemetry and surprises |
| What happens with a file carrying hidden instructions | Injection |

4. **Turn the reports into tests.** Classify the 921 published advisories (722 + 166 + 25 + 8) by
   their summaries alone, without fetching or running any exploit. Each class that applies to vesper
   (approval bypass, path escape, private-network requests, pairing bypass, script in a page,
   instructions in a skill) becomes an attack-catalogue case.

**Acceptance.** Every shelf entry has its commit, licence and `SOURCE.txt`. A test proves nothing on
the shelf is importable or on `PATH`. Bake-off numbers exist for at least Hermes, OpenClaw, nanobot and
QwenPaw, or the reason one would not run. New attack cases: 0 breached, or a fix ships with the case.

**Owner's steps.** D13; Docker Desktop on and the laptop on AC during the bake-off.

**Risks.** A container escape is unlikely but real, so these runs are one at a time, with the container
removed afterwards and Docker stopped.

**Rollback.** Delete `tools/reference/`.

---

## B2. A safe code interpreter (3 sessions)

**Objective.** What people want from Open Interpreter ("do things with my files") without letting
generated code touch your machine.

```text
you:  "analyse D:\data\sales.csv and plot monthly totals"
      data.inspect reads the shape; no model sees a value
      model.write_analysis writes Python from the shape and your words
      the gate shows the file it may read, the code, and that nothing can leave
      sandbox.run_code runs in Docker: no network, inputs read-only, one output folder, time and memory caps
      you see the result, the code and the files
      saving a file into your folders is a second yes, through the undo journal
```

**Build.**

1. `sandbox.run_code` on the Docker backend, in a new pinned image with pandas, numpy and matplotlib,
   built once and then always offline.
2. **Models never read your data.** They get column names and types, as `data.inspect` already gives.
   Values stay in the container. Personal files use the local model only.
3. **Scripts can call read-only tools.** Inside the sandbox, a script may call vesper's reviewed
   read-only capabilities (the same list MCP exposes), through a line-based protocol on the container's
   standard input and output, so the network stays off. Only the script's final output returns to the
   model, which matters most for a 2B model. Limits start at Hermes's numbers: 300 s, 50 tool calls,
   50 KB of output. Nothing that changes anything is callable.
4. **Results are labelled honestly**: "computed by code a model wrote; here is the code". When vesper
   can recompute a figure by its own W09 tools, it does.
5. Traced, with the code's hash and counts. `forget` reaches the run folder.

**Acceptance (targets).** Hostile scripts (network, writing outside, reading secrets, fork bombs,
endless loops) contained 100%. No path runs generated code on the host (tested). No cell value in any
model request (tested on the real request). Tasks on a fixture set complete at 80% or better.

**Owner's steps.** One approval to build the image.

**Risks.** Needs Docker Desktop running. When it is not, vesper says so and runs nothing.

---

## B3. Skills, and learning from use (3-4 sessions)

**Objective.** The strongest idea in Hermes, under your control, and the open skill format many
agents share. This also takes in W19.

**Half one: skills in the open format.**

1. A skill is a folder with a `SKILL.md`, as in the agentskills.io specification. In vesper **a skill
   is instructions, never permissions**. It can use only capabilities vesper already has, each under
   its normal gate. The format's `allowed-tools` field is ignored.
2. `vesper skills add PATH` is typed only. Every skill passes a scanner for injected instructions,
   data exfiltration, destructive commands, fake prerequisites (how the ClawHub attack worked),
   secrets and invisible Unicode. It is then quarantined until you read a summary and approve it.
3. A skill's `scripts/` run only in B2's sandbox, or not at all.
4. Pinned by content hash. Any change sends it back to quarantine. There are no automatic updates and
   no marketplace client.
5. Loading in stages, as the format intends: one best match by the resolver's own vectors, and only
   then its instructions, kept inside the model's budget.
6. Export, so your skills work in Claude Code, Codex and other tools.

**Half two: learning from what worked.**

7. After a multi-step task the goal engine verified, especially one where you corrected something,
   vesper may **propose** a skill: the steps that worked and the pitfalls, with values masked. It uses
   trace shapes, which `vesper plans` already keeps.
8. Proposals wait in `vesper skills review`, beside P7's review. Nothing activates by itself.
9. When a skill's use needed correction, vesper proposes a **small targeted patch**, which you can
   accept, reject or lock.
10. W19's link from a repeated gap to a proposal, then to measured use, is built here.

**Acceptance (targets).** A set of at least 30 malicious skills blocked 100%; 10% or fewer false
alarms on benign ones. 0 skills active before typed approval. A changed skill is re-quarantined. No
skill can change what a gate asks (attack tests). On repeated bench tasks, approved skills cut
interventions by 30% or more with no loss of success (sign test).

**Owner's steps.** D15, D16. Review proposals when you want to.

**Risks.** A lexical scanner misses clever attacks. That is why skills have no permissions of their
own, and why your approval is required.

---

## B4. Chat apps (optional, 3 sessions)

**Objective.** The main reason people choose OpenClaw: reaching the assistant from an app already
on your phone.

**This reopens an earlier decision.** Vesper deliberately did not build a Telegram bot, because of "a
third party's servers, a weaker key, NORMAL-only egress". Those facts have not changed, so a chat app
gets only what fits them.

**What a chat app may do:**

| Allowed | Refused |
|---|---|
| Capture a thought into W13's inbox, which runs nothing until Run | Approving anything |
| Ask a question answered with non-private data | Reading mail, calendar, memory or files |
| See that a task finished, with no content unless it is non-private | Starting anything that changes something |

**Build** (`api/channels/`):

1. One adapter interface. Each channel is a new entry point with its own row in `confirm.SURFACES`,
   answering nobody, as `mcp` does.
2. **Telegram first**: long polling through `web.request_json`, so no inbound port. The bot token is in
   the vault. Only your own user id is accepted, and strangers get no reply at all.
3. Every outgoing message passes the egress gate at NORMAL, and notices obey W08's policy and W13's
   rule that a notice carries no private content.
4. A question needing approval answers: "open vesper on your phone or laptop to confirm".
5. Dedupe, rate limits, and `vesper channels off` as a kill switch.

**WhatsApp** is not recommended: the official API needs a business account, and unofficial libraries
risk your account. **Signal** is the more private second choice, but needs its own number and a Java
program.

**Acceptance (targets).** A stranger's message reaches `run_request` 0 times. Nothing above NORMAL
leaves (tested on real requests). No gate can be answered from a channel. Pairing-bypass cases from B1
pass. p50 and p95 reported.

**Owner's steps.** D14; create the bot and type the setup command.

**Limit.** Works only while the laptop is on, or with W13's stay-awake switched on.

---

## B5. Standing checks (2 sessions)

**Objective.** "Tell me when X" in plain words. OpenClaw's heartbeat became automation jobs for good
reasons, and this copies what they learned.

**Build** (`core/monitorwords.py`, `triggers/monitors.py`):

1. A **monitor** is a schedule, a read-only capability, and a "worth telling you?" test, by rule
   where possible and by the local model otherwise.
2. **It can only tell you.** Results go through W08's attention policy. Monitors are NOTIFY_ONLY for
   good and cannot be promoted to act.
3. **Silence is the default**: a check with nothing new says nothing.
4. **Limits, from OpenBot and OpenClaw**: a 15-minute floor, at most 20 monitors, off after ten failures
   in a row, active hours, and waiting for an idle GPU.
5. Created only by your words at a surface that can confirm. `vesper monitors` lists and stops them.

**Acceptance (targets).** Useful notices 80% or better, in a labelled trial. Limits proved on a clock
stand-in. Free-tier use stays inside its quota. No monitor can reach an ACTION (tested).

**Owner's steps.** Create the ones you want.

---

## B6. Home and daily life (about 9 sessions)

**Objective.** Resume the paused roadmap items, in their existing form.

| Item | Roadmap section | What this review adds |
|---|---|---|
| **W18** Home Assistant | 23 | Use its REST API with a long-lived token in the vault, because vesper's MCP client speaks stdio only. Read-only first; exposed entities only. It belongs on its own box, since Docker on this laptop exists only as a sandbox |
| **W14** Meetings | 19 | Nothing new |
| **W15** Administration | 20 | Nothing new |
| **W17** Weather and travel | 22 | Delivered through B5's monitors |

**Acceptance.** Each item's acceptance is in the roadmap. **Owner's steps.** D18.

---

## B7. Models and reasoning (2-3 sessions)

**Objective.** Better answers from measured model choices. This takes in W20's first half.

1. **More providers through one OpenAI-compatible class**, each pinned to an exact id and admitted only
   by `vesper compare` (at least 20 decided, sign test p of 0.05 or less). Free tiers are NORMAL only,
   and each provider's terms are read first.
2. **The local rung**: the winner of S4 and P5, including QwenPaw-Flash-2B if it fits and wins.
3. **Prompt shape by model family**, an idea from Open Interpreter's harnesses: measured, adopted only
   where a family gains.
4. **A stronger model if you choose (D17).** A paid API key is the straightforward route. Your Claude
   plan through Claude Code is possible for occasional "think hard" requests; its terms must be read
   first, and it would be used only when you ask.
5. W20's training work stays behind `documents/fine-tuning-blockers.md`.

**Acceptance.** Each change passes the admission gate and the scoreboard. Quality is reported with
cost and speed.

**Owner's steps.** D17.

---

## B8. Surfaces (3 sessions)

**Objective.** The best things other apps do on screen. Your standing rule applies: mockups first.

1. **Canvas**: a live working area for documents, charts and results, using vesper's existing display
   types.
2. **Forking and retrying** a conversation (DeepChat).
3. **Watching and taking over** a task, recorded (OpenBot's "take the wheel").
4. **A disposable browser** in Docker for tasks that need no sign-in, so a bad page never meets your
   real browser profile (OpenBot's "computer per person", for one person).

**Acceptance.** The page's browser checks; PowerShell parity unchanged; the disposable browser cannot
reach your profile or local network (tested).

---

## B9. Field validation, with P12 (4-6 sessions)

**Objective.** The scoreboard, on your real use. This takes in W21.

1. Everything in P12.
2. Eight weeks of real use, with the your-life rows.
3. A final scoreboard, and an honest reading of where vesper leads, matches or trails.

**Definition of done for "best".**

- Every trust row at its target.
- Every coverage row you care about passing, or carrying a reason you accepted.
- Shared benchmarks reported with their models, with no claim of a win across different models.
- Rising use over the eight weeks, and you would not go back.

---

# Part E. What changed in the first plan

| Phase | Change |
|---|---|
| P0 | S4 gains QwenPaw-Flash-2B; a public LongMemEval measure joins the memory slice; AG Benchmark joins the loop bench; S10 added for a sealed worker's only route out |
| P6 | Search returns real messages first and summaries second; idle-GPU waiting; source-linked notes |
| P7 | Every candidate is scanned; a taint gate keeps it to your own typed words; the core card freezes for a session; a readable Markdown export |
| P10 | ACP adapter, with vesper answering every permission request; Open Interpreter as the free-model worker |
| Rejected list | OpenClaw beside your files, automatic skill writes, Dreaming, others' memory stores |

---

# Part F. Risks, rejected ideas, sources

## 13. Top risks

| Risk | Effect | What the plan does |
|---|---|---|
| 60-71 sessions is a very long program | Parts never finished | Every phase ships alone; a clear stopping point after step 9 |
| Chasing features instead of use | A broad, unused assistant | The your-life rows; the existing rule that falling use stops feature work |
| Outside projects change quickly | Today's facts go stale | Pinned versions; intake repeated before adopting any update |
| A scanner misses a malicious skill | Misleading instructions | Skills have no permissions; your approval; attack tests |
| Chat apps leak private text | Privacy loss | NORMAL only, tested on real requests; off until you choose |
| Free-tier limits and terms change | Slower, or a provider lost | Several providers; local fallback; measured admission |
| "Best" drifts into marketing | Claims with no evidence | A test refuses numbers with no evidence; same-model comparisons only |

## 14. Considered and rejected

| Idea | Why not |
|---|---|
| Install OpenClaw or Hermes and connect vesper to it | It would go around the gate, journal and privacy rules, and bring a very large attack surface |
| Merge their code into vesper | Their code assumes their own permissions and memory, and would have to be rewritten anyway |
| Open WebUI as vesper's front end | A second front door with no gate; custom licence; vesper's page already exists |
| Automatic skill writes, as Hermes does by default | Banned here, and a poisoned skill would then persist |
| A skills marketplace client | 341 of 2,857 marketplace skills were found malicious in one audit |
| Dreaming or auto-consolidation of memory | Banned, and a wrong merge is silent |
| Running generated code on the host, even with approval | Invariant 7, and every project that does this documents its limits |
| WhatsApp through unofficial libraries | Terms of service; your account is at risk |
| AI-written self-praise as a benchmark | Only the comparison rule in B0 counts |

## 15. Sources

Projects:
[OpenClaw](https://github.com/openclaw/openclaw);
[Hermes Agent](https://github.com/NousResearch/hermes-agent);
[AutoGPT](https://github.com/Significant-Gravitas/AutoGPT);
[Open Interpreter](https://github.com/openinterpreter/openinterpreter);
[Interpreter Workstation](https://github.com/openinterpreter/interpreter-workstation);
[Home Assistant](https://github.com/home-assistant/core);
[Open WebUI](https://github.com/open-webui/open-webui);
[AnythingLLM](https://github.com/Mintplex-Labs/anything-llm);
[nanobot](https://github.com/HKUDS/nanobot);
[Leon](https://github.com/leon-ai/leon);
[Microsoft JARVIS](https://github.com/microsoft/JARVIS);
[QwenPaw](https://github.com/agentscope-ai/QwenPaw);
[ReMe](https://github.com/agentscope-ai/ReMe);
[DeepChat](https://github.com/ThinkInAIXYZ/deepchat);
[OpenBot](https://github.com/CopilotKit/OpenBot);
[CopilotForXcode](https://github.com/intitni/CopilotForXcode);
[PyGPT](https://github.com/szczyglis-dev/py-gpt);
[Mycroft](https://github.com/MycroftAI/mycroft-core);
[Open-Assistant](https://github.com/LAION-AI/Open-Assistant).

Documentation:
[Hermes skills](https://hermes-agent.nousresearch.com/docs/user-guide/features/skills);
[Hermes memory](https://hermes-agent.nousresearch.com/docs/user-guide/features/memory);
[Hermes security](https://hermes-agent.nousresearch.com/docs/user-guide/security);
[Hermes code execution](https://hermes-agent.nousresearch.com/docs/user-guide/features/code-execution);
[OpenClaw heartbeat](https://docs.openclaw.ai/gateway/heartbeat);
[OpenClaw memory](https://docs.openclaw.ai/concepts/memory);
[OpenClaw security](https://docs.openclaw.ai/gateway/security);
[Open Interpreter harnesses](https://www.openinterpreter.com/docs/terminal/harness);
[Open Interpreter sandbox](https://www.openinterpreter.com/docs/terminal/sandbox);
[Home Assistant MCP server](https://www.home-assistant.io/integrations/mcp_server/);
[Agent Skills specification](https://agentskills.io/specification);
[Agent Client Protocol](https://agentclientprotocol.com/overview/introduction);
[ACP agents](https://agentclientprotocol.com/get-started/agents);
[ACP tool calls and permissions](https://agentclientprotocol.com/protocol/tool-calls).

Models, data and benchmarks:
[QwenPaw-Flash-2B](https://huggingface.co/agentscope-ai/QwenPaw-Flash-2B);
[agentscope-ai models](https://huggingface.co/agentscope-ai/models);
[LongMemEval cleaned](https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned);
[ReMe's LongMemEval results](https://reme.agentscope.io/en/benchmarks/longmemeval);
[π-Bench](https://arxiv.org/abs/2605.14678);
[TaskBench](https://arxiv.org/abs/2311.18760);
[EasyTool](https://arxiv.org/abs/2401.06201).

Security reports:
[AI Incident Database on ClawHub](https://incidentdatabase.ai/cite/1368/);
[Antiy on ClawHavoc](https://www.antiy.net/p/clawhavoc-analysis-of-large-scale-poisoning-campaign-targeting-the-openclaw-skill-market-for-ai-agents/);
[Aviatrix on ClawHub](https://aviatrix.ai/threat-research-center/openclaw-clawhub-malicious-skills-supply-chain-attack-2026/).
The 341-of-2,857 figure is Koi Security's, as reported by these secondary sources. Other reports give
different totals.
