# The end of a spoken turn, read from the sound (top-tier E2): measured, not admitted

*2026-12-04, branch `tt-e2-turns`. The plan's item E2, "end of turn by a small classifier". The
owner approved the one download on 2026-12-04 ([e2-download-batch.md](e2-download-batch.md)).*

## The question

Today a spoken request ends after 1,000 ms of quiet. If the last words cannot end a sentence
("... about", "... and the"), vesper waits up to 2,400 ms more for the rest
(`core/voice.py`: `END_SILENCE_MS`, `HOLD_MS`, `UNFINISHED_WORDS`). A turn-detection model also
hears *how* the words were said: a falling tone, a drawn-out syllable. It could end a finished
request sooner and wait through a pause after words that only look finished.

**The plan's gate:**

- 95% of paused requests heard whole on `vesper voice bench --pauses`;
- 0 finished requests held;
- the owner's own pauses read from `decision_detail.heard`.

## What was built

- **The model.** Smart Turn v3.2, CPU build (Daily / Pipecat, BSD-2-Clause): a Whisper Tiny
  encoder with a linear head, 8M parameters, int8 ONNX, 8,679,182 bytes.
  - It is pinned at its commit and SHA-256 in `speech.TURN_FILES`. It is kept apart from
    `speech.PINNED` because listening never requires it.
  - `vesper voice setup` fetches it into `tools/models/turn/` through `web.download`.
- **`core/turnend.py`.**
  - `features` is Whisper's 80-band log-mel of the last 8 s, padded with silence at the start. It
    is ported to numpy and held to `transformers.WhisperFeatureExtractor` by a test (within 1e-3).
  - `TurnDetector.finished(audio)` gives the chance the turn has ended.
  - `load()` gives None when the file is missing or is not the pinned one, so the fixed rule
    stands.
  - Speed on AC, 2 threads: p50 30.8 ms, p95 40.4 ms a check (features 5.8 ms of it).
- **`voice.utterance(..., turn=, turn_after_ms=, turn_done=, turn_wait_ms=, turn_checks=)`.** Once
  a quiet run after speech reaches `turn_after_ms`, the audio so far is scored once. At
  `turn_done` or above, the request ends there. Below it, listening waits `turn_wait_ms` of quiet.
  Speech that comes back resets it.
- **The word hold and the conversation.**
  - `hold_for_more` passes the model what was said before the pause together with the rest.
  - `Conversation(turn=...)` uses it awake and in the hold.
  - `voice.quiet_waited` gives the per-turn timing the quiet actually waited.
- **The trace.** `decision_detail.heard.turn` records checks, waited and last (numbers only). It
  appears only when a model was used.
- **The bench.**
  - `vesper voice bench --pauses --turn` runs eight model settings beside today's rule
    (`endpoint_bench.TURN_SETTINGS`).
  - `--inside` puts the pause inside one sentence spoken whole, found by Whisper's word times (see
    below).
- **Found and fixed on the way:** the pause bench's stand-in task runner did not accept the
  `language` and `turn` arguments the conversation has passed since W12. So `vesper voice bench
  --pauses` failed on its first request.

## Measured (AC, 2026-12-04; SAPI's David voice, synthetic, 60 golden requests a row)

Halves spoken apart (the bench as it was):

| Setting | Any word: paused heard whole | Hesitation: paused heard whole | Unpaused whole | Unpaused waited |
|---|---|---|---|---|
| today's rule (1,000 ms + hold) | 50/60 (83.3%) | 53/60 (88.3%) | 60/60 | 0 |
| model at 240 ms | 11/60 | 33/60 | 47-48/60 | 5-6 |
| model at 320 ms | 16/60 | 32/60 | 48/60 | 3 |
| model at 480 ms | 33/60 (55.0%) | 47/60 (78.3%) | 59/60 | 2-4 |
| model at 320 ms, wait 3,000 ms | 17/60 | 32/60 | 47/60 | 2-3 |

**The halves were unfair to the model.** Each half was synthesized as its own sentence, so the
first half ended with a finished sentence's falling tone, which is exactly what the model
listens for. So `--inside` speaks each request whole once and puts the pause between two of its
words.

The pause inside one sentence (`--inside`):

| Setting | Any word: paused heard whole | Hesitation: paused heard whole | Unpaused whole |
|---|---|---|---|
| today's rule | 53/60 (88.3%) | 55/60 (91.7%) | 60/60 |
| model at 240 ms | 26/60 | 29/60 | 47-48/60 |
| model at 320 ms | 26/60 | 35/60 | 48/60 |
| model at 480 ms | 38/60 (63.3%) | 44/60 (73.3%) | 59/60 |
| model at 320 ms, wait 3,000 ms | 25/60 | 35/60 | 47/60 |
| model at 320 ms, wait 3,000 ms, finished at 0.7 | 26/60 | 33/60 | 48/60 |

- **Ending sooner.** When the model ends a request, it does so after 240-480 ms of quiet instead
  of 1,040 ms (p50).
- **But it is wrong too often.**
  - It hears half-sentences as finished, so paused requests are split.
  - It ends sentences said whole at their own short gaps: up to 13 of 60 unpaused requests became
    two requests.
- **No setting comes near the gate,** and every one is below today's rule.

**Not a bug in the port.** A probe scored 40 sentences said whole, and each cut inside at a word,
with 300 ms of quiet after:

- whole sentences p50 0.98 (93% at or above 0.5);
- cut ones p50 0.90 (75% at or above 0.5);
- AUC 0.82.

The model does tell them apart, but on this speech it calls most unfinished sentences finished.

**Limits.**

- The speech is SAPI's, not a person's: a synthetic voice may be outside what the model learnt.
- The owner's own voice is untested. Vesper keeps no audio, so `decision_detail.heard` holds
  pauses, not sound to score.
- A live trial in the owner's room would be the next evidence, and is theirs.

## Decision: not admitted

- No front door loads the model.
- `vesper voice`, the tray and the page end requests exactly as before.
- With the model absent, nothing changes.
- The code stays for the bench and for a later candidate (a model fine-tuned on the owner's own
  pauses would need audio that vesper does not keep, and a new download list).
- Golden set and routing are unchanged, so there is no golden line.
