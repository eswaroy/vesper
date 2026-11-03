# W06: contacts and complete communication workflows

Started 2026-11-03 from `origin/main` at `dc73a4b` (W05 merged, PR #78).
Branch: `roadmap-w06-communications`. Status: W06 implementation complete and verified;
[PR #79](https://github.com/eswaroy/vesper/pull/79) is open for owner review and merge.
The owner selected **local address book plus optional Google Contacts** on 2026-11-03.

## Contract and boundaries

Extend the existing local drafts, always-confirm Gmail send, shared Google sign-in and W03
recovery. A contact is an explicitly selected address-book entry, never a model's guess.
An attachment is an owner-selected absolute file path, purpose, size and SHA-256, not a filename
invented from a request. Replies name an exact service message and thread. Waiting for a reply
is explicitly enabled and checked on demand; no new background trigger is enabled.

Earlier W00/W02 owner field acceptance remains open. This owner-requested roadmap package
continues implementation without claiming those field gates have been met. No live sign-in,
recipient lookup in the owner's account or outgoing mail is authorized by running tests.

## Implementation order

1. Add bounded encrypted local contacts, exact name/alias/address lookup and useful ambiguity
   questions. Owner commands add/remove entries; duplicate names and multi-address entries
   require an explicit address. Groups require explicit individual addresses.
2. Extend existing draft storage additively with attachment manifests and thread metadata,
   preserving them across revisions and revert. Never copy or delete the owner's selected file.
3. Bind named recipients on explicit draft/send requests using deterministic rules and the
   selected contact source. Freeze exact addresses in the draft; later contact changes cannot
   silently redirect it. Provide contact lookup through the normal traced capability contract.
4. Add attachment drafting/review, file-content privacy checks, changed-file rejection and
   sending precisely the verified bytes. Show complete body, recipients, thread and attachment
   purpose/hash at the irreversible gate. Keep existing send recovery and add a durable send
   claim so racing/repeated applications cannot duplicate an outgoing message.
5. Add exact-message reply drafting (Reply-To/From, Subject, In-Reply-To, References, threadId)
   and owner-approved waiting tracking. Read-back verifies exact recipients and service evidence;
   unknown/failed verification never authorizes another send.
6. Add optional Google Contacts read-only scope only behind owner-typed sign-in if that source
   is selected. Missing scopes fail closed; no fallback to a generic external connector.
7. Measure a visible synthetic communication acceptance slice and the existing golden set;
   run full tests, lint/format/spec/pre-commit checks; review privacy/recovery diff, document
   migration/rollback and activation; commit explicit paths, push and open a REST API PR.

## Acceptance cases

- Two exact name matches cause one useful question; aliases and explicitly selected addresses
  remain bound through draft, revision, review and send.
- A missing contact, multiple addresses or a group never causes an inferred recipient.
- A selected attachment's bytes, path, hash, size and purpose are visible; changes, disappearance,
  unsupported/private content and aggregate size limits fail before sending.
- A rejected send makes no POST, changes no draft status and creates no waiting obligation.
- Repeated/concurrent applications, timeouts and recovery cannot automatically send twice.
- A reply uses only the explicitly named message's thread/header evidence, with no reply-all
  inferred. A checked reply must come from an expected recipient in that thread after the send.
- Waiting is opt-in and reversible, with no automatic reminders or relationship inference.
- Contacts/private mail stay local except for permitted calls to the owner's own Google account;
  credentials and CRITICAL content never enter drafts, attachments or result errors.
- Existing plain mail, model compose/revise, draft deletion, retention and recovery stay working.

## What is implemented

### Explicit contacts and binding before generation

`memory/contacts.py` is a bounded local address book (500 entries, up to 20 addresses and 20
aliases per entry). It uses the existing SQLCipher driver and the trace store's key when the
trace store is encrypted. Lookup is case-insensitive **exact** name, alias or address matching.
Duplicate names, multiple addresses and missing entries produce a useful question, never an
inferred recipient. Groups require explicitly selected individual addresses.

`vesper contacts add NAME ADDRESS [ADDRESS ...] [--alias ALIAS]` selects and populates the local
book. `contacts remove N` asks before removing an entry (`--yes` is a typed command option).
Maintenance writes a durable, readable, content-free intent before changing the book and a
terminal receipt afterwards; if the intent cannot be made durable, nothing changes. Removing
an entry leaves existing drafts bound to their chosen address. This is different from
`vesper forget`, which follows recorded source dependencies and removes derived copies.

The normal parameter path recognizes explicit contact tokens, raises source sensitivity to
HIGH and resolves them **before** an ACTION is planned or a model composes an email. A contact
changed during generation cannot redirect the result: the exact address is already in the
typed parameters. Trace metadata records source IDs, not another copy of contact content.
Model composition still receives the person's writing brief, with written addresses removed
by its existing handler; contact records are never appended to a model prompt.

The existing descriptive writing flow (e.g. "write an email to the team about Friday's outing")
can remain unaddressed. It does not expand a group or invent an address and cannot be sent
without selecting recipients. Explicit individual names/aliases resolve or ask before writing.
The narrow grammatical forms below are supported; this is not a universal language parser.

### Optional Google Contacts

`contacts.google_search` uses only `contacts.readonly`, only after the owner explicitly types
`vesper google auth --with contacts`. The default Google scopes are unchanged. The existing
terminal-only consent, vault storage, egress gate, public-host checks and redirect refusal
remain in place. The owner must enable the **People API** in their own Google Cloud project.
Missing grants fail before a session or request is created. Revoking/dropping a grant never
causes an automatic fallback to another contact source or connector.

Search requests only names, email addresses and nicknames, warms Google's search cache as its
API requires, and returns at most 30 matches. The result is a candidate list, never a chosen
recipient. There is no directory search, "other contacts" access, contact editing, bulk sync or
silent import. To keep a chosen address locally, the owner explicitly uses `contacts add`.
Local entries do not silently change when Google Contacts changes.

Primary API references used for this implementation:
[People searchContacts](https://developers.google.com/people/api/rest/v1/people/searchContacts)
and [Gmail thread rules](https://developers.google.com/workspace/gmail/api/guides/threads).
Context7/vesper MCP were not available in this Codex session; official REST documentation was
the fallback. No owner contacts or mail were read for development or measurement.

### Exact selected attachments and reversible drafts

`memory/drafts.py` migrates existing stores additively and idempotently. Drafts and revision
history gain attachment manifests and thread metadata; old rows retain their original words,
recipients, IDs and timestamps, with empty new fields. Draft IDs are monotonic after erasure.
Revising words preserves attachments/thread identity; changing attachment selections creates
an earlier version for `vesper drafts revert N`. No selected owner file is copied or deleted.

`mail.attach` records an owner-selected **absolute path**, filename, size, SHA-256 and explicit
purpose. `mail.detach` removes one selected manifest entry and keeps the previous version.
The draft display and irreversible send gate show the complete body, exact addresses, thread,
attachment paths, purposes, sizes and hashes. W06 removes the old 160-character send preview.

Limits: up to five files, 5 MB each and 10 MB total. Supported inputs are UTF-8 TXT, Markdown,
CSV, JSON, LOG and RST, plus text-only DOCX/XLSX/PPTX with inspectable XML parts. Credential-like
and hidden names, local-only/never-index corpus sources, cloud placeholders, links/junctions,
opaque Office parts/media/macros, encrypted/binary ZIP metadata, XML entities and oversized
archives are refused. Office text, properties, attributes, comments and joined text runs are
checked, including known vaulted values. A regular Office file with a preview image may be
refused: this is a conservative format boundary, not support for arbitrary Office attachments.
PDFs, images, archives and executables are not accepted by this first attachment reader.

Selection, planning and applying each re-check permitted content and the selected hash. Apply
holds the verified bytes in memory and constructs MIME from those bytes, so a subsequent disk
change cannot substitute another payload. A draft changed after review also fails before POST.
Sensitivity classification retains the existing detector's limits; these checks are not a
proof that arbitrary obfuscated secrets can always be detected.

### Irreversible sending and evidence

`gmail.send` remains IRREVERSIBLE and ALWAYS_CONFIRM. No pre-approved/voice/trigger exception
was added. A declined gate makes no POST or send claim. The sending account is checked again
before applying the plan. The ACTION's existing W03 operation ledger remains in use.

Before POST, `DraftStore.claim_send` writes a transaction with FULL SQLite synchronization.
The same request cannot apply twice, and another request cannot send the same claimed draft.
Concurrency has one winner. A missing response, timeout, crash or post-send read-back failure
does not release the claim. A claimed draft cannot be revised or reverted to bypass the lock.
There is deliberately no "reset uncertain send" shortcut: inspect Sent and the recovery
receipt before explicitly drafting a new message. The current claim permits at most one send
per request ID, including a parent task ID; multiple outgoing messages require separate
requests and approvals. It is not a provider-wide exactly-once protocol.

Read-back checks the acknowledged service message ID, SENT label, **exact** recipient set,
subject, normalized body SHA-256, attachment names/hashes and selected thread. Additional
CC/BCC recipients fail. The former substring recipient comparison was removed. Missing body
evidence fails; direct sends are also held to their requested words and addresses. When needed,
attachment bodies are read through the existing guarded, bounded Google download path.

The draft is marked sent once Gmail acknowledges its ID, before read-back, so a later failed
check cannot cause another send. The user-facing result then says the send was acknowledged
but not fully verified and asks for a Sent check. This is evidence of service submission,
not proof of SMTP delivery, recipient identity or that a human read the message.

### Exact-message replies and opt-in waiting

`mail.reply` reads headers of the exact Gmail message ID the owner selects. It checks that the
returned ID matches, rejects duplicate/ambiguous reply headers and requires one usable
Reply-To (otherwise From) address, Message-ID, References and thread ID. It preserves the
reply subject and supplies `threadId`, `In-Reply-To` and `References` on send. No incoming body
is sent to a model, no reply-all is inferred, and no unselected message is quoted.

`mail.track_reply` explicitly enables on-demand waiting for a sent draft, using the service's
sent message/thread, actual recipient set and sent timestamp. `mail.check_reply` counts only
later messages in that exact thread from an expected address, excluding the sent message and
SENT-labelled messages. A found reply does not prove the content resolves a commitment.
`mail.stop_reply` is local and works **offline without Google credentials**, including after
revocation. No background watcher, reminder, notification, relationship fact or obligation is
created. "Reply to my latest email" is not an exact-message selection and is not guessed.

### Privacy, ancestry and erasure

New source-bearing results carry a HIGH floor. Trace assembly preserves a higher existing
label. Composite artifacts inherit source labels, require protected checkpoint storage and
restrict subsequent model interpretation of private produced artifacts to the local rung.
Unexpected private data without a checkpoint key fails closed before it is stored as an
artifact or passed to another step. This is intentionally a refusal rather than a plaintext
fallback; callers assembling such tasks must provide the existing protected checkpoint key.

Contacts and draft creators retain source request IDs. The content-free lineage projection
follows `communication_sources` and recorded parameter bindings alongside existing memory,
conversation, cache and parent/child dependencies. Forgetting a contact source reaches derived
drafts and their revisions; forgetting a waiting request removes that watch while preserving
an independently created sent draft. Showing/revising a draft records its source ancestry.
Cleanup removes selected manifests, not the owner's original attachment or a remotely sent
email. Legacy drafts without recorded origin do not acquire invented ancestry.

Content-free send deduplication tombstones remain so a delayed worker cannot repeat an erased
irreversible send. Explicit address-book removal is not identity-wide erasure of existing
mail, Google Contacts or external copies. Existing W05 erasure and snapshot limitations apply.

## Owner commands and activation

Examples only: the paths below are not assumed to exist and were never read by development.

```powershell
vesper contacts add "Rahul Rao" rahul@example.com --alias "research lead"
vesper "find contact research lead"
vesper "draft an email to research lead about results saying Ready for review"
vesper 'attach "C:\Reports\results.csv" to draft 1 for reviewing the figures'
vesper "show draft 1"
vesper "send draft 1"                      # the existing irreversible gate asks
vesper "track replies to draft 1"           # explicit, no background notifications
vesper "check replies to draft 1"
vesper "stop tracking replies to draft 1"  # works offline
vesper "draft a reply to gmail message abc123 saying Thank you for the figures"
vesper "detach attachment 1 from draft 2"
vesper drafts revert 2
vesper contacts remove 1                   # asks; previously bound drafts stay bound

# Optional; only the owner types this and completes Google's consent.
vesper google auth --with contacts
vesper contacts google "Rahul"
vesper google auth --without contacts

# Visible, local synthetic measurement; no owner account/store or generative call.
vesper eval --communications
vesper eval --communications --json
```

## Verification evidence

- Before changes: golden v66 **719/755**, recall@1 **473/493**, zero wrong dispatches,
  **17/17** execution cases verified. Recorded with `--record`.
- An intermediate candidate fell to **713/755** with zero wrong dispatches: the new tools
  appeared on unrelated requests. Words-only `intent.needs` and narrow grammars corrected
  that regression; no similarity threshold or timing test was loosened.
- Golden v67 adds 21 visible synthetic communication controls: **740/776**, recall@1
  **486/506**, zero wrong dispatches, **17/17** execution cases verified, zero generative
  calls. All 21 additions pass, and the prior 755 decisions retain their baseline count.
  Non-copied routing **95.1%**, recall@1 **95.6% of 456**, zero wrong dispatches over 710
  non-copied entries. The 66 pre-existing copied examples were not enlarged. The existing
  separate route metric still has one wrong model route and seven model requests unanswered.
- Focused integration runs: **179 passed** (mail, contacts, Google grant/connectors, composite,
  privacy and erasure); later **108 passed** after request preflight and stronger read-back;
  encrypted legacy migration, concurrent send claims and Office hidden-value tests also pass.
  The final nine-file W06 acceptance test group has **56 passed**.
- Final frozen candidate: **6,573 passed, 5 opt-in skips, zero failures** in **599.19 seconds**
  (`.venv/Scripts/python.exe -m pytest -q`). Source and test hashes were identical before and
  after the full run. **138 specs valid**, lint clean, **691 Python files** formatted,
  skill stack valid; explicit-path pre-commit checks pass.
- Communications v1: **19/19 passed**, zero false completions, unexpected sends or untraced
  requests; zero generative calls and $0. Real request-path synthetic timings on battery:
  p50 **130.595 ms**, p95 **231.899 ms**. The service transport is stood in, so these are not live
  Google/network latency measurements. Result:
  `src/vesper/eval/results/communications-v1.json` (source-stable, fixture fingerprint included).
- A final review added a regression proving private artifacts are refused **before ACTION
  planning**, as well as before tools/models. It failed before the common pre-step guard was
  moved ahead of both execution branches. The 34-case privacy/composite group then passed.
  Earlier full runs were deliberately stopped during final review; neither is completion
  evidence. A CLI bridge regression also caught `contacts find/google` prefixing "request"
  instead of using the registered `run` command. Both wrappers now have parser-boundary tests.
- The complete diagnostic suite found eight integration failures (**6,565 passed, 5 opt-in
  skips** on that earlier candidate). Fixes isolate the new erasure fallback's draft store
  from the owner's encrypted stores, declare all eight new golden capabilities, register
  contact help/denial hints and the self-description category, and update the page's expected
  attachment-count field. The missing-recipient test now supplies no recipient at all: W06
  deliberately accepts an exact local contact alias before resolving or asking. The credential
  guard, missing-recipient behavior and body-free draft-list assertion remain enforced.
  A fresh **103-case regression group passed** after all eight fixes.
  A subsequent full run was interrupted at 60% when the agent session stopped; it is not
  completion evidence. The final complete run above restarted from the beginning on the
  identical source/test hashes. No deadline, assertion or safety gate was loosened.
- Final golden v67 resolution p50/p95 on battery: **13.05/26.21 ms**. The old 10 ms stage-6
  target remains unmet; no timing assertion or safety threshold was loosened. These runs are
  not an isolated power/CPU comparison and do not establish a speed improvement.
- Final frozen source SHA-256:
  `8ffb8796e49b7602c5fe09c5b34d891ebf89337c958c9bbef4c799a14f8c3fb7`.
  Frozen test SHA-256: `24be05311e280ade002e5f421cff5ab82052ab71fbdb25570e602a3bff75ebe3`.

The visible communications v1 catalog has 19 synthetic cases: normal/ambiguous/missing local
contacts, optional Google search/missing grant, exact/changed/private attachments, declined,
duplicate and uncertain sends, exact/ambiguous replies, expected/unexpected reply senders and
an offline stop. It uses real `run_request`, executor, verifiers, confirmation, W03 ledger and
local stores, with a synthetic service transport and all socket connections/DNS refused.
The scratch-home context also isolates the vault redactor; changing filesystem paths alone
would not isolate Windows Credential Manager. Reports contain IDs, counts, hashes and timings,
never contact/mail/attachment text. Synthetic timings exclude real Google/network latency.

## Upgrade, rollback and remaining owner acceptance

No package was installed, no provider added, no live account accessed and no mail sent by
development. New Google permission remains ungranted until the owner's terminal consent.
No automatic trigger, remote access, sign-in or autonomy setting was changed.

W05 is merged in PR #78; this branch begins at that merged `main`. Draft migration is additive
and preserves old rows. A pre-W06 reader cannot safely send a draft carrying new attachments
or thread metadata, and cannot enforce a new pending-send claim. **Do not roll back only the
binary and then send mail from a migrated store.** Retain the W06 reader, or restore a
consistent owner-approved pre-W06 set of stores and binary. Never restore erased content or
replay a sent/uncertain message from an old backup. There is no automatic downgrade migration.

Owner live acceptance remains separate: enable the optional People API/scope if wanted,
select contacts, and manually exercise a reviewed message/attachment/thread with the intended
recipient. Do not infer real recipient delivery from synthetic transport results. Earlier
W00/W02 field gates remain open. After W06's verified PR, W07 commitments/day planning is next.
