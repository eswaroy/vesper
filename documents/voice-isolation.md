# Your voice out of a room of voices (top-tier E3): measured, not admitted

*2026-12-05, branch `tt-e3-isolate`. The plan's item E3. The owner approved the download on
2026-12-05 ("everything is approved").*

## The question

When another person talks while the owner speaks, Whisper writes both voices. A target-speaker
extractor keeps one voice and drops the rest before the words are transcribed. vesper already
holds the owner's voiceprint, so a sample of their voice is available to condition one.

**The plan's gate:** competing speech heard right goes from 2 of 20 to 15 of 20, with 0 wrong
yes.

## The download (approved 2026-12-05)

| File | Size | SHA-256 (or git blob) |
|---|---|---|
| `arbazsiddiqui/voxlock` @ `2413b292bc2c337bfc19a9802aaf3e011e68e9c4`, `onnx/v2/enroll.onnx` | 21,023,799 | `81f305c9b7a32f13d1401f53bb4c6301826a607c9e807e60912f36ef1b9fae29` |
| same commit, `onnx/v2/chunk_int8.onnx` | 56,560,589 | `c50ffdc8d723fd4f91cb08889f3d0143491f95967b705f35c444a0b4afe88172` |
| same commit, `LICENSE` (Apache-2.0) | 11,358 | blob `d645695673349e3947e8e5ae42332d0ac3164cd7` |

- **The model.** VoxLock: a 27M-parameter causal band-split RNN. It is fine-tuned from the
  REAL-TSE baseline on WeSep and WeSpeaker. The chunk network is int8.
- **Where it lives.** It is fetched by `vesper voice setup` through `web.download`, using the
  Hugging Face CDN allowance. The files sit in `tools/models/isolate/voxlock/<commit>/`.
- **Fetch time.** 5.7 s.
- **Its package is not installed.** It fetches through Hugging Face's own client, which vesper
  never uses. Its processing around the network is ported instead (Apache-2.0). Its code was
  never run here.

## What was built

- **`core/isolate.py`.**
  - `FILES` pins the three files above, apart from `speech.PINNED`, because listening never
    requires them.
  - `problems()` and `setup()` check and fetch the pinned files.
  - `Isolator.voice(sample)` builds the network's tensors from the loudest 3 s of a sample.
  - `Isolator.apply(audio, voice)` keeps only that voice in `audio`. Its processing:
    - reflection padding of 256 at both ends;
    - frames of 512 at a hop of 128, given 400 at a time with the LSTM state carried over;
    - overlap-add under the squared Hann window;
    - the network's -2x gain undone.

    A test holds the overlap-add to the input exactly.
- **The sample never touches the disk.** The enrolment output begins with the sample's
  spectrogram, from which the voice can be heard again.
  - `OwnerSample` holds phrases the owner check accepted, in memory only, at most 30 s.
  - It makes the tensors once 3 s are held.
  - `clear()` forgets both. A test refuses every write.
- **`IsolatingTranscriber`.**
  - It hears audio through the isolator once a sample exists, and as it came until then or for
    sounds under 0.3 s.
  - It counts `isolated` and `last_ms` (numbers only).
  - `heard_owner()` and `forget()` are the hooks a conversation would call.
- **The switch, not exposed.** `set_on` refuses without the voiceprint and without the owner
  check. `for_front_door` returns a wrapper only when the switch is on, an owner exists and the
  files check.
  - No command calls `set_on` and no front door calls `for_front_door`: E3 is not admitted (below).
- **The bench.**
  - `vesper voice bench --isolate [--under DB]` runs `language_bench.isolation_bench` over the
    English and technical phrases of the W12 catalogue.
  - Each phrase is spoken by each of SAPI's three voices in three rooms:
    - `quiet`;
    - `voice`: the first voice's chatter behind every speaker (W12's room);
    - `voices`: a different voice behind each speaker.
  - Each mixture is heard as it came and through the isolator. The isolator uses a sample of the
    same speaker saying something else.
  - The bench reports right, wrong, missed and wrong yes per section, room and way, plus the
    isolation time per second of audio.

## Found on the way: every voice bench spoke in one voice

`voice_bench.synthesize` ran PowerShell with a stripped environment holding SYSTEMROOT but not
WINDIR. Without WINDIR, `SelectVoice` cannot find Windows' David and Hazel voices. Its exception
was ignored, so the default voice, Zira, read every clip, whatever voice was asked for.

- **The fix.** The script now stops on any error (`$ErrorActionPreference = 'Stop'`), and the
  environment is `voices._windows_env()` (WINDIR included).
- **The test.** `test_the_bench_speaks_in_the_voice_it_names` pins both. The three voices now
  give three different recordings.

**What it means for earlier numbers.** These results were one voice, Zira, counted as two or
three:

- the spoken-routing bench (`vesper voice bench`, Phase 4: 77.6%; the 11.5% word error rate E4
  measures against);
- the pause bench (`--pauses`, including E2's rows, which say "David");
- the wake bench (`--wake`: 84/84 and 1/120);
- the English rows of W12's language bench, **including its competing-speech room**.

That room mixed the first voice behind each speaker, and every voice was Zira. So it measured a
speaker under their own voice. **The plan's "2 of 20" baseline came from that.**

`barge_bench` (interrupting) and `capture_bench` (S12) synthesize through `voices.WindowsEngine`,
which already passed WINDIR. Their numbers stand.

The spoken-routing bench was run again with three voices: see "The routing bench again" below.

## Measured (AC, 2026-12-05; SAPI David, Zira and Hazel; synthetic)

English: 10 phrases × 3 voices = 30 a row. Technical: 14 × 3 = 42. The other voice is set to a
level relative to the speaker's.

**Another voice 10 dB under the speaker (the W12 room's level):**

| Room | English as heard | English isolated | Technical as heard | Technical isolated |
|---|---|---|---|---|
| quiet | 27/30 | 27/30 | 29/42 | 29/42 |
| `voice` (W12's room) | 9/30 | 18/30 | 16/42 | 15/42 |
| `voices` (another person) | **21/30** | **21/30** | 25/42 | 25/42 |

**Another voice as loud as the speaker (0 dB):**

| Room | English as heard | English isolated | Technical as heard | Technical isolated |
|---|---|---|---|---|
| quiet | 27/30 | 27/30 | 29/42 | 29/42 |
| `voice` | 1/30 | 15/30 | 0/42 | 10/42 |
| `voices` | 5/30 | **18/30** | 6/42 | **15/42** |

- **Wrong yes:** 0 in every row.
- **Nothing missed:** every phrase produced words.
- **Isolation cost:** p50 232 ms, p95 247 ms per second of audio (2 threads). A 3 s request
  would wait about 0.7 s more before Whisper starts.

## The decision: not admitted

The gate's room is another person 10 dB under the owner. There Whisper alone already hears 21 of
30 English phrases right (70%, about 14 of 20), and isolation adds nothing (21 of 30). The gate
of 15 of 20 (75%) is not met either way.

The plan's "2 of 20" was the one-voice bug, not a property of the room.

Where isolation does help is a voice as loud as the owner's:

- English rises from 5 of 30 to 18 of 30;
- technical phrases from 6 of 42 to 15 of 42;
- under the speaker's own voice, from 1 to 15.

That is a large gain, but 60% stays under the gate. Every request would also pay about 0.23 s
per second of speech.

So, as with E2, it is built and measured, and **no front door loads it**. Admitting it would
take:

1. a `vesper voice isolate on|off` command calling `isolate.set_on`;
2. `isolate.for_front_door` around the transcriber in `vesper voice`, the tray and the page;
3. the conversation feeding phrases the owner check accepted to `heard_owner`, and calling
   `forget` on sleep and when listening ends (as S12's buffer does).

That is the owner's decision, typed, with a run in their own room first.

**Limits of these numbers:**

- Synthetic voices at fixed levels.
- The bench's sample is the speaker's clean voice. The owner's would come from wake phrases
  heard in their room, so real results could only be lower.
- The owner's room is untested.

## The routing bench again

`vesper voice bench` (AC, 2026-12-05), with the voices fixed. It ran today's golden set, v99:
1,200 entries spoken by three voices, 3,600 in all. Phase 4's 77.6% was a 156-entry set in one
voice, so the two runs compare neither the set nor the voices.

**Routing:**

| | |
|---|---|
| Routes like the typed request | 2,934 of 3,600 (81.5%) |
| Changed | 666 |
| ... dispatched to another capability | 22 (13 distinct requests) |
| ... lost a dispatch (asked or noted instead) | 570 |
| ... between non-dispatch verdicts | 74 |

Every spoken dispatch still asks with the heard words read back (`confirm.decide(spoken=True)`).
So a wrong dispatch is a question with the wrong words in it, never a run.

**Transcription:**

- Word for word 2,434 of 3,600.
- **Word error rate 18.0%.** Phase 4 and W12 quoted 11.5% (one voice, an older set). **E4 measures
  against this run.**
- p50 1,272 ms, p95 2,209 ms; 0.33x real time (median).

**Confidence** does not separate a changed route from an unchanged one:

- changed: median 0.79, max 0.99;
- unchanged: median 0.92.

Reading back below 0.60 catches 16 of 666 changed and asks about 7 of 2,934 unchanged.

**The wake word** (the bare model score at the default threshold, without the Whisper check every
front door now adds): 13 of 18 detected, 4 false wakes over 235 minutes of request audio. The
bench predates that check, so these say nothing about a front door's wakes.
`vesper voice bench --wake` measures what the front doors run, but it is one of the
benches to repeat with three voices.

**Still to repeat with three voices:** `vesper voice bench --pauses` (E2's rows) and `vesper voice
bench --wake`.
