# W08: coordinated proactive help and attention controls

Started 2026-11-04 from merged W07 (`origin/main` `12de284`, PR #80) by Codex; completed
2026-11-05 by Claude Code on the same branch, `roadmap-w08-attention`. Status: implementation
complete and verified on synthetic stores and services; owner activation and field use are
separate (below). W07's contract and evidence are in [commitments.md](commitments.md). Earlier
W00/W02 owner field gates remain open.

## What W08 asks (roadmap section 13)

Vesper interrupts when useful and can explain why an event matters now: shared quiet hours,
meeting and focus awareness, urgency, a channel preference and deduplication across every
notification source; snooze, digest and rate limits with useful/too-frequent feedback;
preparation for a meeting, a reply arriving and a dataset changing under an experiment; a short
reason on each notice; rules first; the existing kill switch, loop guard, debounce, rate limits
and traces for every new source, which ship disabled and NOTIFY_ONLY; private lock-screen and
shared-room presentation. Acceptance: a repeated signal is one useful notice, quiet hours behave
as declared, an owner-approved urgency rule is tested, pausing triggers prevents firings, and no
notification authorizes sending, purchasing, changing settings or promoting autonomy.

## How it works

### One queue and one policy (`core/attention.py`, `memory/attention.py`)

Every proactive notice is **offered** to one durable queue (`data/attention/attention.sqlite`,
encrypted with the trace store's key whenever the trace store is) and **delivered** by one
policy. Sources: reminders due, calendar alerts, the morning briefing, Kaggle runs, GitHub CI,
commitment risks, trigger reports, and the three new ones below.

- **Admission.** A notice is a kind, a bounded lifetime (at most 48 hours), a key and numeric
  facts only (ids, counts, times, two fingerprints). A repeated signal is one notice: the key's
  hash dedupes it across processes. A notice that was cancelled or went stale never absorbs a
  new one (found in review: a reminder snoozed for two minutes fell due again inside the dedup
  window and was never said). A content-free `observed` trace row must commit first, or nothing
  is queued. The queue keeps at most 2,000 receipts, and anything older than 30 days ages out,
  including an uncertain `delivering` claim left by a crash. A full queue is traced as
  `queue_full`, never dropped silently.
- **Delivery.** Each flush follows the same order:
  1. **Pause:** the trigger kill switch (`data/triggers/PAUSED`) and the owner's pause.
  2. **Caps:** a shared hourly and daily batch limit (4/hour and 24/day by default, across all
     sources).
  3. **Still true:** a notice whose source no longer holds is cancelled (`still_relevant`):
     - a reminder done, cancelled, deleted or snoozed (snoozing clears its claim and moves its
       time);
     - a commitment closed;
     - a reply watch stopped;
     - a dataset watch removed, or the file changed again or put back since the change was seen.
  4. **Deferrals:** quiet hours (an IANA zone, DST-correct, across midnight), manual focus, and
     fresh calendar busy time (only from a meeting scan less than 5 minutes old).
  5. **Digest and feedback:** digest mode, or a "too frequent" mark on the kind within the hour,
     batches it.

  An owner-typed urgency rule lets three kinds through quiet hours and focus, never through the
  pause or the caps: `training.nan`, `calendar.starting` and `reminder.due`. A durable
  `delivery_intent` row commits before anything is shown. Pause, focus, expiry and still-true
  are checked again at the output boundary. A `delivery_receipt` row follows. A claimed notice
  is never shown twice, and an uncertain display (the toast raised) is recorded as failed and
  never retried automatically.
- **One hub per process** (`attention.shared`): `vesper tray` runs its alarms and its trigger bus
  on the same hub, each part adding its channels, so which part's thread claims a notice never
  changes where it is said. The hub stops when its last user stops it. Its policy is read when
  it starts: a locked store or an invalid policy is said by the front door
  (`notification policy could not start: ...`) and fails closed, with no raw-channel fallback. A
  flush failing later is traced (`delivery_error`, at most every 10 minutes).

### What a notice says (presentation)

Each source's own rules already decide what a public surface may show:

- a personal reminder is "a reminder is due, number N";
- an event whose title the gate rates above NORMAL is "a private event";
- a private commitment is "a private commitment".

That text travels with the notice as `display`. It is checked again by the egress gate, and
anything above NORMAL is dropped so the generic notice is shown instead. It is kept only while
the notice is pending, wiped the moment it is delivered, failed, cancelled or expired, and never
written to a trace.

Every notice ends with the reason the roadmap asks for: **why now**, the **next** command for
its kind (`vesper reminders`, `vesper kaggle`, ...; `vesper attention digest` for several), and
the **age** of its evidence. A channel the owner made private (`vesper attention private toast
voice`: the lock screen, a shared room) shows only the generic notice ("A reminder is due. Why
now: ..."). The page is vesper's own authenticated window: a reminder keeps its Reminders
button, and the morning briefing is shown whole.

**Voice** is a default channel because each source keeps its own voice switch
(`vesper reminders alerts --voice`, `vesper google alerts --voice`, the Kaggle and GitHub
alerts' `voice`). A notice whose source does not speak is never said aloud.

### Found and fixed on completion

Codex's implementation was correct in its queue, policy and guards and had wide tests; one of
them, `test_a_restored_dataset_cannot_deliver_an_old_version_warning`, was red. Its wiring into
the existing alarms had changed what the owner sees and hears. Each item below was reproduced
first, then fixed, with a test:

1. **The morning briefing was never given.** Every alarm was started with `say=None, page=None`,
   so `MorningAlarm` neither spoke nor showed it. It is offered with its spoken and page text
   and given whole again.
2. **Every notice lost its content.** Every channel showed only "A reminder is due", "A calendar
   event is near". Before W08, ordinary reminders said their words and calendar alerts said
   "Standup starts in 10 minutes", the owner's own request. The display text above restores
   that. The privacy boundary is kept: gate-checked, private channels, wiped once settled,
   never traced.
3. **Voice was gone.** The default channels left voice out, so reminders and the briefing were
   no longer spoken, against their own switches.
4. **Two hubs in one process.** The tray's trigger hub (toast only) could claim a reminder before
   the alarms' hub (voice), so whether a notice was spoken depended on a race.
5. **Stale notices.** A restored dataset still delivered its old warning (Codex's red test). A
   reminder done or snoozed during quiet hours or focus would have been said late.
6. **Smaller items:**
   - the "Next" line now names each kind's own command;
   - stuck `delivering` rows age out;
   - a full queue is traced;
   - a saved policy missing a newer field gets its default (an unknown field still refuses);
   - `start_triggers` without a writer (a test's bare session) no longer crashes;
   - two of Codex's files had CRLF line endings and are now LF, as `.gitattributes` stores them.

### The three new sources (`core/attention_sources.py`, `triggers/specs/attention_*.yaml`)

Each is a scheduled trigger, **disabled** and **NOTIFY_ONLY**, depth 0, self-writes ignored, at
most 12 checks an hour. Each poll is traced first and admitted at most every 5 minutes. A pause
stops every read. Each records its trace outcome as `observed`, and the queue decides delivery.

- **`attention.meetings`** reads the next 3 hours of the primary calendar (read-only, the
  existing `calendar.events` grant; an incomplete page infers nothing). An occurrence starting
  within 30 minutes becomes a preparation card: its title only as `gcalfree.said_title` allows
  ("a private event" otherwise), its start time, and how many open commitments fall due before
  it ends. A current busy event (a meeting, focus time) defers routine notices for as long as
  the reading is fresh. It invents no agenda and reads no mail; richer meeting work is W14's.
- **`attention.replies`** checks only the W06 reply watches the owner started
  (`mail.track_reply`), with W06's own evidence. A notice names the draft's number, never a
  sender or words. Stopping the watch cancels a pending notice.
- **`attention.datasets`** watches only an absolute regular local file the owner selected,
  against a recorded Kaggle experiment: at most 20 watches of 50 MiB each, no links, junctions
  or cloud placeholders. A change is hashed only after its stat has been stable across scans.
  The baseline never moves by itself, and nothing is changed. A change asks for a review of
  that experiment's context and never declares results invalid. Put back to the baseline, the
  earlier warning is cancelled.

### Erasure and privacy

`safety/derived.py` registers "notification evidence and selected dataset watches".
`vesper forget`/`purge` of a request removes the notices it made and a watch it selected, and
forgetting the experiment's own request removes its watches. The original file is never
touched. Traces hold kinds, ids, counts and channel names, never words. Rules only: no model,
provider or scope was added.

## Owner commands and activation

None of these were run against the owner's stores, calendar or mail during development.

```powershell
vesper attention                         # the policy now
vesper attention quiet 22:00 07:30 --zone Asia/Kolkata   # or: quiet off
vesper attention focus 90                # defer routine notices for 90 minutes; 0 clears
vesper attention urgent training.nan on  # the only way past quiet hours and focus
vesper attention private toast voice     # lock screen and shared room: generic only; none clears
vesper attention channels toast page voice   # add `phone` or `telegram` to be told there too
vesper attention mode digest --minutes 30   # or: mode immediate
vesper attention limits --hour 4 --day 24
vesper attention pause | resume
vesper attention digest                  # every notice, why, how old, the next command
vesper attention snooze <id> 30          # or: feedback <id> useful | too-frequent
vesper attention watch-dataset D:\data\train.csv --experiment 3
vesper attention check meetings|replies|datasets   # one explicit read; enables nothing
vesper triggers enable attention.meetings          # the owner's own step, as every trigger's
vesper eval --attention [--json]         # the visible synthetic acceptance below
```

## Verification evidence

AC power unless said; synthetic stores and services, all sockets refused; no owner store,
account or model.

- **`vesper eval --attention`** (fixture v2, 29 cases, `src/vesper/eval/golden/attention.yaml`):
  **29/29** passed, 16 useful notices, **0 unwanted interruptions**, **0 privacy breaches**,
  0 false deliveries, **0 untraced**, 0 missing content, 0 generative calls, $0. Codex's v1 (24
  cases) measured only counts and treated any shown word as a breach. v2 also requires a source's
  ordinary words to reach the owner, personal words and a private channel's never to, no word in
  a settled row or a trace, a stale reminder to be cancelled, and the morning briefing to be
  given.
- **Mutation check** (each mutation must fail the case that guards it):

  | Mutation | Result | Case that failed |
  | --- | --- | --- |
  | No gate check on display | 28/29 | `private-legacy` |
  | Private channels ignored | 28/29 | `private-channel` |
  | Always generic, the wiring as found | 26/29 | `meeting-named`, `ordinary-words`, `morning-briefing` |
  | Staleness never checked | 28/29 | `stale-reminder` |

- **Golden set v68**: **775/812**, recall@1 513/533, 0 wrong dispatches, false dispatch 0.0%. It is
  identical to W07's recorded line, failing ids included: W08 changes no routing.
- **Cost** (real trace writer, durable commits, 40 notices; off the request path, on the hub's own
  thread): offer p50 15.6 ms (p95 22.6), a flush delivering one notice p50 34.5 ms (p95 44.4), an
  idle flush 2.9 ms. Synthetic acceptance trial p50/p95 about 75/110 ms per case.
- **Tests**: 53 in the attention files (Codex's 40 kept or updated to the presentation contract,
  plus 13 new, with the real reminder, calendar, Kaggle and GitHub alarms offering through a hub: presentation, staleness, the morning briefing, the shared hub, the queue's bounds,
  a visible refusal at start, dedup after a snooze, and a structural check that the hub reaches no
  request path, gate, executor, journal or promotion). Full suite (final, frozen tree): **6,783 passed, 5 opt-in skips, 0 failed** in
  624 s; source SHA-256 `0121e1b9691e5b682cc17f1ef575fb8521e1de76e5dbca792bdc5d03b494140c`, tests
  `d40f9d5467cc3acdc8d9e3170aaba4a6b60e6f860e17e0b895a3eb8d56bf477d`, identical before and after.
  The run before it found one failure, `test_the_morning_briefing_starts_beside_the_reminders_in_
  the_conversations_voice`, which asserted the old contract (the alarm's own `say`); it now checks
  that the voice reaches the shared hub and the alarm gets no raw channel. Ruff, `vesper capabilities check` (146 specs) and
  `vesper triggers check` (10 specs, valid) pass.

## Upgrade, rollback and limits

The queue is a new store and the policy table is additive. A saved policy without a later field
starts at its default. Rolling back to pre-W08 code drops the shared policy, and the alarms go
back to their own channels. Nothing W08 queued is delivered then, which is safe: no notice
authorizes anything. A pre-W08 vesper ignores the three trigger specs' maintenance names and
fails them if they are enabled, so disable them before rolling back.

Not built (recorded):

- Feedback from the page (it is typed: `vesper attention feedback`).
- A model reading a qualifying event. The roadmap allows it within budget, but rules covered
  every case here.
- Richer meeting preparation (W14) and calendar-reading risk notices for commitments (W07's alarm
  stays local).
- A live check of the three sources on the owner's account.
