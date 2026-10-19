# The local web front end — state of the build

*The running handover for branch `ui-frontend`, started 2026-10-04 (checked against the system
clock) from `origin/main` at `ab39439` (the merge of `phase-6`, PR #28). Why this work exists,
what it pulls forward from Phase 10 and what it does not: `documents/ui-frontend-decision.md`.*

*From 2026-10-08 the same handover runs branch **`ui-polish`**: three refinements the owner asked
for (a model picker, a corner pill over other applications, the sky's colours), branched from
`origin/main` at `708b2ab`, which held only deliverables 0-2 of this work. Sections 4.8 on.*

*From 2026-10-19 it runs branch **`ui-upgrade`**, from `origin/main` at `51348bc` (PR #46): one
menu instead of the row of view buttons, the page on a phone, the orb after the owner's picture,
and push-to-talk from the phone (decisions 13-15 of the record). Sections 4.13 on.*

## 1. State

| Deliverable | State | Commit |
|---|---|---|
| 0. Decision record and inventory | done | `d5fc9fa` |
| 1. Entry points `ui` and `ui_voice`, their surfaces, every list of a person's entry points | done | `d17873b` |
| 2. The server, `vesper ui`, the session thread, the display-driven renderer | done | `0124108` |
| 3. The motion page (spiral, prompt box), measured frame rate | done | `0baa0d9` |
| 4. The colon commands' views: undo, why, ratings, briefing, models, gaps, jobs, triggers | done | `5a83390` |
| 5. Voice through the page | done | `924df2f` |
| 6. `:ask`, `:compare`, the reports, the closing review and handover | done | `65cbfb3` |
| **ui-polish** P0. Merge `ui-frontend` (3-6) and `local-models` at `8943da4` | done | `725ea80`, `4df24b7` |
| ui-polish 4.2. The model picker in the prompt box | done | `1005b22` |
| ui-polish 4.3. The corner pill and its quick box | done | `39e3190` |
| ui-polish: `vesper voice`'s pill shows the plan (the owner's yes) | done | `b63fb96` |
| ui-polish 4.1. The sky redrawn to the owner's reference picture; its arms no longer wind up | done | `05a3fbd` |
| ui-polish 4.4. The sky as a 3D object: it rolls with the conversation; fewer fat stars; a drifting background | done | (this commit) |
| On `main` | PR #32 holds `ui-polish` up to `a1a0fb3`; 4.1 and after wait for a pull request | - |
| **ui-upgrade** U0. The owner's answers and decisions 13-15, before any code | done | `cc10723` |
| ui-upgrade U1. One menu, the Ctrl K palette, Settings (and `a7d9c6e`: a test race found on the way) | done | `9a6bcd9` |
| ui-upgrade U2. The page on a phone | done | `f50618b` |
| ui-upgrade U3. The orb on the page (the owner's pick: version 1, the galaxy glass with the four dots) | done | `e13d302` |
| ui-upgrade U4. The orb in the corner pill and in `vesper voice`'s pill | done | `9b4c03b` |
| ui-upgrade: Speak replies back under ⋯ by the box (the owner's request after testing) | done | `b837a7b` |
| ui-upgrade: Speak replies' row spans the options; only a hint wraps (found by a browser check of ⋯) | done | (this commit) |
| ui-upgrade U5. Push-to-talk from the phone (decision 13) | done | `2fe1f31` |

## 2. Baseline, before any code (2026-10-04, on AC power, 74%)

| Check | Result |
|---|---|
| `pytest -q` | 3063 passed, 4 skipped (all opt-in: 2 live providers, Credential Manager, the real Recycle Bin), 174 s |
| `ruff check .` / `ruff format --check .` | all passed / 366 files formatted |
| `vesper capabilities check` | 50 specs valid |
| `vesper triggers check` | 7 specs: 6 active, 1 planned; valid |
| `vesper eval` | golden set v28, 252 entries: routing 86.9%, recall@1 88.4%, **false dispatch 0.0%, 0 wrong**, refusal 84.1%, route accuracy 84.9%, 15/15 executed and verified, 0 model calls; no held-out slice reported (none drawn yet) |

**The PowerShell parity check.** Every later commit re-runs one script and diffs it against
this baseline: on a **fresh scratch home** (`VESPER_HOME`, `tools/` and `tests/` linked by
junction, a new folder per run that is never deleted, because deleting a folder that holds a
junction can reach the real `tools/`), it runs `vesper --version`, `--help`, bare `vesper`,
`vesper shell`, a real request (`extract the text from report.pdf`), a `--dry-run` and a `--yes`
action (`fs.make_folder` inside the scratch folder), `vesper undo --list` and `undo --yes` (the
folder is made, then gone), `what can you do` (a rule), `vesper ui --help`, `voice check`,
`tray --startup-command`, `jobs`, `triggers`, `trace --stats --no-text`, and a scripted shell
session (`:help`, a request, `:why`, `:undo list`, `:good`, `:exit`). Output is normalised for
ids, timings and dates; two runs of unchanged code are identical. The script lives in the
session's scratchpad; its exact list is above so any session can rebuild it.

Expected differences, accepted by the owner: `vesper --help` gains one line (`ui`), and
`vesper ui --help` prints the new command's help instead of the bare-request parser's (before
this work, `vesper ui` was a request: a free model answered "How can I help you today?").

## 3. Decisions and why

In `documents/ui-frontend-decision.md`: the server (standard library, a streamed response of JSON lines, POST),
the session thread (a subclass of the tray's `RequestRunner`, no line of `overlay.py` changed),
the two entry points and the new `HEARD` surface (the owner's choice), voice captured in the
page and heard on this machine, the launch code and cookie, and what is deliberately left out.

## 4. Deliverables as built

### 4.1 The two entry points (deliverable 1)

- `core/enums.FIXED_ENTRY_POINTS` gains `ui` (typed into the page) and `ui_voice` (spoken into
  it, transcribed on this machine).
- `safety/confirm.Surface` gains one field, `heard` (the words were transcribed, not typed),
  true for `SPOKEN` and the new **`HEARD`** surface: can ask, may **not** confirm what always
  asks, asks at **every** dispatch, answered by a click on the page. `SURFACES["ui"] = WINDOW`
  (its four fields fit exactly: the tray's prompt window and the page are the same kind of
  place), `SURFACES["ui_voice"] = HEARD`. `HEARD_ENTRY_POINTS` (`voice`, `ui_voice`) replaces
  `SPOKEN_ENTRY_POINTS` in exactly one place, the orchestrator's `_worth_reading` (a heard
  request nothing dispatched is always read by the interpreter); `SPOKEN_ENTRY_POINTS` stays
  `{"voice"}` for what is genuinely spoken aloud (short answers, questions put by voice).
- The decline reason for `ui_voice` says what is true there ("a spoken request never runs it:
  send it typed"); `voice` keeps its sentence word for word.
- Every list of a person's entry points names both: `eval/holdout.PERSON` and `_SOURCES`
  (`typed` / `spoken`), `eval/metrics.PERSON`, `memory/corpus/conversations.LIVE_ENTRY_POINTS`.
  A new test (`test_every_person_list_names_the_same_entry_points`) ties them to one rule:
  where a person makes a request is where a person can be asked.
- `cli/ask.latest_by_you` is left alone (it does not include `hotkey` either; widening it would
  change what `vesper rate good` rates in PowerShell).

Tests (`tests/test_ui_entry_points.py`, `tests/test_surfaces.py`): the same words through `cli`
and `ui` give identical decision and execution columns (17 compared) and identical gate
reasons, with only the recorded surface differing (`terminal` / `window`); a `ui_voice` request
asks even when typed it would not, runs once approved, and never runs what always asks (not
even with pre-approval, nobody asked); the interpreter reads every heard request and a typed one
only when something came near.

**Numbers.** pytest 3075 passed, 4 skipped (12 new); `vesper eval` identical to the baseline
line for line apart from latency (resolve p95 0.91 -> 0.92 ms); the parity check identical.

### 4.2 The server, `vesper ui`, the page (deliverable 2)

`src/vesper/api/` (plan section 37's `api/`), one module per concern:

- **`access.py`**: `Keys` (a per-run token and one-time launch codes, compared in constant time,
  in memory only) and `refusal(path, headers, keys, port)`, pure: `Host` must be exactly
  `127.0.0.1:<port>`, any `Origin` / `Sec-Fetch-Site` the page's own, and every `/api/` call
  (except `/api/launch`) needs the token in `X-Vesper-Token`. **Not a cookie** (decision 5,
  corrected while building): cookies on 127.0.0.1 are shared by every port.
- **`events.py`**: `EventHub`. Every page gets every event; a question waits for one answer
  (first wins), is shown again to a page that reloads, and is **declined (`None`) when no page
  is connected for 30 s or nobody answers in 10 minutes**, never assumed.
- **`present.py`**: an outcome as data, decision for decision with `cli/request._report` (whose
  helpers it imports, so the two cannot drift): the same headline for every status,
  `gate_view` row for row as `print_gate` prints it, every output field by its declared
  `display`, hidden fields hidden. It reads the outcome only.
- **`runner.py`**: `SessionThread`, a subclass of the tray's `RequestRunner` adding `call` /
  `submit_call` (run a function on the session thread); **`overlay.py` is unchanged** and the
  tray's own path goes through `super()`. `PageConfirm` (only an explicit `true` from the page
  approves; anything else declines) and `PageChooser` (an index into the top three, never a
  bool).
- **`server.py`**: `App` (the calls, socket-free) and `PageServer` (`ThreadingHTTPServer` on
  127.0.0.1; from deliverable 5 port 47613 by default, see 4.5). Routes: the page and `/static/*` (a fixed list read once,
  content types by suffix: `mimetypes` reads the registry on Windows and can call a script
  `text/plain`), `/api/launch`, `/api/events` (one JSON object per line, a ping every 15 s),
  `/api/state`, `/api/request`, `/api/answer`. Every response carries a strict
  Content-Security-Policy (`default-src 'none'`, scripts and styles from itself only, no
  frames), `nosniff`, `no-referrer`, `no-store`, and a Permissions-Policy allowing the
  microphone to the page itself and nothing else. Bodies up to 256 KB; one request's words up
  to 100,000 characters (refused past that, never cut). **Nothing is logged.**
- **`cli/ui.py`**: `vesper ui [--no-browser] [--port N]`. Opens the session on the session
  thread (`open_session("ui")`), starts the job pool there (a job's end becomes a notice on the
  page, not a toast), **not the trigger bus**, serves the page, opens the one-time address in
  the default browser (or prints it), and gives a new one-time address on each Enter.
- **The page** (`api/static/`): the prompt box anchored at the bottom (Enter sends,
  Shift+Enter a new line; an options row for dry run, fresh, offline and a copy-to folder,
  which reset after each request except offline, as a command's flags would); the transcript;
  the question sheet (the gate's plan exactly as the terminal prints it, the heard words for a
  spoken request, **focus on No and Escape always the safe answer**, as the terminal's `[y/N]`);
  one renderer per `display` value and none per capability. Everything is set as text, never
  HTML; only `http(s)` addresses become links, opened with `noopener noreferrer`; system fonts
  only; nothing loaded from anywhere but 127.0.0.1.

`cli/main.py` gains one import and one registration line (the owner's yes); `pyproject.toml`
ships `api/static/*`.

Tests (`tests/test_ui_server.py`, 48): launch codes work once; every `/api/` call needs the token
and every other host, origin or site is refused even with it; the hub's questions (first answer
wins, replay on reload, declined when nobody is there); only an explicit Go ahead confirms;
`SessionThread` runs calls on the one thread, survives a failing one, and the tray's path still
works; **the page's headline, detail, note and problems appear in the terminal's own output
for executed, declined, dry run, no capability and needs input** (a decline additionally shows
its recorded reason); `gate_view` equals `print_gate` line for line; **each of the 15 displays
has a renderer in `app.js` and in the presenter, and no capability id or class appears in
`app.js`**; the static files contain no outside address, no `innerHTML`, no `eval`, and none
of the browser's speech APIs; a real socket bound to 127.0.0.1 only; end to end on a real
session opened on the session thread, a typed request runs and is traced `ui`, an always-asking
one is put to the page and its No runs nothing (surface `window`), a spoken one shows what was
heard, asks at every dispatch, and its always-asking request is declined unasked with the words
offered back to send typed (`not_by_voice`); `vesper ui` is a command and a quoted request
starting with "ui" is still a request.

**Measured live** (scratch home, AC power, the real `vesper ui --no-browser`, a Python client):
loaded in 1.9 s; no token 401, a reused launch code 403, a call with another site's `Origin`
403; **round trip from POST to the result event, 12 requests each after one warm-up: "what can
you do" (a rule) p50 27 ms, max 49 ms; "extract the text from report.pdf" (a sandboxed tool) p50
364 ms, max 421 ms**. The same requests' own stored `latency_ms_total` were p50 17 ms and
339 ms, so **the page's path adds about 10-25 ms**. The first request on the fresh home took
8.4 s inside `run_request` (one-time work on a new home, the same for any front door), excluded
as the warm-up. An always-asking request was put to the page once, declined, file intact. From
this machine's network address (192.168.1.18) the port did not answer, and `netstat` shows it
listening on `127.0.0.1` only. **In a real browser** (headless Chrome, a throwaway profile, its
background networking off, against a preview server of the real `App` and page): the launch
exchange, the stream, the question sheet and every result kind and display render as intended;
the first screenshot showed the transcript through the sheet, fixed (an opaque sheet and the
transcript dimmed while vesper asks).

**Numbers at commit** (the laptop had gone onto battery, 37%): pytest **3122 passed, 1 failed,
4 skipped** (48 new); the one failure is the known battery case,
`test_sensitivity.py::test_classification_fits_the_stage_4_budget` (median 14.6 ms against its
10 ms budget with the CPU throttled; the sensitivity gate is untouched by this work), not
loosened, to be re-run on AC. `vesper eval` identical to the baseline apart from latency
(battery: resolve p50 2.53 ms). The parity check differs from the baseline in exactly the two
accepted places (`--help` gains `ui`; `vesper ui --help`).

### 4.3 The motion: the sky (deliverable 3)

*Redrawn on 2026-10-08 to the owner's reference picture (4.11): what follows describes and
measures the first sky, whose arms, it turned out, wound into a disc within half a minute.*

`api/static/spiral.js`, loaded before the page's own script: **concentric spiral arms of small
points of light** (four arms winding 6.6 radians from the core to the edge, 20,000 points plus
420 large faint ones for the haze between them, a crowded bright core, a scattering of field
stars), **turning slowly with inner arms faster than outer ones** (about 40 s a turn near the
core, two minutes further out), each point twinkling on its own rhythm, **warm near the core and
cool towards the edges**; light adds up (additive blending). A soft core glow is painted once by
CSS underneath. A seeded generator gives the same sky every time. WebGL point sprites in one
draw call, written by hand (no library); a 2D canvas when WebGL is unavailable; **a still
picture under `prefers-reduced-motion`**; nothing drawn while the tab is hidden. It brightens and
turns a little faster while a request is running. It reads nothing and sends nothing (tested).
Clicking "vesper" in the corner shows the measured frame rate, the slowest 5% of frames and the
renderer, on the person's own machine.

**Measured on this laptop** (headless Chrome with a throwaway profile, real time, the page's own
frame-time meter; **on battery, 37-25%**, so CPU figures are upper bounds). WebGL ran on the
**real GPU** (ANGLE, Intel Iris Xe, Direct3D 11), not a software renderer.

| Condition | Frames | CPU of all Chrome processes |
|---|---|---|
| About:blank (Chrome's own floor here) | - | 0.50 cores |
| The page, motion off (reduced motion) | - | 0.44-0.51 cores: nothing above the floor |
| First version: 60 fps, glass blur on the cards | **60 fps, p95 16.9 ms** (1366x768 and 1920x1080 alike) | 1.16-1.19 cores |
| Without the blur, 30 fps | 30 fps, p95 33.5 ms | 0.80 cores |
| **As committed**: WebGL, 30 fps, no blur | **30 fps, p95 33.5 ms, 20,420 points** | **0.82-0.86 cores: ~0.3-0.36 above the floor** |
| 2D fallback, first version (colour string per point) | 30 fps | 1.41 cores |
| **As committed**: 2D fallback (colours computed once, 1,000 points) | 30 fps, p95 33.4 ms | 1.03 cores: ~0.53 above the floor |

What the measurements changed: the cards' `backdrop-filter: blur()` re-blurred everything
behind them on every frame of the sky (about a quarter of a core): removed, the cards made a
little more opaque instead. The motion is slow enough that **30 frames a second look as smooth
as 60**: capped at 30, and **15 while the window is not the one in use** (still moving, half the
cost). The 2D fallback built a colour string per point per frame: colours are now worked out
once.

Not measured: a real (non-headless) window, which composites to the screen instead of off it.
The CPU figures above are headless and on battery; on AC and in a window they should be lower,
and the readout under "vesper" shows the person's own numbers.

### 4.4 The prompt's colon commands, as views (deliverable 4)

`api/views.py` and `api/static/views.js`. **Each view runs the terminal's own code** and shows
what it prints or returns, so the page and the prompt cannot disagree:

| Colon command | The page | Code it runs | Where |
|---|---|---|---|
| `:undo`, `:undo list`, `:undo N` | the Undo view (the numbered list, an Undo button per row), a per-request "undo" on any result with changes, or typed | `cli/undo.undo_operations` with `entry_point="ui"`: its own plan text is put to the page as the question (**Undo these changes / No, focus on No**), its own trace row | session thread |
| `:why [id]` | "why" on every result, or typed | `cli/trace.print_explanation`: stored columns only | the server's thread (its own read-only connection, after a writer flush) |
| `:good`, `:bad` | "good" / "bad" on every result (**that** request, not "the last") | `TraceWriter.record_feedback` | session thread |
| `:briefing` | the Briefing view; **shown once when the page opens** unless quiet, as the prompt and tray do | `cli/briefing.gather` / `render` / `mark_given` with the session's own stores | the server's thread |
| `:models` | the Models view | `cli/models.print_models` (key names and presence only) | the server's thread |
| `:gaps` | the Wish list view, **only when opened** (it shows request text) | `cli/gaps.build_report` / `render` | session thread |
| `:help` | the Help view | (the page's own text) | - |
| `vesper jobs` | the Jobs view: state, a progress bar from the job row, age, trace, **Cancel** (pending at once, running at its next check) | `JobStore.recent` / `cancel` | the server's thread |
| `vesper triggers` | the Triggers view: the kill switch (**Pause every trigger / Resume**, the same `PAUSED` file), each trigger's state, and **the exact command to type** to enable or disable one | `load_triggers`, `TriggerStore` | the server's thread |

Typed colon commands go to these views and never to `run_request`, as at the prompt. `:ask` and
`:compare` say they are not in the page yet (deliverable 6). Things that touch the session's undo
journal or trace store connection run on the session thread; the rest answers even while a
request waits at the gate (tested). **No view or route enables, disables, promotes or demotes a
trigger, or approves a proposal** (tested by reading the server's source); approving is
deferred (decision record, inventory).

Tests (`tests/test_ui_views.py`, 9, `VESPER_HOME` a temporary folder and the vault an in-memory
fake for every one): why reads the stored row (`ENTRY    ui`); a rating lands on that request's
row and bad ones are refused; the undo list in the prompt's words; **undo shows its plan, a No
puts nothing back, a yes does** ("Undid 1 of 1 change(s).") and undo by trace; jobs listed and
cancelled in the queue itself; triggers shown with the command to type, the kill switch moves,
nothing else does; briefing, models and the wish list are the commands' own words; a view
answers while a request waits at the gate.

**End to end in a real browser** (headless Chrome driven through its DevTools protocol, a
throwaway profile, the real `vesper ui` on a scratch home): a typed request ran; a folder
request put the gate on the page, Go ahead was clicked and the folder made; `:undo list`
showed it; the request's own "undo" showed the plan and, on yes, put the folder back; "why"
showed the stored explanation; Jobs, Triggers, Briefing, Models and Help rendered; the kill
switch wrote and removed the real `PAUSED` file; **no JavaScript exception**. It found two
defects, both fixed: undo's printed output arrived as an event with no request and made an
empty card (console events without a request id are now ignored: the question and the notice
carry it), and the jobs view's progress bar shared the header's class name `.bar`, which shrank
the header to 70 px (renamed `.progress`).

**Numbers at commit** (back on AC power, 41%): pytest **3133 passed, 4 skipped, 0 failed** (10
new); `test_classification_fits_the_stage_4_budget`, which failed on battery at deliverables 2
and 3, **passes on AC**, as the battery explanation said. `vesper eval` identical to the
baseline apart from latency; the parity check identical to deliverable 2's; 50 specs and 7
triggers valid.

### 4.5 Voice through the page (deliverable 5)

**In the page** (`static/voice.js`, `static/voice-worklet.js`): the microphone button appears
only when voice can run here (the pinned speech-to-text files and faster-whisper; checked once
when `vesper ui` starts, since it hashes 145 MB). Pressing it asks the server to start a
conversation; once the server says it is listening, the page asks for the microphone **with the
browser's echo cancellation, noise suppression and gain off**, turns it into 80 ms blocks of
16 kHz 16-bit samples in an AudioWorklet (the AudioContext itself runs at 16 kHz; another rate
is averaged down), and posts two blocks at a time, in order, **to `/api/voice/audio` on
127.0.0.1, nowhere else**. The browser's own speech recognition and speech synthesis are never
used (tested: no file of the page names them). Pressing the button again, "go to sleep", or two
quiet minutes turn the microphone off (the tracks are stopped). The transcript shows what was
heard (with its confidence) and what vesper says; voice tasks still going get Wait / Continue /
Cancel. A "Speak replies" switch (off by default) has vesper's lines said aloud by Windows' own
local SAPI voice.

**On the server** (`api/voice.py`): `PageMicrophone` (the page's blocks as 80 ms frames in a
bounded queue in memory; a listener that falls behind drops blocks, none is kept),
`PageConversation` (a subclass of `core/conversation.Conversation` that starts awake, because
**the click is the wake word**, and turns the page's microphone off when it sleeps; no wake-word
model runs), `TaskRunner` with one worker and the rule splitter, as in the tray, whose steps
are `App.run_heard`: a `ui_voice` request on the session thread, its gate on the page with the
heard words (**every dispatch asks; what always asks is declined unasked and offered back to
type**), a low-confidence transcription read back first as a Yes/No on the page. **The module
imports nothing and calls nothing that reaches a file or a network** (tested from its code with
`ast`). `core/conversation.py` and `core/voice.py` are unchanged.

**Two decisions made while building** (recorded in the decision record):

- **Port 47613 by default**: a browser keeps a page's microphone permission per origin, and an
  origin includes its port, so a new port each run would ask for the microphone each run. A
  taken port falls back to one the system picks (said in the terminal); the token is still new
  each run.
- **The microphone is muted only while vesper's voice is actually coming out of the speakers**
  ("Speak replies" on). The conversation's own muting (for `vesper voice`, which always speaks)
  dropped the person's next words for 0.35 s after every line shown, even with nothing said
  aloud; found by the tests, the page mutes in `PageMicrophone` instead.

Tests (`tests/test_ui_voice.py`, 8, no microphone, speaker or browser: synthetic blocks and a
fake transcriber, every outgoing socket refused): frames in memory, bounded, nothing after close;
audio refused unless listening, and over 64 KB a post; **a spoken request is heard here, shown,
asked even where typed it would not be, run as `ui_voice` (surface `heard`), "go to sleep" turns
the microphone off, and no socket was opened**; a shaky transcription is read back and a No runs
nothing; what always asks is never run from speech and is offered back to type; voice says what
is missing when it cannot run; the page captures for this machine only.

**Live in a real browser** (headless Chrome, a throwaway profile, its fake microphone playing a
WAV that Windows' SAPI voice spoke, the real `vesper ui` and the real pinned faster-whisper on a
scratch home, the DevTools Network domain recording every request): the button lit 1.2-3.0 s
after the press (the model loads on the first one); **heard "Extract the text from report.pdf."
at 0.86**, 6.7-10.3 s after the press (1.5 s of leading silence, 2.4 s of speech, 0.8 s to end
the utterance, then transcription, on AC); the page showed "I heard: ..." with the plan, Go
ahead was clicked, the request ran as `ui_voice`; the microphone went off; **every request the
page made went to 127.0.0.1** (56-92 audio posts per run); no JavaScript exception; **4 runs, all
passed**. A first run without leading silence heard "Text from report.pdf": Chrome's fake
microphone starts playing as capture starts, before the audio graph is connected (a harness
artefact: a person speaks after the light comes on); the request was still shown as heard
before anything ran, which is the protection working.

**Numbers at commit** (battery, 49%): pytest **3142 passed, 4 skipped, 0 failed** (9 new);
`vesper eval` identical to the baseline apart from latency; the parity check identical to
deliverable 2's except `vesper ui --help`'s own `--port` line; the non-voice browser run (4.4)
passed again with no JavaScript exception; 50 specs and 7 triggers valid.

### 4.6 `:ask`, `:compare` and the reports (deliverable 6)

- **`:ask <question>`** (`views.ask`): `orchestrator.ask` with the shell's provider order
  (`DEFAULT_ORDER`), its exploring policy and the session's shadow runner and HTTP client, the
  egress gate in the provider path as everywhere; the answer streams into an ordinary turn
  (marked "asked a model directly"); entry point `ui`. `present.asked` says what
  `cli/ask.run_ask` says for answered, blocked, cancelled and failed.
- **`:compare <question>`** (`views.compare`): `cli/compare.compare_in_session` itself. Its
  `read` is the page: the blind answers it printed become the question (A, B, About the same,
  Skip; Escape skips), the pick is recorded exactly as at the prompt
  (`implicit_signals.compare`), and who said what is shown afterwards.
- **Reports** (`views.report`, the Reports view): `vesper cost`, `vesper usage`, `vesper metrics`
  and `vesper health --list`, each built by the command's own `register` and run as typed with no
  options, their text shown as printed. Counts only. `metrics --record` and running the smoke
  tests stay at the terminal.
- A model answer's footer no longer repeats the trace id (the page shows it beside the footer).

Tests (4 more in `tests/test_ui_views.py`, `orchestrator.ask` replaced by a fake, nothing sent):
`:ask` streams and presents (one trace id, the whole provider order, entry point `ui`); a compare
shows the answers blind, records the pick and reveals; a skipped compare records nothing; each
report is its command's text and nothing is recorded.

**Live in a real browser** (headless Chrome, scratch home, the owner's free keys, three public
questions): a typed question went to a model and streamed, first text on the page at 4.2 s (the
session's first model call; Gemini's own first word 1.1 s), done at 4.6 s; `:ask` first text at
1.2 s, done at 1.4 s; `:compare` showed A and B blind, "A" was picked, the reveal named
gpt-oss-120b, recorded in the scratch store (never the owner's); no JavaScript exception.

**Numbers at commit** (battery, 45%): pytest **3145 passed, 1 failed, 4 skipped** (the one
failure is the known battery timing case `test_classification_fits_the_stage_4_budget`, 14.1 ms
against 10, which passed on AC at deliverable 4; not loosened). `vesper eval` identical to the
baseline apart from latency; 50 specs and 7 triggers valid; the browser run (4.4, with Reports)
passed with no JavaScript exception. **The parity check, baseline against this commit**,
differs in exactly the two accepted places (`--help` gains `ui`; `vesper ui --help`); the
normaliser now absorbs the padding of right-aligned timings (a slower `:why` stage had shifted
one space).

### 4.7 The inventory, as built

Every row of the decision record's inventory, and where it is. **Nothing is left out silently**:
what is not on the page says why.

| Inventory row | On the page | Where |
|---|---|---|
| All 50 capabilities (42 reachable by a request, 8 step-only) | yes: a typed or spoken request, the same `run_request`; step-only ones inside their composites, whose mid-chain gates the page shows | the prompt box, voice; `present.py` |
| The 15 output displays (16 on `main` since PR #34: `reminders`, added with its renderer and the terminal's wording by the `assistant-capabilities` branch, agreed with this one) | yes: one renderer each, none per capability (tested) | `app.js` `DISPLAYS`, `present._field` |
| Every request outcome the terminal reports | yes: the terminal's words (tested against `_report`) | `present.present`, `app.js` `KINDS` |
| The confirmation gate | yes: reasons and every row as `print_gate` prints them, focus on No, Escape is No; **no "remember this" anywhere** | the question sheet |
| The top-three pick | yes | the question sheet |
| `--dry-run`, `--fresh`, `--offline`, `--out` | yes: the options row | the prompt box |
| `vesper ask --provider` (choosing the model) | yes, for every question on the page (ui-polish 4.2): the picker, from `model_registry.selectable` | the prompt box |
| `--yes` | **no**: the page can always ask; pre-approval is for scripts | - |
| `:undo`, `:undo list`, `:undo N` | yes, plus "undo" on each result with changes | Undo view |
| `:why` | yes, plus "why" on each result | Why view |
| `:good`, `:bad` | yes, on each result (that request) | the result's actions |
| `:gaps` | yes, only when opened | Wish list view |
| `:models` | yes | Models view |
| `:briefing` | yes, and once when the page opens unless quiet | Briefing view |
| `:ask`, `:compare` | yes | typed; the compare question; Compare view |
| `:help` | yes | Help view |
| `:exit` | no: close the tab; Ctrl+C in the terminal | - |
| `vesper jobs` (list, progress, cancel) | yes: cancel reaches the queue and the sandbox | Jobs view |
| `vesper triggers` (list, runs) | yes, read-only | Triggers view |
| `vesper triggers pause` / `resume` | yes: the kill-switch file | Triggers view |
| `vesper triggers enable/disable/promote/demote/run/schedule-command` | **no**: shown as the command to type (the owner's rule: never easier than a terminal) | Triggers view |
| `vesper triggers approve` | **deferred**: a second copy of `cli/triggers._approve` would be needed, and no trigger proposes anything today; the page shows the command | Triggers view |
| `vesper cost`, `usage`, `metrics` | yes, read-only | Reports view |
| `vesper health` | `--list` only (what is set aside); running smoke tests stays at a terminal | Reports view |
| `vesper memory` | "what do you remember" is a request (a rule); forgetting a fact stays at a terminal (a deletion) | the prompt box |
| `vesper secrets`, `purge`, `forget`, `store`, `import` | **no**: credentials and the data lifecycle stay at the terminal | - |
| `vesper eval`, `replay`, `holdout`, `analyze`, `triage`, `cache`, `capabilities` | **no**: measurement instruments; the held-out slice is never shown in any UI | - |
| `vesper corpus`, `conversations`, `calendar`, `ocr`, `office` | **no**: configuration and indexing, owner decisions at a terminal | - |
| `vesper voice` setup/check/tune/bench, `tray`, `shell` | **no**: other front doors and their setup | - |
| Voice control phrases (wait, continue, cancel, status, sleep, briefing, "all") | yes: spoken, by the same rules; Wait/Continue/Cancel buttons on voice tasks | voice, the task strip |
| Speaking replies aloud | yes, a switch (off by default), local SAPI only | options |
| A file picker | **no**: browsers hide real paths; files are named in words | - |
| Phone, LAN, Tailscale access | **no**: 127.0.0.1 only; Phase 10's separate decision | - |

### 4.8 Branch `ui-polish` and its two merges (2026-10-08)

The owner's brief said `origin/main` already held all of this work; it held deliverables 0-2
(PR #29 at `838f57b`), merged before 3-6 were pushed. `ui-polish` was made from `origin/main` at
`708b2ab` and merged `origin/ui-frontend` (`725ea80`; one conflict, CLAUDE.md: this work's
longer bullet kept beside main's local-models bullet) and then `origin/local-models` at
`8943da4` (`4df24b7`), whose deliverable 3 is the picker's contract; that session (working in
its own worktree, `../vesper-local-models`) agreed to the merge by message and never rewrites
pushed commits. Full suite after each merge (AC): 3165 passed, 4 skipped; then 3186 passed, 4
skipped. **Parity**: `origin/main` against the first merge differs only in `vesper ui --help`'s
port line (deliverable 5's 47613); the second merge changes nothing in it.

### 4.9 The model picker (ui-polish refinement 4.2)

Decision 7 in the record. A list in the prompt box, left of the text: **Automatic** first (no
pick), then every entry of `core/model_registry.selectable` with its label; one that cannot be
used is listed, disabled, with its reason ("no key stored: ...", "vesper is offline", "its files
are not in models/..."). A pick is shown in the warm colour, its title says that model answers
and no other does, and each turn made with it carries a chip "your pick: <label>". Server:
`GET /api/model-choices` (`views.model_choices`), `POST /api/request` reads `model` through
`server.picked_model` (an id `selectable()` knows, else 400 and nothing runs; "automatic" or
nothing is no pick) and passes it to `run_in_session(..., model=)`; `POST /api/voice/model` sets
the pick for spoken requests (`App.heard_model`, used by `run_heard`). The page holds no model
id (tested: a model pinned tomorrow appears with nothing to edit here).

**Measured live** (scratch home, headless Chrome, the real free providers, NORMAL questions; on
AC). The picker listed Automatic, Gemini, Groq, and the three local models disabled ("its files
are not in models/...": a scratch home has none).

| Request | Pick | Outcome | Provider attempts (the request's child rows) | `decision_detail.model_choice` |
|---|---|---|---|---|
| "in one sentence, what does a compiler do?" | GPT-OSS 120B (Groq) | answered, 0.5 s | **groq only** | `{picked: groq, by: person, route: model}` |
| "my doctor says my cholesterol is high, what should I eat?" | GPT-OSS 120B (Groq) | **blocked**, nothing sent: "request is HIGH (personal:health); groq accepts NORMAL; you picked GPT-OSS 120B (Groq, free tier): pick a model on this machine, or let vesper choose" | none | `{picked: groq, ...}` |
| "in one sentence, what does a linker do?" | Automatic | answered | gemini (timed out), then groq | none |

The first row is the evidence the pick is honoured rather than coincidental: with Automatic the
ladder asks Gemini first (third row: it did, and failed over); with the pick, Gemini was never
asked. The turn's footer names the model that answered (`groq/openai/gpt-oss-120b`). No
JavaScript exception. Tests: `tests/test_ui_models.py` (7: automatic is no pick, only a known id
is one, the pick reaches `run_request` with its entry point, a wrong pick runs nothing, spoken
requests follow the picker, the list with and without keys and network, the page names no
model, the route behind the token) and one end-to-end test in `test_ui_server.py` (the real
`run_request`: the pick lands in the request's own trace row).

### 4.10 The corner pill and its quick box (ui-polish refinement 4.3)

Decision 8 in the record. `cli/pill.py`: `PillModel` (what the pill says, from the page's
events), `question_view` (a question as the page's sheet shows it: the same words, buttons and
values), `Followed` (the request the box sent: its words, streamed answer and result) are pure
and tested; `Pill` is the Tk window. `vesper ui` subscribes it to the hub and runs it on the main
thread (`cli/ui._run_pill`); `--no-pill` keeps the old terminal loop exactly. Placement: bottom
right, one pill-height above `vesper voice`'s indicator (both can run), draggable.
`cli/indicator.py` is not changed (its colours are imported).

**Measured live, with real input** (`SendInput` mouse and keys, on a scratch home, the page
open in headless Chrome at the same time; a throwaway Tk window as "another application"; the
script refuses to type unless the foreground window is the box; AC power; run twice, the second
after the fixes below, both all-pass):

| Check | Result |
|---|---|
| Pill visible over the other application while that application has the focus | yes: `IsWindowVisible`, `WS_EX_TOPMOST`, `WS_EX_NOACTIVATE` set; screenshot |
| A real click on the pill | the box opens and has the keyboard (foreground = the box) |
| Typed into the box, Enter | **the keyboard is back in the other application before the request runs** |
| The gate | shown in the box (row for row) **and** on the page, the same question; the other application still in front while asked |
| Folder before "Go ahead" | not made |
| A real click on "Go ahead" in the box | the other application stays in front (the box is never activated); the folder is made; the page's copy of the question closes |
| The request's trace row | `entry_point = ui`, executed `fs.make_folder`, gate `{answer: approved, surface: window, required: true}`: the page's own gate, not a shortcut |
| Stray keys | none: the other application's text is unchanged |
| JavaScript exceptions on the page | none |

**Idle cost** (`vesper ui --no-browser`, 60 s idle after loading, the whole process tree, psutil,
AC): with the pill **0.96% and 0.99%** of one core, without **0.78%**: about 0.2% of a core for
the pill (it reads the event stream every 100 ms and redraws only on a change).

**Ctrl+C in a real console** (a hidden console of its own, `GenerateConsoleCtrlEvent`): the
first version **crashed on the way out** (exit 0xC0000005, after printing "vesper ui
stopped.") whenever its Enter-reading side thread was still blocked in a console or pipe read at
shutdown; the pill alone exited cleanly, as did every run with stdin from NUL. Enter is now
polled (`msvcrt.kbhit`, never a blocking read) and nothing is read when stdin is not a console:
**exit 0 in 0.5-0.7 s, 4 of 4 runs** (3 with a console, 1 with NUL). Note on the harness: a
synthetic Ctrl+C does not abort a blocking console read as a key press does, so `--no-pill`'s
unchanged loop (main thread in `input()`) cannot be stopped that way here; with stdin from NUL
it stopped in 0.5-0.6 s, exit 0.

**Fixed with the owner's yes (2026-10-08)**: `cli/indicator.Indicator._redraw` called `label(self.state, self.tasks, self.app)` without `self.detail`, so `vesper voice`'s pill never showed the "Confirm: <plan>" that `set_state("confirming", plan)` passes it, nor turned red (the red needs that text too): it stayed on the previous state. Now `detail=self.detail`; `tests/test_conversation.py::test_the_pill_shows_the_plan_it_was_given` fails without it. The CLAUDE.md line "`Indicator.set_state`'s `detail` is finally used" (2026-10-03) was true of `_set`, not of what was drawn.

### 4.11 The sky, redrawn to the owner's reference picture (ui-polish refinement 4.1)

Decision 9 in the record. The owner pasted the picture into the session (it is theirs and stays
out of the repository). `spiral.js` was redrawn in about twenty rounds, each one photographed in
headless Chrome at the picture's own size (1918 x 901) and put beside it, the same region of
both at 2x and 3x, and counted, so that "closer" was a number and not an impression.

**What the rounds found** (the ones that changed the design, not the constants):

- **The arms did not last.** Photographed at 4 s, 30 s and 300 s after the page opened, the
  first sky's four arms were clear at 4 s and gone at 30 s: each star turned at a speed set by
  its radius (inner ones faster, plus a per-star jitter), which winds any spiral into an even
  disc. Nobody had watched it for longer than a few seconds; the frame-rate measurement of
  deliverable 3 could not see it. Now the arms turn as one shape.
- **A gaussian star is a quarter of its sprite.** Every "make them bigger" round grew the
  sprite, not the star, and the halos that did show ran together into white tubes along the
  arms. A star is now a disc of its colour with a soft rim, a white centre when bright, and a
  glow outside it.
- **Too many bright stars is white, not bright.** 1,300 beads on a narrow strand overlapped
  into continuous white; 560 leave the gaps the reference has.
- **The reference's arms are strands, not bands**: beads on the middle line, specks around,
  about 2¼ turns (the first sky: four arms, 1⅔ turns, wide bands of dust).

**Measured against the picture** (the galaxy's region, the same size; pixels counted by colour
class: white = every channel over 200, blue = blue over 120 and 40 over red, orange = red over
120 and 50 over blue, lit = any channel over 60):

| | Lit | White | Blue | Orange | Orange : blue |
|---|---|---|---|---|---|
| The reference picture | 195,291 | 17,401 | 11,999 | 3,770 | 0.31 |
| **The redrawn sky** | 58,188 | 15,993 | 9,682 | 2,388 | 0.25 |
| The first sky (same size) | 2,000 | 32 | 0 | 443 | - (no blue pixel: small, faint points) |

White, blue and the orange share are within a fifth to a third of the picture's. The lit area is
not, on purpose: the picture's broad haze lights about four times the area, and the page's
words sit over the sky.

**Over time** (1366 x 768, the committed file): arms intact at 4 s, 60 s and 300 s (the first
sky: gone by 30 s). **Reduced motion**: the still frame is the spiral (the first sky's still
frame, drawn at its time 30, was the wound-up disc). **The 2D fallback** (`--disable-3d-apis`):
974 points, the same spiral and colours with canvas sprites; its hazes got a sprite of their own
(the stars' white-centred one made the core a white blob).

**Frame rate and CPU** (headless Chrome, Chrome's own processes over 10 s after 5 s of settling,
the page's frame meter; the laptop changed from battery to AC during the runs, so each pair was
run back to back under the same power):

| Run | Power | Size | First sky | Redrawn sky |
|---|---|---|---|---|
| 1 | battery | 1366 x 768 | 0.49 cores | 0.62 cores |
| 2 | battery | 1366 x 768 | 0.55 | 0.65 |
| 3 | battery | 1920 x 1080 | 0.56 | 0.55 |
| 4 | AC | 1366 x 768 | 0.20 | 0.34 |
| 5 | AC | 1366 x 768 | 0.31 | 0.24 |
| Chrome's floor (no sky drawn) | AC | 1366 x 768 | 0.17 | |

Every run: **30 frames a second, p95 33.5 ms** (the cap), 20,420 points before and 5,934 now.
The redrawn sky costs the same within the noise, perhaps up to 0.1 core more on battery; the
30 fps cap, 15 unfocused, and no `backdrop-filter` stand. Tests: the sky still reads and sends
nothing, and a new test keeps any speed per radius out of it.

### 4.12 The sky as a 3D object: the roll, fewer fat stars, a travelling background (ui-polish 4.4)

Decision 10 in the record; the owner's request of 2026-10-09, planned and approved before any
code. All of it is in `spiral.js` (and its tests); `app.js` did not change: its `scrollDown()`
already moves `#transcript`, which the sky reads.

**The roll, measured** (headless Chrome, 1366 x 768, a preview with 40 answered questions so the
transcript scrolls 5,652 px; R = 335 CSS px; the transcript set to each position, then 1.6 s to
settle; the drawn roll read from `vesperSky.stats()`):

| scrollTop | Drawn roll (rad) | scrollTop / R | WebGL | 2D fallback | Reduced motion |
|---|---|---|---|---|---|
| 300 | 0.8955 | 0.8955 | yes | yes | 0 (no roll) |
| 900 | 2.6866 | 2.6866 | yes | yes | 0 |
| 1,800 | 5.3731 | 5.3731 | yes | yes | 0 |
| back to 900 | 2.6866 | 2.6866 | yes | yes | 0 |
| back to 0 | 0 | 0 | yes | yes | 0 |

Every reading within 0.00003 rad of `scrollTop / R`, there and back; the first reading after a
jump of 5,652 px back to the top was still easing in (2.5 px to go) and settled at exactly 0.
Photographed at 0°, 45°, 90°, 135°, 200° and back at 0°: each drawn within 0.06° of the angle
asked; the disc tilts in perspective, is a thin line of light edge-on with the core's glow at
its middle, and shows its mirrored face from behind. **While scrolling continuously** (a step
every 100 ms, down and back, 9 s): **30 fps, p95 33.5 ms** (2D: 33.4 ms). No JavaScript
exception. Edge-on, the disc first burned to a solid white bar (every star stacked on one line):
its stars are now dimmed there, to half at exactly 90°.

**Fewer fat stars** (face-on, the same size, the 4.1 sky against this one): bright blobs of 30 or
more pixels **111 -> 21**, bright pixels 12,853 -> 7,015; beads 560 -> 180 (10 large). (A first
count, 12 and 4,232, came from a version that also dimmed every star by a tenth face-on, a
mistake caught before committing: only the far side of a tilted disc is dimmer now, and a
face-on star is exactly as bright as before.)

**The background travels, as designed.** Measured on a test copy that drew only the background
stars, steady and bright, each at one depth, two frames 60 s apart (1344 x 670): at the nearest
depth **78% of the stars were found again at exactly the predicted shift** (-314.5, +64.3 px)
against 1-3% at control shifts (reversed, mirrored, none); at the farthest depth **87% at
(-78.6, +16.1 px)** against 1-2%. So the nearest cross the screen in about 4.3 minutes and the
farthest in about 17. In the real sky the background stars twinkle and are dimmer (a first,
undesigned match test on it could not separate the drift from chance), and they were brightened
until they read; the four clouds were raised until faintly visible (the background's brightest
off-galaxy pixels (18, 13, 32) against its base (4, 7, 13)).

**Cost** (`fps2.sh`: Chrome's own processes over 10 s, the page's frame meter; every pair on
battery, back to back; the 4.1 sky against this one):

| Size | 4.1 sky | 3D sky |
|---|---|---|
| 1366 x 768, round 1 | 0.65 cores | 0.62 cores |
| 1366 x 768, round 2 | 0.63 | 0.60 |
| 1920 x 1080 | 0.64 | 0.68 |
| Chrome's floor, no sky | 0.24 | |

Every run 30 fps, p95 33.5-33.6 ms. The same within the noise (an earlier round that straddled a
change from AC to battery is not counted). Points: 6,338 (were 5,934).

**The galaxy's own motion is unchanged**: the spin (one turn in 160 s, integrated), each star's
shimmer and drift are the same lines of the shader; photographed at 4, 60 and 300 s, the arms
are intact and only turned, while the clouds have drifted on.

### 4.13 One menu, the Ctrl K palette and Settings (ui-upgrade U1)

Decision 14 in the record, after the owner's answers of 2026-10-19 (the mockups and the five
questions: decisions 13-15's preamble). Measured first: in today's bar at 390 px, **4 of the
phone's 10 view buttons fitted**; the row never wrapped and the bar could not scroll.

- **The bar**: the name, the connection dot, the status line and **one menu button**
  (`#menu-button`, `aria-haspopup="dialog"`, `aria-expanded`, Ctrl+K in its title). `nav#tools`
  and `wireTools` are gone.
- **The menu** (`static/menu.js`, new; loaded after `views.js`): built from `VIEWS` through
  `shownViews()` (views.js; the phone still skips what is the laptop's), in groups (Today, Activity,
  Automation, Accounts & devices, Insight, then Settings and Help side by side); a view no group
  names goes with the last group. Each row: an inline SVG icon (a sprite in `index.html`, cloned
  through a `<template>`, so no script names a namespace address), the title and one line of live
  state. On a laptop a popover under the button, the first row focused, arrows to move, Escape back
  to the button; at 640 px or less, or a coarse pointer, a sheet from the bottom (`.menu.as-sheet`)
  with a 48 px search field that filters the rows and the colon commands, rows 52 px.
- **The lines** (`GET /api/menu`, `api/menu.py`, new): read when the menu or the palette opens,
  never polled, each from its subsystem's own reader, on the server's thread, writing nothing:
  jobs (`JobStore.recent(active_only=True)`), reminders (`morning.reminders_today`), undo (an
  `UndoJournal` opened for the read: "safe to open on every request"; the session's stays on its
  thread), triggers (the kill switch first), Google (`google.status`: names only, no network;
  days left of the Testing client's week), models (`model_registry.selectable`), the phone
  (`remote.described`, laptop only), the briefing (**when it was last given**, never the briefing
  itself: reading it marks it as given). The wish list never feeds a line (it shows the owner's
  words). A line that cannot be read is left out; the menu still opens.
- **The palette** (Ctrl+K, ⌘K): a dialog with a combobox and a listbox
  (`aria-activedescendant`), the views and the colon commands (`:undo`, `:undo list`, `:why`,
  `:good`, `:bad`, `:ask …`, `:compare …`, `:reminders all`, `:drafts`), filtered by title, then
  line, then letters in order; Enter opens (a command needing a question goes into the box to
  finish), Tab stays in it, Escape closes it and gives the keyboard back to where it was. A
  capturing listener closes the palette, then the menu, before anything else hears Escape; a
  question's Escape stays its safe answer, and **a question arriving closes both**.
- **Settings** (`#settings`, a second drawer panel; `VIEWS.settings`, `:settings`): Speak replies
  and Listen for "vesper" moved here from ⋯ (the owner's answer; ids, wording and wiring
  unchanged, so `voice.js` is untouched; disabled with the reason when voice cannot run here;
  hidden on the phone, they are the laptop's), and **what is typed at a terminal**
  (`GET /api/settings`): the speaking voice, the owner check, interrupting, the morning briefing,
  calendar, reminder, Kaggle and GitHub alerts, conversation memory, OCR and remote access, each
  with its state and its command to copy, each from its own reader (`voices.chosen`,
  `speaker_id.load`, `alarms.read_*`, `conversation_memory.read_settings`, `ocr.enabled`,
  `remote.described`). A setting that cannot be read says so. **There is no call that changes
  one** (tested from the sources and the server's POST routes).
- ⋯ keeps this request's switches (dry run, fresh, offline, copy into) and says where the voice
  switches went.

**Tests** (`tests/test_ui_views.py` +16, `tests/test_remote.py` +1): the bar's one button and its
ARIA; every view in `VIEWS` has an icon and every grouped name is a view; the menu is built from
`shownViews()`; the palette's roles, Tab and Escape; the switches in Settings and not under ⋯;
no call changes a setting; each line from its own store (a running and a waiting job, three
reminders, a journalled folder); the briefing never marked as given; the kill switch's line; a
line that cannot be read left out; no pairing line for the phone; the menu and Settings answering
while a request waits at the gate; each setting's state and command; a setting that cannot be
read; the menu's sheet is not the question's (below); over the real socket, the phone's menu has
no Phone line, Settings reads from the phone and there is no POST for it.

**Measured** (the real `vesper ui` on a scratch home, a client on 127.0.0.1, 40 calls each after a
warm-up, **on AC**): `GET /api/menu` p50 37.6 ms, p95 56.8 ms; `GET /api/settings` p50 15.7 ms,
p95 31.4 ms. Both are read when the menu or Settings opens, nothing more.

**In a browser** (headless Chrome through its DevTools protocol, a throwaway profile, the real
`vesper ui` on a scratch home, real mouse clicks or touch taps): at 1440 × 900, 1024 × 768
(popover), 390 × 844, 360 × 780 and 844 × 390 (emulated phones, coarse pointer: the sheet), no
sideways scroll, the menu and every view's panel inside the viewport, all 12 views opened from
the menu, the menu's touch targets 44 px or more on the phones, Escape returning the keyboard to
the menu button, Ctrl+K taking the keyboard, "jobs" first for "jobs", Tab kept in the palette,
Escape back to the box, Enter opening the first match; **206 requests, every one to 127.0.0.1;
no JavaScript exception**.

**Found in the browser, not by any unit test**: the phone's sheet first took the class `sheet`,
which is the question sheet's: its centring transform pushed the menu half its width off the
screen once the opening animation ended. Renamed `as-sheet`, with a test.

**Found on the way, fixed in its own commit (`a7d9c6e`, tests only)**: three wake-word tests in
`tests/test_ui_voice.py` posted a phrase's audio at once and cleared the stand-in scorer's
"saying" flag on the next line, while the conversation scores those frames on its own thread;
when that thread was slower, no wake sound was heard and the idle microphone closed 15 s later.
It failed twice on 2026-10-19 (a cold single run; this deliverable's first full run on AC, which
otherwise passed: **5,118 passed, 1 failed, 5 skipped**) and had passed on battery. The flag is now
cleared after the event that proves the frames were scored: the file passed 5 runs of 5 under
three busy cores. No voice code changed.

**Numbers at commit** (on AC): `ruff` clean; `vesper capabilities check` 120 specs valid; `vesper
eval` identical to the branch's baseline line for line apart from latency (golden v54, 649
entries, routing 94.5%, false dispatch 0.0%, 0 wrong); **the PowerShell parity check identical to
its baseline** (rebuilt from section 2's list for this branch; two runs of the unchanged tree
matched exactly first).

### 4.14 The page on a phone (ui-upgrade U2)

The owner found that on their phone some buttons did not show; deliverable 1 replaced the row.
This pass makes the rest of the page fit a phone (decision 14's last line; the plan, section 5.4
of the brief):

- **Under the notch and the home bar** (`viewport-fit=cover`): the bar, the box and the sheets keep
  clear of them through the safe-area insets; the sky's height follows the visible screen
  (`100dvh`).
- **Above the on-screen keyboard**: `interactive-widget=resizes-content` lets Android's Chrome
  shrink the layout itself; for browsers that do not (iOS), `app.js` `wireKeyboard` reads
  `visualViewport` and puts the covered height in `--kb`, which the box and the transcript keep
  clear of. Wired at start, so the phone's pairing form benefits too. **Not measured**: a headless
  browser has no on-screen keyboard; the owner's phone is the test.
- **At 640 px or less, or with a finger**: every target at least 44 px (the box's buttons and its
  text field, the options, every button in a view, copy buttons, a turn's why/good/bad/undo, a
  notice's buttons); **a view fills the screen** with "‹ Menu" back to the menu (`views.js`
  `drawer`, and Settings' own header); **a wide table becomes cards**, each cell labelled with its
  column's heading (`views.js` `labelTables`, run by a `MutationObserver` on the drawer, so every
  view's table, today's and tomorrow's, is covered); **the model picker moves into the menu**
  (`#menu-model`, the same `setModel` and `loadModels`; the phone's typed requests were already
  pickable, `ui_remote` in `PICKABLE_ENTRY_POINTS`); notices sit at the top under the bar.
- **A question is a sheet from the bottom**, its answers full width and 52 px, **the safe answer
  last, nearest the thumb** (`app.js` marks it `safe`; it keeps the focus, as before).
- **A lighter sky** on a phone or in a window 640 px wide or less (`spiral.js` `LIGHT`, decided as
  the script loads, because the sky is built before the page knows anything else; the paired
  phone is any address but 127.0.0.1): **2,457 points at 20 frames a second instead of 6,338 at
  30**; the laptop's sky is unchanged.

**Tests** (`tests/test_ui_server.py` +6): the viewport and the insets; the keyboard; 44 px
targets, the full-screen view and its way back, the cards; the question's safe answer last; the
picker in the phone's menu; the light sky, and the laptop's 30 frames kept.

**In a browser** (the check of 4.13, extended for phones; real taps): at 390 × 844, 360 × 780 and
844 × 390, every visible control in the bar, the box and a view 44 px or more; the box shows no
picker and the menu does; a view (Triggers) fills the screen and its table is labelled cards;
"‹ Menu" opens the menu; a real request ("make a folder called … in …") put its gate as a sheet
at the bottom, its answers full width and at least 52 px, No last; **No made nothing**; the light
sky drawn. The laptop's sizes as in 4.13. **267 requests, every one to 127.0.0.1; no JavaScript
exception.** Found on the way: on a phone the once-a-visit briefing now fills the screen and must
be closed first (intended: it is closed with × or "‹ Menu").

**The sky, measured** (headless Chrome on this laptop's GPU, focus emulated, 10 s each, on AC;
emulation, not a phone): at 390 × 844, before 30 fps, p95 33.6 ms, 6,338 points, Chrome 0.21-0.23
cores; after **20 fps, p95 50.2 ms, 2,457 points, 0.19-0.20 cores**. At 1440 × 900 unchanged (30
fps, 6,338 points, 0.20-0.24 cores). On this laptop the gain is small because the GPU does the
work; the fill rate and the battery it saves are a phone's, and only the owner's phone can show
them.

**Numbers at commit** (on AC): `pytest -q` **5,125 passed, 5 skipped** (all opt-in), 339 s; `ruff`
clean, 556 files formatted; `vesper capabilities check` 120 specs valid; `vesper eval` identical
to the branch's baseline line for line apart from latency; **the PowerShell parity check identical
to its baseline**.

### 4.15 Push-to-talk from the paired phone (ui-upgrade U5)

Decision 13, with the owner's yes of 2026-10-19 (the mockup's answers). Switching it on stays
theirs. Its "Built" paragraph in the record lists the parts; here is how they behave.

- **The switch**: `vesper remote voice on|off` (`cli/remote.py`). Typed at a terminal and asked
  first. It is refused while remote access is off, and remote access switched off or on again
  turns it off. `vesper remote` and Settings ("Push-to-talk from your phone", with the command to
  copy) show it; the laptop's menu line adds "push-to-talk on". No call changes it.
- **A press** (`api/talk.py`, new): the phone's own calls, `/api/talk/start`, `/audio`, `/stop`
  and `/control`. The laptop is refused all but control; the phone is still refused
  `/api/voice/`. The samples wait in memory until the press ends: at most 30 s (the page stops
  itself there too), under 0.25 s not heard, dropped unheard when the phone stops posting for 15 s.
  They are transcribed once by the laptop's one faster-whisper, now shared
  (`PageVoice.transcriber`), and dropped. The words go to `Conversation.handle`: "okay" does
  nothing, "good answer" rates the phone's own newest request, "wait", "cancel" and "what are you
  doing" reach the phone's spoken tasks, "brief me" gives the day; anything else is a task.
- **The task's steps** are `ui_remote_voice` requests (`App.run_heard(entry_point=, model=)`) with
  the phone's own model pick, sent with the press. Each is put on the phone with the words heard
  (`PHONE_HEARD`), and what always asks is declined without asking: "this always asks, and a
  spoken request never runs it: ask it on the laptop". The row's `decision_detail.heard` is the
  endpoint's numbers plus `push_to_talk` (its length is the press). The new entry point is in every
  person list, `SURFACES`, the page's conversation family, the pickable doors and the server's.
- **One microphone at a time**: one lock (`App.microphones`) around the laptop's button, its wake
  switch and the phone's press. Each side is refused with the other named. That includes the
  laptop listening for "vesper": the owner turns that switch off on the laptop first.
- **The page** (`static/talk.js`, new, wired on the phone only: `else wireTalk()`). Tap, speak, tap,
  or hold while speaking. The `AudioContext` is made inside the tap, before the first wait for the
  laptop, and resumed again when the finger lifts (iOS starts sound only then). Capture uses the
  shared worklet's 16 kHz blocks, posted in order every 160 ms, and the press's state shows in a
  label floating above the box. The button is shown only while allowed, read again whenever the
  page comes back into view, and a page that goes away mid-press cancels it. On the laptop the bar
  says "your phone is listening" while a press is live. The task strip (`voice.js`) holds the
  laptop's and the phone's spoken tasks, each with its own controls (the phone never the laptop's),
  and heard and said lines name the other device. The phone is not offered "put these words in
  the box": typed there, what always asks is declined too.

**Tests** (17 new; the suite counts them):

- `tests/test_remote.py` (+6): the switch is off until typed and off again with remote access;
  `on` is typed at a terminal and asked first; only the paired phone presses, and only once
  allowed; the laptop is refused all but control, and the phone the laptop's voice calls; the
  menu line and the Settings row; one microphone at a time, both ways; a press heard on the laptop
  and run as the phone's spoken request, over the real socket.
- `tests/test_ui_voice.py` (+7, a real session):
  - a press is heard, asked on the phone and run, its row `ui_remote_voice` / `phone_heard` /
    `push_to_talk`, no socket opened, no audio file left;
  - what always asks is never run ("ask it on the laptop");
  - a cancelled or 125 ms press is never heard;
  - the 30 s cap holds, and a phone gone quiet is dropped;
  - "okay" makes no task, and "cancel" is answered to the phone;
  - `talk.py` opens no file or socket (read by `ast`);
  - `talk.js` posts only to `/api/talk/`, never uses the browser's speech or storage, shows only
    while allowed, and starts the sound inside the tap.
- `tests/test_surfaces.py`, `test_ui_entry_points.py` and `test_model_choice.py`: the new entry
  point and surface in every table.

**Live in a browser** (3 runs, all passed; **on battery, 53%: upper bounds**). The set-up:

- the real `vesper ui` and pinned faster-whisper on a scratch home, with remote access and
  push-to-talk switched on in that home only;
- a stand-in for `tailscale serve` (HTTPS on 127.0.0.1:443 with a throwaway certificate, `Host`
  kept, the identity headers set as `serve.go` does);
- headless Chrome as the laptop, and as a 390 × 844 touch phone that maps the tailnet name to
  127.0.0.1 (a secure context);
- the phone's fake microphone playing SAPI saying "Extract the text from report.pdf." (4.8 s with
  silence around it). Pairing as in decision 12; the phone's button is 44 × 44 px.

What happened:

| | Tap, speak, tap | Held while speaking |
|---|---|---|
| Listening after the press | 257-280 ms | 142-158 ms |
| The button moved | no | no |
| Label above the box | "Listening: tap to send" | "Listening: tap to send" |
| Laptop's bar | "your phone is listening" | "your phone is listening" |
| Laptop's own microphone | refused: one microphone at a time | refused: one microphone at a time |
| Heard after the release | 1.4-1.5 s (the model loads on the first press) | 0.71-0.81 s |
| What was heard | "Extract the text from report.pdf." | "Extract the text from report.pdf." |
| The phone's answer | Go ahead: it ran | No: declined |
| The row | `pdf.extract_text`, `ui_remote_voice`, `phone_heard`, approved | `ui_remote_voice`, `phone_heard`, rejected |

Both rows carry `push_to_talk`, 4,720 ms, confidence 0.81-0.82. Each run made 58-60 audio posts.
**Every phone request went to the tailnet name and none to `/api/voice/`; every laptop request went
to 127.0.0.1.** There was no JavaScript exception (the laptop's two 409s were the check's own
probes), and no audio file was left under the scratch home's data or work folders.

The first spoken request on a fresh scratch home spent 7 s building the capability index
(`6_resolution`, cached on the owner's machine), so its question came about 9 s after the
release. The five-viewport check of 4.13-4.14 passed again: 272 requests, all to 127.0.0.1, no
exception.

**Not measured**: a real phone, meaning iOS's audio rules, a phone's microphone and its own
processing, and a real tailnet's latency. The owner's phone is the test. A held press on iOS may
capture nothing, if iOS starts the sound only when the finger lifts; the page then says "tap
once, speak, then tap again".

**Found in the browser, not by any unit test**:

1. The press's state was first written into the hint under the box. Its line count changed, the
   box rode up, and the second tap missed the button: that press ran to its 30 s cap. It is now a
   label floating above the box, and the check asserts the button does not move.
2. The phone's page posted the model pick to `/api/voice/model` at every load and every change.
   That call is refused to a phone (403) and had been since decision 12, so every phone load
   logged a console error. Nothing worse came of it: the phone's typed requests carry their own
   pick. The phone no longer posts it.

**Numbers at commit** (**on battery**, 51-43%): `pytest -q` **5,142 passed, 5 skipped** (all
opt-in), 734 s; `ruff` clean, 557 files formatted; `vesper capabilities check` 120 specs valid;
`vesper eval` identical to the branch's baseline line for line apart from latency; the PowerShell
parity check is re-run on the commit.

### 4.16 The orb on the page (ui-upgrade U3)

Decision 15. The owner picked version 1, the galaxy glass with the four dots, asked again once
the mockup showed every version animating. The record's "Built on the page" paragraph lists the
parts; here is how they behave.

- **Two orbs a page** (`static/orb.js`, new, loaded last): the microphone button is a 38 px orb
  (the 🎤 is gone; the button keeps its label and stays clear: `.mic.orbed`), and a 96 px orb
  floats above the box while this page's microphone listens or vesper speaks. On the phone the
  same button is its push-to-talk. Both are drawn on a canvas from the mockup's renderer, version
  1 only. The galaxy and the glass's inside are drawn once per size; the large orb also has the
  dials, constellations and panel seams, and the small one leaves them out.
- **What it says**, read from the page after every event (`app.js` `dispatch` hands each to
  `window.vesperOrb.seen`), most urgent first:

  | State | When | Look |
  |---|---|---|
  | question | a question is waiting | red rim, a pulse going out |
  | speaking | vesper is speaking aloud | gold; follows vesper's voice when it can be measured, else a steady pulse |
  | listening | this page's microphone is listening | teal; the dots move with the voice |
  | loading | the microphone is starting | a light sweeps round the rim |
  | working | a request is running, or the laptop is hearing the phone's press | blue; the galaxy spins and the dots hop |
  | standby | waiting for "vesper" | a slow breath |
  | failed | a voice error, a failed or blocked result | amber, still, for 6 s |
  | ready | otherwise | faint, still |

- **It draws only while something moves**: one frame loop, at most 30 frames a second, 20 on a
  phone or a narrow window (as the light sky), 15 while the window is not in front. It stops when
  every orb is still or the page is hidden. Under reduced motion it shows colour only.
- **The server's numbers** (`api/voice.py` `level_of`, `Levels`): `voice_level` `{dir, level}`, one
  number from 0 to 1 at one decimal, at most ten a second, from -55 dBFS (a quiet room) to
  -15 dBFS (close speech). They come from the laptop's microphone while it listens (never while it
  only waits for "vesper"), from the phone's press (marked `from: "phone"`; each page's orbs follow
  only their own microphone), and from vesper's own player when a chosen voice speaks (its 16 kHz
  tap). `speaking` `{on}` brackets every line said aloud, the page's replies and reminders alike.
  With Windows' own voice, which plays from its own process, the orb pulses steadily.

**Tests** (8 new). `tests/test_ui_voice.py` (+5):

- a level is one number from nothing to close speech, for int16 and float samples;
- levels are content-free and at most ten a second;
- the laptop's microphone gives levels only while it listens;
- speaking is bracketed, and a level tap is passed only for a voice vesper plays;
- the phone's levels are marked as the phone's.

`tests/test_ui_server.py` (+3):

- the microphone button is the orb (no 🎤), and the large orb grows while talking;
- every state of decision 15 is there, and the page's states are read most urgent first;
- frames are drawn only while it moves, at the sky's rates, honouring reduced motion and a hidden
  page, with the textures drawn once.

**Live in a browser** (`orb_check.py` in the session's scratchpad: the real `vesper ui` on a
scratch home, headless Chrome with its fake microphone playing SAPI speech; **on battery: upper
bounds**; 1440 × 900 and 390 × 844, both passed):

- the microphone button is the orb (one canvas, no text) and starts ready;
- every state photographed;
- a typed request that asks put the orb on question, and "No" put it back to ready;
- a local request showed working while it ran;
- clicking the microphone showed listening, and the large orb appeared above the box;
- the server's real `voice_level` numbers moved it: 28 of them, peaking at 1.0, each with exactly
  the keys `type`, `dir`, `level`;
- the spoken request's question showed question, and turning the microphone off showed ready;
- no request left 127.0.0.1, and no JavaScript exception.

The cost:

| | At 1440 × 900 | At 390 × 844 |
|---|---|---|
| One orb frame, listening (two orbs) | p50 0.9 ms, p95 2.4 ms | p50 1.0 ms, p95 2.4 ms |
| One orb frame, working | p50 0.6 ms, p95 1.0 ms | p50 0.5 ms, p95 0.9 ms |
| Frames drawn while still | 0 | 0 |

That is about 3% of a core while listening (two orbs, ~35 frames a second in all) and about 1.4%
while working. Chrome's whole CPU stayed within the sky's run-to-run noise (0.22-0.45 cores in
every condition). The phone's push-to-talk check (4.15) passed 4 runs in a row with the orb as its
button. The five-viewport check passed: 278 requests, all to 127.0.0.1.

**Found in the browser, not by any unit test**: turning the laptop's microphone off called
`/api/voice/stop` first and closed the capture after it, so the last audio post landed after the
stop and the console showed a 409. That had happened since deliverable 5, now and then. The
button now closes the capture, waits for its last post, then stops the conversation.

**Numbers at commit**:
- `pytest -q`: **5,150 passed, 5 skipped** (all opt-in), 382 s, **on AC**. The first run, on
  battery, failed one test by design: `speak()` now brackets speech with `speaking` events, and
  the test was corrected to its intent, that the words are never shown twice.
- `ruff`: clean, 557 files formatted.
- `vesper capabilities check`: 120 specs valid.
- `vesper eval`: identical to the branch's baseline line for line, apart from latency.
- Since U5, each full run prints one line from a test server, "Exception occurred during
  processing of request", at about 90% of the way, and no test fails. It is not printed by those
  files run alone. Found and fixed in 4.17.

### 4.17 The orb in the corner, and in `vesper voice`'s pill (ui-upgrade U4)

Decision 15, the owner's pick (version 1), with the owner's yes for `vesper voice`'s pill. The
record's "Built in the corner" paragraph lists the parts; here is how they behave and what they
cost.

- **Drawn with numpy and Pillow** (`cli/orbart.py`, new; Pillow 12.0.0 declared and pinned):
  - the page's picture at the corner's size, without the dials, constellations and seams (too
    small to see there, as on the page);
  - drawn once: the glow's shape, the glass for each state with the dots' shadow, the ring's
    bands, and the galaxy at 64 angles of one turn, drawn at 3x and scaled down;
  - each frame starts from the finished still picture and redraws only what moves: the galaxy's
    window (kept until the galaxy steps to its next angle or the dots move), the ring's particles
    (light added on the pixels' own bytes, which keeps colour never above alpha), and a sweep or
    pulse (only the pixels at its distance from the middle);
  - a still state is drawn once and kept.
- **A window of its own** (`cli/indicator.OrbWindow`):
  - a layered window updated with `UpdateLayeredWindow`, created aware of the screen's scale, so
    the orb is drawn at the screen's own pixels (114 px square at this laptop's 150%) while Tk
    keeps Windows' scaling;
  - only its own pixels take a click; never activated (`WS_EX_NOACTIVATE`, `MA_NOACTIVATE`); no
    taskbar button; a class of its own per window;
  - its messages arrive through Tk's own loop (Tcl here is threaded, checked), and its callbacks
    get points in Tk's units.
- **The pill** (`cli/pill.py`):
  - the words become a capsule left of the orb. It slides out for 3.2 s when work starts, a
    question arrives or something fails, and while the pointer is on the orb. It is hidden by
    placing it off screen, never by showing or hiding a window, which could take the keyboard;
  - clicking or dragging the orb does what the pill did; the quick box sits above the orb;
  - `PillModel.orb_state()` reads the page's own events, most urgent first: question, speaking,
    listening (the laptop's microphone or the phone's press), loading, working (or the phone's
    press being heard), standby, failed, ready;
  - `level()` follows the page's `voice_level` numbers, which never change the words.
- **`vesper voice`'s pill** (`cli/indicator.Indicator`):
  - `orb_state` maps its states: asleep is standby, listening, running tasks are working, a held
    task is failed (amber, still), "Confirm: ..." is question;
  - the capsule shows while a question waits or tasks run;
  - its microphone hands the orb a level per block (`Microphone.on_level`, set once the orb
    exists; the sound is never touched for it).
- **Without Pillow, or if the window cannot be made, both pills are as they were** (`make_orb`
  returns None).

**What it costs** (on battery, 51-55%; the laptop was on battery for every U4 measurement):

- **Drawing, in a tight loop**: one frame p50 0.4-1.6 ms (standby 0.4, question 0.8, working and
  listening 1.2, speaking 1.6), from 21-26 ms in the first draft. Making each operation contiguous
  (planar arrays) and folding what never changes took it to 2.4 ms; redrawing only what moves,
  the rest. Nothing of U4 was timed on AC (a first draft of this record said otherwise).
- **In Tk's own loop**, where a battery CPU clocks down between short bursts: 1.5-1.8 ms a frame
  plus 0.45 ms to put it on screen.
  - At 15 frames a second that is about 2.8% of a core, over decision 15's 2%. **The corner draws
    10 a second** (as the old pill updated, about 2% on battery), and 5 while waiting for "vesper",
    which may last hours (about 1%).
  - Still states draw nothing: 0 frames in 10 s.
- **The whole `vesper ui` process**, through Windows' sampled CPU figures. These are per scheduler
  tick and too noisy at this level (identical work read 0.8-5%), so the drawing time above is the
  figure. Ready: with the orb 1.3-2.3%, without any pill 0.5-2.0%, the same. Today's text pill, on
  AC, read 1.1% ready and 2.5% with a question waiting.

**Live, on this desktop** (`pill_check.py` in the session's scratchpad: the real `vesper ui` with
its pill on a scratch home, driven from a headless page; the screen photographed with layered
windows included):

- the orb sits in the corner, crisp;
- a question turns it red and pulsing, and its words slide out to the left, then go after 3.2 s;
- the microphone turns it teal;
- **the foreground window was the same at every step**: the orb never took the keyboard;
- no error from `vesper ui` and no script error on the page.

The orb's states were also photographed on the desktop through the window alone.

**Tests** (19 new):

- `tests/test_orbart.py` (13): every state drawn as a layered window takes it (colour never above
  alpha, the corners clear, the glass solid); a still state kept; a moving state moves; the dots
  follow the voice; each state glows in its own colour; nothing but numpy and Pillow imported.
- `tests/test_ui_pill.py` (+2): the orb says what the page's orb says, most urgent first, the
  phone's press included; the numbers move the orb and never the words.
- `tests/test_conversation.py` (+4): `vesper voice`'s states as the orb's; the capsule shows while
  a question waits; the frame rates (10, and 5 while waiting); the microphone hands the orb its
  level and every block is still heard.
- The pill's module still imports only `vesper.cli.indicator` among vesper's (its existing guard).

**Found on the way: the stray server line** (4.16). An uncaptured full run gave the traceback: a
`ConnectionResetError` in a handler waiting for a second request on a kept-alive connection. In
`tests/test_ui_models.py` a 401's reply was never read nor its connection closed. When that
socket was later collected, Windows reset it, and the server's waiting thread printed the error
whenever garbage collection happened to run. The test now reads the reply and closes the
connection.

**Numbers at commit** (**on battery**, 49% falling to 38%; one run covered this commit together
with the next one's change, three page files and one test):
- `pytest -q`: **5,168 passed, 1 failed, 5 skipped** (all opt-in), 1,440 s. The failure is the
  battery timing case 4.6 met, `test_classification_fits_the_stage_4_budget`: a median of
  21.2 ms against stage 4's 10. Nothing it runs differs from `main`. Measured side by side at the
  same moment, alternating, the median of seven in ten rounds each: this branch 14.2-21.2 ms,
  `origin/main` 14.4-19.9 ms. It passed on AC at U3 and on battery at U5 (51-43%). Not loosened.
- No "Exception occurred" line in the run.
- `ruff`: clean, 559 files formatted.
- `vesper capabilities check`: 120 specs valid.
- `vesper eval`: identical to the branch's baseline line for line, apart from latency.
- The PowerShell parity check is re-run on the commit.

### 4.18 Speak replies back by the box (the owner's request)

The owner tested the page on 2026-10-19: a spoken request was answered in text only, and they
asked for "an option like before to respond with voice". U1 had moved Speak replies from ⋯ into
Settings (the owner's answer then). It is off whenever the page opens, as designed, so the reply
was silent and the switch was one menu away.

- **Speak replies is back under ⋯** (`#opt-speak`, the same id and wiring as before), shown only
  on the laptop and only when voice can run there. Settings shows the same switch
  (`#opt-speak-also`), and ticking either ticks both. It is still off whenever the page opens:
  replies said aloud in a shared room are the owner's choice each time.
- ⋯'s note now says the switches there are for this request, that Speak replies stays as set
  until the page closes, and that Listen for "vesper" is in Settings.

**Checked live** (`speak_check.py` in the session's scratchpad: the real `vesper ui` on a scratch
home; headless Chrome with its fake microphone playing SAPI speech; this machine's speakers):

- the row was shown under ⋯;
- a real click ticked it, and Settings' copy followed;
- spoken "Extract the text from report.pdf.", Go ahead: vesper said "On it." and "Done: From
  report.pdf." aloud, each line bracketed by `speaking` on and off;
- the orb went from starting through listening and question to speaking;
- no script error.

**Test**: `tests/test_ui_views.py`'s placement test now holds this. The switch is under ⋯ and in
Settings, the two are kept in step, the wake switch is only in Settings, and nothing is
remembered.

**Numbers at commit**: 4.17's run held this change (5,168 passed, 1 failed: the battery timing
case, 5 skipped); `vesper eval` identical to the baseline apart from latency; the PowerShell
parity check is re-run on the commit.

**Found after the commit, by a browser check of ⋯ at the five sizes** (`options_check.py` in the
session's scratchpad; the five-viewport check of 4.13 never opens ⋯, and the live check above
used one size). The row's long hint squeezed it into one cell of the panel's grid:

- on the laptop it took a third of the panel (254 of 820 px), its name on two lines;
- at phone widths its checkbox shrank to 13 px against the others' 20, and its name wrapped.

The row now spans the panel, as "Copy the result into" does, and in every row only the hint
wraps: the checkboxes are `flex: none`, a hint `flex: 1 1 0`. The check measures each size's box
against Dry run's, the name's lines and the row's span. It failed on the commit before this one at
all five sizes and passed on this one at all five: the box the others' size, the name on one line,
the row spanning the panel (790 of 820 px on the laptop), at least 44 px tall at phone widths, the
two switches ticked together, 99 requests all to 127.0.0.1, no script error.

**Numbers at commit** (the fix; on battery, 25%):
- the page's tests (`tests/test_ui_*.py`, `tests/test_remote.py`, `tests/test_orbart.py`): **243
  passed**;
- `ruff`: clean, 559 files formatted;
- the full suite was not run again, to keep the battery out of saver mode (the fix is two CSS
  rules, a class and a test);
- the PowerShell parity check is re-run on the commit.

## 5. Mistakes and the guard each now has

- **The first sky's arms wound into a disc within half a minute**, and nobody saw it: deliverable
  3 measured frame rate and CPU in runs of seconds, and every screenshot was taken seconds after
  the page opened. Found while preparing the colour match (4.11). Guard: a photograph at 30 s and
  300 s is part of any change to the sky's motion, and a test keeps any speed per radius out.
- **Round after round of "bigger stars" grew the sprites, not the stars**: a gaussian's visible part
  is a quarter of its sprite. Found only by zooming the two pictures side by side at 3x with no
  smoothing. Guard: compare at the pixel level and count colours, not only by eye at full size.
- **Two headless browsers started in the same second shared one throwaway profile folder** (the
  harness named it by the second): the second Chrome joined the first, and closing it closed
  both, cutting off a five-minute run. (Recorded at first as a shared DevTools port; the driver
  asks for a random port, so that was wrong, corrected on 2026-10-09.) Guard: profile folders are
  named by the nanosecond, and one browser at a time.
- **`vesper ui` with the pill crashed on Ctrl+C** (0xC0000005 after "vesper ui stopped."): the
  Enter loop, moved to a side thread so Tk could have the main one, was still blocked in a
  console read at shutdown. Found only by stopping it in a real console, which no earlier
  deliverable did (they ended the process). Guard: Enter is polled; the handover's Ctrl+C check
  (4.10) is part of any change to `vesper ui`'s threads.
- **A heredoc edit wrote a real carriage return and line feed into a test** (`"\r"` in a
  Python string inside a shell heredoc), the exact mistake the owner's memory note describes.
  Caught by reading the line back; repaired with `chr()`. Guard: the note, and a control
  character scan before staging.
- **A scratch home holds a junction to the real `tools/`** (3 GB: LibreOffice, the models,
  llama.cpp). The first draft of the parity script ended each run with `rm -rf` on the scratch
  home; it was caught before it ran a second time, the junction removed with `rmdir` (which
  removes the link, never the target) and `tools/` checked intact. Guard: the script makes a new
  folder per run and contains no delete command at all.
- **`msedge.exe --version` starts Edge** instead of printing a version (it hung the shell for
  two minutes; no window was left open, checked with `tasklist`). Guard: browsers are only ever
  started headless, with a throwaway `--user-data-dir` in the scratchpad, never the owner's
  profile.
- **The decision record said "cookie"**; building it showed cookies on 127.0.0.1 are shared by
  every port. Corrected in the record (decision 5) before any cookie code existed.
- **A test of `:models` asked the real Credential Manager which keys exist** (names and
  presence only, read-only, no value): the conftest guard covers only the trace store's key, and
  `print_models` falls back to the real vault. Guard: `tests/test_ui_views.py` hands every vault
  lookup the in-memory fake (`fakes.vault_with_keys`) and points `VESPER_HOME` at a temporary
  folder for every test.
- **The first draft of section 8's start prompt named the repository by its absolute path
  under the owner's user folder**, which the repository's own rule forbids (a user name in a
  committed file). `tests/test_precommit_user_paths.py` caught it in the full suite before the
  commit (the pre-commit hook would have refused it too); the prompt now says "the vesper
  repository on the owner's laptop".
- **A live voice run seemed to stop after the question**: it had not. The page's curly quotes,
  printed in the console's cp1252, are not UTF-8, and `grep` then treated the rest of the output
  as binary and printed nothing more. Guard: `grep -a` on any output that holds the page's text.
- **A shared class name broke the header** (`.bar` for both the header and a progress bar),
  found only by looking at the page in a browser, not by any unit test. Guard: the end-to-end
  browser run (section 4.4) is part of each page deliverable's check.
- **It happened again with the menu (2026-10-19)**: the phone's menu sheet took the class
  `sheet`, the question sheet's, and inherited its centring transform, half its width off a
  phone's screen. Found by the browser check measuring the menu inside the viewport at 390 px.
  Guard: renamed `as-sheet`, a test that keeps the menu off `sheet`, and a new name is grepped in
  `style.css` before it is used.
- **A status line under the box moved the box (2026-10-19, push-to-talk)**: the press's state went
  into the hint below the box, whose line count changed, so the box rode up between the two taps
  and the second tap missed. Found by the live phone check, whose press then ran to its 30 s cap.
  Guard: what changes while a finger is on the page floats out of the layout, and the check
  measures the button before and during a press.
- **The stand-in for `tailscale serve` stalled a live run (2026-10-19)**: it did each TLS handshake
  in its one accept loop, so a browser's speculative connection that never finished its handshake
  held up every connection after it, and the phone's page never connected (1 run in 9). Guard:
  the handshake happens in each connection's own thread (`do_handshake_on_connect=False`); a
  harness failure is diagnosed before it is retried.
- **The phone's page had called a laptop-only route since decision 12**: `/api/voice/model` on every
  load, refused with a 403 that only a browser's console showed; decision 12's live check paired
  and asked from the phone but did not look at its console. Guard: the phone's live check fails on
  any console error, and lists every request the phone made.
- **The first record of U4 claimed figures on AC that were never measured (2026-10-19)**:
  decision 15's "under 1% on AC" and 4.17's "on AC an earlier, slower version took 0.4 ms". Every
  timing of the corner's renderer the session printed was on battery. Found while checking the
  records before the pull request, against the session's own printed output. Guard: a figure goes
  into a record only from printed output that shows its power state, and a record names the
  figures that were not measured.
- **The browser checks never opened ⋯ (2026-10-19)**: Speak replies came back there (4.18) checked
  live at one size, and its row was squeezed at every size. A check that only asked for a 44 px
  row passed it. Found by the next check, which looked at the screenshots. Guard: the options
  check opens ⋯ at the five sizes and compares each row's box, name and span with its
  neighbours', not only with a minimum.

## 6. What only the owner can do

- **Open it for real**: `vesper ui` in PowerShell, from the folder you want plain file names to
  be read in. It opens your default browser on a one-time address; Enter in the terminal gives
  another; Ctrl+C stops it. Everything so far was checked on a scratch home and in a headless
  browser, never on your store or in your browser profile.
- **Push-to-talk from your phone** (ui-upgrade U5), once this branch is merged and `vesper ui`
  restarted: type `vesper remote voice on` at the laptop (asked first; `vesper remote voice off`
  stops it). Tailscale was seen running on this laptop on 2026-10-19 and remote access is on (read
  as yes/no only), so this switch is the one step left. Tap the phone's microphone button, speak,
  tap again, or hold it while you speak. Only your phone shows whether a held press works there.
- **Talk to it with your own microphone and voice**: the microphone button, then speak. The
  browser asks once for the microphone (kept for port 47613). Only your room, your microphone and
  your voice can say whether the page hears you as well as `vesper voice` does: the live check
  used Windows' synthetic voice through Chrome's fake microphone. If it hears you poorly,
  `vesper voice tune` sets the speech level both use.
- **Speak replies** (4.18): under ⋯ by the box, and in Settings. It is off whenever the page
  opens, so tick it each time you want vesper to answer aloud when you talk to it. If you would
  rather it stayed as you left it in this browser, say so: it is a small change, and yours to
  make, because replies said aloud can be heard by anyone in the room.
- **The orb on your own screen** (4.16, 4.17): the page's microphone button and the larger orb while
  you talk; the corner (`vesper ui`; `vesper ui --no-pill` goes without) and `vesper voice`'s pill.
  Everything was photographed in headless Chrome and on this desktop. Your display, your eyes and
  your battery are the judges: the corner draws 10 frames a second while it moves, which measured
  about 2% of a core on battery.
- **The page on your phone** (4.14): the menu as a sheet, a view filling the screen, the
  keyboard's room. Measured in emulation only; your phone is the test.
- **Approving a trigger's proposal from the page** is deferred (4.7). If a trigger is ever
  promoted to CONFIRM and approving from the page is wanted, say so: it means one shared approve
  function that `vesper triggers approve` and the page both call.
- **Merging `ui-upgrade`**: its pull request against `main` is yours to merge. A merged pull
  request reaches `vesper ui` only after `git pull` in the main folder and a restart of the page.

## 7. What comes next

The owner's requests on `ui-upgrade` are built: one menu with the palette and Settings, the page
on a phone, the orb after the owner's picture on the page, in the corner and in `vesper voice`'s
pill, push-to-talk from the phone, and Speak replies back by the box. Open, in order of value:

1. **The owner's own session**: push-to-talk from their phone (a held press on iOS especially),
   the page's layout on their phone, the orb on their screen, replies spoken in their room.
2. **Merging the pull request** (6).
3. **A real phone's numbers**: push-to-talk over a real tailnet (every figure here went through a
   stand-in for `tailscale serve` on this laptop), and the light sky's and the orb's cost on the
   phone itself.
4. **Speak replies remembered per browser** (6), if the owner wants it.
5. **Approve from the page** (6), if a trigger is promoted to CONFIRM.

## 8. Start a new session from this file

Paste this to begin:

> You are continuing vesper's local web front end, branch `ui-upgrade` of the vesper
> repository on the owner's laptop (GitHub `eswaroy/vesper`; `ui-frontend` holds the first six
> deliverables, `ui-polish` the 2026-10-08 refinements, `ui-upgrade` the 2026-10-19 menu, phone
> layout, orb and push-to-talk). Read `CLAUDE.md` in full, load `vesper-guardrails`, then read
> `documents/ui-frontend-decision.md` and `documents/ui-frontend-state-of-the-build.md` (this
> file) before touching anything.
> **PowerShell behaviour must not change**: re-run the parity check of section 2 on a fresh
> scratch home after every commit. Never edit `cli/main.py`'s dispatch, `cli/shell.py`,
> `cli/overlay.py` or `cli/indicator.py`'s `Indicator` without asking the owner (they said yes
> once, on 2026-10-19, for the orb).
> The page is 127.0.0.1 only; never bind elsewhere. The phone reaches it only through the owner's
> own `tailscale serve`. Never make anything that loosens safety easier than typing it at a
> terminal: enabling or promoting a trigger, remote access, the phone's microphone, the owner
> check, Google sign-in. Never add a "remember this confirmation". Never use the browser's speech
> recognition or synthesis.
> Commit only as `eswaroy <rangaeswar890@gmail.com>`, with explicit paths, each commit ending with
> the `Co-Authored-By:` trailer of the model doing the work. Never stage the owner's five untracked
> items: `capabilities_improvements.txt`, `cap's and their (commands)`, `run.txt`, `commands.txt`
> and `wakeupword/`.
> Tests of the page are `tests/test_ui_*.py`, `tests/test_remote.py` and `tests/test_orbart.py`.
> A browser check is headless Chrome with a throwaway profile, driven through the DevTools
> protocol, against a scratch home; the phone goes through a stand-in for `tailscale serve`
> (4.15). The corner's checks show a window on the real desktop (4.17).
> Check every date against `date`.
