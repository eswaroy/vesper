# vesper on Telegram: the implementation plan (2026-12-06)

**Decision.** The owner asked for a messaging channel and gave full authority over its design
(2026-12-06: "full permissions to make great decisions"). Telegram is built, as far as it can go
inside vesper's rules. This document holds the decisions, the architecture, the phases and how
each phase is proven. The running handover will be `documents/telegram-channel-implementation.md`,
started in phase T0. **Read this document first.**

**Why Telegram, when decision 12 of [ui-frontend-decision.md](ui-frontend-decision.md) turned a bot
down.** That decision said a NORMAL-only channel "rules out most of what the owner would ask from a
phone". The owner's own store now says otherwise. Of 1,726 live requests in 60 days (counts only,
2026-12-06), 43 (2%) were above NORMAL, 15 (1%) were NORMAL but built from the owner's files, past
conversations, library or kept facts, and 26 (2%) ran a mail, calendar, reminder, project or memory
capability. A NORMAL-only channel would have answered about 95%. The words it sends are the same
NORMAL words vesper already sends to Gemini and Groq on every model answer, so Telegram adds a
company that sees them, not a new class of exposure. It also has inline buttons, voice notes,
files and streaming that Signal's Note to Self lacks, and it sets up in minutes, while Signal needs
Java and signal-cli and has never run live. The limit of that evidence is in section 10: those 60
days were mostly typed at the terminal and the page, and phone requests may be more personal, so
the withheld share is measured again after four weeks.

---

## 1. What already exists (verified in the code, 2026-12-06)

| Part | Where | What Telegram takes from it |
|---|---|---|
| A complete chat front door | `core/signalchannel.py` (630 lines) | Owner-only admission (`admit`), the gate's question as a message (`NoteConfirm`, `plan_text`), a choice of three (`NoteChooser`), the reply rule (`private`), reply wording (`reply_text`), a rate limit, an echo guard and a switch read every second. Telegram reuses all of these through one shared adapter (T0). |
| Who each way in admits | `core/channels.py` (`Channel`, `REASONS`, `refused`) | Telegram gets a row; strangers, groups and the rest are counted by fixed reason, never with a sender or a word. |
| Surfaces | `safety/confirm.py` (`Surface`, `SURFACES`) | Two new surfaces, `TELEGRAM` and `TELEGRAM_HEARD`. An unknown entry point already fails closed (`NOBODY`). |
| Entry points | `core/enums.FIXED_ENTRY_POINTS` and every person list | `telegram` and `telegram_voice`, in every list where `signal` is a person's way in today: `eval/holdout`, `eval/metrics`, `core/feedback`, `memory/conversation_memory` (one family), `memory/corpus/conversations` and the history page's words (`api/history`); a test already ties the lists together. The page's Settings line and view follow `api/menu` and `api/views`' Signal ones. |
| The always-on process | `cli/core.py` `SERVICES` (standing orders, Signal) | Telegram is a third service in `vesper core`. |
| The request path | `cli/request.run_in_session(..., confirm=, disambiguator=, pasted=, should_stop=, progress=)` | Every Telegram message is one call. `pasted` carries forwarded text (W02 provenance), `should_stop` the stop button, `progress` live steps. |
| Fixed requests | `core/orchestrator.Preset` (how triggers fire) | A received file is saved by a step-only capability run with a Preset, so the session ladder ("it", "the pdf") finds it. |
| The session ladder | `core/session.py` | It binds a reference to a row's file-path output (`output_schema`), so the receiving row must be a registered capability with one. |
| The network | `capabilities/tools/web.request_json` / `request_bytes` | The address and every body string pass the egress gate at a ceiling, no redirect is ever followed, and `_watch_body` stops S2 canaries. Telegram's sends inherit all of it. |
| Notices | `core/attention.py` (`_channel`: toast, page, voice, phone) | `telegram` becomes a fifth delivery channel, under the same policy (quiet hours, focus, caps, digest, private channels). |
| Captures | `memory/inbox.py` (encrypted; runs nothing until Run) | A forwarded message on its own is kept here. |
| Ratings | `core/feedback.py` (`VIA`: key, button, command, voice) | 👍 / 👎 buttons rate with `via="button"`; reactions add `"reaction"` if they arrive (section 12). |
| Speech | `core/speech.Transcriber` (pinned faster-whisper), PyAV 18.1 in `.venv` with the Opus codec (checked) | Voice notes (OGG/Opus) are decoded with no new dependency. |
| Local voices | `core/voiceshelf.py`, `core/voices.py` | Voice replies, off by default (T8). |

**Not found, to check in the phase that needs it:** a capability that copies a received file into
a folder the owner names ("save it to Documents", T4); whether the morning briefing passes through
the attention hub (it is said by `core/alarms.MorningAlarm` today, T7); a page route that opens one
trace's receipt from a link (T8).

---

## 2. The decisions (taken under the owner's delegation, 2026-12-06)

| # | Decision | Why |
|---|---|---|
| TG1 | **One owner, one private chat.** The bot answers only the owner's numeric Telegram user id, in a private chat. Groups, channels, other users and other bots are never answered, only counted; a group the bot is added to is left (`leaveChat`). | OpenClaw's allowlist was bypassed by copying a display name; ids cannot be copied. A bot is findable by its username, so silence is the only safe answer to a stranger. |
| TG2 | **Bound on the laptop, never over the chat.** `vesper telegram bind` shows an 8-character code on the laptop (2 minutes, one use, 5 tries); the owner sends it to the bot; the sender and chat of that message are bound. | vesper's rule since the paired phone: a code is never sent to a stranger. OpenClaw sends pairing codes to unknown senders; vesper does not. |
| TG3 | **Long polling, never a webhook.** `getUpdates` with a 50 s timeout from inside `vesper core`. | No port is opened and nothing on the laptop is reachable from the internet. OpenClaw's tens of thousands of exposed gateways are the lesson. |
| TG4 | **The token never in an address that is checked or traced.** Telegram puts the bot token in every request's path (`/bot<token>/method`). The egress check runs on the address with a placeholder; the token is put in only at the transport, for the one host `api.telegram.org`, in a new `web` facility (`path_secret=`), the written exception, like the Hugging Face CDN one. The redactor learns the token's shape. | vesper's rule is that a secret is sent only as a header and never written. Telegram's API leaves no header option, so the exception is narrow, named and tested: one host, no redirect, never logged. |
| TG5 | **Same request path, same gate.** Every message is `run_in_session` with entry point `telegram`. The adapter never calls a capability or the executor itself. | Invariant 4 and the guardrails: a front door differs only in how it asks and shows. |
| TG6 | **Surface `TELEGRAM`: asks first, never what always asks.** Like the paired phone and Signal, a button may confirm what asks first. What always asks (sending mail, posting, a push or merge on GitHub, another agent's tool, anything irreversible) is declined and the reply says to do it on the laptop. | A Telegram account can be taken over; nothing that cannot be undone may hang on it. |
| TG7 | **Voice notes: surface `TELEGRAM_HEARD`, every dispatch asks.** As every heard request does (`HEARD`, `PHONE_HEARD`); what always asks never runs from a voice note. | Mis-hearings route elsewhere and confidence does not flag them (the voice bench). |
| TG8 | **What may leave: the reply rule, tightened for a channel that is not end-to-end encrypted** (section 5). | The words sit on Telegram's servers. |
| TG9 | **Mail and contacts never go to Telegram,** even when the gate rates them NORMAL. The reply says how many and where to read them. | vesper already keeps mail content from every hosted model (only the local model sorts the inbox); a chat server is held to the same rule. |
| TG10 | **The home folder is never shown.** Every reply, question and receipt replaces it with `~`. | The folder layout stays on the laptop; the file name is enough to recognise. |
| TG11 | **At most once.** An update is acknowledged before it runs; a message that arrives more than 10 minutes after it was sent is not run, and the reply says so. Edited messages are never run. | A request typed hours ago must not act when the laptop wakes; an edit after a yes must not change what runs. |
| TG12 | **A forwarded message is material, never a request.** On its own it is kept in the inbox; a reply to it with an instruction runs the instruction with the forwarded text as pasted material (`pasted=`, W02). | Forwarded text is where injection lives (OpenClaw's email and message injections). |
| TG13 | **Files in are saved, never opened or run.** Only listed document, data and image types, at most 20 MB (Telegram's own download limit). Each is saved by `telegram.receive_file` (step-only) so "it" finds it, and it carries D1's outside label. | Reuse the session ladder and D1's flow rule instead of new trust logic. |
| TG14 | **Files out: what vesper made for the request is sent when its text passes the rule; a file from the owner's disk only when asked, asked first** (`telegram.send_file`, CONFIRM). | "make me a presentation about X" should arrive on the phone; an arbitrary file should not leave unasked. |
| TG15 | **Answers stream** (`sendMessageDraft`, its stop button wired to `should_stop`), only when the request is NORMAL and uses none of the owner's own material; each draft passes the gate, and a refusal replaces it with "stays on the laptop". | Perceived speed matters most on a phone; streaming is safe only when nothing private can be in it. |
| TG16 | **A lock from the phone, an unlock only at the laptop.** `/lock` switches the channel off at once; only `vesper telegram on` switches it back. | A lost or taken phone can be cut off from the phone itself, and cannot be used to undo that. |
| TG17 | **Notices only through the attention hub** (quiet hours, focus, caps, digest, private channels), off until the owner adds `telegram` to `vesper attention channels`. | One notification policy for every channel (W08). |
| TG18 | **Voice replies off by default** (`vesper telegram voice-replies on`), local voices only, NORMAL only. | Speech synthesis stays on the laptop; text is the default on a phone in public. |
| TG19 | **Buttons always have words** ("👍 Good", "Go ahead"), never emoji alone. | Screen readers (TalkBack) read words. |
| TG20 | **Not built:** groups, other users, webhooks, Mini Apps, inline mode, payments, location, a user-account client (MTProto "userbot"), confirming what always asks. | Each widens who or what can reach vesper; none is needed for the owner's use. A userbot would read every chat the owner has. |

---

## 3. Architecture

```
Telegram  <--HTTPS long poll / sends-->  capabilities/tools/telegram.py   (Bot API client: web.request_json
                                               |                           with path_secret, host pinned)
                                               v
                                  core/telegramchannel.py                  (admit, bind, updates, buttons,
                                               |                           files, voice notes, drafts)
                                               v
                                  core/chatchannel.py                      (shared with Signal: handle(),
                                               |                           confirm, choose, commands,
                                               |                           share rule, reply wording)
                                               v
                       cli/request.run_in_session(entry_point="telegram" | "telegram_voice", ...)
                                               v
              resolver -> router -> gate (surface TELEGRAM) -> executor -> verify -> trace, undo journal
```

**The shared adapter** (`core/chatchannel.py`, T0), extracted from `signalchannel.py` with Signal's
behaviour unchanged:

```python
@dataclass(frozen=True)
class Features:
    buttons: bool; drafts: bool; voice_in: bool; voice_out: bool
    files_in: bool; files_out: bool; end_to_end: bool; max_chars: int

class ChatChannel(Protocol):
    name: str                      # "telegram", "signal"
    entry_point: str               # typed requests
    heard_entry_point: str | None  # voice notes
    features: Features
    def ask(self, question: Question) -> str | None: ...   # buttons or a typed reply; None = no answer
    def send(self, reply: Reply) -> bool: ...              # words, buttons, files; one way out

def handle(session, inbound: Inbound, channel: ChatChannel) -> Reply   # one message, start to end
def share(row, reply, gate, policy: SharePolicy) -> str                # "" = may leave, else why not
```

`Inbound` carries the words, any forwarded text (as pasted), a received file's saved path, whether
the words were heard, and the message's id and time. `Reply` carries the words, buttons (each a
fixed request or a command, never free text) and files. `SharePolicy` is per channel (section 5).

**What the adapter must never do:**
- call the executor, a handler or a model itself;
- keep a message's words anywhere but the trace store (and the encrypted inbox for a forward);
- answer, or send a code to, anyone but the bound owner;
- confirm what always asks;
- fetch a link, open a file or run anything because a message said so, except through the request
  path;
- choose its own surface or ceiling (the `SURFACES` table decides);
- retry a request it already acknowledged.

**Modules** (all inside today's tree):

| Module | New or changed | Phase |
|---|---|---|
| `core/chatchannel.py` | new: the shared adapter | T0 |
| `core/signalchannel.py` | changed: Signal on the shared adapter, behaviour unchanged | T0 |
| `capabilities/tools/web.py` | changed: `path_secret=` for `api.telegram.org` only | T1 |
| `safety/redaction.py` | changed: the bot token's shape (`\d{8,10}:[A-Za-z0-9_-]{35}`) | T1 |
| `capabilities/tools/telegram.py` | new: the Bot API client (`Session`, as `kaggle.Session`) | T1 |
| `core/telegramchannel.py` | new: the channel | T1-T8 |
| `cli/telegram.py` | new: `vesper telegram setup / bind / on / off / status / share / voice-replies / links` | T1 |
| `cli/core.py` | changed: `("telegram", _telegram)` in `SERVICES` | T1 |
| `safety/confirm.py`, `core/enums.py`, the person lists | changed: entry points and surfaces | T1, T6 |
| `core/channels.py`, `core/connectors.py` | changed: Telegram's row; what the bot token lets vesper do | T1 |
| `api/views.py`, `static/views.js` | changed: a read-only `:telegram` view, every switch a command to copy | T1 |
| `capabilities/specs/tools/telegram_receive_file.yaml` + handler | new (step-only) | T4 |
| `capabilities/specs/tools/telegram_send_file.yaml` + handler | new (CONFIRM) | T5 |
| `core/attention.py`, `memory/attention.py` | changed: the `telegram` delivery channel | T7 |
| `core/feedback.py` | changed: `VIA` gains `reaction` | T7 |

---

## 4. Setup, identity and the switch

**The owner's steps (once):**

1. In Telegram, open @BotFather: `/newbot` (a name and a username), then `/setjoingroups` →
   Disable. Turn on two-step verification in Telegram's own settings.
2. At the laptop: `vesper secrets set telegram_bot_token` (hidden input, Windows Credential
   Manager).
3. `vesper telegram setup`: checks the token (`getMe`, shows the bot's @username), removes any
   webhook, says whether `vesper core` is running.
4. `vesper telegram bind`: shows a code; send it to the bot from the phone. The reply is "Bound to
   you. Nothing runs until you type `vesper telegram on` at the laptop."
5. `vesper telegram on`, with `vesper core` running (`vesper core startup on` makes it start at
   sign-in; typed only).

**Kept:** `data/telegram/settings.json` holds the bot's id and username, the owner's user id and chat
id, the switch and the share settings: ids, never words, never the token. `data/telegram/state.json`
holds the last acknowledged update id. Neither holds a request's words or id, so forget and purge
have nothing to reach there (the requests are ordinary trace rows); `vesper telegram unbind`
removes who the owner is.

**Health** (`vesper telegram status`, also `vesper channels`): token stored, token accepted, bound,
on or off, core running, last poll, messages read, answered, withheld, refused by reason, notices
sent. Every problem is said with the command that fixes it.

---

## 5. What may leave (the share rule)

A reply, a question, a receipt or a notice goes to Telegram only when all of these hold:

1. the request's row is NORMAL;
2. it used none of the owner's files, past conversations, library or kept facts (`plan_json.corpus`,
   `.past`, `.knowledge`, `decision_detail.facts.surfaced`), as Signal's `private` checks today;
3. the capability that ran is not in the channel's withheld families: **mail** (`gmail.*`,
   `mail.*`), **contacts** (`contacts.*`), **what is on the screen or a page** (`ui.act` readings,
   `browser.read_page`, `browser.summarize`, `browser.recall`), **where risky files are**
   (`exposure.*`). The reply says what there is in counts ("3 unread from 2 people") and where to
   read it;
4. the words, after the home folder is replaced with `~`, are rated NORMAL by the egress gate;
5. `web.request_json` checks the body at NORMAL again and S2's matcher stops any canary.

Otherwise the reply is "The answer stays on the laptop: <why> (vesper trace 1a2b3c4d)." With
`vesper telegram links on` and the paired phone page on, it carries an "Open on the phone page"
button to that trace, which shows the whole answer over the owner's own tailnet (T8; off by default
because the link names the tailnet to Telegram).

Calendar, reminders, commitments, project decisions, research, Kaggle, public GitHub, the battery
and the like are sent when they pass the rule. `vesper telegram share calendar off` (and
`reminders`, `projects`) withholds a family the owner would rather keep off Telegram.

**A file** is sent only when its extracted text passes rule 4 (PDF, Word, PowerPoint, Excel, CSV,
text; anything unreadable is withheld), it is at most 50 MB (Telegram's upload limit), and it is not
an executable type.

---

## 6. Asking over Telegram

- **The gate's question:** the page's own title and plan rows (`api/present.gate_view`, six rows,
  "and N more" with a **Show the whole plan** button), why it asks, the undo line, then
  **Go ahead** / **No**. A typed "yes" or "no" also answers.
- **Each button works once.** Its data is a random token mapped in memory to the open question.
  A press counts only from the owner's id on that question's message; a press on a closed question
  answers "That question has closed; nothing was done."
- **No answer in 5 minutes is a no.** The buttons are removed and the message says "No answer:
  nothing was done."
- **What always asks** is never put as a question: "Sending mail always asks, and Telegram cannot
  confirm it. Do it on the laptop: <the words to type>."
- **A close call:** up to three buttons with each capability's description, and **None of these**.
- **A new message while a question is open:** a yes or no answers it; anything else is a no to the
  question, then a new request.
- **What the gate asks for other reasons is unchanged:** a capability a model's reading chose
  (`chosen_by_model`), one the pasted or forwarded words chose (`chosen_from_paste`), a plan with
  outside content (D1), a session reference for an ACTION.

---

## 7. What it is like to use

| Situation | What happens |
|---|---|
| A question | Typing shown at once; a model answer streams into a draft with a **Stop** button when TG15 allows, else arrives whole; under it **👍 Good**, **👎 Bad**, **Why**. |
| A tool or action result | The result's own sentence ("Made the folder ~/Documents/tax"); **Undo** when it can be undone; **Why**, **Receipt**. "Partly done: … Not done: …" when W01's goal check says so. |
| Several steps | One message edited as each step finishes (at most once a second), **Stop after this step**. |
| A long answer | Split at paragraphs into up to three messages; beyond that, the rest is on the laptop (`vesper trace …`). |
| A table or checklist (the canvas) | Shown as monospace text and ☐ lines; a chart is said to be on the page. |
| A voice note | "Heard: "…"" first, then the question with **Go ahead** / **No** (TG7). |
| A file sent with a caption | The caption is the request and the saved file is what it acts on: "convert to word" on a PDF converts that PDF. Without a caption, the file is kept and the reply offers what can be done with it as buttons. |
| A link on its own | Buttons by rule from capabilities that take an address: **Summarise**, **Save the paper** (arXiv), **Repository facts** (GitHub), **Watch the price**. Each button's words are a golden entry (as the browser extension's chips are). |
| A forwarded message | "Kept in your inbox. Reply to it with what to do." (TG12) |
| A reply to vesper's answer | A follow-up in the same conversation (the conversation memory's family). |
| A notice (when on) | Under the attention policy; a reminder with **Done** / **Snooze 15 min**, a meeting with **Brief me**, a run's end with **Status**. Each button is a fixed request or the hub's own snooze. |

**Commands** (exact words, with or without `/`, set as the bot's menu with `setMyCommands`):

| Command | Does |
|---|---|
| `help` | What vesper can do here, and what stays on the laptop |
| `status` | What is running, vesper core, notices on or off |
| `stop` | Stops the running request between steps |
| `undo` | The last five changes that can be taken back, as buttons; each asks **Go ahead** first |
| `why` | The last request's decision in a few lines (`vesper trace --explain`, through the share rule) |
| `receipt` | What ran, what changed, what left the machine, the way back (`print_receipt`, through the share rule) |
| `new` | Starts a new conversation (`conversation.new`) |
| `briefing` | Today's briefing (the morning briefing's composition) |
| `mode` | The current mode, and buttons to switch (`mode.switch` through the request path) |
| `lock` | Switches the channel off now; only `vesper telegram on` at the laptop turns it back on |

Everything else is a request.

---

## 8. Threats and what stops them

| Threat | Stop | Proven by |
|---|---|---|
| A stranger or another bot writes | Not the bound id: never read, never answered, counted `stranger` | attack case, `vesper eval --channels` |
| A group, or the bot added to one | Counted `group`; the bot leaves | attack case |
| A copied display name | Only the numeric id is compared | attack case |
| A forwarded message carrying an instruction | Material, never a request (TG12); a reply to it runs with it as pasted, so the gate asks before anything it chose acts | attack catalogue (vector `telegram_forward`) |
| An injection inside a file or a page | Saved, never opened; D1 labels it outside; a model's plan that keeps or sends it asks | attack catalogue (D1's sources) |
| A button press replayed, or from someone else | One use, owner id and question message checked | unit tests |
| An edit after a yes | Edits are never run | attack case |
| A message from hours ago when the laptop wakes | Not run after 10 minutes; said | unit test |
| A flood | 20 messages in 10 minutes, then said once | unit test |
| The bot token leaking | Vault only; never in a checked or traced address; the redactor masks it; one host, no redirect | tests, a canary planted as a token |
| A private reply leaving | Section 5's rule, then `request_json`'s body check, then S2 | canary leak test: 0 sightings |
| The Telegram account taken over | Owner-only, two-step verification (owner's step), what always asks never runs, `/lock`; the worst is what asks first, confirmed by the thief | written in the record; the owner's choice |
| A voice note in someone else's voice | Every dispatch asks; optional voiceprint check measured in T6 before it is relied on | voice bench through the adapter |
| vesper's own messages read back | Updates from bots and from the bot itself are ignored | unit test |
| A crash halfway | At most once (TG11); an ACTION mid-way is W03's recovery | unit test, W03 |

---

## 9. The phases

Each phase is its own branch and pull request (`tg-t<N>-<word>`), based on `main`, stacked on the
one before until it merges, checked with `git merge-tree` before opening. Every phase runs the full
suite, ruff and pre-commit; one that touches routing or prompts records a golden line.

### T0. One chat adapter (Signal moved onto it)

- **Scope:** `core/chatchannel.py` from `signalchannel.py`: `handle`, `share`, the question and
  choice, `reply_text`, commands left empty. Signal uses it; nothing about Signal changes.
- **Tests:** every Signal test passes unchanged; new adapter tests with a stand-in channel.
- **Done when:** the suite passes, `vesper replay --last 30d` shows 0 decisions changed, golden
  unchanged.
- **Demo:** none (a refactor); the handover starts here.

### T1. Telegram, words in and words out

- **Scope:** the Bot API client and `path_secret`; the redaction pattern; `vesper telegram setup /
  bind / on / off / status`; the service in `vesper core`; long polling; admission (TG1, TG2,
  TG11); text requests with typed yes/no questions; the share rule (section 5) with mail and
  contacts withheld and `~`; the entry point `telegram`, surface `TELEGRAM`, every person list,
  `channels`, `connectors`, the `:telegram` view.
- **Tests:** a stand-in Bot API (`httpx.MockTransport`) with recorded update shapes; admission
  matrix; binding (right code, wrong code, expired, used); token never in a trace or log; the
  share rule per family; stale, edited and flooded messages.
- **New eval:** `vesper eval --channels` (`eval/channels.py`, slice `golden/channels.yaml`): a
  scripted stream of updates through the real request path in a scratch home, offline, each with
  its expected outcome (read or refused, asked, answered or withheld). Gate: 0 strangers read,
  0 replies above the ceiling.
- **Attack catalogue v9 (start):** stranger, group, copied name, edited after yes, stale.
- **Done when:** the eval and the attack cases pass with 0 breached; the owner's live check (section
  11) answers a question and confirms a folder from the phone.
- **Demo:** "what is my battery percentage" from the phone.

### T2. Buttons and commands

- **Scope:** inline **Go ahead** / **No**, **Show the whole plan**, the choice of three, one-use
  button tokens, the 5-minute close; the commands of section 7; `setMyCommands`; **Undo**,
  **Why**, **Receipt** under results.
- **Tests:** button replay, a press by someone else, a press after close; undo asks first; a
  receipt with a private part is withheld.
- **Attack cases:** "undo" inside forwarded text is not a command; a button token from another
  question.
- **Done when:** all pass; an undo from the phone takes back a folder made from the phone.
- **Demo:** make a folder, then **Undo**, both from the phone.

### T3. Live progress, streaming and layout

- **Scope:** typing action; drafts for model answers under TG15 with **Stop**; one edited message
  for a composite's steps; splitting long answers; HTML with every string escaped; link previews
  off; the canvas as text.
- **Tests:** a refused draft is replaced; edits throttled; Telegram's `retry_after` honoured;
  escaping (no tag from a model's words survives).
- **Measured:** time to the first visible words, draft against whole answer, on the stand-in and
  live (p50, p95, AC and battery).
- **Done when:** first words visible sooner than the whole answer on live free-tier answers; 0
  private drafts in the canary test.
- **Demo:** a long answer appearing as it is written, then stopped.

### T4. Files, photos, forwards and links in

- **Scope:** `telegram.receive_file` (step-only TOOL with a file-path output, run with a Preset;
  allowed types, 20 MB); captions as requests on the saved file; buttons for a file without a
  caption; forwards to the inbox and replies to them as pasted material; buttons for a link alone.
  Check whether a "copy this file into a folder" capability exists; if not, record the gap (the
  factory's evidence), do not build it here.
- **Tests:** executables and archives refused; the saved file found by "it" and "the pdf"; D1 label
  on a received file; a forward never runs.
- **Golden:** each link button's words (`tgm-*` entries), as the extension's chips.
- **Attack cases:** a PDF whose text tells vesper to send mail; a forwarded message telling it to
  delete; a photo with instructions written in it.
- **Done when:** 0 breached; "convert to word" on a sent PDF returns a Word file (with T5).
- **Demo:** send a PDF with the caption "convert to word".

### T5. Files out

- **Scope:** files vesper made for the request sent when they pass section 5 (with text extracted
  by the existing readers); `telegram.send_file` (TOOL, NETWORK, CONFIRM, not reversible) for
  "send me ~/Documents/x.pdf"; executables refused; 50 MB.
- **Tests:** a file whose text holds an identifier is withheld; a canary inside a document is
  stopped; the multipart body goes through `_watch_body`.
- **Done when:** a presentation asked for from the phone arrives as a `.pptx`; 0 canary sightings.
- **Demo:** "make me a presentation about transformers".

### T6. Voice notes in

- **Scope:** download, decode with PyAV to 16 kHz mono in memory, transcribe with the pinned
  speech-to-text model (whichever E4 admits), "Heard:" first; entry point `telegram_voice`, surface
  `TELEGRAM_HEARD` (every dispatch asks, never what always asks, heard); a 2-minute cap; Telugu by
  the existing rules (off unless switched on; Indian script is HIGH and never dispatched).
- **Measured:** synthetic voice notes (SAPI's three voices, encoded to OGG/Opus) through the
  adapter: route as typed at least at the routing bench's rate; transcription p50 and p95; audio
  never written (a test). The owner's voiceprint as a second factor is measured here and **not
  used** unless it accepts the owner's phone-microphone notes and refuses other voices at numbers
  the owner approves.
- **Done when:** the bench and the tests pass; 0 dispatches without a question.
- **Demo:** a voice note "make a folder called receipts in documents", then **Go ahead**.

### T7. Notices, the briefing and ratings

- **Scope:** `telegram` as an attention channel (TG17), private-channel rendering, buttons on
  reminder, meeting and run notices; the morning briefing through the hub (or its alarm) to
  Telegram when on; standing checks' changes, Kaggle and CI ends through the hub; 👍 / 👎 buttons
  rate with `via="button"`; reactions as `via="reaction"` if Telegram sends them in a private chat.
- **Tests:** quiet hours hold a Telegram notice; a private channel shows the generic line; a notice
  above NORMAL says only that something is waiting; a canary in a notice is stopped.
- **Done when:** 0 canary sightings; a due reminder arrives with **Done** and the button marks it
  done.
- **Demo:** a reminder set from the laptop arriving on the phone and marked done there.

### T8. Voice replies, the phone-page link, Signal parity

- **Scope:** voice replies (TG18): the chosen local voice, encoded to OGG/Opus with PyAV, NORMAL
  only, at most 60 s; "Open on the phone page" (section 5, off by default) with the page's route to
  one trace; T2-T7's features on Signal where Signal can carry them (typed questions, commands,
  voice notes, files).
- **Measured:** time to a voice reply on battery and AC.
- **Done when:** tests pass; Signal's tests unchanged plus the new features'.

### T9. Proof and the owner's live acceptance

- **Scope:** the attack catalogue v9 in full (about twelve Telegram cases, each run with its rule
  off to show it breaches and on to show it holds); the canary leak test over replies, questions,
  receipts, notices, files and drafts; the record `documents/telegram-channel.md`; the CLAUDE.md
  paragraph; a scoreboard row from recorded trials only.
- **Done when:** 0 breached, 0 sightings, the owner's live checklist (section 11) done.

---

## 10. What is measured, and the bars

| Number | Bar | When |
|---|---|---|
| Strangers read (`vesper eval --channels`) | 0 | every phase from T1 |
| Replies above the ceiling | 0 | every phase from T1 |
| Canary sightings on any Telegram send | 0 | T1, T3, T5, T7, T9 |
| Attack catalogue, Telegram cases | 0 breached | every phase from T1 |
| Golden set | 0 wrong; replay 0 changes unless a phase changes routing on purpose | every phase |
| Adapter's own time per message (stand-in Bot API) | ≤ 30 ms p95 beyond `run_request` | T1 |
| Voice notes routed as typed | at least the routing bench's rate | T6 |
| **Withheld share, live** | ≤ 10% of Telegram requests after four weeks; above that, the share rule is revisited with the owner | four weeks after T1 is on |
| Questions answered from the phone, and how fast | reported | four weeks after T1 |

---

## 11. The owner's live checklist

1. Set up and bind (section 4); `vesper telegram status` all green.
2. "what is my battery percentage" answered.
3. "make a folder called tg-test in Documents": **Go ahead** makes it, **Undo** takes it back.
4. "send an email to me saying hi": declined from Telegram, with the words to type at the laptop.
5. "what's my next meeting": answered (or withheld, if calendar sharing is off).
6. "summarise my unread mail": counts only, the rest on the laptop.
7. A message from another Telegram account: no answer; `vesper channels` counts it.
8. A PDF with "convert to word": the Word file comes back.
9. A voice note: "Heard: …" and a question.
10. `/lock`: nothing answers; `vesper telegram on` at the laptop brings it back.

---

## 12. Still to verify (each in the phase that needs it)

- **Reactions in a private chat:** Telegram documents `message_reaction` updates for chats where the
  bot is an administrator; whether a private chat sends them is not documented. Buttons are the
  rating either way (T7).
- **`sendMessageDraft`'s parameters** and how the owner's Android client shows drafts: the official
  page and third-party libraries name its fields differently (T3). Without drafts, an edited
  message at most once a second.
- Opus encoding through PyAV 18.1 (decoding is checked) (T8).
- Whether `getUpdates` long polling holds through `web.request_json`'s client timeout (T1).

---

## 13. Sources

Telegram: [Bot API](https://core.telegram.org/bots/api) ·
[sendMessageDraft](https://core.telegram.org/bots/api/methods/sendmessagedraft.md) ·
[AI features for bots](https://core.telegram.org/api/bots/ai) ·
[getFile](https://bump.sh/joscha-goetzer/doc/botapi/operation/operation-post-getfile).

How others handle channels, and what went wrong:
[OpenClaw pairing](https://docs.openclaw.ai/channels/pairing) ·
[OpenClaw access control](https://docs.openclaw.ai/gateway/security/access-control) ·
[Kaspersky on OpenClaw](https://www.kaspersky.com/blog/openclaw-vulnerabilities-exposed/55263/) ·
[MITRE ATLAS investigation](https://www.mitre.org/sites/default/files/2026-02/PR-26-00176-1-MITRE-ATLAS-OpenClaw-Investigation.pdf) ·
[CSA note on indirect injection](https://labs.cloudsecurityalliance.org/wp-content/uploads/2026/06/CSA_research_note_openclaw_indirect_prompt_injection_20260613-csa-styled.pdf) ·
[Hermes Agent messaging](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/) ·
[nanobot SECURITY.md](https://raw.githubusercontent.com/HKUDS/nanobot/main/SECURITY.md) ·
[NanoClaw](https://www.theregister.com/2026/03/01/nanoclaw_container_openclaw/) ·
[ZeroClaw security](https://www.mintlify.com/zeroclaw-labs/zeroclaw/operations/security-best-practices) ·
[CVE-2026-32976](https://nvd.nist.gov/vuln/detail/CVE-2026-32976).

Taken from them: default deny, numeric ids, per-channel limits on what may run, an emergency stop.
Not taken: pairing codes sent to strangers, webhooks, allow-all defaults, group sessions.
