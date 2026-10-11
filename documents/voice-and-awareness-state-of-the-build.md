# Voice and awareness — state of the build

*The running handover for branch `voice-and-awareness`, started 2026-10-10 (checked against
the system clock) from `origin/main` at `a05b99e` (the merge of `assistant-capabilities`, pull
request 37), in its own git worktree, the sibling folder `../vesper-voice-awareness`. The owner's
written brief has three parts: voice stops listening mid-sentence (3.1), the wake word on the
web page (3.2: its decision record is decision 11 of `documents/ui-frontend-decision.md`, with
the owner's yes of 2026-10-10, committed with its code), and trigger control and self-knowledge
in words (3.3: recorded in the last section of `documents/capability-expansion.md`, written
before its code).*

## 1. State

| Deliverable | State | Commit |
|---|---|---|
| 3.1 Where a spoken request ends (both voice paths) | done | `ccf539d` |
| 3.2 The wake word on the page | done | `df0be83` |
| (merge) `origin/main` at `4cfb4e8`: reminder phrasing, golden v35 | done | `8f8d475` |
| 3.3a Trigger control in words | done | `74d638e` |
| 3.3b The views in words | done | `e2ca415` |
| 3.3c "What can you do": a rule wherever it is asked, with the counts read now | done | `083e6f8` |
| 3.3d Undo in words: measured, nothing built | decided | `b8a9907` |
| (merge) `origin/main` at `016ed0b`: assistant-wiring, golden v36 (348 entries); this branch's golden versions renumbered 37, 38 and 39 | done | (this commit) |

## 2. Baseline, before any code (2026-10-10, on battery)

| Check | Result |
|---|---|
| `pytest -q` | **3454 passed, 1 failed, 4 skipped** (opt-in), 467 s. The failure is the worktree-only `test_tool_env_diagnose_error.py::...[! [rejected] ...]` (`.git` is a file in a worktree; `documents/local-models-state-of-the-build.md`, section 7) |
| `ruff check .` | all passed |
| `vesper capabilities check` | 62 specs valid |
| `vesper triggers check` | 7 trigger specs: 6 active, 1 planned; valid |
| `vesper voice check` | all 8 pinned voice files in place and matching; 22 input devices |

## 3. How this branch is worked on

In its own worktree, set up as `../vesper-assistant` was: a three-line `.venv` whose `.pth` puts
this worktree's `src` first and chains the main `.venv`'s packages (so the sandbox's `python -I`
child runs this branch's code), and `tools/` and `models/` as junctions to the main tree's.
Live checks run against a scratch `VESPER_HOME` made per run in the session's scratchpad (with
`tools/` and `tests/` as junctions), never the owner's `data/`; browsers only headless, with a
throwaway profile named by the nanosecond. Evidence read from the owner's real trace store is
content-free: counts of a fixed list of function words at a request's end, never a request's
words. No other session held these files: the `ui-polish` worktree is gone and that branch is
merged; three idle peer sessions were seen and none was working here. From 2026-10-11 a peer
session works on branch `email-and-alerts` in `../vesper-assistant`. It touches some of the same
files, in different places; the files were named to each other before either merge. Whoever
merges second takes the next golden version numbers. Each session tells the other before a full
`pytest` run, because both worktrees share `tools/libreoffice`, and two runs at once failed a
`doc.convert` test.

## 4. Deliverables as built

### 4.1 Where a spoken request ends (2026-10-10)

**What the owner saw**: voice stops listening mid-sentence.

**Reproduced before anything was changed**, three ways:

- **On the owner's own use** (the real trace store, counts only): of the spoken requests, 8 of
  154 through `vesper voice` (5.2%) and 2 of 46 through the page (4.3%) end on a word an English
  sentence cannot end on (an article, a preposition, a conjunction, a possessive, "um"); **0 of
  241 typed live requests** do, and 55 of 4,191 imported questions (1.3%). None of those ten did
  anything useful: 4 went to the wish list, 4 were answered by a model as fragments, 1 was
  declined. Four of the eight native ones were followed within 20 s by another spoken request
  with new words: the rest of the sentence, run as a second task.
- **Through the real code and the real Whisper** (SAPI speech, each request in two halves with
  a pause of known length between, frames fed to `core/conversation.Conversation`): a pause of
  800 ms or more split every request in two ("Remind me to call the..." and "Dentist tomorrow
  at 9."); 600 ms or less kept them whole.
- **Live on the page** (headless Chrome, its fake microphone playing one sentence with a 1 s
  pause, the real `vesper ui` on a scratch home): heard as "Find a research paper about." and
  "Attention is all you need.", two requests, each answered "I need more to go on". Every one of
  the page's 188 requests went to 127.0.0.1; no JavaScript exception.

**Why, from the code.** Both paths end an awake utterance in one place, `core/voice.utterance`:
800 ms of blocks under the speech level after speech, a constant chosen with the first voice
loop and never measured (handover 4.8 of Phase 4 states it as a design choice). The page runs
the same `Conversation` on the server, so the cause is shared. The native path has two more of
its own: asleep, a phrase ends after **560 ms** (`END_GAP_MS`), so "hey vesper, find a paper
[pause] about ..." was cut sooner still; and vesper says "On it." the moment a task is taken,
and the microphone is muted while it speaks and for 0.35 s after, so the first second of the
rest of a cut sentence was thrown away too (found while reproducing: offline, with the frames
arriving faster than real time, the whole second half vanished). The owner's tuned speech level
is 60, the lowest tuning allows: a quiet microphone, on which soft syllables count as quiet.

**What changed** (`core/voice.py`, `core/conversation.py`):

- **Words that end unfinished wait for the rest** (`unfinished`, `UNFINISHED_WORDS`,
  `hold_for_more`): when the words heard end on an article, a conjunction, a preposition, a
  possessive, "if/because/unless", a filler, or trail off as Whisper writes it ("and..."),
  vesper keeps listening for up to `HOLD_MS` more quiet; what is said next is joined to the
  audio, pause included, and the whole is transcribed once more (Whisper hears a sentence
  better than its pieces). The word list is the owner's own data (above); left out on purpose
  because requests do end on them: "it", "this", "that", "you", "her", "do", "is", "please". A
  control phrase ("go on" ends on "on"), an acknowledgement and the answer to a question asked
  are never held. At most two holds; the cap still applies.
- **The end of a request** (`END_SILENCE_MS`): see the measurement below.
- **Asleep, once the wake word has fired**, the phrase ends as an awake utterance does, and a
  request after "vesper" that ends unfinished waits for its rest.
- **The cap** goes from 12 s to 15 s (`MAX_UTTERANCE_MS`, and the asleep phrase with it): the
  longest spoken golden request is 8.2 s at SAPI's pace (20 words; p99 7.2 s over 320), and a
  held pause adds up to about 3.4 s, so 12 s would have traded a cut at a pause for a cut at the
  cap.
- **Traced** (invariant 1): every spoken request's row carries `decision_detail.heard`: its
  length, its pauses (count and longest), whether it was held and joined, and the
  transcription's confidence. Numbers only, never audio; only for the spoken entry points
  (`voice`, `ui_voice`). From now on the owner's own pauses are measurable from their traces.

**Measured** with `vesper voice bench --pauses` (`eval/endpoint_bench.py`, new). Windows' SAPI
voice reads 80 spoken golden requests in two halves, with a pause between them drawn from
published conversation data: within-speaker pauses in two Map Task corpora, median 580-640 ms,
28-31% over one second (Heldner & Edlund 2010, *Journal of Phonetics* 38, Table 7 and section
4.3), fitted as a log-normal with median 610 ms and 29% over 1 s. The real `Conversation` and
Whisper decide where each request ends. The pause falls either at any word boundary, or right
after a word a sentence cannot end on, where speakers characteristically stop to think (Clark &
Wasow 1998). Every request is also said whole. On battery; **synthetic speech, an upper bound**.
Two full runs gave identical counts.

| End quiet | Hold | Pause anywhere: heard whole | Pause at a hesitation: heard whole | Unpaused: whole, held | Quiet waited p50 / p95 |
|---|---|---|---|---|---|
| 800 ms (before) | none | 57/80 (71.2%) | 54/80 (67.5%) | 80/80, 0 | 800 / 880 ms |
| 1000 ms | none | 64/80 (80.0%) | 63/80 (78.8%) | 80/80, 0 | 1,040 / 1,120 ms |
| 1200 ms | none | 68/80 (85.0%) | 70/80 (87.5%) | 80/80, 0 | 1,200 / 1,280 ms |
| 800 ms | 2.4 s | 63/80 (78.8%) | 75/80 (93.8%) | 80/80, 0 | 800 / 880 ms |
| **1000 ms (chosen)** | **2.4 s** | **69/80 (86.2%)** | **76/80 (95.0%)** | 80/80, 0 | 1,040 / 1,120 ms |
| 1200 ms | 2.4 s | 72/80 (90.0%) | 78/80 (97.5%) | 80/80, 0 | 1,200 / 1,280 ms |

Transcription after the quiet: p50 0.64-0.82 s, p95 0.78-1.71 s at every setting. The setting
does not change it; the spread is battery and load.

**The decision (mine, under the owner's delegation), and the turn-taking cost**: 1000 ms with the
hold. Compared with before, it hears 86.2% of paused requests whole instead of 71.2% when the
pause falls anywhere, and 95.0% instead of 67.5% at a hesitation. The cost is **240 ms more quiet
before every finished request** (1000 ms is 13 blocks of 80 ms, so 1,040 ms in practice). 1200 ms
would add 3.8 and 2.5 points more for 400 ms on every turn. The hold costs a finished request
nothing unless its words end unfinished: 0 of 80 unpaused golden requests were held, 0 of 241
typed live requests end that way, and 55 of 4,191 imported questions (1.3%) do; such a request
waits up to 2.4 s more. By pause length, at the chosen setting: under 800 ms, all 112 whole;
800-1,200 ms, 19 of 24; 1.2-2 s, 10 of 18; 2-3 s, 3 of 5.

**What it does not fix, on purpose or not yet:**

- A pause of more than a second after words that *look* finished ("open the report [pause] in
  my downloads folder") still splits: 11 of 80 with the pause anywhere. Waiting longer on every
  turn is the only rule-based fix, and it costs every request.
- After such a split, `vesper voice` still says "On it." and mutes the microphone while it
  speaks, so the start of the rest is lost. The page mutes only while "Speak replies" is on.
  Listening during vesper's own speech is the barge-in decision declined on 2026-10-03, gated on
  the owner's live measurement.
- The owner's own pauses are not measured; synthetic pauses stand in for them. From this commit,
  every spoken request records its longest pause and whether it was held
  (`decision_detail.heard`), so a later choice can be fitted to the owner's real voice.
- Whether the browser's capture is quieter than the native one, with gain control off, and so
  splits sooner on the owner's quiet microphone: that needs the real microphone, so it is the
  owner's to measure.

**Tests**: `tests/test_voice_endpoint.py` (new), plus `test_request_path.py` (the trace),
`test_cli_voice.py` and `test_voice.py` updated.

### 4.2 The wake word on the page (2026-10-10)

**What the owner asked for, and why it needed a yes**: the same "vesper" / "hey vesper" wake
word on the page that `vesper voice` has. The page had been built with the click as the wake
word, so that its microphone captured audio only after an explicit click. A wake word needs the
microphone live before anyone speaks, so this reverses a privacy choice. **Asked before any code
(2026-10-10), in the decision record's words**:

- **Continuous listening, as `vesper voice` does it (the wake-word model and spotting): yes.**
- **The switch is off again on every page load: yes.**

The record is decision 11 of `documents/ui-frontend-decision.md`, and it holds the full
measurement table.

**Confirmed before building**: the page had no wake word at all. `api/voice.NoWakeWord` scored
every block 0, and `PageConversation._asleep` closed the microphone.

**What changed** (`api/voice.py`, `static/voice.js`, `index.html`, `style.css`, one check in
`core/conversation.py`):

- **The switch, "Listen for hey vesper"**, sits in the prompt's options. It is shown only where
  the pinned wake-word files are in place (`ready(wake=True)`, `describe()["wake"]`), and it is
  never restored from storage. On, it calls `POST /api/voice/wake {on: true}`, and the server
  starts the conversation asleep, in the state "standby".
- **Server-side, the native pipeline.** `PageConversation` with `wake_mode` set runs
  `Conversation._asleep` itself, scoring each block with `core/voice.WakeWord`: pins checked,
  automatic gain, the owner's tuned threshold, spotting. Going to sleep goes back to standby
  instead of closing the microphone. The models load the first time the switch is turned on, and
  a conversation already running is given them then (`_arm`). No wake-word code runs in the
  browser.
- **The page shows standby as live**: the mic button glows, and its tooltip says it is
  listening for "hey vesper". The button wakes vesper at once from standby; pressed while
  listening, it turns everything off and unticks the switch. The browser's own recording
  indicator shows throughout.
- **A page that stops posting audio is taken as gone after 15 s** (`STALE_S`). Found while
  reading the code: a closed tab had left the server's conversation waiting forever.

**Measured**: decision 11's table. 18/18 wakes and 0 false wakes in 12.7 minutes through the
page, with the highest score on that audio 0.004 against the owner's 0.15. Standby costs
`vesper ui` 9-14% of one core in a quiet room, and about 1.4 cores while people talk nearby
(spotting). Battery and Chrome's share could not be resolved. All synthetic, through the page's
real capture path.

**For the owner to try** (the real microphone and room, which no session here should run without
them): start `vesper ui`, tick "Listen for hey vesper" in the prompt's options, and say "hey
vesper" from where you usually sit. Every spoken request's row now records how it was heard
(`decision_detail.heard`), and `vesper voice tune` stays the way to re-measure the threshold.

**Tests**: `tests/test_ui_voice.py` gains 8 tests: the wake word wakes it, talk not for vesper
wakes nothing, sleep returns to standby with the microphone live, the button wakes and the switch
turns the microphone off, the switch arms a running conversation, a silent page is taken as gone,
missing models are explained, and the switch is never remembered.

### 4.3 Trigger control in words (3.3a, 2026-10-10)

**Found first**: `vesper triggers pause | resume | enable | disable | promote | demote` were
terminal commands only. "pause my triggers" scored `reminders.list` at 0.711 and asked which
reminder capability was meant. The page's view offers only the kill switch.

**Built** (the record's "As built" paragraph has the files):

- Six ACTIONs: `triggers.pause`, `.resume`, `.enable`, `.disable`, `.promote` and `.demote`.
  Each writes only vesper's own trigger state and is reversed by its opposite. Each is CONFIRM,
  so it is never easier than the command, which asks nothing.
- `triggers.promote` is ALWAYS_CONFIRM, the owner's answer: a spoken yes never promotes, and a
  test proves it at the gate (`not_by_voice`). It enforces the terminal's own earned-promotion
  rule, now one function for both, and a test shows both refuse with the same sentence. AUTO is
  refused by `check_against` for a capability that always asks, and the bus re-checks that at
  every firing.
- `triggers.list` gives the same rows as the page's Triggers view.
- **The trigger is named by its id's own words, and the word "trigger" must be said.** "organise
  my downloads" is never offered a trigger control. "turn off the nightly trigger" dispatches
  and then asks which one (two triggers are nightly). **A watched folder is never read from the
  words**: it is the folder recorded for the trigger, or the spec's own (Downloads), or else
  "type vesper triggers enable ID --path <folder>".
- A conftest guard keeps every test off the owner's trigger store.

**Measured**: Executor latencies are in the specs, on AC: 5-6 ms for the kill switch, 21-36 ms
p95 for one trigger, 54/67 ms for the listing. The first promotion in a process reads every spec
once (~0.5 s); before that was cached, it cost 516 ms every time. The naming rule costs 31 µs
p50 per request after a 65 ms first read. `vesper health --only`: six smoke tests pass, and
promote is skipped with its reason. Golden v36 (344 entries): trg-01..09 all dispatch as
expected; neg-200..203 stay out. neg-204 ("turn on notifications for new downloads") asks
among `app.open` and the file capabilities, exactly as it did on `main` before this work (0.785).
The trigger controls are held back there by their needs rule.

**Known roughness, not changed here** (it belongs to the shared request path): a refusal reads
"triggers.promote cannot run: triggers.promote cannot run on this input: ...". And a request with
nothing to change says "Nothing to change: triggers.resume found nothing to do", not the plan's
own sentence ("The triggers were not paused").

### 4.4 The views in words (3.3b, 2026-10-10)

**Found first**, on `4cfb4e8`, this branch's base: "what's on my wish list" dispatched
`reminders.list` at 0.812 and read out the reminders. "What jobs are running", "give me my
briefing" and "what models do you use" went to a model's answer. "Which models can you use" and
"catch me up" went to the wish list. None of them reached what `:gaps`, `:jobs`, `:briefing` or
`:models` show.

**Built**: `gaps.list`, `jobs.list`, `briefing.give` and `models.list`, four TOOLs in
`capabilities/tools/awareness.py`. Each calls the function its colon command or page view
already calls: `cli/gaps.build_report`, `JobStore.recent`, `cli/briefing`'s gather, render and
mark, and `model_registry.selectable`. They add no logic of their own. The colon commands are
unchanged. One checker per view reads the result back (`verify/checks/awareness.py`).

- **What a listing may quote.** A TOOL's result is stored in its request's trace row. So the wish
  list quotes only requests rated NORMAL, and counts the rest ("N more, rated personal or
  sensitive, are counted and not quoted here (vesper gaps shows them at a terminal)").
  `TraceStore.unmet_requests` now returns each row's sensitivity for this.
- **Keys by name.** `models.list` asks the vault only whether a key exists, never for its value.
  Without a vault, every hosted model reads as missing, and the listing says why.
- **The briefing is marked given**, exactly as `:briefing` marks it. In a `vesper voice`
  conversation, the same phrases are still the conversation's control phrase, as before.

**Each view needs words that ask for it.** Meaning alone was not enough. I replayed every live
request and every distinct NORMAL imported question in the owner's store against this checkout's
registry: no model, nothing written, counts and capability ids only, never a request's words.

- **First draft.** `models.list` took 5 imported questions and 2 live requests, all about
  choosing a model for a task. `briefing.give` took 1 and 1.
- **First fix.** The needs rules took those away, with an anti-trigger on recommending words
  ("best", "should", "vs"). Two more things then showed up:
  - Two statements about "AI models" in general still matched, and three requests with "you"
    near "model" were asked about the view.
  - A four-word request the owner made for their reminders now scored `gaps.list` 0.820 against
    `reminders.list` 0.818. With that fixed, it scored `triggers.list` (3.3a) 0.768, inside the
    gap.
- **The rules as built.** `own_models_in_request` must ask which models vesper has or uses
  ("which models … you", "your models", "models you can use", "local/hosted model", "models
  available/set up"). `wishes_in_request` must say "wish list" or "couldn't/can't do".
  `briefing_in_request` must ask what happened ("brief", "catch me up", "what did I miss", "any
  updates"); a single word is never enough. `trigger_words_in_request` must say "trigger" or
  "automation" (`triggers.list` 1.1.0).
- **Result.** Against `4cfb4e8`, **0 of 4,274 replayed decisions change**: 429 live, 3,845
  imported. That covers everything this branch has added to the registry so far, 3.3a included.

**Measured**: Executor latency, 30 runs after 3 warm-ups, on AC, on scratch stores:

| View | p50 | p95 |
|---|---|---|
| `gaps.list` (40 unmet requests) | 516 ms | 569 ms |
| `jobs.list` (20 jobs) | 7 ms | 9 ms |
| `briefing.give` | 25 ms | 33 ms |
| `models.list` | 3 ms | 3 ms |

Nearly all of the wish list's time is loading the local embedder to group by meaning, as `:gaps`
does. The four word rules cost 17-90 µs each, even on a 400-character request, and about 0.2 ms
for all 32 needs-gated specs on an ordinary one. Golden v37 has 356 entries. awr-01..08 dispatch
as expected and neg-205..208 stay out:

- Routing 89.6% (319/356).
- Recall@1 90.6%.
- False dispatch 0.0%.
- Route accuracy 87.9%.
- The one wrong entry is env-08, which fails only in a worktree.

This run was on battery. The resolve p50 rose from 0.70 ms to 4.23 ms against the same tree on AC
an hour earlier, which is battery throttling: the rules themselves cost as above.

**Tests**: `tests/test_awareness_views.py`, 14 tests:

- Each view on a scratch home with an in-memory vault.
- The wish list quotes NORMAL only, and its check refuses a listing that quotes more.
- End to end, "what's on my wish list" runs, and its row holds no HIGH words.
- Each word rule passes its spec's examples and refuses look-alikes ("show me the list", "what
  is a large language model").

**Full suite** (2026-10-11, on battery): 3,552 passed, 2 failed, 4 skipped (opt-in), 583 s.

- The worktree-only `env.diagnose_error` case, as at the baseline.
- `test_tool_doc_convert.py::test_without_the_listener_it_falls_back_to_a_cold_start`. It
  passes alone, in 56 s, a cold LibreOffice start on battery. Nothing here touches
  `doc.convert`.

### 4.5 "What can you do" (3.3c, 2026-10-11)

**Found first.** "What can you do" has been answered by a rule since 2026-10-03
(`interpreter.capability_summary`). But the rule sat inside stage 7, behind the model's
conditions: a model to read with, online, NORMAL, and a typed request only when some capability
scored at least 0.70.

- With bge-small, four of the phrasings the rule names score below that when typed: "what are
  your capabilities" 0.652, "what are you capable of" 0.574, "tell me what you can do" 0.662,
  "what do you know how to do" 0.657.
- So typed, they went to a model's free-text answer. On the request path, with the providers
  mocked, each reached Gemini.
- Offline, or with no model at all, the request ended `no_capability`.
- In the owner's store (counts only), of 3 live requests the rule's words catch, all typed, a
  model answered 1.
- The answer itself named no category for 23 of the 66 offerable capabilities: Gmail, Google
  Calendar, reminders, the battery, triggers and the views.

**Built** (`core/orchestrator.py`, `core/interpreter.py`):

- **The rule runs before stage 7, wherever it is asked**: typed or spoken, online or offline,
  with or without a model, at any level. It is skipped for a dry run, a trigger's firing and
  "do it again". It needs no network and quotes nothing.
- It is traced exactly as before: `decision_detail.interpreter.notes = ["rule: what_can_you_do"]`
  and the route reason "read by a rule". A close call among capabilities is never put to the
  person for these words.
- **The answer is extended, not replaced.** The same first sentence, now naming every category
  in the table's order: the count is still read from the registry. Then the views that are
  registered and how to ask for one. Then **the counts read now** (`interpreter.state_now`):
  - the wish list's size, from `TraceStore.unmet_count`, a count and never the words;
  - jobs queued or running;
  - the triggers, how many are enabled, and whether the kill switch is on;
  - how many models are available, with keys by name from the executor's `secrets_present`.

  A count that cannot be read is left out, never guessed. With keys unknown, no availability is
  claimed. Example: "Right now: 12 requests on your wish list; no jobs running; 7 triggers, 1
  enabled; 3 of 5 models available."
- **The answer cache never serves a reply a rule wrote** (`memory/cache._TRUSTED`: `executed IS
  NOT NULL`). Such a reply carries counts from when it was asked. The same holds for the other
  rule replies, about downloads and reminders.

**Measured** (on battery, 45%; a scratch home with 40 unmet requests and 20 jobs; 30 runs after
3): the answer costs 56-59 ms p50 and 63-68 ms p95. Most of it is the trigger store, which opens
one connection per trigger. The first answer in a session costs about 0.3 s, because it reads the
trigger specs once.

Before reusing the trigger actions' spec cache and reading only each trigger's state, it cost
153/189 ms. The rule's words are unchanged, and so are golden v37 and its routing: stage 7 is not
in the golden set's path.

**Tests**:

- `tests/test_self_knowledge.py`, 11 tests:
  - Three typed phrasings that nothing comes near never call a model.
  - Offline, and with no model, it is still answered; a dry run answers nothing.
  - Every category is named.
  - Only registered views are named.
  - The counts come from scratch stores, the wish list's HIGH words never appear, and what
    cannot be read is left out.
  - On the request path, the reply carries the counts.
- `tests/test_cache.py` gains the case of a reply a rule wrote.

**Full suite** (2026-10-11, on battery, while another session's suite also ran): 3,564 passed,
2 failed, 4 skipped (opt-in), 923 s.

- The worktree-only `env.diagnose_error` case.
- `test_sensitivity.py::test_classification_fits_the_stage_4_budget`. Alone it measured a median
  of 22 ms against its 10 ms budget, and **the base's code fails the same way** (15 ms), on
  battery at 35%. Nothing here touches `safety/`.

The earlier `doc.convert` cold-start failure is explained too: the other session's suite shared
`tools/libreoffice`. The two sessions now tell each other before a full run.

### 4.6 Undo in words (3.3d, 2026-10-11): measured, nothing built

The brief asked for this last and with care. A wrongly dispatched undo reverses real changes.

**Measured** (on the branch's code, and on the owner's store with counts and ids only):

- **The session layer does not cover "undo that".** Its cues are references to a file ("it",
  "that file", "the pdf") and "do it again" (`core/session._REPEAT`); none is about undoing.
- **Before this branch, "undo that" scored `reminders.cancel` at 0.708, and "undo my last change"
  0.749.** Both are below the floor: nothing runs, and a typed one is noted on the wish list.
  On this branch, before the fix below, the closest was `triggers.resume` (0.668 and 0.739).
- **In the owner's 544 live requests, none asked vesper in words to undo its own work.**
  - The owner used the `vesper undo` command 10 times: 7 undone, 1 declined, 2 from before
    outcomes were recorded.
  - One spoken request on the page held the word "undo". It was the fourth of five words, and it
    went through the screen route (`ui.act`) to click an application's own Undo button. The owner
    approved it at the gate. That is an undo inside an application, not vesper's, and it worked.
  - The imported history has 3 rows with undo words, all about other things.

**Decided: build nothing that undoes by words now.**

- There is no demand in the owner's own use.
- An "undo that" capability would compete with the in-application undo that does work by voice.
- `vesper undo`, `:undo [N]` and the page's Undo view already show what the last request changed
  and ask before taking it back.
- **What would change this:** requests in words to undo vesper's work. A typed one lands on the
  wish list (`vesper gaps`, and now "what's on my wish list"), so the evidence collects itself.
  Anything built then starts with a plan and the gate (CONFIRM, never AUTO), and with the
  session's last request read from the trace store, never guessed.

**Found on the way, and fixed: the kill switch without the word "trigger".** I probed 22 undo
and pause phrasings against the resolver. Five dispatched 3.3a's `triggers.pause` or
`triggers.resume` though none is about triggers:

| Phrasing | Dispatched to | Score |
|---|---|---|
| "pause" | `triggers.pause` | 0.825 |
| "pause everything" | `triggers.pause` | 0.897 |
| "stop everything" | `triggers.pause` | 0.818 |
| "turn everything back on" | `triggers.resume` | 0.806 |
| "resume what you were doing" | `triggers.resume` | 0.801 |

"Roll back the last change" asked between the two at 0.771. The gate would have asked before
anything changed, but these were wrong dispatches. The owner's history never held such phrasings,
so 3.3b's replay could not find them.

- **The fix, by structure.** `triggers.pause` and `triggers.resume` 1.1.0 need the words to say
  "trigger" or "automation" (`trigger_words_in_request`, as `triggers.list` 1.1.0). Every example
  still dispatches, and all the phrasings above stay out.
- **Golden v38** adds them as neg-209..214. Two are undo requests, which stay a wish. Result: 362
  entries, routing 89.8% (325/362), false dispatch 0.0%, route accuracy 88.1%, the one wrong
  entry env-08 (worktree only).
- **Replay.** Against the base, 0 of 4,274 replayed decisions change.
- **Test.** `tests/test_trigger_control.py` checks that both specs' examples pass the rule and
  the six phrasings do not.

In a `vesper voice` conversation, "pause", "pause everything" and "stop everything" are control
phrases (`conversation.control_of`), read before the resolver. "Turn everything back on" and
"resume what you were doing" are not, so they could reach it by voice as well as typed. Every
spoken dispatch asks first.

### 4.7 Merge of `origin/main` at `016ed0b` (2026-10-11)

assistant-wiring (PR #40) landed on `main` while this branch was in progress. Three files
conflicted:

- **CLAUDE.md**: `main`'s assistant bullet, and this branch's bullet after it.
- **The golden set**: `main`'s version 36 stays. This branch's 36, 37 and 38 became 37, 38 and
  39, each saying which number it had here. Every entry from both sides is kept, with no id
  repeated.
- **The results file**: both sides' lines, in timestamp order. The file only refuses a line
  older than the last one.

`core/interpreter.py`, `core/orchestrator.py` and `core/parameters.py` merged without conflict.

**One thing the merge needed, found by `main`'s own tests.** `core/missing.py` (assistant-wiring)
replaces a model's denial of a capability held back for a missing word with what that capability
does. It wants a hint for every needs source and a subject for every gated family. This branch's
five sources and four families had neither, so `tests/test_missing.py` failed on the merged tree.

- **Added**: the five hints, plus subjects for `triggers`, `models`, `briefing` and `gaps`.
- **The subjects are deliberately narrow**: "ambient/vesper's triggers", "which models I can
  use", "my own models", "briefing", "wish list". The reason: a denial about migraine triggers,
  training the person's models or software updates must never be answered with vesper's own
  views. A miss is better than a wrong answer. `tests/test_awareness_views.py` holds four pairs,
  one replaced and one not for each.
- **One wording change.** `gaps.list`'s description now says "could not do" instead of "cannot
  do yet". The replacement quotes the description, and a replacement for a denial never says
  "cannot".

**Full suite on the merged tree** (on battery), before the `missing.py` fix: 3,591 passed,
4 failed, 4 skipped, 723 s. The four were:

- the two `test_missing.py` failures, fixed above;
- the worktree-only `env.diagnose_error` case;
- the stage-4 timing budget, which the base also fails on battery (4.5).

After the fix, the touched tests pass: `test_missing.py`, `test_awareness_views.py`,
`test_interpreter.py` and `test_self_knowledge.py`, 121 passed. The golden set and the replay are
unchanged by the new description: v39 routing 90.8%, and 0 of 4,274 replayed decisions change
against `origin/main`.

**Measured on the merged tree**:

- **Golden v39**: 380 entries. Routing 90.8% (345/380), recall@1 92.0%, false dispatch 0.0%,
  route accuracy 89.2%. The one wrong entry is env-08, which fails only in a worktree.
- **Replay against `origin/main`'s own code**: 0 of 4,274 decisions change (429 live, 3,845
  distinct imported).
