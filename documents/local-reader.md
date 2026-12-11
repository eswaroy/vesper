# The local reader (top-tier C3)

A small LoRA adapter on the local Qwen3.5-2B that reads a request the rules did not place, as
`core/interpreter.py` asks a model to: one capability from a short list, or answer, chat, wish.
Today a local reading never dispatches (`interpreter.DISPATCHING`, measured 2026-10-03: 13 wrong
of 74). The adapter is the attempt to earn that, measured against a gate of **0 wrong picks on a
fresh slice**; until it is met and the owner admits it, nothing changes on the request path.

## The owner's answers (2026-12-04)

- **What it learns from:** the golden set's entries and requests written by rule from the specs'
  own examples. Never the owner's own requests, never the fresh slice, never words the egress gate
  rates above NORMAL (all of it goes to Kaggle).
- **Teacher:** Groq's `openai/gpt-oss-120b` alone, never Gemini.
- **Download:** the trained file's name, size and hash are listed first; nothing comes onto the
  machine until the owner approves.

## The pieces

| Piece | Where | What it does |
|---|---|---|
| The short list | `interpreter.shortlist`, `interpreter.messages_for` | the reader is offered the 12 capabilities nearest the request (`registry.match` among what the resolver would offer), not all 231: the full listing is over 2,000 tokens. Training and inference build the same messages (tested) |
| The fresh slice | `eval/golden/reader_fresh.yaml` | 107 requests written for this gate (60 dispatch, 27 model, 20 wish), none a golden entry or a spec's example; never trained on |
| The training set | `training/reader.py` | golden dispatch = its capability; golden model route = answer (chat when the teacher said so); golden wish = a wish with the teacher's reply, only when the teacher agrees; spec examples = their capability by construction; anti-examples = what the teacher read them as, never the spec they are anti to. Two rule-written variants per example ("can you ...", "hey vesper, ..."), each in its source's split. A target not on the short list is dropped (the reader could never pick it). Dev is 10% by a salted hash of the words |
| The teacher | `training/teacher.py`, `vesper reader teach` | Groq only (a runtime that could reach anything else is refused), asked exactly the interpreter's messages, held to `interpreter.parse`; 10 s apart; kept one line a reading in `data/training/reader/teacher.jsonl` by the words' hash, never the words; resumable; stops after 3 refusals in a row. One trace row per pass (`reader.teach`, counts only), each call a child row |
| The Kaggle script | `training/kaggle_reader.py`, `vesper reader script` | the template with the payload as one string literal (the egress gate reads every word before `kaggle.run` sends it). 16-bit LoRA r16 on the text layers (Unsloth advises against 4-bit on Qwen3.5), prompt masked, 2 epochs, a NaN loss stops it; reads the dev split greedily; converts the adapter with llama.cpp's `convert_lora_to_gguf.py` at the server's own tag (b11371); prints the file's SHA-256, size and dev scores as its last line |
| Getting the file | `vesper reader trained RUN`, `vesper reader fetch --run RUN`, `vesper reader install FILE --run RUN` | the hash and size are read from the run's own log through Kaggle's API; `fetch` downloads only the one output file named `reader-lora.gguf` through `web.download`, capped at the logged size (no new egress exception: its address passes the gate as it is); `install` (also for a file downloaded by hand) copies it into `models/qwen3.5-gguf-local/adapters/` only when it hashes to what the log said, never over a file |
| Loading it | `core/local_llm.ADAPTERS`, `LocalModel.adapter_id` | an adapter is loaded only once pinned by hash in code; llama-server starts with `--lora FILE --lora-init-without-apply`, so every request is the base model unless it asks; the id is its place among the family's pinned adapters on disk, the same in every vesper process (a borrowed server under B3 is asked by the same id) |
| Asking for it | `ModelRuntime.complete(adapter=)`, `interpret(adapter=)` | `"lora": [{"id": N, "scale": 1}]` reaches the local rung only (as B4's schema); an adapter not loaded is refused before anything is asked |
| The gate | `vesper eval --golden src/vesper/eval/golden/reader_fresh.yaml --live-understanding --reader local --shortlist 12 [--adapter reader]` | the understanding measurement, reading from the short list; a local pick is scored as if it had run |

## Measured

**Baseline, before any training** (2026-12-04, base Qwen3.5-2B Q4_K_M on the GPU, short list of
12, the fresh slice): read 51 of 107 (the rules dispatched the rest); **16 wrong picks** (4 chose
the app on screen with none in front; the rest look-alikes such as `fs.search`, `social.post_bluesky`);
3 dispatches recovered; 29 of 36 no-dispatch entries routed right; p50 1.97 s a reading.

The teacher on Groq: p50 0.67 s a reading; prompts about 1,030 tokens. The first pass (2026-12-04,
capped at 120 to leave the owner's daily Groq tokens): 120 read, 0 refused, 0 unusable, 2 never
sent (above NORMAL); 89 wish, 15 answer, 9 capability, 4 screen, 3 chat. The golden wishes it
disagreed with (16) are left out; the 4 screen readings are left out (every training prompt says
no window is in front, and the base model's own mistakes held 4 such). The second pass
(2026-12-05): 118 read, 2 refused, 0 unusable, 3 never sent (above NORMAL); 238 readings kept in
all, for a fuller second training run once more passes have read the anti-examples.

The first training set (`reader-d2d704374ac5.py`, 696 KB): 4,342 examples, train 3,895, dev 447;
3,307 capability, 785 answer, 250 wish; left out: 817 waiting for the teacher, 602 not on the
short list, 52 above NORMAL, 39 not a reading, 16 the teacher disagreed. Run privately on the
owner's Kaggle on a T4 through `kaggle.run` (2026-12-04 20:29). **It stopped at 20:35 before
training**: the run had no network (pypi.org did not resolve), though Kaggle stores the run as
internet on. A CPU-only probe run (`netprobe-reader`) confirmed it: pypi.org, huggingface.co and
github.com do not resolve from the owner's runs. Kaggle gives a run internet only once the
account has verified a phone number; that is the owner's step (Kaggle, Settings, Phone
verification). The script then reruns unchanged (`vesper reader script` writes the same file).

**The first trained adapter** (rerun 2026-12-04 20:59 after the owner verified the phone; a CPU
probe first confirmed pypi.org, huggingface.co and github.com resolve): complete. Train loss
0.33 at the first log to 0.003 at the end of 2 epochs, no NaN; training 8,159 s (0.06 steps a
second on the T4: Qwen3.5's kernels), the whole run 8,665 s. `reader-lora.gguf` 21,837,152
bytes, SHA-256 `077ee2703de365a9a5bafdd3fcf8015d0c9c781554bf7a6e62b20985d00bf3d1` (read from the
run's own log by `vesper reader trained`). **Dev (447, same distribution as training, fp16 on
Kaggle): 433 right, 13 wrong picks, 0 unusable.**

**Fetched and pinned (2026-12-06, the owner's word: "you only download ... C3 ... then I run the
gate").** `vesper reader fetch --run OWNER/SLUG` reads the size and SHA-256 from the run's own log
first, then finds `reader-lora.gguf` among the run's outputs (every page of
`ListKernelSessionOutput`) and downloads only that file through `web.download`, at most the logged
size. Its address on `www.kaggleusercontent.com` passed the egress gate as it is, so no exception
was added. `install` placed it in `models/qwen3.5-gguf-local/adapters/` because it hashed to what
the log said. It is pinned in `local_llm.ADAPTERS` (21,837,152 bytes, `077ee270...`). Its GGUF
header was checked against both base files: architecture `qwen35`, `adapter.type` lora, alpha 16,
192 tensors, and all 96 target tensors exist in Q4_K_M and IQ3_M with matching shapes. Both flags
the server is started with (`--lora`, `--lora-init-without-apply`) are in the pinned b11371's own
help.

**Not yet tried live.** Three tries on 2026-12-06 were refused by the local model's own memory
floor: it would have left 1,135-1,208 MB of RAM against 1,536 MB, and the floor is never lowered.
The check is written (base answers byte-identical with the adapter loaded and not applied; a few
hand-written requests read with it applied) and waits for free memory. Until then, **a server that
will not load the adapter never takes the local model away.** If it exits while loading with
`--lora`, it starts once more without the adapter. A request that asks for the reader is then
refused, saying why (`local_llm._State.refused_adapters`, tested). One limit: a borrower of that
server (B3) is not told, and its own reader requests fail.

**The gate is the owner's**: `vesper eval --golden src/vesper/eval/golden/reader_fresh.yaml --live-understanding
--reader local --shortlist 12 --adapter reader` passes only with 0 wrong picks on the fresh slice,
and admission is typed by the owner.

## The gate, run by the owner (2026-12-11): not passed

On the fresh slice (107 requests, the adapter applied, the 12-name short list) the reader was given
the 51 requests the rules did not place. It picked a capability for 5: 3 right and **2 wrong**
(`rdf-125` as `web.fetch_clean`, `rdf-210` as `app.open`). The gate is 0, so nothing changes: **a
local reading still never dispatches.**

| | Base Qwen, short list | With the adapter |
|---|---|---|
| Wrong dispatches the run counts | 16 | 9 |
| Of those, the reader's own | 9 | **2** |
| Requests nothing should dispatch, sent the right way | 29 of 36 | 34 of 40 |
| One reading, p50 | 1,966 ms | 1,578 ms |

The run counts the whole path: in both columns 7 are dispatches the rules make before the reader is
asked, so the baseline's "16 wrong picks" above were 9 of its own. The third row's totals differ
between the runs, as the report counted them. Nothing was changed because of these results: doing
so would spend the slice.

## Limits

- The training set is 93% capability picks before the teacher's anti-examples arrive; the free
  tier's daily tokens read about 120-180 a day, so the anti-examples come over several passes.
- A capability not on the request's short list cannot be chosen by the reader (665 examples were
  dropped for it): a recall limit, not a safety one.
- Not admitted: a local reading still never dispatches. Admission is the owner's, typed, on the
  gate's number.
