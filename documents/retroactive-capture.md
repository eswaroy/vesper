# Retroactive capture: "note what I just said" (S12)

Signature capability S12 of [signature-capabilities-plan.md](signature-capabilities-plan.md),
built on branch `sig-s12-capture` (2026-11-20).

Code:
- `core/capture.py` holds the buffer, the rules, `note` and `keep`;
- `Conversation` (`core/conversation.py`) feeds the buffer, marks requests and runs the rule;
- `OwnerCheck.voice_of` is in `core/speaker_id.py`;
- the front doors are `vesper voice`, the tray and the page's voice;
- `vesper voice capture on|off`, and `vesper voice bench --capture` (`eval/capture_bench.py`).

## The decision (Z4)

Z4 was the owner's to make: "a 90-second audio buffer in memory while voice is on". On
2026-11-20 the owner handed it over: "you only choose ... so that that decision should make vesper
the best of all time".

**Chosen: yes, with every limit the plan named, plus one it did not.** The owner wants vesper to be
the best assistant there is. The best one can keep the thought you spoke before you knew you
wanted it kept, and never becomes a recorder of the people around you. The limits:

| Limit | How it holds |
|---|---|
| Off until the owner types it | `vesper voice capture on`; never switched on by vesper, a test or a session |
| Needs the owner's voiceprint, with the owner check on | `on` refuses without them; `vesper voice enroll --forget` and `vesper voice owner off` switch it off and say so |
| Memory only, never disk | A deque of 80 ms int16 blocks, at most 90 s (2.9 MB). Tested: nothing opens a file for writing while it fills and a note is made. The module imports no sound-file library and calls no write method |
| Vesper's own voice is never in it | It holds only the blocks the listener reads. Blocks dropped while vesper speaks never reach it |
| Cleared | On going to sleep (asked or idle), after every note, on "forget what I just said", when listening ends, and within 5 s of `vesper voice capture off` |
| Nothing transcribed unless asked | Only the whole utterance "note / save / keep / write down / jot down / remember what I (just) said", "save / keep / note that thought" or "note / write / jot that down" asks. "forget / clear what I just said / what you heard" clears it. Neither is ever a task |
| **Only the owner's own voice is noted** (beyond the plan) | Explained below. Another voice is never transcribed for a note, kept or sent |
| Kept privately and reachable by forget | In the inbox (`memory/inbox.py`: encrypted with the trace store's key, CRITICAL values masked, secrets redacted, never run until the owner presses Run). One content-free trace row (`maintenance.voice_note`: counts only) carries the note's trace id, so `vesper forget` removes the note |
| Said in counts, never words | "Noted 9 words; it's in your inbox. I left out 1 in another voice." Someone else may be in the room |

One precision: while asleep, the wake check already hears the first two seconds of every phrase to
look for "vesper", then drops them. That was true before S12 and is unchanged. S12 transcribes
nothing of another voice.

## How only the owner's voice is kept

1. **The asking phrase is marked.** For the phrase that woke vesper, or the request heard awake,
   the listener records where it began in the buffer. The note uses only what came before that
   point, so "vesper, note what I just said" is never part of the note.
2. **The request must be the owner's.** The asking phrase must pass the owner check (the
   voiceprint and its threshold), or nothing is noted: "That didn't sound like your voice, so I
   noted nothing." Without this, someone else saying "note what I just said" would have their own
   speech kept as the owner's.
3. **Phrases are told apart by voice.** The audio before the mark is cut into phrases by loudness:
   quiet longer than 640 ms ends a phrase, and under 320 ms of speech is a cough. Each phrase's
   voice (the pinned WeSpeaker model, on its loud blocks only) is compared with the asking
   phrase's voice, which was heard a moment ago in the same room through the same microphone. A
   phrase is the owner's at cosine `SAME_VOICE` (0.50) or above. One shorter than 0.8 s is left out
   and counted.
4. **Only the owner's phrases are transcribed**, joined with short gaps. Whisper hears them
   without vesper's vocabulary, as said.

**Why the request, and not the voiceprint alone.** Measured first (synthetic, below): the wake-word
voiceprint does not separate voices on free speech. One stand-in owner's sentences scored a
median 0.518 against it, while another Windows voice scored up to 0.633. Room noise also pulled
every score down by about 0.2. Comparing with the request just spoken, in the same room, fully
separated four of six stand-ins. Embedding only the loud blocks removed the effect of the quiet
between words.

## Measured (2026-11-20, plugged in)

`vesper voice bench --capture` is synthetic: Windows' eight voices speak into memory and nothing
is played or recorded. Each voice in turn stands in for the owner:
- it enrols through a simulated room, as the owner would in theirs;
- six scenes each hold the owner's thought and another voice's remark, in either order with
  pauses, followed by "Vesper, note what I just said." in the owner's voice;
- each scene goes through `capture.note` with the pinned speaker model and Whisper.

`SAME_VOICE` was set on four stand-ins (george, susan, hazel, mark): the bar that keeps at least
95% of their thoughts with the least leak. The other four (zira, david, ravi, heera) are reported
held out.

| | Owner's words kept | Others' words leaked | Thoughts kept | Remarks leaked | Requests refused | Note p50 |
|---|---|---|---|---|---|---|
| Calibration (4 voices, 24 scenes) | 132/152 (87%) | 6/132 (5%) | 23/24 | 1/24 | 0 | 1,085 ms |
| **Held out (4 voices, 24 scenes)** | 113/152 (74%) | **0/132 (0%)** | 20/24 | **0/24** | 0 | 707 ms |

On the phrase level with all seven other voices (calibration script, 168 other phrases a group):

| Bar | Calibration: kept / leaked | Held out: kept / leaked |
|---|---|---|
| 0.45 | 24/24, 15/168 | 21/24, 10/168 |
| **0.50 (chosen)** | 23/24, 12/168 | 20/24, 3/168 |
| 0.55 | 19/24, 8/168 | 19/24, 3/168 |

**The limits, honestly:**
- Every leak was between Windows' similar female voices (Susan, Hazel, Heera, Zira), near-twins
  of one TTS family.
- The weakest owner was Ravi: 37% of his words kept, because his own phrases score lowest
  against his request.
- Words kept under 100% also include Whisper's own mistakes on synthetic speech.
- Real people differ more than TTS voices, and real rooms more than this one. The owner's own room
  is theirs to try.

**Live, end to end, in a scratch home** (no microphone: synthetic blocks in place of it):
- the real `Conversation`, the pinned wake-word models, Whisper, the speaker model, and
  `capture.keep` into a scratch inbox;
- the scene: the owner's stand-in (David) said "Remember to email the landlord about the broken
  heater.", Susan said "Did anyone see where I left the umbrella this morning?", then the owner
  said "Hey vesper, note what I just said.";
- vesper said "Noted 9 words; it's in your inbox. I left out 1 in another voice.";
- the inbox held exactly the owner's sentence (NORMAL, `note`, `voice`), and the row held only
  counts;
- the request ran as no task, and nothing was held afterwards. The note took 993 ms.

Found on the way: David's synthetic "Vesper, ..." was heard as "That's for ..." by the existing
wake check. This is the wake bench's known synthetic weakness, not S12's. "Hey vesper" was heard.

**Cost:**
- holding the buffer is 2.9 µs p50 per 80 ms block (p99 3.9 µs);
- at most 2.9 MB in memory;
- copying 90 s out takes 1.65 ms;
- with capture off, nothing is held and nothing is added per block.

**Routing:** 0 of the 1,081 golden requests and 0 of the owner's 6,024 stored requests (counts
only) match the capture rule. Nothing that worked before is taken.

**Tests:** `tests/test_capture.py`, 48 tests. The mutation check broke 18 rules one at a time, and
all 18 were caught:
- each clear;
- never a task;
- the wake phrase and the request left out;
- the request must be the owner's;
- the same-voice comparison;
- too short is unsure;
- frames copied;
- 90 seconds only;
- the switch read;
- the voiceprint and the check needed to switch on;
- the front door needs the owner;
- masked in the inbox;
- traced.

## On the page

- **Settings:** "Noting what you just said" shows one of three states:
  - off;
  - on but nothing held (no voiceprint check);
  - on, your voice only.

  The command is shown to copy, never as a switch.
- **The inbox:** a voice note shows as "noted from what you said".

Both were checked in headless Chrome against a scratch home. The page's microphone holds the
buffer when capture is on (it then loads the owner check). Without the "Listen for hey vesper"
switch, that happens only while the microphone is on.

## Not checked

- The owner's real voice, room and microphone: their switch, their trial.
- A real second person in the room.
