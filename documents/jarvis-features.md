# The Jarvis features: record and handover

Branch `jarvis-features`, created 2026-10-16 from `conversation-memory` at `b33a274` (PR #43, not
yet merged). The owner's request, after the conversation-memory work: implement every feature in
the recommended list, in order, "very effectively and accurately", and for the first: "I want to
check voices first and I want to decide which one I want".

| # | Feature | State |
|---|---|---|
| 1 | A natural offline voice, chosen by the owner | built; the owner's choice pending (section 1) |
| 2 | Speak while it thinks | built (section 2) |
| 3 | A wake word that knows the owner's voice | built; the owner's enrolment pending (section 3) |
| 4 | Interrupting vesper mid-sentence | next |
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

---

## 2. Speak while it thinks (`core/conversation.SpokenStream`)

### 2.1 What it does

A model's answer reaches the voice a sentence at a time, while it is still being written:
`SpokenStream.feed` takes the cascade's streamed pieces (`on_text`), and each sentence goes to the
speech queue once the next has begun. `finish` says what is left. The task runner does not say the
whole answer again afterwards (`Task.streamed`), though a failure after a streamed start is still
reported. Wired into `vesper voice`, the tray's voice (`RequestRunner.submit(..., on_text=)`), and
the page's spoken replies (`App.run_heard(..., on_text=)`, only while the switch is on). On the
page the streamed sentences are spoken but not posted again as "vesper:" lines
(`SpeechQueue.say(..., show=False)` -> `PageSpeaker.speak`), since the answer already streams into
its turn.

What is said is what is shown. The cascade fails over before the first word only, so a spoken
sentence is never replaced by another model's answer. Not said aloud: a grounded answer's
"From your files:" source list, citation marks (`[2]`), list markers, and anything past 400
characters. Speech stops at a whole sentence and then says "The rest is on screen." A sentence is
not cut after an abbreviation or an initial, nor inside a code block.

### 2.2 Measured, honestly

- **The model side gains little for spoken answers.** Ten synthetic questions, live, through the
  voice entry point on a scratch home: the free-tier models sent each three-sentence answer
  (about 300 characters) almost at once. The first sentence was ready 0.02-0.1 s before the whole
  answer (p50 0.07 s). The wait is before the first word. On the owner's own store (130 spoken
  answers, numbers only) a Gemini spoken answer's total is p50 1.6 s, p90 3.4 s; most are the
  interpreter's own reply, with no second call. The scratch run today was slower (interpreter
  2.3-7.7 s, then Gemini's first word 2.7-9.9 s; Groq's 0.4-0.6 s): the free tier's speed varies.
- **The voice side is where it pays**, with a natural voice. For five typical three-sentence
  answers (plugged in), the first sound was ready 0.94 s after the text with Supertonic
  part by part, against 2.16 s if the whole answer was made first (2.3 times sooner). Kokoro:
  2.22 s against 5.56 s. Piper: 0.24 s against 0.64 s. Windows: 0.02 s against 0.04 s.
- Longer answers (when the person asks for detail) stream over seconds, and there the first
  sentence is spoken while the rest is written.

### 2.3 Open

The remaining wait for a spoken question is two model calls in a row on the free tier: the
interpreter's reading (stage 7), then the answer. Two ways to cut it, neither built, both routing
or model-order changes for the owner to weigh with a golden-set number:

1. Ask the faster free model first for spoken requests. Groq's first word came 5-15 times sooner
   than Gemini's in the scratch run. The owner's 23 picks (2026-09-27) found no significant
   quality difference.
2. Start the answer while the interpreter reads, and use it only when the reading says "answer".
   This costs one free-tier call when the reading picks something else.

### 2.4 Tests

`tests/test_spoken_stream.py` (13): when a sentence counts as ended, abbreviations, initials and
decimals, paragraphs and list items, code blocks, citations and the source list, the limit, the
queue's `show=False`, and the runner not repeating a streamed answer.
`tests/test_ui_spoken_stream.py` (2): the page's `speak` and `run_heard` handing each piece to the
page and the voice. `tests/test_cli_voice.py`: the whole `vesper voice` wiring, where a streamed
answer is said sentence by sentence, once.

---

## 3. A wake word that knows the owner's voice (`core/speaker_id.py`, `vesper voice enroll`)

### 3.1 What it does

`vesper voice enroll` asks the owner to say the wake word eight times through their own
microphone. A take counts only when Whisper, without vesper's vocabulary as its prompt, hears it
open with the wake word (the same check every wake gets). Each take is turned into a speaker
embedding and dropped. What is kept is a **voiceprint**: the mean of the takes, how closely they
agree with each other, and a threshold. **No audio is stored.** The voiceprint is encrypted with
the trace store's key whenever the trace store is, and stays in `data/voice/voiceprint.json`.
`vesper voice enroll --forget` removes it; `vesper voice owner off|on` stops or restarts the
check and keeps the voiceprint. `vesper voice check` reports it.

From then on, in `vesper voice`, the tray's voice and the page's wake mode, a phrase that opens
with the wake word must also be the owner's voice. The first two seconds of the phrase, already
in memory for Whisper's check, are embedded and compared with the voiceprint. Another voice's wake
is dropped like any phrase that was not for vesper, and `vesper voice` prints
"(a wake was ignored: not your voice, 0.12 under 0.35)". The request a wake begins carries the
check's numbers in its trace (`decision_detail.heard.owner`: the score, the threshold, accepted).
`vesper voice --single`, the first design, does not use it.

Enrolment also learns **vesper's own voice**: the voice it speaks with now (today's SAPI voice
through `voices.SapiEngine`, or the chosen one) saying what it says most. Feature 4 uses it so
vesper never takes its own voice for the owner's.

### 3.2 The model and how the threshold was chosen

- **WeSpeaker ResNet34-LM** (`Wespeaker/wespeaker-voxceleb-resnet34-LM@f0c48c29`, 26.5 MB ONNX,
  CC-BY-4.0): an r-vector trained on VoxCeleb2's 5,994 speakers, EER 0.72% on VoxCeleb1-O. It is
  fetched once by `vesper voice enroll` through `web.download`, the same Hugging Face allowance as
  the other voice models (live: 9.7 s), and checked against its pin before every load (0.8 s with
  the check). Its input, Kaldi's 80-bin log mel filterbank, is computed in numpy. That was
  checked against `kaldi-native-fbank` (in a throwaway environment, never installed into vesper)
  on 16 s of synthesized speech: within 0.0002 on 131,000 values. A fixture made the same way pins it in
  the tests.
- **Measured on synthetic voices**, as no owner audio exists here. 39 TTS voices (Windows',
  Supertonic, Kokoro, Piper) each said six wake phrases (median 1.3 s). Each voice enrolled on three phrases and was tested on its
  other three, against every phrase of every other voice:
  - clean: EER 1.9%;
  - a simulated room (reverberation and noise at 15 dB) on the test phrases only: EER 6.8%;
  - the room on both enrolment and test: at a threshold of 0.35 the owner was refused 2.6% of the
    time and other voices accepted 4.8%; at 0.45, 10.3% and 0.97%.
  TTS voices vary less than a person does, so these are an upper bound.
- **The threshold leans towards the owner**, because a refused owner must say it again, while
  another voice let through still had to say "vesper" first. Rules that put the threshold midway
  between the owner's own takes and the nearest Windows voice refused the owner 5-12% of the time
  in the room. A fixed 0.30 refused none and let 9% of other voices through. So the threshold is
  the lower of (the owner's lowest take less 0.15) and (the middle between that take and the
  nearest Windows voice), kept within 0.20-0.45 (`wake_threshold`). Enrolment says when the
  owner's takes varied enough to make the check loose.
- **Live through vesper's own code** (scratch model folder; Kokoro's `bm_george` standing in for
  the owner, four takes; Windows' eight voices as impostors): the owner's held-out phrases
  scored 0.85 and 0.71, accepted; 4 of 228 other-voice phrases were accepted; one check took
  ~75 ms. Today's SAPI voice as an interruption scored 0.05 against the owner and 0.71-0.87
  against itself: refused every time.

### 3.3 Not built

- **A wake model trained on the owner's voice.** openWakeWord's own "custom verifier" trains a
  logistic regression on its embeddings and saves it as a pickle, which vesper never loads, and
  its embeddings are made for words, not for who says them. A speaker model answers "whose
  voice" directly. The wake-word threshold stays `vesper voice tune`'s.
- **Verification on every frame.** The check runs only after the wake model or spotting and
  Whisper have both heard the wake word: about 75 ms, rarely.

### 3.4 Tests

`tests/test_speaker_id.py` (21): the filterbank against the fixture; the embedding's
normalisation; the voiceprint, its threshold and leave-one-out; the encrypted round trip (a wrong
key refused); the wake and interruption checks; the model's pin and a wrong download removed; and
the listener dropping a wake in another voice and carrying the check into the request's trace.
`tests/test_cli_enroll.py` (5): a take counts only when it is the wake word, enrolment end to end
with every device faked (only numbers stored), `--forget`, and `owner on|off`. Conftest's
`never_a_real_voice` also points the voiceprint, the speaker model's folder and the store's key at
scratch.
