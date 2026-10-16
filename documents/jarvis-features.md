# The Jarvis features: record and handover

Branch `jarvis-features`, created 2026-10-16 from `conversation-memory` at `b33a274` (PR #43, not
yet merged). The owner's request, after the conversation-memory work: implement every feature in
the recommended list, in order, "very effectively and accurately", and for the first: "I want to
check voices first and I want to decide which one I want".

| # | Feature | State |
|---|---|---|
| 1 | A natural offline voice, chosen by the owner | built; the owner's choice pending (section 1) |
| 2 | Speak while it thinks | next |
| 3 | A wake word that knows the owner's voice | to come |
| 4 | Interrupting vesper mid-sentence | to come |
| 5 | A spoken morning briefing | to come |
| 6 | Google Calendar alerts | to come |
| 7 | Browser actions, always confirmed | to come |

Measurements are from this laptop (i7-1195G7, 4 cores, 16 GB, Windows 11). Where it says "on
battery" the laptop throttles: the same run was up to 3 times slower at 31% charge than at 50%.

---

## 1. A natural offline voice (`core/voices.py`, `vesper voice speaker`)

### 1.1 What the owner asked, and what was not decided for them

"I want to check voices first and I want to decide which one I want." So nothing changes how
vesper sounds until the owner runs `vesper voice speaker NAME`. Until then `default` is today's
voice: Windows' default SAPI voice (David on this machine) at vesper's usual rate, through the
same `core/speech.Speaker` as before.

The audition page (a private claude.ai artifact) plays forty voices reading the same four
sentences, loudness-matched to -20 dBFS RMS so no voice wins by being louder, with each family's
measured speed, download size and licence. Choosing a voice there shows the command to run.

### 1.2 The candidates and how they were chosen

Searched in October 2026 for local voices that are natural and fast on a laptop CPU. Each
candidate's files were fetched at one exact Hugging Face commit and checked against the Hub's
SHA-256 (or git blob id) before anything ran.

| Family | Model | Licence | Files | Plugged in | On battery |
|---|---|---|---|---|---|
| Supertonic 3 | Supertone, ~99M, ONNX, 10 voices (F1-F5, M1-M5) | model OpenRAIL-M; sample code MIT | 398 MB for all voices | 0.26x real time at 8 steps (0.18x at 5); first sentence 0.4-0.6 s | 0.2-0.7x at 5 steps; first sentence 0.4-1.6 s |
| Kokoro 82M | onnx-community fp32, 15 English voices auditioned | Apache-2.0; espeak-ng and phonemizer GPL-3.0 | 326 MB + 0.5 MB a voice | 0.37x; first sentence 0.7-0.8 s | 1.1-1.8x; first sentence 1.7-3.8 s |
| Piper | rhasspy/piper-voices, 6 auditioned | engine GPL-3.0; each voice's recordings their own | 63-121 MB a voice | medium 0.045x, high 0.26x | medium 0.19x, high 1.0x |
| Windows | OneCore voices via WinRT, SAPI's default | built in | none | 0.01x | 0.01x |

"x real time" is synthesis time over speech time: under 1 keeps up with speech. Every family was
timed on the same text, interleaved over rounds; the plugged-in figures are two rounds at 52-53%
charge, the battery ones three rounds at 31-32% and one sitting at about 50%.

Not adopted:

- **Kokoro's int8 file** (`model_quantized.onnx`, 92 MB): 4.4-5.1x real time. Its quantized
  convolutions (`ConvInteger`) run slowly in onnxruntime on this CPU. Only the fp32 file is
  pinned.
- **Pocket TTS** (Kyutai): an independent CPU benchmark measured it at 0.71x with a lower
  quality score than Kokoro (UTMOS 4.10 against 4.44), and its runtime is PyTorch. Not
  auditioned.
- **Supertonic's own SDK** (`pip install supertonic`): it fetches its own files through
  `huggingface_hub`, a second HTTP stack that bypasses vesper's egress gate. Its inference, about
  a hundred lines, is ported instead (`SupertonicEngine`, with the MIT notice), and the files come
  through `web.download` like every other model vesper fetches.

Intelligibility, by machine: every audition clip was transcribed by vesper's own pinned Whisper.
38 of the 40 shown voices came back word for word. Supertonic F2 was heard as "the first warts"
for "the first one starts", and Piper Ryan's "Go ahead?" was misheard. On a harder sentence
(times, a date, a percentage, a price, an arXiv id, "GHz"), Supertonic garbled the arXiv id and
"GHz". So every chosen voice now gets its words through `speakable`, which spells ids and long
codes digit by digit and writes units out. Kokoro and Piper read them through espeak-ng anyway.

### 1.3 How it works

- `vesper voice speaker` lists the voices. `vesper voice speaker supertonic:M1` checks the
  family's packages, fetches the voice's pinned files that are missing (`fetch`, through
  `web.download`), hashes every file (`problems`), loads the voice, says a test line, prints how
  fast it was, and only then saves the choice (`data/voice/settings.json`, key `speaker`, beside
  the wake-word settings). `vesper voice speaker default` goes back. `vesper voice check` reports
  the voice and whether it can load.
- **One speaker for every front door** (`open_speaker`): `vesper voice`, `vesper voice --single`,
  the tray's voice, the page's spoken replies and the reminder alarm. A chosen voice that cannot
  load (a file gone, a package missing) is replaced by today's voice and the reason is printed
  (`Fallback.why`); vesper never goes silent.
- **`VoiceSpeaker`**: the words are made speakable, split into parts (sentences; a long first
  sentence at its first comma, so the first sound comes sooner; no part over 280 characters), and
  each part is synthesized while the one before it plays, through one output stream
  (`Player`, sounddevice). `stop()` silences it at once: 0.35 s from the call to finished on the
  real device. Synthesized audio lives only in memory; **nothing writes a sound file and nothing
  leaves the machine**.
- **Engines**: `SupertonicEngine` (8 refinement steps plugged in, 5 on battery, read from
  `core/power`), `KokoroEngine` (kokoro-onnx 0.6.1 given the pinned voice as an array; only the
  project's own espeak-ng from `espeakng_loader` is loaded, and `PHONEMIZER_ESPEAK_LIBRARY` set
  is refused rather than followed), `PiperEngine`, `WindowsEngine` (one long-lived Windows
  PowerShell: the voice named in an environment variable, the words on stdin, the WAV back as one
  base64 line; WinRT needs `WINDIR` as well as `SYSTEMROOT`). Each loads once per process
  (`engine`), four onnxruntime threads, leaving the rest for the microphone and wake word.
- **Today's voice can stop too** (`core/speech.Speaker.stop`): SAPI's `Speak()` has no cancel,
  so its process is ended and the next line starts a fresh one. Feature 4 needs both.

### 1.4 Downloads and the egress gate

The pinned files come from three Hugging Face repositories at fixed commits:
`Supertone/supertonic-3@3cadd1ee`, `onnx-community/Kokoro-82M-v1.0-ONNX@1939ad2a`,
`rhasspy/piper-voices@c10ece1a`. Large files reach the client through Hugging Face's signed CDN
redirect, which the egress gate allows only under the owner's decision of 2026-09-27 (exactly
the credential-parameter rule, only on a redirect issued by huggingface.co to its own CDN hosts,
only for callers that pass `downloads.SIGNED_REDIRECTS`). `vesper voice speaker` is now a third
caller, beside `hf.download` and `vesper voice setup`. It is the same exception with the same
scope: the owner typed the command, the files are pinned by hash, and one that differs is removed
and never loaded. The `privacy-egress` skill and `web.download`'s docstring name it. If the owner
would rather keep the exception to its first two callers, the voices can be placed by hand into
`tools/models/tts/...` (the pins say exactly which files), as the wake-word models were.

Live: `piper:en_GB-alan-medium` (63.2 MB) through the real `web.download` into a scratch folder in
20.4 s, verified in 0.1 s, loaded and spoke.

### 1.5 Dependencies

The new optional group `tts` (`pip install -e .[tts]`): `kokoro-onnx==0.6.1`,
`phonemizer==3.4.0`, `espeakng-loader==0.2.4`, `piper-tts==1.8.0`. These are for Kokoro and Piper
only. Supertonic and the Windows voices need nothing beyond the `voice` group. **Licences**:
phonemizer, espeak-ng and piper-tts are GPL-3.0. They are optional, imported only when the owner
chooses a Kokoro or Piper voice, and never distributed by vesper. If vesper is released (Phase 10),
that release decides whether these backends ship.

### 1.6 Tests

`tests/test_voices.py`, 44 tests: the catalogue, pins and choice; `speakable` and the parts; the
player against a fake stream; the speaker (order, pauses, stop from another thread, a failing
voice, nothing to say); the fallback; files, sizes and fetching through a fake `web.download`;
the Supertonic port against fake sessions; Kokoro refusing a foreign espeak; the Windows engine
against a fake PowerShell; and today's voice stopping and starting fresh. Conftest's
`never_a_real_voice` refuses the audio device, points the model folder at scratch and clears the
loaded engines in every test.
