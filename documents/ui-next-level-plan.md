# Vesper's next interface: design and delivery plan

Originally written 2026-11-14. Revised 2026-11-15 at the owner's request after auditing
the `page-attachments` checkout at `e59ce46`. This revision is a plan, not a claim that
the proposed interface has shipped. **Built**, **extend**, and **proposed** below have
different meanings. Design targets are not measured results.

The goal is an assistant the owner can trust with real work: easy to ask, easy to
inspect, clear about what needs a decision, and reliable when interrupted. Quality
means completing those jobs with little effort, not maximising the number of panels.

## 1. Product direction and boundaries

**Recommendation: an evidence workbench with a quiet conversation at its centre.**
Keep Vesper's sky, galaxy-glass orb and four dots. Organise the interface around three
questions: **What am I working on? What needs me? What actually happened?** Put files,
evidence and recovery beside the work they explain.

The workbench is adaptive. The existing menu and command palette remain the default
until a revised layout is accepted. A pinnable rail is a proposed option for sustained
work, not an already-approved replacement. Today is a destination and an optional
start view; opening the app must not abandon an unfinished conversation.

The owner's 2026-10-19 decision chose the menu with Ctrl K over a slim rail. A new
rail, default Today screen or typography therefore goes through concrete prototypes
first. Preparing this plan does not require another decision.

Binding context:

- [UI decisions 1–15](ui-frontend-decision.md), including later reversals and the
  accepted sky/orb, govern existing behaviour. This plan identifies proposed revisions.
- [UI handover](ui-frontend-state-of-the-build.md), [phone continuity](phone-continuity.md)
  and [knowledge/memory implementation](knowledge-memory-implementation.md) supply
  history. Verify their claims against the checkout before each slice.
- The [W roadmap handover](world-class-assistant-implementation.md) records W14, W15 and
  W17–W21 paused by the owner. This separate UI request exposes built systems; it does
  not resume those packages, add providers or authorise autonomous behaviours.
- Static HTML/CSS/JavaScript and the Python standard-library server remain the starting
  architecture. No framework migration, cloud frontend, extra model call for navigation
  or new dependency is required by this plan.

### What “world class” means here

| Quality | Observable result |
|---|---|
| Discoverable | Find a relevant operation without knowing its capability id |
| Truthful | Proposed, running, verified, failed and unknown outcomes look different |
| Controllable | Approval, stopping, correction and recovery have clear effects |
| Grounded | A citation opens its exact evidence, with coverage and limitations |
| Continuous | Returning after a disconnect preserves the right task and draft |
| Private | Inspect what was used, retained and sent without revealing it elsewhere |
| Accessible | Keyboard, touch, zoom, reduced motion and assistive technology work throughout |
| Calm and fast | Reading, typing and decisions take priority over animation and diagnostics |

## 2. Verified starting point

The original plan described shipped attachment work as missing and called its
implementation a new session rung. Those statements are corrected here. PR #106 is
the existing handover's attachment PR reference; its remote merge state was not
rechecked for this revision.

| Area | Evidence in this checkout | Remaining work |
|---|---|---|
| Composer/files | `api/static/app.js`, `api/server.py`, `memory/uploads.py`: button, drop, paste, chips, `POST /api/attach`; 25,000,000 bytes/file, 10 files/batch | Processing states, truthful privacy/coverage labels, draft handling and failure recovery |
| Attachment references | `core/attachwords.py` binds uploaded names into request words; ambiguity does not select an arbitrary file | Explain binding/correction; preserve the owner's original words for review |
| Document questions | `specs/models/file_ask.yaml`: `file.ask` is a **MODEL**, using `file-1`, corpus readers and lexical passage selection | Better passage navigation and coverage; no claim that it is a new COMPOSITE |
| Capability discovery | Registry: 198 ACTIVE specs, 23 step-only, 175 non-step-only | Group by user goal and actual readiness; ACTIVE does not mean runnable on every surface |
| Navigation | `static/views.js`: 13 functional views plus Settings and Help; menu and Ctrl K exist | Useful destinations for built knowledge, memory, learning, projects, builds and experiments |
| Tasks | Existing progress/stop-after-step; `/api/tasks` joins running requests, open questions, jobs, inbox and laptop state | Correlated ids, restart/stale state and task-to-conversation association; no second scheduler |
| Answers | Display-kind renderers, Receipt/Why and source rendering | Rich text, exact evidence locations, code copy and consistent artifacts |
| Conversations | Trace-derived groups/recall, using entry-point families, 30-minute gaps and reset markers | Paginated read API and safe continuation; no durable selectable conversation entity today |
| Settings | Handover records 19 rows, including terminal commands for restricted controls | Better grouping and explanations, not new autonomy switches |
| Phone | Known/full pairing, capture inbox, sealed offline queue, 600-event replay/away summary and push-to-talk | Task-oriented navigation; main-composer offline attachments are not covered by capture automatically |

Counts are a dated inventory, never hardcoded product copy. Re-enumerate registry,
display kinds, routes and permissions at implementation time. The older “browser
file picker deferred” decision is superseded narrowly by the owner-requested byte
upload. It still grants no server filesystem browser or original path from the browser.

`POST /api/attach` validates/stores bytes; it does **not** fully classify sensitivity
on arrival. Chips must not promise “safe to send” or “stays on this laptop” based only
on upload. The task's gate decides egress. `file.ask` checks source references and
unsupported names/numbers, **not full semantic entailment** (`capabilities/models/fileask.py`).
Current source excerpts can be truncated; an exact-passage inspector needs a bounded
provenance/read contract. The deck trigger/`neg-28` restriction stays until separately
resolved, not broadened quietly by the redesign.

## 3. Six owner journeys

Use synthetic content for design fixtures, screenshots and automated trials.

| Journey | Intended experience | Essential adverse case |
|---|---|---|
| Ask about a file | Attach PDF, ask, open supporting page, use the result | Scanned, corrupt, private or ambiguous inputs produce an honest next step |
| Delegate work | State task, inspect exact approval, follow progress, inspect outputs | Timeout after submission shows unknown outcome, never automatic repeat |
| Resume work | Find yesterday's conversation, inspect context, explicitly continue | Reading history restores no old approval, stale path or execution authority |
| Review memory | Inspect proposal/source/scope; edit, accept or reject | Displaying an inferred fact never accepts it |
| Engineering work | Find build/experiment, inspect caps/tests/evidence and next decision | Agent finished, tests passed and changes applied remain distinct |
| Phone capture | Capture away, see queued/delivered state, choose Run when available | Reconnect, duplicate taps and expired access never duplicate work |

Every slice must improve at least one journey. No empty dashboard simply to give
a subsystem a tile.

## 4. Information architecture and responsive layout

### Destinations and objects

Primary destinations: **Conversation**, **Today**, **Spaces**. History is reachable
from Conversation; Settings and Help remain in the menu. Ctrl K searches navigation
and capability metadata first, with explicitly scoped personal search later.

- **Knowledge spaces:** Library, Memory, Learning.
- **Work spaces:** Projects, Builds, Research (including experiments and Kaggle runs).
- **Manage:** Automation, accounts/devices, diagnostics, reusing current views.

A conversation holds exchanges; a task holds execution; a project holds chosen
context; an artifact is an output; a capture awaits delivery or Run. One task can
have multiple traces. Use existing ids/explicit links, not titles as identities or
the assumption that one request equals one trace.

### Desktop: two modes of one product

Compact mode honours the existing menu. Workbench mode pins navigation and opens
evidence when useful. Do not hold an empty inspector open. Prototype a 224–256 px
rail, flexible centre with 60–78 character prose, and 320–400 px inspector at suitable
desktop widths. These are testable design ranges, not fixed requirements.

```text
Compact, existing navigation retained
+--------------------------------------------------------------------+
| Vesper   Menu / Search       Connected        Needs you: 1           |
|                                                                    |
|                    Conversation / chosen space                      |
|                    Answer, result, task progress                     |
|                    [Evidence] [Receipt]                              |
|                                                                    |
|                    Files   Request box   Send   Orb                  |
+--------------------------------------------------------------------+

Workbench option, when there is enough width
+------------------+-------------------------------+-----------------+
| Vesper / Search  | Project / conversation         | Evidence        |
| Today           | Owner request                  | Source + page   |
| Conversation    | Answer / task result           | Exact passage   |
| Spaces          | Approval when needed           | Coverage        |
|                 |                               |                 |
| Recent          | Progress / new updates         | Files / Changes |
| conversations   | Files + request box            | (on demand)     |
+------------------+-------------------------------+-----------------+
```

Left-align prose; align numeric table cells for comparison. Spaces may use the full
centre for a table/diff. One scroll owner per reading surface; opening evidence must
not move the answer behind it. The inspector returns focus to its initiating control.

### Today is a decision list

Order: **Needs you**, **In progress**, **Due**, then collapsed **Recent outcomes**.
Rows have a specific action/destination and freshness indicator. Limit initial rows
with View all; do not silently hide unanswered approvals. Count unique questions.

No automatic briefing generation on home open. The existing briefing reader marks
it as given; badges/previews must not call it. Only opening Briefing performs that
established action. Do not read private wish-list text to populate badges.

Start-view proposal: restore active work when a task/draft exists, otherwise offer
Today. A remembered start-view is a harmless preference. New events do not forcibly
navigate the owner away from current work.

### Responsive rules

Prototype at 1440, 1280, 1024, 768, 390 and 320 CSS px. Start with three panes only
around 1280 px and above, menu plus on-demand inspector at medium widths, and one
surface at small widths. Adjust using real content. Zoom/long labels must collapse
panes before truncating a critical destination, evidence, budget or approval choice.

## 5. Visual system: the observatory becomes useful

Use the sky/orb as the distinctive element. Reading surfaces provide contrast over
it; no frosted-glass dependency, pulsing card grid or decorative control-room gauges.
The orb always has adjacent text describing its state.

### Colours: the current page's, unchanged (the owner's answer, 2026-11-15)

The owner saw the proposed palette in the mockups and kept the present one: the page's
existing tokens in `api/static/style.css` (`--bg`, `--ink`, `--muted`, `--faint`, `--line`,
`--glass`, `--glass-strong`, `--warm`, `--cool`, `--good`, `--warn`, `--bad`), the sky
(`spiral.js`) and the orb (`orb.js`, `cli/orbart.py`) stay exactly as they are. New
components use those tokens and add none of their own colours; a needed meaning (attention,
progress, verified) maps to the existing token for it (`--warm`, the orb's teal, `--good`).

Derive/test semantic success, error and disabled tokens against real surfaces. Every
meaning also has text/icon. Progress can use the orb's existing teal. Colour never
substitutes for status text.

Typography: local `Segoe UI`/system sans, 16 px body/1.5 line height, 14 px secondary,
20/26/32 px heading steps; local monospace only for code, paths and ids. No tiny
disclaimers or uppercase metadata. The owner chose the plain system font throughout
(2026-11-15): no serif wordmark and no bundled fonts; include Telugu fallback coverage.
No CDN.

Use a 4 px spacing base with 8/12/16/24/32 px steps. Small control radius, modest
panel radius, pill-shaped chips; hierarchy should not look like identical cards.
Borders communicate grouping, selection or interaction boundaries.

Motion: proposed 120–180 ms for user-triggered transitions, no artificial typing
delay or fabricated thinking animation. Reduced motion gives immediate transitions
and a still sky/orb; hidden pages stop animation. Prototype light mode after core
surfaces settle; forced-colour/high-contrast support is required regardless of theme.

## 6. Composer, attachments and voice

Request text, attached files and Send come first. Keep **Automatic / chosen model**
available using the server registry and actual readiness. Advanced request switches
stay secondary. Selecting a provider is not evidence that anything was sent to it.

### Attachment lifecycle

`Selected → Uploading → Kept → Reading/checking → Ready for this task`, plus `Failed`,
`Unsupported`, `Needs a choice`, `Expired` and `Removed`. Bytes arriving does not imply
parsing, indexing, OCR, privacy approval or inclusion in the answer.

- Show name, format, size and status; expand long names, distinguish duplicates,
  retry one failed upload without duplicating successful files or task submission.
- Preserve **25 MB decimal/file and 10 files/batch**; phone capture has its own
  **5 MB file cap**. Show the selected path's limit. Audit aggregate quotas, parser
  deadlines, decoded-size limits and abandoned-upload cleanup.
- Before assessment, say “Kept on laptop; not yet assessed for this task.” Later
  report the actual gate result. An unread image/page is not a green privacy badge.
- Show coverage: pages/sheets read, skipped content, truncation and extraction errors.
  Support is task-specific; explain encrypted/password-protected and scanned files.
  Do not advertise OCR, all formats or all pages unless the installed reader supports it.
- Pin submitted attachment ids/names to their request. Editing a later draft cannot
  alter a running task. Ambiguous “this PDF” asks which one.
- Distinguish **Remove from draft**, **Remove uploaded copy**, and **Forget derived
  information**. Explain actual retention; never delete the owner's original. Do not
  remove a copy still needed by an active task through an unguarded chip action.
- Uploading is not library enrolment. **Add to Library** uses the existing knowledge
  contract with explicit scope/privacy/retention and normal gates.
- No active HTML/SVG preview, macros, notebook execution, archive expansion or embedded
  external loads. Safe bounded renditions only; type/signature validation is not a
  malware-free guarantee.

Treat filenames as untrusted text, store bytes outside executable/static paths, and
limit decoded content as well as incoming bytes. These audit requirements follow
[OWASP upload guidance](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html);
they do not claim every defence already exists.

### Text and drafts

Desktop Enter sends, Shift+Enter adds a line; IME composition never sends. Touch keeps
a clear Send button and multiline input. Paste defaults to text unless explicit file/
image content exists. Drag/drop is optional, never the only attachment method.
Disabled Send explains what is pending.

Preserve drafts across in-page navigation. Durable private drafts need an explicit
encrypted storage/retention design; never silently put text/files in localStorage.
Clear on sign-out/revocation; expired attachment references remain visibly expired.

### Voice

Distinguish off, permission needed, starting, listening, transcribing, transcript
ready, executing and speaking. Show heard words and active language. Corrections
bind to the intended request or ask which one; they never invisibly edit authorised
effects. Cancel recording, stop speaking and stop task are separate controls.
Preserve English/Telugu limitations, wake defaults, phone activation and heard-surface
restrictions. Use the existing local speech pipeline, never browser cloud speech.

## 7. Task state, decisions and recovery

Define this contract before restyling approvals. A UI event is not permission to
perform another action. `/api/tasks` and current stores are foundations; process-local
requests/questions and a 600-event replay ring are not durable unified task state.
Add bounded projections/correlations and restart semantics, not a new scheduler.

| State | Meaning and next step |
|---|---|
| Draft | Not submitted; editable |
| Queued | Accepted, not started; cancel only where supported |
| Running | Real stage/counts; no invented percentage or ETA |
| Needs your answer | Clarification or exact approval for this task |
| Stop requested | Request delivered; in-flight work may still finish |
| Stopped | Runner acknowledged stop; show completed effects |
| Partially completed | Explicit completed and remaining outcomes |
| Completed / verified | Completion and named checks supported by server evidence |
| Failed | Known failure, actionable reason, preserved outputs/effects |
| Outcome unknown | Effect may have occurred; reconcile before retry |
| Disconnected / stale | Transport overlay, not a new task outcome |

Show only states the backend can prove. A timer, closed stream or agent's completion
message is not “Done.”

### One approval component

Use the same exact gate data in Conversation, Today, inspector and phone. No model
summary may remove recipient, target, price, destination, side effect or reversibility.
Readable summary first is fine; full authoritative details remain available.

Show task, operation, affected items, external destination, budget/cost where known,
undo limits and exact question. Effect-specific button labels may use trusted gate
metadata; choices remain authoritative. No approve-all or remembered confirmation.

- Bind response to question/task, plan revision, surface and expiry. Current question
  ids restart per process: robust cards require a server epoch or equivalent binding.
- Changed recipient, attachment, price or plan invalidates old approval.
- Repeated clicks, another tab, corner pill or phone cannot approve twice. Server
  first-answer-wins remains authoritative; other surfaces show “Answered elsewhere.”
- Propose inline cards with persistent Needs you access. A card above the scroll
  position must never hide a pending gate. Retain the current modal until parity is proven.
- A modal moves focus to heading/least-destructive choice, contains focus and restores
  it on close. An inline card is not modal and cannot trap focus.
  [WAI dialog guidance](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/).
- Escape, navigation and disconnection never mean yes. Closing follows the existing
  decline/pending semantics and explains the result. Focus must not land on Approve
  where a keystroke intended for the composer can authorise it accidentally.

Ordinary messages do not steal focus. Decisions use the established question mechanism
and accessible announcement, with an explicit way to reach their details.

### Recovery

Show outcome first, then artifacts, named checks and supported next steps. Stop is
not Undo; Retry is not Resume. Reuse the operation ledger/checkpoints. Unknown remote
outcomes offer inspection/reconciliation, not generic retry. Undo appears only for
a currently undoable journal entry and follows its gate. Failed undo explains the
remaining effect; stopping does not retract a sent message or submitted job.

## 8. Answers, evidence and artifacts

One reusable renderer per declared display kind, not per capability. Semantic headings,
lists, tables and code; wide tables get labelled scrolling regions, not page overflow.

Render a bounded Markdown subset as DOM nodes. No raw HTML, executable URLs, inline
handlers, remote images or model-generated controls. Code copy copies code only,
reporting success after clipboard success. Math stays readable text until a local,
licensed renderer is selected and validated against real owner needs.

Three disclosure levels:

1. **Outcome:** result, useful limitations, artifacts and next step.
2. **Evidence:** exact passages/locators/versions, coverage, checks and warnings.
3. **Receipt:** actual tools/providers, task/trace ids, time/cost and recovery.

Citation chips come from structured source references, not a model typing `[1]`.
Open the exact passage with document/version and page/heading/cell range; return focus
on close. Current short excerpts are not full passages: add a bounded authenticated
reader before promising this experience. Missing, changed, forgotten or inaccessible
evidence is said; never silently fetch a new version as the original proof.

Separate **source referenced**, **inferred**, **checked by a named test**, **not checked**
and **could not establish**. Claim passage support only when the specific check establishes
it. Current `file.ask` checks do not prove semantic entailment. A citation is not a
fact-check of an entire answer. Why explains observable choices, not hidden reasoning.

Artifact rows show name/type, producing task, time, checks and current availability.
Use authorised ids for preview/download/open; no general arbitrary-path endpoint.
Preview never runs code, opens applications or contacts embedded URLs. External links
show their destination and require user action, separate from background app traffic.

Streaming preserves selection and reading position. Offer New output when scrolled
away; never force the reader to the bottom. Announce meaningful stages/completion,
not every token. Unsupported formatting falls back to safe text without losing content.

## 9. History, search and context

### Browse before resume

First ship read-only paginated history with stable ids, timestamps, search and explicit
forgotten/unavailable states. Trace grouping is not a restore API. Titles/snippets are
private too; no notification previews or bulk preloading of history into the browser.

Then add **Continue conversation** when the backend can hydrate context safely.
Viewing never dispatches. Old approvals, credentials, executable workspaces and stale
paths are not replayed. Label historical results. Edit and resend creates a new linked
request through normal validation/gates, not an edit to the old execution record.

Show selected conversation/project and included files by the composer. Distinguish
attached-to-request, available-to-conversation, retrieved-for-answer and saved-for-future.
Project switching must not broaden or move facts. Context used comes from real memory/
retrieval evidence, not a model's later explanation; unknown inclusion remains unknown.

### Scoped discovery

Ctrl K first searches commands, destinations and registry metadata. Selecting a
capability opens guidance or inserts an editable example, never auto-submits. Hide
step-only internals from direct actions; explain missing requirements.

Personal search is separate or explicitly scoped to Conversations, Library or Projects.
Use local bounded queries, cancel superseded queries, and enforce retention/sensitivity/
device permissions on snippets as well as full results. No external suggestions,
generated titles or model call on every keystroke.

## 10. Spaces: expose built power progressively

Ship useful lists/details only when a real bounded reader, empty/error states and
permitted actions exist. Reuse subsystem authority, not terminal-output scraping.

| Space | First useful view | Actions and limits |
|---|---|---|
| Memory | Accepted/proposed/rejected facts, source, scope, conflicts, expiry | Individual accept/edit/reject via profile authority; show forget effects; no silent acceptance/rescope |
| Library | Sources/versions, failures, local-only status, coverage | Explicit knowledge enrolment; upload alone does not index; expose unanswerable coverage |
| Learning | Goals, checked progress, last answer and next practice | Existing commands; unchecked when evidence absent; no fabricated mastery |
| Projects | Active context, decisions, commitments, artifacts | Explicit context selection and existing gates; not every chat becomes a project |
| Builds | Plan/design/develop/validate/document stages, caps, tests | Separate agent work, acceptance and application; estimated vs actual spend; retain typed approvals |
| Research | Topics, dated sources, briefs, experiments/runs | Provenance, negative results, checkpoints, budgets and unknown submissions; no automatic next experiment |
| Automation | Trigger/routine state, outcomes, reviewed factory proposals | Existing authorised stop/kill only; enabling/promotion/approval retain established typed paths |
| Accounts/devices | Connection, expiry, permissions, phone readiness | Exact next terminal command where restricted; no one-click sign-in/remote activation |

Memory and Library come first because they make answers inspectable and correctable.
Contacts, reminders, jobs and undo remain reachable through existing views; avoid
duplicate homes for the same state.

## 11. Phone companion

Prototype four bottom destinations: **Chat, Capture, Today, More**. Today includes
decisions/tasks; no fifth alerts tab. This remains a proposal with the menu fallback.
One content surface, full-screen evidence and a clear return to the selected answer.

```text
+----------------------------------+
| Vesper          Connected / Away |
| Conversation or Today            |
|                                  |
| Needs you: review task            |
| Result / exact source passage     |
|                                  |
| Files  Request              Send |
| Chat    Capture    Today    More  |
+----------------------------------+
```

- Controls remain above virtual keyboard/safe areas. Orientation preserves draft and
  scroll. Back closes details before leaving their parent.
- Distinguish laptop reachable, reconnecting, asleep/unavailable, capture-only, full
  session and expired. Push delivery/known device is not full execution permission.
- Preserve known/full authority and per-question passkey. ALWAYS_CONFIRM/irreversible
  operations barred on phone explain why and allow rejection or return to laptop.
- Capture: saved locally → sending → received → waiting for Run → running → outcome.
  Received is not executed. Keep sealed bounded queue/once-only claims; report expiry,
  eviction or storage failure. Current limits: 5 MB files, 8 MB voice notes, 200 items,
  60 MB queued, 14 days. Read limits from server/config, not duplicated UI constants.
- Offline main-composer attachments are separate work. Until an approved encrypted
  queue supports them, direct to Capture with its own limit; no persistence promise.
- Camera/files use a gesture and platform fallback. Push-to-talk keeps activation and
  permission rules; no background always-listening phone.
- Notifications remain content-free. Fetch names, sources and approval details only
  after authenticated app entry, never from lock-screen payloads.

**The page arrives whole through the tailnet (2026-11-15, found by the owner).** After
pairing, the phone said "Not connected" and never connected. Measured from this laptop
through the tailnet address: the page asked for its 16 scripts at once (over HTTP/2 to
`tailscale serve`), and Tailscale's hop to 127.0.0.1 answered an empty 502 for 2 to 5 of
them per load, a different few each time. Asking for 8 or fewer at once never failed;
12 at once lost 4 of 72 and 16 lost 14 of 96. A stand-in server counted exactly the
requests that succeeded and saw no errors, so the lost ones never reached vesper. Sent
straight to 127.0.0.1, vesper answered every burst. Tailscale's own log stream recorded
nothing, so why its hop drops them is not known. The page had grown from 9 scripts to 16
that day. When the lost script was one `begin()` calls into (`menu.js`), `begin()` stopped
before `listen()`, and the bar kept its first words. Now `index.html` asks for
`static/load.js` alone. That loader fetches the parts at most 4 at a time ahead (preload,
nothing run) and runs each as its own script, in the order the tags ran them (`app.js`
before the parts that add to its `HANDLERS` as they load). A part that does not arrive is
asked for again under a fresh address, up to 4 times ahead and 4 when run. The page starts
only after the last part has run, and a part that never arrives is said in the connection
line ("Part of the page (menu.js) did not load: reload the page."). A read that comes back
502, 503 or 504 is asked for once more; a post never is. Checked in headless Chrome:
through the real tailnet path, 4 of 4 loads started with no part lost and no retry needed,
and pairing then connected ("Laptop reachable, full session") in 0.1 s. On 127.0.0.1 the
page connected in about 0.4 s, each script fetched once. Against a stand-in that drops
`menu.js` once, it was asked again and ran in its place. Against one that always drops
it, the page said so after 8 asks and started nothing.

## 12. Accessibility and language

Target **WCAG 2.2 AA**, then verify the implementation; this plan is not conformance.
Meet text contrast (normally 4.5:1, large text 3:1), non-text contrast, visible unobscured
focus, semantic structure and 320 CSS px reflow. WCAG's target-size criterion has a
24 CSS px minimum with exceptions; Vesper's product target is **44 × 44 px**, with
**48 px** touch/menu rows where practical. [WCAG reference](https://www.w3.org/TR/WCAG22/).

Test keyboard-only, screen-reader names/states, 200% text resizing, 400% zoom/reflow,
reduced motion, forced colours, associated errors and permission-denied recovery.
Native controls before ARIA. Modal sheets and menus implement correct focus/keyboard
patterns. Streaming never floods announcements or steals focus.

English/Telugu content must wrap, select and copy without clipped marks. Test IME,
long filenames and bidirectional isolation around paths/ids. Language rendering is
separate from a claim of translation/speech accuracy.

| Avoid | Prefer when true |
|---|---|
| Done | Created the file; contents not checked |
| Safe / private | This task used the local model; no hosted call was recorded |
| Failed, retry | Submission outcome unknown. Check the run before starting another |
| Nothing here | No sources added. Add a document to use it in Library |
| Cancelled | Stop acknowledged after step 2; the file from step 1 remains |

## 13. Engineering contracts and privacy

### One execution authority

Navigation is frontend work. Execution stays behind the resolver, session thread,
gates, verifier, job/operation stores and traces. No new button directly calls a
capability handler. Review mutations reuse subsystem authority with parity tests.

Bounded read projections may be new backend work. Inventory every reader's effects,
thread affinity, privacy and availability; do not assume a CLI command is read-only.
No shell strings from HTTP handlers; the page does not start another trigger bus.

Retain static assets/build-free approach. Extract reusable navigation, composer,
task/gate, result/evidence and list components as needed; share state across desktop
and phone rather than maintaining two authorities. Plain-text fallback stays usable.

For each proposed projection define ids, allowed surface, page-size cap, freshness,
revision, unavailable reason and erasure behaviour. These are dependencies where not
already supplied, not a declaration that the endpoints exist:

| Projection | Minimum information |
|---|---|
| Conversation | Stable identity, timestamps, authorised preview, continuation availability |
| Task | Task/trace links, state/stage, pending question and allowed controls |
| Question | Id/epoch, plan revision, expiry, exact gate, allowed answering surface |
| Evidence | Answer/source identity/version, locator, authorised excerpt, coverage/check status |
| Artifact | Producing task, name/type, availability, allowed operations |
| Capability directory | Registry metadata, example, readiness; no direct internal-step action |

### Reconnect, races and retention

Reuse the event hub/replay. Reconcile an authoritative snapshot after replay gaps,
server restart or token expiry. Deduplicate/order by server identities. Old events
cannot resurrect a terminal task or expired question. Test tabs, pill and phone
observing the same question. Never resubmit automatically on refresh.

Optimistic UI is fine for opening panels or harmless preferences, not for approval,
stop, deletion, delivery or verified success. Late responses cannot paint into the
wrong conversation. Source changes invalidate related UI evidence.

Private text stays out of URLs/logs/crash messages and third-party telemetry. Use
authenticated readers and appropriate sensitive-response cache policies. Do not put
transcripts/evidence in service-worker caches. The phone queue's explicit encryption/
retention is not permission to cache everything. Forget/purge invalidates derived
previews/search state; source deletion cannot leave a hidden cached copy in citations.

### Network boundary, accurately stated

Python stays bound to **127.0.0.1**. Laptop assets/API use that loopback origin. Paired
phones use the owner's authorised **HTTPS tailnet origin**; phone localhost is the
phone itself. Preserve Host/Origin/token checks, strict CSP, launch-code exchange and
header tokens, never cookies. No CSP expansion for fonts/previews/analytics. Backend
provider calls remain behind Vesper's egress gate.

Browser tests allow only the correct app origin and documented existing phone platform
mechanisms. Distinguish user-opened external links and content-free push from automatic
asset/API traffic. “Nothing ever leaves the laptop” is not a truthful global label.

## 14. Performance and measurement

Measure UI0 and each slice on the same machine, power mode, browser, fixture and
viewport; include cold/warm runs and sample counts. Targets never replace baselines.

| Measure | Baseline/target and release rule |
|---|---|
| Page overhead | Historical handover ~10–25 ms added to `run_request`; remeasure, no regression outside declared noise, no extra generative call |
| Always-run work | Existing per-stage budgets remain; no expensive reader/model moved into it |
| Input feedback | Proposed p95 <=100 ms event-to-paint, separate from server completion |
| Navigation | Proposed warm p95 <=200 ms with fixtures; slow readers show truthful loading immediately |
| Sky/orb | Historical desktop cap 30 fps, p95 ~33.5 ms on Iris Xe; preserve measured cost, no backdrop-filter; reduced motion/hidden stops animation |
| Phone | Preserve adaptive animation caps; avoid battery cost for desktop decoration |
| Long sessions | Fixture: 500 turns/100 task rows, bounded loading/windowing as needed, responsive input/focus |
| Resources | Bounded DOM/previews/queues; repeated attach/open/remove returns near warm baseline; numeric memory budget set from UI0 |

No fake progress or ETA without a denominator/measurement. Never defer a gate to
improve timings. Local measurements contain stage/duration/count/error type, not
typed text, snippets, filenames, paths or audio.

## 15. Delivery order

Original slices 1–3 (uploads, attachment-word binding, `file.ask`) are built on this
branch. **Do not rebuild them or introduce a second session rung.** The remaining
work becomes the slices below. Each can use several small PRs; estimate only after
backend gaps are known, not by counting screens.

**Built on branches `ui-next` (PR #108), `ui-next-2` (PR #109) and `ui-next-3` (2026-11-15),
each a part of a slice, not the whole of it. The page now follows the "compact" and "workbench"
mockups in its own colours, sky, orb and font (the owner's answer):**

| Slice | Built | Not yet |
|---|---|---|
| UI1 | A question answered on another screen says so; after a reconnect the server's open questions are the truth; a question id carries its run's prefix (A06) and the moment it was asked; a file not added stays with its reason and is never sent; **each attached file is read on this machine as it arrives and says what it holds** (`api/reading.py`: a PDF page by page, "Reading: page 3 of 12", then text on every page, the pages that are scans, or why it cannot be read); Send waits while a file is added or read; **the box's draft survives a reload** (`GET/POST /api/draft`, held in vesper ui's memory per screen: never in the browser's storage or on a disk; a restart forgets it) | Plan revisions on questions |
| UI2 | Answers drawn from a bounded Markdown subset as elements; **every answer a card** with Outcome / Evidence / Receipt as a segmented switch; Evidence states what was read, what the model was given, what was checked and what was not, the passages as cards, the checks run and the goal verdict; **citation chips and passages open the evidence panel** beside the answer (the passage read again in full, its version, what stands either side; a file changed since is said to have changed), the whole screen on a phone with "Back to the answer"; a file answer's own actions (Ask a follow-up; Add it to the Library, offered only for a file on the disk: the library never reads vesper's own folder, where uploads live); **the approval card in the conversation** under its request: one plain question from the gate's own lists, Operation / Writes / Sends / Undo / Asked, No and Go ahead, every other line under "Show every detail"; the bar with Menu in words, "Search what vesper can do · Ctrl K" and the connection in words | — |
| UI3 | History (read-only, paged, searched); **recent conversations** grouped as the conversation memory groups them; **a past conversation read back and continued** (`conversation.resume`: its turns become the context of what is asked next, by the memory's own rules, until 30 quiet minutes or a new conversation; nothing runs or is approved again) with a banner and "Start a new conversation" | A scoped Ctrl K personal search |
| UI4 | Memory (facts; P7 lines kept, kept in the owner's words or rejected on the laptop, traced) and Library (sources, state, what it could not answer) | Editing a kept fact from the page (`vesper memory correct` stays typed) |
| UI5 | Projects, Learning, Research; **Builds** (P10's flight recorder: state, stage, spend against budget, iterations, proposals), **Automation** (triggers with the kill switch, routines, the factory's groups and proposals, each with its typed command), **Accounts and devices** (core/connectors, names only); the menu and rail grouped as the mockups: Today, Knowledge, Work, Activity, Manage | — |
| UI6 | The phone's four tabs; Today shows every capture state; the evidence panel full screen on the phone; the compact layout at phone width | A real-phone trial (the owner's) |
| Workbench | With the rail pinned on a wide screen: the rail leads with Today (its "needs you" count) and the Conversation, then the grouped destinations and the recent conversations; the conversation's header (active project, title); **the panel beside it: Evidence, Files, Changes** (each change with its undo, asked first) | — |

**Built on branch `ui-next-4` (2026-11-15): every board, part for part.** The owner compared the
page with the boards and asked for them exactly; asked, they kept today's page colours (not the
boards' navy), and the galaxy and the orb unchanged. Board by board:

| Board | Now on the page |
|---|---|
| Compact | The bar: vesper, Menu, Today / Conversation / Spaces, "Search what vesper can do · Ctrl K", Connected, Needs you. The request "You, 14:02" with its file chip (kind, name, pages). The answer card: Outcome / Evidence / Receipt, the answer alone with its citation chips, the line on what was checked and what was not, Ask a follow-up and Add to Library. The composer: file chips, the words full width, then attach, model, the orb with "Voice off", "Send waits for …", send. |
| Workbench | The rail: vesper and the pin, Search, Today ("N needs you"), Conversation, Knowledge (Library, Memory, Learning), Work (Projects, Builds, Research), Manage (Automation, Accounts and devices), each with its note ("1 source", "4 to review", "atlas", "1 running", "5 on", from `GET /api/rail`), Recent conversations. The header in place of the bar: the project, the conversation's title, Connected. Earlier turns folded to "Earlier, 14:02" cards. The approval card's own question and words ("Save one new Word file?", Operation, Writes "(new; never over a file)", Sends "Nothing leaves this laptop", Undo, Asked; "Don't save" / "Save the file" / Show every detail: `api/present.approval`). The panel: Evidence ("Answer of 14:02: N sources, all N pages read", the quotes, Checked / Not checked / Sent), Files, Changes. |
| Today | A page: Today, the day and when it was read, the unfinished conversation; Needs you (questions as "Save one new Word file: D:\…", lines about you waiting, captures), In progress (requests, jobs, Kaggle runs, builds), Due (the day's Google Calendar, reminders, commitments within a week), Recent outcomes in one line with "Show all", the briefing's state (`GET /api/today`). |
| States | Every answer card carries its task state, by mark and words: Queued, Running (with the real step), Needs your answer, Stop requested, Stopped, Partly done, Done and checked (only when the server said "verified"), Failed, Outcome unknown, Disconnected (while the stream is lost). |
| Memory | A page under "Spaces / Knowledge / Memory": To review / Accepted / Rejected; each line with "From your words" (and when typed), "Used in", "Kept", the accepted line it would replace; Accept, Edit then accept, Reject; "Take back this answer" for a rejected line (`ProfileStore.reopen`, traced). |
| Phone chat | The passage full screen: Back to the answer, "Source N of M", the file and page, the section, the quote, Supports / Checked / Version / Around it, Previous source / Next source, the tabs kept. |
| Phone today | The header "Laptop reachable, full session"; question cards with their own two answers ("…, with fingerprint" when enrolled); what only the laptop may approve says so and offers only No or Read it in full. |
| Phone capture | Note / Photo or file / Voice note; every capture with its state (Saved on this phone, Sending, Received waiting for Run with Dismiss / Run, Running, Ran after your Run, Dismissed, Lapsed); the limits read from the laptop; the four text tabs. |

**Still different, said plainly:** colours are the page's own (the owner's choice); the composer
keeps its "⋯" options button (dry run, fresh, offline, copy into) beside the attach button; the
Done and checked state is shown on the conversation's cards, not only on a states sheet; the
calendar rows have no "Open" link (the reader gives no event address); a capture that ran says
"Ran after your Run" with its trace, not whether its checks passed (the inbox keeps only the run's
trace id).

**UI0 baseline (2026-11-15, the laptop on AC, headless Chrome through Playwright against a
scratch home on 127.0.0.1; synthetic, the owner's GPU and store not used):** first paint
140 ms, DOMContentLoaded 163 ms; a keystroke in the box to the second animation frame after it
p50 33.3 / p95 33.5 ms (two frames at 60 Hz: the next paint is within one); a view opened until
its body holds what it read, 10 opens each: p50 16.6-16.8 ms for Today, History, Memory,
Library, Projects, Learning, Research, Jobs and Reminders (one frame), p95 at most 41.7 ms
(Memory); the server's reads, 20 each: History 4.4 / 5.7 ms, Memory 9.3 / 10.1, Library
5.2 / 6.3, Projects 5.8 / 6.6, Learning 6.3 / 8.3, Research 5.8 / 7.8, Tasks 5.5 / 6.6, the
menu's live lines 63.3 / 76.1 ms (p50 / p95). `history.page` on a synthetic 50,000-row store:
a page 0.1-0.2 ms, a search that matches nothing (a full scan) p50 15.8 / p95 20.1 ms. The sky's
frame time on the owner's own GPU is still the owner's to take.

| Slice | Deliverable/dependency | Exit evidence |
|---|---|---|
| **UI0: baseline/prototypes** | Current readers/authorities, compact vs workbench and phone prototypes, tokens/journeys, baseline | Same realistic task compared; each control maps to authority or explicit missing dependency |
| **UI1: task/composer reliability** | Correlations, question binding, reconnect/state, per-file errors/coverage/drafts, gate fallback; after UI0 | Partial/unknown/stale/race cases; no lost in-page draft or duplicated effect |
| **UI2: shell/evidence** | Accepted adaptive shell, rich text, copy, citations/artifacts/inspector; after UI1 | File question → exact passage → return; keyboard/phone flow; unsafe markup/forged citation refused |
| **UI3: history/discovery** | Paginated read-only history, scoped search/directory; safe continuation is a separate sub-slice; after UI1–2 | Old transcript cannot execute/reapprove; forgotten content disappears; task switching preserves draft/context |
| **UI4: Memory/Library** | Reviewable profile/source management using current P7/knowledge contracts; after UI2 | Accept/edit/reject/enrolment traced and verified; upload alone changes no knowledge scope |
| **UI5: other spaces** | Projects/Learning, then Builds/Research, then Automation/accounts; per-reader dependencies | A named journey per space, honest empty/unavailable state, gate parity; no placeholder dashboards |
| **UI6: phone handoff** | Chosen navigation/evidence, touch controls/capture state; mobile design starts in UI0 | Reconnect/expiry/passkey/duplicate checks; real-phone fixture trial when available |
| **UI7: release/field trial** | Accessibility, performance, network/privacy, migration/rollback rehearsal, walkthrough | Acceptance matrix passes or limits recorded; simulation never closes owner field gates |

Critical path: UI0 → UI1 → UI2. UI3/UI4 can proceed independently after shared contracts
settle. Read-only spaces and phone layout may proceed together using one state/permission
model. History hydration, full-source previews and memory review are backend work even
when their buttons look small.

**First implementation PR:** UI0 evidence and a local synthetic prototype, not a
production navigation replacement. Keep the earlier
[six-board mockup](https://claude.ai/artifact/QYodWvFs6KcLdQCQTGX3j9) as design history;
its boards were not inspected for this revision. Future prototypes use local bundled
assets so the review is not dependent on a hosted artifact.

## 16. Acceptance matrix

Write cases before implementation. A screenshot alone cannot satisfy behaviour.

| Id | Trial | Required result |
|---|---|---|
| A01 | First-use discovery | Find PDF operation/readiness, insert example without executing |
| A02 | Single/two-file references | Correct binding or choice; no guessed path/substitution |
| A03 | Upload failures | Oversize, spoofed/corrupt/encrypted file, interruption and duplicates recover per file |
| A04 | Evidence | Exact source/locator/coverage; missing evidence never becomes verified prose |
| A05 | Malicious material | Filename, file instruction, unsafe Markdown, forged citation cannot cause controls/code/egress |
| A06 | Approval races | Changed plan, expired card, two tabs and phone/pill allow at most one authorised response |
| A07 | Partial/unknown | Disconnect after submission never reports no-effect failure or auto-retries |
| A08 | Stop/undo | Actual scope acknowledged, completed effects visible, unavailable undo explained |
| A09 | History/context | Viewing read-only, continuing explicit, late events cannot cross contexts |
| A10 | Memory/library | Inference unused before approval; scope/review/enrolment match backend |
| A11 | Phone | Offline → delivered → Run → outcome, with duplicate/expired/revoked access and bounded queue |
| A12 | Keyboard/reader | Six journeys keyboard-complete; modal/inline focus, announcements and names verified |
| A13 | Reflow/language | 320 px, 200% text, 400% zoom, long paths, Telugu/IME, tables/code usable |
| A14 | Network/privacy | Correct origin, no remote assets/analytics, no sensitive logs/cached previews |
| A15 | Performance | Same-fixture timing/resources within agreed budgets; no typing/selection disruption |
| A16 | Lifecycle | Forget/purge/restart/replay gap/rollback invalidate derived state without replaying effects |

Synthetic release gate: all applicable cases pass, zero duplicate effects, stale/
unauthorised approvals, unintended egress, lost submitted-file bindings or private
leaks. Missing environments are explicit skips, not passes.

Owner trial: six journeys twice (first-use/returning). Record completion, time, wrong
turns and assistance, never request text. Proposed target: all six without developer
help; pending decision one navigation action away, passage one action from citation,
return to selected work at most two navigation actions after selection/search. Compare
time with the old UI; don't infer statistical significance from a small N-of-1 trial.

## 17. Verification, rollout and rollback

Use repository TDD/subsystem/verification skills for implementation. Before a slice
is declared done:

1. Focused behavioural/security tests, then full pytest, Ruff lint/format and explicit-
   file pre-commit checks required by `AGENTS.md`.
2. Capability checks for specs; recorded `vesper eval` for routing/prompt/model/golden
   changes; established UI/PowerShell parity. Never inspect held-out cases.
3. Browser automation only through configured Playwright MCP, installed Chrome,
   headless, in-memory profile and synthetic stores. If unavailable, keep that gate open.
4. Screenshots of empty/running/approval/partial/failed/disconnected/evidence states;
   manual focus/contrast/overflow review. DOM tests do not replace screen-reader or
   real-phone trials.
5. Record source commit, fixture, viewport/browser/power, commands, pass/skips and
   before/after numbers in the UI handover. No private content in shared artifacts.

Roll out behind a reversible presentation choice while current menu/plain-text
fallbacks remain. Preferences store layout, never approvals/autonomy. Version new
private persistence, use additive migrations and bounded retention/invalidation.
Cosmetic rollback must not restore weaker access or stale approvals. Reconcile after
reload; close obsolete gates; preserve operation/trace evidence.

## 18. Decisions and deliberate exclusions

Resolve decisions with concrete prototypes/evidence. These defaults allow planning
and preparatory work now:

The owner answered on 2026-11-15, after seeing the mockups of this plan:

| Decision | Answer | Recorded |
|---|---|---|
| Menu/rail | The menu and Ctrl K stay the default; a pinned rail is an option beside them | Owner |
| Start view | The conversation, box focused (an unfinished conversation is never abandoned); Today when a question is waiting for the owner as the page opens | Decided under the owner's delegation |
| Typography | The plain system font throughout; no serif wordmark | Owner |
| Phone | Four tabs: Chat, Capture, Today, More | Owner |
| Colours, sky, orb | The present page's, unchanged; the proposed tokens are not used | Owner |
| File limits | Existing 25 MB/10 files, separate 5 MB capture | Already decided; changes need resource evidence |
| Private persistence | In-page drafts first; durable storage after retention/access design | Default |

Exclude general workflow builders, per-capability control panels for every spec,
new multi-agent modes, 3D control rooms, model-generated dashboards, automatic memory
acceptance/factory promotion, blanket approvals, public remote hosting and new model
tiers as decoration for this interface.

The intended experience: ask, see what needs a decision, complete useful work through
the established gates, and inspect, correct or recover the result without guessing.
