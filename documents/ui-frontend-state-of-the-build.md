# The local web front end — state of the build

*The running handover for branch `ui-frontend`, started 2026-10-04 (checked against the system
clock) from `origin/main` at `ab39439` (the merge of `phase-6`, PR #28). Why this work exists,
what it pulls forward from Phase 10 and what it does not: `documents/ui-frontend-decision.md`.*

## 1. State

| Deliverable | State | Commit |
|---|---|---|
| 0. Decision record and inventory | done | `d5fc9fa` |
| 1. Entry points `ui` and `ui_voice`, their surfaces, every list of a person's entry points | done | `d17873b` |
| 2. The server, `vesper ui`, the session thread, the display-driven renderer | done | `0124108` |
| 3. The motion page (spiral, prompt box), measured frame rate | done | `0baa0d9` |
| 4. The colon commands' views: undo, why, ratings, briefing, models, gaps, jobs, triggers | done | `5a83390` |
| 5. Voice through the page | done | (this commit) |
| 6. Compare and `:ask` | | |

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

## 5. Mistakes and the guard each now has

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
- **A live voice run seemed to stop after the question**: it had not. The page's curly quotes,
  printed in the console's cp1252, are not UTF-8, and `grep` then treated the rest of the output
  as binary and printed nothing more. Guard: `grep -a` on any output that holds the page's text.
- **A shared class name broke the header** (`.bar` for both the header and a progress bar),
  found only by looking at the page in a browser, not by any unit test. Guard: the end-to-end
  browser run (section 4.4) is part of each page deliverable's check.

## 6. What only the owner can do

- **Open it for real**: `vesper ui` in PowerShell, from the folder you want plain file names to
  be read in. It opens your default browser on a one-time address; Enter in the terminal gives
  another; Ctrl+C stops it. Everything so far was checked on a scratch home and in a headless
  browser, never on your store or in your browser profile.
- **Talk to it with your own microphone and voice**: the microphone button, then speak. The
  browser asks once for the microphone (kept for port 47613). Only your room, your microphone and
  your voice can say whether the page hears you as well as `vesper voice` does: the live check
  used Windows' synthetic voice through Chrome's fake microphone. If it hears you poorly,
  `vesper voice tune` sets the speech level both use.

## 7. What comes next

Deliverable 6: `:ask` and `:compare` in the page (the last two colon commands), then a review
of the whole branch and the closing handover.
