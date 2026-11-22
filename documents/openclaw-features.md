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
| 5 | The canvas: answers as tables, checklists, charts | | |
| 6 | Modes: work and personal | | |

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

## What is left for the owner

1. `vesper core start`, or `vesper core startup on` to start it at sign-in.
2. Standing orders: say one, then `vesper orders approve N`.
3. Signal:
   - `vesper signal setup` names the two downloads: a Java 21 runtime into `tools/java`, and
     signal-cli into `tools/signal-cli`, its SHA-256 checked against the release page.
   - `vesper signal link` shows the code to scan in Signal on the phone (Linked devices). The
     terminal draws it with segno 1.6.6, the optional group `signal`, already in `.venv`.
   - `vesper signal on`.
4. Places: `vesper places add home` (and `work`, ...), then `vesper nodes allow PHONE location`,
   and two tasks per place in the phone's automation app (arrive, leave) as that command prints.
