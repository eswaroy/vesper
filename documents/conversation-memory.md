# Conversation memory, follow-ups, the wake word, and the repairs found on the way

*Decision record and running handover for branch `conversation-memory`, started 2026-10-16
(checked against the system clock) from `main` at `cb23174` (pull request 42, email-and-alerts),
in the main folder. The owner's request, in their words: "analyze entire vesper repository (if
there are any bugs and if there are any features need to be improved) ... i want to give vesper
a memory, so that it should remember current session chats (context) and also n (sessions) chat
context too ... "vesper" and "hey vesper" wakeup words should work perfectly (currently it's not
that effective)". Design decisions here were made under the owner's standing delegation ("decide
and record"); the one that touches an earlier decision of theirs is put to them in section 8.*

## 1. State

| Part | State |
|---|---|
| Baseline on `main` | `pytest`: 3684 passed, 2 failed, 4 skipped (section 2); `vesper eval` on golden v39: **1 wrong** (neg-101, section 3.2) |
| Repairs (section 3) | done: the voice alarm, the lost golden entries (v40), `CLAUDE.md`, `reminders.list` 1.2.0, close calls never put to the person |
| The conversation memory (section 4) | done, measured, live-checked |
| Follow-ups to an answer (section 5) | done, golden v41, replayed on the owner's 30 days |
| The wake word (section 6) | done, benched on synthetic speech; the owner's own voice is theirs to try |
| Finished tree | `pytest`: **3778 passed, 0 failed, 4 skipped** (397 s); `ruff check`/`format`: clean; pre-commit on the branch's files: passed; `vesper capabilities check`: 80 valid; `vesper health --dry-run`: 42 passed, 0 failed (31 skipped with reasons, 6 composites, 1 not configured); golden v41: 0 wrong |
| Not committed | the owner asks for commits; nothing was committed or pushed |

## 2. Baseline (2026-10-16, on battery, before any change)

| Check | Result |
|---|---|
| `pytest -q` | **3684 passed, 2 failed, 4 skipped** (opt-in), 986 s. The failures: `test_cli_voice.py::test_wake_once_then_two_tasks_one_split_all_as_voice_requests` (a real bug, 3.1) and `test_sensitivity.py::test_classification_fits_the_stage_4_budget` (20.6 ms against 10 ms, on battery with a wake-word experiment running: the battery-throttled timing test, not a code fault) |
| `ruff check .` / `ruff format --check` | all passed / 428 files formatted |
| `vesper capabilities check` | 80 specs valid |
| `vesper triggers check` | 7 trigger specs: 6 active, 1 planned; valid |
| `vesper eval` (golden v39, 380 entries) | routing 90.5%, false dispatch **0.3% (1 wrong: neg-101)** |

What the owner's store said before anything was built (content-free counts, no words read):

| Measure | Result |
|---|---|
| Live requests a person made (typed or spoken) | 533, in 44 conversations (30-minute gaps, per front door); median 7 turns, p90 24 |
| Answered by a model | 242 (240 NORMAL, 2 HIGH) |
| ... with an earlier turn in the same conversation | **223 (92%)**, 212 right after another model answer |
| ... worded like a follow-up ("it", "that", "why", "more", ...; a rough rule) | 93, 92 of them mid-conversation |
| Answers the cache served, ever | **3** (2 mid-conversation) |
| What a model was given for an answer | the persona, remembered facts and the current words: **never an earlier turn** |

## 3. Bugs found and repaired

### 3.1 `vesper voice` died when the reminder alarm could not start

`cli/voice.py` started `core/alarms.start_reminder_alarm` inside the first worker's `on_ready`
with no guard; `vesper ui` and `vesper tray` wrap the same call. A locked trace-store key (the
case `run.txt` section 7 describes) raised there, the worker reported it, and `vesper voice`
exited with `error: worker 0: StoreLockedError`. Its test failed on `main` for the same reason,
and showed a second fault: the test's fake front door let the real alarm open the trace store
found by the default path (the owner's, outside a scratch home) to read its key. Now
`_reminder_alarm` guards it ("reminders will not be said when due: ..."), the test stubs the
alarm, and a new test proves a failing alarm never stops voice.

### 3.2 The merge `a4afa2d` dropped email-and-alerts' golden entries and records

Merging `main` into `email-and-alerts` hit conflicts in seven files; for
`eval/golden/phase-1.yaml`, `eval/results/golden.jsonl` and `CLAUDE.md` the resolution took
`main`'s side. Lost: the 33 golden entries of that branch's version 37 (`mlc-01..07`,
`mlr-01..08`, `mls-01..05`, `mss-01..04`, `mlx-01..04`, `neg-110..114`: the whole golden coverage
of `mail.compose`, `mail.revise`, `mail.show_draft` and "send it to X"), the flip of `neg-101` to
`mail.compose`, that branch's recorded results line, and its `CLAUDE.md` paragraph (so
`CLAUDE.md` still said "No alert fires at the due time"). `vesper eval` on `main` therefore
counted `mail.compose` doing what the owner asked as a **false dispatch**: one wrong decision,
which is what fails the gate. The other four conflicted files lost nothing (checked line by line
against the branch).

Repaired: **golden v40** restores the 33 entries, the flip and the three capabilities in the
set's list word for word from `be0f9ec` (nothing else changed): 413 entries, routing 91.3%,
recall@1 92.8%, false dispatch 0.0%, **0 wrong**, recorded. `CLAUDE.md` gets back the email-and-alerts paragraph and the reminders
alarm sentence. The lost results line is not re-inserted (the file is append-only; v40's line
records the repaired measurement).

### 3.3 `reminders.list` dispatched "list the steps" (1.2.0)

Measured while checking follow-ups: "list the steps" reached `reminders.list` at 0.819 by
meaning alone; its trigger wants reminder words, the embedding path did not. On the owner's own
30 days, one spoken request ("list" and "things", right after a model's answer) had run
`reminders.list`. **1.2.0** needs words that say reminder, task, to-do, chore, overdue or due
(`reminder_words_in_request`, the pattern `triggers.list` 1.1.0 and the views use); the three
golden entries that ask for reminders still dispatch.

### 3.4 A close call held back for the model's reading was never put to the person

`run_request` holds the person's pick back while a model reads the request (stage 7). When the
reading did not happen (offline, a personal request with no local model), nothing put the close
call to the person afterwards: the request ended "ambiguous" unasked. Now the person picks, as
they would have at the start (tested).

### 3.5 Observed and not changed

- `"write it to notes.txt"` dispatches `docx.create_from_markdown` (a `.txt` target): the gate
  shows what would be written, so it is never silent; worth a structural look with a golden
  entry before it is changed.
- The automatic gain before wake scoring (`core/voice.Gain`) showed no benefit on synthetic
  speech and slightly lowered quiet "vesper" (0.497 to 0.466 at speech RMS 200): left as the
  owner tuned it, recorded here.

## 4. The conversation memory (`memory/conversation_memory.py`)

### Decisions

1. **No second store.** Two of the plan's four named stores, each a stated query over the trace
   store: the **conversation buffer** ("what were we just talking about?": this conversation's
   last `turns`, given to the model as the chat's earlier user/assistant messages) and the
   **trace index** ("have we talked about this before?": exchanges from the last `sessions`
   conversations, and this one's older turns, whose question is within cosine `RELATED` of this
   one, given as one labelled system note, at most 3). `vesper forget` and `vesper purge` need
   nothing new: a deleted row is never read again.
2. **A conversation** is one kind of front door (`FAMILIES`: the page typed and spoken together;
   one-shot `vesper "..."` and the prompt together; `vesper voice`; the hotkey window) with no
   30-minute gap, back to the last "start a new conversation" (a rule; `executed =
   conversation.new`). vesper's own commands and `vesper compare` rows are not turns.
3. **What may reach Gemini or Groq**: only words that already went to a hosted model, that is a
   NORMAL request a hosted model answered (question and answer). Every other turn (a tool ran, a
   file was read, a personal request, the local model answered) becomes a content-free note
   ("vesper ran doc.convert: done"); a run of such turns is one short pair, and the messages
   strictly alternate. When only the local model can answer (a request above NORMAL, offline, a
   local pick), every turn's words are used. The assembled prompt still passes the egress gate in
   `stream_chat`.
4. **Sizes**: 8 turns by default (20 at most), each question cut at 1,200 characters and answer
   at 1,600, the whole at 9,000 (the oldest go first, whole; a dropped turn can still come back
   by meaning). Earlier exchanges: 500/900 characters each.
5. **The cache**: in a conversation already under way the cache is passed by, and the trace says
   so ("in a conversation: what was said before is part of the question"); an answer given with
   any of the conversation is never put into it (`plan_json.conversation`). An earlier exchange
   that asks **the same thing** (cosine >= `SAME` 0.95, the cache's own bar, tied by a test) is
   never offered as context: the same question in a new conversation is the cache's to serve,
   as before, and the model is never shown its own old answer to echo. (The cache had served 3
   of 533 live requests.)
6. **Traced**: `decision_detail.conversation` (turn ids, counts, similarities, the setting; never
   a word) and stage `7_conversation`. `vesper ask`, `:ask` and `vesper compare` stay
   context-free: one question, asked directly.
7. **Settings**: `vesper memory context [on|off] [--turns N] [--sessions N] [--earlier
   hosted|local|off]` (`data/memory/conversation.json`); "can you remember our conversations?"
   now answers with what is actually on.

### Measured

| Measure | Result |
|---|---|
| `RELATED`, memory slice v1 (`eval/golden/memory.yaml`: 20 related, 20 near or unrelated pairs, written before any similarity was computed; `vesper eval --memory`) | at **0.78**: related brought back **16/20**, misleading **0/20**; 0.75: 16/20 and 1/20; 0.80: 14/20 and 0/20. Fitted on that synthetic slice, no held-out set |
| On the owner's store (counts only): model answers that would get a related earlier exchange (0.78 to under 0.95) | **26 of 189** (14%): 15 one, 6 two, 5 three; another 21 were the same question asked before, left to the cache |
| ... earlier turns already in the same conversation when a question is asked | median 12, p90 36, max 48 (the buffer gives the last 8) |
| Live, Gemini, a scratch home, synthetic questions | "what is a b-tree" (327 characters) then "make it shorter": **154 characters, about b-trees**, one turn of context; "now explain it like I'm five": two turns, a b-tree for a child; "start a new conversation": the rule, no model |
| Tests | `tests/test_conversation_memory.py`, 79 tests (what is a turn, what never leaves, sizes, settings, earlier conversations, the same question, the request path, the cache, `vesper memory context`, which words read as a follow-up) |

## 5. Follow-ups to an answer (the router)

Memory alone was not enough: with today's rules, **31 everyday follow-ups** said right after a
model's answer went **15 to the wish list** ("make it shorter", "say that again", "go on",
"simplify it", "make it more formal"), **2 to a pick between capabilities** ("give me an
example") and **1 to a wrong dispatch** ("list the steps" ran `reminders.list`); 13 reached a
model. So the router now takes `answer_in_focus`: when **the newest turn of this conversation is
a model's answer** (`newest_answer`, one indexed row, read only when the words look like a
follow-up) and the words are a follow-up by form (`follows_up`: a pointer at the answer with a
verb that changes text, a comparative, "more", another example, the same in another language,
"thanks"), the request goes to a model with the conversation. Never over a dispatch; never
above the model ceiling (a file write, an app change, anything irreversible); never a verb that
acts on files, apps, mail or people ("delete that", "send it to Ravi", "turn it off", "open it").
The interpreter (stage 7) is not asked: it cannot see the conversation. "Do the same for Java"
after an answer is about the answer, never a repeat of an earlier tool's run. **A follow-up to a
personal answer stays on this machine** (the session's sensitivity ratchets up,
privacy-egress): only the local model may answer it; without one it is "blocked", nothing sent.
With the memory off, the words are routed exactly as before. The golden set states it per entry
(`context: {answer_in_focus: 1}`); replay reconstructs it from the rows before each request.

| Measure | Result |
|---|---|
| The rule on 45 follow-ups / 25 other requests | 44/45 read as follow-ups (the miss, "what about the second one", already reaches a model as a question; then covered) / **0/25** taken |
| Its cost on every request (`follows_up`, rules only; battery with the CPU busy: an upper bound) | p50 **0.013 ms**, p95 0.076 ms, max 0.108 ms over 1,400 calls; the store is read only when it says yes |
| **Golden v41** (438 entries: fup-01..17, neg-215..218, neg-220, ncv-01..03; all fresh, none a spec's example) | routing **91.8%**, recall@1 92.9% (260/280; fup-17, "launch excel please" with an answer in focus, still dispatches `app.open`), false dispatch **0.0%**, **0 wrong**, 66 copies of spec examples as before; recorded |
| Replay, the owner's last 30 days, `main`'s code against this branch's (ids and decisions only) | **8 of 450 decisions change, all intended**: 5 wish to model and 1 close call to model (follow-ups to an answer), 1 false `reminders.list` dispatch removed (3.3), 1 close call that no longer offers `reminders.list` (no reminder words; it ended on the wish list when it was said) |

## 6. The wake word (`core/conversation._asleep`)

### What was wrong (measured on synthetic speech: SAPI's three voices, rates and two levels)

- The "hey vesper" model scores real "hey vesper" 0.82-0.998 (median 0.993), but "hey there" up
  to **0.985** (median 0.056) and "okay vesper" 0.007-0.993: no score alone separates them. At
  the owner's tuned threshold (0.15, chosen because their own "hey vesper" through their
  microphone scored only **0.03-0.47**), "hey ..." could wake vesper.
- Spotting (Whisper on short phrases while asleep) heard every real wake phrase (36/36) but, with
  vesper's vocabulary as its prompt, also heard "Vesper" in **15 of 36** near-misses: "best
  for" 5/6, "whisper" 5/6, "Jasper" 3/6, "pepper" 1/6, "vessel" 1/6.
- Without the prompt Whisper heard **none** of the 36 near-misses as the wake word and still heard
  **71 of 72** real wake phrases as "Vesper" or "Vespa" (one slow, quiet "vesper, open excel"
  came back "Bispa").
- A phrase longer than 3.5 s was never checked: "vesper, find me a research paper about ..." in
  one breath was dropped unseen unless the model fired (and the bare-word model scored the owner
  0.001).
- After a bare "vesper", "Yes?" muted the microphone, and blocks are dropped by when they are read:
  what the person said right after the wake word, recorded while it was being checked, was lost.

### What changed

1. **Every wake is checked.** A phrase that fired the wake-word model, or (spotting) any phrase,
   wakes vesper only when its first **`HEAD_MS` (2 s)**, heard **without vesper's vocabulary**
   (`Transcriber.transcribe(..., prompt=False)`), opens with the wake word. A first version let
   a model score of 0.8 or more through unchecked; the bench found "hey there" waking it 3 times
   in 12 that way (it scores up to 0.985), so no score is trusted alone. The faint-microphone
   path (the model fired with nothing above the speech level) is checked on the last 2 s too.
2. The request's own words are then heard with the vocabulary ("open Excel", not "open XL"); the
   wake word alone, heard whole by the check, needs no second pass.
3. A long phrase is checked as soon as it is 2 s long, and once it opens with the wake word it ends
   as a request does (1 s of quiet, the hold for unfinished words).
4. Before vesper says "Yes?", the blocks already recorded are kept and read first, unmuted
   (`_Frames.keep_backlog`, `Microphone.backlog`, `PageMicrophone.backlog`).
5. `vesper voice bench --wake` (`eval/wake_bench.py`) measures it: SAPI's three voices say seven
   wake phrases and ten near-misses at two rates and two levels, through the real asleep loop
   with the pinned models and Whisper at the owner's tuned threshold and speech level.

### The wake bench (synthetic: an upper bound; the owner's room is theirs to try)

| Code | Wake phrases that woke vesper | Near-misses that woke it |
|---|---|---|
| `main` (before) | 83/84 | **37/108** ("whisper" 10/12, "Jasper" 8/12, "hey there" 8/12, "best for" 7/12, "pepper" 3/12, "vessel" 1/12) |
| first version (a 0.8 score let through unchecked) | 84/84 | 3/108 (all "hey there") |
| this branch, `vesper voice bench --wake` | **84/84**, the request heard right in 84/84 (the long one included) | **1/120** (one "Jasper" clip; the run adds "hey, can you hear me": on the nine kinds both runs share, 1/108) |

Settings: the owner's tuned threshold (0.15) and speech level (60), three SAPI voices, rates 0 and
2, as made and at a quiet speech RMS of 200, in a quiet room (RMS 20). Cost: p50 1.0 s per clip
(on battery with the test suite running), 1.18 transcriptions per clip on average: the check
transcribes 2 s, and only the phrases it lets through are transcribed again for their words.
How the owner's own voice fares in their room is theirs to try: the bench is synthetic, and their
real "hey vesper" scored far lower on the models than SAPI does.

### The room and the accent (2026-10-18, branch `page-summary`)

**What the owner saw**: with the page's "Listen for hey vesper" ticked, saying "hey vesper" did
nothing; and they want "vesper" alone to work as well as "hey vesper".

**Found, before any change**, with the owner's own settings (numbers only: threshold 0.15, speech
level 60, a voiceprint enrolled with the owner check on). Both causes are in the asleep loop the
page shares with `vesper voice` and the tray, not in the page's capture.

1. **A steady noise above the tuned speech level made one endless phrase.** Speech was told from
   silence by the tuned level alone, measured once in a quiet moment; the owner's is 60, the
   lowest `vesper voice tune` sets. A fan or the laptop itself under load above it kept every
   block "speech", so a phrase ran to its 15 s cap and only its first 2 s were ever checked for
   the wake word. Through the real loop (the pinned models, Whisper, the owner's settings, four
   Windows voices, two of them Indian English): 12-13 of 16 wake phrases woke vesper in a quiet
   room, and **0 of 16** under a steady fan at RMS 80 or 150, in every condition. The wake bench's
   room was RMS 20: it never saw this.
2. **Whisper, without vesper's vocabulary, hears an Indian-English "vesper" as "Whisper".**
   Windows' Ravi and Heera, every take: "Vesper" came back "Whisper.", "Hey Vesper" "He whisper",
   "Okay Vesper" "Okay, whisper"; with the vocabulary, "Vesper." each time. That check exists to
   refuse "whisper" (section 6 above), so the bare word never woke vesper in these voices, and
   every miss in the quiet room was theirs.

**What changed**:

1. **The room's own level** (`core/voice.NoiseFloor`): a block counts as speech only when it is
   2.5 times louder than the quietest block of the last 5 s, and never below the tuned level.
   The quietest block rather than a share, and only once a whole window has been heard: one
   pause in five seconds keeps it at the room's level however long someone talks. One per
   listener (`vesper voice`, the tray, the page, enrolment's takes), fed every block, asleep or
   awake. The trace's `heard` detail gains `room_rms` and `speech_from`. In a quiet room nothing
   changes: twice and a half the room stays under the tuned level.
2. **The owner's accent, in the owner's voice only.** With the owner check on, "whisper" in the
   wake word's place (and "he" before it) counts as the wake word, and the voiceprint check that
   follows must accept the voice. Without a voiceprint nothing changes: "Whisper" said by anyone
   stays a near-miss. Enrolment counts a take Whisper hears as the wake word only with the
   vocabulary (before, such a take was refused), and keeps the word heard without it
   (`Voiceprint.spellings`, at most four, words only), so `vesper voice enroll` again learns the
   owner's own spellings.
3. **A wake that did not happen is said, in numbers only**: on the page, a "not woken" line (the
   wake sound without "vesper" at the start, with its score; or "vesper" in a voice that is not
   the enrolled one, with its score and threshold) and in `vesper voice`. Never the words. The
   wake-word model never fires on steady noise (a minute of pink noise at RMS 60-1,000 scored at
   most 0.0035), so a fan fills no page with these. The page's switch now reads "Listen for
   “vesper” or “hey vesper”".
4. **`vesper voice bench --wake`** hears every phrase again under a steady fan (pink noise at RMS
   150, or twice the tuned speech level), after 6 s of it.

**Measured** (synthetic: an upper bound; the owner's threshold 0.15 and speech level 60):

| Room | Before | The room's level |
|---|---|---|
| quiet (RMS 20) | 12-13 of 16 | the same |
| a fan at RMS 80, heard first | **0 of 16** | **12 of 16** (11 at a quiet speaking level); every miss Ravi's or Heera's "vesper" |
| a fan at RMS 150, heard first | **0 of 16** | **12 of 16** (9 at a quiet speaking level, 8.5 dB above the fan); every miss Ravi's or Heera's |
| false wakes (12 near-misses a row) | 0 | 0 |

The room's level was the only value tried (2.5, chosen before measuring: about 8 dB above the
room's quietest block); it reached the quiet room's result in every fan row, so no other was
tuned.

`vesper voice bench --wake` on the final code (SAPI's three US voices at two rates, the owner's
threshold and level): in the quiet room **84 of 84** wake phrases woke vesper, the request heard
right in 84 of 84, and **1 of 120** near-misses woke it (one "Jasper"): the same as before this
change. Under a steady fan at RMS 150: **42 of 42**, 42 of 42, and **0 of 60**. Per clip, p50
1.14 s in the quiet room and 2.25 s under the fan, where a fresh listener checks the fan once
before it has heard five seconds of the room (2.18 transcriptions a clip against 1.18); a page
listening for minutes knows its room already.

**The accent rule**, the same loop with Windows' four voices each standing in for the owner in
turn (five wake phrases and four near-misses a voice; an owner check that accepts the speaking
voice, and one that refuses it):

| | Quiet room | A fan at RMS 150 |
|---|---|---|
| no voiceprint (nothing changes) | woke 15 of 20; 0 of 16 near-misses | woke 15 of 20; 1 of 16 ("Jasper", Ravi) |
| enrolled, the owner speaking | **19 of 20**; 3 of 16 near-misses (their own "whisper" twice, "Jasper" once) | **20 of 20**; the same 3 of 16 |
| enrolled, someone else speaking | 0 of 20; 0 of 16 | 0 of 20; 0 of 16 |

**The cost, stated**: in the owner's own voice, a phrase that opens with "whisper", or a word
Whisper hears so, wakes vesper. The stand-in checks accept or refuse perfectly; the real
voiceprint's error rate (1.9-6.8% on synthetic voices) adds to the last row. With no voiceprint,
the fan room now wakes as the quiet room does, its rare false wakes included: Ravi's "Jasper"
woke it once there (before, nothing at all woke it under a fan).

**For the owner to try**: tick "Listen for “vesper” or “hey vesper”" and say either. If the page
shows "not woken ... not in your enrolled voice", run `vesper voice enroll` again from where you
sit (it now keeps takes heard as "whisper" and learns your spellings), or `vesper voice owner off`
(then "whisper" no longer counts). Every woken request's row records the room's level.

## 7. How to use it

- Just talk: "what is a b-tree", then "make it shorter", "why?", "now in Python", "give me an
  example". Earlier conversations come back by themselves when related.
- "start a new conversation" (or "new chat", "let's start over", "clear the context") begins
  afresh; `vesper forget --trace ID` deletes a turn for good.
- `vesper memory context` shows what is on; `vesper memory context off` turns it off;
  `--turns`, `--sessions`, `--earlier hosted|local|off` size it.
- `vesper eval --memory` re-measures the earlier-conversation threshold.
- `vesper voice bench --wake` re-measures the wake word on synthetic speech (about 9 minutes on
  battery);
  `vesper voice tune` re-tunes the threshold and speech level on your own voice and room.

## 8. Earlier conversations and Gemini/Groq: decided

**Put to the owner, who answered (2026-10-16): "you only take the best decision for this".**
Decided under that delegation: **`--earlier hosted` stays the default.** The owner's decision of
2026-10-04 made the searchable past-conversations index local only ("never sent to any API"); it
holds the imported ChatGPT and Claude history and every request, and stays exactly so. The new
memory reads the trace store directly and may give Gemini or Groq a related exchange from the
last five conversations, **only one a hosted model itself answered then** (NORMAL, its words
already sent under the owner's own keys). Why this is the right line:

1. **Nothing new leaves the machine.** The only words re-sent are words the hosted providers
   already received and answered; both are destinations the owner approved for NORMAL content
   (2026-09-15).
2. **What the 2026-10-04 rule protects stays protected**: imported history, a tool's words, a
   personal request and anything the local model answered are never given to a hosted model,
   by column, not by convention.
3. **The alternative empties the feature**: kept to the local model only, cross-session memory
   would work only offline, for a personal question or on a local pick, which is almost never.
4. **One command undoes it**: `vesper memory context --earlier local` (or `off`).

This conversation's own turns follow the same "already sent" rule either way.

**The words are read again before they go (2026-12-08).** Only the stored request's level used to be
checked, never the answer's text. An answer holding an email address (the gate rates it HIGH) was
sent back as context, and the gate then refused the whole next question, however ordinary. Now a
turn whose question or answer the gate rates above NORMAL today is given to a hosted model only as
the content-free note, an earlier exchange gives its place to the next closest one, and a follow-up
to such an answer ("make it shorter") is answered on this machine. Eight long turns cost 3.3 ms (p95
8.4). On the owner's store 5 of 691 hosted answers would have done this; no request had met one yet.
