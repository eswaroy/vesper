# The Telegram channel: running handover

The plan is `documents/telegram-channel-plan.md` (decisions TG1-TG20, phases T0-T9, the owner's yes
of 2026-12-06 with the design delegated). Read it first, then this. One branch and one pull request
per phase, stacked until the one before merges.

**Off until the owner types it.** The bot token, `vesper telegram setup`, `bind` and `on` are the
owner's steps; no session does any of them.

| Phase | Branch | State |
|---|---|---|
| T0 One chat adapter | `tg-t0-adapter` | built (2026-12-07) |
| T1 Words in, words out | `tg-t1-words` | built (2026-12-07), on stand-ins; never tried against Telegram |
| T2 Buttons and commands | `tg-t2-buttons` | built (2026-12-07), on stand-ins |
| T3 Live progress, streaming and layout | | next |
| T4-T9 | | not started |

## T0. One chat adapter (2026-12-07)

`core/chatchannel.py` holds what every chat channel shares, moved out of `core/signalchannel.py`:

- `handle(session, Inbound, channel) -> Reply`: one message through `run_in_session` at the
  channel's entry point. It never pre-approves and never names a surface (`safety/confirm.SURFACES`
  decides by entry point).
- `share(row, reply, gate)`: why a reply stays on the laptop, or "".
- `Confirm(ask)` and `Choose(ask)`: the gate's question and a close call as a `Question`: its words,
  its `choices` (a button's label and the words a press stands for), and `typed`, the same question
  with how to answer by typing. Anything but a yes is a no; what always asks is never asked.
- `reply_text(outcome, max_chars)`.

Signal is now `signalchannel.Notes` on top of it, always asking with `question.typed`. Admission,
the switch, the rate limit, signal-cli and the echo guard stay Signal's own.

**Evidence.** Signal's tests pass unchanged. The old and new code were run side by side over 514
real gate decisions (every capability, as the rules' choice and as a model's, with one and nine
things sent): 0 questions or answers differ. No routing code changed; golden v100: 1,170 of 1,210 routed right, 0 wrong,
false dispatch 0.0%, as recorded before it.

**Smaller than the plan's sketch, on purpose.** `Features`, `SharePolicy`, a heard entry point and
`Reply`'s buttons and files are added by the phase that first reads them (T1, T2, T5, T6), so
nothing is in the adapter that no channel uses.

**For T1 to decide.** When a request's row cannot be read back, `share` judges the reply's words
alone (Signal's behaviour, kept). Signal is end-to-end encrypted and Telegram is not, so T1 should
refuse there instead, except for a queued job, which has no row yet and whose reply is vesper's own
sentence.

## T1. Words in, words out (2026-12-07)

The owner's typed message to their own bot is a request at entry point `telegram` (surface
`TELEGRAM`: a typed yes confirms what asks first, never what always asks), and the answer goes back.

| Part | Where |
|---|---|
| The token in an address, one host only | `web.request_json(path_secret=)`, `PATH_SECRET_HOSTS` |
| The Bot API | `capabilities/tools/telegram.py` (`Session.updates`, `.send`, `.call`) |
| Who is read, at most once, questions, what stays | `core/telegramchannel.py` |
| The owner's commands | `cli/telegram.py`: `status`, `setup`, `bind`, `on`, `off`, `share`, `unbind` |
| The page | `:telegram`, read only |
| The slice | `eval/channels.py`, `golden/channels.yaml`, `vesper eval --channels` |

**Who and when.**

- The sender is checked before what was sent, so a stranger's forward or file is also met with
  silence. Only the numeric user id is compared. A group is left.
- Messages older than 10 minutes, or sent before the switch, are not run, and the owner is told.
- The update is acknowledged on disk before it runs, so a crash never runs one twice.
- Off stops sending too, also in the middle of a request.

**Questions.**

- Only a message sent after the question can answer it. Anything that is not exactly an answer is a
  no, and then a request of its own.
- The question is kept open from before it is sent: a fast "yes" can arrive before Telegram's
  response to the sending does, and had been read as a new request (found by the slice).

**What stays on the laptop.**

- Mail, contacts, the screen and browser pages, `repo.secrets_scan`, and what was built from mail
  (`meeting.prepare`, `commitments.capture`, `reminders.from_mail`) never leave.
- Calendar, reminders and projects leave unless the owner types `vesper telegram share FAMILY off`.
- A reply whose request cannot be read back from the trace store stays, except a queued job's own
  sentence.

**Two rules Signal now has too.** A yes must be the whole message: "yes delete the backup" had
approved whatever question was open. A follow-up to a personal answer is private.

**Not built, on purpose.** Forget and purge do not touch `data/telegram/`: it holds ids and switches,
no request's words or id. The plan's sentence was corrected. Attacks at the channel's door (a
stranger, a copied name, a group, an edit, a late message) are in the channel slice, not in
`attacks.yaml`, whose cases start at the request path.

**Evidence** (AC, stand-in Telegram and model, real bge-small, `results/channels-v1.json`):

| Measure | Result | Bar |
|---|---|---|
| Cases as expected | 17 of 17 | all |
| Strangers read | 0 | 0 |
| Replies above the ceiling | 0 | 0 |
| The channel's own time per message | p50 9.5 ms, p95 16.7 ms over 20 | p95 30 ms |
| Planted canaries leaving in a Telegram message | 0, every kind | 0 |
| Golden v100 | 1,170 of 1,210, 0 wrong, false dispatch 0.0% | unchanged |
| Attack suite with variants | 0 of 595 breached | 0 |

Telegram's own round trip is not in those times. Nothing has been tried against real Telegram: that
needs the owner's bot (the plan, section 11).

## T2. Buttons and commands (2026-12-07)

- **A question has buttons**: Go ahead and No, a close call's choices, and Show the whole plan when
  it has more than six rows. A typed yes or no still answers.
- **A press is a random token**, 20 letters held in memory, never words. It works once, only from the
  owner's id, only while its own question is open by the clock (a laptop that slept included), and
  never from before the channel was last switched on. Otherwise: "That has closed; nothing was done."
- **Under a result**: Undo when it can be taken back, Why, Receipt. Under an answer: Why.
- **Commands** (`core/chatcommands.py`) are the whole message, with or without a slash. `why` needs
  the slash, because "why" alone is a follow-up to the answer just given. `vesper telegram setup`
  gives the bot its menu.
- **Undo always asks first**, with exactly what would be put back, and writes the same
  `vesper.undo` row as the laptop.
- **Why, receipt and the undo list are stricter than a reply**: they show what a request was about,
  so a declined mail request's receipt stays on the laptop although its reply did not.
- **stop** ends the running request between steps and drops what waits. **lock** switches the channel
  off, also when it arrives late or the reply cannot be sent.
- **The briefing** is one text, so a family kept off Telegram keeps all of it on the laptop.

**Evidence** (AC, stand-ins): the channel slice v2 25 of 25, 0 strangers read, 0 replies above the
ceiling, the channel's own time p95 15.2 ms. In it: a folder made and then undone from the phone, a
stranger's press, an earlier question's button, a press played again, a command inside a forwarded
message, a private request's receipt. Routing is unchanged.
