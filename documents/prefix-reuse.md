# Reusing the local model's prompt prefix

*Top-tier plan item B5, built 2026-11-28 on branch `tt-b5-prefix`.*

The local model (Qwen3.5-2B on the MX450) answered its first word in 4.4 s for a 786-token prompt.
The plan expected that a prefix reused across calls (the persona, the instructions) would bring
that under 1.5 s.

## What was found first

- **The model is a hybrid.** Its GGUF header has `ssm.*` keys and `full_attention_interval = 4`:
  three of every four layers are recurrent. Read from the header alone, with no weights loaded.
  A recurrent state cannot be cut back to an arbitrary prefix, so llama.cpp reuses a prefix only
  from a saved checkpoint. In the pinned build (b11371), checkpoints are spaced at least 8,192
  tokens apart, which is more than vesper's whole 4,096-token context.
- **One server slot holds one prompt's state.** A spoken HIGH request is first read (the
  interpreter's prompt: about 600 tokens of fixed instructions, then a capability list, then the
  words) and then answered (the persona, then the words). The two kinds evicted each other, and
  vesper ran `--cache-ram 0`, which turns off the host-RAM cache of recent prompts. So every
  prompt was read from nothing.

## The measurement

`vesper eval --prefix-reuse` (`eval/prefix_bench.py`) asks the real local model through vesper's
own `LocalModel` and `stream_chat`, exactly as the cascade's local rung does. Every memory limit
and the watchdog stay on, and nothing leaves the machine.

- **The prompts:** 16 synthetic NORMAL questions, each read and then answered. That is 32 prompts.
- **Two passes:** once with `cache_prompt` off (every prompt read from nothing: the reference),
  then once with it on.
- **Settings:** temperature 0 and a fixed seed.
- **The gate (the plan's):** the first word under 1.5 s on a warm prefix, and every answer
  byte-identical with and without the cache.
- **What is kept:** numbers only, in `eval/results/prefix-v1.json` (AC, commit `fcff05c`):

| Configuration | Reading, first word p50 / p95 | Answer, first word p50 / p95 | Identical | Differing, same decision |
|---|---|---|---|---|
| No RAM cache (before) | 2,681 / 2,694 ms | 497 / 531 ms | 32/32 | none |
| **RAM cache 192 MiB (the new default)** | **443 / 512 ms** | **151 / 176 ms** | 25/32 | **7 of 7** |
| RAM cache 192 MiB, checkpoints every 256 tokens | 527 / 664 ms | 184 / 304 ms | 25/32 | 7 of 7 |
| Checkpoints every 256 tokens, no RAM cache | 2,681 / 2,694 ms | 497 / 531 ms | 32/32 | none |

"Before" is taken from the steady row: the last row in the table is the same setting as the
first, measured later in the run. **The first configuration a process starts is slow**, in every
run: readings at 2.3, 3.5 and 6.1 s. That is a warm-up of the first server in a fresh process,
not this setting. The run's own first row is kept in the result file, with a note.

## The gate

- **The first word under 1.5 s on a warm prefix: met.** A reading takes 0.44 s (about 6x faster)
  and an answer 0.15 s (about 3x faster).
- **Answers byte-identical: met for answers (16 of 16), missed for readings (9 of 16).**
  - All 7 differing readings keep **the same decision** (the JSON `kind` that routes the
    request).
  - Their wording parts after 1 to 130 characters.
  - The same 7 differ, at the same positions, in two separate runs, so the difference is
    reproducible, not random.
  - llama.cpp's documentation warns of this: logits are not bit-identical across batch sizes,
    and reuse changes how a prompt is batched.
  - A local reading never dispatches anyway (it only answers), so a different wording changes no
    action.

## Decided under the owner's delegation

- **`Limits.cache_ram_mib = 192`.** It is bounded by construction to a tenth of the server's
  committed-memory cap, and it is held in the server's own memory: never on disk, and gone when
  the server stops (after 10 idle minutes, or with vesper). The prompts it holds are the ones
  already in the model's own context, on this machine. The card's memory is unchanged (1,459 MiB
  in every configuration).
- **No checkpoint change** (`checkpoint_min_step = None`, the server's default). Closer
  checkpoints added nothing measurable.
- **The readings' byte differences are accepted**, with the decision unchanged in every case
  measured. If a later test shows a reading's decision changing, the setting goes back to 0.

The scoreboard's "Local answer, first word" row now reads `prefix-v1.json`.
