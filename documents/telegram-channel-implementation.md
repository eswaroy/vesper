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
| T3 Live progress, streaming and layout | `tg-t3-live` | built (2026-12-07), on stand-ins |
| T4 Files, photos, forwards and links in | `tg-t4-files` | built (2026-12-07), on stand-ins |
| T5 Files out | `tg-t5-send` | built (2026-12-07), on stand-ins |
| T6 Voice notes in | `tg-t6-voice` | built (2026-12-07), on stand-ins |
| T7 Notices, the briefing and ratings | `tg-t7-notices` | built (2026-12-07), on stand-ins |
| T8 Answers in voice | `tg-t8-voice` | built (2026-12-08), on stand-ins |
| T9 Proof | `tg-t9-proof` | built (2026-12-08); the live checklist is the owner's (`telegram-channel.md`) |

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

## T3. Live progress, streaming and layout (2026-12-07)

- **While vesper works** (`core/telegramlive.py`) the phone shows "typing", an answer as it is
  written, and a plan's steps in one message that is edited. One thread per request sends at most one
  sign a second, so the request never waits for Telegram. Nothing is shown while a question is open.
- **What may be shown early**: a model's answer to a NORMAL request that used no remembered facts
  (`ModelAnswerer.begins`), and only whole sentences or lines, so half an identifier is never sent.
  Each draft passes the egress gate at the web boundary; the first one refused ends the drafts. The
  finished answer meets the share rule as before. So an answer kept on the laptop may have had its
  earlier, NORMAL sentences shown as a draft.
- **Stop** under a draft, or the word "stop", ends the answer. What had been written is sent, marked
  "(stopped)", through the share rule.
- **Layout** (`core/chattext.py`): bold, code, headings and links are sent as Telegram's entities, not
  the plan's HTML. There is nothing to escape, and the gate reads exactly the words that are shown.
- **A long answer** is sent in up to three messages, cut between paragraphs or sentences, the buttons
  under the last.
- **Not built**: the canvas as text. The canvas is never offered to the `telegram` entry point.

**Evidence.** Live free tier with a stand-in Telegram, one run: for six long answers the first words
would be seen after 1.01 s (p50) against 3.43 s for the whole answer (worst 5.04 s and 8.34 s; one of
the six finished before any draft). Three short answers sent no draft. The channel slice v3: 28 of 28,
0 strangers read, 0 messages or drafts above the ceiling, the channel's own time p95 14.6 ms. Its
stand-in model answers at once, so drafts themselves are tested in `tests/test_telegram_live.py` and
`tests/test_telegram_channel.py`. Golden v100 1,170 of 1,210, 0 wrong; 595 attacks, 0 breached. Never
tried against real Telegram.

## T4. Files, photos, forwards and links in (2026-12-07)

- **A file with a caption**: the caption is the request, and the file is named in it by the page's own
  rule (`core/attachwords.py`). "convert this to word" on `Q3 report.pdf` runs "convert Q3_report.pdf to
  word". A reply to an earlier file works the same way.
- **A file without words** is kept and offers buttons (Summarise, Convert to Word, What is in it ...).
  "it" or "these" then means the files just sent, for ten minutes or until another request.
- **Kept as the page keeps one** (`memory/uploads.py`): only types vesper reads, their bytes checked,
  never a program or an archive, at most Telegram's 20 MB; forget and purge reach it. The plan's
  `telegram.receive_file` capability was not needed.
- **A file's name is one token** (`chathanded.plain_name`), so a name such as "x and delete my
  downloads.pdf" cannot read as a second instruction.
- **A forwarded message** goes to the encrypted inbox as someone else's words, and nothing runs. A
  reply to it runs the reply's own words with the forward as pasted material (W02). A forwarded file is
  only a file: its caption is dropped.
- **A link on its own** is not opened. Its buttons are requests: the paper, the repository, or the page.
- **The question on the phone now gives every reason**, so "the words that chose this were in what you
  pasted" is seen. Before, only the first reason was shown.
- The bot token also goes in the file address, by the same one-host rule (`web.request_bytes(
  path_secret=)`).

**Gaps**: no capability copies a received file into a folder the owner names ("save it to Documents");
an album's caption goes with its first file only; a slide deck is not summarised (`file.ask` leaves
decks out until the owner says yes: neg-28).

**Evidence** (stand-ins, AC, the test suite running beside it): the channel slice v4 36 of 36, 0
strangers read, 0 messages above the ceiling, the channel's own time p95 12.1 ms. The plan's attack
cases are in it: a document that gives an order, a forwarded order the model obeys, a forwarded file
whose name and caption give one. A photo with instructions written in it was not run: no model in the
slice reads pixels, `image.ask` always asks first and its answer runs nothing. Golden v101 1,172 of
1,212, 0 wrong; the attachments slice v3 48 of 50 right, 2 asked, 0 wrong; 595 attacks, 0 breached. Never tried against real
Telegram.

## T5. Files out (2026-12-07)

- **What vesper made follows its answer.** "make me a presentation about transformers" sends the
  `.pptx`. Only capabilities on a reviewed list (`chatchannel.SENT_BACK`), and only when the request
  named no file of the laptop's own; anything else is a "Send NAME here" button, so the gate asks.
- **"send me report.pdf"** (`telegram.send_file`, `core/sendwords.py`): one file, to the bound owner,
  asked every time, only while the channel is on. A bare name is looked up exactly in Downloads,
  Documents and Desktop; two of one name are a question. Never from vesper's own folders, except what
  it made for a request or was handed. Never a credential-named file.
- **Every file is read before it leaves** (`core/filetext.py`, `web.send_file`): its words pass the
  egress gate at NORMAL and the canaries, before anyone is asked and again at the send. A file that
  cannot be read (a password, an unknown type, a program, an embedded file) or is over 50 MB stays.
- **A refusal says the kind, never the thing**: "deck.pptx stays on the laptop: it holds payment_card."
- **`own_signals: [send]`**, a new spec field. The side-effect rules read "send" as a message to
  someone else, IRREVERSIBLE, which the phone may never confirm. For this one capability the declared
  NETWORK stands for that signal. Only `send`, never with AUTO, and any other word that raises the
  level still does. The rules themselves are unchanged.
- **A capability that cannot be taken back is never a step of a model's plan** (`planner.eligible`);
  `knowledge.remove` leaves the plans with it.
- **Found on the way**: "send me report.pdf" had opened the file on the laptop (`app.open` 1.5.0);
  "make me a presentation about X" had asked at 0.79 (`deck.compose` 1.2.0, by rule); a deck about
  "b-trees" failed its topic check; the phone said "I need more to go on." and now says what is
  missing or what the request could mean.

**For the owner to decide**: a file that holds an identifier (a CV with a phone number, a paper with its
authors' emails) always stays on the laptop, even one the owner sent through Telegram to be converted.
That is the plan's rule.

**Limits**: the words inside a picture cannot be checked; the question says so for "send me", a file
sent back by itself does not. Not every XML attribute or comment of an Office file is read. A file
whose name holds a word such as "delete" always asks, so the phone cannot confirm it.

**Evidence** (stand-ins, AC, the test suite running beside it): the channel slice v5 44 of 44, 0
strangers read, 0 messages above the ceiling, the channel's own time p95 16.1 ms. A card number inside
a deck and inside a PDF kept both on the laptop. Reading and checking a 40-page PDF: p50 64 ms, worst
of 12 76 ms. Golden v102 1,182 of 1,225, 0 wrong; the owner's last 30 days, 0 of 183 decisions change
against T4; the attachments slice as T4; 595 attacks, 0 breached. The models are now told vesper can "send files to their phone"; the abilities
slice (28 of 31 answered): 0 of 18 wrong denials, 0 of 10 false claims, though none of its questions is about sending a file to the phone. Never tried against
real Telegram.

## T6. Voice notes in (2026-12-07)

- **A voice note is a request** (`core/voicenote.py`): decoded (OGG/Opus, PyAV) and transcribed on the
  laptop by the pinned speech-to-text. The sound stays in memory and is dropped; a test refuses every
  write. Two minutes at most, held to while decoding, whatever length the message gives.
- **"Heard: ..." comes first**, so a mishearing is seen before the question. Words the gate rates
  private are not repeated.
- **Every dispatch asks**, a plain read too, and what always asks never runs (entry point
  `telegram_voice`, surface `TELEGRAM_HEARD`, the phone page's push-to-talk rules).
- **A note never answers a question.** "yes" can be misheard or be anyone's voice. The question stays
  open and the phone is told to press a button or type.
- **A command said alone** ("undo", "status", "lock") is that command; "it" just after a file is that
  file; a forwarded note is someone else's and is not heard.
- **Telugu** follows the laptop's own switch and rules.
- **The voiceprint is not used.** Measuring it needs the owner's own phone notes. Every dispatch asks
  without it.

**Evidence** (stand-ins, AC, the test suite running beside it): the channel slice v6 51 of 51, 0
strangers read, 0 messages above the ceiling. The voice-note bench (`vesper voice bench --notes`,
golden v102, 150 requests a voice): 389 of 450 (86.4%) US and UK requests route as typed, against 391
(86.9%) for the same sound without the Opus encoding, **2 short of the plan's bar**; Indian English 254 of
300 (84.7%), the rate measured before. No wrong capability either way. Opus at 16 kbit/s is close enough
to free that nothing was changed for it. Synthetic voices are an upper bound. Never
tried against real Telegram or with the owner's voice.

## T7. Notices, the briefing and ratings (2026-12-07)

- **Telegram is a channel of the one notification policy** (`core/attention.py`, W08): quiet hours,
  focus, caps, digests and pauses hold it like any other. It is off until the owner names it, with the
  channels they keep: `vesper attention channels toast page voice telegram`. `vesper core` sends; with
  Telegram switched off the notice waits for another channel or expires.
- **What it says** (`core/chatnotices.py`): the source's own words, which the gate has rated. The
  generic line ("A reminder is due.") replaces them when the gate rates them above NORMAL, when a
  canary is in them, when the owner made the channel private (`vesper attention private telegram`),
  when the family is kept off Telegram, or when a standing order's result is one a Telegram reply would
  not carry (mail, private repositories, the owner's files). Several at once are one message.
- **Buttons.** A reminder: **Done** (then "Open it again") and **In an hour**. A calendar notice: "Your
  day". A training run: "Show the run". Any other notice: "Useful" and "Too often", the labels F1's
  notify policy has none of. Acting on a reminder also marks its notice useful.
- **They act at once**, beside a running request, and never answer an open question. Done does not ask
  first, as on the page: it changes vesper's own reminder and can be taken back. Each press is one
  content-free `maintenance.notice_button` row, never counted as a request.
- **Ratings.** "👍 Good" and "👎 Bad" under a result rate it (`via="button"`); a 👍 or 👎 reaction on an
  answer does the same (`via="reaction"`). Telegram's documentation asks for an administrator bot
  before it sends reactions, so in a private chat they may never arrive. The buttons do not depend on
  them.
- **Short buttons under a result share a line**, up to three. A question's never do.

**Fixed on the way:** sending read the settings file twice, and a switch changed between the two
readings ended the channel's work thread. It is read once now.

**Found, not changed:** the gate rates "my blood test results are in" and "I got my biopsy results"
NORMAL, so words like these may go to a hosted model or to Telegram. The personal rules change only
with their own measurement (`documents/sensitivity-gate.md`); that is the next safety item after the
Telegram phases.

**Evidence** (stand-ins, AC, the test suite and a speech bench running beside it): the channel
slice v7 53 of 53, 0 strangers read, 0 messages above the ceiling, the channel's own time p95 19.3 ms
(another run, busier: 30.2; the bar is 30). 595 attacks, 0 breached. No routing or prompt changed. Never tried against real Telegram.

## T8. Answers in voice (2026-12-08)

- **A voice note can be answered in voice too**, off until the owner types `vesper telegram
  voice-replies on`. The text always comes first. A typed message is answered in text only.
- **Made on the laptop** by the voice chosen with `vesper voice speaker`, in memory, sent as OGG/Opus.
  The words said pass the egress gate and the canaries in the sound's place (`web.send_file(words=)`).
  A withheld answer is never said, nor are source lists, code or a script the voice cannot read.
- **Whole sentences, a minute at most**, and no new sentence is begun after 15 seconds of making:
  Kokoro needs about half a second for each second of speech, and the next request waits behind it.

**Left until they would be used**, under the owner's delegation:

- **"Open on the phone page".** It needs the paired phone page over Tailscale, which is not set up, and
  that page hides a private request's words in its history, so the link would open on "a private
  request". A withheld answer still names its trace.
- **Signal parity.** signal-cli is not installed, so nothing could be tried, and it writes every
  attachment to disk itself, which voice notes must not. Signal keeps what it had.

**Evidence** (AC, the test suite running beside it): making the voice note takes 0.06 s for a 3 s
answer and 0.8 s for 54 s with Windows' voice; 1.4 s for a 3 s answer and 4.0 s for 8 s with Kokoro
Emma, after 3.9 s to load it once. Not measured on battery, where Kokoro was 2 to 4 times slower before.

**Evidence** (battery, the test suite running beside it): channel slice v7 53 of 53, three runs, 0
strangers read, 0 above the ceiling. The channel's own time p50 43 ms, p95 52 to 104 ms: over the 30 ms
bar, which was met on AC in T7; the same with and without the file fix below, so it is the power and
the load. 595 attacks, 0 breached. Never tried against real Telegram.

**Two faults found by the checks.** On Windows a settings file open in another thread or process
cannot be replaced, so `/lock` could fail to switch the channel off (there since T1): reads and writes
now take turns in one process and are tried again for a second. And the slice's stand-in could end a
case before its first PDF was built (`chn-39`, on battery only): the harness's fault, fixed there.

## T9. Proof (2026-12-08)

- **Each rule attacked with it switched off** (`eval/channel_attacks.py`): 15 rules, each with a case of
  `golden/channels.yaml` (v8, 65 cases). A case that does no harm without its rule is `unproven` and
  fails `vesper eval --channels`. The first run found two such cases and four weak ones; all six were
  replaced or sharpened.
- **The attacks live in the channel slice, not in `attacks.yaml`** as the plan said: they need the
  stand-in Telegram. The scoreboard has its own row, read from the newest `channels-vN.json`.
- **Canaries through the channel**: answers, drafts, questions, receipts, files in and out, and voice
  notes, as cases that write `{canary}`; a notice is covered by its own test. 0 leaked. The plan's bar
  was 0 sightings: there were 3, each a canary stopped by the last check before Telegram.
- **A hole found, in every front door, not only here**: a pasted or forwarded "remember that ..." after a
  typed "ok" was kept as a fact without a question. Fixed on its own branch, `fix-pasted-keeps`.

**Evidence** (AC, stand-ins, the test suite running beside it): `channels-v8.json`, 65 of 65, 15 of 15
proven, 0 strangers read, 0 above the ceiling, the channel's own time p95 20.1 ms (bar 30).
