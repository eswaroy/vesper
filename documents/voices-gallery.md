# Voices: hear and choose how vesper sounds (2026-11-21)

Branch `voices-gallery`, from `main` at `fa5a613`.

## The request

"A feature or option in the menu for different voice options ... all of them in my local (I
don't want to depend on other sources), the current voice too. ... If I change the voice and close
the page and restart, the last selected voice should be there." Of the options offered, the owner
chose **section A: the voices already on this laptop**. Every other decision was delegated: "take
the best and advanced decision ... the voice selection page should be very crazy and creative".

## What is built

### The shelf (`core/voiceshelf.py`)

Twelve voices, all already on this machine. Nothing is downloaded: a voice whose files are missing
is shown as missing and cannot be chosen (tested: `voices.fetch` is never called).

| Voice | Engine | Language and accent | Slot |
| --- | --- | --- | --- |
| Emma (the voice in use before this change) | Kokoro 82M, neural | British English, female | the speaking voice |
| Ravi, Heera | Windows | Indian English, male and female | the speaking voice |
| David, Mark, Zira | Windows | American English | the speaking voice |
| George, Hazel, Susan | Windows | British English | the speaking voice |
| Maya, Padmavathi, Venkatesh | Piper, neural | Telugu | **the Telugu voice** |

There are two slots, both in `data/voice/settings.json`. A choice therefore **outlasts closing the
page and restarting vesper**: checked live, Zira stayed chosen across a page reload and across a
full restart of `vesper ui`.
- **The speaking voice** (`speaker`, `voices.chosen`): the voice vesper answers in.
- **The Telugu voice** (`telugu_speaker`, the new `voices.telugu_voice`/`choose_telugu`): the voice
  Telugu words are said in while Telugu is on (W12's `ScriptSpeaker`, which used to be fixed to
  Maya).
  - A Telugu voice reads only Telugu, so it is never offered as the speaking voice.
  - `vesper voice speaker piper:te_IN-...` now fills the Telugu slot instead of breaking English
    replies.

### Hearing a voice

A sample is made **on this laptop, in memory**, by the same engine that will speak. It is handed to
the page as a WAV (`POST /api/voices/sample`) and played with the browser's audio player: this is
audio made by vesper, never the browser's own speech synthesis.
- The owner may type their own words, up to 240 characters. They are never kept or traced.
- A voice is given words only in its own script: English for the English voices, Telugu for the
  Telugu ones.
- Each voice's own line is kept in memory so the next tap is instant.

**A sentence at a time.** The page asks for part 0, plays it, and fetches the next part while it
plays. Each part is queued to start the moment the one before ends.

**Warm-up.** Opening the view loads the neural voices in the background, one at a time: first the
chosen voices, then the rest. Each says one short word into memory so its first sentence is quick.
Windows' voices start in about 1.6–2.7 s when tapped, and each keeps a PowerShell process, so they
are not warmed.

### Choosing a voice

`POST /api/voices/use` does what `vesper voice speaker` does, minus any download:
1. Loads the voice. One that cannot load is never chosen (tested).
2. Saves it.
3. Tells the page's speaker to reopen with it before its next line (`PageSpeaker.voice_changed`; a
   line being spoken is never cut off).
4. Writes one content-free trace row, `maintenance.voice_choice`, holding the slot, the voice id
   and the one before.
5. Teaches the owner's voiceprint the voice in the background, so an interruption is never taken
   for vesper's own voice (`speaker_id.learn_voice`, as the command does).

Which front doors pick it up:
- **At once:** the page's spoken replies; reminders and the morning briefing (they open a speaker
  each time).
- **At their next start:** `vesper voice` and the tray.

**A decision made under the owner's delegation:** the Voices view chooses with a **button**. The
page's rule is that a change of state is a command to copy. A voice is a preference that loosens no
safety, writes only vesper's settings and is changed back the same way, so this is the one
exception, written down in the code (`views.use_voice`) and here. Telugu being off is still shown
as the command to type (`vesper voice language on te`).

### The page: an orrery of voices (`static/voicelab.js`, `:voices`, Menu → Manage → Voices)

- Each voice is a planet with its own colour, on a ring that says what you hear: American, British
  and Indian English, and, apart and dashed in gold, the Telugu voice. The rings turn slowly and
  stop while the pointer is over them or a voice is speaking.
- **The core** is the voice vesper speaks as now; it carries that voice's colour.
- **Tap a planet** to hear it. While it plays, rings of bars pulse out of the planet, drawn from
  the real sound (Web Audio's analyser), with a thread of light to the core.
- **"Speak as …"** sends the planet flying into the core on a curved path. The core takes its
  colour with a shockwave, and the choice is saved.
- **"Say it"** speaks your own words in the selected voice.
- **"Hear them all"** is a tour: each voice introduces itself in turn ("Hi, I'm Hazel..."); the
  Telugu voices say it in Telugu. "Stop the tour" ends it.
- A voice that is loading says so ("… is waking up on this laptop: a few seconds more"), never a
  silent wait.
- Keyboard: Tab to the planets, arrow keys move between them, Enter hears one. Reduced motion stops
  every movement.
- On a phone the orrery fits the screen with no sideways scroll, and the voice's card sits below
  it. A sample played from the phone plays on the phone.
- The page's colours, sky, orb and system font are unchanged.

## Measured (battery, 76%; this laptop is 2–4× slower on battery)

| What | Time |
| --- | --- |
| Opening the view (lists Windows' voices once, then cached for 10 minutes) | ~0.95 s |
| A Windows voice, first tap | 1.6–2.7 s |
| A Windows voice, tapped again | 22 ms |
| Kokoro Emma, first tap, before streaming and warm-up | 21.5 s |
| Kokoro Emma, first sound now (first sentence, warmed) | 2.6 s |
| Kokoro Emma, the next sentence | 5.8 s (heard as a pause on battery: Kokoro makes speech slower than it plays there, 1.1–1.8× real time, already recorded in `documents/jarvis-features.md`) |
| A Piper Telugu voice, first tap, before warm-up | 17.4 s |
| A Piper Telugu voice, warmed | 1.05–1.5 s |
| Any voice's own line, tapped again | ~30 ms |

## Evidence

- **Tests**:
  - `tests/test_voice_shelf.py`: 15 tests. The shelf; the listing; missing voices are never
    fetched; WAVs; parts; scripts; choosing; the Telugu slot; the warm-up order.
  - `tests/test_ui_server.py`: the sample is a WAV behind the token, with its parts header.
  - `tests/test_ui_views.py`: the trace row, the menu line, and the page's speaker reopening.
  - The page's parts order (`tests/test_ui_load.py`).
- **Voice and page suites**: 257 passed.
- **Checked live** in headless Chrome against a scratch home, with the real engines:
  - every one of the twelve voices was found;
  - samples played with the bars drawn;
  - choosing worked with the comet flight and the core's colour change;
  - the choice survived a reload and a restart;
  - the phone layout had no horizontal overflow (found and fixed: each planet's "arm" was a full
    square, which spilled out when rotated).
- **The golden set is unaffected**: no routing, threshold, prompt or model change.

## Not done

- **New voices.** Kokoro's 54 other voices, Supertonic and Piper's other languages are one command
  each (`vesper voice speaker NAME` fetches pinned files once), but only section A was chosen. The
  shelf is a list in `core/voiceshelf.SHELF`: adding a voice whose files are on disk means adding a
  row.
- **The default voice.** Windows' default SAPI voice is not on the shelf. `vesper voice speaker
  default` still returns to it.
- **The Telugu line in each Telugu voice's sample** was written by me and has not been reviewed by a
  native speaker.
