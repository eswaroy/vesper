# W13: phone capture, notifications and continuity

Started 2026-11-07 from merged W12 (`main` `ef17502`, PR #85). Branch `roadmap-w13-phone`, open as
[PR #86](https://github.com/eswaroy/vesper/pull/86).
Status: implemented and verified on synthetic evidence and a headless-browser check through a
stand-in for `tailscale serve`; the owner's own phone, tailnet and closed lid are theirs to try
(section 8). The owner merges.

**The owner's idea:** "if I am somewhere and got some idea or thing to do with vesper but my laptop
is closed or turned off, with my phone I want to tell my system to do that task." W13 builds it in
four steps, in the order the owner accepted.

**The owner's answers (2026-11-07):** the phone is Android; a notification may travel through
Google's push service **as long as it carries no content**; vesper may start at sign-in, off until
the owner switches it on; voice notes recorded while the laptop is away **may be kept on the phone**
until the laptop is back (the owner's written exception to "audio is never stored", for the phone
only: the laptop still keeps no audio, it transcribes and drops it).

## 1. What changed for the person

- **A closed laptop that is plugged in stays reachable** (`vesper remote stay on`), and vesper can
  start by itself when they sign in (`vesper remote startup on`). Both are off until typed.
- **The phone hands things in at any time**: an idea, a request, a link, text or a file shared from
  another app, a voice note. When the laptop cannot be reached (closed on battery, off, no network)
  the phone keeps them, encrypted, and sends them when it can. **Nothing handed in runs by itself**:
  it waits in the inbox until the owner presses Run, and then the normal gate asks.
- **"Run it when I'm plugged in" / "when I'm back at my desk"**: the capture waits for that, and the
  owner is told when it comes true. Still nothing runs until Run.
- **The phone sees what is going on**: what is running, what is waiting for them and the exact
  question, longer work, what the laptop is doing (plugged in or on battery), and a coding agent's
  work, with its patch, checks and an Apply that asks first.
- **A notification that says nothing**: "vesper needs you. Open it to see." The words are read from
  vesper over the tailnet once the page opens, never from Google.
- **A fingerprint for approvals** (optional, per phone): once enrolled, saying yes from the phone
  needs it for that one question. Saying no never does.
- **A lost phone** is revoked from the terminal or the laptop's page and refused from its next call.

## 2. Staying reachable (`core/reachable.py`, `capabilities/actions/signin.py`, `cli/remote.py`)

A sleeping laptop freezes every desktop program, so the working case is a laptop that stays on with
its lid closed. Read on this laptop: Modern Standby (S0 low power idle, network connected), Wi-Fi
only, the lid set to sleep plugged in and on battery, the idle-sleep timer at 7,200 s.

- `vesper remote stay on` (typed, asked first) changes **one** Windows setting: the lid action
  **while plugged in** to "do nothing" (`powercfg /setacvalueindex ... LIDACTION 0`; the setting is
  hidden, so it is read with `/qh`). On battery the lid stays as it was, so a laptop unplugged and put
  in a bag still sleeps. `off` restores **the exact value it found**, kept when it was switched on.
- `StayAwake` holds the system up (`SetThreadExecutionState`, continuous, system required) **only
  while the switch is on and the laptop is plugged in**, released otherwise. It reads the thermal
  zone once a minute (`Win32_PerfFormattedData_Counters_ThermalZoneInformation`; 45-46 C here at
  rest) and, at 90 C three readings running, puts the laptop to sleep once: nobody is there to
  notice a hot laptop in a bag. It holds again below 75 C.
- `vesper remote startup on` (the owner's yes, off until typed) writes one value, `vesper`, in their
  own `HKCU\...\Run` key: `pythonw.exe -m vesper.cli.main ui --background`, with nothing on screen.
  `pythonw` has no stderr, so a failed start is kept in one line (`data/remote/background.txt`) and
  said by `vesper remote stay`. Found on the way: a failed load left a thread alive and the process
  stayed up doing nothing; it now stops.
- `vesper remote stay` with nothing is a read-only check of each piece the idea needs.

## 3. Two levels of pairing (`api/remote.py`)

The W12-era rule (a token lives only in this run's memory, eight idle hours) would lock the phone
out after every restart, which is exactly when the owner is away. So there are two levels:

- **known**: a token this laptop gave, used within 30 days. Only its SHA-256 is kept, in
  `data/remote/devices.json`. A known phone may only hand things in (`CAPTURE_PATHS`: add, file,
  voice, the fingerprint check, its own level). Everything else answers 423 "locked".
- **full**: known, and paired or unlocked **in this run**, used within 8 hours. In memory only, so a
  restart or eight idle hours drop a phone back to known. Unlocked by a fresh pairing code from the
  laptop, or by the phone's fingerprint once enrolled.

The file is re-read when its stamp changes, so `vesper remote revoke N` at a terminal reaches a
running `vesper ui` on the phone's next call. Every other W12 check is unchanged: the owner's own
tailnet login over HTTPS, never Funnel, the page's own origin, `ui_remote` and the `PHONE` surface.
**What always asks is never confirmed from the phone** (`not_from_the_phone`).

## 4. The fingerprint (`api/passkey.py`)

A phone that stays known must not approve just by holding a token: a stolen, unlocked phone could.
WebAuthn, with no library: `cryptography` and a small CBOR reader, the checks the specification
lists for a relying party that asks for `none` attestation (the pairing code is what vouches for the
phone). The key is a platform passkey, user verification required, ES256 on P-256, the relying
party the tailnet name. Purposes: `enroll` (needs full access), `unlock`, and `answer:<question>`.
A challenge lives 120 s and is used once; a replayed counter is refused. With a fingerprint
enrolled, a yes from that phone needs one **for that question** within 90 s, used once.

## 5. Handing things in (`memory/inbox.py`, `api/phone.py`, `static/capture.*`, `sw.js`, `queue.js`)

- **The inbox** is its own store, encrypted with the trace key (`data/inbox/`). Each item keeps the
  owner's words apart from anything shared into it: on Run, shared text goes to the request as
  pasted material (W02's provenance), so it can never choose an action unasked. Files are sealed with
  `safety.protected.seal`; a voice note is decoded in memory, transcribed by the page's own Whisper,
  and the audio dropped. A card or ID number is masked and a key redacted before it is kept, as the
  trace store does (found while writing this document: the first version only redacted keys); in
  words, `inbox.add` refuses CRITICAL as the facts memory does. Ideas older than 30 days are expired and never
  offered to run. Limits: 20,000 characters of words, 100,000 shared, 5 MB a file, 8 MB a voice note
  (about ten minutes), 1,000 kept; more is refused, never cut.
- **Once, not twice**: every item carries the phone's own id, so a POST sent twice is one row; Run
  claims it atomically (new to running), so a second Run gets 409. An item that ended waiting for the
  owner (no terminal, a question, a close call) goes back to new; one that ran is done.
- **Words** (`core/inboxwords.py`, `inbox.add` and `inbox.list`, TOOLs, AUTO, writing only vesper's
  store): "keep this idea: ...", "note for later: ...", "show my saved ideas". Plain "my inbox" stays
  the mail's. `vesper inbox [--all] [dismiss N]` at the terminal.
- **The phone's capture box** (`/capture`, an installable page: the manifest's share target receives
  what other apps share) works offline. Its queue is IndexedDB, **sealed with a non-extractable
  AES-GCM key** made on the phone: the words and what is shown of them are ciphertext; kind, time and
  size are not. 200 items, 60 MB, 14 days, then expired and said. Background Sync and every page
  open flush it once; the laptop's dedupe makes a retry harmless. The service worker caches only the
  page's shell, never an answer.
- **Waiting for the laptop**: "... when I'm plugged in" or "... when I'm back at my desk" (rules,
  removed from the words) mark a capture; `InboxWatch` looks once a minute and tells the owner when
  it comes true. It runs nothing.

## 6. Seeing and continuing (`api/events.py`, `api/server.py`, `static/phoneviews.js`)

- The event stream numbers every event and keeps the last 600, so a phone that dropped off the
  network catches up from where it was (`?after=`); too far behind, it gets what is open now and
  "While you were away" (`/api/away`: what ended since, from the trace store's columns, a request's
  words only when NORMAL). Open questions are always sent again. A question asked of a phone request waits its full ten minutes
  instead of the 30 s "nobody there" rule, because a phone's page sleeps.
- `/api/tasks` gives the phone everything at once: running requests, the waiting question, longer
  work, the inbox counts, the laptop's power. "Stop after this step" is the existing stop.
- A request sent twice by a phone that lost its answer (a `client_id` seen in the last 500) is the
  same request, never a second one.
- **Coding work**: a coding agent's runs (`code.delegate`, the engineer features'), its patch (200,000 characters
  shown), what was checked, and Apply, which types "apply claude's changes" so the gate asks with
  exactly what changes; only for the latest finished run.

## 7. Notifications (`core/webpush.py`, `core/attention.py`)

Web Push with **no payload at all**: encryption is needed only for a body, and there is none. The
claim is signed with vesper's own VAPID key (made once, kept in the vault as `push_vapid_key`) and
names the project, never the laptop's tailnet name. Subscriptions go only to `fcm.googleapis.com`
or `android.googleapis.com`, sent through `web.post_nothing` (public host checked, no redirect); a
404 or 410 drops one. **Every push goes through W08's one policy** as a new `phone` channel (pause,
quiet hours, caps, dedup hold for the phone too), for three kinds: a question waiting
(`task.question`), something finished (`task.finished`), a capture ready to run (`inbox.ready`). The
service worker shows one fixed line. Off until "Notify this phone" is pressed, per phone.

## 8. Evidence

**Live, headless Chrome through a stand-in for `tailscale serve`** (a proxy that sets the headers
Tailscale sets, `localhost:47996` to a scratch `vesper ui`): paired; the service worker activated
and cached only the shell; offline, the capture box opened and kept an item sealed (found here: the
preview was stored in the clear, now sealed); back online it flushed once and nothing ran; Run from
the inbox showed the gate on the phone; Go ahead made the folder; a second Run was refused (409).

**Tests**: `tests/test_phone.py` (levels, restart, revoke, the fingerprint against a software
authenticator including a replay and another site, once-only Run, files, voice, catching up, notices,
push signing and the dropped subscription, the watch, forgetting, the words, the static files) and
`tests/test_reachable.py` (the lid read and restored, battery left alone, holding only plugged in,
the hot sleep, sign-in start). Phone, page and remote tests: 270 passed.

**Measured on battery** (2026-11-08): `inbox.add` p50 23 ms, p95 27; `inbox.list` 19 / 22 (through
the executor, 30 runs, a scratch store). The phone's per-call check p50 49 µs, p95 92 (2,000 calls);
first measured at 1.2 ms, because the devices file's path was found again on every call, now once.
Publishing an event with the catch-up ring: p50 3.0 µs.

**Golden v73**: 844/883, false dispatch 0.0%, 0 wrong (v72: 830/869; `inb-01..08`,
`neg-359..364`). **Replay of the owner's 30 days against `main`: 0 of 420 decisions change.**
`vesper capabilities check` (165 specs), `vesper triggers check`, `.claude/stack.py check`, ruff and
formatting pass. **Full suite on a frozen tree: 7,397 passed, 5 opt-in skips**, the source and
test hash the same before and after.

## 9. The owner's procedure

Remote access is already on here. In order, each typed by the owner:

1. `vesper remote stay on`, then `vesper remote stay` to see each piece; `vesper remote startup on`
   if vesper should start at sign-in.
2. On the phone, open the tailnet address, pair with `:phone`'s code, then Settings: **Use my
   fingerprint** and **Notify this phone**. Install the page (Chrome's menu, Add to Home screen) so
   that sharing to vesper and the offline capture box are there.
3. The test that matters: plug in, close the lid, walk away, send an idea and a request from the
   phone, then Run it from the inbox. Then switch the phone to airplane mode, capture a note, and
   turn it back on.
4. A lost phone: `vesper remote devices`, then `vesper remote revoke N`.

## 10. Rollback

No migration. New files only: `data/remote/devices.json`, `push.json`, `background.txt`,
`data/inbox/`; the attention settings may name the `phone` channel, which older code ignores.
`vesper remote stay off` restores the lid setting it found; `vesper remote startup off` removes the
Run value. Before rolling the code back, switch both off: older code cannot. The phone's installed
page and its queue are removed from the phone's own settings.

## 11. Limits

- **Not tried for real**: the owner's Tailscale on the phone, a lid actually closed, Google's push
  delivering, WebAuthn on a real Android, a real microphone's voice note. All were exercised through
  stand-ins (a proxy, a software authenticator, a recorded push service, decoded test audio).
- **A laptop that is off, or asleep on battery, runs nothing.** The phone keeps what it was given
  and sends it when the laptop is back; no task can be done while it is off. Wake-on-LAN or a server
  elsewhere were not built: both would be a new way in.
- Modern Standby with the lid closed and plugged in keeps the network; whether this laptop's Wi-Fi
  stays up for hours closed is the owner's test.
- Coding review shows what the agent's run recorded; it runs no tests on the phone.
- The pages follow the existing visual language; no mockups were made first.
