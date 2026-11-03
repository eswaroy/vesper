# Google sign-in, Google Calendar writes and Gmail — decision record

*2026-10-09 (checked against the system clock). The owner's explicit, written request, made at
the start of branch `assistant-capabilities` (from `origin/main` at `37b1eea`). Not a plan phase:
the plan places nothing like it before Phase 10, and this record is the same kind of
out-of-sequence, owner-requested record as `documents/ui-frontend-decision.md` and
`documents/local-models-decision.md`. Its smaller siblings, `reminders.*` and `web.search`, are in
`documents/capability-expansion.md`; the running handover for the whole branch is
`documents/assistant-capabilities-state-of-the-build.md`.*

## The decision

**2026-11-03 W06 addition:** the owner chose a local address book plus optional Google Contacts.
`vesper google auth --with contacts` now offers only `contacts.readonly`, through the existing
owner-typed terminal consent. It is not a default scope. Search returns candidate names and
addresses without selecting, editing, syncing or importing them. Local entries are explicitly
maintained with `vesper contacts`; chosen recipients are bound before drafting, and every send
still always asks. The owner enables the People API and grants any new permission themselves.
Exact scope, measurement, commands and upgrade boundaries:
[communication-workflows.md](communication-workflows.md). The historical deferred-Contacts
rows below describe the earlier decision and are superseded only within that W06 scope.

The owner asked for vesper to work with their **real, live Google account**: write to their
Google Calendar (create, move and cancel events) and use their Gmail (search, read, draft,
send). Both need the same thing first, a way for vesper to act as the owner at Google, so it is
built once:

1. **A shared Google sign-in** (OAuth 2.0, an installed "Desktop app" client): a one-time consent
   the owner gives in their own browser, a refresh token kept in the vault, short-lived access
   tokens made from it on demand and sent only as an `Authorization: Bearer` header.
2. **`gcal.create_event`, `gcal.move_event`, `gcal.cancel_event`**: ACTIONs on the owner's
   Google Calendar.
3. **`gmail.search`, `gmail.read`** (TOOLs), **`gmail.send`** (an ACTION) **and `gmail.draft`**
   (a draft kept on this machine: the owner's answer below).

It is **materially bigger than a tier-1 exception** (`capability-expansion.md`'s pattern): a new
kind of credential, a one-time interactive consent, a destination that is the owner's own account
at a third party, and a new question for `vesper undo`, which has only ever reversed changes to
files on this machine. Hence its own record.

### The owner's choices (2026-10-09, recorded as given)

| Question | Answer |
|---|---|
| Email method | Gmail, through Google's OAuth 2.0 (the brief) |
| Calendar target | A real, live calendar through OAuth, **not** the local `.ics` files `calendar.agenda` reads (the brief); Google Calendar |
| What may be sent to the owner's own Google account (event titles, mail search words, mail the owner sends)? | **"Personal OK, secrets never (Recommended)"**: up to HIGH (a personal matter such as "dentist appointment" may go to the owner's own calendar and mail); CRITICAL never (card numbers, Aadhaar/PAN/SSN, keys and passwords are always refused) |
| How should `vesper undo` reverse a change on Google's servers? | **"Additive, same journal (Recommended)"**: a new table beside the existing one in the undo journal (below) |

### What stays deferred, explicitly

| Not built | Why |
|---|---|
| Google Drive, Docs, Sheets, Contacts or any other Google API | Not asked for. The consent asks for no scope beyond the ones listed below. **Since 2026-10-17**: Drive (read-only, the folders the owner adds to the index) and Tasks are optional scopes the owner gives with `vesper google auth --with drive|tasks` (section "Deeper Google", below); Contacts and the rest stay unasked |
| Outlook / Microsoft 365 | The owner's target is Google; a second provider is a second decision |
| Reading the Google Calendar ("what's on my calendar") | `calendar.agenda` stays exactly as it is: local `.ics` files only. Reading Google's calendar through it was not asked |
| Summarising the inbox, drafting a reply from a thread | Would put mail content into a model prompt. Not built; the rule for when it is: section "Mail content and models". **Since 2026-10-17** the inbox is sorted by the local model only (`gmail.triage`, section "Deeper Google"); drafting a reply from a thread is still not built |
| Looking up a recipient by name | Recipients and attendees are **email addresses written in the request**, never a name turned into an address (that needs the contacts scope, and a guess would mail the wrong person) |
| An alert at an event's time | Google Calendar already alerts; vesper adds nothing |
| Running the consent from the web page, a trigger or voice | `vesper google auth` runs only when the owner types it at a terminal |

## The shared Google sign-in

**Where it lives: `src/vesper/capabilities/tools/google.py`** (the client: consent URL, the
loopback exchange, refresh to access token, the guarded API calls) **and `src/vesper/cli/google.py`**
(`vesper google auth|status|revoke`). Not `core/`: `core/` holds the request lifecycle and is never
specific to one outside service; this is a service client used only by capabilities and their
command, the same place and role as `capabilities/tools/web.py` and `lookup.py`.

**What the owner creates, once** (their own action in the Google Cloud console; vesper cannot and
does not do it): a project, the **Gmail API** and **Google Calendar API** enabled, an OAuth consent
screen (External, the owner as the only user) and an **OAuth 2.0 client of type "Desktop app"**.
Scopes, and never broader (never `gmail.modify`, `https://mail.google.com/` or full `calendar`):

| Scope | For | Google's own words |
|---|---|---|
| `https://www.googleapis.com/auth/calendar.events` | `gcal.*`: read, create, change and delete events | events only, not calendars' settings or sharing |
| `https://www.googleapis.com/auth/gmail.readonly` | `gmail.search`, `gmail.read` | "View your email messages and settings" |
| `https://www.googleapis.com/auth/gmail.send` | `gmail.send` | "Send email on your behalf" |
| `https://www.googleapis.com/auth/gmail.compose` | **not requested** (the owner's answer below) | "Manage drafts and send emails" |

**Drafts are kept on this machine (the owner's answer, 2026-10-09).** Checked that day against
Google's scope table: `gmail.send` only sends, and making a draft in Gmail needs
`gmail.compose`, which the brief's three scopes do not include. Asked, the owner chose local
drafts and no fourth scope:
- `gmail.draft` keeps the draft in vesper's own store on this machine and shows it in full.
- `gmail.send` sends a kept draft, or words written out, after Go ahead.
- A draft never appears in Gmail's Drafts folder, and making one changes nothing on Google's
  servers.

How `gmail.draft` is classified is settled when it is built (deliverable 5), on the reminders'
pattern: vesper's own store, never Google's.

**The OAuth client stays in "Testing", with the owner as its one test user (the owner's
answer, 2026-10-09).** The owner first chose "In production", unverified. Google then refused to
publish: "To publish your app, you must complete your configuration on the Branding page".
Google's help (checked that day) says an External app in production needs a home page link and
a privacy policy link on an authorized domain, and the owner has no website. Asked again, the
owner chose Testing. Its cost: Google ends a Testing app's sign-in **7 days** after consent,
so `vesper google auth` is needed about once a week. vesper says so in plain words when it
happens, and `vesper google status` shows the date. Moving to production later needs only those
two links; the client and the stored secrets stay as they are. The owner sets this in their own
console; vesper never does.

**Secrets** (vault only; `vesper secrets set <name>` for the first two; never pasted into chat,
never in a spec, trace, log or job row): `google_client_id`, `google_client_secret` (Google says
a Desktop app's secret is not truly confidential; it is still treated as a secret) and
`google_refresh_token` (written by `vesper google auth`, never typed by anyone).

**`vesper google auth`** (a terminal, the owner, explicitly; never the web page, a trigger, the
tray or voice): builds the consent address with **PKCE (S256)** and a random `state`, starts a
listener on **127.0.0.1 on an ephemeral port** that accepts exactly one request, opens the owner's
browser at Google's consent screen, takes the one redirect (checking `state`), stops listening at
once (and after 5 minutes regardless), exchanges the code for tokens at
`https://oauth2.googleapis.com/token`, and stores only the refresh token in the vault. `vesper
google status` names which of the three secrets exist and the scopes last granted (no network
unless `--check`); `vesper google revoke` revokes the token at Google and removes it, after
asking.

**Access tokens are never stored**: made from the refresh token when a capability needs one,
kept in memory until a minute before they expire, sent only as `Authorization: Bearer`, never
as a query parameter, never traced (the trace writer's redactor masks bearer tokens as well).

**Every call through vesper's guarded HTTP functions** (`capabilities/tools/web.py`): the address
through the egress gate and the public-host check, no redirect followed, a capped answer.
`web.post_json` already sends a header on one request and follows no redirect, so
`web.search` (deliverable 2) needed no change there. This client needs one additive
extension: the PATCH, DELETE and form-POST methods Google's APIs use, under the same rules.
**The ceiling is HIGH for the owner's own Google account** (the owner's answer). Every address
and every body vesper composes passes the egress gate at HIGH before it is sent, so a CRITICAL
value is refused with no override. That covers an event's title and notes, a mail's subject and
body, and a mail search. The token exchange's own body carries the client secret and the
refresh token and is not gated (Bluesky's sign-in is the precedent).

### As built (deliverable 3, 2026-10-09)

**`capabilities/tools/google.py`**:
- `sign_in`: PKCE S256, a random `state`, and a `Listener` on 127.0.0.1 with an ephemeral
  port. The listener answers one sign-in and a 404 to anything else. It serves a page with no
  script and a `default-src 'none'` CSP, and logs nothing, because the address it receives
  carries the one-time code.
- `Session`: the access token is a `SecretValue` held in memory only. `call()` sends it at the
  HIGH ceiling and renews it once on a 401.
- `revoke`: the token goes in a form body, never in an address. The local copy is removed
  whatever Google answers.
- `status`: names only.
- What Google granted, and when, is kept in `data/google/grant.json`: the scopes and the time,
  never a token.

**`vesper google auth|status [--check]|revoke`** (`cli/google.py`): `auth` refuses without an
interactive terminal. Each sign-in writes one trace row (`executed = google.auth`) with the
count of scopes granted. That command is added to the own-command lists in
`eval/metrics.py` and `eval/holdout.py`, so it is never counted as a request of the owner's.

**`web.py`**, additive only:
- a `ceiling` parameter on the egress check, NORMAL unless named;
- `post_form`, for the token endpoint;
- `request_json`: GET, POST, PUT, PATCH or DELETE, no redirect, every string in the body
  gated at the ceiling;
- `ServiceRefused`, which keeps the status and a short code (`invalid_grant`, `NOT_FOUND`) and
  never the service's prose.

**Redaction**: three new patterns, `google_client_secret` (`GOCSPX-`), `google_access_token`
(`ya29.`) and `google_refresh_token` (`1//`). The trace writer masks them, and the egress gate
counts them as credentials. The synthetic gate measure is unchanged (every kind 100/100).

**Remote undo**: built as designed below (`remote_changes`, `UndoJournal.remote`, reversers
in `REVERSERS`). No service registers one yet; gcal's arrives with deliverable 4.

**Checked live (2026-10-09)**:
- The owner ran `vesper google auth` from the branch's worktree, with `VESPER_HOME` set to
  their real home. Google granted all three scopes.
- `vesper google status --check` asked Google for one access token, and Google gave it.
- `data/google/grant.json` holds the three scopes and a time, and no token shape.
- The one `google.auth` trace row is `executed`, with `{"granted_scopes": 3}` and no token
  shape in any column.
- Without a terminal, `auth` refused and did nothing.

## Undo for a change on Google's servers

Every primitive `vesper undo` knows reverses a **file on this machine**. Creating, moving or
cancelling an event changes **Google's servers** (a draft does not: it is kept on this machine).
The owner chose the additive design:

- **A second table in the same journal, `data/undo/journal.sqlite`**: `remote_changes`, beside the
  existing `undo_journal`, which is not altered (its `CHECK` list of operations, its rows and its
  five primitives stay exactly as they are). One new primitive, `UndoJournal.remote(...)`, keeps
  the rule the file primitives keep: **the row is written and committed, with the state needed to
  reverse the change, before the call that makes the change**; then the call; then the row is
  marked done with what vesper left (the resource's id, and its `etag` so a later edit by
  anyone is noticed).
- **What is saved before each call**: for a create, nothing yet (the new id is recorded after);
  for a move, the event's full previous body (start, end, title and the rest); for a cancel, the
  same.
- **Undoing is a compensating call**, made by a reverser for that service, which `vesper undo`
  passes in (it needs the network and the owner's sign-in; without them the step is reported
  "needs Google" and left for a later undo, never dropped): a created event is deleted;
  a moved event gets its previous start and end back; a cancelled event is restored.
- **"Undo never overwrites", for a remote resource**: before reversing, the reverser reads the
  resource as it is now; if its `etag` is not the one vesper left (someone changed it since), the
  step is refused and reported, exactly as a file changed since vesper wrote it is.
- `vesper undo --list`, `--dry-run`, partial success and the undone request's `undone` mark work
  for remote rows as for file rows; `vesper forget` removes a request's remote rows too.

**A change that cannot be reversed is never treated as reversible because undo "could try"**:

## When it cannot be taken back: ALWAYS_CONFIRM

| Change | Confirmation | Reversible | Why |
|---|---|---|---|
| Create, move or cancel an event **with no attendee but the owner** | CONFIRM | yes | Nobody else is told; undo deletes, moves back or restores it |
| Create, move or cancel an event **with any other attendee** (or one already invited) | **ALWAYS_CONFIRM** | **no** | Google sends each attendee an invitation, an update or a cancellation that cannot be unsent: the reasoning `social.post_bluesky` applies to a public post. The gate says so: "this will notify N other people and cannot be taken back" |
| Make a draft | (deliverable 5) | yes | Kept on this machine, never in Gmail (the owner's answer): nobody is told, and it can be deleted |
| Send an email | **ALWAYS_CONFIRM** | **no** | Like the Bluesky post: nothing pre-approves it, not `--yes`, not a trigger, not a spoken yes |

Attendees are never assumed: a create has attendees only when the request writes email
addresses; a move or a cancel reads the real event first (below) and sees who is on it. Because
one capability can be either, the plan raises the effective level to IRREVERSIBLE when other
people would be told, and the gate then always asks (the spec cannot know in advance).

## Never from the words alone: read the real event first

`gcal.move_event` and `gcal.cancel_event` find the event the words describe in the real calendar
(the Calendar API, read-only, in the plan) and show it as Google holds it, with its time and its
attendees, before anything is asked; none found, or more than one, is a question, never a pick
(the discipline `gh.clone`'s plan follows for GitHub's real repository). The time a request
names is read by the same rules as a reminder's (no time without am/pm, no numeric date); an
event with a time and no length is one hour, and the gate shows that it was not said.

### As built (deliverable 4, 2026-10-09): `gcal.*`

**The words**, read by rules (`core/eventwords.py`, no model):
- **A create** is "add/put/schedule/book/enter/pencil in ... to/on/in my (google) calendar",
  "create a calendar event called ...", or "schedule/book/set up a meeting, call or
  appointment ...". Its time uses the reminders' rules unchanged. Its length comes from "for 30
  minutes", "for an hour and a half" or "from 1pm to 2:30pm", which needs am or pm on both
  ends. An event with a time and no length lasts an hour, and the gate says so. A date alone
  makes an all-day event.
- **Attendees** are only email addresses written in the request.
- **Moves and cancels** need an event word or "calendar". A move toward a readable time, or a
  cancel that names a day, also counts, unless the words name a file, task, reminder,
  subscription, order, backup, alarm, note or photo.
- **A move's new time** keeps what it does not say: "to 4pm" keeps the event's day, and "to
  monday" keeps its time and length. "To 5" is a question (am or pm?).

**The plan** (`capabilities/actions/gcal.py`):
- A create sends nothing.
- A move or a cancel lists the calendar (`q`, plus the day if one was named), matches every
  remaining word against the title, and refuses an event someone else organises. None found,
  or several, is a question, never a pick.
- The planned change says how many other people Google will tell (`notifies`). **The gate**
  (`safety/confirm.py`, additive) raises the level to IRREVERSIBLE for any such change: it
  always asks, says "this will notify N other people and cannot be taken back", and offers no
  undo.
- Every gate line says "your Google Calendar", never "your files". The plan's changes go in
  the existing `writes` row, so the page, the pill and the terminal needed no change.

**Apply** goes through `journal.remote` with `If-Match` set to the version the plan read, so
Google refuses (412) an event changed in between, and nothing changes. `sendUpdates` is `all`
only when people are on the event. **Checks**:
- `gcal_change_as_confirmed`: Google's own answer, read back, against the plan;
- `gcal_change_journalled`: reversible exactly when nobody else was told.

**Undo**: the gcal reverser (`REVERSERS`) deletes a created event, moves a moved one back, or
restores a cancelled one with `PATCH status: confirmed`. It does so only after reading that the
event is still at the version vesper left.
- **Found in the live check:** vesper's own later changes, each already undone, had moved that
  version on, so the original create could no longer be undone.
- **The fix:** a reversal hands the version it leaves to the latest earlier change on the same
  event. A test reproduces the sequence, and fails without the fix. An edit by anyone else
  still blocks the undo.

**Checked live (2026-10-09, the owner's yes, one owner-only test event, nobody notified)**:
- **From PowerShell, on a scratch home**:
  - `--dry-run` showed the gate.
  - create: 1,284 ms, verified.
  - reschedule, which found the real event: 2,082 ms, verified.
  - `vesper undo` moved it back.
- **On the web page (headless Chrome)**: the gate showed the event back at 09:00; Go ahead
  cancelled it in 1,613 ms, verified.
- **Restore**: `vesper undo` restored it. A read-only find then found it, which proves the
  restore on Google's side: 943 ms first, then p50 446 ms over 5, on battery.
- **Undoing the create** was refused, as described above, and the version fix followed.
- **Cleanup**: the test event was cancelled, and a find confirms nothing is left.

## Mail content and models

Mail is exactly what the personal-matters rules exist for. What `gmail.search` and `gmail.read`
return is shown to the owner and kept in the trace like any tool's result, after every CRITICAL
value in it is masked (a card number in a statement, a one-time code: the corpus rule) and the
result's sensitivity is recorded. **Nothing built here sends mail content to any model**: no
step feeds a tool's output into a prompt, and the interpreter reads only the request's own words.
A later "summarise my inbox" or "draft a reply to this thread" would be a new capability whose
model step takes mail as input, so it must take it through `core/providers.stream_chat` (the
egress gate, with the NORMAL ceiling of the free tiers: personal mail then goes to the local
model only), never around it.

### As built (deliverable 5, 2026-10-09): `gmail.*`

**The words**, read by rules (`core/mailwords.py`, no model):
- **A search** becomes a Gmail query: `from:` (an address or a name), `to:` (an address),
  `is:unread`, `is:starred`, `has:attachment`, `in:inbox`, "today", "this week", "the last N
  days", quoted phrases, and the rest of the words. A search that names the web, files,
  folders, arXiv or GitHub is never a mail search.
- **A read** is the newest message such a query finds.
- **A draft or a send** has its recipients as written addresses (never a name), a subject from
  "about ...", and a body after "saying", a colon, or in quotes. "draft", "write", "compose"
  and "prepare" only draft; "send", "email" and "mail" only send. Each capability has its own
  parameter sources, so the two can never cross.

**`gmail.search` and `gmail.read`** (`capabilities/tools/gmail.py`, TOOLs, NETWORK, AUTO, HIGH
ceiling):
- `gmail.readonly` cannot change a label, so looking never marks anything read.
- A search lists at most 25 messages; their headers are fetched five at a time.
- A read gives the plain text up to 8,000 characters. An HTML-only mail is read with the
  standard library's parser, never a script.
- **CRITICAL values are masked and secrets redacted** in everything returned, so neither the
  page nor the trace store holds them.
- No model sees any of it. These are tools; nothing passes their output to a model; and the
  past-conversations index keeps a tool's question, never its result. A test asserts that
  reading mail makes no model call.

**`gmail.draft`** keeps a draft in `data/mail/drafts.sqlite`, encrypted with the trace key. It
is a TOOL, classified like the reminders: it writes only vesper's own store, is reversible
(`vesper drafts delete N`), and runs without asking. It refuses CRITICAL content, and nothing
reaches Google. `vesper forget` and `purge` remove the drafts a request kept (`draft_id`).
`vesper drafts [--all | show N | delete N]`.

**`gmail.send`** (`capabilities/actions/gmail.py`) is IRREVERSIBLE and ALWAYS_CONFIRM, like the
Bluesky post:
- **The plan** checks the words at HIGH (CRITICAL is refused) and reads the owner's address
  from their Gmail profile for the From line. It takes a composed message or a kept draft
  ("send draft N"; with no number, only when exactly one is kept, and never a pick).
- **The gate** (two new optional fields on a planned change, `effect` and `undo`) says "it
  sends an email from your Gmail" and "it cannot be taken back: once Gmail sends it, it is
  delivered". Each other recipient counts as someone told.
- **Apply** sends once, as MIME (From, To, Subject, the words), and reads the message back
  from Sent. `mail_sent_as_confirmed` checks the SENT label, the subject, and every recipient.
  Nothing is journalled.

**Checked live (2026-10-09)**:
- **Read-only, on the owner's mailbox** (counts and timings only; no subject, sender or word
  was printed):
  - search verified 7 of 7: p50 1,800 ms, slowest 2,234. The first version fetched headers one
    after another, at p50 4,780 ms.
  - read verified 8 of 8: p50 1,250 ms.
- **The send** (the owner's yes): one email from them to their own address, through the web
  page. The gate showed the exact message and "this always asks: nothing can pre-approve it".
  Go ahead sent it, and Gmail's read-back confirmed it in Sent, in 2,643 ms.

## On the web page (deliverable 7, 2026-10-10)

The owner asked for the new capabilities on `vesper ui`. The rules above hold there unchanged.
- **The page shows the sign-in by name, never a value.** The Google view (`GET /api/google`)
  is `vesper google status`: client id and secret "stored" or "missing", signed in or not,
  since when, when Google ends it, and what was granted, in words.
- **Signing in is never a button.** `vesper google auth` appears as a command to copy, and the
  server has no route that reaches `sign_in` (a test reads `server.py` and the page's scripts).
- **A kept draft is sent by the typed request** "send draft N". The view's Send… button puts
  those words in the prompt and sends them, so `gmail.send` is reached by its trigger, the draft
  is read by rule, and the gate always asks. Nothing on the page can pre-approve it.
- **Undo for a Google change is offered on the request's result.** The page reads it from the
  request's own `remote_changes` rows (done and reversible), so an owner-only event's result has
  an undo link. A change that notified anyone is journalled as not reversible and shows none.
- **Found on the way:** the sign-in lives in Credential Manager, but its grant record lives
  under the vesper home. A home without the record said all three permissions were "not
  granted". `google.status` now returns `recorded`, and both the command and the page say
  "not recorded in this vesper home" instead.

## Emails vesper writes (2026-10-10, the owner's request)

The owner asked: "if I say to generate an email (on some context) first it should generate it,
and when I say send it to X person it should do it, or save it as a draft; whenever I say to
show a particular draft it should show it; if I say some changes to it, it should make those
using local models or API models". Three capabilities and one rule of the session do it; the
rules above hold unchanged.

- **`mail.compose`** (COMPOSITE): `model.compose_email` writes a subject and body from the
  person's words, and `gmail.draft` keeps them at once, on this machine, shown in full. It is
  offered only when the words say "email" (or "mail") and give none of its words
  (`email_brief_in_request`, read by the same rule as `gmail.draft` and `gmail.send`, so the
  three never overlap). "Draft a polite reply declining ..." names no email: a model answers it.
  Nobody need be named yet; the draft says "to nobody yet".
- **`mail.revise`** (COMPOSITE): reads a kept draft, `model.revise_email` changes it as asked,
  and `mail.update_draft` keeps the new words **with the old ones beside them**
  (`vesper drafts revert N`). Nothing is sent.
- **`mail.show_draft`** (TOOL): one draft, every word, from vesper's own store.
- **Sending is unchanged**: `gmail.send`, IRREVERSIBLE and ALWAYS_CONFIRM, the whole email in
  the gate. "send it to X" sends the draft in focus to X; a draft to nobody is refused until
  someone is named.

**What a model sees.** The person's words about the email, or a kept draft and the change asked
for, with **every email address replaced by "the recipient"**: the model needs none, and an
address alone would make the words HIGH and keep them off the hosted models. The words then go
through `core/providers.stream_chat` like any request: NORMAL to the ladder (Gemini first), a
personal brief or draft (HIGH: "my landlord", "my doctor") **to the local model only**, and
CRITICAL never. This is the first model step that takes mail-shaped text as input, and it takes
it the way the section above requires. **A message from the inbox never reaches it**: these
steps read only the owner's own drafts store, never Gmail.

**"it" means a draft only in focus** (`core/session.draft_in_focus`): when the request just
before, in the same conversation, wrote, showed or changed that draft. A request that names
another thing ("the report", "my documents folder", "the meeting") is never about the draft.
"draft 3" and "the draft" (the one written or changed last) work any time. The binding is shown
and recorded like a file's (`decision_detail.references`, kind `draft`).

**Never the person's facts invented**: a name, date or figure only they know is a
`[to fill in: ...]` mark, counted and shown, like `doc.compose`.

## `calendar.agenda` stays as it is

`calendar.agenda` reads the owner's `.ics` files and nothing else; `gcal.*` changes the owner's
Google Calendar and reads it only to find the event a change names. The names say which is which
(`calendar.*` local and read-only, `gcal.*` Google and live), and every result and gate line says
"Google Calendar" where Google is touched. `calendar.agenda`'s anti-trigger on add/book/move/
cancel wording is **kept**, not removed: it keeps write requests off the read-only capability
whatever their meaning scores, while `gcal.*`'s own triggers take those words. The two never
compete: an anti-trigger hides only its own capability (the resolver's `held_back.rule`).

## Deeper Google (2026-10-17, feature 9 of `documents/engineer-features.md`)

The owner asked for every recommendation built, and this one said of itself: "each needs a new
permission, which is your call". So the permission stays the owner's: nothing below asks Google
for anything until they choose to.

**Two optional scopes, given only at the owner's own sign-in.** `vesper google auth --with drive`
adds `drive.readonly` (read, never change, anything in Drive; vesper reads only the folders the
owner adds to the index), `--with tasks` adds `tasks` (vesper keeps to its own list, "vesper").
A sign-in keeps what was granted before (the weekly renewal of a Testing client must not drop
it); `--without NAME` stops asking. `grant.json` records them, `vesper google status` says which
were "not asked for", and whatever needs one says the command (`google.NotGranted`). Google's own
403 is told apart by its machine reason, never its prose: a scope the sign-in lacks
(`ACCESS_TOKEN_SCOPE_INSUFFICIENT`) gives the same command, and an API not switched on in the
owner's Cloud project (`SERVICE_DISABLED`) says to enable the Google Drive API or the Google Tasks
API in the console, a step only the owner can take. `gmail.modify` stays unasked: the inbox sort
changes nothing in Gmail (no label, nothing marked read).

**Free time and focus time** need no new scope (`calendar.events` reads events). `gcal.free_slots`
counts what Google counts as busy (shown as free, declined, cancelled and working-location events
never are) and `gcal.block_focus` makes an event nobody else is on, through the remote journal
like any `gcal.create_event`: `vesper undo` deletes it.

**Mail content and models, for the sort.** The rule above ("through `stream_chat`; personal mail
to the local model only") is kept and made stricter for `gmail.triage`: its model step is
`local_only`, so the executor offers it the local rung alone and **no mail of the owner's reaches
a hosted model from it, whatever its sensitivity**; without the local model nothing is read.
Newsletters are told by their headers, never by a model. Every action item must be grounded in its
own message (its words, its names, its deadline) or it is dropped and counted. Action items become
reminders only when asked, after the gate (`reminders.from_mail`, CONFIRM): the words are a model's
reading of the owner's mail, not the owner's own.

**Google Tasks** follows the calendar's undo design: each change in Google is a `remote_changes`
row (service `gtasks`), a task vesper made is deleted and one it completed is reopened, each only
if unchanged since; the list stays. Which task stands for which reminder is kept as ids only
(`data/google/tasks.json`).

**Drive** is read into a mirror in vesper's own data folder, which is then an ordinary corpus
source: every chunk is classified by the egress gate as any file's is, and `--local-only` keeps a
folder's text off every hosted model. The mirror is plaintext on this disk, like the library's
copies; removing the folder deletes it. File and folder ids and export formats are what leave the
machine, to the owner's own account.
