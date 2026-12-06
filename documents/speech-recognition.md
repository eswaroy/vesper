# Faster speech recognition: measured, not admitted (top-tier E4, 2026-12-06)

**The question.** vesper hears with faster-whisper base.en, int8, on the CPU (`core/speech.Transcriber`).
The plan's E4 named two candidates to measure against it:

- a streaming English model built for laptops' CPUs: **Moonshine streaming small**;
- a larger Whisper on the GPU: **faster-whisper small.en**, float16.

Its rule: **adopt one only on a word error rate gain at equal or lower delay.**

**What was built** (`eval/stt_candidates.py`, `vesper voice setup|bench --stt NAME`,
`vesper voice bench --voices indian`). Measurement only: nothing a front door loads changed.

- **Pinned files.** Each candidate's files are pinned by hash at one commit and fetched only by
  `vesper voice setup --stt NAME` through `web.download`. The owner approved these downloads on
  2026-12-06 ([e4-download-batch.md](e4-download-batch.md)).
- **small.en** decodes exactly as base.en does: vesper's vocabulary as its prompt, beam 5. Its
  cuBLAS comes from the pinned llama.cpp folder, so no package was added.
- **Moonshine** runs through the `transformers` classes already in `.venv`, and none of its own
  code is run. It takes no prompt, so vesper's vocabulary and the owner's names cannot be given to it.
- **Indian-English voices.** `--voices indian` speaks the bench in Windows' Ravi and Heera (OneCore
  voices, resampled to 16 kHz). The owner speaks Indian English, and System.Speech has no such voice.

## Measured

All on the routing bench: golden v99's spoken requests, synthetic speech, scored by whether the
heard words route as the typed ones do (an upper bound on a real room).

**1. Whole bench** (1,200 requests × David, Zira, Hazel = 3,600; power not recorded):

| | Route like typed | Word error rate | p50 |
|---|---|---|---|
| base.en (today) | 81.5% | 18.0% | (E3's run) |
| small.en, GPU | 84.2% | 14.8% | 1,797 ms |
| Moonshine | 85.0% | 12.3% | 517 ms |

**2. Same power, back to back** (AC; the first 150 requests × the same three voices = 450):

| | Route like typed | Word error rate | p50 | p95 |
|---|---|---|---|---|
| base.en (today) | 82.0% | 12.1% | 554 ms | 638 ms |
| small.en, GPU | 82.2% | 10.4% | 1,936 ms | 2,177 ms |
| Moonshine | 80.0% | 10.8% | 359 ms | 643 ms |

**3. Indian-English voices** (AC; the same 150 requests × Ravi and Heera = 300):

| | Route like typed | Word error rate | Wrong dispatch | p50 | p95 |
|---|---|---|---|---|---|
| base.en (today) | **80.3%** | **11.4%** | 0 | 578 ms | 672 ms |
| Moonshine | 78.0% | 13.5% | 1 | 382 ms | 695 ms |

## The decision: neither is admitted; base.en stays

- **small.en** hears better in every run, but it is 3.5 times slower: it fails "equal or lower
  delay".
- **Moonshine** meets the rule in the American and British voices: a lower error rate, a p50 about
  200 ms sooner, and the same p95. In the Indian-English voices, the closest stand-in for the
  owner's own accent, it hears worse: 13.5% against 11.4%, 78.0% against 80.3% routed as typed,
  and one wrong dispatch where base.en had none. That fails the rule where it matters most.
- Admitting Moonshine would also have meant:
  - loading torch at run time (in `.venv` today, unused by vesper);
  - losing the vocabulary prompt that keeps "vesper" from being heard as "the best for";
  - losing the owner's names given as hotwords.

**What would reopen it.** A candidate that hears the owner's own recordings better, at equal or
lower delay; the owner's room is the real test, and Windows' Indian-English voices are only a
stand-in. Candidates worth trying then:
- Moonshine's next English models;
- small.en in int8 on the GPU, which may close the delay gap.

## Found on the way

**A full stop stopped spoken requests.** Whisper ends every sentence with one. The voice path
passed it to the request as heard, so a request heard word for word could still lose its dispatch.
Adding "." alone to the golden set's spoken requests changes 35 of 1,200 decisions; 15 of them
lose a dispatch (the experiment requests, `data.*`, `hf.*` and others). Capital letters change
none.

**Fixed (branch `tt-spoken-stop`).** `spokenwords.normalise` drops the closing full stop, or the
trailing "...", from heard words. A question mark stays, and so does a file's own dot. This runs in
every way vesper hears: `vesper voice`, the page's voice and the phone's push-to-talk all pass
through `conversation.handle`. Typed requests never pass through it.

- **The probe:** 35 -> 0 of 1,200 decisions change.
- **The bench**, today's base.en, the same first 150 requests, AC:

  | Voices | Route like typed, before | After | Wrong dispatches |
  |---|---|---|---|
  | US and UK (450) | 82.0% | **86.9%** | 0 and 0 |
  | Indian English (300) | 80.3% | **84.7%** | 0 and 0 |

- W12's voice acceptance set: 32 of 32.

## Limits

- Synthetic voices, the first 150 requests for the same-power and Indian runs, and one run each.
- The whole-bench run's power state was not recorded, so its delays are not compared.
- Telugu and the wake word were not measured with the candidates. The wake check stays base.en's
  in any case.
