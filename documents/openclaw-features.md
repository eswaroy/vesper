# What vesper took from OpenClaw

On 2026-11-22 the owner asked what vesper could learn from OpenClaw (an open-source assistant
known for its reach, its chat channels, its plugins and its device connections). Seven features
were recommended, and the owner asked for all seven to be built. This file is the record of each
one: what it does, the decisions made under the owner's delegation, what was measured, and what
is left for the owner to do.

What vesper does not copy from OpenClaw:
- **No model chooses an action that runs unattended.** In OpenClaw, a scheduled "heartbeat" is a
  prompt that a model turns into actions. That is the path by which injected text becomes
  unattended action.
- **No pairing code is ever sent to a stranger over a channel.**
- **No plugin runs without review.** vesper's factory and the guard (S5) stay the only routes.

| # | Feature | Branch | Built |
|---|---|---|---|
| 1 | vesper core: one always-on process | `claw-1-gateway` | yes |
| 4 | Standing orders | `claw-2-orders` | yes |
| 2 | Signal, Note to Self | `claw-3-signal` | yes, against a stand-in signal-cli |
| 7 | Who each way in lets in | `claw-3-signal` | yes |
| 3 | Phone nodes: places, arriving and leaving | `claw-4-nodes` | yes, without a real phone |
| 5 | The canvas: answers as tables, checklists, charts | `claw-5-canvas` | yes, live on the free model |
| 6 | Modes: work and personal | `claw-6-modes` | yes |

## 1. vesper core (`core/gateway.py`, `cli/core.py`)

`vesper core` runs the following once for this machine, whether or not the page, the tray or
`vesper voice` is open:
- the alarms;
- the trigger bus;
- the services: standing orders, and Signal.

**A front door attaches to a running core.** It connects to a 127.0.0.1 server with a per-run
token in the `X-Vesper-Core` header; any `Origin` or `Sec-Fetch-*` header is refused. The front
door then does not start its own alarms.

The core's relay delivers each notice as follows:
- **Speech** goes to the newest attached client that can speak. If no client can speak, the
  core says it itself.
- **Page notices** go to the attached pages.
- **A spoken notice that fails to send** is sent to another client instead.

A front door that misses two pings (5 s apart) starts its own alarms. It stops them again when
the core returns.

**The voice choice follows the owner live:** `voices.Following` reopens the speaker before the
next line when the choice has changed.

**Starting it:**
- `vesper core start` runs it in the background with no window.
- `vesper core startup on` makes it start at sign-in. It is typed only; it adds one per-user
  sign-in entry, `vesper-core`.

**Traces:** each start and stop writes one content-free row, `maintenance.core_start` or
`maintenance.core_stop`.

**Measured live:** the core started with 8 alarms and the triggers. A page attached (1 front
door that can speak, 1 page) and the core stopped cleanly.

## 4. Standing orders (`core/orderwords.py`, `memory/orders.py`, `core/orders.py`)

**What an order is.** An order is said in words, schedule first, for example "every weekday at
8am, is CI passing on eswaroy/vesper" or "every 3 hours what's new in my research topics". It is
kept as *pending*.

**The schedule must come first.** A schedule at the end makes the sentence a question about a
habit: "what time does the gym open every day" is not an order. The golden set found that case.

**Times are never guessed.** "At 8" with no morning or evening is a question.

**Approval** is typed only, with `vesper orders approve N`:
- A dry run of the order's words must reach exactly one TOOL.
- That tool must be AUTO, with side effects NONE, FILESYSTEM_READ or NETWORK.
- It must have no `undo_note` and must not be step-only.
- The gate must not ask.

**Running.** The core claims each due order once and runs it with entry point `schedule`. The
result is said through the notification hub as kind `order.result`. A run missed by more than
2 h is skipped, not caught up. If an order's words later reach another capability, or would ask,
the order is paused.

**No model runs at order time.** An order is the owner's own words, re-run through the rules.

**Results:**
- Golden v86: `ord-01..09` and `neg-412..415`; 1,041 entries, 0 wrong.
- Replay: 0 of 232 decisions change.
- Live: an order was kept through the request path, its check took 100 ms, and it ran. An order
  to organise files was refused.

## 2. Signal, Note to Self (`core/signalchannel.py`, `cli/signalnote.py`)

The owner links vesper to their own Signal account as a linked device, like Signal Desktop, and
writes to **Note to Self**.

**Why Signal, and only Note to Self.** Signal's messages are end-to-end encrypted to the owner's
own devices. A note to oneself involves nobody else, so a stranger has no way to write to
vesper. OpenClaw also offers WhatsApp, Telegram and Discord: those reach third-party servers or
weaker keys, and are not built.

**Who is read (`admit`, a pure rule).** A message is read only if it is a sync copy of a message
the owner's own number sent **to the owner's own number**. Everything else is never read and
never answered:
- a message from anyone else is counted as a `stranger`;
- a group message is counted as a `group`;
- a sync copy claiming another source is counted as a `stranger`;
- an attachment with no words is counted;
- a note over 2,000 characters is counted, and answered "send it shorter";
- the owner's own chats with other people, receipts and typing are ignored and not counted;
- vesper's own replies, which start with `vesper · `, are ignored.

**What a note becomes.** Each note is one request on the core's session thread, with entry point
`signal` and surface `SIGNAL`:
- It is typed, so it is treated like the paired phone's page.
- It may confirm what asks first.
- **It never confirms what always asks.** Such a request is declined with `not_from_the_phone`
  and is never even asked.

`signal` is in every person list:
- `FIXED_ENTRY_POINTS`;
- the `PERSON` lists of feedback, the held-out slice and metrics;
- the live entry points of the past-conversations index;
- its own conversation family;
- the history page's words: "sent in Signal".

**Questions.** The gate's question is sent as a note: the page's own title and plan rows, why it
asks, the undo line, and "Reply yes to go ahead, or no." The next note answers it. No answer
within 5 minutes is a no, and vesper says so. A close call is sent as three numbered choices,
answered with a number.

**What may be sent back (`private`).** A reply goes out only when all of these hold:
- the request's row is NORMAL;
- it used none of the owner's files, past conversations, library or remembered facts;
- the egress gate rates the reply's words NORMAL.

Otherwise the reply says only "The answer stays on the laptop: <why> (vesper trace XXXXXXXX)."

This was decided under the delegation, over-classifying: Signal is end-to-end encrypted, but the
note stays in the phone's history. Mail or calendar results that the gate rates NORMAL may be
sent, because they are the owner's own and go to the owner. Replies are cut at 1,500 characters,
with a pointer to the trace for the rest.

**Limits.** At most 20 notes are read in 10 minutes; past that, the owner is told once.

**The client.** vesper runs signal-cli's JSON-RPC mode over stdio:
- It runs through the project's Java (`KNOWN_BINARIES["java"]`, `tools/java`), with the
  classpath at `tools/signal-cli/lib/*`. The `.bat` launcher is not used, so no shell parses an
  argument.
- It runs in a job object, and its account data is in `data/signal/cli`.
- Notices are handled on a thread of their own. **Found by the tests:** when the reader thread
  sent a reply itself, it waited forever for an answer only it could read.
- Replies are sent with `noteToSelf`, and with `notifySelf` so that the phone rings. An older
  signal-cli refuses `notifySelf`; vesper then sends without it.
- If signal-cli ends by itself, it is started again, 30 s after the first time and then further
  apart, up to 5 minutes.
- **The switch is read every second:** `vesper signal off` stops signal-cli within a second, and
  `on` starts it again with no restart.

**Measured live** (scratch home, the real request path, a stand-in channel):
- "what is my battery percentage" was answered "The laptop is plugged in, and the battery is at
  77%." in 768 ms, with session opening included.
- "make a folder called … in …" was asked by note. "yes" made the folder; "no" made nothing and
  replied "Nothing was done."
- Each note wrote one trace row with entry point `signal`.

**Not tried:** a real Signal account, Java or signal-cli. Installing those, linking and switching
on are the owner's.

## 7. Who each way in lets in (`core/channels.py`, `vesper channels`)

`vesper channels` lists every way into vesper, who it admits, its state, and the typed command
that changes it. The same appears as a Settings row on the page:
- the page on this laptop;
- the paired phone;
- Signal;
- another agent through MCP;
- the browser extension;
- the voice.

**The policy:** a channel answers only its owner, as that channel already knows them. **Pairing
and linking are done on the laptop, never over the channel.**

**Turned away, counted.** `channels.refused(channel, reason)` counts each one turned away by day:
- The reasons come from a fixed list (`REASONS`). No sender, number or word is ever kept.
- Counts are written at most every 10 s and kept 30 days.
- Signal counts what it ignores.
- The phone's page counts unpaired, locked and refused calls. Its own laptop-only refusals are
  not counted.

## 3. Phone nodes: places, arriving and leaving (`core/nodes.py`, `cli/nodes.py`)

OpenClaw's phone nodes report location, camera and more. vesper takes one thing, by the owner's
word: **the phone says when it arrives at or leaves a place the owner named.**

**Places are names, never coordinates.** `vesper places add home` keeps a name of one to three
plain words. An address or a pair of numbers is refused. The phone's own automation app knows
where each place is: Tasker, MacroDroid, or the Home Assistant app. It sends only
`{"place": "home", "event": "arrive"}`. A body with any other field, such as `lat`, `lon` or
`accuracy`, is refused: vesper takes the name of a place, never where it is.

**Each ability is allowed per phone, typed at the laptop.**
- `vesper nodes allow PHONE location` prints a node key once. vesper keeps only its SHA-256.
- The automation app sends the key as `X-Vesper-Node`. It holds no phone token.
- `vesper nodes deny PHONE` stops it. `vesper remote revoke PHONE` takes the phone's abilities
  and its events with it.
- An event is refused if its phone is no longer paired.

**The way in is the paired phone's own** (`api/remote.refusal`):
- the owner's tailnet login, over HTTPS, never Funnel, a body of JSON;
- `POST /api/node/event` (`remote.NODE_PATH`);
- the laptop's own page never says a place (refused);
- at most 30 events an hour per phone (`429`);
- a wrong key is counted in `vesper channels`.

**What an event does.** An event is kept for 30 minutes: the place, arrive or leave, and the
time. The reminder alarm, wherever it runs (the core, or a front door), reads it on its next
look. It says each reminder waiting for that place and event once, by one conditional UPDATE,
and only for an event after the reminder was made. A HIGH reminder is said as a number, never
in words.

**Reminders that wait for a place** (`memory/reminders.read_place`, `reminders.create` 1.7.0,
input `place` from the words-only source `place_in_request`). By rule:
- "remind me when I get home to call mom", "remind me to buy milk when I leave work";
- "once I arrive at the office", "when I'm at the gym", "as soon as I reach home";
- "when I get to the train station to buy a ticket": the "to" inside the place does not end it.

The store gains `place` and `place_on`, additive, as `alerted_at` once was. A time and a place
together keep the time and say so. A place not named is refused, with `vesper places add NAME`.
With no phone allowed, the result says so. The list says "when you get home".

**Results:**
- Golden v87: `rpl-01..04` and `neg-416..418`; 1,048 entries, 0 wrong, the same 46 non-gating
  failures as v86.
- `neg-417` ("remind me what I need to buy when I get to the shop") goes to the wish list: an
  instruction nothing does. It was labelled so after the run, on reflection.
- Replay of the owner's 30 days: main's code and this branch's give identical output (0 of 232
  decisions change).
- Tests: 48, including the real page server on a socket: an event over the tailnet headers is
  accepted; a guessed key, Funnel, another login and the laptop are each refused.

**Not tried:** a real phone or automation app.

## 5. The canvas: answers as tables, checklists and charts (`core/canvas.py`, `static/canvas.js`)

OpenClaw's canvas lets a model draw a page of its own, as HTML it writes. vesper's does not.
**A model only names a kind from a fixed catalogue and fills in its fields.** The server checks
every field, and the page draws the picture with its own code.

**The catalogue** (`KINDS`):

| Kind | What it draws |
|---|---|
| `table` | 1-8 columns, at most 50 rows |
| `checklist` | items, each done or not |
| `bar` | labels and values, with a unit |
| `line` | 2-40 points, at most 4 series |
| `timeline` | events, each a when and a what |
| `cards` | at most 12 cards |
| `comparison` | 2-6 options against their criteria |
| `facts` | name and value pairs |

`validate` checks every field against its kind:
- an unknown kind or an extra field is refused;
- every string is plain text, at most 200 characters, and anything that reads as markup is
  refused;
- numbers must be finite, and a boolean is never taken as a number;
- each row must have one cell per column, and each series one value per label.

**Grounding:** every number a chart, a table or a comparison shows must be in the answer's text
(`ungrounded`). Otherwise the picture is dropped, a line says why, and the words stand. A picture
can never say what the answer does not.

**Where it is offered.** Only to a model's answer typed into the page (`OFFERED`: `ui`,
`ui_remote`). The page's spoken requests, `vesper voice`, Signal, the terminal and MCP never get
it.

The system message `HINT` goes after the persona and never with a spoken answer. It asks for one
fenced block after an answer that is complete without it, and says most answers need none.

**On the page:**
- `StreamFilter` keeps the block's JSON off the page while the answer streams, even when the
  fence is split across pieces. It was tested at every cut size from 1 to 64.
- `present._with_canvas` hands the page the checked picture, or `canvas_note`.
- `canvas.js` builds each kind element by element, with `textContent` and SVG attributes for the
  line chart; no string is ever parsed as markup.
- A capability can show one too, with an output field `display: canvas` (the 31st display),
  checked the same way.

**Elsewhere:**
- Speech (`clean_for_speech`) and Signal's replies drop the block.
- The trace records `plan_json.canvas`: kind, drawn or not, and why. Never its words.
- An answer that carried a picture is never cached, in this session or later.

The page test that bans every outside address now sets aside the exact SVG namespace string
(`"http://www.w3.org/2000/svg"`), as it already did for `.svg` files. It is a name, not an
address loaded.

**Results:**
- **Headless Chrome:** all eight kinds drew. A cell holding `<img src=x onerror=...>` showed as
  text and made no element.
- **The first screenshot found a clash:** the section's class `canvas-bar` was also the bar row's
  class, and the same for the checklist. The section is now `canvas-kind-*`.
- **Live on the free model** (scratch home, entry point `ui`, three questions):
  - The table and the plain question came out as they should the first time.
  - The chart was dropped, because the model had spelled its numbers out ("four thousand eight
    hundred seventy-nine"). The hint had said "in your words".
  - Reworded to "written in digits as in the picture", all three were right: table 11.2 s,
    chart 20.6 s, no picture 7.6 s.
  - Five more ordinary questions drew no picture.
  - Never did the JSON stream onto the page.
- Golden v87 unchanged: 1,048 entries, 0 wrong.
- Tests: 37 in `tests/test_canvas.py`, and the page tests.

## 6. Modes: work and personal (`core/modes.py`, `mode.switch`, `mode.current`, `vesper mode`)

OpenClaw keeps separate agent profiles, each with its own tools and memory. vesper keeps one
assistant and gives it **modes**. A mode decides two things for a request made in it.

**What is offered.** A mode holds back capabilities, by id or by family: `without`, for example
`gh.*`. While a person's request is decided in that mode, they are taken out of
`Registry.available`. So the rules, the model's reading (`interpreter.offered`) and the planner
(`planner.offered`) never see them; nothing else had to change.

A request that would have reached one gets the resolver's UNAVAILABLE, with the mode's own reason
from `_why_unavailable`: "gh.ci_status matched exactly but it is held back in personal mode
(...)". A model's guess never stands in for it. `mode.*` is never held back, so the owner can
always switch out by words.

**Which memory.** `memory` is one of:
- `active`: as without a mode;
- `global`: no project's facts, so a personal mode keeps work's out;
- `project:NAME`: that project's facts, whichever is active.

It is read in one place, `memorywords.active_project_id`, which every memory scope goes through.
A named project that is missing is a `FactError`, never a silent fallback to global.

**The two defaults**, both editable:
- **work** holds back `social.*`, `browser.recall` and `learn.*`; its memory is `active`.
- **personal** holds back `code.*`, `gh.*`, `kaggle.*`, `project.*`, `evals.*`, `factory.*` and
  `repo.*`; its memory is `global`.

`vesper mode add NAME` makes a mode of the owner's own, holding nothing back until told.

**Which mode a request is in:**
1. its front door's binding, if it has one (`vesper mode bind signal personal`);
2. else the current mode (`vesper mode use work`, or "switch to work mode");
3. else none: vesper as it was.

Only a person's front doors (`feedback.PERSON`) take a mode. A trigger, a standing order or
another agent through MCP never does. Switching in words changes only the current mode, never a
binding.

Applied by `@modes.applied` around `run_request`: a `ContextVar` holds the mode for that request
and is reset after. The trace records `decision_detail.mode`: the name, how many patterns it
holds, and its memory kind. Never the list. With no settings file there is no mode, and it costs
one read.

**A mode is focus, not a lock.** What it offers still meets the gate as before.
- "switch to personal mode" asks first: the side-effect rules read "switch to" as changing a
  setting. That over-classifies in the safe direction and was left alone.
- "switch off personal mode" does not ask.

**In words** (`modes.switch_asked`, `which_asked`): only a mode that exists. "switch to dark mode",
"turn on airplane mode" and "exit mode" are never vesper's.

`browser.open_url` 1.2.1: its trigger already left out "airplane mode", and now leaves out any
"<word> mode". The capability check found that "go to personal mode" fired it.

**Results:**
- Golden v88: `mod-01..06` and `neg-419..422`; 1,058 entries, 0 wrong, the same 46 non-gating
  failures.
- Replay of the owner's 30 days: main's code and the whole stack give identical output (0 of
  247 decisions change).
- Live in the scratch home: switched to personal (669 ms, with the session's first load), asked
  which mode (29 ms), the CI question refused as held back (29 ms), switched off (57 ms).
- Tests: 30.

## On the page (`vesper ui`)

The owner's rule for the signature capabilities is that every one lives on the page too. These
features follow it. Each feature has a read-only view in the menu (Manage), in the Ctrl K
palette, in Help, and as a colon command. Each also has a Settings line.

| View | Colon command | What it shows |
|---|---|---|
| Standing orders | `:orders` | each order, its state, what it runs; **its own command**: `vesper orders approve 3`, `stop 3` or `resume 3` |
| Modes | `:modes` | the current mode; what each mode holds back and which memory it uses; the front doors bound to a mode |
| Places | `:places` | the places named; each paired phone and whether it may say it arrived or left, with **its own** `vesper nodes allow <id> location` or `deny <id>`; what was said in the last hour; the reminders waiting for a place (a private one as "a private reminder") |
| Signal | `:signal` | set up, linked (the number masked), on or off; what vesper core's channel has read, answered and kept on the laptop since it started; who was turned away this week |
| Channels | `:channels` | every way in, who it lets in, its state, **its one next command** (`vesper remote on`, `vesper signal setup`, ...), and who was turned away this week |

**Laptop only:** Places, like pairing (`api/remote.LAPTOP_ONLY`). It shows phones' ids, which
the phone is never shown.

**Every command shown to copy works exactly as copied.** The owner typed
`vesper orders approve N` as written. Since then:
- placeholders and "on|off" choices are never behind a copy button;
- each order and each phone carries its own command;
- a channel offers only the command that moves it on from its state;
- what needs the owner's own choice is shown as how to type it, without a copy button, such as
  `vesper mode hold <mode> <capability or family>`.

A test holds every command a view returns to the rule: no capital-letter placeholder, no `|`.

**Nothing on the page changes anything.** Each view only reads (`GET /api/modes`, `places`,
`signal`, `channels`, all behind the page's token). Switching modes is said in the box or typed.

**The menu's live lines:**
- Orders: "1 running · 1 waiting for approval" (Orders had none before).
- Modes: "work mode · 1 front door with its own".
- Places: "2 places · 0 phones may say them".
- Signal: its state.
- Channels: "4 turned away this week".

To show what Signal has read, `vesper core status` now carries each service's own counts
(`service_state`).

**Results:**
- Headless Chrome (a scratch `vesper ui`): each view read as written.
- At phone width (390 px) nothing runs off the screen. A long Windows path in a detail line
  overflowed until detail lines were allowed to wrap.
- The first look found mode descriptions repeating their own name, now fixed.
- Tests: 14 in `tests/test_openclaw_views.py`; 361 page tests pass.

## What is left for the owner

1. `vesper core start`, or `vesper core startup on` to start it at sign-in.
2. Standing orders: say one, then `vesper orders approve N`.
3. Signal:
   - `vesper signal setup` names the two downloads: a Java 21 runtime into `tools/java`, and
     signal-cli into `tools/signal-cli`, its SHA-256 checked against the release page.
   - `vesper signal link` shows the code to scan in Signal on the phone (Linked devices). The
     terminal draws it with segno 1.6.6, the optional group `signal`, already in `.venv`.
   - `vesper signal on`.
4. Modes: nothing to do unless wanted. `vesper mode` shows them; "switch to work mode" uses one;
   `vesper mode bind signal personal` keeps Signal personal.
5. Places: `vesper places add home` (and `work`, ...), then `vesper nodes allow PHONE location`,
   and two tasks per place in the phone's automation app (arrive, leave) as that command prints.
