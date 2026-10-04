# Vesper — Working Build Plan

**Companion to** `personal-ai-layer-complete-plan.md` (the reference design).
This is the *execution* document: what to do, in what order, and how you know you can move on.

**Budget:** 10–15 hrs/week · **Horizon:** 12 months · **Fork point:** Week 23

---

## Part A — What I changed, and why

The reference plan is sound. Its phase *order* is correct and I have not reordered the spine: trace store first, verifier before router, twelve capabilities not fifty, undo journal before actions, tool coverage as the headline metric. Those are the right calls and the reasoning behind them holds up.

Eight corrections, each traced to a specific tension inside the plan itself.

> **Status: all eight applied** to `personal-ai-layer-complete-plan.md` as Revision 2 (2026-09-15), marked *(rev 2)* in the text. The **Found** notes below describe the plan *before* that revision — they are kept as the reasoning record.

### A1. The golden set arrives 20 weeks too late — the biggest internal contradiction

**Found:** §36 first mentions the golden set and eval harness in **Phase 6, week 20**. But invariant 8 says *"no change lands without a golden-set number,"* and Phase 3's exit criterion is *"the system chooses **correctly** between tool, action and model."*

You cannot evaluate "correctly" without a reference. As written, weeks 1–20 are spent making routing and threshold decisions that the project's own constitution forbids shipping unmeasured.

**Fix:** A **50-request golden set + a trivial eval runner lands in Phase 1**, built from bootstrap traces you already have. It grows to 200–400 in Phase 6. Phase 6 stops being "build measurement from scratch" and becomes "full stratified set, replay harness, and the tool-coverage fork."

Cost: about half a day in Phase 1. It buys you the ability to honour invariant 8 from week 5 instead of week 20.

### A2. Shadow execution is never scheduled

**Found:** §14 describes shadow execution as a core mechanism — *"at personal scale this costs a few dollars a month and gives you honest counterfactual labels — the exact data commercial routers cannot cheaply obtain."* It is the backbone of the reward model, off-policy evaluation, and the `would_escalation_help` head.

In §36 it appears exactly once, at **Phase 9**, as a *consumer*: "Cross-encoder on shadow-run pairs." Nothing ever builds it.

**Fix:** Shadow execution starts **the day the cascade exists (Phase 3)**. It is roughly 30 lines: sample 5%, run the next tier up, log both, never let the shadow perform a side effect.

This is the single most damaging omission in the plan, because the data is **time-dependent**. A model can be trained late. Counterfactuals cannot be collected late — six months of un-shadowed traffic is six months of counterfactuals that no longer exist.

### A3. Propensity is never logged

**Found:** ε-greedy exploration appears at Phase 7, IPS/doubly-robust at Phase 10 ("over logged traces"). But **propensity — the probability your policy assigned to the action it took — must be written at decision time.** It cannot be reconstructed afterwards.

**Fix:** Log `propensity` on every routed decision from **Phase 3**, the moment routing stops being deterministic. One float per trace. Without it, Phase 10's off-policy evaluation has nothing to correct with, and §39's *"policy-induced bias in routing data"* risk materialises silently — exactly the failure mode the plan warns is "widely ignored" and "fails silently."

### A4. Docker sandbox is built ~6 months before it is needed

**Found:** §36 puts the Docker sandbox in **Phase 0, weeks 1–2**. But nothing in Phases 0–6 executes untrusted code — you hand-write the starter twelve yourself. The sandbox is genuinely required for the capability factory (Phase 8) and for `MODEL — code` verification (not in the starter set).

**Fix:** Build the **sandbox interface** in Phase 0 (so `handler.sandbox: true` has a real contract and the Phase 1 executor dispatches through it), with a pass-through local runner. Implement the **Docker backend in Phase 7**, just ahead of the factory. Saves roughly a week in the most critical window of the project.

*Keep the interface.* Dropping it entirely would mean retrofitting the executor later, which is worse.

### A5. Local llama.cpp + Vulkan is premature at Phase 3

**Found:** §36 Phase 3 includes *"Local 1.5B (llama.cpp/Vulkan)"* in the cascade. But §12 says local inference is for *"Privacy-CRITICAL only; parameter extraction; short rewriting"* — and Phase 3's own parameter extractor is already specified as **hosted small**. So the local tier in Phase 3 serves only privacy-CRITICAL traffic, whose volume you will not know until the bootstrap analysis.

Vulkan on Iris Xe is genuinely fiddly and can eat days.

**Fix:** Defer local inference to **Phase 5**, and make it **evidence-gated**: build it when the bootstrap/trace analysis shows privacy-CRITICAL traffic worth serving. If that volume is near zero, hosted-small + frontier covers everything and you have saved a week for nothing lost. This follows the plan's own philosophy — let the traces decide.

### A6. The cold-start bootstrap is buried, but it determines everything downstream

**Found:** §29 says the bootstrap *"tells you which twelve capabilities to actually build"* and §36 adds a footnote: *"First analysis: cluster the bootstrap traces. Do this before Phase 1."* Yet in the Phase 0 deliverable table it is listed **last**.

There is also a live tension: §33 says *"build exactly these twelve"* while §29 says the bootstrap tells you which twelve to build.

**Fix:** Bootstrap import + clustering is **the second thing you do**, right after the trace store. Resolution of the tension: **the starter twelve are a strong default; bootstrap evidence may swap up to four of them.** Do not swap more — §39's "build 50 capabilities" trap starts as "but my task mix is special."

### A7. No dogfooding gate, despite it being the named #1 killer

**Found:** §39 lists *"You stop using it — **the real killer**"* and notes that if p95 latency beats calling the API directly, you abandon the system. No phase has a usage gate.

**Fix:** From Phase 2, **daily invocation count is a tracked metric with a floor.** Explicit gate: by end of Phase 2, Vesper must be your default for file conversion and file organisation — not a demo you run to check it still works. If usage drops for two consecutive weeks, **stop building features and fix latency and reliability.** That is a hard stop, not a suggestion.

### A8. No environment spike

**Found:** The plan depends on LibreOffice headless (*"the single highest-value install"*), pandoc, ffmpeg, tesseract, ripgrep, and later llama.cpp+Vulkan. Install-and-verify for these is assumed, never scheduled.

**Fix:** A half-day **Week 0 spike** that converts one real file with each binary before any architecture is written around it. Cheap insurance against discovering in week 4 that your LibreOffice build mangles tables.

### What I deliberately did not change

The trace-store-first ordering · verifier-before-router · twelve capabilities not fifty · undo journal before ACTION handlers · tool coverage % as the headline metric · the Category E ban list · the overall phase spine. These are the plan's strongest calls.

### Revision 3 (2026-09-19) — models and adapters

> **Status: all seven applied** to `personal-ai-layer-complete-plan.md` as Revision 3, marked *(rev 3)*. They came from reviewing a proposal to make **base models plus community LoRA adapters** the main way vesper handles everyday tasks, with frontier models only for complex ones.

**The verdict on that proposal: workable with modifications — and the modifications lead back to what the plan already says.** The idea has sound parts (one shared base with small adapters rather than many full models; every adapter compared against its base on vesper's own golden set; evidence graded rather than trusted). But as the *default* for everyday work it fails on this machine:

- **Compute, not storage, is the constraint.** Iris Xe, 16 GB shared, ~6–7 GB usable: a 7B base runs at 4–6 tok/s and swaps (§12). 400 GB of Drive could store dozens of models the laptop cannot run usefully.
- **There is nowhere to run them.** The free tiers do not serve custom LoRAs; paid multi-LoRA hosting was never budgeted.
- **They would lower everyday quality.** The current everyday tier is a strong hosted model on a free tier; a 7B base plus a community adapter is generally weaker at coding, tool calling and structured output, and slower.
- **Most proposed domains have a lower level that clears the bar** — constrained decoding, a tool, the deterministic resolver — which invariant 3 requires choosing first.

The parts worth keeping became these seven additions. None changes a phase, an exit criterion or anything already built.

### A9. The model registry is named but never defined

**Found:** §31's export pipeline ends with *"register in model registry"*, and nothing describes it. Provider pins live in `core/provider_config.py`; a future LoRA would have no record of its base revision, license or evidence.

**Fix:** §28 defines one record per model or adapter (base and exact revision, format, size, requirements, license, source, evidence grade, golden-slice result against the displaced tier, status). Hosted pins move into it when the first model artifact lands.

### A10. No rule says an adapter must earn its place

**Found:** The parity check (§31) answers *"did quantization hurt?"*. Nothing answers *"was this worth having?"*.

**Fix:** An admission gate in §28 — compatibility → **beats the tier it would displace** on a golden slice (not merely the bare base, which is easy to beat) → latency and memory → failure review → production / experimental / reject. It is invariant 8 made specific to models.

### A11. Third-party adapters have no policy

**Found:** The plan assumes every LoRA is trained here. Published adapters bring risks the plan never names: a wrong base revision fails silently, pickle-format weights can execute code on load, licenses are inherited from base *and* training data, published benchmark scores carry leakage risk, and bases turn over about twice a year.

**Fix:** §28 admits them only as `candidate`, under exact-base, safetensors-only, double-license, hash-pinned rules, with model-card numbers graded `weak` until vesper measures them.

### A12. Tasks that tempt an adapter are not in the decision table

**Found:** §35 covers routing, scoring and generation, but not the common temptations: structured output, tool choice, math, security review, text-to-SQL, data analysis, screenshot-to-code, teaching.

**Fix:** A rev 3 sub-table in §35 gives each its lower level (constrained decoding, the resolver, Python/SymPy, deterministic scanners, execute-and-verify, a sandboxed Python loop, a hosted vision model, prompting plus retrieval), so a future session does not reach for an adapter first.

### A13. The specialist tier assumes a host the budget never covers

**Found:** §12 listed the specialist as *"LoRA adapters on hosted base models, near base price"*. The free tiers vesper uses do not serve custom adapters, and the $20/month cap has no line for one.

**Fix:** §12 makes the venue a decision taken when the first specialist qualifies (≥ 500 verified examples): a paid multi-LoRA host whose measured cost fits the cap, or local at ≤ 1.5B — otherwise it is not built. §30 item 14 points to it.

### A14. "No local 3B/7B tier" has no revisit condition

**Found:** §34 bans the local 3B/7B tier *"for hardware"*, which reads as permanent. It is a fact about this laptop.

**Fix:** §12 names the trigger — a GPU with ≥ 12 GB of VRAM — and what to measure then (load, adapter switch, tokens/s, RAM against the §6 budgets; one base per family; every candidate through the gate). §34 adds two bans: adapters as the default for general work, and building a catalogue of third-party adapters.

### A15. Google Drive's role is easy to misread

**Found:** The header lists *"400GB Google Drive"* under Compute, which invites treating it as where models live and run.

**Fix:** §31 states that Drive is cold storage — checkpoints, manifests, archived weights, snapshots — and that nothing runs from it: inference loads from local disk, whose free space is the budget to watch. Storage rules: one base per family, adapters referencing it, the last three versions, quantized variants only if they passed the parity check.

### Revision 4 (2026-09-25) — a great assistant, and the wish list

> **Status: applied** to `personal-ai-layer-complete-plan.md` as Revision 4, marked *(rev 4)*. It came from the owner's list of eight wishes (`capabilities_improvements.txt`, kept out of git) and the question "how do I make this the best assistant?". None changes an invariant, an exit criterion or anything already built; it places new work in phases and adds one new source for Flywheel A.

### A16. The plan has no statement of what makes it an assistant

**Found:** Parts I–VI say how the system routes, verifies and learns, but never say what using it should feel like, so nothing stops it becoming a very careful command line.

**Fix:** §0.6 names four principles, each a use of existing machinery with a number attached: **one front door** (typed, spoken and hotkeyed requests share one path; only `entry_point` and the way a question is asked differ), **warm and fast** (load once; a process that stays loaded is the fix for start-up, not a cleverer start-up), **verified and honest** (proves what it did, asks on a close call, says when nothing does that), and **learns from you** (your own verdicts choose the model).

### A17. A request vesper cannot do disappears

**Found:** A request that ends `no_capability` is traced, but nothing reads those rows until the Phase 7 gap detector, five months on. The owner asked for exactly this: note what it cannot do, from PowerShell or voice, so new features are easy to add.

**Fix:** `vesper gaps` (built) reads the existing trace columns (outcome, closest capability, score), groups by meaning locally, and says per group whether it wants a TOOL, an ACTION, a model answer, or an improvement to a near-miss capability. It adds no column and writes nothing. Every front door lands in it, tagged by `entry_point`. It is Flywheel A's first input, ahead of the detector that will automate it.

### A18. The wish list has no phases

**Found:** Voice, model switching, Hugging Face, GitHub, arXiv teaching, a publishing agent, Office mastery and multi-step undo were all requested, with no place in the plan and no boundary for the risky ones.

**Fix:** §33 gains a table giving each wish a phase, a class and a boundary. The ones that fit Phase 2 are built (the prompt, the wish list, numbered undo, `vesper models` and `vesper compare`, `pptx.create_from_markdown`, and the Office and text tools on the earlier expansion decision). Voice and the confirmation surface, downloads and clones as jobs and one-platform publishing are Phase 4. Read-only search, teaching and drafting are Phase 3. COM automation is Phase 7. Autonomous multi-site "popularity" posting is **not built** (Category E): irreversible, public, against most platforms' terms.

### A19. Who chooses the model was never measured on the person's own questions

**Found:** The two pinned models were chosen by first-word latency on one afternoon (`documents/provider-benchmarks.md`). The owner reports that one is "not that efficient": a quality question the latency benchmark could not answer.

**Fix:** `vesper compare` asks each model the same question, shows the answers blind and in a random order, and records the person's pick on each answer's trace; `vesper models --results` reads them back. It refuses aliases, runs the same sensitivity gate as `ask`, and changes no pin. The Phase 3 model registry and admission gate take those verdicts as their evidence, so a change of default is decided by a number from the owner's own questions.

### Revision 5 (2026-10-03) — "make vesper feel like Jarvis," and the hardware that actually exists

> **Status: applied** to `personal-ai-layer-complete-plan.md` as Revision 5, marked *(rev 5)*. It came from the owner's request, after a review of the whole build, to implement everything from a "world-class personal assistant" recommendation list that could be done now, and to place the rest in its phase. None changes an invariant or an exit criterion.

### A20. The header described a laptop that no longer exists

**Found:** the plan's header still named the original ASUS Zenbook Duo UX482 (i7-1165G7, Iris Xe only). The machine changed accounts in September (`documents/phase-2-state-of-the-build.md`); every measurement since — including a real local model rung running at 40 tok/s on an actual GPU — was taken on a different machine the header never named, which makes "why local generation is capped at 1.5B" (§12) read as still true when it is now the *other* laptop's answer.

**Fix:** the header now names the real hardware (i7-1195G7, NVIDIA MX450 2 GB, Iris Xe), and §12 says plainly that its 1.5B analysis is the right answer for a machine with no discrete GPU, kept as the reasoning record, not a live constraint on this one.

### A21. Five of the owner's own recommendations were buildable now, inside Phase 4

**Found:** the owner, asked for ideas to make vesper feel like a world-class assistant, got a list back and asked for everything on it that did not need a later phase's data or machinery. Five items needed nothing new: no capability class, no model, no phase's exit criterion.

**Fix:** built directly on `phase-4` (full detail in `documents/phase-4-state-of-the-build.md`, Phase 4's table below): one persona preamble on every model answer; the laptop's power state named on a slow capability's confirmation; a morning briefing from stores that already exist; the on-screen pill showing the plan before "Go ahead?"; a stale speech backlog cleared on "cancel" or "go to sleep". One further item — listening for the wake word *during* vesper's own speech, for true barge-in — was **declined and recorded as open**: it means scoring the wake-word model on vesper's own voice through the microphone, a path the tuned false-wake rate has never been measured against, and invariant 8 does not bend for a recommendation just because it was asked for.

### A22. The local tier was gated to Phase 5; the owner built it the same day

**Found:** §12 (rev 2) gated the local model tier on Phase 5 and on trace evidence of CRITICAL volume. The owner, mid-session, said to build it now, with the llama.cpp they already had.

**Fix:** built as an explicit, recorded exception (the same pattern as the Phase 2 capability-expansion decisions): `core/local_llm.py`, llama.cpp's own server as a separate process, GPU/CPU/memory-bounded and watchdog-stopped, SHA-256-pinned files, never dispatching or acting on its own reading. Phase 5's table below marks it built, not gated; §12 keeps the 1.5B reasoning as the record for hardware without a discrete GPU.

### A23. Four more recommendations belong in Phase 5, not before it

**Found:** calendar awareness, a facts-and-preferences memory, answering about a picture, and OCR as a reading fallback were all real, well-scoped ideas — none buildable without Phase 5's own data or none safely built this early.

**Fix:** placed in Phase 5's table below, each with the boundary that keeps it from drifting into something bigger (calendar read-only before any write; the memory additive-only and explicit-only; image Q&A never driving a click; OCR never acting from a coordinate). The already-written `documents/local-models-analysis.md` supplies the candidate models for three of the four.

---

## Part B — Week 0: before you write any Vesper code

**Two days, and it de-risks the next eleven months.**

### B1. Answer the five open questions (§41) — half a day

These are decisions only you can make. Each one quietly changes what gets built, so they are answered *before* code, not discovered later. Below: what each question really means in plain words, why it matters, what I recommend, and what changes if you choose differently.

---

#### Question 1 — What do you actually use AI for?

**In plain words:** Over a normal week, what kinds of things do you ask ChatGPT or Claude to do?

**You don't answer this by guessing — you measure it.** People are bad at remembering their own habits. Both ChatGPT and Claude let you export your full conversation history from their settings. In Phase 0, Vesper imports that history and groups similar requests together automatically. Out comes a ranked list like this (illustrative numbers):

| Cluster | Share of your requests |
|---|---|
| "Explain this code / error" | 31% |
| "Convert / rename / organise files" | 18% |
| "Write or edit an email / document" | 15% |
| … | … |

**Why it matters:** This one list decides three things:
- **Which 12 capabilities to build first** — you build for what you really do, not what sounds cool
- **How much free tool work is possible** — if lots of requests are file work, tools can handle them for $0; if most are "explain / reason / write", models stay central
- **Whether a local model has any job** — only if many requests are highly private *and* need a model

**My recommendation:** Nothing to decide. Export both histories in Week 0 so the file is ready on day one of Phase 0.

---

#### Question 2 — Windows only, or must it work on other computers later?

**In plain words:** Will Vesper only ever run on this ASUS Windows laptop, or might you move it to a Mac or Linux machine one day?

**Why it matters:** Most of Vesper is ordinary Python that runs anywhere. But the part that *does things on your computer* is Windows-specific: driving Excel through COM, Windows notifications, Task Scheduler, opening files with their default app. If you switch to a Mac later, that part must be rewritten.

**My recommendation: Windows-first, with a portable core.**
- Build for Windows now — it's the machine you have, and COM automation for Excel/Word is genuinely useful
- Follow one cheap rule: **Windows-only code lives only in `capabilities/actions/`**. Everything else (`core/`, `memory/`, `verify/`, `triage/`, …) never imports `pywin32` and always uses `pathlib` for paths
- Result: if you ever change machines, you rewrite roughly one folder, not the whole project. It costs you almost nothing today

**If you choose differently:**
- *"Windows forever"* — you could skip the rule, but it saves almost nothing, so keep it anyway
- *"Must be cross-platform now"* — you'd have to avoid Excel/Word COM automation (Tier 2) entirely and lose live-app features. Not worth it for one user on one laptop

---

#### Question 3 — How will you talk to Vesper? *(the most urgent one)*

**In plain words:** When you want Vesper to do something, where do you type or click?

| Option | What it looks like |
|---|---|
| **CLI** | Type `vesper "convert report.pdf to word"` in a terminal |
| **Hotkey overlay** | Press `Ctrl+Alt+Space` anywhere and a small input box pops up |
| **Editor plugin** | Ask Vesper from inside VS Code |

**Why it matters — "implicit feedback":** Vesper learns from whether its answers were good. You could rate every answer by hand, but you won't. Luckily your *behaviour* already says it:

| What you do | What it silently tells Vesper |
|---|---|
| Ask the same thing again 2 minutes later | The first answer failed |
| Run `vesper undo` | That action was wrong — the strongest signal of all |
| Correct it ("no, the *other* file") | It misunderstood you |
| Open the file it produced | Probably useful |
| Copy the answer | Useful |
| Edit its output heavily afterwards | Only partly right |

These are **free training labels**. Collecting the same amount by hand-rating would take hundreds of hours.

**The catch:** each interface can only *see* some of these signals. A terminal can't tell whether you copied text; an overlay can. And **a signal that isn't recorded today is gone forever** — you can't go back and ask what you did in March. That's why this is the most urgent question: deciding in month 4 throws away four months of free labels.

**My recommendation: CLI first, hotkey overlay in Phase 4, editor plugin only if you find you want it.**
- CLI is the fastest to build, and Phase 1 needs it anyway
- The hotkey overlay is already scheduled in Phase 4 — that's when copy signals start
- **From day one, record every signal the CLI can see:** re-asks, corrections, undo, whether the output was opened

**If you choose differently:** Starting with the overlay collects richer signals sooner, but costs an extra week or two of UI work before the core system exists. Building all three at once triples interface work for little gain.

---

#### Question 4 — What do you most want out of this project?

**In plain words:** If you could only get *one* thing from a year of work, which would it be?

| Goal | Means |
|---|---|
| **Portfolio** | Something impressive to show employers |
| **Privacy** | Your data stays on your own machine |
| **Daily utility** | It genuinely saves you time every day |
| **Research** | A published paper (workshop at NeurIPS / ICML / ICLR) |

**Why it matters:** With 10–15 hours a week, you *will* run short of time. This answer decides what gets cut when that happens.

**My recommendation: daily utility first, research second.**
- **Every other goal depends on usage.** A research paper needs months of real data. A portfolio story is far stronger as *"I use this daily — here are six months of numbers"* than as a demo
- **A system you stop using produces nothing** — no data, no paper, no story. The plan calls this "the real killer"
- **You lose little research value.** Revision 2 already moved the cheap research essentials early: trace store, golden set, shadow execution, propensity logging

**If you choose differently:**
- *Research-first* — raise the shadow sampling rate, spend more time on evaluation and replay, less on caching and polish. Fine, but watch the daily-use metric closely
- *Privacy-first* — the local model tier (Phase 5) becomes a must-build instead of a maybe
- *Portfolio-first* — prioritise the trace explorer and a clean README earlier; keep everything else

---

#### Question 5 — How much money per month for AI API calls?

**In plain words:** What's the most real money you're willing to spend each month on hosted and frontier AI models?

**How the costs work in Vesper:**

| Tier | Cost |
|---|---|
| Tools and actions | **Free**, always |
| Hosted small models | Fractions of a cent per request |
| Frontier models (Claude / GPT class) | The expensive part |

The plan estimates **$25–60/month** at about 100 requests/day *if everything went to a frontier model*. Vesper's whole purpose is to push work down to the free and cheap tiers.

**What the budget actually does:** the cost governor *enforces* it. At 70% you get a warning. At 100%, frontier models switch off — but tools, actions and hosted small models keep working. You don't lose Vesper; you lose its most expensive tier until the month resets.

**My recommendation: $20/month hard cap · $0.15 maximum per request · warn at 70%.**
- $20 comfortably covers frontier planning, the 5% shadow runs (a few dollars), and hosted small models
- A tight cap is *good design pressure*: it makes routing mistakes show up as budget warnings instead of hiding them behind spend
- **Revisit after one full month** of real data from `vesper cost`

**If you choose differently:**
- *Lower ($5–10)* — you'll hit degraded mode often; Flywheel B (training your own cheaper specialist models) becomes more urgent
- *Higher ($50+)* — works fine, but expensive routing mistakes can go unnoticed. Keep the per-request cap regardless

---

#### Your answers

**Decided 2026-09-15 — all five recommendations accepted.**

| # | Question | Decision |
|---|---|---|
| 1 | Task mix | Export ChatGPT + Claude history → answered by Phase 0 bootstrap analysis |
| 2 | Platform | Windows-first, portable core — Windows-only imports live only in `capabilities/actions/` |
| 3 | Interface | CLI first, hotkey overlay in Phase 4; CLI-visible implicit signals logged from day one |
| 4 | Motivation | Daily utility first, research second |
| 5 | Budget | $20/month cap, $0.15/request, warn at 70%; revisit after one month of `vesper cost` data |

### B2. Environment spike — half a day

Verify each binary against a real file, not a hello-world:

- [x] `soffice --headless --convert-to docx` on a **3-page PDF with a table** — table **lost** (positioned text boxes), so PDF → DOCX uses pdf2docx instead: 2,036 ms and the table survives
- [x] `pandoc` markdown → docx — 69 ms, table preserved
- [x] `ffmpeg` a short video transcode — 1,059 ms
- [ ] `tesseract` on a real screenshot — **deferred to Phase 4**, where OCR is first needed (`pdf.extract_text` refuses a scan with that reason today)
- [ ] `ripgrep` over your documents folder — **deferred to Phase 2**, with `fs.search`
- [x] Python 3.12 venv, `ruff`, `pytest`, `pre-commit`
- [x] `sqlite-vec` and `FTS5` load in your Python build — both verified, including extension loading

Done 2026-09-15; numbers and the decisions they forced are in `week0-spike-results.md`. The
per-call LibreOffice cost (≈6.5 s) is what drove the listener in Phase 1: ~0.5 s warm.

Record the actual p50 latency of each. These numbers become your first `cost_model` entries instead of guesses.

**Do not install llama.cpp/Vulkan yet** (see A5).

---

## Part C — The phase plan

Each phase has a **binary exit criterion**. Do not advance without it.

### Phase 0 — Weeks 1–2 · Foundation and evidence

*Goal: everything you do from now on is logged, and you know what you actually do.*

| # | Deliverable | Detail |
|---|---|---|
| 1 | Repo scaffold | Python 3.12, venv, ruff, pytest, pre-commit, git. Layout per §37 |
| 2 | **Trace store** | SQLite + sqlite-vec, **full §14 schema**, async writer, background embedding |
| 3 | **Instrumentation wrapper** | Wrap whatever API you use today. **Start logging on day 2**, before anything else exists |
| 4 | **Cold-start bootstrap** | Import ChatGPT/Claude JSON exports → synthetic traces, `is_bootstrap = 1` |
| 5 | **Bootstrap analysis** | Cluster the imported traces. **This is the output that matters** |
| 6 | Secrets vault | `keyring` → Credential Manager, redaction filter on every trace write |
| 7 | Sandbox *interface* | Contract + pass-through runner. Docker deferred to Phase 7 (A4) |

**Write the full trace schema even though most columns stay null for weeks.** Adding a column later does not backfill it, and `match_runner_up`, `match_gap`, `latency_by_stage` and `propensity` are the ones you will wish you had.

**Exit:** Every request you make is logged **and** you have a ranked list of your real task clusters.

**The deliverable from Phase 0 is not code — it is the answer to "what do I actually do all day."** Write it down. It decides your capability list, your tool-coverage ceiling, and whether the local tier has any work to do at all.

### Phase 1 — Weeks 3–5 · Capability spine and first measurement

*Goal: one real task works end to end with zero models — and you can score a change.*

| # | Deliverable | Detail |
|---|---|---|
| 1 | CapabilitySpec schema + loader | YAML, meta-schema validation, entrypoint resolution |
| 2 | Registry | Embedding index, trigger table, filtered views, hot reload |
| 3 | **Verifier engine** | Per-capability check bundles. **Build before the resolver** (invariant 2) |
| 4 | Resolver | Triggers → bi-encoder → thresholds → disambiguation |
| 5 | Tool execution layer | Typed I/O, sandbox dispatch, timeout, structured errors |
| 6 | Shared workspace | Typed artifacts, `$ref` resolution, step checkpoints |
| 7 | Six pure tools | `doc.convert` first — highest value per hour in the project |
| 8 | **Minimal golden set + eval runner** ⟵ *new* | ~50 requests from bootstrap traces, hand-verified (A1) |

Build order inside the phase matters: **verifier → registry → resolver → executor**. The resolver is the last thing, not the first.

**Exit:** `vesper "convert report.pdf to word"` works end to end, verified, **zero model calls** — and `vesper eval` prints a number.

### Phase 2 — Weeks 6–8 · Safety, actions, and daily use

*Goal: Vesper can touch your files without you flinching, and you actually use it.*

| # | Deliverable | Detail |
|---|---|---|
| 1 | Side-effect classifier | Rules + LR head. Bias hard toward over-classification |
| 2 | **Undo journal** | Backup-before-mutation, `vesper undo`. ~80 lines; it will save you at least once |
| 3 | Confirmation gate + dry-run | Plan display, exact file list, cost, reversibility |
| 4 | ACTION handlers tier 1 | `fs.*`, `app.open`, `xlsx.*`, `clipboard.*`, `notify.*` |
| 5 | Remaining starter capabilities | To twelve total, adjusted by bootstrap evidence (≤ 4 swaps) |
| 6 | Sensitivity / PII gate | NER + regex + topical head, **enforced in the egress path** |
| 7 | Data lifecycle | Retention classes, SQLCipher for CRITICAL/HIGH, `vesper purge`, `vesper forget` |
| 8 | **Dogfooding metric** ⟵ *new* | Daily invocation count, tracked from now on (A7) |
| 9 | **The prompt, the wish list, numbered undo, model choice** ⟵ *rev 4, built* | `vesper` opens a warm prompt; `vesper gaps` notes what it could not do (A17); `vesper undo --nth N`; `vesper models` and `vesper compare` (A19). Tier-1 tools and actions on the owner's expansion decision, including `pptx.create_from_markdown` |

**Undo journal lands before the first ACTION handler ships.** Not the same week — before.

**Exit:** `vesper "organise my downloads by type and date"` works, confirms, is fully undoable — **and Vesper is your default for conversion and file organisation.**

### Phase 3 — Weeks 9–12 · Intelligence layer and honest data

*Goal: it routes across all three classes, and it collects data you can trust later.*

| # | Deliverable | Detail |
|---|---|---|
| 1 | Triage bundle | bge-small ONNX + seven heads. Labels from bootstrap: **frontier-label 1000, hand-correct** |
| 2 | Two-stage cache | Exact → semantic, staleness rules, **false-hit tracking** |
| 3 | Model cascade + circuit breaker | Hosted small + frontier. **Local deferred** (A5) |
| 4 | Parameter extractor v1 | Hosted small, schema-constrained |
| 5 | Cost governor | Budget caps, degraded mode, **prompt caching on from the first frontier call** |
| 6 | **Shadow execution (5%)** ⟵ *new* | Sample, run next tier up, log both, never side-effect (A2) |
| 7 | **Propensity logging** ⟵ *new* | One float per routed decision, from day one of the cascade (A3) |
| 8 | First COMPOSITE | `project.scaffold_docs` — proves all three classes cooperate |
| 9 | Typed requests fall through to a model ⟵ *rev 4* | **Built 2026-09-26**: the router chooses (`core/router.py`); golden set v9 route accuracy 91.2%, 0 wrong model answers. Progress for the whole phase: `documents/phase-3-state-of-the-build.md` |
| 10 | Model registry, admission gate, your verdicts ⟵ *rev 4* | §28; the cascade order comes from `vesper compare` picks (A19) |
| 11 | Read-only search and metadata ⟵ *rev 4* | `arxiv.search`, `hf.search`, `hf.model_info`, `gh.search_repos`, `gh.repo_info`; every fetch through `web.get` |
| 12 | Teaching and drafting composites ⟵ *rev 4* | `notes.compose` teaching mode (grounded, each claim tied to a section); Office composites; content drafts from your own work, never published; model-assisted parameters for Office requests |

The hand-correction of 1000 labels is *"roughly four hours and the highest-leverage manual labour in the project."* Do not skip it — frontier labels alone carry systematic errors the heads will learn faithfully.

**Exit:** The system chooses correctly between tool, action and model **as measured on the golden set** — not by impression.

### Phase 4 — Weeks 13–16 · Ambient and async

*Goal: it works when you are not there, and you can explain why it did anything.*

| # | Deliverable | Detail |
|---|---|---|
| 1 | Trigger bus | File watch, schedule, hotkey, webhook. **Loop guard, rate limits, kill switch** |
| 2 | Starter triggers | The seven in §7, **all starting at NOTIFY_ONLY** |
| 3 | Job queue | SQLite-backed, 2 workers, progress, cancel, restart recovery, toast |
| 4 | Session layer | Recent artifacts, entity bindings, reference resolution ladder |
| 5 | **Trace explorer** | `vesper trace --explain`, failure views, per-capability stats |
| 6 | **Voice** ⟵ *rev 4* | Wake word (the owner's `.onnx` models), local STT and TTS, entry point `voice`; **IRREVERSIBLE and ALWAYS_CONFIRM never confirmed by voice alone** |
| 7 | Tray daemon and hotkey ⟵ *rev 4* | The warm process made permanent |
| 8 | Downloads and clones as jobs ⟵ *rev 4* | Hugging Face models and adapters (through the admission gate), GitHub repositories |
| 9 | Publish to one platform ⟵ *rev 4* | ALWAYS_CONFIRM ACTION; exact text and destination shown; nothing autonomous |
| 10 | Five "feel like Jarvis" items ⟵ *rev 5* | One persona preamble on every model answer; the laptop's power state named on a slow confirmation; a morning briefing, typed or spoken; the on-screen pill shows the plan before "Go ahead?"; "cancel"/"go to sleep" clear a stale speech backlog. A sixth (barge-in during vesper's own speech) is declined, recorded as open: unmeasured against the tuned false-wake rate |

Every number the explorer prints should come from a **column**, never a re-computation. If it has to re-run something to explain a decision, a field is missing from the schema.

**Progress** (branch `phase-4`, running handover `documents/phase-4-state-of-the-build.md`): deliverable 5, the trace explorer, is built first because every later deliverable is debugged with it; it found one missing field (migration 10, `decision_detail`). Deliverable 4, the session layer, is built (read from the trace store; no model fallback). Deliverable 3, the job queue, is built (2 workers, recovery, cancel down to the sandbox, toast). Deliverables 1-2, the trigger bus and the seven starter triggers, are built: every safety property enforced and tested, all seven disabled and NOTIFY_ONLY, four planned. The exit scenario is built and demonstrated on a scratch folder: `pdf.index_and_rename` ("indexed" = catalogued in the trace until Phase 5) fired by `downloads.new_pdf`, renamed unattended, undone, explained; off on the owner's machine until they enable it. Downloads and clones run as jobs (Hugging Face safetensors at an exact commit, hash-checked; GitHub clones as the first queued ACTION). Voice is built: wake word, local speech-to-text, SAPI replies, entry point `voice`; the gate declines IRREVERSIBLE and ALWAYS_CONFIRM from speech and makes every spoken dispatch ask with the words read back (the voice bench found mis-hearings the transcription's confidence does not flag). The tray daemon and hotkey are built: `vesper tray` holds one warm session (a request thread owns it), a prompt window, the trigger kill switch in its menu and voice on demand; the hotkey is `RegisterHotKey`, registered only by the tray for an enabled trigger, and opens the window on what was copied. Publishing to one platform is built: `social.post_bluesky` (the owner chose Bluesky), IRREVERSIBLE and ALWAYS_CONFIRM, exactly the person's words, checked by the egress gate at NORMAL, read back after posting; never autonomous. The confirmation surface is one table per entry point that the gate reads (unknown entry points fail closed). All of Phase 4 is built; the exit's last steps are the owner's. Deliverable 10 (rev 5) landed afterward, on the same branch: five small, measured additions, none changing which capability or model is chosen.

**Exit:** A new PDF in Downloads is handled unattended, and you can explain exactly why any decision was made.

### Phase 5 — Weeks 17–20 · Corpus and retrieval

*Goal: it answers from your files — the thing no API can do.*

| # | Deliverable | Detail |
|---|---|---|
| 1 | Corpus indexer | Structure-aware chunking, incremental via mtime + hash |
| 2 | Cold index run | Overnight, ~10–15 min for 50k chunks |
| 3 | Hybrid retrieval | FTS5 BM25 + sqlite-vec dense, RRF fusion |
| 4 | Reranking | `bge-reranker-base`, top-20 → top-5 |
| 5 | Context assembly | **Additive only**, `local_only` enforced by column read |
| 6 | Retrieval-necessity classifier | Skip retrieval where ablation shows it does not help |
| 7 | Offline mode | Auto-detect, registry filtering, clear messaging |
| 9 | Taught papers and your own writing ⟵ *rev 4* | Retrievable from the corpus |
| 8 | ~~Local 1.5B — if justified (gated)~~ **built early** ⟵ *rev 5* | The owner's decision, 2026-10-03: Qwen3.5-2B via llama.cpp's own server (`core/local_llm.py`), GPU-first with a measured step-down ladder, memory- and temperature-watchdogged, SHA-256-pinned. Answers after Gemini and Groq; the only rung that may answer HIGH/CRITICAL. Measured 40 tok/s on the real GPU |
| 10 | Calendar, read-only ⟵ *rev 5* | NORMAL sensitivity, no write; the foundation for anything proactive. `calendar.create_event` stays a separately-gated write, second wave |
| 11 | A small facts-and-preferences memory ⟵ *rev 5* | Additive-only, written only on an explicit "remember that…"; not the corpus, not an inference |
| 12 | Passive image Q&A ⟵ *rev 5* | Answers about a given picture; never drives a click from a pixel (not the banned vision-GUI-agent) |
| 13 | OCR as a screen-reading fallback ⟵ *rev 5* | ~~Granite-Docling-258M~~ **built with Windows' own OCR** (offline, nothing to admit; Granite compared in the handover), off until the owner enables it, used only when UI Automation finds no named control; reply-only, never acts from what it read |

**Exit:** *"What did I decide about X in that project"* returns the right answer from your own files.

**Progress (2026-10-03), branch `phase-5`** (running handover `documents/phase-5-state-of-the-build.md`): the corpus indexer is built (deliverable 1): its own store, encrypted like the trace store; chunks, BM25 and vectors deleted together; structure-aware chunking for Markdown, Word, PDF, Excel, PowerPoint, notebooks and code; CRITICAL values masked and secrets redacted before storing; mtime then hash; sources only the owner adds; `vesper corpus`, `corpus.reindex`, and `corpus.nightly_reindex` now active (still disabled). **Measured sizing**: bge-small embeds **10.7 chunks/s** on this CPU (3,682 chunks in 352.6 s), not 50-100/s, so 50,000 chunks is about 78 minutes, not 10-15; an unchanged run is 50 ms. The owner chose Documents (local-only) and this repository; 4,174 chunks indexed. **Hybrid retrieval** (BM25 + dense, RRF): recall@5 90.3% on the corpus slice; **the reranker** (Qwen3-Reranker-0.6B) adds 12.9 points at rank 1 but costs a median 186 s per question on this CPU, so it is measured and not admitted; **context assembly** is additive with `local_only` by column; **the necessity gate** is a measured rule (23/31 file questions, 3/51 general); **offline mode** is detected by Windows' own answer. **The exit is met**: "what did I decide about X" answered correctly from the project's own files, live; on the pinned slice 22 of 31 answered from the files with verified citations, 18 citing an answering excerpt, no general question answered from them. **Then (2026-10-04)**: what vesper fetched and drafted can join the corpus (`vesper corpus add --library`); a calendar is read, never written (`calendar.agenda`, an `.ics` the owner registers); facts are kept only on an explicit "remember that" (`memory.remember`); `image.ask` answers about a picture and never acts; and the screen route can read a window with no named control through Windows' own OCR, off until the owner enables it, reply-only. Local embedders are measured, not admitted: Qwen3-Embedding-0.6B lifts hybrid recall@1 from 48.4% to 64.5% on the slice but costs 349 ms a question on this CPU, so it is recommended only through a GPU route and the owner's yes; EmbeddingGemma-300M gains less once fused.


### Phase 6 — Weeks 21–23 · Measurement and the strategic fork

*Goal: the number that redirects the next six months.*

| # | Deliverable | Detail |
|---|---|---|
| 1 | Golden set → 200–400 | Stratified, hand-verified, **held-out slice you never inspect** |
| 2 | Full eval harness | Automated scoring, versioned results in git |
| 3 | Replay harness | Offline policy comparison — read-only, no side effects |
| 4 | Feedback capture | Explicit keystroke + implicit signals + **undo-as-label** |
| 5 | Capability health | Smoke tests, weekly job, DEGRADED handling |
| 6 | **Tool coverage % measured** | The headline number |

> **This is the decisive measurement of the project.**
>
> | Result | What you do |
> |---|---|
> | **> 40%** | Lean hard into Flywheel A and the factory. The model tier becomes a genuine fallback — the more interesting result |
> | 15–40% | Balanced; run both flywheels as planned |
> | **< 15%** | Your mix is open-ended reasoning. Flywheel B matters more than A; the model tier stays central |

Measure it honestly. Counting a cached model answer as tool coverage flatters the number and misdirects months of work.

**Exit:** You can answer "did that change help?" with a number, and you know your tool coverage %.

**Progress (2026-10-04), branch `phase-6`:** deliverable 1's held-out slice is the owner's to label (`vesper holdout label`; words never leave the encrypted store, scored in aggregate only); the audit found 66 of 224 visible entries copied word for word from specs, now reported apart. Versioned results (`vesper eval --record`, `eval/results/golden.jsonl`). Capability health: every smoke test now states its call or why it cannot run, runs on the request's own path (nothing leaves; ACTIONs only on scratch copies), and DEGRADED is a per-version mark the registry applies; 32 pass on the owner's machine. **Tool coverage: 14.4% of 236 live requests, 2.3% of the chat history by today's rules: below 15%, so by Part C's table the model tier stays central and Flywheel B matters more; re-plan Phases 7-10 with the owner after a week or two of organic use.** Detail: `documents/phase-6-state-of-the-build.md`.

### Phases 7–10 — Months 6–12

Unchanged from the reference plan except where noted. Detail decays with distance; re-plan these at the Week 23 fork.

| Phase | Months | Core | Exit |
|---|---|---|---|
| **7** Planner and gaps | 6–7 | Planner v1, validator, plan cache, **native function-calling benchmark**, gap detector, success predictor (ε-greedy + IPS), composite miner, autonomy dial, rollback. **+ Docker sandbox backend** (A4). *(rev 4)* The gap detector starts from the wish list's rows (A17); tier-2 COM automation for Office, each with a written reason | Gap detector proposes your next five capabilities and they are ones you want |
| **8** Capability factory | 8 | Generator (first inputs: the top wish-list clusters, A17), sandbox validation against logged cases, test generator + mutation gate, quarantine → review → promote | A self-generated capability is in daily use — **Flywheel A closed** |
| **9** Model training | 9–10 | Job harness, export + **parity check**, extractor LoRA, distillation pipeline, first specialist, quality model, conformal thresholds | Escalation rate on your largest cluster measurably drops — **Flywheel B closed** |
| **10** Research and release | 11–12 | Off-policy evaluation, longitudinal analysis, deterministic-vs-learned study, speculative execution, phone access, paper draft, OSS release | Workshop submission + public release |

**Phase 7 note:** run the native function-calling benchmark honestly. It is *"less code, less control, better on novel compositions"* — and it is easy to skip out of attachment to a custom planner you just built. Let the golden-set number decide.

---

## Part D — Milestones

| Week | Milestone |
|---|---|
| 0 | Open questions answered; binaries verified |
| 2 | Everything logged; **you know your real task mix** |
| 5 | First tool works end to end, zero models; **you can score a change** |
| 8 | Actions work safely, are undoable; **Vesper is a daily habit** |
| 12 | Routes across all three classes; **shadow data accumulating** |
| 16 | Runs on its own; any decision explainable |
| 20 | Retrieves from your own files |
| **23** | **Tool coverage % measured — strategic fork** |
| Mo 7 | Multi-step planning; gap detector proposing work |
| Mo 8 | **Flywheel A closed** |
| Mo 10 | **Flywheel B closed** |
| Mo 12 | Paper draft and public release |

---

## Part E — Stop conditions

Check these monthly. They are cheaper to act on early.

| Signal | Meaning | Action |
|---|---|---|
| **Daily invocations trending to zero** | The #1 project killer, materialising | Stop feature work. Fix p95 latency and reliability until usage recovers |
| **p95 latency > calling the API directly** | You will abandon it, whatever you tell yourself | Profile stages. Invariant 5 is being violated somewhere |
| Tool coverage < 15% at week 23 | Your mix is open-ended reasoning | Re-weight toward Flywheel B; shrink the capability roadmap |
| Undo rate rising | Confirmation gate is mis-tuned | Re-tune thresholds before adding autonomy anywhere |
| Gap detector clusters look wrong | Clustering is broken, not your judgment | Fix embeddings/clustering before trusting the roadmap it produces |
| Writing special cases in `core/resolver.py` | The capability contract is leaking | Fix the spec, not the router (invariant 4) |
| Week 8 arrives with no capability in daily use | You are building infrastructure for its own sake | Ship one useful thing before continuing |

---

## Part F — The three things that decide whether this works

1. **The trace store is complete and honest from week 1.** Every downstream model, both flywheels, and all the research depend on it. A column you skip is a capability you cannot build for months.
2. **You collect time-dependent data on time.** Shadow pairs and propensities cannot be backfilled. A model trained late is fine; a counterfactual collected late does not exist.
3. **You keep using it.** Everything above is worthless if p95 latency makes you open a browser tab instead. Guard the latency budgets ruthlessly — that is not an optimisation concern, it is the survival condition.
