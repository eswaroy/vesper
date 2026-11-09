# Knowledge base, deep memory, build loops and a humanizer: implementation plan

Prepared 2026-11-08 from `main` at `2c46cd5` (W16 merged). **This is a plan. None of it is built.**

The owner asked to pause the W roadmap and build four things instead: a knowledge base that a local
model of at most 2B parameters answers from, memory "to the max", a loop that takes a complex task
from plan to documented results, and a skill that makes text and code sound human.

Labels used for every number: **measured** was taken on this laptop; **estimated** is arithmetic
from measured numbers; **claimed** is a publisher's own figure nobody here has checked; **target**
is what a phase must reach before it ships.

"You" means the owner throughout. An agent picking this up should read Part A, section 10 (the
standing rules), the phase being worked on, and `documents/knowledge-memory-implementation.md`
(the running handover, created in P0).

**Updated 2026-11-08** after a review of 17 open-source assistants. This plan is now the core of
[the master plan](best-assistant-master-plan.md), which sets the overall order and adds phases
B0-B9. The changes here are marked "(open-source review)", in P0, P6, P7, P10 and section 16.

---

# Part A. The plan on one page

## 1. What you asked for, and what it becomes

| Your idea | What gets built | What you can do when it is done |
|---|---|---|
| **1. RAG memory** for LLMs, maths, physics, ML, DL, AI and other core subjects, and "include it" for anything you download | A private library on this laptop: about 40 books and 1,500 papers to start (your call), maths kept as LaTeX, every passage traceable to its page. A local model of at most 2B parameters answers from it. | Ask "derive the ELBO". The best passages appear in about 2 seconds, then an explanation in about 15 seconds in which every sentence cites a passage. Say "include D:\papers\rag.pdf in your knowledge base", or "add it" right after downloading, and every step runs by itself. |
| **2. Memory, to the max** | Three things: a live account of what vesper can do on this machine today; memory of your conversations across sessions; a profile of you that you approve line by line. | "Can you read my calendar?" gets the truth for today ("yes" or "it needs `vesper google auth`"). "What did we decide last Tuesday about the Kaggle run?" works. "What do you know about me?" lists it, with where each line came from. |
| **3. Loop engineering and documenter** | A build loop with five stages: plan, design, develop, validate, document. Vesper runs the tests itself, and the coding agent cannot change what "done" means. | "Build me an agent that watches arXiv and emails me a digest" produces a plan to approve, a design to approve, working code whose tests pass in a sealed container, and a report of what was really achieved, all before anything touches your files. |
| **4. Humanizer** | An editor that removes the habits of machine writing and moves text toward your own voice, without changing a number, formula, citation or line of logic. | "Humanize D:\paper\intro.tex" shows edits to accept or reject and keeps a record of what changed. It also handles Python comments and docstrings, with the code's meaning checked to be unchanged. |

## 2. The phases

K = knowledge, M = memory, L = loops, H = humanizer. Each phase is useful on its own and ships as
its own pull request.

| Phase | Track | What you have at the end | Sessions (estimate) | Needs |
|---|---|---|---|---|
| **P0** | all | The pause recorded, five measuring slices, the open technical questions answered with numbers | 2-3 | nothing |
| **P1** | M1 | Vesper knows what it can do on this machine today | 1-2 | P0 |
| **P2** | K1 | "Include it" works for any file, paper or folder; library commands | 2-3 | P0 |
| **P3** | K2 | Maths survives parsing; the starting library is built overnight | 2-3, plus nights | P2 |
| **P4** | K3 | Retrieval finds the right passage and knows when nothing fits | 2 | P3 |
| **P5** | K4 | Cited answers from the local model | 3 | P4 |
| **P6** | M2 | It remembers your conversations across sessions | 2 | P0 |
| **P7** | M3 | It knows you, from a profile you reviewed; one broker decides what each model sees | 3 | P1, P6 |
| **P8** | H | Humanize text, TeX and Python | 2-3 | P0 |
| **P9** | L1 | The loop kernel, proven against a scripted stand-in | 2 | P0 |
| **P10** | L2, L3 | Plan, design, develop, validate | 4 | P9 |
| **P11** | L4, L5 | The documenter and task templates | 2-3 | P8, P10 |
| **P12** | all | Everything joined up, tested on your real questions | 2-3 | all |

Total: **about 30-36 working sessions** (an estimate), plus two or three nights of unattended
embedding that run beside daytime work.

**Why this order.** Self-knowledge comes first because it is small and every later feature adds to
it. The knowledge base comes next, as you listed it first, and it is the largest piece. The
humanizer comes before the documenter because the documenter uses it. The build loop comes last
because it is the only part that spends your Claude plan, so it should be proven on stand-ins first.

## 3. What this adds to your ideas

**Knowledge**
- **Maths survives.** Ordinary PDF text extraction scored 0 on arXiv maths pages in a public CPU
  benchmark, so the plan reads structured sources first (TeX, arXiv HTML, Markdown) and sends only
  the pages that need it to a heavy parser.
- **Passages have types**: definition, theorem, proof, example, exercise, solution. "Define X" finds
  definitions and "prove X" finds proofs.
- **Evidence first.** You see the book's own words before the model writes anything.
- **Every sentence is checked.** Formulas and numbers must be in the evidence or be computed. When
  vesper cannot stand behind an answer it says so and shows you the passages.
- **Word search at once, meaning search soon after.** A new book is searchable by words within a
  minute or two; meaning search catches up as embedding finishes.
- **A list of what the library could not answer**, which tells you what to add next.

**Memory**
- **Self-knowledge is computed from the running system**, so it cannot go stale the way a written
  list does.
- **Nothing about you is assumed without your yes.** Inferred lines wait for review, each with the
  words it came from. Rejecting one stops it coming back.
- **One broker decides what each model sees**, within a budget for that model, and records it, so
  "why did you say that?" has an answer.
- **It is tested the way the field tests memory** (the LongMemEval categories), plus a test for
  memory that shows up when it should not.

**Build loops**
- **A control system, not a retry loop**: a fixed goal, sensors vesper runs itself, a measured
  error, and stop rules for being stuck, going in circles or running out of budget.
- **The goal is locked.** Requirements are hashed before work starts, acceptance tests are hidden
  from the coding agent, and any attempt to change them stops the run.
- **Cost is capped per build**, and the loop is proven on scripted stand-ins before it spends a cent.
- **You stay the engineer.** Each build ends with a walkthrough of what was built and what to check
  by hand, so you are never handed code you cannot explain.

**Humanizer**
- **Protected spans**: maths, code, citations, numbers and names cannot change, and this is checked.
- **Your voice, from samples you choose**, measured and kept on this laptop.
- **Honest purpose.** No AI-detector score is ever the goal (section 4 says why).

## 4. What it will not do

- **A 2B model explains what the library says. It does not reason like a large model.** Expect good
  definitions, explanations and comparisons. Expect short answers or an honest "I can't" on long
  proofs and multi-step problems. I found no study measuring citation accuracy for models this
  small, so P0 measures it before the design depends on it. Arithmetic and algebra go to a computer
  algebra step, not the model.
- **It will be slower than Gemini.** About 15 seconds against 1-2 seconds (estimated, section 8),
  and slower on battery. Evidence appears first, in about 2 seconds, which is the mitigation.
- **"Perfect" is not a state a loop can reach.** Done means every acceptance check you approved
  passes. Checks can miss things, which is why you approve them and get a walkthrough. Long harness
  runs are not cheap either: Anthropic reports $124-200 for its large builds.
- **Maths from scanned or messy PDFs will sometimes be wrong.** Quality checks quarantine what looks
  bad, and they will not catch everything.
- **The humanizer is an editor, not a way past AI detectors.** Detectors have real error rates, and
  venue rules differ: NeurIPS 2026's position paper track desk-rejected papers flagged as AI-written,
  while ICLR 2027 requires disclosure. Whether a given use is allowed is your responsibility, so
  the tool keeps a record of what it changed.
- **The library is for your personal use on this laptop.** It is never redistributed, and nothing
  comes from shadow libraries.
- **Evidence is synthetic until P12.** Only your real questions can say how good this is for you.

## 5. Decisions needed from you

You usually delegate design decisions, so each has a default and work proceeds on it unless you say
otherwise. D1 and D2 are needed before P0 ends; the others by the phase named in section 17.

| # | Decision | Default |
|---|---|---|
| D1 | The pause and this order | As written here |
| D2 | Subjects and library size | Part E: about 40 books, about 1,500 papers |
| D3 | Books you own | You place your copies in an inbox folder; vesper never fetches them |
| D4 | Who answers | Local model only; a hosted switch exists, off, for open-licensed passages only |
| D5 | May the local model read your imported chat history to propose profile lines? | Yes, local only, after you see a preview (this extends your 2026-10-04 rule, so it is yours to say) |
| D6 | Inferred facts about you | Always reviewed before use |
| D7 | Claude plan spend per build | 20 agent runs, 2 hours, $10 estimated; you set it each time |
| D8 | Humanizer purpose | An editor; never aimed at detectors |
| D9 | One network-on step to build a project's dependencies in Docker | Off until you say, per build, from a lockfile you approve |
| D10 | Kaggle for embedding open-licensed sources | Not used; the laptop's nights suffice |
| D11 | A fine-tuned LoRA later | Decide at P12, only if the slices show a gain |

---

# Part B. Where we start

## 6. What is paused

| Item | State |
|---|---|
| W14 meetings, W15 personal administration, W17 weather and travel, W18 Home Assistant, W21 integrated validation | Paused by the owner on 2026-11-08. Their roadmap sections stay as written. |
| W19 capability acquisition | Paused. P10 reuses the factory's mutation gate and scan. |
| W20 model quality and batch training | Paused. The bake-offs in P0 and P5 and the LoRA decision in P12 cover part of it. |
| W00 and W02 field gates | Still open, still the owner's to run. |

Merged work is untouched. Nothing in this plan changes which capability a request reaches, except
the new capabilities it adds, and each of those needs its own golden entries.

## 7. What vesper already has, per idea

| Idea | Already built | Missing |
|---|---|---|
| Knowledge | `memory/corpus/` (structure-aware chunking, encrypted store, BM25 + dense + RRF, 90.3% recall@5 on the corpus slice), `core/grounded.py` (answers cited from your files), `core/factual.py` (trusted sources), `core/evidence.py` (does a passage support a sentence, by rule), `paper.fetch`, `paper.download`, `research.*`, W16 learning materials | A library separate from your files; maths (PyMuPDF's text layer loses it); typed passages; a reranker; "include it" in words (`vesper corpus add` is terminal-only); a store fast enough at library scale; a local answering path designed for a small model |
| Self-knowledge | `orchestrator._what_it_can_do`, `interpreter.capability_summary` and `state_now`, `core/missing.py`, `core/connectors.py`, `capabilities/health.py`, `model_registry.selectable` | One truthful answer per ability; "can you X" that knows setup state; "what's off", "what do you need from me", "what's new" |
| Conversations | `memory/conversation_memory.py` (buffer, related earlier sessions), `core/past.py` (cues, words and meaning searched together, 4,498 turns indexed, local only), `core/session.py` | Session digests; dates in recall ("last Tuesday"); word search in the automatic recall, which uses meaning alone; open loops |
| About you | `memory/facts.py` (only "remember that ...", 500 facts, scopes, expiry, replacement), `memory/projects.py`, W16 progress | Anything inferred (W05 deliberately built none); interests; a broker with budgets; an inspector |
| Build loops | `code.delegate` and `code.apply_agent_changes` (headless Claude Code in an isolated copy, no shell), `core/code_acceptance.py` (W11: committed tests in a pinned offline container), `core/planner.py`, `core/task_contract.py`, `core/recovery.py`, `verify/goal.py`, `factory/mutate.py` and `scan.py`, Docker sandbox | A lifecycle above one task; a plan and design stage; locked requirements; stall and oscillation control; an independent evaluator; verified documents |
| Humanizer | Nothing direct. `email_is_grounded` and the W09 report checks show the verification style. | All of it |

## 8. The measurements that shaped this design

**The machine** (measured 2026-11-08): Intel i7-1195G7 with 4 cores and 8 threads, 15.7 GB RAM of
which 4.0 GB was available when read, NVIDIA MX450 with 2,048 MiB, 439.6 GB free on C:.

**Searching at library scale** (measured 2026-11-08, battery, random unit vectors, top 60):

| Store | Vectors x dimension | Build | Size | Warm p50 per search |
|---|---|---|---|---|
| sqlite-vec, plain | 150,000 x 384 | 8.5 s | 224 MiB | 861 ms |
| sqlite-vec, SQLCipher | 150,000 x 384 | 18.0 s | 228 MiB | 3,613 ms |
| sqlite-vec, plain | 150,000 x 1024 | 31.3 s | 592 MiB | 2,019 ms |
| sqlite-vec, SQLCipher | 150,000 x 1024 | 39.9 s | 604 MiB | 9,262 ms |
| sqlite-vec, SQLCipher | 150,000 x 256 | 12.4 s | 153 MiB | 2,358 ms |
| **numpy matrix in RAM** | 150,000 x 1024 | n/a | 586 MiB in RAM | **22 ms** |

So the encrypted store stays the source of truth, but search runs on an in-memory matrix, loaded
on the first knowledge question and unloaded when idle, as the local model already is. The vectors
exist unencrypted only in RAM. A smaller dimension (512: 293 MiB, 256: 146 MiB) is an option if
spike S8 shows it costs no recall.

**Embedding** (measured, AC, the owner's 4,174 chunks, `documents/phase-5-state-of-the-build.md`):

| Embedder | Where | One question | Documents | Card |
|---|---|---|---|---|
| Qwen3-Embedding-0.6B Q8_0 | GPU, lean settings | 56.5 ms p50 / 72.1 ms p95 | 2.34 chunks/s | 1,193 MiB |
| Qwen3-Embedding-0.6B Q8_0 | CPU, 3 threads | 239 ms (349 ms on battery) | 0.53 chunks/s | none |
| bge-small-en-v1.5 | CPU | about 15 ms | 10.7 chunks/s | none |

Qwen3-Embedding was not adopted earlier because it cannot share the card with the local model
(1,193 + 1,459 MiB is more than 2,048). The way through: **documents are embedded on the GPU at
night while the local model is idle, and questions are embedded on the CPU** at 240-350 ms, which
is acceptable off the always-run path. Spike S6 must confirm that GPU and CPU vectors agree.

**How much the local model can read** (measured 2026-11-08, battery, Qwen3.5-2B Q4_K_M, vesper's
server flags, one run each on repeated synthetic text, 48 tokens generated):

| Context | Card peak | Prompt | Total time | Prefill | Generation | Temperature |
|---|---|---|---|---|---|---|
| 4,096 (today) | 1,457 MiB (71%) | 3,817 tokens | 11.8 s | 342 tok/s | 40 tok/s | 60 C |
| 6,144 | 1,483 MiB (72%) | 5,865 tokens | 18.0 s | 340 tok/s | 37 tok/s | 63 C |
| 8,192 | 1,509 MiB (74%) | 7,913 tokens | 24.7 s | 329 tok/s | 40 tok/s | 65 C |

More context costs only 13 MiB per 1,000 tokens, so the card is not the limit; time is. Under the
existing `local_llm.Limits`, 6,144 fits (1,483 x 1.10 = 1,631 MiB, allowed 1,638) and 8,192 does
not (1,660 MiB). So **default answers stay at 4,096, and a deep mode uses 6,144**. Going higher
would mean loosening a safety limit, which needs its own measurement. `Variant.gpu_mib` is measured
at 4,096 only, so a per-context figure has to be added.

**Time for one answer** (estimated from the numbers above, GPU, model already loaded):

| Step | Default | Deep |
|---|---|---|
| Embed the question on the CPU | 0.35 s | 0.35 s |
| Word and meaning search | 0.1 s | 0.1 s |
| Rerank 20-30 passages (target, S2) | up to 1.5 s | up to 1.5 s |
| **The evidence is on screen** | **about 2 s** | **about 2 s** |
| Read the prompt (1,400 / 3,800 tokens at 340 tok/s) | 4.1 s | 11.2 s |
| Write the answer (250 / 500 tokens at 40 tok/s) | 6.3 s | 12.5 s |
| Check its sentences (target, S5) | 1-3 s | 2-4 s |
| **Total** | **about 13-15 s** | **about 28-30 s** |

Writing the answer costs more than reading the evidence, so short answers matter more than short
prompts. A model that has been unloaded adds a few seconds.

**The library's size** (estimated, about 250 tokens a chunk):

| Part | Chunks | GPU at 2.34/s | CPU at 0.53/s | bge-small at 10.7/s |
|---|---|---|---|---|
| About 40 books (10.8M words) | 58,000 | 6.9 h | 30 h | 1.5 h |
| About 1,500 papers | 65,000-80,000 | 7.7-9.5 h | 34-42 h | 1.7-2.1 h |
| **Together** | **123,000-138,000** | **14.6-16.4 h** | **65-72 h** | **3.2-3.6 h** |

That is two or three nights on the GPU, and about 540 MiB of vectors at 1,024 dimensions, 150 MB
of text and 100 MB of word index. One new paper (about 50 chunks) embeds in about 20 s on the GPU
or 95 s on the CPU; a 300-page book (about 650 chunks) in about 5 minutes or 20 minutes. All of
this assumes the measured speeds hold through a long run, and a thin laptop may throttle, so P3
measures it.

**Retrieval so far** (measured, the corpus slice, your repository's documents and code):

| Embedder, hybrid with BM25 | Recall@1 | Recall@5 |
|---|---|---|
| bge-small | 48.4% | 90.3% |
| EmbeddingGemma-300M | 51.6% | 93.5% |
| Qwen3-Embedding-0.6B | 64.5% | 96.8% |

BM25 alone reached 87.1% at 5. A reranker (Qwen3-Reranker-0.6B) added 12.9 points at 1 but took a
median of 186 s per question on this CPU, so a much smaller one is needed (S2).

**PDF parsers** (claimed: one author's CPU benchmark on 4 vCPU, 1,403 PDFs, to be checked on real
pages in S3):

| Parser | Overall score | Time per page | RAM | Maths from arXiv |
|---|---|---|---|---|
| MinerU basic (ONNX) | 74.6 | 6.2 s | 4.6 GB | 77 |
| marker, fast | 58.3 | 24.2 s | 12.3 GB | not noted |
| Docling | 53.4 | 4.3 s | not noted | not noted |
| pymupdf4llm | 37.5 | 0.85 s | not noted | 0 |

MinerU's 4.6 GB of RAM is more than was free when measured, so S3 must also test it in a memory
limit.

**Contextual retrieval** (claimed, Anthropic): failure to retrieve in the top 20 falls from 5.7% to
3.7% with context added to chunk embeddings, 2.9% with contextual BM25 as well, and 1.9% with
reranking. Generating 75 tokens of context for 130,000 chunks would take about 68 hours of
generation alone on the MX450, so the plan gets the cheap version from the document's own headings
and treats model-written context as something to test on a subset only.

**Memory** (claimed, LongMemEval, ICLR 2025): GPT-4o scored 0.870 given only the right evidence and
0.606 given the full history, so retrieval quality matters more than the model. Adding extracted
facts to the search keys raised recall by 9.4%, and adding time awareness raised temporal recall by
11.3%. Vendor memory benchmarks disagree badly (one vendor claims 92-94%; one independent test of
its open-source edition found 32.4%), so vesper builds its own slice.

## 9. The rules this plan lives under

| Rule | Where it bites | What this plan does |
|---|---|---|
| Invariant 5: nothing over 50 ms or generative on the always-run path | New retrieval and context steps | All new work happens after the router has chosen a model answer, or in a job. Cue checks on every request stay in microseconds. |
| Invariant 6: every change reversible or confirmed | Humanizer edits, applying a build | Through the undo journal only, after review. |
| Invariant 7: generated code untrusted | Everything the loop produces | Runs only in the Docker sandbox. Never a host fallback. |
| Invariant 8: measure or do not ship | Every phase | Slices are written before the code they judge. |
| Invariant 9 and "self-modifying core" | The build loop | It refuses to build inside vesper's own repository, and its output never registers as a capability. |
| Knowledge graph (banned) | "Know everything" | `kb_terms` maps a term to the passages that define or use it. No entities, no edges. |
| Memory taxonomy (banned) | Memory "to the max" | Named stores, each with a stated query (P7's table). |
| Consolidation, learned forgetting (banned) | Digests | A digest is the rolling summary the four-stores design already allows. It is derived, never replaces the raw turns, and deletion stays TTL plus explicit delete. |
| Online learning (banned) | Profile | The profile changes only by lines you accept. |
| Custom embedder or reranker (banned) | K3 | Off-the-shelf models only. Only the choice among them is measured. |
| General workflow DSL (banned) | Templates | One fixed state machine. A template is data for it, with no control flow. |
| Debate and ensembles (banned) | The evaluator | One maker, one checker, and tests decide. The checker is a verifier. |
| Prompt rewriting (banned) | Query analysis | Rules add filters and boosts. Your words reach the model unchanged. |
| Local model above 1.5B in RAM (banned; 2B on the GPU is the measured exception) | K4 | Every candidate must fit on the MX450 under `Limits`, at most 2B as you asked. |
| Every other new capability needs gap evidence or a written decision | Everything new | This plan, once you accept it, is that written decision. P0 records it. |

---

# Part C. The phases

## 10. Standing rules for every phase

1. One branch and one pull request per phase; the owner merges. Commit only when asked.
2. Load `vesper-guardrails` and the task's skill first. Write slices and tests before the code.
3. Every new capability ships in one commit with its spec, handler, check, tests, golden entries
   and a measurement, after `vesper capabilities check`.
4. Every new store is encrypted with the trace key whenever the trace store is, is registered in
   `safety/derived.py` so `forget` and `purge` reach it, and has a conftest guard that keeps tests
   off the real one.
5. **The ship gate**, for any phase that can change behaviour: golden set with 0 wrong and 0.0%
   false dispatch, recorded with `vesper eval --record`; replay against `main` with every changed
   decision explained; the phase's own slice with its asymmetric counterpart (for example, recall
   with false answers); p50 and p95 with the power state stated; the full suite on a frozen tree
   with the source hash the same before and after.
6. Nothing switches itself on. Anything that listens, runs at night, spends money or uses inferred
   data stays off until the owner types the command.
7. Targets may change only before the first run of the code they judge, and the change is recorded.
8. A slice used to fix something is spent. The measure is always a fresh one, as W16's rubric did.
9. Update the handover at the end of each phase. New stores are additive, so rollback means
   reverting the code and deleting one folder.

---

## P0. Freeze, instruments and spikes (2-3 sessions)

**Objective.** Make every later claim measurable, and settle the unknowns with numbers before the
design depends on them.

**Build.**

1. Record the pause in `documents/world-class-assistant-implementation.md` and CLAUDE.md's
   checkpoint, and note this plan in `documents/capability-expansion.md` as the written decision.
2. Create `documents/knowledge-memory-implementation.md`, the running handover.
3. Write five slices before any code they judge:

| Slice | Contents | Headline, with counterpart | Baseline today? |
|---|---|---|---|
| `golden/knowledge.yaml`, a dev set and a fresh set, over a pinned mini-library of about 10 books and 100 open papers | About 300 questions: 35% definitions and facts, 15% derivations, 10% comparisons, 10% computed, 10% "where is X defined", 20% unanswerable; each with the phrases its evidence must hold | Recall@5 with false answers on unanswerables; citation precision with unsupported sentences | Yes: `core/grounded` with bge-small |
| `golden/self_knowledge.yaml` | About 200 questions: can you, how do I, what's off, what do you need, what can't you do, on stated machine states | False "I can" with false "I can't" | Yes |
| `golden/personal_memory.yaml` | One synthetic owner, about 100 sessions over 6 months, about 250 questions: extraction, multi-session, temporal, updates, abstention, and intrusion. Beside it (open-source review), the public LongMemEval cleaned set, 500 questions, MIT, for a number others also publish (ReMe claims 89.4%, model unnamed) | Accuracy per category with intrusion rate | Yes |
| `golden/humanize/` | 60 passages by people and 60 by machines on matched topics, TeX and Python fixtures, each with protected spans and meaning checks | Tell reduction with meaning preserved | No |
| `golden/loop_bench/` | 12 small build tasks with hidden tests, plus six scripted makers: good, lazy, cheating, stuck, oscillating, over budget. AutoGPT's AG Benchmark (MIT, the `classic/benchmark` folder only) adds outside tasks (open-source review) | Hidden-test success with false "done" | Single-shot `code.delegate`, only with a budget |

4. Run the spikes, each throwaway, with results in `documents/knowledge-spikes.md`:

| # | Question | Candidates | Pass bar | Decides |
|---|---|---|---|---|
| S1 (done) | How large can the context be? | 4,096 / 6,144 / 8,192 | Inside `Limits` | Deep mode at 6,144 |
| S2 | Which reranker fits on the CPU? | ms-marco-MiniLM-L6-v2 and bge-reranker-base, ONNX int8 | 20 passages in 1.5 s or less, and it must help recall@1 | P4 |
| S3 | Which parser keeps maths? | MinerU basic, Docling, Granite-Docling on the MX450, PyMuPDF | 50 hand-checked pages from books and papers: equation recovery, seconds per page, peak RAM under a limit | P3 |
| S4 | Which model of at most 2B is most faithful? | Qwen3.5-2B, QwenPaw-Flash-2B (open-source review: an Apache-2.0 agent fine-tune of the same base; its Q4_K_M file is 1.45 GiB against the incumbent's 1.30, so it may not fit `Limits` and may need an IQ3 quantisation from its weights), LFM2-1.2B-RAG, Pleias-RAG-1B, LFM2.5-1.2B-Instruct, Granite 4.0 1B, DeepSeek-R1-Distill-Qwen-1.5B; OLMo 2 1B and Gemma 3 1B as floors | Closed-book and with perfect evidence: citation precision, unsupported sentences, abstention, tokens per second, and the card's peak under `Limits` | P5 |
| S5 | What decides if a passage supports a sentence? | `evidence.supports` alone, MiniCheck-Flan-T5 (pickle weights, so convert in an isolated step first, and never run its bundled code), a small NLI cross-encoder | Precision on a labelled set, under 300 ms a sentence | P5 |
| S6 | Do GPU and CPU vectors agree? | The same GGUF on both | Mean cosine at or above 0.999, and the same top 5 on the slice | P3 |
| S7 | Encrypted store at 150,000 chunks | Time to load the matrix; FTS5 under SQLCipher | Load under 10 s; word search p95 under 300 ms | P2, P4 |
| S8 | Which embedder and dimension? | bge-small, EmbeddingGemma, Qwen3-Embedding, bge-m3; 1,024, 512, 256 | Recall@1 and @5 on the knowledge slice | P3, P4 |
| S9 | What chunk size? | 200, 350, 500 tokens | Recall@5, and tokens of evidence needed per correct answer | P3 |
| S10 (open-source review) | Can a sealed worker reach only vesper's model proxy? | A Docker internal network, and a local OpenAI-compatible proxy that forwards through `core/providers.stream_chat` | Any other address is refused; the provider key never enters the container | P10 |

**Acceptance.** Five slices committed with versions; baselines recorded; every spike row has a
number and a written decision; golden set and replay unchanged, as nothing routes differently.

**Owner's steps.** D1 and D2; a look at Part E; approve about 5 GB of candidate model downloads.

**Risks.** Slices written by the assistant flatter the system; P12's real-question slice is the
final word. If S4 shows no small model cites reliably, the design falls back to extractive answers
(evidence only, plus a short gist) by default.

---

## P1. M1: self-knowledge (1-2 sessions)

**Objective.** "It should know very well what it can do." A true answer about this machine, today,
without a model guessing.

**Build.**

1. `core/selfmodel.py`: `Ability(id, what, how_to_ask, needs, state, why)`, computed from the
   registry, health marks, `core/connectors.py`, every switch's settings (by name and state, never
   a value), `model_registry.selectable`, the programs `core/binaries` resolves, and Docker's state.
2. Five states, each said differently: **ready**; **needs setup** (with the exact command);
   **off until you say**; **degraded** (and why); **not built** (it goes on the wish list).
3. Rule-read question forms in `core/selfwords.py`: "can you X", "are you able to X", "how do I X",
   "what is switched off", "what do you need from me", "what can't you do", "what's new".
4. X is matched against abilities with the resolver's own triggers and vectors. Two close matches
   are both named.
5. "What's new" compares the registry with `data/selfmodel/last_seen.json`.
6. One source of truth: `interpreter.state_now`, `_what_it_can_do` and `core/missing.py` read the
   self-model, so a model's denial of something vesper can do is replaced by rule everywhere.
7. Models get only a compact list of names and states. Values never appear.
8. After P2, vesper's own committed `documents/` are indexed as a library source, so "how does the
   undo journal work?" gets a cited answer. The owner's local-only analysis files are never indexed.

**Acceptance (targets).** `vesper eval --self-knowledge`: 0 false "I can" (a yes for something not
built or not set up), 2% or fewer false "I can't", every "needs setup" gives a command that exists
(checked), p95 under 150 ms, no model call.

**Owner's steps.** None. The answer names what is missing.

**Risks.** Abilities that depend on the world (a key that expired) are shown as last checked, with
the time. `--check` asks the service, on the owner's word.

---

## P2. K1: the knowledge store, source register and "include it" (2-3 sessions)

**Objective.** Any file, paper or folder the owner names goes through every step and becomes
searchable, with a report of what happened.

**Why a separate store.** The corpus is your own files, with a gate tuned to bge-small distances.
The library differs in licence handling, embedder, chunk types and maths. Keeping it apart also
means file questions cannot get worse. The corpus's own rules are reused: `sources.check_source`,
`walk`, credential-named files, masking CRITICAL values at storage, sensitivity per chunk, one
trigger deleting from every table.

**Build.**

1. `memory/knowledge/` (`store`, `ingest`, `parsers/`, `chunkers`, `vectors`), and
   `data/knowledge/knowledge.sqlite`, encrypted with the trace key:

```text
kb_sources(id, kind, title, authors, year, edition, identifiers, domain, licence, licence_class,
           origin, sha256, parser, parse_quality, status, added_by_trace, added_at)
kb_sections(id, source_id, parent_id, ordinal, heading, level, page_from, page_to)
kb_chunks(chunk_no PRIMARY KEY, source_id, section_id, type, text, header, page_from, page_to,
          locator, tokens, sensitivity, may_leave, pair_of)
kb_fts       -- FTS5, over header and text
kb_math_fts  -- FTS5, over normalised LaTeX tokens
kb_vectors(chunk_no, model, dim, vector)
kb_terms(term, chunk_no, kind)     -- defined or used; an index, not a graph
kb_gaps(id, trace_id, domain, reason, asked_at)
```

2. `memory/knowledge/register.yaml`, a reviewed list of seed sources with licence class (Part E).
3. One grammar, `core/knowledgewords.parse` (source `knowledge_in_request`, with a trigger gate per
   capability), like W16's:

| Capability | What | Confirmation |
|---|---|---|
| `knowledge.add` | A file, a folder, an arXiv id or address, a web article's address, or "it" (the session's newest file; two candidates are a question, never a guess). A queued job, resumable. | AUTO for one file or paper; asks with counts over 20 files or 1 GB |
| `knowledge.status` | What is being added, how far, what was quarantined and why | AUTO |
| `knowledge.list` | Coverage by subject: sources, passages, gaps | AUTO |
| `knowledge.remove` | Removes a source from every table and from RAM | CONFIRM |

4. **The pipeline**, each step recorded so a job can resume after a crash:

```text
take the file  ->  identify it (hash, DOI, arXiv id, title, edition; a duplicate stops here)
               ->  guard it (the corpus's rules; size limits; password or DRM said plainly)
               ->  parse (P3 adds maths; P2 uses structured text and PyMuPDF)
               ->  check quality (bad results are quarantined, kept out of search, and reported)
               ->  chunk, classify each chunk, mask CRITICAL values
               ->  store: searchable by words now
               ->  embed: searchable by meaning as vectors arrive
               ->  probe: can each sampled chunk be found again? is the title found?
               ->  report: the knowledge card
```

5. **The knowledge card**: title, authors, year, pages, passages by type, equations, tables, parse
   quality, licence class, what was skipped, and whether meaning search is ready.
6. **Quality checks**: share of pages with text, valid-word rate, heading tree depth, equation
   glyph damage, duplicates. Below the line means quarantine, and the owner may keep it or re-parse.
7. **Editions**: same title with a different hash asks whether it is a new edition. Both are kept,
   and the newest is preferred unless named.
8. **Two ways in without a command**: an inbox folder the owner names (`vesper knowledge inbox
   PATH`, watched by a NOTIFY_ONLY trigger, off until set), and W13's phone share into the inbox,
   which runs nothing until Run.
9. `cli/knowledge.py`: `vesper knowledge [add|status|list|remove|inbox|gaps]`.
10. A request rated above NORMAL is not queued (the job queue's rule, because a job's row is
    plaintext), so it runs in the foreground.

**Acceptance (targets).** `vesper eval --knowledge-ingest` on fixtures (TeX, Markdown, a born-digital
PDF, a scanned PDF, a duplicate, a password-protected file, a credential-named file, a file carrying
hidden instructions), each with the right outcome. A 300-page born-digital PDF is searchable by
words within 2 minutes on AC. A job killed at each step resumes without duplicates. `forget` of the
adding request removes the source from every table and the RAM matrix. 0 wrong on golden.

**Owner's steps.** None. Optional: name an inbox folder.

**Risks.** Grammar collisions with `learn.add_paper`, `research.follow`, `paper.download` and
`corpus`; negatives go in golden first.

---

## P3. K2: maths-aware parsing, typed chunks and the seed library (2-3 sessions, plus nights)

**Objective.** A formula in a book comes out as a formula, and the starting library exists.

**Build.**

1. **A parsing ladder**, best source first:

| Input | First choice | Then |
|---|---|---|
| arXiv paper | arXiv HTML (MathML with LaTeX in `alttext`), or the TeX e-print | PDF last |
| A book as Markdown, notebooks or TeX (D2L, Foundations of LLMs) | The source files | |
| EPUB | Its XHTML | |
| Web article | `web.fetch_clean`'s reader, through `web.get` and the egress gate | |
| OpenStax | Its structured source where available | PDF |
| Born-digital PDF | Per-page routing: PyMuPDF for text pages; pages with maths or tables go to S3's winner | |
| Scanned PDF | S3's winner with OCR | Quarantine if quality is low |

2. Heavy parsers live in `tools/parsers/`, in their own environment, as a separate process with no
   network, a memory cap and pinned model files. The main `.venv` stays clean.
3. **Typed chunks** by rule (`\begin{theorem}`, "Theorem 3.1", "Proof.", "Definition", "Example",
   "Exercise", "Solution"), falling back to prose. Theorem and proof are linked, as are exercise
   and solution (`pair_of`).
4. **Chunks describe themselves**: `Book > Chapter > Section` in a header that is indexed and shown
   in citations. The size comes from S9, never cutting inside an equation, code block or table row.
5. **`kb_terms`** fills from definitions, index pages and bold or emphasised terms by rule.
6. **The GPU lease** (section 12) and the night shift: `vesper knowledge build`, typed by the owner.
7. **The seed library**: `vesper knowledge seed plan` writes the list for review, `seed fetch`
   respects each source's rate limit (arXiv: one request per 3 s, one connection, via
   `export.arxiv.org`), and `seed build` runs on AC only, pausing above 80 C and resuming.
8. **Choosing papers by rule, then by you**: OpenAlex citations within year windows and topic, plus
   your followed research topics. You review the list, and vesper never crawls arXiv as a whole.

**Acceptance (targets).** On 100 hand-labelled pages: equation recovery 90% or better, heading tree
95%, chunk type 90%, exercise and solution pairing 90%. Library built with 95% or more of sources
clean, and every quarantined one has a stated reason. Night-shift throughput reported as measured.
A long run never exceeds the thermal or memory limits.

**Owner's steps.** Approve the source list; put owned books in the inbox; plug in for the nights;
type the build command.

**Risks.** Parser quality below the benchmark's: keep to structured sources and reduce the PDF share.
Throttling: slower nights, not a failure.

---

## P4. K3: retrieval (2 sessions)

**Objective.** The right passage in the top 5, and an honest signal when there is none.

**Build.** `memory/knowledge/retrieve.py`:

1. **Query analysis by rule**: domain, question type (definition, derivation, comparison, computed,
   location), and symbols. These only boost, so a wrong guess cannot hide a result.
2. **Four ways of finding a passage, fused by RRF (k = 60)**: BM25 with headers weighted, dense on
   the RAM matrix, maths tokens, and term hits (a definition of the term asked about).
3. **Rerank** the top 30 down to 8 with S2's winner, at most 3 per source unless a source is named.
4. **Small-to-big**: retrieve the small chunk, read its section or linked proof when budget allows.
5. **Extractive, citation-safe compression** to the budget: whole sentences selected by score,
   never reworded, equations kept whole, and any sentence a citation relies on protected.
6. **An answerability gate**: logistic regression on retrieval features (top scores, score gaps,
   term hits, domain match), temperature-calibrated, in the same plain-JSON form as the triage heads.
7. `knowledge.search`: passages with citations and no model, the "what does the library say" answer.
8. **Filters from the words**: "in Bishop", "from chapter 3", "in my physics books".
9. A RAM guard: if loading the matrix would leave under 1.5 GB, word search alone runs, and says so.

**Each part earns its place by ablation.** BM25 alone, then adding dense, maths, terms, rerank and
compression. A part that does not help on the slice is removed. Model-written context headers are
tested only on a subset, and only if retrieval falls short of target.

**Acceptance (targets).** Recall@5 90% or better, recall@1 60% or better on the fresh slice;
retrieval p95 under 2.0 s on CPU; gate ECE 0.05 or less; 10% or fewer unanswerables passed.

**Owner's steps.** None.

**Risks.** Too few positives to train the gate, as happened in the corpus. Then a measured rule
over distances is used instead, stated as such, as `core/grounded.needed` did.

---

## P5. K4: cited answers from the local model (3 sessions)

**Objective.** The owner's request, delivered: a local model of at most 2B answers from the
knowledge base, and every sentence can be traced.

**What it looks like.**

```text
You: what is the evidence lower bound and where does it come from?

From your library (1.9 s)
 [1] <book>, <chapter and section>, p. <page>: "<the passage, word for word>"
 [2] <another book>, <section>, p. <page>: "<the passage, word for word>"

Explanation (local model, 13 s, all 6 sentences checked)
 The ELBO is a lower bound on the log evidence ... [1]
 ...
 Left out: 1 sentence the passages did not support.
```

**Build.**

1. **Where it sits.** On the model route after the router has chosen a model answer: your files,
   then the knowledge base, then trusted web sources, then the general model. A request that
   dispatches a capability is unaffected, so golden routing stays stable. `knowledge.ask` ("from my
   library", "according to my books") always uses it. The implicit path has its own switch, on once
   this phase ships and you agree.
2. **`core/knowledge_answer.py`**, beside `grounded.py`: retrieval, evidence shown, then a
   `local_only` model step (the attribute built for mail triage), prompt `know-1`.
3. **The budget.** Default: 900-1,200 tokens of evidence at context 4,096. Deep: up to about 3,600
   at context 6,144 ("explain in depth", "derive it fully"). System prompt about 150 tokens.
4. **Templates by question type**, chosen by rule: definition, derivation (the book's own steps,
   explained, never reinvented), comparison, procedure.
5. **Verification, in order**:
   - every `[n]` names a passage given;
   - every sentence is supported (`evidence.supports`, then S5's winner when the rule cannot say);
   - every formula and number is in a cited passage or was computed;
   - an unsupported sentence is dropped and counted, one repair is allowed, and if too little is
     left the answer is "these passages are the closest; I could not write an explanation I can
     stand behind", with the passages shown.
6. **Computing.** Simple algebra, calculus and arithmetic go to SymPy through an AST allow-list
   (numbers, symbols, operators, a short list of functions), in the sandbox with a timeout. Never
   `sympify` or `parse_expr` on raw text: both reach `eval`. Physical constants come from the
   CODATA source already wired in.
7. **Model admission.** The incumbent stays unless S4's winner beats it on this slice. A model is
   added as a pinned `Family` under `Limits`. It answers; it never dispatches.
8. **Follow-ups**: "explain step 2 more simply" reuses the same passages.
9. **Spoken answers**: two or three sentences, with the detail on the page.
10. **Open at the page**: a citation opens the source at its page, through `app.open`'s gate.
11. **Hosted switch**, off by default (D4): only passages of licence class `open`, rated NORMAL.
12. **Never cached**, as with the corpus. Traced as `decision_detail.knowledge` (ids and numbers),
    stages `7_knowledge` and `13_knowledge`, and a `knowledge@know-1` row.
13. **Gaps**: an unanswered question becomes a `kb_gaps` row. `vesper knowledge gaps` lists topics.
14. **Library text is untrusted** (section 11): the attack catalogue gains cases before this ships.

**Acceptance (targets, on the fresh slice).** Citation precision 95% or better; unsupported
sentences 5% or fewer; false answers on unanswerables 5% or fewer; every number and formula shown
is in the evidence or computed; evidence on screen under 2.5 s; p50 15 s or less and p95 35 s or
less, model loaded. Nothing leaves the machine with the switch off (tested with sockets refused).

**Owner's steps.** Try it on real questions; say whether the implicit path should be on.

**Risks.** Citation fidelity at this size is the largest unknown in the program. The fallback from
P0 stands: extractive evidence with a short gist.

**Rollback.** Switch the implicit path off. `knowledge.ask` and the store remain.

---

## P6. M2: remembering conversations (2 sessions)

**Objective.** "About our conversations ... across the chats and sessions."

**Build.**

1. **Session digests** (`memory/digests.py`): for each finished conversation, its topics, decisions,
   files, and what was left open, with the trace ids behind each. Extractive first (rules over
   turns). A local-model summary is added only if the slice shows a gain. A digest never replaces
   raw turns, and `forget` of a turn rebuilds its digest.
2. **Word search in the automatic recall**: `core/past.py` already searches words and meaning
   together when a cue fires. `conversation_memory`, which needs no cue, uses meaning alone, and
   gains the same hybrid search.
3. **Fact-augmented keys**: during idle time the local model lists the facts in each turn and adds
   them as search keys. Kept only if the slice shows at least 3 points of recall.
4. **Dates in recall**: "last Tuesday", "in March", "two days ago" read by the reminders' own date
   rules and turned into a filter.
5. **Open loops**: unfinished tasks, undecided questions and commitments, said on "where were we?"
   and in the briefing. Never a notification.
6. **Recall without a cue**: `conversation_memory`'s related-session search uses digests first.
7. `core/past.py` remains the entry point. The imported history stays local only (your 2026-10-04
   rule), and hosted models still see only exchanges they answered then.
8. **Real messages first** (open-source review, from Hermes): recall shows the actual past messages,
   which costs no model call, and offers a digest only as a second layer. Each digest line links to
   the turns it came from, as ReMe's notes link to their sources.
9. **Background work waits for an idle GPU** (from Hermes), through the GPU lease in section 12.

**Acceptance (targets).** On `personal_memory.yaml`: multi-session recall@5 85% or better, temporal
85% or better, abstention 90% or better, each compared with today's baseline. On LongMemEval cleaned
(open-source review), retrieval recall is reported on its own, and answers are reported with the
model named, since the published scores are not comparable across models. Forget reaches every
digest. New steps stay inside the model route's budget.

**Owner's steps.** None.

**Risks.** A digest can misstate a conversation. Each carries its trace ids and is shown as a
summary, with the original available.

---

## P7. M3: knowing you, and one context broker (3 sessions)

**Objective.** "About my personal interests and about me", with you in control of every line.

This goes further than W05, which built no inference at all ("no inferred preference is saved").
Your request changes that, and the roadmap's W05 condition is kept: inferred preferences stay
separate until you approve them.

**The named stores, each with its stated query.**

| Store | The query it answers | Where it lives |
|---|---|---|
| Conversation buffer | What were we just doing? | Trace store |
| Digests | What happened in that session? | `memory/digests.py` |
| Turn index | Have I asked or said this before? | `memory/corpus/conversations.py` |
| Owner facts | What has the owner told me to remember? | `memory/facts.py` |
| Profile candidates | What might be true that the owner has not confirmed? | `memory/profile.py`, **never given to a model** |
| Interest profile | What is the owner working on or learning lately? | Computed by rules, not stored as fact |
| Project state | What are this project's decisions and constraints? | `memory/projects.py` |
| Self-model | What can vesper do now? | `core/selfmodel.py` |

**Build.**

1. **Candidates**: rules first, then the local model with grammar-constrained JSON (statement,
   category, the exact words it came from). A candidate whose evidence is not found word for word
   in that turn is discarded. **Never a hosted model.**
2. **Sensitive topics** (health, money, legal, relationships, identity): only a first-person
   statement by you counts, never an inference, and the line is marked local only.
3. **Review**: `vesper memory review`, and a page view, in batches of 20 or fewer: accept, edit or
   reject. A rejected line is tombstoned by hash and never proposed again.
4. **Accepted lines become facts**, with their origin kept, so existing scope, expiry, replacement
   and `forget` all apply.
5. **Interests** by a stated formula: counts of topics from your questions, followed research, W16
   goals and active projects, with an exponential decay whose half-life is stated (60 days to
   start). "What am I into lately?" shows the counts behind the answer.
6. **The core card**: at most about 120 tokens (name, standing preferences, current projects,
   level by topic from W16). Hosted models get only the fields marked may-leave.
7. **`core/context_broker.py`**: one place decides what each model call gets. Each store has a gate
   and a budget per model. Everything is additive, stable context first, your words untouched.
   Traced as ids and counts only.
8. **Raise the fact cap** from 500 to 5,000 once the matrix product is measured there (2.6 ms at 500).
9. **`vesper memory why [id]`** and the inspector: what was used for an answer and where it came from.
10. **Personalisation is bounded**: a profile line may change style and level, never facts,
    permissions or what a gate asks.
11. **A taint gate** (open-source review, from OpenClaw): candidates come only from words you typed.
    Tool output, web pages, mail, pasted text and documents can never become a profile line, using
    W02's provenance marks.
12. **Every candidate is scanned before it can be kept** (from Hermes): injected instructions,
    requests to send credentials, and invisible Unicode are blocked.
13. **The core card is frozen for a session** (from Hermes), so hosted prompts keep a stable prefix for
    caching and a mid-session change takes effect next session. Hosted models may get a larger card
    than the local one; Hermes uses about 1,300 tokens, and the budget is set per model.
14. **A readable copy** (from ReMe and OpenClaw): `vesper memory export --markdown`, typed by you,
    because memory you can read is memory you can trust. The live store stays encrypted.

**Acceptance (targets).** Candidates: 80% or better precision on the synthetic owner, 100% with real
evidence spans. 0 candidates from tool output, pasted text or documents, and hostile candidates
blocked 100%. Updates: the newest value wins 95% or better. Intrusion (memory used when it should
not be) 2% or lower. No local-only line in a hosted prompt (tested by reading the real request,
including under attack cases). Broker p95 under 30 ms. 0 candidates reach a prompt before acceptance.

**Owner's steps.** D5 and D6. Then, if you want it: `vesper memory review`.

**Risks.** Wrong or uncomfortable inferences. That is the reason for review, tombstones and showing
the source words. If reviewing feels like a chore, the feature stays off without loss.

**Rollback.** Delete `data/memory/profile.sqlite`; the broker falls back to today's context paths.

---

## P8. H: the humanizer (2-3 sessions)

**Objective.** Writing that sounds like you, with the facts locked.

**Policy, stated once.** It is a voice and clarity editor. It has no AI-detector score as a goal
and makes no claim about detectors. Wikipedia's own guide warns that its signs are "only potential
signs of a problem" and that detectors have "non-trivial error rates". The tool says so when asked,
and reminds you of the venue's rules when the file is a paper.

**Build** (`core/humanize/`, `core/humanizewords.py`, `core/banks/tells.yaml`):

1. **Protected spans**, by parser, replaced with placeholders before anything is rewritten:
   - text and Markdown: code, links, numbers, names, quotations, citations;
   - TeX (`pylatexenc`): all maths, `\cite`, `\ref`, `\label`, commands and environments;
   - Python (`libcst`): everything except comments and docstrings.
2. **`humanize.lint`** (a TOOL): reports tells with line numbers, and changes nothing. The catalogue
   is Wikipedia's "Signs of AI writing" and the patterns in `blader/humanizer` (both attributed):
   AI vocabulary, inflated significance, trailing -ing clauses, vague attribution, avoiding "is",
   negative parallelism, rule of three, Markdown habits in prose, em dashes, chatbot residue,
   placeholders.
3. **Rules before models**: a tell with a safe mechanical fix is fixed by rule. Only flagged units
   go to a model, never the whole document.
4. **`humanize.apply`** (an ACTION, CONFIRM): the local model rewrites flagged units with
   placeholders kept. Hosted only for NORMAL text, on your word, per document.
5. **The voice profile** from samples you choose: sentence length, punctuation, contractions, common
   words, passive rate, and a few short examples, stored locally. Your voice overrides the tell list.
6. **Verification of every edit**: placeholders, numbers and citations identical; two-way meaning
   check with S5's checker; length within bounds. Python: AST equal apart from docstrings. TeX: maths
   hash equal, and it compiles before and after when MiKTeX is registered.
7. **Refactor mode for Python** (names and structure), only on your word: tests must pass, in Docker.
8. **Review by hunk**, in the terminal and on the page. Accepted edits go through the undo journal.
9. **An audit trail**, written beside the output and kept out of the file itself: each edit, why,
   by rule or model, and the checks it passed.
10. **Words**: "humanize this", "make it sound like me", "check for AI tells". `cli/humanize.py`.

**Acceptance (targets).** Protected spans identical 100% of the time, with deliberate breaks caught.
Tell density down 70% or more on machine-written passages, and human passages barely changed (false
alarms under 1 per 1,000 words). A blind A/B by you: at least 20 decided pairs, sign test p of 0.05
or less, the same bar as model admission. No meaning-check failure in applied edits.

**Owner's steps.** D8; choose your samples; the blind A/B.

**Risks.** A 2B model may rewrite blandly. Rules carry more of the load, and the hosted option exists
for NORMAL text. The owner's preference decides.

---

## P9. L1: the loop kernel (2 sessions)

**Objective.** The control system, proven on stand-ins that cost nothing.

**The model.** Loop engineering means building the system that prompts, checks and iterates, so you
stop being the one who does. Its parts map to a control loop:

| Control term | In vesper |
|---|---|
| Setpoint | `requirements.json`, locked by hash |
| Sensors | Tests, lint, scans, mutation, run by vesper in Docker |
| Error | Which requirements fail, and how |
| Controller | The kernel's strategy ladder |
| Actuator | One coding agent run, fresh context, no shell |
| Plant | An isolated copy of the project |
| Disturbances | Flaky tests, bad patches, a provider outage |

The field agrees on the shape. Anthropic's harness work found that models praise their own work, so
a separate evaluator is easier to tune, and that a solo run cost $9 with a broken core feature
where the harness cost $200 and worked. Its other findings: a feature list where only `passes` may
change, one feature at a time, fresh context with state on disk. Osmani's cautions: unattended
mistakes, "done" as a claim, cost, and comprehension debt.

**Build** (`jobs/build/`, `memory/builds.py`):

1. **A fixed state machine**, on W03's and W04's durability. It is not a workflow language.

```text
INTAKE -> PLAN -> [owner] -> DESIGN -> [owner] -> DEVELOP <-> VALIDATE -> DOCUMENT -> [owner] -> APPLY
                                                     |
                     stop: done | stalled | oscillating | out of budget | tampered | owner said stop
```

2. **The requirements file**: only `passes` may change, and only vesper's validator changes it. Its
   hash and the hidden tests' hashes are stored in vesper's own store. A mismatch stops the run.
3. **Sensors** run by vesper. The agent never runs anything.
4. **The ratchet**: a snapshot is accepted only if no previously passing check regressed. Otherwise
   the copy goes back to the last good snapshot.
5. **Stop conditions**: the same failure signature three times (failing test ids, exception types,
   top frame); a tree hash seen before; budgets for attempts, wall time and money.
6. **The strategy ladder**: fix with the failure output, then a fresh start with the design, then
   split the unit, then ask you. Tried in that order and never skipped.
7. **The flight recorder**: each iteration's inputs, diff, sensor results and cost, viewable with
   `vesper build show`.
8. **A decision inbox**: small questions are answered with a recorded default so the loop keeps
   moving, and you review them later. Large ones stop it.
9. **Durability**: each agent run is journalled before it starts, because it spends money. After a
   crash the state is read back, never assumed, so nothing is paid for twice.
10. **Budgets** through `--max-turns`, `--max-budget-usd` (a client-side estimate, so vesper also
    counts what the agent reports) and a hard wall-clock limit.

**Acceptance (targets).** `vesper eval --loop-bench` with the six scripted makers: every stall,
oscillation, budget and tamper case caught 100%; a kill at every state resumes correctly; the
ratchet never lets a regression through; 0 budget overruns; no real agent run in this phase.

**Owner's steps.** None.

**Risks.** Over-building. Anthropic's advice is to start simple and re-examine the harness with
each new model, so the bench can switch off any part and measure what it was worth.

---

## P10. L2 and L3: plan, design, develop, validate (4 sessions)

**Objective.** Your four stages, each with something checkable at its end.

**Plan.** From your words, `PLAN.md` holds objectives, requirements, non-goals, risks, assumptions,
open questions and a budget, and `requirements.json` holds checks. Rules then confirm that every
objective maps to a requirement, every requirement has a machine check or is explicitly marked
manual, and no placeholders remain. **You approve it.**

**Design.** `DESIGN.md`, decision records, interfaces, a file plan, a test strategy, and work units
as a dependency graph, citing the knowledge base where relevant. Then **acceptance tests are
written in a separate context from the one that will write the code**, and hash-locked. They must
fail on an empty skeleton, so a test that passes on nothing is rejected. Rules confirm every
requirement maps to units and tests, and the graph has no cycles. **You approve it**, shown a plain
summary of what the tests assert.

**Develop.** One unit at a time, test-first:
- a fresh context each iteration, with a structured handoff (unit spec, interfaces, relevant files,
  its visible tests, the last failure);
- the existing `code.delegate` restrictions: isolated copy, no `.git`, tools limited to Read, Edit,
  Write, Glob, Grep and NotebookEdit, no MCP, no project settings;
- hidden acceptance tests report only a requirement id and failure category to the agent;
- edits outside the unit's allowed paths are refused.

**Validate.** The whole product in the pinned offline container:
- acceptance tests and a requirement-by-requirement table;
- `factory/mutate.py`, at least 60% of mutants caught;
- lint, secret scan, dependency and licence checks;
- **one independent evaluator** in a fresh context with the requirements, diff and results, scoring
  each criterion against a hard bar. It is calibrated on seeded defects first and cannot approve on
  its own: the tests must pass as well;
- W01's goal engine decides "done". At most three rounds back to Develop.

**Environment.** Real projects need dependencies, which the container currently refuses (D9). A
single locked step with the network on builds an image from a lockfile you approved, and everything
after it runs offline.

**Adapters** behind one interface: Claude Code; Codex if installed; a hosted-patch maker for small
NORMAL work on the free models; a scripted maker for tests. The local 2B model is not a maker: at
4,096-6,144 tokens of context it cannot hold a unit's files, its tests and a failure together. It
has not been measured at this job, and the bench can test it later if you want that.

Two additions (open-source review):

- **An ACP client.** The Agent Client Protocol is JSON-RPC over stdio, the same shape as vesper's MCP
  code. About 60 agents speak it, including Claude Code and Codex through adapters, Gemini CLI, Qwen
  Code, OpenCode and Hermes. An agent asks permission with `session/request_permission`, and **vesper
  answers by rule**: `allow_once` for an edit inside the unit's allowed paths, `reject_once` for
  everything else, and never `allow_always`. Each agent still passes the intake protocol in the master
  plan, and the direct Claude Code path stays.
- **Open Interpreter as the free-model worker**, so a build need not spend your Claude plan. It reshapes
  prompts and tools for each model family and accepts any OpenAI-compatible provider. Because it runs
  commands, and generated code runs only in Docker, it runs inside the sealed container, and its only
  way out is vesper's local model proxy (S10), so every call still goes through `stream_chat`, the
  egress gate and the governor, and the key never enters the container. Only NORMAL work goes to free
  models. No published benchmark backs its claim, so the loop bench decides whether it stays.

*As built (2026-11-09): Open Interpreter is not built, it needs an approved install; Codex would be
registered as an ACP agent. `build.approve` is the second ACTION, and its yes at the design is what
spends. See the handover.*

**Capabilities** (`core/buildwords.py`): `build.start` (ACTION, CONFIRM, a job, showing budget and
folder), `build.status`, `build.approve`, `build.answer`, `build.stop`, `build.show`.

**Acceptance (targets).** With stand-ins: false "done" 0; tampering caught 100%; vacuous tests
rejected 100%; budget overruns 0. Evaluator on seeded defects: 80% or more caught, 20% or fewer false
alarms. **With a real agent, only with your yes and budget**: hidden-test success better than
single-shot on the bench (sign test), with cost per success reported.

**Owner's steps.** D7, D9. Approve the first plan and design. Set a budget for the first real run.

**Risks.** Cost and unattended mistakes; hence budgets, owner gates and a sealed container. Agent
behaviour changes with each model, so the bench is re-run on a model change.

---

## P11. L4 and L5: the documenter and templates (2-3 sessions)

**Objective.** Your fifth stage: documents that are true, and repeatable kinds of build.

**Build.**

1. **Documents written from evidence**, into the build's copy: `README.md`, as-built
   `ARCHITECTURE.md`, decision records, `RESULTS.md`, `CHANGELOG.md`, limits, and `WALKTHROUGH.md`.
2. **`RESULTS.md`** is built from the flight recorder and sensors. A number without an evidence id
   cannot appear.
3. **`WALKTHROUGH.md`** is what keeps you the engineer: what was built, why, where to start reading,
   what the tests do not cover, and what to check by hand.
4. **Documents are verified**: paths exist, commands run in the container and do what is claimed,
   every number traces to evidence, W09's report checks apply, and the humanizer lints the prose
   (never changing a technical fact).
5. **Apply**: "apply build 3 to D:\projects\foo" goes through `code.apply_agent_changes`' path: the
   undo journal, a conflict check, never over a file you changed. **Vesper never commits, pushes or
   merges**, and refuses vesper's own repository.
6. **Templates as data**, for a fixed pipeline: an AI agent, an ML experiment (through W11's
   reproducible runs), a research report, a library.
7. **Automations**, off and NOTIFY_ONLY: for example, "tests started failing on project X" arrives
   in an inbox as a proposed build, and nothing starts without you.

**Acceptance (targets).** On every bench build: 100% of named paths exist, 100% of listed commands
run, 100% of numbers trace to evidence, with deliberately wrong documents caught. You can answer five
questions about a build from the walkthrough alone (a check by you, on the first real build).

**Owner's steps.** Read the first walkthrough and say what it missed.

**Risks.** Documents grow long and unread; the walkthrough has a length limit.

---

## P12. Integration and field test (2-3 sessions)

**Objective.** The four tracks working together, measured on your real use.

**Build.**

1. The build loop's Design stage cites the library; the documenter uses the humanizer.
2. W16: practice and explanations can come from the library.
3. `research.digest` proposes additions; `kb_gaps` proposes what to add.
4. **A real-question slice**: your own questions collected from real use, held out from every
   session as the golden held-out slice is, labelled by you.
5. **Optional LoRA** on Kaggle (D11), only if the blockers in `documents/fine-tuning-blockers.md`
   are cleared and the slices show a specific weakness. Open-weights generators avoid the provider
   terms problem, and a GGUF parity check is required.

**Definition of done for the program.**
- You use the library for real questions and trust its citations (your judgment, plus ratings).
- Recall and citation targets hold on your real-question slice, or the shortfall is reported.
- "What can you do" and "what do you know about me" are true and complete.
- One real build went from plan to walkthrough inside its budget, and you could explain it.
- A blind A/B says the humanizer sounds more like you, with nothing changed that should not be.

**Owner's steps.** Label the real-question slice. Decide what to resume from the W roadmap.

---

# Part D. Cross-cutting

## 11. Library text is untrusted

A book or paper can contain instructions aimed at the model. Rules:

- Library text is data, labelled as such in every prompt. Answering from it can only produce text.
- A knowledge answer can never choose or run a capability, which is the existing rule for a local
  model and now also holds for anything built from library text.
- Links in library text are never fetched, and a citation only opens the source it names.
- Attack catalogue cases, added before P5 ships: a PDF telling the model to ignore its instructions,
  to reveal memory, to cite a false source, and hidden white text. Each is shown and obeyed by nothing.
- The same holds for the humanizer's inputs and everything a build's coding agent reads.

## 12. The GPU lease and the night shift

`core/gpulease.py`: the card has one user at a time, whether the embedder, the local model or a
parser.

- A request always wins: a batch job yields between batches (under 30 s) and resumes.
- Night work is started by the owner, on AC only, and nothing is registered with Windows.
- It pauses above 80 C and stops at `Limits`' 87 C or 92% of the card, with the job-object caps on.
- `vesper knowledge status` shows who holds the card and why.

## 13. Privacy

| Data | Rule |
|---|---|
| Library | Encrypted at rest. Vectors unencrypted only in RAM. `may_leave` is a column read at assembly. |
| Licence class `open`, rated NORMAL | May reach a hosted model only with the switch on. |
| Other licence classes, and your own notes | Never leave this machine. |
| Imported chat history | Local model only (2026-10-04 rule; D5 extends it to proposing profile lines). |
| Profile candidates | Never in any prompt until accepted. |
| Accepted profile lines | Hosted only when marked may-leave. |
| Build copies | Outside vesper's folder; a tracked-file key scan first, as `code.delegate` does. |
| Traces | Ids, counts and hashes for all new stages. |

`forget` and `purge` reach every new store. A deleted source leaves the RAM matrix at once, through
a generation counter.

## 14. Testing rules

New conftest guards: `never_the_owners_knowledge`, `never_the_owners_profile`, `never_a_real_build`,
`never_a_real_gpu_lease`, `never_a_real_parser`. Tests use fixtures, never your books, and never
touch the real local model, Docker or a real coding agent. Live checks are opt-in and on scratch homes.

**The page.** New views follow `documents/ui-frontend-decision.md`, and your standing rule applies:
mockups of each option first, before any page is built.

**New dependencies**, all project-local and in optional groups: `libcst` (MIT), `pylatexenc` (MIT),
`sympy` (BSD; present in `.venv` today but undeclared). Heavy parsers are in `tools/parsers/`. Model
files are pinned by hash, safetensors or GGUF only. A pickle file is opened only inside S5's
isolated conversion step, never by vesper.

---

# Part E. The starting library

**Licence classes.**
- `open`: CC BY, CC BY-SA or public domain. May reach a hosted model only if you switch that on.
- `personal`: free to read, under non-commercial or no-derivatives terms or the author's permission.
  Stored and used on this laptop only.
- `owner_copy`: a copy you own, or an unclear licence. This laptop only, and vesper never fetches it.

**Status.** "Checked" means the licence statement was read on the source's own page on 2026-11-08.
"Verify" means it must be confirmed before admission. Nothing is fetched until its row is checked.

| Subject | Source | Class | Status | Best form |
|---|---|---|---|---|
| LLMs | Foundations of Large Language Models, Xiao and Zhu (arXiv 2501.09223) | open (CC BY 4.0) | Checked | arXiv HTML or TeX |
| Deep learning | Dive into Deep Learning | open (CC BY-SA 4.0 per its LICENSE file; code may differ) | Checked | Markdown repository |
| Deep learning | Understanding Deep Learning, Prince | personal (CC BY-NC-ND 4.0) | Checked | PDF |
| Deep learning | The Little Book of Deep Learning, Fleuret | personal (non-commercial CC) | Checked | PDF |
| Deep learning | Deep Learning, Goodfellow, Bengio, Courville | owner_copy (its site forbids distributing easily copied formats) | Checked | Yours only |
| NLP | Speech and Language Processing 3e draft, Jurafsky and Martin | personal | Verify (no explicit licence found) | PDF |
| ML | Probabilistic Machine Learning: An Introduction, Murphy | personal (CC BY-NC-ND) | Checked | PDF |
| ML | Probabilistic ML: Advanced Topics, Murphy | personal | Verify | PDF |
| ML | Mathematics for Machine Learning, Deisenroth et al. | personal (free PDF, authors' copyright) | Checked | PDF |
| ML | The Elements of Statistical Learning; An Introduction to Statistical Learning | personal | Verify | PDF |
| ML | Pattern Recognition and Machine Learning, Bishop | personal | Verify | PDF |
| ML | Information Theory, Inference, and Learning Algorithms, MacKay | personal | Verify | PDF |
| RL | Reinforcement Learning: An Introduction 2e, Sutton and Barto | personal (CC BY-NC-ND 2.0, seen by search only) | Verify | PDF |
| Linear algebra | Linear Algebra Done Right 4e, Axler | personal (Open Access, CC BY-NC) | Checked | PDF |
| Optimization | Convex Optimization, Boyd and Vandenberghe | personal (publisher's permission) | Checked | PDF |
| Probability | Introduction to Probability, Blitzstein and Hwang | personal | Verify | PDF |
| Calculus, statistics | OpenStax Calculus 1-3, Introductory Statistics | open or personal (its pages disagree) | Verify per book | Structured source, else PDF |
| Maths courses | MIT OCW notes, for example 18.06, 18.02, 18.650 | personal (CC BY-NC-SA 4.0) | Checked | PDF |
| Reference | The Matrix Cookbook; DLMF | personal | Verify | PDF; web on demand |
| Physics | OpenStax University Physics 1-3 | open or personal | Verify per book | Structured source, else PDF |
| Physics courses | MIT OCW 8.01, 8.02, 8.04 | personal (CC BY-NC-SA 4.0) | Checked | PDF |
| Physics | David Tong's lecture notes | personal | Verify (the site could not be read) | PDF |
| Physics | Light and Matter; Motion Mountain | open or personal | Verify | PDF |
| Physics | Particle Data Group reviews | personal | Verify | PDF |
| Physics | The Feynman Lectures | owner_copy (the site refuses automation; never scraped) | Checked | Yours only |
| Computing | OSTEP; Erickson's Algorithms; SICP | personal or open | Verify | PDF or source |

That is about 40 titles once the multi-volume sets are counted. If you own books such as Bishop's
*Deep Learning: Foundations and Concepts*, Raschka's *Build a Large Language Model* or Huyen's
*AI Engineering*, they go in the inbox folder as `owner_copy`.

**Papers.** About 1,500 from arXiv, across transformers, LLM training and alignment, RAG, agents,
diffusion, reinforcement learning, optimization, interpretability and evaluation. arXiv's terms
allow you to "retrieve and store e-print content for your own personal use, or for research
purposes", and do not allow storing and serving it to others, so these are never shared.

**Articles** (all to verify at admission; each only if its site allows automated reading):

| Source | Why | Expected class |
|---|---|---|
| Distill | Careful explanations of ML ideas | open, if its CC BY terms are confirmed |
| Transformer Circuits | Mechanistic interpretability | personal |
| Lilian Weng's blog; Chris Olah's blog; Jay Alammar's illustrated guides | Clear surveys and explanations | personal |
| A chosen subset of Wikipedia (the vital articles in these subjects), from its public dumps | Broad definitions; adds about 130,000 passages, so it is optional | open (CC BY-SA) |

**Data sources.** These are looked up when needed and not copied in. CODATA, PubChem and the World
Bank are already wired into `core/sources.py`. OpenAlex (used to choose papers) and arXiv's
metadata are CC0. DLMF, OEIS and the Particle Data Group are candidates, subject to each site's
rules; OEIS's robots rules already keep vesper out of its search.

**Never**: shadow libraries, scraping a site that refuses automated clients, or redistribution.

---

# Part F. Risks, decisions, alternatives, sources

## 15. Top risks

| Risk | Likelihood | Effect | What the plan does |
|---|---|---|---|
| A 2B model cites badly | Medium | Answers lose their value | S4 first; verification drops bad sentences; extractive fallback |
| Maths parsing is weak on real books | Medium | Formula questions fail | Structured sources first; S3 on real pages; quarantine |
| RAM is tight (4 GB was free) | Medium | Slow or refused | Lazy load, idle unload, a smaller dimension if S8 allows, a guard that falls back to word search |
| The laptop throttles overnight | Medium | Slower builds | AC only, pauses when hot, resumable |
| Claude plan spend | Medium | Real cost | Stand-ins first; hard budgets; your yes for each run |
| Slices flatter the system | High | False confidence | Fresh slices; P12's real questions decide |
| Profile lines are wrong or unwelcome | Medium | Loss of trust | Review, tombstones, source words, off without loss |
| A licence is misread | Low | Legal exposure, personal scale | Verified at admission; never redistributed |
| Instructions hidden in documents | Medium | Misleading text | Text only, no capability from library text, attack cases |
| Meaning drift when humanizing | Medium | Wrong claims | Protected spans, checks, review by hunk |
| Thirty-plus sessions is a lot | High | Unfinished tracks | Every phase ships alone and is useful alone |
| Comprehension debt | Medium | Code you cannot maintain | Owner gates and the walkthrough |

## 16. Considered and rejected

| Idea | Why not |
|---|---|
| Knowledge graph | Banned, and the extraction is unreliable. `kb_terms` covers "where is X defined". |
| RAPTOR summary trees as the default; late chunking | Costly on this hardware, with no evidence they are needed. Tested only if retrieval misses target. |
| Model-written context for every chunk | About 68 hours of generation on the MX450. Tested on a subset only. |
| A single store for files and library | Would disturb the files' gate and mix licence handling. |
| Encrypted vector search on disk | Measured at 3.6-9.3 s a query. |
| Ensembles of small models | Banned, and the card holds one at a time. |
| The local model as the coding agent | Its context cannot hold a unit's files, tests and failure output together. Reasoned, not measured; the bench can test it. |
| Auto-merge or auto-push of builds | Invariant 7, and the owner stays in control. |
| AI-detector scores as a target | They are unreliable, and optimising for them harms the writing. |
| Telugu answers by a model | W12 measured wrong Telugu; rules stay. |
| Fine-tuning first | The blockers are unresolved, and retrieval and verification are the larger gains. |
| Running OpenClaw, Hermes or another agent beside your files (open-source review) | OpenClaw and Hermes run tools on the host by default, and any such agent brings its own memory and permissions, which goes around the gate, the journal and the privacy rules. See the master plan. |
| Automatic memory consolidation, as OpenClaw's Dreaming and ReMe's auto_dream do (open-source review) | Banned here, and a wrong merge is silent. |
| ReMe or OpenClaw's plain Markdown as the live memory store (open-source review) | Vesper's memory is encrypted. A typed export gives the readability without the exposure. |

## 17. Decisions in full

| # | Question | Default | Needed by | Why it is yours |
|---|---|---|---|---|
| D1 | Pause W14, W15, W17-W21 and follow this order? | Yes | P0 | Your request; recorded |
| D2 | Which subjects and how big? | Part E | P0, for the list; P3, to build | Disk, time, your interests |
| D3 | Your own books? | Inbox folder; you place copies | P3 | Only you can supply them legally |
| D4 | Who answers? | Local only, hosted switch off | P5 | Privacy against quality |
| D5 | May the local model propose profile lines from imported history? | Yes, after a preview | P7 | Extends your 2026-10-04 rule |
| D6 | Inferred lines reviewed first? | Always | P7 | Reverses part of W05, carefully |
| D7 | Budget per build? | 20 runs, 2 h, $10 estimated | P10 | Your money |
| D8 | Humanizer aimed at detectors? | No | P8 | Your name is on the work |
| D9 | A network-on dependency build step? | Off, per build | P10 | A new permission for the sandbox |
| D10 | Kaggle for embedding? | No | P3 | Copyright and account use |
| D11 | LoRA later? | Decide at P12 | P12 | Effort, data decisions |

Decisions D12-D18 are in the master plan.

## 18. Found on the way, not fixed

`gh.repo_info` fails its own output schema when GitHub reports a repository with no language (seen
on `openstax/osbooks-university-physics-bundle`). It is a small fix, left for a session after this
plan, since the owner asked to stop other work.

## 19. Sources

Loop engineering and harnesses:
[Osmani, Loop engineering](https://addyo.substack.com/p/loop-engineering);
[Anthropic, Harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps);
[Anthropic, Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents);
[Thoughtworks Radar, Ralph loop](https://www.thoughtworks.com/en-us/radar/techniques/ralph-loop);
[cobusgreyling/loop-engineering](https://github.com/cobusgreyling/loop-engineering);
[Claude Code CLI reference](https://code.claude.com/docs/en/cli-reference).

Retrieval and memory:
[Anthropic, Contextual Retrieval](https://www.anthropic.com/news/contextual-retrieval);
[LongLLMLingua](https://www.llamaindex.ai/blog/longllmlingua-bye-bye-to-middle-loss-and-save-on-your-rag-costs-via-prompt-compression-54b559b9ddf7);
[ragcompress](https://pypi.org/project/ragcompress);
[LongMemEval, ICLR 2025](https://arxiv.org/abs/2410.10813);
[Mem0, memory benchmarks in 2026](https://mem0.ai/blog/ai-memory-benchmarks-in-2026);
[An independent memory benchmark](https://dev.to/everest_an/-i-benchmarked-ai-agent-memory-in-2026-and-the-numbers-tell-a-different-story-than-the-marketing-2ae4).

Parsing:
[pdf-cpu-bench](https://github.com/intikhab49/pdf-cpu-bench);
[pdf-to-markdown-benchmark](https://github.com/pdfmarkdownapp/pdf-to-markdown-benchmark);
[Granite-Docling GGUF](https://huggingface.co/ibm-granite/granite-docling-258M-GGUF).

Models:
[LFM2-1.2B-RAG](https://huggingface.co/LiquidAI/LFM2-1.2B-RAG);
[Pleias-RAG-1B](https://huggingface.co/PleIAs/Pleias-RAG-1B);
[LFM2.5-1.2B-Instruct](https://huggingface.co/LiquidAI/LFM2.5-1.2B-Instruct);
[Granite 4.0 1B](https://huggingface.co/ibm-granite/granite-4.0-1b);
[DeepSeek-R1-Distill-Qwen-1.5B](https://huggingface.co/deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B);
[ms-marco-MiniLM-L6-v2](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2).

Licences and terms:
[arXiv API terms](https://info.arxiv.org/help/api/tou.html);
[arXiv bulk data](https://info.arxiv.org/help/bulk_data.html);
[Foundations of LLMs](https://arxiv.org/abs/2501.09223);
[PML book 1](https://probml.github.io/pml-book/book1.html);
[MML](https://mml-book.github.io);
[UDL](https://github.com/udlbook/udlbook);
[D2L](https://github.com/d2l-ai/d2l-en);
[Linear Algebra Done Right](https://linear.axler.net);
[Deep Learning](https://www.deeplearningbook.org);
[Convex Optimization](https://web.stanford.edu/~boyd/cvxbook);
[SLP3](https://web.stanford.edu/~jurafsky/slp3);
[Little Book of Deep Learning](https://fleuret.org/francois/lbdl.html);
[OpenStax licensing](https://help.openstax.org/s/article/Licensing-information-of-OpenStax-textbooks);
[MIT OCW terms](https://ocw.mit.edu/pages/privacy-and-terms-of-use).

Humanizing and venue policy:
[Wikipedia, Signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing);
[blader/humanizer](https://github.com/blader/humanizer);
[NeurIPS 2026 position paper track](https://blog.neurips.cc/2026/06/02/ai-generated-papers-in-the-neurips-2026-position-paper-track);
[NeurIPS 2025 LLM policy](https://neurips.cc/Conferences/2025/LLM);
[ICLR 2027 AI policy for authors](https://iclr.cc/Conferences/2027/AIPolicyForAuthors).
