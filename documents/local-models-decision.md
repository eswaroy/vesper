# Local models by specialty, an audit of `models/`, and a selectable-model contract — decision record

*2026-10-07 (checked against the system clock). The owner's explicit, written request, made at
the start of the `local-models` work. This record says what is pulled forward, what is not, and
why each design choice was made. The running handover is
`documents/local-models-state-of-the-build.md`.*

## The decision

The owner asked for three things, in this order of work:

1. **An audit of `models/`** (their "idea 4"): every model folder, its real footprint, its true
   parameter count from its own files, whether anything in vesper loads it, and, for anything
   above 2B parameters not in use, a recommendation. **A list, never a deletion**: every
   deletion is the owner's own.
2. **Small local models wired in by task specialty** ("idea 1"): several 1-2B models the owner
   downloaded for coding, summarizing, teaching and math, each admitted the way every model in
   this project has been, by measurement on this machine, and each registered as its own
   provider (`local-coding`, `local-math`, ...) so that which one answers is an inspectable rule.
3. **A selectable-model contract** ("idea 3", the model-side half): a list of the models a
   person may pick for one question, and a way for `run_request` to honour that pick for the web
   page's entry points (`ui`, `ui_voice`) only, for a separate UI session to build a picker on.

### It is out of sequence, on purpose

The plan (`documents/personal-ai-layer-complete-plan.md`, section 36) changes the model tier in
**Phase 9, "Model training"** (months 9-10): the first domain specialist, trained on the largest
cluster with at least 500 verified examples, admitted through the gate (section 28), run where
section 12 "Where the specialist tier runs" decides. The project is at the end of Phase 6 (tool
coverage measured, 14.4%), with the local web page merged in part (`ui-frontend` deliverables
0-2 on `main`); Phase 7 is next.

This is **not** Phase 9 and pulls none of it forward: nothing is trained, fine-tuned or
distilled, and no LoRA is involved. It is closer to the local rung the owner built early on
2026-10-03 (`core/local_llm.py`): **admitting already-downloaded small general models** behind the
local rung, labelled by what each is for, through the same measured discipline. What it pulls
forward:

| Pulled forward | From |
|---|---|
| More than one local model family behind the local rung, chosen per request by a rule | Section 12 sketches one local model; the owner's 2026-10-03 rung is one model in two quantisations |
| A person choosing which model answers one question, from the web page | Section 0.6 / Phase 10's front-door work; `vesper ask --provider` is the terminal's existing form of it |

### What stays deferred, explicitly

| Not in scope | Why |
|---|---|
| Training, fine-tuning, LoRA, distillation | Phase 9, with its own exit criterion. FunctionGemma-270M stays "needs fine-tuning first" |
| A local model answering **before** the hosted rungs | The ladder is cheapest-*sufficient* first; a 1B model answering first would be a quality decision that needs the owner's blind picks, not a label |
| A local model **dispatching** a capability or acting on the screen | Still never (`interpreter.DISPATCHING`; 13 wrong dispatches in 74 for Qwen3.5-2B, 2026-10-03). A specialist answers; it never chooses an action |
| Changing which **hosted** model answers | Nothing here touches `gemini` -> `groq` |
| Deleting a model file | The owner's alone (section 4.1 lists, with a confidence for each) |
| RLM-Qwen3-8B, either copy | It works by running Python it writes (invariant 7: nothing model-written runs before Phase 7's sandbox), and an 8B model is on the banned list on this hardware |
| Gemma 4 E2B as downloaded | 5.12B parameters stored, bf16, no GGUF; section 4.1 |
| A model picker in the terminal | `vesper ask --provider` exists; the shell and the one-shot command keep the ladder |

### Where it sits against the guardrails

- **Invariant 3, least powerful sufficient technology.** The specialty of a request is decided
  by **rules** over its words (no model on stages 1-6), and a specialist is only ever an
  *alternative local model at the local rung's place*, never a new tier above or below it.
- **Invariant 5.** The specialty rule runs only on the model route (a request no capability
  took), costs microseconds, and is measured.
- **Invariant 8.** A specialist reaches a live routing path only with numbers shown to the owner
  first: latency and memory on this machine, accuracy where an answer can be checked (math with a
  known result), and the owner's own blind picks where it cannot (`vesper compare`). Choosing the
  local model by specialty is new routing behaviour, so it gets its own golden slice and `vesper
  eval` stays at 0 wrong decisions.
- **The banned "local 3B/7B general tier".** Every model admitted here is at most 1.5B
  parameters (RAM) or GPU-resident inside `local_llm.Limits` (the owner's measured exception,
  2026-10-03); Gemma 4 E2B and RLM-Qwen3-8B fail this on their own numbers (section 4.1).
- **Privacy.** A specialist has the same ceiling as the local rung, **CRITICAL**: it runs on
  127.0.0.1 and nothing it reads leaves the machine; offline, it still answers.

## 4.1 The audit of `models/` (2026-10-07)

### How it was measured

Read from the files, never from folder names: parameter counts are the **sum of every tensor's
shape in the weight file's own header** (safetensors' JSON header, GGUF's tensor table), read
with a header-only parser that loads no weights; a PyTorch pickle (`.bin`, `.pth`) was **never
unpickled**: its count is the zip directory's stored bytes over the 4-byte width its config
states (fp32), so it is approximate and marked "~". "Loaded by vesper" is a search of every
`src/vesper/**/*.py` for the folder's name (plus `tests/`, `documents/`, `CLAUDE.md`). Provenance
for the two newest folders is the Hugging Face download cache's own record (commit and the file's
LFS SHA-256), checked against the Hub's file listing at that commit and against a SHA-256
computed here. The 2026-10-02 local-only analysis (`documents/local-models-analysis.md`,
git-excluded) catalogued sixteen of these folders from their cards; `gemma-3-1b-it` and
`olmo-2-1b` arrived after it, on 2026-10-04.

### Every folder

"Artifact" is the file vesper would load (or the main weight file), not the whole folder, which
often holds the same weights two or three times, a tokenizer, a card and samples.

| Folder | What it is (its own config/header) | Parameters (exact) | Artifact | Folder | Loaded by vesper? | > 2B? |
|---|---|---|---|---|---|---|
| `qwen3.5-gguf-local` | Qwen3.5-2B (`qwen35`), GGUF Q4_K_M and IQ3_M | **1.943B** (text only) | 1,331.5 MiB (Q4_K_M) | 2.5 GB | **Yes: the local rung** (`core/local_llm.py`, pinned SHA-256) | no |
| `qwen3.5-2b-local` | Qwen3.5-2B, safetensors bf16, with its vision encoder | **2.274B** | 4,337.5 MiB | 4.3 GB | **No** (the transformers route, measured 118 s a prompt on 2026-10-03 and replaced by the GGUF) | **yes** |
| `gemma-4-e2b-local` | Gemma 4 E2B-it (`Gemma4ForConditionalGeneration`): text decoder 1.896B + token embeddings 0.403B (the "effective 2B") + per-layer embedding tables 2.349B + audio encoder 0.307B + vision encoder 0.169B; bf16 | **5.123B** | 9,771.9 MiB | 9.6 GB | **No** | **yes** |
| `rlm-qwen3-8b-v0.1` | RLM-Qwen3-8B (`Qwen3ForCausalLM`, hidden 4096, 36 layers), bf16, 4 shards | **8.191B** | 15,622.6 MiB (4 shards) | 16 GB | **No** | **yes** |
| `rlm-qwen3-8b-v0.1-Q4_K_M` | The same model, GGUF Q4_K_M (third-party: `mitkox`) | **8.191B** | 4,794.9 MiB | 4.7 GB | **No** | **yes** |
| `olmo-2-1b` | OLMo-2-0425-1B-Instruct (`olmo2`), GGUF Q4_K_M; `allenai/OLMo-2-0425-1B-Instruct-GGUF` at `62f8c199`, SHA-256 `abd81879...` (matches the Hub) | **1.485B** | 892.2 MiB | 893 MB | No (new candidate) | no |
| `gemma-3-1b-it` | Gemma 3 1B-it (`gemma3`), GGUF Q4_K_M; `ggml-org/gemma-3-1b-it-GGUF` at `f9c28bcd`, SHA-256 `8ccc5cd1...` (matches the Hub) | **1.000B** | 768.7 MiB | 769 MB | No (new candidate) | no |
| `minicheck-local` | MiniCheck-Flan-T5-Large (`T5ForConditionalGeneration`), **pickle** | ~0.783B | 2,987.7 MiB | 3.0 GB | No | no |
| `parakeet-local` | Parakeet-TDT-0.6B-v3 speech-to-text; the same weights as safetensors, `.nemo` and a Q8 GGUF | 0.627B | 2,392.1 MiB (safetensors) | 5.4 GB | No | no |
| `qwen3-embed-local` | Qwen3-Embedding-0.6B, bf16 | 0.596B | 1,136.4 MiB | 1.2 GB | Measurement only (`eval/candidates.py`; measured, not admitted) | no |
| `qwen3-embed-gguf-local` | The same, GGUF Q8_0 | 0.596B | 609.5 MiB | 610 MB | No (its GPU route measured in Phase 5, handover 4.3, not adopted) | no |
| `qwen3-reranker-local` | Qwen3-Reranker-0.6B, bf16 | 0.596B | 1,136.4 MiB | 1.2 GB | Measurement only (`eval/candidates.py`) | no |
| `bge-m3-local` | BGE-M3 (`XLMRobertaModel`); the same weights as pickle and ONNX | ~0.568B | 2,161.8 MiB (ONNX data) | 4.3 GB | No | no |
| `bge-reranker-v2-m3-local` | bge-reranker-v2-m3 (`XLMRobertaForSequenceClassification`) | 0.568B | 2,165.9 MiB | 2.2 GB | No | no |
| `gliner-pii-local` | GLiNER2-PII (span extractor, mDeBERTa-v3 base) | 0.307B | 1,171.5 MiB | 1.2 GB | No | no |
| `gemma-embed-local` | EmbeddingGemma-300M | 0.303B | 1,155.4 MiB | 1.2 GB | Measurement only (`eval/candidates.py`) | no |
| `functiongemma-local` | FunctionGemma-270M (`Gemma3ForCausalLM`) | 0.268B | 511.4 MiB | 824 MB | No ("needs fine-tuning first") | no |
| `granite-docling-local` | Granite-Docling-258M (`Idefics3ForConditionalGeneration`) | 0.258B | 491.2 MiB | 506 MB | No (measured for OCR, 13-15 s to the first token; not built) | no |
| `kokoro-local` | Kokoro-82M text-to-speech, **pickle** | ~0.082B | 312.1 MiB | 347 MB | No (voice replies use Windows SAPI) | no |
| `bge-small-local` | bge-small-en-v1.5 | 0.033B | 126.9 MiB (ONNX) | 383 MB | No: **byte-identical** to the pinned `tools/models/bge-small-en-v1.5` (ONNX SHA-256 `828e1496...` in both), which is what vesper loads | no |

**Nothing above 2B is wired into vesper.** The one generative model vesper runs, the local rung,
is Qwen3.5-2B as GGUF: **1.943B parameters** by its own tensor table (the "2B" is its name; the
2.274B of the safetensors copy includes a vision encoder the GGUF does not carry). So the
question "what smaller model could replace a wired-in model above 2B" has no subject today.

### The four folders above 2B that nothing uses: recommendations for the owner

| Folder | Reclaims | Recommendation | Confidence it is unused and not needed | Why |
|---|---|---|---|---|
| `rlm-qwen3-8b-v0.1` (bf16) | 16 GB | **Delete** | **High** | Nothing names it; 16.4 GB of bf16 cannot be loaded in this machine's 15.7 GB of RAM at all; an 8B local model is on the banned list here; it works only by running Python it writes (invariant 7) |
| `rlm-qwen3-8b-v0.1-Q4_K_M` | 4.7 GB | **Delete** (re-downloadable: `mitkox`'s repository, commit `4220f0c1`, SHA-256 `c3b6bfbc...`) | **High** | As above: 4.8 GB is more than twice the GPU and an 8B model in RAM "pushes 16 GB into swap" (the banned-list row); its use is research that waits for Phase 7 |
| `gemma-4-e2b-local` | 9.6 GB | **Delete, unless you want Gemma 4 as a specialist candidate**, in which case this copy is still not the one to keep | **High** that it is unused; **medium** that it is not wanted | vesper runs local models through llama.cpp, which needs a GGUF, and transformers on this CPU measured 118 s a prompt for a model half its stored size. Its GGUF builds (`ggml-org/gemma-4-E2B-it-GGUF`, `unsloth/...`) start at ~2.2 GB (IQ2) and are ~2.7-3.0 GB at Q4: **larger than the whole 2 GB GPU**, so it would sit in RAM, past the banned 1.5B-in-RAM line, unless you decide an exception. The bf16 file would only be useful to make your own GGUF |
| `qwen3.5-2b-local` | 4.3 GB | **Delete, low priority** | **High** that it is unused; **medium** that it is not needed | Measured and replaced on 2026-10-03 by the GGUF that is the local rung. Two weak reasons to keep it: it is the only copy here of Qwen3.5-2B's **vision encoder** (a local image answer would need an `mmproj` file, which the publisher also offers as a GGUF), and the source to re-quantise from (bartowski's GGUFs exist) |

**Together: 33.8 GiB (36.3 GB), 57% of the folder's 59.7 GiB** (the "Folder" column is `du -sh`,
in GiB). None of them is referenced by any test, script or setting, so removing any of them
changes nothing vesper does. If you delete, use the Recycle Bin.

### Below 2B: not the audit's question, listed for completeness

Already in the 2026-10-02 analysis (its section 5), unchanged and re-checked: `bge-small-local` is
a byte-identical duplicate of the pinned embedder (**high** confidence, 383 MB);
`bge-m3-local/pytorch_model.bin` duplicates its ONNX (2.1 GB); `parakeet-local` holds one model
three times (`.nemo` 2.3 GB and the Q8 GGUF 681 MB beside the safetensors);
`functiongemma-local/tiny_garden.litertlm` is a demo fine-tune (275 MB). The rest are measured
candidates that were not admitted (embedders, reranker, OCR) or unmeasured ones (MiniCheck,
GLiNER-PII, Parakeet, Kokoro): keeping them is cheap and each has a named future slot.

## Architecture decisions

### 1. Several local model families share the one local server, swapped on demand

`core/local_llm.LocalModel` runs **one** `llama-server` process at a time. Each specialist is a
**family** with its own pinned GGUF files (SHA-256 and size), and its own measured footprint on
this machine (GPU peak, RAM held on the GPU and on the CPU), in the same `Variant` shape as
Qwen3.5-2B's. A request for a family the running server does not serve **stops it and starts the
asked one** (a swap); everything else is unchanged:

- **`Limits` is not touched.** Its numbers are about the machine (80% of the card, 256 MiB left,
  the 1.5 GB RAM floor, the 92% / 87 C / 1 GB watchdog, the job object's committed-memory caps),
  not about Qwen; `choose()` applies them to each family's own measured need. A smaller model
  fits under every cap measured for Qwen; a family whose measured peak would not fit is refused
  by the same tests, never loosened.
- **One request at a time** stays (the server has one slot), so two families are never loaded
  together and the card never holds two models.
- A safety stop steps **that family** down (GPU -> CPU), never up within a process, as now.

| Option | Verdict |
|---|---|
| **One server, families swapped on demand** (chosen) | The ceilings stay exactly as measured and tested live on 2026-10-03; at most one model's memory in use; the cost is a reload when the family changes (measured below) |
| A server per family, resident together | Qwen Q4_K_M (1,459 MiB) plus any 1B model does not fit in the 1,638 MiB the card may give; a second resident model would have to live in RAM, which is the banned item, or the ceilings would have to be raised |
| A server per family, one at a time | The same as the chosen design with more processes, ports and job objects to keep consistent |

This is decided under the owner's standing delegation of design forks
(it does not change any safety ceiling); it is recorded here so it can be reversed.

**The CPU mode gets its own binary (decided 2026-10-07, after measuring).** Re-measuring each
family's footprint found the existing CPU mode crashing: the CUDA build of `llama-server`, run
with the GPU hidden, died with an access violation in 15 of 39 CPU runs, for all three families
(Qwen3.5-2B included: a live bug in the production fallback). Without the CUDA backend DLL it was
0 of 28. The CPU mode now runs llama.cpp's own CPU-only build of the same release
(`tools/llama.cpp-cpu/`, digest-verified), and is refused, never run on the CUDA build, if that
build is missing. No limit changed. The numbers are in the handover, section 4.2.

### 2. Which local model answers: a rule over the words, at the local rung's place

**The owner's answers (2026-10-07, asked after the audit, recorded as given):**

| Question | Answer |
|---|---|
| Which specialty is Gemma 3 1B-it meant for? | "Coding, Summarizing, Teaching" |
| Which specialty is OLMo-2-0425-1B-Instruct meant for? | "Math" |
| Where should a specialist answer, once measured and approved? | "Local rung only (Recommended)": it takes Qwen3.5-2B's place for its specialty only (both free models failed, offline, or a HIGH/CRITICAL request); Gemini still answers first |
| Are these two all the specialist models? | "These two are all": Qwen3.5-2B stays the general local model, and the one for anything no specialist covers |

**Provider ids name the model, and each declares its specialties.** One model serves three
specialties, so ids by specialty (`local-coding`, `local-teaching`, `local-summarizing` all
pointing at one Gemma) would list one model three times in a picker and three times in `vesper
compare`. So: `local-gemma3-1b` (specialties coding, summarizing, teaching) and `local-olmo2-1b`
(math), beside `local` (Qwen3.5-2B, every request no admitted specialist covers). The specialty
-> provider table is read from the configs themselves, so routing by specialty is inspectable in
one place (`provider_config`) and a trace's `executed` names the model that answered.

**Admission is per specialty, against the incumbent local model.** The owner's assignment is the
hypothesis; the measurement decides whether it holds for each (model, specialty) pair. A
specialist that does not beat Qwen3.5-2B on its specialty is not routed to for it, whatever its
label, and the owner sees the numbers before anything is wired (deliverable 2).

**The outcome (2026-10-08).** Measured on this machine (`vesper eval --local-models`, handover
4.4), neither beats Qwen3.5-2B: OLMo ties it on math (93% against 94%, faster), Gemma keeps fewer
facts when summarizing and was twice wrong when teaching. Shown the numbers, the owner chose
**"Pickable only"**: no specialty rule, no routing; both remain candidates a person picks by
name, on the web page or at the terminal.

### 3. The selectable-model contract

The shape agreed with the session that wrote the UI brief (vesper-4c, 2026-10-07): a no-network
function in `core/model_registry.py` returning one record per selectable model (`id`, `label`,
`rung`, `where`: hosted or local, `available`), built from `provider_config.PROVIDERS` so a new
provider appears without anyone editing the page, and one optional per-request model choice that
`run_request` honours for the `ui` and `ui_voice` entry points only. The rules it keeps:

| Rule | Why |
|---|---|
| No choice means the ladder, exactly as today | The picker is an override, never a new default |
| A choice is **one** model, no fallback | `vesper ask --provider`'s meaning; a fallback would answer with a model the person did not pick |
| It narrows only the **answer**: the interpreter's reading, parameter extraction and a composite's model steps keep the ladder | A local reading never dispatches; picking OLMo must not cost a spoken request its capability |
| The egress gate is not overridden | Picking Gemini for a personal request ends `blocked`, said plainly; a local pick answers anything |
| Offline, a hosted pick is not available | The same rule as the ladder's offline mode |
| Never explored, never shadowed; never served from the answer cache, never stored into it | The person chose the model: a cached answer from another model, or this answer served later as the ladder's, would misreport who answered |
| Traced: `decision_detail.model_choice` | Invariant 1: `vesper trace` must show that the person chose, and whether a model was used at all |
| Any other entry point passing a choice is a programming error (refused) | The terminal has `vesper ask --provider`; voice, triggers, the API and the tray keep the ladder |
