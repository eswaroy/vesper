# E2: the turn-detection model, for the owner's approval (Q3: a list first)

*Top-tier plan item E2, "end of turn by a small classifier", prepared 2026-12-04. Nothing below
downloads until the owner approves this list. Anything not on it needs a new list.*

**Approved by the owner on 2026-12-04** ("Approve (Recommended)"): the one file below, fetched
through `vesper voice setup`. It is fetched, hash-checked and in `tools/models/turn/`.

## Why

Today a spoken request ends after 1,000 ms of quiet. If the last words look unfinished ("... to
the", "... and"), vesper waits up to 2,400 ms more for the rest (`core/voice.py`, `END_SILENCE_MS`
and `HOLD_MS`). On the pause bench this hears 86.2% of paused requests whole. It costs 240 ms on
every finished request, and a pause over 1 s after finished-looking words still splits the request
(11 of 80).

A turn-detection model listens to *how* the words were said (pitch falling, a drawn-out syllable,
breath), not only which words. It can end a finished sentence sooner and keep waiting on an
unfinished one. The plan's gate: 95% of paused requests heard whole on `vesper voice bench
--pauses`, 0 finished requests held, and the owner's own pauses from `decision_detail.heard`.

## The one file

| | |
|---|---|
| Model | **Smart Turn v3.2, CPU build** (Daily / Pipecat), `pipecat-ai/smart-turn-v3` |
| File | `smart-turn-v3.2-cpu.onnx`: 8,679,182 bytes |
| SHA-256 | `2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f` (the Hub's LFS hash) |
| Revision | commit `f766f81d3cfdf7737ac64aad813d91bbfd56bf93` |
| Licence | BSD-2-Clause (permissive; the notice is kept in `tools/models/turn/SOURCE.txt`) |
| What it is | A Whisper Tiny encoder with a linear head, 8M parameters, int8. It reads up to the last 8 s of 16 kHz audio and gives the probability that the speaker has finished. 23 languages, English among them; Hindi and Marathi are in its training data, Telugu is not. |
| Format | ONNX: weights and a graph, no code. It runs in `onnxruntime`, already in `.venv` (the wake word and the voiceprint use it). **No new package.** |
| Speed (theirs) | "as little as 10 ms on some CPUs"; vesper measures its own, on battery and on AC. |

## How it would be fetched and used

1. **Fetched by `vesper voice setup`**, beside the speech-to-text files. It goes through
   `web.download` and the Hugging Face CDN allowance that already exists. The file is checked
   against the SHA-256 above and removed on a mismatch. It is pinned (as built: `speech.TURN_FILES`,
   apart from `speech.PINNED` because listening never requires it) and checked before every load,
   like every voice model.
2. **Read with vesper's own code.** The model's reference code needs the `transformers` package for
   one step: turning sound into Whisper's log-mel features. Vesper ports that step to numpy, and a
   test holds the port to the reference (only where `transformers` is already present: it sits in
   `.venv` unused and undeclared, and is never imported at run time).
3. **Off until measured.** Until the bench meets the gate the model only runs in the bench. If it
   meets the gate, it decides between the hold and ending the request. The fixed rules stay as the
   fallback when the file is missing. Audio is never stored or sent: the last 8 s are scored in
   memory and dropped, as today.

## What is not on this list

- The GPU build (`smart-turn-v3.2-gpu.onnx`, 32 MB, fp32): about 1% more accurate by its makers'
  account, but the card belongs to the local model (B3).
- The training datasets (`pipecat-ai/smart-turn-data-v3.2-*`): fine-tuning on the owner's own
  pauses would be a later list.
- Silero VAD: vesper already decides speech and quiet with its noise floor (`voice.NoiseFloor`).
