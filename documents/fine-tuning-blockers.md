# Fine-tuning on captured Q&A: what blocks it today

*Written 2026-10-09 on branch `assistant-capabilities`, as the brief asked ("if you notice
anything blocking that future work, write it down in a decision doc; do not build the training
pipeline here"). Nothing here is built. Fine-tuning is Phase 9 (`ml-training`), behind its own
eval discipline; this records only what was found while building the assistant capabilities.
Every number is from the owner's own store, read-only and content-free, on 2026-10-09.*

## What exists

The trace store holds **465 live top-level requests** and **197 live model answers** (outcome
`answered`, route `model`), plus **5,079 imported rows** from the owner's ChatGPT and Claude
history. There are **21 explicit ratings** (`vesper rate`, `:good`/`:bad`, the page's good and
bad). `vesper compare` holds 23 judged picks (Phase 3).

## Blockers, most fundamental first

1. **The exact input a model saw is not stored.** A trace keeps the person's words (`raw_text`)
   and the answer (`output_text`), and names the prompt by version (`executed`, such as
   `grounded@ground-1`). It does not keep the messages actually sent: the persona
   (`core/persona.py`), the surfaced facts, the corpus excerpts, the spoken-answer
   instruction. There is no prompt column. A training pair built from `raw_text` →
   `output_text` would teach answers to questions the model never saw in that form. **Needed
   first:** a decision on storing the assembled messages, or a content hash plus a
   re-assembly that is proven exact. Either must respect `local_only` excerpts and the
   egress gate's masking, and must be reachable by `vesper forget`.
2. **There are almost no labels.** 21 ratings across 197 answers, and **0 shadow answers**
   recorded. The 5% shadow rate is on in the front doors, but no shadow row exists in the
   owner's store, so the pairwise data the plan's reward model needs is not accumulating.
   Find out why before relying on it. One re-ask in 97 answers (Phase 6 metrics) is too thin
   an implicit signal. A fine-tune now would have nothing to filter by quality.
3. **No answer-quality eval set exists.** The golden set and the held-out slice score routing,
   not answers. Invariant 8 needs a quality slice, with its own held-out part, before any
   fine-tune could be judged better or worse than the model it replaces.
4. **`vesper forget` must reach a training set.** The privacy rule is that forgetting is
   transitive ("its embedding, cache entries, and derived training rows"). No training store
   exists yet. When one does, every row needs a back-reference to its trace id, the way
   facts, reminders and drafts carry theirs, and `retention.forget`/`purge` must learn it in
   the same commit.
5. **What must never be training data.** Tool results that hold the owner's own data:
   - `gmail.search` and `gmail.read` (their mail);
   - `gcal.*` results (their calendar);
   - `reminders.*` and `gmail.draft` (their own words, kept locally);
   - `paper.fetch` and corpus excerpts marked `local_only`.

   The past-conversations index already keeps no tool result (`memory/corpus/conversations.py`).
   A training export must follow the same rule by construction, and must exclude anything
   above NORMAL. CRITICAL values are masked in `raw_text`; HIGH content is stored unmasked on
   local disk.
6. **Provider terms are unchecked for this use.** Most of the 197 answers came from the free
   tiers of Gemini and Groq, and the imported history came from ChatGPT and Claude. Whether
   each provider's terms allow training another model on their outputs has not been checked.
   The owner decides this, after reading each provider's current terms; this note does not
   assert an answer.
7. **The store is not encrypted yet.** `vesper store encrypt` waits for the owner's yes
   (`documents/data-lifecycle.md`). A training copy of personal answers should not exist while
   the source is plaintext, and it must never sit in a synced folder (`data/` rule).

## Not blockers

- **Compute:** a LoRA on a small model fits the free Kaggle T4 allowance (CLAUDE.md).
- **The local rung** (Qwen3.5-2B, GGUF through llama.cpp) would need its Hugging Face weights
  for training and a GGUF conversion afterwards. Whether the old transformers copy is kept is
  the owner's call: vesper lists, the owner deletes.
