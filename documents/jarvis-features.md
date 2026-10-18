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
| 4 | Interrupting vesper mid-sentence | built, off until the owner switches it on (section 4) |
| 5 | A spoken morning briefing | built, off until the owner switches it on (section 5) |
| 6 | Google Calendar alerts | built, off until the owner switches it on (section 6) |
| 7 | Browser actions, always confirmed | built (section 7) |

**What is the owner's to do, in order** (nothing below happens until they do it):

1. Choose a voice on the audition page, then `vesper voice speaker NAME` (section 1).
2. `vesper voice enroll`: eight takes of the wake word (section 3); `vesper voice owner on|off`.
3. Try interrupting in their own room, then `vesper voice interrupt on` (section 4).
4. If wanted: `vesper briefing morning 08:00` (section 5) and `vesper google alerts on`
   (section 6). Both read their Google account while on; `vesper google auth` renews the
   sign-in every 7 days while the client is in Testing.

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

---

## 4. Interrupting vesper mid-sentence (`core/conversation.BargeIn`, `core/echo.py`)

### 4.1 What it does, and when

While vesper speaks, the owner can stop it: by talking over it for about a second, or by
saying "vesper". It stops at once, mid-sentence (`SpeechQueue.stop_now`), drops the rest of what
it had to say, drops what the microphone recorded while it was still speaking (that sound holds
vesper's own voice as much as the owner's, and must never become a request), and listens:
"vesper" [it stops] "what about tomorrow?".

It is **off until the owner runs `vesper voice interrupt on`**, which refuses without a
voiceprint (feature 3). The record of 2026-10-03 declined this until it could be measured: it
means listening to vesper's own voice through the microphone. With it on, `vesper voice` and the
tray's voice need three things, and say which is missing: the voiceprint, a voiceprint that knows
the voice vesper speaks with (learnt then if not, and by `vesper voice speaker NAME` whenever a
voice is chosen), and the echo canceller (the optional group `interrupt`).
`vesper voice --single` and the page's voice do not use it.

### 4.2 How it was built, by measurement

`vesper voice bench --interrupt` (`eval/barge_bench.py`) runs the real wake-word models, the
pinned Whisper and the speaker model on a simulated microphone. vesper's own voice reads typical
answers through a small room (0.35 s of reverberation, 50 ms of delay, noise). A voice from
another family stands in for the owner: it enrols, then says the wake word 2.5 s into an answer,
6 dB louder than vesper at the microphone, as loud, and 6 dB quieter. Four pairings: vesper as
today's SAPI voice, Supertonic M1 and Kokoro af_heart; the stand-ins Kokoro am_michael and bf_emma,
Supertonic F3, Piper Alan.

1. **The wake word alone, no echo cancellation.** vesper never interrupted itself (0 times on
   about 3 minutes of its own voice), but the owner's "vesper" over it was heard **1 of 48**
   times. The wake model does not fire on a word spoken over other speech.
2. **Plus the owner's voice as a trigger** (the voiceprint against vesper's own, every 0.5 s).
   Still 3 of 48. The two voices overlap at the microphone, and Whisper and the speaker check
   both mostly hear vesper.
3. **Plus echo cancellation** (`core/echo.py`). vesper knows exactly what it plays, so the
   microphone can have it subtracted. That is WebRTC's AEC3, through LiveKit's
   `AudioProcessingModule` (Apache-2.0; 1.1.20, released 2026-09-23 and chosen over the build
   published that day). Checked: no socket of either kind while it runs, and 9 ms of processor
   time per second of sound. On a simulated echo it removed 52.6 dB of vesper's voice and kept
   the owner's within 0.5 dB; in the bench's room, 22 dB. The wake model now fired on the
   owner's word. But Whisper, unprompted, heard the cancelled "hey vesper" as "give us a good
   one": while both talk, the canceller's suppression distorts the owner's voice. Alone through
   the canceller it was heard right.
4. **What separates on the cancelled sound** (four pairings, 229 windows of vesper alone, 96 with
   the owner). vesper's leftover voice is at most -30 dB (p99 -38 dB) and leans to the owner by
   at most +0.17 (p99 +0.15). A window at least -40 dB loud that leans by 0.1 or more: vesper
   alone 0 of 229; the owner 6 dB over vesper 26 of 32, as loud 25 of 32, 6 dB under 14 of 32.
   Whisper with vesper's vocabulary heard the wake word 14, 10 and 5 of 16.

So `BargeIn` stops vesper on either of:
- **the owner talking over it**: a 1.6 s window, checked every 0.48 s, at least -40 dB and
  leaning 0.1 or more to the owner, twice running (about a second, so a cough or a "hmm" does
  not);
- **the wake word**: the wake model fires; the 1.5 s before and 0.4 s after are heard by Whisper
  with the vocabulary (the unprompted check fails on the cancelled sound); then the two-way check
  must find the voice closer to the owner than to vesper (`OwnerCheck.interruption`), which
  vesper's own voice never passed (0 of 8,892).

**The result** (the same bench, all four pairings):

| The owner at the microphone | Stopped vesper |
|---|---|
| 6 dB louder than vesper | 14 of 16 |
| as loud | 10 of 16 |
| 6 dB quieter | 6 of 16 |

vesper interrupted itself 0 times. It stopped within 1.1 s of the end of the wake word, often
before the owner had finished. All of this is synthetic: a laptop's speaker colours and distorts
vesper's voice in ways a simulated room does not, and the canceller then leaves more of it behind.
**Before relying on it, the owner should try it in their own room**, with their speakers at their
usual volume.

### 4.3 How it fits

- **The player keeps a 16 kHz copy** of what it plays (`Player(tap=)`), made when a sentence is
  fed, never on the sound card's thread, and hands each piece to `echo.REFERENCE` as the card
  takes it. The microphone's own callback pairs each 10 ms it captures with the oldest piece
  (`EchoCanceller.process`). Both run on PortAudio's threads, so the pairing stays in step.
  Only while vesper has played something in the last second is the sound processed; otherwise it
  passes untouched, so listening for the wake word is exactly as before.
- **Today's voice plays through vesper's player when interrupting is on.** SAPI's `Speak()`
  plays from its own process, where nothing can be subtracted, so SAPI renders into memory
  instead (`SapiEngine`). The same voice and rate, played by vesper.
- **Stopping is immediate.** `VoiceSpeaker.say` returns at once when stopped and no longer waits
  for a sentence still being made. Each line has its own stop token, so a stopped line's sentence
  never resumes when the next line starts. Today's SAPI process is ended (`Speaker.stop`).
- **What is kept**: nothing. The canceller's pieces live in memory until paired; the listener's
  window is 1.9 s, in memory.

### 4.4 Open

- **The owner's live test.** The synthetic room is linear; a real speaker is not. The live
  measurement is the owner's: switch it on, let vesper read a long answer, talk over it, and say
  "vesper" over it at a few volumes.
- **Hearing the rest of a sentence said over vesper.** After an interruption the owner starts
  their request again ("vesper" ... "what about tomorrow"). The words said over vesper are
  distorted by the canceller, so they are not taken as the request.
- **The page.** Its microphone arrives over HTTP with its own timing; echo cancellation there
  would need the browser's own (`echoCancellation`, deliberately off today) or the same pairing
  done with timestamps.

### 4.5 Tests

`tests/test_barge_in.py` (23): the wake word found anywhere in what was heard; the listener's two
triggers and two checks (stopping for the owner, never for vesper's voice, not for a cough, a
quiet window or a lean to vesper); the microphone stream and the conversation on an
interruption; `stop_now`; the echo reference and the canceller against a fake processing module;
the player's 16 kHz tap; today's voice through the player; a voice taught to the voiceprint; the
switch and what `vesper voice` needs before it listens for interruptions; and a stopped line never
resuming.

---

## 5. A spoken morning briefing (`core/morning.py`, `core/alarms.MorningAlarm`)

### 5.1 What it says

"Good morning. It's Friday the 16th of October. You have four events today: the design review
at 10 am, lunch with the team at 1:30 pm, a private event at 4 pm, and Hackathon all day. Two
reminders are due today: call the bank at 5 pm and a personal one. One earlier reminder is
overdue. You have five unread emails."

- **The calendar**: today's events on the owner's primary Google Calendar, in order, recurring
  ones expanded by Google (`singleEvents`), the first five named and the rest counted; events
  the owner declined, and cancelled ones, left out; an all-day event is "all day".
- **The reminders** (`memory/reminders.py`): the open ones due today, in time order, and how
  many earlier ones are still open.
- **The mail**: how many emails in the inbox are unread. One read of the inbox label
  (`messagesUnread`): a count, never a sender or a subject, and nothing is marked read.
- **vesper itself**, only when it needs the owner: jobs that failed since the last briefing,
  and model spend at 70% of the month's budget or more. The full counts stay `vesper
  briefing`'s.
- Without Google signed in, offline, or with Google refusing, it says so in one sentence
  ("I couldn't check your calendar or mail: Google isn't signed in (vesper google auth).")
  and gives the rest.

**What is never said**: an event's title the egress gate rates above NORMAL (a health, money,
legal or family matter bound to the owner, an email address, an identifier) is "a private
event", as a personal reminder is "a personal one" (`core/alarms.py`'s rule): a briefing is
heard by whoever is in the room. The notification holds counts and the first event's time only
("Today: four events, the first at 10 am; two reminders due; five unread emails."), because it
can show on the lock screen. **Nothing goes to any model**: the sentences are rules over what
was read, and the only calls are to the owner's own Google account (`google.Session`, at its
HIGH ceiling, with scopes the sign-in already holds), read-only.

### 5.2 When

- **When asked**: "brief me", "give me a briefing", "catch me up", "what did I miss", "any
  updates" in a conversation (`vesper voice`, the tray's voice, the page's voice). Until today
  these spoke `vesper briefing`'s counts ("Since Thu 14:00: 12 request(s), 10 did work"); they
  now give the day, which is what a briefing is for, with vesper's own news inside it. The typed
  `briefing.give` capability and `vesper briefing` are unchanged (counts, no Google read).
- **Each morning, once, only if the owner switches it on**: `vesper briefing morning 08:00`
  (a 24-hour time; `on`, `off`, and with no value it says how it stands). While `vesper ui`,
  `vesper tray` or `vesper voice` is open, `MorningAlarm` looks every 30 s and gives it at that
  time: a notification, the voice (the conversation's own, so the microphone is muted while it
  speaks; on the page `PageVoice.announce`, as reminders are) and a notice on the page that
  stays until dismissed. Nothing is registered with Windows (the owner's rule for anything at
  sign-in); a front door opened up to 4 hours after the time still gives it, later than that
  waits for tomorrow. Two front doors open together give it once: each day is claimed by
  creating one file (`data/briefing/morning-YYYY-MM-DD.given`, exclusive create), and switching
  it on after today's time claims today, so the first one is tomorrow's, never one at once.
- **At the terminal**: `vesper briefing morning now` prints it once.

Every briefing of the day writes one content-free row (`executed =
maintenance.morning_briefing`; entry point `schedule`, the conversation's, or `cli`):
`params_json` holds counts only (events, private ones, reminders due and overdue, unread, whether
Google was read, how it was given, which channel failed). `maintenance.` rows are already left
out of metrics, the held-out sample and the conversation memory. Saying it is also marked as a
briefing given (`data/briefing/last.json`), so vesper's own news covers what came after it.

### 5.3 Measured (on battery)

| What | p50 | p95 / slowest |
|---|---|---|
| Composing the sentences and the notification (8 events, 2 reminders) | 0.08 ms | 0.11 ms |
| Reading the day with a fake Google (12 titles through the egress gate) | 2.1 ms | 3.8 ms |
| One look of the alarm, switched off or before its time (every 30 s) | 0.4 ms | 0.6 ms |
| Live, the owner's account: a fresh access token | 1,275 ms | 2,368 ms |
| Live: today's events | 441 ms | 490 ms |
| Live: the unread count | 518 ms | 1,086 ms |
| Live: the whole briefing (token, both reads, reminders, vesper's news) | 3,129 ms | 5,822 ms |

Live runs were read-only on the owner's account (5 and 3 runs, 2 s apart); only timings and
whether the read worked were printed, never a title or a count. The token is made fresh each
briefing (once a day), which is most of the wait; reading the calendar and the mail at the same
time would save about half a second and was not built.

### 5.4 Open

- **The owner's switch.** It is off. `vesper briefing morning 08:00` (or any time) turns it on.
- **The sign-in lasts 7 days** while the owner's Google client is in Testing; a briefing after
  it ends says so ("run vesper google auth") and still gives the reminders.
- **Weather and news** were not built: each would be a new outward call to a new service and a
  new decision of the owner's.

### 5.5 Tests

`tests/test_morning.py` (43): the sentences (dates, times, plurals, five named and the rest
counted, a quiet day, Google not read), the notification's counts only, the calendar query and
what is left out or hidden (a declined, a cancelled, a personal and an addressed event), the
inbox label read, the reminders due today and overdue, never raising when Google or the store
fails, a test never reaching the owner's Google by default, vesper's own news, the alarm (off by
default, once at its time, the window, two front doors, a failing briefing), the settings, the
front doors' channels and rows (counts only), "brief me" traced through the tray's and the
page's writer, and `vesper briefing morning` (status, switches, a bad time, first one tomorrow,
`now`). `tests/test_conversation.py`: "brief me" says the front door's briefing, or reads the
day itself. `tests/test_cli_voice.py`: the alarm starts beside the reminders and one that cannot
start never stops voice. Conftest keeps the switch, each day's claim and `last.json` scratch,
and refuses the owner's Google, reminders and trace store to the briefing.

---

## 6. Google Calendar alerts (`core/alarms.CalendarAlarm`, `vesper google alerts`)

### 6.1 What it says, and when

"Standup starts in 10 minutes." Each timed event on the owner's primary Google Calendar is said
a few minutes before it starts (10 unless the owner says otherwise), once, while `vesper ui`,
`vesper tray` or `vesper voice` is open: a notification ("Standup starts in 10 minutes (10:30
am)."), the voice (the conversation's own, or the page's, which mutes its microphone while it
speaks, as for reminders) and a notice on the page that stays until dismissed.

- **A private event is never named**: a title the egress gate rates above NORMAL (a health,
  money, legal or family matter bound to the owner, an email address, an identifier) is "A
  private event starts in 10 minutes." in the voice, the notification and the page, as a
  personal reminder is "a reminder is due".
- **Not announced**: all-day events, cancelled ones, ones the owner declined, working locations
  and out-of-office blocks (nothing to go to).
- **Found late, said with the minutes left**: an event added a few minutes before its time, or
  vesper opened just before it, is said with what is left ("starts in 4 minutes", "is starting
  now"); one that began more than 2 minutes ago is not said at all.
- **Once**: each occurrence is claimed by one file (`data/google/alerted/<hash>.given`, its
  id and start hashed, exclusive create), so two front doors open together say it once, a
  recurring meeting is said each time, and a moved event is said again at its new time. Marks
  older than two days are removed.

It is **off until the owner switches it on**: `vesper google alerts on`, `--before MIN` (1 to
120; setting it switches alerts on), `--voice off` (notifications only), `off`; with no value
it says how they stand and whether Google is signed in. A running front door reads the switch
at every look (15 s), so nothing needs restarting.

### 6.2 What it reads, and how often

While switched on, vesper asks Google for the next three hours of events every 5 minutes
(`calendar_between`, the morning briefing's reader, now shared), and holds them against the
clock every 15 seconds; while switched off it reads nothing and keeps no session. Offline, it
asks nothing and still says what it read before. Google unreachable: what was read is kept and
it asks again at the next 5 minutes. **Google's sign-in ended** (the owner's client is in
Testing, 7 days): one notification ("Calendar alerts paused: ... run vesper google auth"),
never spoken, one row, then it tries again every 30 minutes and starts again by itself after
`vesper google auth`. Nothing goes to any model; the only calls are to the owner's own Google
account, read-only, with the scope the sign-in already holds. While on, that is about 288 reads
a day per open front door, far inside the Calendar API's free quota.

Every alert writes one content-free row (`executed = maintenance.calendar_alert`, entry point
`schedule`): how many minutes before, whether private, which channel failed; never a title, a
time or an event's id. A pause writes one failed row (`params_json.paused`).

The three front doors now start every alarm through one call (`alarms.start_alarms`: the
reminders, the morning briefing and calendar alerts), and each that cannot start is said in one
line while the front door runs on (`vesper voice` had died from one such failure on
2026-10-16).

### 6.3 Measured

| What | p50 | p95 / slowest |
|---|---|---|
| One look while switched off (every 15 s) | 0.08 ms | 0.11 ms |
| One look while on, 20 events in hand, none due | 0.08 ms | 0.12 ms |
| One alert said (claim, notification, page, a fake voice) | 1.1 ms | |
| Live: the first read (a new access token and three hours of events) | 928 ms | 1,586 ms |
| Live: the read every 5 minutes (token in hand) | 387 ms | 404 ms |

Plugged in. Live runs were read-only on the owner's account (3 runs, 2 s apart); only timings
were printed, never a title or a count. The voice's own time is the chosen voice's (section 1).

### 6.4 Open

- **The owner's switch.** Off. `vesper google alerts on` turns it on.
- **The page's Google view** does not show the switch yet: it is a typed command, as
  `vesper reminders alerts` is.
- **An event created less than 5 minutes before its alert** is found at the next read and said
  late ("starts in 7 minutes"); a shorter read interval would cost reads for little.

### 6.5 Tests

`tests/test_calendar_alerts.py` (23): what is read (kinds, a key per occurrence, a moved
event), the sentences, off by default with nothing read, said once on every channel, Google
read every 5 minutes not every look, found late and never long after, a private title never
said or shown, all-day / out-of-office / unkeyed events not announced, two front doors, the
owner's lead and voice switch, a failing channel, signed out said once quietly and retried, an
unreachable Google keeping what was read, offline asking nothing, switching off forgetting the
session, the real reader through the owner's session (a fake), a test never reaching the
owner's Google, the settings, the row holding no title, time or id, `vesper google alerts`, and
`start_alarms` with one alarm that cannot start. `tests/test_morning.py`: the tray and the page
start every alarm through `start_alarms`. Conftest keeps the switch and the claims scratch.

---

## 7. Browser actions, always confirmed (`browser.open_url`, `browser.search`, `browser.read_page`)

### 7.1 What each does

| Capability | Class | What it does | Asks |
|---|---|---|---|
| `browser.open_url` | ACTION, APP_STATE | opens an address the person wrote ("go to wikipedia.org", "open https://... in firefox") in their default browser, or the one named | every time (CONFIRM); the gate shows the address and that vesper cannot close the window |
| `browser.search` | ACTION, APP_STATE | opens a search in the browser: Google's results unless the words say Bing, DuckDuckGo or YouTube ("search youtube for lofi beats", "look up X in chrome") | every time; the gate shows the words and where they go |
| `browser.read_page` | TOOL, FILESYSTEM_READ | reads the page open in the browser ("read me this webpage", "what does the tab I have open say"): its title, address and text | no (it changes nothing); spoken, the page's opening is said |

**Tier 1 for opening**: the shell's own open of an `http(s)` address (the default browser), or
the named browser's program from Windows' App Paths with the address as its only argument (an
argument list, never a shell string). A browser the owner told vesper to forget is refused, as
`app.open` refuses it. **Tier 3 for reading**: the browser's own accessibility tree, the page's
document through UI Automation's TextPattern and the address bar's value; never a screenshot,
never the network (a page behind a sign-in reads like any other, and nothing is fetched again).
Found while building it: a Chrome window holds six documents (one per tab or frame) and only the
page in front has its text, so the documents are collected without walking into them and the one
named in the window's title is read first.

**Words, by rules only** (`core/browserwords.py`, no model, ~0.01 ms):

- an address only as written: `https://...`, `www....`, or a plain domain with a known ending
  after a verb that opens it ("open youtube.com"); never "open youtube" (an installed app's, or
  nothing), never a file name whose ending is also a domain's (`.md`, `.py`), never
  `javascript:`, `file:` or an address carrying a user name or password;
- a search only when the words say the browser ("in my browser", "in chrome", "open a google
  search for") or YouTube; "search the web for X" stays `web.search`'s, whose results come back
  as a list (`web.search` 1.1.0 now leaves the browser's and YouTube's to it); never the owner's
  own things (files, mail, calendar, what they asked) and never a Google product named first
  ("google drive keeps logging me out in chrome");
- the page only when the words ask for the page open in the browser; "read page 3" is a
  document's and "read https://..." is `web.fetch_clean`'s.

**What leaves**: the address (or the search words, to the engine's site), through the owner's
own browser, shown as `sends` before anything opens. An address carrying a credential is refused
(the egress gate's address check at the HIGH ceiling: it is the owner's own browser, never a key
or a password); search words pass the gate at NORMAL, as `web.search`'s do: personal words are
never sent to a search engine by vesper. The page's text goes to no model; CRITICAL values are
masked before it is shown or kept (as `gmail.read` does), capped at 20,000 characters and said to
be cut when it is.

### 7.2 Never auto-post

Acting inside a page is the screen route's (`core/screen.py` -> `ui.act`, and `ui.click` for a
named control), which already asked before every step. Now a step that may **publish, send or
pay** cannot be taken back, so the gate treats it as irreversible: a press on a control named
Post, Send, Publish, Tweet, Reply, Comment, Share, Submit, Upload, Buy, Pay, Checkout, Donate,
Subscribe, Place order or Confirm order/purchase/payment, and Enter after typing in a browser or a
chat application (Teams, Slack, Discord, WhatsApp, Telegram, Signal, Outlook, Thunderbird,
Skype, Zoom), where Enter sends what was typed. The plan marks the step (`UiChange.irreversible`)
and `confirm.decide` (additively, like a calendar change that tells other people) raises the
level to IRREVERSIBLE and always asks: `--yes` cannot cover it, a trigger cannot pre-approve it,
and a spoken yes does not confirm it (`not_by_voice`, the Bluesky rule). Typing then Enter in
Excel or Word asks exactly as before; an ordinary press ("Back", "Insert") too.

### 7.3 Routing, measured (golden set v42)

Eleven fresh dispatch entries (`brw-01..11`) and five boundaries (`neg-221..225`: a web search
stays `web.search`'s, a how-to about a browser and a Google product named before the browser go
to a model, an address to read stays `web.fetch_clean`'s and a PDF's address to save
`paper.download`'s); none a spec's example.

| | v41 (before, same code) | v42 |
|---|---|---|
| entries | 438 | 454 |
| routing accuracy | 91.8% | 92.1% |
| recall@1 | 92.9% | 93.2% |
| false dispatch | 0.0% | 0.0% |
| route accuracy | 90.4% | 90.7% |
| wrong decisions | 0 | 0 |
| model answered wrongly | 1 | 1 |

The first v42 run found one wrong decision: "search youtube for how to fold a fitted sheet" went
to a model, because `browser.search` declared `mood: instruction` and the mood reader read "how
to" as a question. Its words reader already needs a search verb and the browser or YouTube said,
so the mood gate was removed (as `web.search` has none). The owner's last 30 days replayed
(content-free counts): 0 of 475 decisions change against the branch before this feature.

### 7.4 Measured

| What | p50 | p95 |
|---|---|---|
| `browser.open_url`: plan, apply and both checks through the executor, the launch stubbed | 0.14 ms | 0.24 ms |
| `browser.search`: the same (the egress gate on the words is most of it) | 0.32 ms | 0.36 ms |
| The three word readers on one request | 0.01 ms | 0.01 ms |
| `browser.read_page` live, a Chrome window already open, 10 reads in one process | 136 ms | 225 ms |
| The same, a first read in a fresh process (5 runs) | 0.8-1.1 s | |

Plugged in. The live reads printed only timings and whether text and an address were found, never
the page. The browser's own start is not vesper's cost. `vesper health --dry-run`: both actions'
plan-only smoke tests pass; the page reader's is skipped with its reason.

### 7.5 Open

- **"Summarize the page in my browser"** is built (2026-10-18, section 7.7): the owner chose the
  model on this machine only (decision 6(b)), so the page's text never goes to a hosted model.
- **A click by voice on a publishing control is declined** ("not by voice"), by design; the owner
  confirms those at the keyboard or the page.
- **The page in front only**: another tab is read by bringing it to the front first.

### 7.6 Tests

`tests/test_browser.py` (70): the word readers (addresses, searches with their engines, the
browser named, the page asked for, and what is never one), opening (the default browser, a named
one from Windows' records, one not installed or forgotten, never `javascript:`, `file:`, a
credential or a password, checked again when it opens), searching (the engines' own results
pages, personal words never sent, what leaves shown), reading (the page in front, the frontmost
browser, the one named, none open, a long page cut, secrets masked, an empty page), never
auto-post (nine publishing presses never pre-approved and never by voice, Enter after typing in a
browser or a chat app, an ordinary press and Enter in Excel as before), the two new checks, and
what a conversation says for a page read.

### 7.7 Summarising the page, on this machine only (`browser.summarize`, 2026-10-18)

**The owner's decision 6(b)**: the page's text is summarised by the model on this machine and
goes to no hosted model, whatever it holds. Built on branch `page-summary`.

**What**: `browser.summarize`, a COMPOSITE of `browser.read_page` and `model.summarize_page` (a
step-only MODEL whose handler is `local_only`: the executor offers it the local rung alone, and
without the local model nothing is summarised, never a hosted rung instead). "Summarize the page
in my browser", "tl;dr this tab", "what's this article about", "give me the key points of the
webpage I'm on". AUTO and FILESYSTEM_READ: it changes nothing. The summary is shown, and said in
a voice conversation.

**The words, by rules** (`core/browserwords.page_summary`, a words-only needs source): a summary
verb (summarize, sum up, recap, tl;dr, "give me the gist / key points / a quick summary of",
"what are the takeaways from"), then the page, tab, site or article, as the whole request; "what
is this article about" too. A plain "the page" needs where it is ("in my browser", "I have open"),
as `browser.read_page` does: "summarize page 3 of my report" and "what is this page about" are a
model's. An address, a file, mail and newsletters are never it (anti-triggers as well), and words
pasted after the request make it pasted text, a model's. "Summarize this blog post for me" stays
a model's (`neg-278`, unchanged).

**The model's room**: Qwen3.5-2B reads 4,096 tokens in all, the answer's 400 and the instructions
included. The page is cut by `tokens_at_most`, an estimate fitted against the model's own
tokenizer (llama-server's `/tokenize` on the pinned GGUF) over 69 kinds of text: the slice's
pages, tables, CSV, logs, code, JSON, keys and hashes, rare names and drug names, and 30 scripts.
On none of them is it below the real count (lowest ratio 1.00: tables, CSV and hashes, which it
counts exactly); English prose is overcounted 1.30 times on average. A character from a script
not measured counts its UTF-8 bytes, the most a character can cost (Amharic measured 1.3 tokens
a character, rare CJK 3.6). A tenth of the room is kept free for text unlike any measured; the
chat template's own tokens measured 17. The largest prompt over the slice and the 69 samples was
3,291 tokens, 3,691 with the answer's room. About 11,000 characters of English prose are read; a
longer page is summarised from its start, and the summary says so ("This covers the first 60% of
the page: the model on this machine reads only so much at once"). The first draft's cut at 9,000
characters would have overflowed: 9,000 characters of dense figures are 5,811 tokens.

**The answer, read by rule** (`read_summary`): SUMMARY and POINTS, at most three sentences and
five points. Every line is kept only when grounded in the page: each number is on the page (a
number written as a word counts), each share is stated there as a share, and each capitalised word
is on the page or in its title, ordinary openers aside. What is not is dropped and counted; with
nothing left the answer is asked for again once. The share rule came from reading the slice's
summaries by hand: "takings fell by a third" came back as "a 30% drop", and 30 was on the page
("every 30 minutes"). The check `page_summary_holds` re-derives the part read and re-checks every
line. The summary is written in the page's own language; a script without capitals has its
numbers checked only.

**Found on the way**: `browser.read_page` had failed on every real dispatch since it was built.
Its words-only `asked` input was passed to a handler that did not take it, and its tests had
called the function directly. It is fixed (1.0.1), and `tests/test_handler_signatures.py` now
checks every TOOL's and ACTION's handler against its spec's inputs: 103 handlers, and it was the
only one.

**Measured** (`vesper eval --page-summaries`, on battery; slice `golden/page_summaries.yaml` v2:
nine synthetic pages written before the model read any of them, v2 adding one page longer than
the model's room after v1's first run, three readings each):

| | |
|---|---|
| summarised | 27 of 27 |
| facts covered | 75 of 81 (earlier runs on the same slice: 74 and 72; the model varies) |
| made up (a `never` word, or a share the page does not state, counted apart from the handler's rules) | 0 |
| lines dropped by the grounding rules | 8 |
| "only part was read" said, on the long page | 3 of 3 |
| time | p50 4.9 s, p95 12.0 s (a page read whole 3-6 s, one cut to the room 9-12 s); the first call, starting the local model, 21 s |

**Routing** (golden set v54): seven dispatch entries (`pgs-01..07`) and four boundaries
(`neg-297..300`: a page of a report, a how-to, reading a tab aloud, a bare "this page"), none a
spec's example. 649 entries, routing 94.5%, recall@1 95.2%, false dispatch 0.0%, 0 wrong. The
owner's last 30 days replayed (content-free counts): 0 of 547 decisions change.

**Open**: the page in front only; a long page is summarised from its start in one call (reading
it in parts would multiply the 5-12 s); nothing is kept but the trace's own row.

**Tests**: `tests/test_page_summary.py` (43): the words and what is never the page, the estimate
(a word, digits, an odd run, unmeasured scripts at their bytes, the cut between words, a script
without spaces, the head without the address's query, the tenth kept free), the answer's shapes,
made-up names, numbers and shares dropped, number words, nothing grounded, the caps, the prompt,
the coverage note, the check, and the composite end to end: only 127.0.0.1 contacted, a card
number masked before the local model reads it, nothing sent anywhere without the local model, and
a ladder without a local rung refused. `tests/test_handler_signatures.py` (103).
