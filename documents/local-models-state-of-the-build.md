# Local models by specialty, the `models/` audit, and the selectable-model contract — state of the build

*The running handover for branch `local-models`, started 2026-10-07 (checked against the system
clock) from `origin/main` at `838f57b` (the merge of `ui-frontend` deliverables 0-2, PR #29).
Why this work exists, what it pulls forward and what it does not:
`documents/local-models-decision.md`.*

## 1. State

| Deliverable | State | Commit |
|---|---|---|
| 1. Decision record and the audit of `models/` (list, never delete) | done; on `main` (PR #30) | `a2570ee` |
| 2a. The specialists as candidates: families of the one local server, measured footprints, the CPU-only build for the CPU mode | done; on `main` (PR #30) | `d30bb0e` |
| 3. The selectable-model contract for the web page's model picker | done | `c1eb5bc` |
| 2b. Quality on each specialty, shown to the owner; then routing by a rule, with a golden slice | measured: no specialist beats Qwen3.5-2B; **the owner: pickable only, no routing** (section 5) | `8943da4`; the decision (this commit) |

## 2. Baseline, before any code (2026-10-07, on battery, 86%)

| Check | Result |
|---|---|
| `pytest -q` | **3121 passed, 2 failed, 4 skipped** (all opt-in), 475 s. Both failures are this machine, not the code: `test_sensitivity.py::test_classification_fits_the_stage_4_budget` is the known battery-only timing test; `test_tool_env_diagnose_error.py::...[! [rejected] main -> main (fetch first)]` fails **only in a git worktree** (below), and passes in the main tree (40/40) |
| `ruff check .` | all passed |
| `vesper capabilities check` | 50 specs valid |
| `vesper eval` | golden set v28, 252 entries: routing 86.9%, recall@1 88.4%, **false dispatch 0.0%**, refusal 84.1%, route accuracy 84.9%, 0 model calls; executed 15, **14 verified: `env-08` fails in this worktree only** (the main tree, same golden set and routing numbers: 15/15 verified, 0 wrong) |
| `vesper models` | gemini -> groq -> local, both keys stored; "local model now: qwen3.5-2b-q4_k_m on the GPU (~1605 of 1638 MiB allowed; RAM left ~4478 MB)" |
| `vesper compare --with gemini --with local "In two sentences, what is a write-ahead log?"` | both answered (local first word 0.7 s, total 2.0 s; gemini 1.2 s / 1.6 s); driven through `compare_in_session` with the pick skipped, in a scratch home, so **no verdict was recorded and nothing reached the owner's trace store** (`compare` itself refuses without a terminal) |

## 3. How this branch is worked on (a shared machine)

Another session may hold the main working tree (the repository folder, on `ui-frontend` at the
start). This branch lives in its own **git worktree**, the sibling folder
`../vesper-local-models`, so no session switches branches under another.
Its `.venv` is a three-line virtual environment whose only content is a `.pth` file: the
worktree's `src` first, then `site.addsitedir` of the main `.venv`'s packages. That matters
because the sandbox's child process runs `python -I` and finds vesper through the venv's `.pth`,
not `PYTHONPATH`: a plain worktree would have run the main tree's handlers in every sandboxed
test. `tools/` and `models/` are junctions to the main tree's (never write into them from here).
Live measurements run against a scratch `VESPER_HOME` with the same two junctions, never the
owner's `data/`.

## 4. Deliverables as built

### 4.1 The audit (deliverable 1)

In `documents/local-models-decision.md`, section 4.1: twenty folders, 59.7 GiB. Parameter
counts from the weight files' own headers (no weights loaded, no pickle opened). **Nothing above
2B parameters is wired into vesper**: the local rung is Qwen3.5-2B as GGUF, 1.943B parameters by
its own tensor table. Four folders above 2B are unused, 33.8 GiB together, each with a
recommendation and a confidence: both RLM-Qwen3-8B copies (delete, high), Gemma 4 E2B (5.123B
stored; delete unless wanted as a candidate, and then a GGUF is the form to get), the
safetensors Qwen3.5-2B (delete, low priority). Two new small candidates found and verified
against the Hub: Gemma 3 1B-it (1.000B, `ggml-org`) and OLMo-2-0425-1B-Instruct (1.485B,
`allenai`). Nothing was deleted.

### 4.2 The specialists as candidates (deliverable 2a)

**What changed.** `core/local_llm.py` gains `Family` (a model's folder and pinned files, in order
of preference) and `FAMILIES`: Qwen3.5-2B (unchanged), Gemma 3 1B-it and OLMo 2 1B, each pinned
by SHA-256 and size. `LocalModel` serves **one family at a time**: `ensure(model)` /
`serving(model)` reuse the running server for the same family and **swap** (stop, then start)
for another; `choose()` applies the unchanged `Limits` to each family's own measured need; a
safety stop steps only that family down (`_State.skip` is per family). The cascade passes the
rung's `config.model` (`_try_local`), so `executed` names the model that answered and
`params_json.served_by` its quantisation and device. `provider_config` gains `label` and
`specialties` (validated: only a local model, only the owner's four kinds) and two candidates,
`local-gemma3-1b` (coding, summarizing, teaching; Google's sampling) and `local-olmo2-1b` (math;
greedy, AllenAI's default); `model_registry` records both as **candidates** at rung 3 (the local
rung's place), with `LOCAL_INCUMBENT = local/qwen3.5-2b` as what each must beat;
`vesper models` lists them and what each would load now; `vesper models --results`' gate report
judges each specialist against the local model; `vesper compare --with local-olmo2-1b --with
local` and `vesper ask --provider local-olmo2-1b` reach them by name. **No routing changed**: the
ladder is still gemini -> groq -> local, and `vesper eval` is identical to the baseline.

**Footprints, measured 2026-10-07 on battery** with the server's own flags (a scratch script
starting `llama-server` exactly as `_start` does, the job object included; nvidia-smi and
psutil every 0.25 s; a ~1,000-token prompt):

| | GPU peak | RAM (working set) GPU / CPU | committed GPU / CPU | ~1,000-token prompt GPU / CPU | answer GPU / CPU | load (warm) |
|---|---|---|---|---|---|---|
| Qwen3.5-2B Q4_K_M | 1,459 MiB (as on 2026-10-03) | 985 / 2,027 MB | 2,855 / 1,181 MB | 2.9 s / 10.0 s | 38-43 / 15-16 tok/s | 2.2-5.0 s |
| Gemma 3 1B-it Q4_K_M | 925 MiB | 910 / 1,022 MB | 1,857 / 306 MB | 1.6-1.7 s / 9.4 s | 58-62 / 22 tok/s | 1.2-2.2 s |
| OLMo 2 1B Q4_K_M | 1,423 MiB | 750 / 1,900 MB | 1,960 / 1,145 MB | 2.0 s / 6.3 s | 63-68 / 21 tok/s | 1.4-4.6 s |

Every committed peak is under the job object's caps (3,584 MB GPU, 2,560 MB CPU), so `Limits`
needed no change. OLMo's GPU peak is nearly Qwen's: its 4,096-token cache is large (16 layers,
no grouped-query attention), so on the GPU it fits only with under ~73 MiB of the card already in
use. In RAM both specialists are under the banned list's 1.5B line (1.000B and 1.485B
parameters), so even their CPU mode needs no exception. The first request to a new family on a
fresh CUDA kernel cache took 11-14 s once (kernels compiled for its shapes), then 1.4-2.0 s.

**Found and fixed: the CPU mode crashed, for every family, Qwen included.** Measuring the CPU
mode, `llama-server` died with an access violation (`0xC0000005`) in **15 of 39** CPU runs
(Qwen 11 of 22, OLMo 3 of 13, Gemma 1 of 4, counting the variations below; mid-request or
right after loading), and in 0 of 10
GPU runs. One change at a time on Qwen: without the job object 3 of 5 crashed; without
memory-mapping (`--load-mode none`) 2 of 5; with `--no-host` 4 of 8; with the GPU left visible
and nothing offloaded 0 of 6 (but a 49 MiB blip on the card, which the CPU mode exists to avoid).
From a copy of the folder **without the CUDA backend DLL: 6 of 6**, and with AVX2 kernels only
6 of 6 (slower). So the CUDA build loaded in a process whose GPU is hidden was the cause. The fix:
llama.cpp's own **CPU-only build of the same release** (b11371, `llama-b11371-bin-win-cpu-x64.zip`,
SHA-256 `085d650f...` matching GitHub's digest, extracted with every path checked) in
`tools/llama.cpp-cpu/` (`KNOWN_BINARIES["llama_server_cpu"]`, `SOURCE.txt`): **16 of 16** runs
across the three families, at the same speed and ~125 MB less RAM. `_start` runs it for the CPU
mode; without it the CPU mode is refused, never run on the CUDA build. This was a live bug in
the production local rung's fallback (a request that fell to the CPU failed about one time in
three); it is fixed for Qwen as much as for the specialists. Installed under the owner's
delegation of design decisions (it changes no limit; it is the same release's other build).

**Live, through the real cascade** (one process, scratch home): Qwen -> Gemma -> OLMo -> Qwen on
the GPU, each answering one question; each swap left exactly one model on the card (1,455 ->
919 -> 1,419 -> 1,455 MiB); a call including its swap 3.6-4.3 s (the first, 7.9 s, includes
hashing the 1.4 GB file once). The same on the CPU (GPU unreadable): all four answered on the
CPU-only build, 0 MiB on the card, 4.0-5.6 s. No server was left after the process ended.

**Numbers.** Tests: `test_local_llm.py` (the fixture now fakes every family; 9 new: limits per
family, pins and folders, an unknown family refused, a swap, a per-family step-down, the CPU-only
build for the CPU mode, refused without it, a specialist served through the rung, a personal
request reaching a specialist) and `test_local_specialists.py` (10 new: the owner's assignment,
never off the machine, every local provider a family, validation, candidates not in the ladder,
never a shadow or explored first, `compare` by name, the gate report, `ask --provider`, `vesper
models`). `conftest.py`'s refusal of the real local model now takes the family argument (its
refusal unchanged: no test starts a local model of any family). `vesper eval`: identical to the
baseline.

### 4.3 The selectable-model contract (deliverable 3)

For the web page's model picker (a separate UI session builds the dropdown; its brief was
written by session vesper-4c, which agreed this shape on 2026-10-07). The rules are the decision
record's decision 3. What exists:

**The list: `vesper.core.model_registry.selectable(*, has_secret=None, offline=False)`.** No
network, no model loaded. One dict per `provider_config.PROVIDERS` entry, the ladder's order
first (`gemini`, `groq`, `local`), then the rest (`local-gemma3-1b`, `local-olmo2-1b`): a
provider added to the pins appears with nothing else to change (tested).

| Field | Meaning |
|---|---|
| `id` | What the page sends back as `model`; the `PROVIDERS` key |
| `label` | What the person sees (`ProviderConfig.label`), e.g. "OLMo 2 1B (on this machine)" |
| `model` | The exact model id |
| `where` | `hosted` or `local` (on this machine) |
| `rung` | Its place on the ladder (3 for every local model); `None` if unregistered |
| `status` | `production`, `candidate` (a specialist not yet admitted), ... |
| `specialties` | The owner's assignment, sorted (`[]` for the general models) |
| `accepts` | `NORMAL only` (the free tiers) or `any` (local) |
| `available`, `why_unavailable` | False with the reason when offline (hosted), no key is stored (`has_secret`, e.g. a vault's `has`), or a local model's files are not in `models/`; whether the GPU can take a local model is decided when it is asked |

`vesper models --json` prints the same list with this machine's keys and network state.

**The pick: `run_in_session(..., model=ID)` -> `run_request(..., model=ID)`**, for entry points
`ui` and `ui_voice` only (`model_registry.PICKABLE_ENTRY_POINTS`; `model_registry.pick` raises
`ValueError` for any other entry point or an unknown id, before any work). No `model` is the
ladder, exactly as before. With one: that model alone writes the answer (no fallback, never
explored, never shadowed, propensity 1); the route, the interpreter's reading, extraction and a
composite's model steps keep the ladder; the egress gate is unchanged (a hosted pick for a
personal request ends `blocked`, its reason ending "you picked Gemini 3.5 Flash-Lite (Google,
free tier): pick a model on this machine, or let vesper choose"); offline, a hosted pick is
refused with its reason; the answer is neither served from the answer cache nor servable from
it later (`memory/cache.py`'s eligibility excludes `decision_detail.model_choice`). Traced:
`decision_detail.model_choice = {picked, by: "person", route, refused}`; `vesper trace
--explain` prints "model  groq, picked by the person (route model)".

**What the UI session's backend adds** (deliberately not done here: `api/server.py` differs
between `main` and `ui-frontend`, and the page is that session's): in `submit`, read
`body["model"]`, keep it only if it is an `id` of `selectable()`, and pass it in `options`
(`run_in_session` takes `model=`); serve the list, either beside the `:models` view's text
(`/api/models` on `ui-frontend` already returns `{"text": ...}` from `print_models`, which now
lists the specialists too) or as its own route, with `has_secret=session.vault.has` and
`offline=core.network.offline_now()`. Show "Automatic" (send no `model`) as the default.

**Numbers.** `tests/test_model_choice.py`, 15 tests: the list's fields and order, its reasons,
a new provider appearing by itself, `pick`'s refusals, the narrowed answerer, and through
`run_request` with recorded providers: no pick is the ladder; a pick answers alone and is
traced; a failing pick has no fallback; a picked specialist answers on 127.0.0.1; a hosted pick
never takes a personal request off the machine; offline refusal; another front door refused
before anything runs; never into or out of the cache; the explorer's line; `run_in_session`
passes it through.

### 4.4 Quality on each specialty, measured (deliverable 2b, the measurement)

`vesper eval --local-models` (`eval/local_bench.py`, the slice `eval/golden/local_specialties.yaml`,
written before any model answered it): each specialist answers its own specialties and the
incumbent, Qwen3.5-2B, answers everything, through the real cascade (one model loaded at a time,
the persona first, as a request's answer is asked), on this machine. Run 2026-10-07 on AC
power: 108 questions, 168 answers (a sampled model answers each math item three times; OLMo is
greedy, so once); every answer kept in the scratch home's `data/eval/local-models/` for reading.

| Specialty | Qwen3.5-2B (incumbent) | Specialist | Read by hand |
|---|---|---|---|
| Math (30 word problems, exact answers) | **85/90 (94%)**, p50 2.4 s | OLMo 2 1B: **28/30 (93%)**, p50 1.7 s | Every miss a real error (OLMo listed the nine divisors of 36 and answered 8; Qwen once called a solvable problem impossible) |
| Summarizing (8 texts, 4 facts each that must survive) | **29/32 facts**, exact bullet count 6/8, p50 3.0 s | Gemma 3 1B: **21/32 facts**, bullet count 8/8, p50 1.6 s | Gemma follows the format and drops content |
| Coding (8 functions; parsed, never run) | parses 8/8, defines it 8/8, p50 3.9 s | Gemma: 8/8, 8/8, p50 2.6 s | A format tie. By eye: Gemma's `is_valid_ipv4` is wrong (it measures the whole string and indexes characters); Qwen's `second_largest` would fail comparing with `None` |
| Teaching (8 explanations; no automatic score) | median 124 words, p50 6.6 s | Gemma: median 36 words, p50 1.4 s | Gemma is terse and twice wrong: "91 is a prime number" (Qwen: 7 x 13), and a compound-interest example that does not compute |

**What the numbers say.** No specialist beats the incumbent on its own specialty. OLMo ties
Qwen on math (one point on 30 items is noise) and answers 1.4x faster at p50; Gemma answers
1.5-1.9x faster on coding and summaries (4.7x on teaching, mostly because its answers are a
third as long) but keeps fewer facts when summarizing and is shorter and sometimes wrong when
teaching; coding is undecided without the owner's blind picks. By the admission gate's own rule
("beats the tier it would displace", plan section 28) none is admitted on this evidence; each
stays a candidate, reachable by name (`vesper compare`, `vesper ask --provider`, the page's
picker). The routing slice for a specialty rule (`eval/golden/specialty.yaml`, 54 requests)
was written before any rule and is committed with this measurement; no rule is built unless a
specialist is admitted (section 5).

## 5. Questions for the owner

Asked after the audit, 2026-10-07; answered the same day (verbatim in the decision record,
decision 2): **Gemma 3 1B-it for coding, summarizing and teaching; OLMo 2 1B for math; a
specialist takes the local rung's place only; these two are all.**

Asked after the measurement (section 4.4), with four options (pickable only, route math to
OLMo, judge blind first, route all as assigned); answered 2026-10-08: **"Pickable only
(Recommended)"**. Neither specialist takes the local rung's place for any specialty: both stay
candidates, reached only when named (the page's picker, `vesper compare --with ...`, `vesper ask
--provider ...`). No specialty rule is built; `eval/golden/specialty.yaml` stays as the routing
slice for a later admission (a draft rule scored 53 of 54 on it in a scratch file and was not
committed). The ladder is unchanged: gemini -> groq -> local (Qwen3.5-2B).

To revisit later: the admission gate (`vesper models --results`) judges each specialist against
`local/qwen3.5-2b` once the owner's blind picks (`vesper compare --with local-olmo2-1b --with
local "..."`) reach 20 decided comparisons; `vesper eval --local-models` re-measures quality.

## 6. What only the owner can do next

- **Merge** `local-models` beyond PR #30 (`c1eb5bc` the contract, `8943da4` the measurement, and
  this decision commit). The UI session (`ui-polish`, session vesper-d6) has already merged
  `8943da4` and builds the page's picker on `selectable()` and `run_in_session(model=)`; it was
  promised a message before either changes.
- **Delete, if wanted, from the audit's list** (decision record, section 4.1): the four unused
  folders above 2B, 33.8 GiB (`rlm-qwen3-8b-v0.1`, `rlm-qwen3-8b-v0.1-Q4_K_M`,
  `gemma-4-e2b-local`, `qwen3.5-2b-local`), each with its confidence. vesper never deletes one.
- **Revisit a specialist**, if ever: 20+ blind picks per pair with `vesper compare --with
  local-gemma3-1b --with local "..."` (or `local-olmo2-1b`), then `vesper models --results`.

## 7. Found, not fixed (out of scope)

- **`env.diagnose_error` does not know a git worktree.** `probe_git` reads `.git` as a folder;
  in a worktree it is a file (`gitdir: ...`), so a project checked out as a worktree is "not a
  repository" and the git-rejection diagnosis offers nothing. It is why one test and golden
  entry `env-08` fail in this worktree and pass in the main tree. A fix is a capability change
  (follow `gitdir:`, read refs from the common folder), with its own version bump and tests.
  **Fixed 2026-10-24 (`env.diagnose_error` 1.1.0, branch `sources-and-fixes`)**, together with
  a second bug found beside it: a branch named `feat/x` was read as `x`, so its upstream was
  never found and `git push -u origin x` (a stray new branch) was offered.

## 8. Commands for the next session

From the worktree's own folder (`../vesper-local-models`, beside the main tree):

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\ruff.exe check .
.venv\Scripts\python.exe -m vesper.cli.main capabilities check
```

The worktree's `.venv\Scripts` holds copies of the main `.venv`'s pre-commit hook launchers
(`ruff.exe`, `detect-private-key.exe`, ...): the hooks name them relative to the checkout.
