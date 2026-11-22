# A local web front end — decision record

*2026-10-04 (checked against the system clock). The owner's explicit request, made in writing
at the start of the `ui-frontend` work. This record says what is pulled forward, what is not,
and why each design choice was made. The running handover is
`documents/ui-frontend-state-of-the-build.md`.*

## The decision

The owner asked for **a local web front end for vesper**: a motion interface (a dark page with
an animated spiral of light), a prompt box anchored at the bottom for typed requests, voice
input from the same place, and everything vesper can do reachable from it: every capability,
the confirmation gate, undo, the trace explorer, ratings, the briefing, model comparison, the
job queue and the trigger kill switch. **PowerShell use of vesper does not change**: the UI is
one more front door, built the way every front door has been: its own `entry_point`, the same
`run_request`.

### It is out of sequence, on purpose

The plan (`documents/personal-ai-layer-complete-plan.md`, section 36) places a web front end
nowhere before **Phase 10, months 11-12**: "Phone access: FastAPI + Tailscale, **read-only** +
job queueing" (also section 34, Category C). The project is at the end of Phase 6 (tool coverage
measured, 14.4%; `documents/phase-6-state-of-the-build.md`); Phase 7 is next.

This pulls forward, from Phase 10's line, **only a local web page**, and makes it **read-write**,
not read-only: it submits requests, answers the confirmation gate, undoes, cancels jobs and
pauses triggers. The owner has pulled work forward before, each time with a written record: the
local model rung (2026-10-03), the "make it feel like Jarvis" list (2026-10-03), past
conversations searchable (2026-10-04), and papers, repositories and the battery (2026-10-04).

### What stays deferred, explicitly

So that no later session mistakes this for Phase 10's deliverable:

| Not in scope | Why |
|---|---|
| **Phone, remote or LAN access; Tailscale** | This is a *local* UI. The server binds **127.0.0.1 only**, has no host setting, and refuses every other address. Reaching vesper from another device is Phase 10's separate decision, with its own threat model (another device, a network path, an account). Nothing here makes that easier, and nothing here is that. **2026-10-18: built, off until the owner switches it on, as decision 12 below** (the owner's own phone, through their own `tailscale serve`; the socket still 127.0.0.1 only; LAN access still never) |
| FastAPI | The plan names it for `api/server.py`; it is not used (decision 1 below) |
| Enabling, disabling, promoting or demoting a trigger from the UI | Today each is one typed command with no prompt, so any button would be at least as easy, against the owner's rule that enabling must never get easier by accident. The UI lists triggers and shows the exact command to type. **Since 2026-10-10 the words reach them** ("enable the downloads trigger", typed or said on the page or anywhere: the `triggers.*` capabilities, the owner's request), and stay no easier than the command: every one asks first, a promotion with a typed yes only. Still no button |
| A browser file picker | Browsers hide real paths from a page (`C:\fakepath\...`); a server-side folder browser would be a new read surface. Files are named in words, as at every other front door |
| `--yes` (pre-approval) from the UI | The page can always ask; pre-approval exists for scripts. With no `--yes`, nothing the UI starts is pre-approved |
| Any "remember this confirmation" | Invariant 6. Never for IRREVERSIBLE or ALWAYS_CONFIRM; the UI has none at all |
| The browser's own speech recognition or speech synthesis | `webkitSpeechRecognition` sends audio to a cloud service by design; Edge's "Online (Natural)" `speechSynthesis` voices send the text. Both would silently break "audio is never stored or sent" |

### Where it sits against the guardrails

It adds **no capability, no model call and no routing rule for typed requests**: it is a front
door (plan section 0.6, principle 1: "no surface has powers another lacks"). So it needs no gap
evidence, but it does need what every front door needs: its own traced entry point (invariant
1), tests that a request through it reaches the same resolution, gate and execution a CLI
request does (2, 4), measurement of its own latency and frame rate (8), and `vesper eval`
identical before and after (the golden set is typed and goes through no front door).

The one change to request handling is for the **new spoken entry point only**: a request heard
through the page is always read by the interpreter when the rules do not dispatch, exactly as
`vesper voice` requests are (speech is loose). Typed requests, and every existing entry point,
are decided exactly as before.

## Architecture decisions (deliverable order: these are made before any code)

### 1. The server: the standard library, not a framework

`http.server.ThreadingHTTPServer`, the same module the trigger webhook already uses (and for
the same reason: "FastAPI is not installed and one endpoint does not need it"). Server-to-page
streaming (a model's answer as it arrives, the gate's questions, job progress, what voice
heard) uses **one long-lived HTTP response of JSON lines**, the Server-Sent Events idea read with
`fetch` (as built: the browser's `EventSource` cannot send the token header, decision 5).
Page-to-server traffic (a request, an answer, a click, audio) is ordinary `POST`.

| Option | Verdict |
|---|---|
| **stdlib HTTP + a streamed response of JSON lines + POST** (chosen) | Zero new dependencies; every part is a few dozen lines that the tests drive directly; the same posture as the webhook. Least powerful sufficient technology (invariant 3) |
| stdlib HTTP + a hand-written WebSocket | Framing, masking and close handling are security-relevant code to own, for no capability a streamed response + POST lacks here |
| `websockets` | One small dependency; useful only for audio upload, which loopback POSTs handle (measured) |
| uvicorn + Starlette or FastAPI | Several packages and an async runtime for one page on one machine |

The page and its scripts are **files in the package** (`src/vesper/api/static/`), served from
disk with no template engine and **no external asset**: no CDN, no web font. The page works
offline and makes no request anywhere but 127.0.0.1.

### 2. One session, one thread: the tray's architecture, extended

`cli/overlay.RequestRunner` is "the one thread that owns the session and runs every request,
one at a time" (SQLite connections never cross threads). `vesper ui` starts **that runner**,
through a subclass in `api/` that adds one thing: running any function on the session's
thread, so undo, ratings and the explorer use the same session the requests do. **No line of
`overlay.py` or `tray.py` changes**: the tray keeps exactly the code it has. HTTP handler
threads only parse, check, and hand work over; they read only stores that open a connection per
call (`JobStore`, `TriggerStore`).

`vesper ui` starts the **job pool** (a queued request from the page needs a worker) but **not
the trigger bus**: nothing prevents two processes from running two buses, which would fire every
event twice, and the shell and the tray already run it.

### 3. Two new entry points and their surfaces

| Entry point | What | Surface (`safety/confirm.SURFACES`) |
|---|---|---|
| `ui` | a request typed in the page | `WINDOW`, reused: someone is at the page and sees the full plan; Go ahead or No. Its fields fit exactly (can ask; may confirm what always asks, as the hotkey window and the terminal may; typed, so not every dispatch asks) |
| `ui_voice` | a request spoken into the page | **`HEARD`, new** (the owner's choice, 2026-10-04): can ask; **may not confirm IRREVERSIBLE or ALWAYS_CONFIRM** (declined `not_by_voice`, as for `voice`); **every dispatch asks**, with the heard words and the full plan on screen. The answer is a click, not a spoken yes, so nothing is read aloud to be confirmed. A declined "always" request gets one click that puts the heard words in the text box, to be sent typed |

`Surface` gains one field, `heard` (the words were transcribed, not typed): true for `SPOKEN`
and `HEARD`. It decides whether the interpreter always reads an undispatched request. What
`voice` does is unchanged, and `SPOKEN_ENTRY_POINTS` (answers read aloud, questions spoken)
stays `{"voice"}`.

Every list of "where a person makes a request" gains both: `eval/holdout.PERSON` and its
`typed`/`spoken` sources (it only matters if a slice is ever drawn again: an existing slice is
never redrawn), `eval/metrics.PERSON` (tool coverage counts them), and
`memory/corpus/conversations.LIVE_ENTRY_POINTS` (past-conversation recall finds them).
`cli/ask.latest_by_you` (what `vesper rate` with no id rates) is **left alone**: it does not
include `hotkey` either, and widening it would change what `vesper rate good` does in
PowerShell. The page rates a specific trace by its id instead.

### 4. Voice: captured in the page, heard on this machine

- The page asks for the microphone (allowed: `http://127.0.0.1` is a secure context), turns its
  samples into **16 kHz mono 16-bit PCM** in an AudioWorklet, and posts them in small blocks
  **to 127.0.0.1 only**. The browser's echo cancellation, noise suppression and gain are turned
  off, so the server hears what `vesper voice` was tuned on.
- The server feeds them, in memory, to **the existing pipeline**: the utterance segmentation
  and tuned speech level (`core/voice.utterance`), faster-whisper (`core/speech.Transcriber`),
  the conversation's rules (control phrases, "okay" is not a request, `core/conversation.py`)
  and its `TaskRunner` with one worker, whose steps run on the session thread, the tray's
  pattern. Audio is held only until it is transcribed, never written, never sent.
- **The click is the wake word.** The microphone streams only while the button is on, and the
  conversation turns it off when it goes to sleep (two quiet minutes, or "go to sleep"). No
  wake-word model runs for the page.
- Replies appear on the page; speaking them aloud is a switch, and goes only through Windows'
  local SAPI voice (`core/speech.Speaker`), never the browser's.

### 5. Security

- **Bound to 127.0.0.1**, always; no host option. **Port 47613 by default** (changed while
  building voice, deliverable 5: a browser keeps a page's microphone permission per origin, and
  an origin includes its port, so a new port each run would ask for the microphone each run);
  taken by something else, a port the system picks, said in the terminal; `--port` to choose.
  The token is still new each run, so a fixed port gives an old address nothing.
- **A one-time launch code** in the fragment of the address `vesper ui` opens (a fragment is
  never sent to any server and never appears in a `Referer`). The page trades it once for the
  run's token, then the code is spent. A launch address left in browser history (which a
  browser may sync to its vendor) is useless: spent, and the port and token die with the run.
  Enter in the `vesper ui` terminal gives another one-time address.
- **The token travels in a header, not a cookie** (corrected while building, 2026-10-04: the
  first draft of this record said a `SameSite=Strict` cookie). Cookies on 127.0.0.1 are shared
  by **every port**, so any other local server the browser visited would be sent it; a header is
  sent only by the page's own script. The page keeps the token in its tab's session storage
  (gone with the tab, useless once the run ends). A header is also something a page on another
  site cannot send without a preflight, which this server never answers.
- Every call is checked in constant time against the token; the `Host` header must be exactly
  `127.0.0.1:<port>` (DNS rebinding) and any `Origin` or `Sec-Fetch-Site` must be the page's
  own. The page's own files need no token (they hold nothing secret).
- A strict Content-Security-Policy (`default-src 'self'`, no inline script, no frames), and no
  logging: the server writes no request text anywhere but the encrypted trace store.
- **No shortcut past a gate.** Requests go through `run_request` with the page's own confirm
  and chooser; the sensitivity gate, egress gate, confirmation gate, undo journal and cost
  governor are the same objects every front door uses.

### 6. Off the always-run path

The server is a front end: its work happens before stage 1 (receiving the words) and after
stage 16 (showing the result). It is explicitly **off invariant 5's 50 ms path**, and says so in
its docstring. Its own cost is measured instead: browser to server to `run_request` and back.

## The inventory: everything the UI must reach, and how

### Capabilities (50, from `vesper capabilities check` on `ab39439`)

The page has **no per-capability form**. A request is its words, as at every other front door,
and the rules (and, where a spec opts in, the extractor) fill the parameters; a form would be a
second way to set parameters that bypasses them. So what each capability "needs" from the UI is
what it needs everywhere: the gate shown exactly, its questions put on screen, and its result
rendered by the `display` its output schema declares. 42 are reachable by a request; 8 are
step-only (reachable only inside a composite, whose mid-chain gate the page shows).

| Capability | Class | Gate (side effects, confirmation) | What the words must give | Result shown as |
|---|---|---|---|---|
| `app.allow` | ACTION | FILESYSTEM_WRITE, CONFIRM | an installed application | fields |
| `app.forget` | ACTION | FILESYSTEM_WRITE, CONFIRM | an installed application | fields |
| `app.open` | ACTION | APP_STATE, CONFIRM, cannot be undone | an application and/or an existing file | `opened`, `skipped` |
| `docx.append_text` | ACTION | FILESYSTEM_WRITE, CONFIRM | an existing .docx, the text | `changes`, `skipped` |
| `docx.replace_text` | ACTION | FILESYSTEM_WRITE, CONFIRM | an existing .docx, find, replace | `changes`, `skipped` |
| `fs.make_folder` | ACTION | FILESYSTEM_WRITE, CONFIRM | a new folder path | `changes`, `skipped` |
| `fs.organise` | ACTION | FILESYSTEM_WRITE, CONFIRM | a folder, how to group | `changes`, `skipped` |
| `fs.write_files` | ACTION, step | FILESYSTEM_WRITE, CONFIRM (mid-chain) | from `project.scaffold_docs` | `changes`, `skipped` |
| `fs.write_text` | ACTION | FILESYSTEM_WRITE, CONFIRM | a new file path, the text | `changes`, `skipped` |
| `gh.clone` | ACTION, job | FILESYSTEM_WRITE, CONFIRM, network | owner/name, a folder | `changes` (job: progress, cancel) |
| `office.new_document` | ACTION | APP_STATE, CONFIRM, cannot be undone | Word, Excel or PowerPoint | `acted` |
| `paper.download` | ACTION | FILESYSTEM_WRITE, CONFIRM, network | an arXiv id or PDF address, a folder | `changes` |
| `pdf.index_and_rename` | ACTION | FILESYSTEM_WRITE, CONFIRM | an existing PDF | `changes`, fields |
| `social.post_bluesky` | ACTION | **IRREVERSIBLE, ALWAYS_CONFIRM**, network, two secrets | the exact post text | `posted` |
| `ui.act` | ACTION, step | APP_STATE, CONFIRM | from the interpreter's screen plan | `acted` |
| `ui.click` | ACTION | APP_STATE, CONFIRM, cannot be undone | a named control | `acted` |
| `ui.type_text` | ACTION | APP_STATE, CONFIRM, cannot be undone | the text to type | `acted` |
| `xlsx.create` | ACTION | FILESYSTEM_WRITE, CONFIRM | a new .xlsx path | `changes` |
| `xlsx.set_cell` | ACTION | FILESYSTEM_WRITE, CONFIRM | a workbook, cell, value | `changes` |
| `deck.compose` | COMPOSITE | FILESYSTEM_WRITE, network | a topic | file, fields |
| `doc.compose` | COMPOSITE | FILESYSTEM_WRITE, network | a topic, "word"/".docx" | file, fields |
| `notes.compose` | COMPOSITE | FILESYSTEM_WRITE, network | a paper | file, `paragraph` |
| `project.scaffold_docs` | COMPOSITE | FILESYSTEM_WRITE, CONFIRM, network; ACTION step asks mid-chain | the working folder | `changes`, `skipped` |
| `image.ask` | MODEL | NETWORK, CONFIRM every time (the image is shown by name, size, destination) | an existing image file, the question | `paragraph` |
| `model.compose_document` | MODEL, step | NETWORK | from `doc.compose` | (inside the composite) |
| `model.compose_project_docs` | MODEL, step | NETWORK | from `project.scaffold_docs` | (inside the composite) |
| `model.compose_slides` | MODEL, step | NETWORK | from `deck.compose` | (inside the composite) |
| `model.teach_paper` | MODEL, step | NETWORK | from `notes.compose` | (inside the composite) |
| `arxiv.search` | TOOL | NETWORK | the words to search | `results` |
| `calendar.agenda` | TOOL | FILESYSTEM_READ | a day | `events` |
| `code.context_bundle` | TOOL | FILESYSTEM_WRITE (run folder) | the working folder | file, fields |
| `code.outline` | TOOL, step | FILESYSTEM_WRITE (run folder) | from `project.scaffold_docs` | (inside the composite) |
| `corpus.reindex` | TOOL | FILESYSTEM_READ | (none) | `paragraph`, fields |
| `doc.convert` | TOOL | FILESYSTEM_WRITE (run folder) | a file, a target format | file, fields |
| `docx.create_from_markdown` | TOOL | FILESYSTEM_WRITE (run folder) | the markdown | file, fields |
| `env.diagnose_error` | TOOL | FILESYSTEM_READ | the error text | `paragraph`, `statements`, `commands` |
| `fs.search` | TOOL | FILESYSTEM_READ | a term, a folder | `files`, `lines` |
| `gh.repo_info` | TOOL | NETWORK | owner/name | fields |
| `gh.search_repos` | TOOL | NETWORK | the words to search | `results` |
| `hf.download` | TOOL, job | FILESYSTEM_WRITE, CONFIRM, network | owner/name | file, fields (job: progress, cancel) |
| `hf.model_info` | TOOL | NETWORK | owner/name | fields |
| `hf.search` | TOOL | NETWORK | the words to search | `results` |
| `memory.remember` | TOOL | FILESYSTEM_READ | "remember that ..." | `paragraph` |
| `paper.fetch` | TOOL | FILESYSTEM_WRITE (run folder), network | an arXiv id or PDF address | files, `sections` |
| `pdf.extract_text` | TOOL | FILESYSTEM_WRITE (run folder) | an existing PDF | file, fields |
| `pptx.create_from_markdown` | TOOL | FILESYSTEM_WRITE (run folder) | the markdown | file, fields |
| `system.power_status` | TOOL | NONE | (none) | `paragraph`, fields |
| `text.diff_and_merge` | TOOL | FILESYSTEM_WRITE (run folder) | two (or three) files | file, fields |
| `web.fetch_clean` | TOOL | FILESYSTEM_WRITE (run folder), network | a web address | file, fields |
| `xlsx.read` | TOOL | FILESYSTEM_READ | a workbook (sheet, range) | `grid` |

Beyond capabilities, every **request outcome** the CLI reports gets a view: a model's streamed
answer (with which model answered, from the cache, or from the owner's files with its excerpts),
the interpreter's own sentence, a question (`needs_input`), the top three (`ambiguous`), "nothing
here does that" with the near misses and the wish-list note, `unavailable`, `blocked` (what
would have been sent), a dry run's full plan, `declined`, `failed`, `nothing_to_do`, `queued`.

### The output displays (15, `capabilities/spec.SCHEMA_DISPLAYS`): one component each

`cli/request._print_displayed` renders one form per value; the page has exactly one component
per value, chosen by the field's declared `display`, never by capability id.

| `display` | Terminal | Page |
|---|---|---|
| `results` | numbered title, detail, link | a list of cards; the link opens in a new tab only when clicked |
| `paragraph` | wrapped text | a paragraph |
| `statements` | "What is true on this machine" bullets | a bullet list |
| `commands` | "What would fix it (nothing here has been run)" | code blocks with a copy button, never run |
| `changes` | "Changed (N; vesper undo puts them back)" | the changes, grouped by folder, with an Undo action |
| `skipped` | "Not changed (N)" | target and reason |
| `hidden` | not shown | not shown |
| `files` | "Files named like it" | paths with copy buttons |
| `lines` | "Lines that mention it" | path:line and the line |
| `sections` | indented titles with page and words | an indented outline |
| `opened` | "Opened (close the program yourself)" | the same, with the honest undo line |
| `grid` | a fixed-width table | a real table |
| `posted` | "Posted publicly (cannot be taken back)" | the post and its link, with the same warning |
| `acted` | "Done in the app (vesper cannot take this back)" | the same |
| `events` | one line per event | a day-grouped agenda |

A field with no `display` is shown as `name: value`, as the terminal does; a `type: file` field
is a path with a copy button (the page never opens files: that is `app.open`'s job, behind its
gate).

### The prompt's colon commands (`cli/shell.py`)

| Command | In the UI | How |
|---|---|---|
| `:undo`, `:undo list`, `:undo N` | yes | an Undo panel: the numbered list, the exact changes, the warning when a later request touched the same files, and a confirmation before anything is put back; typing `:undo ...` in the box works too |
| `:gaps` | yes, on demand only | the wish list, rendered as `vesper gaps` renders it; never loaded unasked (it shows request text) |
| `:good`, `:bad` | yes | a rating on each answer, for **that** trace (not "the last") |
| `:why [id]` | yes | a Why panel showing `memory/explorer.explain` for the trace: stored columns only, never a recomputation |
| `:ask <question>` | yes | typed in the box: `orchestrator.ask` with the shell's provider order, policy and shadow runner, streamed into a turn |
| `:models` | yes | which models vesper can use and whether each key is stored (names only, never values) |
| `:compare <question>` | yes | blind answers in random order, the pick recorded exactly as the shell records it |
| `:briefing` | yes | shown once when the page opens (as the shell and tray do) and on demand |
| `:help` | yes | a help panel |
| `:exit` | no | closing the tab; Ctrl+C in the terminal stops `vesper ui` |

### Other `vesper` commands

| Command | In the UI | Why |
|---|---|---|
| `run` / a bare request | yes | the prompt box, with switches for `--dry-run`, `--fresh`, `--offline` and a typed `--out` folder; never `--yes` |
| `ask`, `rate`, `briefing`, `trace` (one trace), `undo`, `models`, `compare`, `gaps` | yes | as the colon commands above |
| `jobs` | yes | the queue: state, progress, and cancel, which reaches the real job (`JobStore.cancel`; a running job's `should_stop`, polled by the worker and the sandbox) |
| `triggers` (list, show, runs) | yes, read-only | each trigger's state and recent runs |
| `triggers pause` / `resume` | yes | a switch: the same kill-switch file, as the tray menu does (reversible) |
| `triggers approve RUN` | **deferred** (decided while building, deliverable 4) | the page lists each waiting proposal with the exact command to type. Approving from the page would mean a second copy of `cli/triggers._approve`, which lives inside a PowerShell command this work does not change; and no trigger is at CONFIRM today, so nothing proposes anything yet |
| `triggers enable/disable/promote/demote/run/schedule-command` | **no** | the owner's decision at a terminal; the page shows the command to type |
| `cost`, `usage`, `metrics` | yes, read-only (built in deliverable 6) | the Reports view: each command as typed with no options (its arguments built by its own `register`), counts only; `metrics --record` is never run from the page |
| `health` | `--list` only, read-only (deliverable 6) | the Reports view shows what is set aside; running the smoke tests runs capabilities: a terminal command |
| `memory` | "what do you remember" works as a request; forgetting a fact: no | deletion stays at the terminal |
| `secrets` | **no** | a credential is never typed into a browser |
| `purge`, `forget`, `store`, `import` | **no** | data lifecycle and keys: the owner's terminal |
| `eval`, `replay`, `holdout`, `analyze`, `triage`, `cache`, `capabilities` | **no** | measurement instruments; the held-out slice is never shown in any UI |
| `corpus`, `conversations`, `calendar`, `ocr`, `office` | **no** | configuration and indexing: owner decisions at a terminal |
| `voice` (setup, check, tune, bench), `tray`, `shell` | **no** | other front doors and their setup |

### The job queue and the trigger bus

- **Jobs**: every job's state, progress (`progress.json` through the worker's heartbeat) and
  age; cancel for pending and running jobs; the trace link when one ends. The page's own queued
  requests appear as they are confirmed.
- **Triggers**: the kill switch (`data/triggers/PAUSED`); each trigger's source, enabled,
  autonomy and last run; recent runs. Enabling stays at the terminal (above).

### Voice control phrases (`core/conversation.control_of`)

All work in the page's voice mode, by the same rules: "wait / hold on / pause" (hold the newest
task after its current step), "continue / resume", "cancel / stop / never mind", "what are you
doing / status", "go to sleep / stop listening" (which also turns the microphone off), "give
me a briefing / what did I miss", and "... all / everything" for every task. Each task also
gets Pause, Resume and Cancel buttons. "Okay" and "thanks" start nothing.

## Decisions made under the owner's delegation

Recorded as mine, not the owner's: the standard-library server (1); the subclass that leaves
`overlay.py` untouched (2); no trigger bus in `vesper ui` (2); reusing `WINDOW` for `ui` (3);
the `heard` field (3); leaving `latest_by_you` alone (3); no wake word for the page and the
click as the wake (4); turning off the browser's audio processing (4); the one-time launch code
and the header token (5); no trigger enabling, no file picker, no `--yes`, no browser speech
(deferred table). **The owner's own answers (2026-10-04)**: voice through the page uses a new
surface, every dispatch asked on screen and "always" requests declined (`HEARD`); the command is
`vesper ui`, a subcommand, accepting that an unquoted `vesper ui <words>` stops being a request
(0 of 359 live requests began with "ui").

## Refinements on branch `ui-polish` (2026-10-08, the owner's three-part brief)

Three refinements to the built page, not a rebuild; each is a deliverable of its own, measured
before it was called done. The branch starts from `origin/main` at `708b2ab` (which held only
deliverables 0-2 of this work, PR #29) and first merges `origin/ui-frontend` (deliverables 3-6)
and `origin/local-models` at `8943da4` (the selectable-model contract, agreed with that
session; not on `main` yet).

### 7. A model picker in the prompt box

A list beside the text box: **Automatic** (no pick: vesper's own order, exactly as before) or
one of the models `core/model_registry.selectable` returns. The contract is the local-models
session's (its decision record, decision 3), agreed by message before either side wrote code:

- **The list is the server's**, `GET /api/model-choices` (`views.model_choices`:
  `selectable(has_secret=vault.has, offline=network.offline_now())`, no network, no model
  loaded), read when the page opens and again whenever the picker is about to be used (pointer
  over it, focus, the window refocused), so a newly pinned model, a key just stored or a lost
  network shows without a reload. **The page names no model** (tested): a new local model
  appears with nothing to edit here. An unavailable one is listed, disabled, with its reason.
- **The pick travels in the request**: `POST /api/request {..., model}`. `App.submit` keeps it
  only if it is an id `selectable()` knows (else 400, nothing runs) and passes it as
  `run_in_session(..., model=)`; "automatic" or nothing is no pick. **Whether the pick can
  answer this request is the request path's to say, traced**: the egress gate is unchanged (a
  hosted pick for a personal request ends `blocked` and says so), offline a hosted pick is
  refused, and the pick narrows only who writes a model's answer (no fallback, never cached);
  tools, the gate and the interpreter are untouched. `decision_detail.model_choice` records it.
- **It stays until changed**, because it is always in view (the warm colour marks a pick) and a
  turn made with it says "your pick: ...". Kept for the tab (`sessionStorage`), not across
  browsers. Why not one question only: the owner's words were "choose which model answers a
  specific question"; resetting after each question would make asking a model several things in
  a row a click per question, and a forgotten pick fails safe (the gate still decides what
  leaves, and the footer names the model that answered).
- **Spoken requests follow the same picker** (`ui_voice` is a pickable entry point): the page
  tells the server its pick (`POST /api/voice/model`) on load and on every change, and
  `App.run_heard` passes it. One server, one spoken pick: with two pages open, the last one to
  change it decides.
- **Not reached by the pick**: the corner pill's quick box (decision 8; vesper's own order),
  `:ask` and `:compare` (the terminal's own commands, unchanged).

### 8. The corner pill and its quick box

A page cannot float above other applications, and once vesper has acted in one, the tab is out
of sight. So `vesper ui` shows a **native pill** (`cli/pill.py`), the same kind of window as
`vesper voice`'s indicator (`cli/indicator.py`, **unchanged**: the new module reads only its
colours): Tk, always on top, **never activated** (`WS_EX_NOACTIVATE`, so clicks and keys stay
with the person's application), bottom-right, one pill-height above where the voice indicator
sits, draggable. It says Ready / Listening (the page's microphone) / Working: <words> / a
question waiting (red, the plan in a few words) / what just finished.

- **It is a listener on the page's own event stream** (`EventHub.subscribe`): no second
  pipeline. It therefore counts as somebody there to ask, which it is.
- **Clicking it opens the quick box**: a line to type in. On Enter it **gives the keyboard back
  to the application that was in front before sending** (that is what `ui.click`, `ui.type_text`
  and the screen route act on), then calls `App.submit({"text": ...}, entry_point="ui")`: the
  page's own call, the same session thread, `run_request`, gate and trace. Colon commands stay
  on the page.
- **A question is answered exactly as on the page**: the box shows the gate's plan row for row
  (`question_view` mirrors `app.js`'s sheet, the same values sent), with the page's buttons, in
  a window that is never activated, so the application stays in front while the person decides.
  The answer goes to `EventHub.answer`; the first window to answer settles it and the other's
  copy closes. Only an explicit "Go ahead" approves: there is no keyboard shortcut for it. A
  `compare` question (blind answers) is left to the page.
- **Same entry point, `ui`**: the box is the same surface (a window on this machine that may
  confirm what always asks). A separate entry point would mean a new `SURFACES` row and every
  list of a person's entry points for what is, to the gate, the same surface; the cost is that
  the trace cannot tell the box from the page.
- **On by default, `vesper ui --no-pill` to go without**; if Tk cannot start, the page carries on
  and says so. `vesper ui` runs it on the main thread (Tk's); Ctrl+C closes the pill, then stops
  the server. **Enter is polled on a side thread, never read with a blocking call** (measured: a
  thread still blocked reading the console at shutdown crashed `vesper ui` on its way out);
  `--no-pill` keeps the old loop exactly.

### 9. The sky's colours, sizes and motion (matched to the owner's reference picture)

The owner pasted a reference picture (2026-10-08): a two-armed spiral of light on a near-black
sky. Each arm is a strand of glowing beads, blue-white with white centres and about a quarter of
them peach, with small blue and orange specks scattered around the strand; a warm-white core;
fixed stars over the rest of the screen; a soft bloom. `spiral.js` was redrawn to it, side by
side at the same size, and by measurement where an eye can be fooled (handover 4.11):

- **The shape**: two arms of a logarithmic spiral (pitch 0.21, about 2¼ turns from core to
  rim), a round galaxy whose radius is half the screen's shorter side, a little above centre (the
  outer arms run off the edge, as the reference's top arm does). Beads on
  the arm's middle line; specks scattered about three times wider; the arms fade a little to
  their tips; a soft haze of light along each arm and around the core.
- **The look of a star**: a round disc of its colour with a soft rim, a white centre when it is
  bright, and a glow around it. The first attempts drew a gaussian, whose visible part is a
  quarter of its sprite: stars read too small, and the glows that made them bigger ran together
  into white.
- **The palette**: specks blue `[0.35, 0.68, 1.0]` and orange `[1.0, 0.47, 0.18]` (about two in
  five orange), beads blue-white `[0.45, 0.72, 1.0]` or peach (the orange with a white centre),
  core warm white `[1.0, 0.94, 0.86]`; the page's background `#04070d` with the faintest navy
  (the old purple and amber haze removed: the core's glow is drawn with the stars and turns with
  them).
- **The motion: the arms turn together.** The first sky turned each star at a speed set by its
  radius, as real galaxies do, which winds a spiral into an even disc: photographed, its arms
  were gone 30 seconds after the page opened (handover 4.11). Now the whole spiral turns once in
  160 s as one shape (an angle integrated frame by frame, so speeding up while vesper works never
  jumps it), and each star shimmers and drifts a little on its own. A test keeps any speed per
  radius out.
- **Deliberately not matched**: the reference's broad haze over the whole galaxy (it lights
  about four times the area). The page's text sits over the sky; a bright haze behind it would
  cost the words their contrast.
- **The budget is kept**: 30 frames a second (15 unfocused), no `backdrop-filter`, 5,934 points
  in one draw call (was 20,420), the same CPU within the noise (handover 4.11).

### 10. The sky as a 3D object that rolls with the conversation (the owner, 2026-10-09)

The owner, looking at the redrawn sky: keep its own motion exactly as it is; make it behave like
a 3D shape, rolling over "like a ball, very perfectly" as the conversation scrolls down and back
as it scrolls up; fewer of the fat white-blue dots ("you can decide how many"); and a background
that moves very slowly, like a galaxy travelling through space. Planned, approved by the owner,
then built:

- **A real 3D disc.** Each star has a height above the disc (thin: 0.012-0.03 of the radius);
  the bulge is a ball, so edge-on the core stays round. The spin turns the disc in its own plane
  exactly as before; then the whole disc rolls about the screen's horizontal axis; then a
  perspective projection (the eye 4 radii away): the near side larger, the far side a little
  dimmer (face-on, every star exactly as bright as before).
- **The roll is the scroll position, never time.** Like a ball under the page that rolls as far
  as the text moves: `roll = scrollTop / R`, R the galaxy's radius in CSS pixels (one radian
  per R; a full turn every 2πR, about four screens of conversation). Scrolling down tips the
  near edge up and towards the viewer; scrolling back returns exactly to the same angle; at the
  top of the conversation it is face-on, as before. The drawn angle eases to the scroll in about
  0.3 s, so a wheel's steps glide. `spiral.js` reads only `#transcript`'s `scrollTop`, through a
  passive listener. Edge-on, the disc's stars stack on one line and are dimmed there (to half at
  90°) so the line stays light, not a white bar.
- **Fewer fat dots, decided by count.** Beads 560 to 180, the large ones about 45 to 10, a little
  smaller, with smaller white centres; specks 3,600 to 4,200 carry the arms. Each population now
  has its own seeded stream, so changing one count never moves the others.
- **A background that travels.** The background stars are three depths drifting down and to the
  left, the nearer the faster (about 4 minutes to cross the screen nearest, 17 farthest), wrapping
  out of view, and nudged a little by the scroll in proportion to their depth; four faint deep-
  blue and violet clouds drift with the farthest. All in the same single draw.
- **Kept**: the spin, shimmer and drift of the galaxy's stars, the palette, 30 fps (15
  unfocused), no `backdrop-filter`, one draw call, the 2D fallback (which rolls and drifts the
  same way), a still face-on picture under reduced motion (no roll, no drift).

## The wake word on the page (branch `voice-and-awareness`, 2026-10-10)

### 11. "hey vesper" wakes the page too: a reversal of decision 4, with the owner's yes

*Written before any of its code, on 2026-10-10 (checked against the system clock); the running
handover is `documents/voice-and-awareness-state-of-the-build.md`.*

The owner asked for the same "vesper" / "hey vesper" wake word on the page that `vesper voice`
already has. **This reverses a deliberate choice, not a bug**: decision 4 made the click the wake
word so that the page's microphone captured audio only after an explicit click, and turned
itself off when the conversation went to sleep. A wake word needs the microphone live *before*
anyone speaks to vesper, so the page's privacy posture changes, and it is recorded here as its
own decision.

**What changes about when the microphone is live** (put to the owner in these words):

- A separate switch, **"Listen for hey vesper"**, in the prompt's options beside "Speak
  replies". **Off by default, and off again on every page load**: a reload or a new tab never
  starts the microphone by itself.
- While it is on, the microphone streams **continuously**, in the same 16 kHz 16-bit blocks,
  **to 127.0.0.1 only**, held in memory. The browser's own recording indicator stays lit.
- Going to sleep (two quiet minutes, or "go to sleep") goes back to listening for the wake word
  instead of turning the microphone off. The microphone goes off only when the switch is turned
  off, the tab is closed, or `vesper ui` stops.

**What does not change**: the browser's speech recognition and synthesis are never used; audio is
never written or sent; every spoken dispatch is asked on the page with the heard words (`HEARD`);
what always asks is never run from speech; the mic button still wakes vesper at once with a
click.

**How the wake word is heard: the native pipeline, server-side, never JavaScript.** The pinned,
hash-checked openWakeWord models and `core/voice.WakeWord` (its automatic gain, its threshold:
the owner's tuned one from `vesper voice tune`) score each 80 ms block exactly as they do for a
local microphone, in `core/conversation.Conversation._asleep`, the code `vesper voice` runs.
**Spotting is on, as in `vesper voice`**: a short phrase heard while asleep (3.5 s or less) is
transcribed on this machine to look for "vesper" (the owner's bare "vesper" model scored 0.001
through this laptop's microphone, "hey vesper" 0.995), and is dropped unless it opens with the
wake word: never shown, never kept. Longer talk while asleep is never transcribed.

**The owner's answers (2026-10-10), asked before any of this was built:**

| Question | Options put | The owner's answer |
|---|---|---|
| Continuous listening on the page, as above | yes, as `vesper voice` (wake model and spotting); yes, the wake model only; no, keep the click | **Yes, the same as `vesper voice`** |
| Remember the switch across page loads | no, off on every load (recommended); yes, in this browser | **No: off on every load** |

**The bar it must clear before it is called done** (the native one, re-measured on this new
audio source, because browser-captured audio can differ from a native device even with echo
cancellation, noise suppression and gain off): detection of "vesper" and "hey vesper" through
the page; a false-wake rate through the page; and the always-on cost (CPU of the browser and of
`vesper ui` while listening for the wake word, against the microphone off). The numbers are
recorded below when measured.

**Measured (2026-10-10, battery 57-65%)**: the real `vesper ui` on a scratch home with the owner's
tuned voice settings copied in (threshold 0.15, speech level 60: numbers only), headless Chrome
with a throwaway profile, the switch ticked on the page itself, Chrome's fake microphone playing
SAPI speech. **Synthetic speech through the page's real capture path** (the worklet, the posts,
the server's scorer): the owner's own voice in their own room is theirs to try, and the
handover says how.

| Measure | Result |
|---|---|
| Wake word through the page | **18/18** ("vesper" and "hey vesper"; David, Zira and Hazel; three speaking rates). Each was answered "Yes?", and each "go to sleep" after it went back to listening for the wake word |
| False wakes through the page | **0 in 12.7 minutes** of 160 spoken golden requests with no wake word, spotting on. The highest wake score over the same audio, scored offline, was **0.004** against the owner's 0.15; quiet room 0.002 |
| Where the audio went | every one of the page's requests went to 127.0.0.1 (3,285 audio posts in the long run); no JavaScript exception |
| `vesper ui`'s CPU, listening for the wake word in a quiet room | **8.9% and 14.2% of one core** over two runs, against 0.8-1.1% with the microphone off. This is the wake-word scorer itself: scored offline in the same state, it takes 15-16.5 ms of each 80 ms block (17-20% of a core; the native measurement of 2026-09-27 was 5-6%, in a faster CPU state) |
| While people talk nearby | about **1.4 cores** while speech fills about two thirds of the time: spotting transcribes every short phrase heard while asleep, exactly as `vesper voice` does. This is the cost of the owner's choice of spotting |
| Chrome's own share | not resolvable: 16-28% of a core with or without the microphone, dominated by the sky |
| Battery | **not resolvable here**: Windows' discharge rate read 17-24 W (standard deviation 3-4 W) under everything else running, more than the difference being measured |

**Decisions made under the owner's delegation** (mine, not the owner's):

- **The mic button turns the microphone off entirely.** Pressed while vesper listens to you, it
  turns the microphone off and unticks the switch. Pressed while vesper listens for the wake
  word, it wakes vesper at once. "go to sleep" is how to go back to waiting for the wake word.
  One button, one meaning: off is always one click away.
- **A page that stops posting audio is taken as gone after 15 s** (`api/voice.STALE_S`), and the
  microphone is closed on the server too. Before this, a closed tab left the server's
  conversation waiting forever on audio that never came: `utterance` counts time in frames, and
  no frames arrive. 15 s is far longer than any gap between posts (160 ms) and than any test's
  wait between phrases.
- **Woken by the button, the asleep loop notices at the next frame** (`Conversation._asleep`):
  it returns as soon as the conversation is awake or a task asks something, unless a phrase is
  in progress. The same check means a question asked while `vesper voice` sleeps is listened for
  at once, not after the next phrase.
- **The wake-word models load only when the switch is first turned on**, about 5 s cold, so a
  click-only page never loads them.

**2026-10-18 (branch `page-summary`): the owner found "hey vesper" never woke the page, and asked
for "vesper" alone too.** Two causes, both in the asleep loop the page shares with `vesper voice`
(the record: `documents/conversation-memory.md`, section 6, "The room and the accent"): a steady
noise louder than the tuned speech level made one endless phrase whose wake word was never
checked (0 of 16 wakes under a fan, synthetic), and Whisper without vesper's vocabulary hears an
Indian-English "vesper" as "Whisper", which the wake check refuses. Now the room's own level
decides where speech starts, "whisper" counts in the owner's enrolled voice only, and enrolment
learns how the owner is heard. On the page: the switch reads "Listen for “vesper” or “hey
vesper”", and a wake that did not happen is shown as a "not woken" line in numbers only (a
`wake_miss` event: the wake sound's score, or the voice's score and threshold), never the words.

## The page from the owner's phone (branch `engineer-features`, 2026-10-18)

### 12. Through the owner's own tailnet, off until they switch it on

**The request.** The twelfth of the recommendations the owner asked to have built (2026-10-16,
"finally 10–12"): reach vesper from the phone, "a Telegram bot or a page reachable only over
Tailscale, so you can ask 'status of my training run?' from anywhere and confirm actions on your
phone". The recommendation itself said it needs a security design and the owner's decision. The
design is decided here under the owner's delegation; **switching it on stays theirs**: nothing is
reachable until they install Tailscale, run `tailscale serve`, run `vesper remote on` at a
terminal and pair a phone on the laptop's page.

**The shape.** `vesper ui` still binds **127.0.0.1 only**, with no host setting (decision 5 is
unchanged). The owner's own Tailscale does the network part: `tailscale serve --bg --https=443
http://127.0.0.1:47613` takes HTTPS from devices signed in to their tailnet, with a certificate
for the laptop's tailnet name, and passes each request to 127.0.0.1. Tailscale's own code
(`ipn/ipnlocal/serve.go`, read 2026-10-18) keeps the `Host` the phone asked for, adds
`X-Forwarded-Host`, `X-Forwarded-Proto: https` and `X-Forwarded-For`, **strips any
`Tailscale-User-Login`/`-Name` a client sends and sets them for a device signed in to the
tailnet**, sets none for a tagged device, and marks public Funnel traffic
`Tailscale-Funnel-Request: ?1` with no login. vesper's check (`api/remote.refusal`) is built on
exactly that:

| Lock | What it refuses |
|---|---|
| The switch (`data/remote/settings.json`, written by `vesper remote on`, typed only) | everything addressed to the tailnet name while it is off; a file this code did not write |
| The name | any `Host` but the tailnet name the owner gave (`*.ts.net` only); any `Origin` but `https://` that name; any other `Sec-Fetch-Site`, except the page itself opened from a link (2026-10-24, `remote.opened_from_a_link`: the owner found tapping a link to the page on the phone refused, because the browser marks that navigation cross-site; only a whole-tab navigation to a non-`/api/` path with no `Origin` passes, never a framed or fetched load, a posted form or any call, and the page it opens can do nothing until the phone is paired) |
| HTTPS | anything without `X-Forwarded-Proto: https` |
| Who | anything without the owner's own `Tailscale-User-Login`: another tailnet user, a tagged device, **the public internet through Funnel** (refused by name) |
| The phone's token | a token from a pairing: a code shown on the laptop's page (`:phone`), 8 characters from 30 that cannot be misread, typed within two minutes, five wrong tries and it is void, one use; the token lapses after eight idle hours, when `vesper ui` stops, when the laptop unpairs phones, and when remote access is switched off or on again. **An already open page is cut off too**: a phone's event stream checks its token at every event and ping (at most 15 s), without counting that as use (found reviewing the first build: it was checked only when the stream opened) |
| The laptop's parts | launch codes, the microphone and every voice call, pairing codes, the phone view, turning triggers back on after the kill switch: refused from the phone |

**What a phone may do.** What the laptop's page does, through the same calls, `run_request` and
gates. Its requests are a new entry point, `ui_remote` (typed; in every list of a person's entry
points, and in the page's conversation), with a new surface, **`PHONE`**: the full plan shown and
answered with Go ahead or No, but **what always asks (IRREVERSIBLE, ALWAYS_CONFIRM: a sent mail,
a public post, an MCP tool, a promoted trigger) is never confirmed from it**. Its own such
requests are declined without asking (`not_from_the_phone`, "ask it on the laptop"), and when a
laptop request asks one of these, the phone sees the question but may only say No or leave it for
the laptop (the server refuses a phone's Go ahead to a question marked `always`). This is the
voice rule's reason in another form: a phone is easier to lose than the laptop is to reach.

**What crosses the network.** Everything the page shows, the phone sees: the words of every
request on the page (the laptop's too: every page gets every event), the answers, mail and
calendar results the owner asks for. It travels only between the owner's own devices, inside
Tailscale's WireGuard tunnel and then HTTPS; Tailscale's coordination servers see which devices
talk, never the content. No audio crosses: voice through the page stays on the laptop.

**Why not a Telegram bot.** It would be easier to reach (no Tailscale on the phone), but every
request and answer would pass through Telegram's servers (a bot's chats are not end-to-end
encrypted), a Telegram session would be the only key, and Telegram would be a new external
service with its own terms: the egress rules would allow it nothing above NORMAL, which rules out
most of what the owner would ask from a phone. Not built; it would need the owner's own decision
on a new service.

**Why not listen on the tailnet address.** Binding beyond 127.0.0.1 widens the socket that the
whole page design leans on, and a page at `http://100.x.y.z` is not a secure context to a browser.
`tailscale serve` keeps the socket local and gives the phone HTTPS with a real certificate.

**The plan said read-only.** Section 36's Phase 10 line is "read-only + job queueing". This is
read-write, because the owner's request is to confirm actions from the phone; the `PHONE` surface
is what keeps the riskiest of them on the laptop.

**Measured** (battery): the phone's checks 10 µs a call (p95 17.5 µs); reading the switch about
0.3 ms, done only for a call not addressed to 127.0.0.1, so the laptop's own calls (the
microphone's ten posts a second) pay nothing. **Live**, with a stand-in for `tailscale serve`
written from Tailscale's source (HTTPS on port 443 for the tailnet name, `Host` kept, the
identity headers set) and headless Chrome pointing the name at 127.0.0.1: the laptop's page
showed the code; the phone tab was refused a wrong code, paired with the right one typed in
lower case, asked "what is my battery percentage" (it ran, `ui_remote`, and appeared on the
laptop's page too), was asked "Go ahead?" for a new folder and made it, the laptop's copy of the
question closing as it answered; it was refused the microphone, pairing codes and resuming
triggers; both pairing tries left content-free rows (`remote.pair`, one failed). **Not tried with
real Tailscale**: it is not installed on this laptop, and installing it is the owner's.

## The page, upgraded (branch `ui-upgrade`, 2026-10-19)

*Written before any of its code, on 2026-10-19 (checked against the system clock); the running
handover is `documents/ui-frontend-state-of-the-build.md`, sections 4.13 on.*

The owner's words, lightly edited: instead of a row of buttons on top (Phone, Google, Triggers…),
one settings-like button that opens all of them; on the phone a lot is missing, the microphone
for voice commands, and some buttons do not show because of the screen's width; and the
rectangle that listens and says "Listening" should have a good shape, like OpenAI's dots.

Measured first: at 390 px wide, **4 of the phone's 10 view buttons fit** in today's bar (the row
never wraps, the bar cannot scroll); the phone has no microphone by decision 12; the corner pill
is a Tk label on a coloured rectangle, and the page's microphone is the 🎤 character.

The proposal was put to the owner as live mockups on a private page (the menu as a laptop popover
and a 390 × 844 phone sheet, the palette, Settings, orb versions cycling through every state, the
phone-voice trade-off), with five questions. **The owner's answers (2026-10-19):**

| Question | Options put | The owner's answer |
|---|---|---|
| The orb | four dots, a soft orb with an inner ring, a short waveform | **four dots, made to look like the owner's own picture** (a glass sphere with a galaxy inside and a ring of light). Asked again once the mockup showed every version: **version 1, the galaxy glass with the four dots** (decision 15) |
| Reaching the views | one menu button with a Ctrl K palette, or a slim left rail | **the menu with Ctrl K** |
| Voice from the phone | push-to-talk behind a typed switch, or none (the keyboard's dictation) | **push-to-talk** (decision 13) |
| Speak replies and Listen for "vesper" | into Settings, or kept under ⋯ | **into Settings** |
| `vesper voice`'s own pill (`cli/indicator.Indicator`) | the same orb, or unchanged | **the same orb** |

### 13. Voice from the paired phone, push-to-talk: a reversal of decision 12, with the owner's yes

Decision 12 kept every sound on the laptop: "no audio crosses the network". **This reverses it for
push-to-talk only**, and is recorded as its own decision for the same reason decision 11 was: the
privacy posture changes.

**What changes:**

- **A typed switch, `vesper remote voice on|off`**, off until the owner types it, kept with remote
  access's own settings. Switching remote access off, or on again, turns it off with the phones'
  tokens: a phone never regains a microphone silently.
- **Push-to-talk only.** The phone's microphone is live between two taps (or while held), at most
  30 s a press, and only then. **No wake word on a phone**: an always-on microphone over the
  network would cost the phone's battery and the owner's privacy for no gain a tap does not give.
- **Capture on the phone, hearing on the laptop.** The phone's browser captures (the tailnet page
  is HTTPS, a secure context), starting inside the tap as iOS requires, at the phone's own sample
  rate, turned into 16 kHz 16-bit blocks in the page's worklet (a phone may not honour a 16 kHz
  `AudioContext`). The blocks go only to the laptop, inside Tailscale's WireGuard tunnel and then
  HTTPS (when the two devices cannot reach each other directly, Tailscale's relays carry the
  encrypted packets and cannot read them), to **calls of the phone's own**; the laptop's
  `/api/voice/` stays refused to the phone. They are held in memory until transcribed by the same
  pinned faster-whisper, and never written.
- **One microphone at a time**: while the laptop's microphone is live, a press on the phone is
  refused and says why, and the reverse.
- **A new entry point, `ui_remote_voice`**, with a surface that is both the phone's and heard:
  every dispatch is put on the phone with the words heard, and what always asks is declined
  without asking (`not_by_voice`: the gate checks heard first). It joins every list of a person's
  entry points and the page's conversation family.
- **Both screens say so**: the phone's orb shows while the switch is on, and the laptop's page
  shows when the phone's microphone is live.

**What does not change**: the browser's own speech recognition and synthesis are never used; no
sound is stored or sent anywhere but the laptop; what always asks is never confirmed from the phone
or by voice; the laptop's voice, wake word and spotting are untouched.

**The threat model:**

| Risk | What stops it |
|---|---|
| A lost phone that is still paired | It can already type to vesper, so voice adds no reach: a token lapses after 8 idle hours and at every restart, Unpair on the laptop ends it at once, and what always asks never runs from a phone |
| Someone else's voice near the phone | Nothing is heard without a tap, and every spoken dispatch is shown with its words and asked before anything runs |
| The network | Only the owner's tailnet: Funnel, other users and tagged devices are refused, as in decision 12; the audio is encrypted end to end between the two devices |
| A press that never ends | 30 s a press; a phone that stops posting for 15 s is taken as gone (`STALE_S`) |
| The laptop's own microphone | Its calls stay the laptop's; one microphone at a time |

**The stopgap until it is built**: the phone keyboard's own dictation types into the box. That is
the phone maker's speech service (Google's or Apple's, sometimes on the device), under their terms,
outside vesper's guarantees: vesper only sees the typed words.

**Built** (ui-upgrade U5, the same day; handover 4.15). The switch is `voice` in
`data/remote/settings.json` (`remote.turn_voice`, `remote.voice_on`): `turn_on` writes it off,
`turn_off` clears it, and `vesper remote voice on` refuses while remote access is off, away from a
terminal, or without a yes. The phone's calls are `/api/talk/start`, `/audio`, `/stop` and
`/control` (`api/talk.py`; the laptop is refused all but control). A press is one utterance held in
memory: at most 30 s, under 0.25 s not heard, dropped unheard when the phone stops posting for 15 s.
It is heard by the laptop's one faster-whisper (`PageVoice.transcriber`, shared) and handed to
`Conversation.handle`, so acknowledgements, ratings of the phone's own requests, control phrases and
"brief me" behave as they do elsewhere. Its tasks run on one worker whose steps are
`ui_remote_voice` requests with the phone's own model pick. The surface is `PHONE_HEARD`
(`phone_heard`): every dispatch is asked on the phone with the words heard, and what always asks is
declined without asking (`not_by_voice`, the reason "ask it on the laptop"). One microphone at a
time is one lock (`App.microphones`) around the laptop's and the phone's starts. Two choices were
made while building. The phone keeps its browser's own echo cancellation, noise suppression and gain
(its defaults: nothing here was tuned on a phone's raw sound, unlike the laptop's speech level). And
what vesper says back to a press is shown on every page, never spoken on the laptop, because the
owner is at the phone.

### 14. One menu instead of a row of buttons, a palette, and Settings

- **The bar** keeps the name, the connection dot and the status line, and replaces the row of view
  buttons with **one menu button**. On a laptop the menu is a popover under it; at 640 px or less,
  or with a coarse pointer, it is a sheet from the bottom with rows at least 48 px tall and a
  search field.
- **The menu is built from `VIEWS`** (`views.js`), still the one list: grouped (Today, Activity,
  Automation, Accounts & devices, Insight, then Settings and Help), each row an icon, its title and
  **one line of live state read when the menu opens** (`GET /api/menu`). Nothing polls. Each line
  comes from its subsystem's own reader, on the server's thread (it answers while a request waits
  at the gate), and nothing is written. **Two views never feed a line**: the briefing, because
  reading it marks it as given, and the wish list, because it shows the owner's own words. A view
  added to `VIEWS` without a group still appears, under the last one.
- **The palette, Ctrl K (⌘K)**: the same rows plus the colon commands, filtered as you type,
  arrows to move, Enter to open, Esc to close and return the keyboard to where it was. It keeps the
  keyboard while open (Tab stays in it). A question arriving closes the menu and the palette: the
  question always has the stage.
- **Settings** holds the page's own switches, Speak replies and Listen for "vesper" (moved there
  from ⋯, the owner's answer; the wake switch is still off on every page load, decision 11), and,
  read-only, the state of everything typed at a terminal, each with its command to copy
  (`GET /api/settings`, each module's own reader). **Nothing there switches a setting that changes
  what vesper does on its own or who can reach it**: the page shows it and the command. On the
  phone, the page's voice switches are not shown (they are the laptop's).
- **⋯ keeps only this request's switches**: dry run, fresh, offline, copy into.
- **Revised the same day, the owner's request** (after testing the page: a spoken request was
  answered in text only, and the switch could not be found): Speak replies is back under ⋯ by the
  box, as it was. Settings shows the same switch, kept in step, and it is still off whenever the
  page opens. Listen for "vesper" stays in Settings.
- The icons are inline SVG in `index.html` (a sprite, cloned by the script), so no script names an
  outside address and the content policy is unchanged.

### 15. The vesper orb, after the owner's picture

The owner kept the four dots and asked for the orb to look like their own picture: a glass sphere
with a small violet galaxy turning in a window at its heart behind dials, constellations and panel
seams on its iridescent shell, teal lights on its side, and a tilted ring of light that passes in
front of its lower half and scatters dust off its far end. The picture is theirs and stays out of
the repository, as the sky's was (decision 9).

- **One mark everywhere**: the page's microphone button (38 px), a larger orb above the box while
  talking, the corner pill (`cli/pill.py`, 52 px) and `vesper voice`'s own pill
  (`cli/indicator.Indicator`, the owner's yes).
- **Versions put to the owner** (the mockup page): galaxy glass with the four dots in its window
  (recommended: the dots stay legible at 38 px, where the picture's finer details are too small to
  see), a ringed galaxy whose ring and core carry the state, a droid whose teal lights carry it, and
  the plain CSS dots for comparison. **The owner's pick (2026-10-19): version 1, the galaxy glass
  with the four dots.** Only it is built.
- **States**: ready (faint, still), listening for "vesper" (a slow breath), starting the microphone
  (a light sweeps the rim), listening (teal, moving with the owner's voice), working (blue, the
  galaxy spins), speaking (gold, moving with vesper's voice), a question waiting (a red rim and
  pulse), failed or paused (amber, still). Under reduced motion, colour only.
- **Drawn live**: on the page a canvas, the galaxy and the shell drawn once per size, a frame drawn
  only while something moves; in the corner, Pillow into a window with per-pixel alpha (a window of
  its own: Tk's `-alpha` sets attributes that `UpdateLayeredWindow` cannot use), never activated,
  with today's quick box, drag and polled Enter. Pillow, already in vesper's environment, is
  declared and pinned (12.0.0). Budgets for the corner: idle about today's 0.2% of a core,
  animating at most 2%, measured before it is called done.
- **Sound**: a content-free `voice_level` event, a number from 0 to 1 at one decimal, at most ten a
  second, only while a microphone is live or vesper speaks. vesper's own voice is measurable only
  where vesper plays it (a voice chosen with `vesper voice speaker`); today's default Windows voice
  plays from its own process, so with it the orb pulses steadily.

**Built on the page** (ui-upgrade U3; handover 4.16). `static/orb.js` holds the mockup's renderer
for version 1 only, as two orbs per page: the microphone button (38 px; the 🎤 is gone) and a
96 px orb above the box while that page's microphone listens or vesper speaks. Each page shows its
own microphone: the laptop's, or on the paired phone its push-to-talk. The state is read from the
page, most urgent first: a question, speaking, listening, starting, working, waiting for "vesper",
something failed (amber for 6 s), ready. One frame loop draws only orbs that move, at the sky's
rates (30 a second, 20 on a phone or a narrow window, 15 while the window is not in front), and
stops when every orb is still or the page is hidden. The server's events, numbers only: `voice_level`
`{dir, level}` from the laptop's microphone while it listens (not while it waits for "vesper"),
from the phone's press (`from: "phone"`), and from vesper's own player when a chosen voice speaks
(its 16 kHz tap). `speaking` `{on}` brackets every line said aloud, replies and reminders alike, so
Windows' own voice shows as speaking too, with the steady pulse.

**Built in the corner** (ui-upgrade U4; handover 4.17). `cli/orbart.py` draws version 1 with numpy
and Pillow (12.0.0, now declared). What never changes is drawn once: the glow's shape, the glass
for each state, the ring's bands, the dots' shadow, and the galaxy at 64 angles of one turn. A frame
then only picks the angle and adds the ring's particles, the dots and any sweep or pulse; a still
state is drawn once and kept. `cli/indicator.OrbWindow` shows it as a window of its own: a layered
window updated with `UpdateLayeredWindow`, created aware of the screen's scale (the orb is drawn at
the screen's own pixels: 114 px square at this laptop's 150%), never activated, with no taskbar
button, its messages arriving through Tk's own loop. The pill's words (`cli/pill.py`) and
`vesper voice`'s (`cli/indicator.Indicator`) become a capsule beside the orb. It is shown and hidden
by where it is placed, never by showing a window, which could take the keyboard from the person's
application. Clicking or dragging the orb does what the pill did. The pill reads the page's events
(`PillModel.orb_state`, `level`); `vesper voice`'s orb follows its own states, and its microphone
hands it a level (`Microphone.on_level`). Without Pillow, or if the window cannot be made, both are
as they were. **The budget, measured on battery** (every U4 figure was): 15 frames a second cost
about 2.8% of a core, so the corner draws 10 (about 2%) and 5 while it waits for "vesper", which
may last hours; still states draw nothing. The finished orb has not been measured on AC; it should
cost less there (this laptop runs 2-4x slower on battery), but no figure is claimed.

## Appearance, the box's button and the corner orb (branch `ui-appearance`, 2026-11-22)

The owner asked for a choice of look "just like you or ChatGPT gives", the current page and a dark
one, with the galaxy, the orb and the Voices view unchanged. They also asked for ChatGPT's blue voice
symbol at the end of the box, turning into the send arrow once something is typed, and for the
corner orb to show only when they are away from vesper's page. Every visual decision was theirs to
delegate and was made here.

**Two looks** (decision 16). *Midnight* is the page as it was, value for value. *Dark* is neutral
graphite (`#0b0b0c` behind, panels from 22 to 37 grey, text `#ececf1`/`#a1a1aa`/`#71717a`, lines at
10% white), chosen over a blue-black so it reads as a different look and not as Midnight dimmed.
`style.css` names every surface once in `:root` (`--bg-rgb`, `--panel-rgb` ... `--solid3`), where
literals had stood before, and `html[data-theme="dark"]` sets only those. The accents (warm, cool,
good) stay, so the page keeps its colours. The galaxy paints no background of its own, and the orb
draws its own colours, so both are untouched in Dark. **The Voices view keeps Midnight in either
look** (the owner's words): `views.drawer` marks the drawer with its view as it opens, and the
pinned rule restores every Midnight value, inherited text included. Checked in headless Chrome: the
view's colours are identical in both looks from the moment it opens.

**Where the choice lives.** Settings has a section, Appearance, with two cards (a radio group, the
arrows move it), plus `:theme dark|midnight` and two palette lines. The choice is kept in this
browser's `localStorage` (`vesper-ui-theme`; Midnight removes the key). Like the rail, it is a
preference that grants nothing, so it is a button and not a command to copy. `load.js` applies it
before any part runs, and sets the browser's own bar colour (`theme-color`), so a reload never
flashes the other look. That read is `load.js`'s only use of storage, and a test holds it to that.

**The box's one button.** One round 40 px button sits at the row's end, as Claude's and ChatGPT's
do. With nothing to send it is the voice button: blue `#3d7bfd`, five white bars. Its bars move
with the microphone's own level (`--lv` from `voice_level`) while it listens, with the middle bar
at most 24 of the 40 px. It is outlined while waiting for "vesper", breathes while the speech model
loads, and is green under the phone's push-to-talk. Once there are words or files it is the send
arrow, the brightest thing on the page: Midnight's ink `#e9e6f2` with a dark arrow, and Dark's
cooler white `#ececf1`. A live microphone stays shown while words are typed, so it can be stopped.
The orb no longer sits on the button; it still grows above the box while the page listens or
vesper speaks. The old "Voice" word beside the button is gone.

**The corner orb hides on vesper's own page** (decision 17). A page on this laptop says when it
comes to the front and when it leaves: `POST /api/presence {page, here}`, sent on focus, blur, the
tab hidden and the page closed (keepalive), and every 20 s while it stays in front. Only the
page's own random id is sent; never a window title or an address. `api/presence.py` keeps ids and
times in memory and tells the pill as an event that is not kept for replay. A page silent for 45 s
stops counting, so a crashed tab cannot hide the orb for good. The paired phone is answered and
never counted. The pill (`PillModel.page_in_front`) hides the orb window (`OrbWindow.hide`, never
activated) and its words, and closes its box without moving the keyboard, since the owner is on
the page. It comes back the moment they leave. The pill still imports nothing of vesper's but the
indicator: its 45 s bound is its own constant, held equal to the server's by a test. Not tried
with the real pill on the owner's screen. A session does not put windows there.
