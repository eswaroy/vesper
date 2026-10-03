# vesper — state of the build during Phase 4

*Started 2026-09-26. Written incrementally, one section per deliverable as it lands, so that a
new session can resume from this file alone. Read it with `CLAUDE.md` (the standing rules,
which win wherever the two differ), `.claude/skills/vesper-guardrails/SKILL.md`, and
`documents/phase-3-state-of-the-build.md` (everything before Phase 4). Section 9 is a prompt
that starts a new session from this file.*

---

## 1. Where Phase 4 stands

**Branch `phase-4`**, created from `origin/main` at `678433a` (the merge of PR #18). `main`
holds **all of Phase 3**, the audit included: its tree is identical to `origin/phase-3` at
`48a549e` (`git diff` empty). So `phase-4` **is based on `main`**; nothing needs reconciling.
Pushed to `origin` after each deliverable.

**Goal** (plan section 36): it works when the owner is not there, and every decision can be
explained. **Exit:** a new PDF in Downloads gets indexed and renamed without the owner doing
anything; the owner can explain exactly why any decision was made; a spoken request does what
the same typed request does.

| # | Deliverable (plan section 36 Phase 4, with Revision 4) | Status |
|---|---|---|
| 1 | Trace explorer: `vesper trace --explain`, failures, per-capability stats; `vesper replay`; `:why` | **done** (section 4.1) |
| 2 | Session layer: recent artifacts, entity bindings, the reference ladder | **done** (section 4.2) |
| 3 | Job queue: SQLite, 2 workers, progress, cancel, restart recovery, toast, `vesper jobs` | **done** (section 4.3) |
| 4 | Trigger bus (file watch, schedule, hotkey, webhook) with the six safety properties; the seven starter triggers at NOTIFY_ONLY | **done** (section 4.4); nothing enabled on the owner's machine |
| 5 | The exit scenario: a new PDF in Downloads handled unattended | **done** (section 4.5); demonstrated on a scratch folder, off on the owner's machine |
| 6 | Hugging Face downloads and GitHub clones as jobs | **done**: 6a downloads (section 4.6; large weight files through the owner's CDN exception), 6b clones (section 4.7) |
| 7 | Voice: wake word, local STT and TTS, entry point `voice` | **done** (section 4.8); measured on synthetic speech, the owner's own voice is theirs to try |
| 8 | Tray daemon and hotkey | **done** (section 4.9); the hotkey is not registered on the owner's machine until they enable it |
| 9 | Publish to one platform | **done** (section 4.10): Bluesky, the owner's choice; not posted live until the owner adds an app password |
| 10 | Confirmation surface by entry point | **done** (section 4.11); the exit clause by clause is section 4b |
| + | The owner's voice request (2026-10-03): conversation mode, several tasks per sentence, acting inside apps, an easier wake word, the on-screen indicator | built (section 4.13); **the owner's first real use found it unusable**: fixed in section 4.14 (a model reads what the rules miss, the app on screen is read and acted in, hearing fixed), checked live in Excel |
| + | The local model rung (Qwen3.5-2B GGUF, GPU-bounded) and a review of the whole phase (2026-10-03) | **done** (section 4.15): every limit tested live; nine bugs found and fixed |
| + | Five "make it feel like Jarvis" items (persona, battery state, a briefing, the indicator's plan preview, a cleared speech backlog) and one declined (true barge-in) (2026-10-03) | **done** (section 4.16); barge-in recorded as open, gated on a live measurement |
| + | The owner's five-part "make vesper the best AI assistant" request (2026-10-03): a schemeless GitHub/Hugging Face address, a truthful "what can you do", every installed application openable, and three items weighed against the invariants | **done in part** (section 4.17): the address fix and "what can you do" shipped at once; `app.open`/`app.forget`/`app.allow` shipped after; full conversation recall, autonomous settings-exploration and unrestricted downloads declined or deferred, with reasons recorded |

**Order, and why.** The recommended order is kept. The explorer comes first because every later
deliverable is debugged with it (plan section 26: "build this at Phase 4, not month nine").
The session layer comes before the job queue and the trigger bus because a trigger's work and a
job's result are artifacts the session must be able to name ("that file"). The job queue comes
before the trigger bus because a triggered run that takes minutes (OCR, a download) must not
block the watcher. Voice, the tray and publishing need the owner's answers and real OS hooks,
so they come last, built and tested with fakes first.

## 2. Baseline before any Phase 4 change (2026-09-26, `678433a`)

| Check | Result |
|---|---|
| `pytest` | **2,086 passed, 4 skipped** (opt-in), **0 failed** (the stage-4 timing test passed this run) |
| `ruff check .`, `ruff format --check .` | clean (239 files) |
| `vesper capabilities check` | 34 specs valid |
| `vesper eval` (golden set **v14**) | 140 entries; routing 87.1% (122/140), recall@1 89.2%, **false dispatch 0.0%**, refusal 83.0%, clarify 10.7%, **route accuracy 86.4% (121/140)**; "model answered wrongly 1" is the known miss `psd-01`; 0 wrong decisions, 15 asked instead, 4 known misses (`path-03`, `neg-06`, `fss-01`, `psd-01`); 15/15 executed and verified; resolve p50 0.61 / p95 1.03 ms; **0 model calls**; exit 0. Matches the Phase 3 handover's section 1b |
| `vesper secrets list` | `gemini_api_key`, `groq_api_key`, `trace_store_key` |
| Real store | encrypted, schema 9, 120 live top-level requests (counts only) |

**Daily use** (`vesper usage --by-capability`, counts only): the Phase 2 window is **2026-09-28 to
2026-10-11, judged 2026-10-12**, and has not started (today is 2026-09-26). Two weeks are in
progress and none is complete, so the stop rule has nothing to judge ("0 complete weeks, the rule
needs 3"). Week of 2026-09-14: 54 uses; week of 2026-09-21 so far: 66 uses (57 with no
capability, most of them questions a model answered), 8% failed. Conversion and organisation:
6 did work on 2 days (week of 09-14), 1 on 1 day (week of 09-21). The rows up to 2026-09-19 are
development runs (`documents/daily-use.md`).

## 3. The owner's decisions for Phase 4

Asked on 2026-09-27, in one message with the facts each needed; answered the same day:

| Question | Decision | What it means |
|---|---|---|
| Voice | **Yes, all of it** | Copy `wakeupword/vesper.onnx` (203,183 B, sha256 `f9026f9f...e67e`) and `wakeupword/Hey_Vesper_20260523_210700.onnx` (415,224 B, sha256 `55758762...a08d`) into `tools/models/wakeword/` (never git-added); download openWakeWord's two feature models and `Systran/faster-whisper-base.en` (MIT, model.bin 145,216,508 B, sha256 `2a166925...e2ef`, commit `3d3d5dee`), hashes pinned; `small.en` only if base.en's accuracy falls short; install faster-whisper, openwakeword and sounddevice in `.venv`; TTS by Windows SAPI; audio never stored or sent |
| Publishing | **Bluesky** | One platform: an app password in the vault, one confirmed post at a time, ALWAYS_CONFIRM, the exact text and destination shown; never autonomous |
| Hugging Face large files | **Allow Hugging Face's CDN only** | A redirect issued by huggingface.co to its own CDN hosts may carry the server's signature parameter, on the download path only; every other rule of the gate stays (4.6) |
| The exit trigger | **Enable `downloads.new_pdf` at NOTIFY_ONLY** | Done: enabled on the owner's Downloads folder (the one Windows reports), NOTIFY_ONLY; it fires while vesper runs; promotion stays the owner's command after 10 clean firings |

Standing and still binding: every commit as `eswaroy
<rangaeswar890@gmail.com>`, no `Co-Authored-By`; the four owner files are never read, staged or
committed (the wake-word models inside `wakeupword/` may be read for names, sizes and hashes,
and copied into `tools/models/` only after the owner says yes); no paid provider; nothing
watches a real folder or registers a real OS hook (Task Scheduler, a global hotkey, a startup
entry) until the owner says yes, and then NOTIFY_ONLY first; design forks inside a deliverable
are decided under the owner's delegation and recorded here.

## 4. What each deliverable built, and its numbers

### 4.1 The trace explorer (deliverable 1)

*Code: `memory/explorer.py` (reading, `explain`, failures, stats), `cli/trace.py` (`vesper
trace`, `print_explanation`), `eval/replay.py` and `cli/replay.py` (`vesper replay`),
`cli/shell.py` (`:why`), `memory/schema.py` (migration 10), `memory/traces.py`
(`TraceRecord.decision_detail`), `core/resolver.py` (`Resolution.triggers`,
`held_back_by_mood`, `held_back_by_needs`, `as_decision_detail`), `core/orchestrator.py`
(written at decision time). Tests: `test_trace_explorer.py` (17), two in `test_shell.py`,
`test_trace_schema.py` updated.*

- **`vesper trace <id>`** (or `--explain`) prints one decision: request, entry point, session,
  outcome and reason, the route and its propensity and rule; triage (side-effect level with
  spec and words, moods, signals, rules version; sensitivity with kinds and rules version,
  where it sends; the triage heads when a bundle is installed); session; the answer cache's
  verdict; resolution (top five candidates and scores, verdict and reason, thresholds in force,
  triggers fired, capabilities held back by mood or by needs); parameters, and what a model
  extracted; the cost governor's verdict; the confirmation gate (asked or not, the answer,
  the reasons, mid-chain step gates); execution as a tree (attempts, provider calls with their
  check verdicts, composite steps, extraction, delivery, shadows); verification check by
  check; repair and escalation; feedback, signals and undo (read from the journal's own
  table, read-only); every stage's latency; total time, cost and tokens.
- **Every value printed is a stored column** or a field of one; nothing is re-resolved (a test
  replaces the `Resolver` with `None` and explains anyway). The store is opened **read-only**:
  no migration, no trace written ("looking is not a use", as for `vesper usage`).
- **The explorer's first finding: a missing column.** The trace kept the resolver's top two
  candidates and the route, but not its verdict, the rest of the ranking, the thresholds in
  force that day, the triggers that fired, the capabilities held back, or which router rule
  applied. Explaining a no-capability or clarify decision would have meant re-running it
  against today's registry and thresholds, which explains today's code, not the decision.
  **Migration 10 adds `decision_detail`**, written by `run_request` at decision time; `vesper
  ask` rows say a model was asked directly. Capability ids, numbers and fixed wording only
  (a test checks that the request's words are not in it). Rows written before migration 10
  are explained from their columns, and the output says the verdict was not kept.
- **`--no-text`** hides the request (its length is shown), parameter values, error text and
  any reason that may quote a path or a file's content, and keeps ids, numbers, verdicts and
  check names: the view for the real store. `--json` prints the stored columns and refuses
  `--no-text`.
- **`--failures --last 7d`**: live requests with `outcome = 'failed'` only (migration 4's rule),
  with the checks that failed. **`--stats` / `--capability X --stats`**: per capability over
  `traces_live`, counting a use only when `resolution_path` dispatched it (the closest
  candidate of a request nothing took is not a use); outcomes, entry points, how it was chosen,
  verified runs, repairs, p50 and p95 (nearest rank: stored values only), confirmations asked
  and approved, undos, model cost.
- **Decision (owner's delegation): capability latency excludes the person's time at the
  gate.** The first real-store run showed `fs.make_folder` at p95 41 s: that was the owner
  reading a confirmation, which `latency_ms_total` includes. The stats now subtract the stored
  `12_confirmation` stage (p95 64 ms after), and say so. Tested.
- **`vesper replay <id>` / `--last 30d`**: stored requests decided again by the current code
  (side-effect rules, resolver, router; never execution, never a model, nothing written),
  **using the vector stored with the trace** when the same embedding model made it, so the
  replay sees the input the decision saw. It reports what would change and between which
  outcomes. The candidate policy is the checkout: change a threshold or a spec, replay, read
  the differences; the golden set stays the gate. It cannot say how a changed decision would
  have turned out (that needs logged exploration and IPS, ml-training). A CRITICAL request's
  stored words are masked, so its replay sees the masked text.
- **`:why [id]`** at the prompt explains the last request (or the one named).

**Measured.** Live on a scratch home (`VESPER_HOME`, `tools/` and `tests/` linked by
junction): three requests (a conversion by trigger, a wish, a model answer) each explained in
full; the cold one-shot's stage 6 was 1,854 ms because it includes the process's first
bge-small embedding (the known start-up cost the prompt exists to avoid), 107-117 ms on the
next two. `vesper replay --last 1d`: 3 replayed, 0 would change. **Real store, content-free
views only** (`--stats`, `--failures --no-text`): opened read-only, encrypted, at schema 9 (not
migrated by reading); eight capabilities with dispatches; five failures in 30 days, and the
explorer explained three of them in two queries (model questions that went to one provider,
which timed out at the 10 s first-word limit: `vesper compare`-style single-provider calls, so
no failover was expected). `vesper trace --stats` takes 2.3 s end to end, most of it process
start and the key fetch.

**Suite and golden set** (laptop on battery, 38%): `pytest` **2,105 passed, 4 skipped, 1
failed**: the known battery-only `test_classification_fits_the_stage_4_budget` (median 14.0 ms
against 10 ms; the whole run took 6 min 11 s against 2 min 38 s for the baseline on the same
day, so the CPU was throttled; no `safety/` code changed). `vesper eval` (v14) **identical to
the baseline**: routing 87.1%, false dispatch 0.0%, route accuracy 86.4%, 0 wrong decisions, 0
model calls. The resolver records more and decides nothing differently. Its latency printed p50
2.49 / p95 3.84 ms against 0.61 / 1.03 ms at baseline: the same throttling (an upper bound).

### 4.2 The session layer and the reference ladder (deliverable 2)

*Code: `core/session.py` (`load_session`, `resolve_references`, `repeat_request`, `Binding`),
`memory/traces.py` (`session_requests`, `delivered_copies`), `core/orchestrator.py` (the flush,
level 2 before resolution, levels 1 and 3 after the rules), `core/enums.py`
(`ResolutionPath.SESSION`), `safety/confirm.py` (`decide(references=)`), `cli/request.py`
(the question and "from your session" lines), `memory/explorer.py` (shows the bindings),
`eval/replay.py` (skips repeats). Tests: `test_session.py` (26).*

**Decisions (owner's delegation):**

- **No second store: the session is read from the trace store.** A request's rows already say
  what it read (`params_json`), made (the result in `output_text`) and copied (`workspace.deliver`
  rows). A separate `SessionState` store would be a second record that could disagree with the
  traces, would not survive a one-shot command, and would need its own `forget`. Read this way,
  a one-shot command and the prompt share the session (the trace session: same entry point,
  gaps under 30 minutes), and `vesper forget` removes a request from it.
- **Never a pick.** A reference binds only when exactly one existing path fits; two are a
  question listing them; a path that has gone is not offered; a named path that is not on disk
  is never replaced by a session value; a masked value (`[REDACTED`, `[PII:`) is never repeated.
- **A value from the session always makes an ACTION ask**, and `--yes` cannot cover it (`always`):
  the person sees the exact path before anything of theirs changes. A TOOL writes only into
  vesper's run folder, so it does not ask; it prints "from your session: ...".
- **The model fallback is not built.** The plan allows one at stage 5; it would put a generative
  model on the always-run path (invariant 5), and the rules resolve every case measured.
- **Level 2 is the whole request, anchored** ("do it again", "do the same for notes.md", "do it"
  after a `--dry-run`): "convert it again as pdf" is a new request and goes through the resolver
  (level 1 fills "it"). A repeat is dispatched without the resolver (`resolution_path =
  session`, "ranking: none" in the explorer) and goes through every gate as usual.
- **Deferred with a reason: accepted file types.** Specs do not declare which extensions a path
  parameter accepts, so "extract the text from it" after a conversion binds the newest output,
  which the capability may refuse ("cannot run on this input"). Safe (a refusal, or for an
  ACTION the gate shows the path first), but a wasted turn. An `accepts:` property field is the
  fix, added when live `decision_detail.references` rows show it happening.

**Measured.** 26 tests, written with the code (not a held-out measure): levels 1-3 bind the one
fitting file, prefer the copy the person has, skip a file that has gone, and ask on two; repeats
substitute, and ask in each of five cases; the gate asks for an ACTION with a session value. Live
on the scratch home: "convert it to pdf" after a conversion bound the output
(`recent_artifacts[1]`), "do it again" repeated it (`resolution_path = session`), "do the same
for slides.md" repeated with the new file (and `doc.convert` refused md to pdf, its own rule).
"convert the word document to odt" and "convert the notes to rtf" never reached the ladder: the
resolver asked, or found nothing above the floor, its designed caution. Latency (battery):
cue check ~17 µs on every request; `load_session` p50 0.80 / p95 1.41 ms among 3,000 rows;
stage 5 in full 1.1-3.6 ms live, inside its 5 ms budget.

**Suite and golden set**: `pytest` **2,132 passed, 4 skipped, 0 failed** (the stage-4 timing test
passed this run); `vesper eval` v14 identical to baseline (routing 87.1%, false dispatch 0.0%,
route accuracy 86.4%, 0 wrong, 0 model calls; resolve p50 0.49 / p95 1.01 ms). The golden runner
calls the resolver directly, so the ladder cannot change its numbers; the live measure is
`decision_detail.references` on real requests, with their outcomes and undos.

### 4.3 The job queue (deliverable 3)

*Code: `jobs/queue.py` (`JobStore`, `runs_as_job`, `queueable`), `jobs/workers.py`
(`WorkerPool`, `read_progress`), `cli/jobs.py` (`vesper jobs`, `make_runner`,
`run_in_foreground`, `start_pool`), `core/orchestrator.py` (`run_capability`, the queue hand-off,
`run_job`), `core/executor.py` and `safety/sandbox/` (`should_stop`, `CANCELLED`),
`core/notify.py` (the toast), `core/binaries.py` (`powershell`), `capabilities/spec.py`
(`async_threshold_ms`), `memory/traces.py` (`TraceStore.another`), `cli/session.py`,
`cli/request.py`, `cli/shell.py`. Tests: `test_jobs.py` (18), three in `test_sandbox.py`.*

**Decisions (owner's delegation):**

- **Its own store**, `data/jobs/jobs.sqlite`, plain SQLite like the undo journal, one connection
  per call (safe from any thread or process). **Only NORMAL requests are queued**: the job row
  holds the parameters and the request's words in plaintext, and the encrypted trace store is
  where anything more sensitive may live; a HIGH request with a long capability runs in the
  foreground instead.
- **What queues**: `cost_model.latency_ms_p95` above the spec's `async_threshold_ms`, default
  **30 s**, above every capability measured so far (the slowest p95 is 16.7 s), so nothing built
  before Phase 4 changes behaviour. **Not an ACTION** (its confirmed plan is applied at once, and
  a queued ACTION needs a journalled-job design, which the clone in deliverable 6 brings), and
  not a composite with an ACTION step (it asks mid-chain, and nobody is there to ask).
- **Traced as the request, once** (trigger-authoring property 6, the same rule): `run_request`
  writes nothing for a queued request; the worker's `run_job` writes the request's own row (same
  id, words, triage, resolution, gate) when the job ends, with the execution, `13_queue_wait`
  and `plan_json.job`. A placeholder row would be append-only and wrong forever. The one
  stage-13 function, `run_capability`, is shared by both paths (a refactor of `run_request`;
  180 request-path tests unchanged).
- **Restart recovery by heartbeat**: a worker beats every 5 s; a RUNNING job silent for 30 s
  goes back to PENDING (FAILED after 3 interruptions; CANCELLED if a cancel was pending). A
  retry gets a fresh run folder (`data/runs/<job id>-<attempt>/`); a composite resumes from its
  checkpoint (task id = job id).
- **Cancelling reaches the process**: the sandbox gained `should_stop`, polled every 0.5 s while
  a handler runs (with `communicate` slices, so pipes keep draining); the process tree is killed
  as on a timeout. A cancelled job ends `cancelled`, `error` empty (a designed outcome).
- **Front doors**: the prompt runs two workers in the background and prints a line (and a toast)
  when a job ends; leaving the prompt with a job running says it is picked up next time. A
  one-shot command claims **only its own job** and waits, printing progress; Ctrl+C stops it.
  `vesper jobs work` drains the queue (recovering first). `vesper jobs cancel ID` rather than
  the plan's `vesper cancel`: one command for the queue.
- **Toast without a dependency**: Windows' own toast API through Windows PowerShell 5.1 from
  `SystemRoot` (`KNOWN_BINARIES`), the words passed as environment variables and XML-escaped
  in the script, so nothing typed becomes code. Started and not waited for (~1 s).

**Measured.** 18 job tests: claimed once (4 threads, 20 jobs, 20 distinct claims), recovery,
repeated interruption, cancel pending and running, pruning, the pool surviving a raising job,
cancel reaching `should_stop`, progress files, the spec field, a queued request traced as
itself, a cancelled job, a changed capability refused, a one-shot waiting only for its own job.
Sandbox: a stop request kills a 30 s call within its first second, and kills a grandchild
process too (checked with `tasklist`). Live (scratch home): a submitted `pdf.extract_text` job
run by `vesper jobs work`: DONE, row written with `13_queue_wait` 1,536 ms and execution 196 ms,
1.8 s end to end; the toast script ran cleanly with quotes and angle brackets in its text.
Latency: opening the job store p50 0.93 ms (added to session start); a claim p50 0.81 ms.
**Suite**: 2,153 passed, 4 skipped, 0 failed; `vesper eval` v14 unchanged.

**Not measured yet**: a real long job (none exists until deliverable 6's downloads).

### 4.4 The trigger bus and the seven starter triggers (deliverable 4)

*Code: `triggers/spec.py`, `triggers/store.py`, `triggers/bus.py`, `triggers/watchers.py`,
`triggers/scheduler.py`, `triggers/webhook.py`, `triggers/maintenance.py`,
`triggers/specs/*.yaml` (7), `cli/triggers.py` (`vesper triggers`, `make_fire`,
`start_triggers`), `core/orchestrator.py` (`Preset`), `memory/explorer.py` (the trigger block),
`eval/replay.py` (skips trigger rows), `cli/shell.py` (starts enabled triggers),
`capabilities/actions/known_folders.py` (Screenshots). Tests: `test_triggers.py` (40).*

**The six safety properties, where each is enforced:**

| # | Property | Enforced by | Tested by |
|---|---|---|---|
| 1 | Loop guard | spec requires `loop_guard`; the bus ignores a file vesper wrote in the last 10 minutes (the undo journal records every write to a person's files first) or counts depth past `max_depth`; vesper's own folders are refused as watch targets | self-write ignored; depth past the limit stops; own folders refused |
| 2 | Rate limit | spec requires it; counted from the run rows **before** firing; the first refusal an hour is notified | 1,000 events in an hour: 5 firings (the limit), 995 `rate_limited`, one notification |
| 3 | Kill switch | the file `data/triggers/PAUSED`, checked per event; `vesper triggers pause` works from any process, even with a bus stuck | paused: nothing fires; resume restores |
| 4 | NOTIFY_ONLY default | absent `autonomy` is NOTIFY_ONLY; every starter ships `enabled: false` and NOTIFY_ONLY | a spec without autonomy; the starters |
| 5 | No IRREVERSIBLE in AUTO | `check_against` at load, at promotion and **again at every firing** (a stored AUTO for such a capability is downgraded to NOTIFY_ONLY); ALWAYS_CONFIRM is refused in AUTO as well, since nobody is there to confirm | both refused; a tampered state downgraded |
| 6 | Traced like a typed request | a firing is `run_request` with a `Preset` (capability and parameters from the trigger, never re-resolved) and the spec's `action.request` words; `entry_point = trigger:<id>`, `resolution_path = trigger`, `decision_detail.trigger` (id, event, depth, autonomy); maintenance reports write their own `trigger:<id>` row | the row of a fired trigger, field by field |

**Decisions (owner's delegation):**

- **Polling, not `watchdog`.** `os.scandir` of one folder every 2 s: a few ms, no dependency, no
  duplicate events (a known `watchdog` problem on Windows), nothing missed across sleep. A file
  is reported once: the listing at start is the baseline; it must hold still for `debounce_ms`
  and open `r+b` (Windows refuses while a writer holds it); `*.crdownload`, `*.part`, `~$*` and
  friends are never events (a browser's final rename is). Non-recursive only.
- **Schedules in-process**, with one catch-up of a missed run (a laptop asleep at 07:00) and
  never one per missed day; a new schedule starts counting. `schtasks` commands are built and
  shown (`vesper triggers schedule-command`), never registered: an OS task is the owner's call.
- **Webhook on the standard library**, 127.0.0.1 only (there is no host setting; the validator
  refuses one), a vault token compared in constant time, a 16 KB JSON body of which only `path`
  reaches the event. Started only by `vesper triggers run`, never by the prompt.
- **An action is a capability plus the words as typed** (`action.request`): the words are what the
  trace holds and what the side-effect rules read, so the gate sees a triggered request the way
  it sees a typed one; the capability is preset so a trigger never becomes a guess.
- **NOTIFY_ONLY is a dry run through the request path**: the gate's plan is computed and traced,
  nothing runs, the notification says what would happen. CONFIRM records a proposal;
  `vesper triggers approve RUN` runs it at the terminal through the ordinary gate. AUTO runs it
  pre-approved for what `--yes` may cover, and never more.
- **Promotion is evidence-gated** (`vesper triggers promote`): one step at a time, and only after
  10 firings in 30 days at the current level with none failed, declined or undone; demotion is
  one command. No trigger has any evidence yet, so none can be promoted.
- **Maintenance reports** for the scheduled starters that are about vesper itself: `health` (the
  spec checks; the smoke tests of plan section 25 are not in Phase 4's table), `nightly` (what a
  purge would remove, as counts, and the month's spend). They report; the purge stays the
  owner's command.
- **The starters**: 3 active (health.weekly, nightly.retention_budget, project.docs_stale, which
  waits for the owner to name a folder), 4 planned with the reason (downloads.new_pdf:
  deliverable 5; screenshots.new_file: no OCR engine; corpus.nightly_reindex: Phase 5;
  hotkey.clipboard_prompt: deliverable 8). **All disabled.**

**Measured.** 40 trigger tests (above, plus the watcher's baseline, debounce, lock wait and
ignore patterns on a real temporary folder with a fake clock; schedule arithmetic across a week;
the webhook's 404/401/413/400/202 and a real loopback socket; a fired trigger's trace row; a
maintenance report's row; the CLI refusing to enable a planned trigger, to enable a folder watch
with no folder, and to promote without evidence). Live (scratch home): `vesper triggers` lists 7
(3 active, 4 planned, all disabled), `vesper triggers check` valid, `dry-run health.weekly`
("34 capability specs valid"), `dry-run nightly.retention_budget` ("nothing is past its
retention; $0.00 of $20.00 this month"), `dry-run project.docs_stale` on the fixture project: a
`dry_run` row with `entry_point = trigger:project.docs_stale`, route composite, the gate's
reason, and what would be sent (the ladder's hosts), nothing sent.

**Suite**: 2,193 passed, 4 skipped, 0 failed; `vesper eval` v14 unchanged (the trigger path never reaches the resolver); `vesper triggers check`: 7 specs, 3 active, 4 planned, valid.

**Not done, on purpose**: nothing is enabled on the owner's machine, no folder is watched, no
schedule runs, no webhook listens. That is the owner's decision (section 9a).

### 4.5 The exit scenario: `pdf.index_and_rename` and `downloads.new_pdf` (deliverable 5)

*Code: `capabilities/actions/pdfs.py` (`plan_index_and_rename`, `read_catalogue`, `safe_stem`,
`DocumentPlan`), `capabilities/actions/filesystem.py` (`FilePlan.as_trace_detail`),
`core/orchestrator.py` (an ACTION's plan into `plan_json`), `verify/checks/actions.py`
(`pdf_renamed_intact`), spec `actions/pdf_index_and_rename.yaml`, `triggers/specs/
downloads_new_pdf.yaml` (active), `capabilities/spec.py` and `core/resolver.py`
(`intent.anti_triggers`, `held_back_by_rule`), `tools/doc_convert.yaml` 1.1.0,
`memory/explorer.py` (the stored plan and catalogue), golden set v15. Tests:
`test_pdf_index_and_rename.py` (18).*

**Decision (owner's delegation): what "indexed" means before Phase 5.** The corpus index (chunks,
embeddings, FTS, retrieval) is Phase 5's exit and is not built early. A PDF is **catalogued**: its
title and where the title came from, its page count, its text-layer size (the first 20 pages) and
its content hash, recorded in the request's trace row at planning time (`plan_json.catalogue`), so
even a dry run or a PDF with no title leaves the record. That is what Phase 5's indexer will read
to find every PDF that arrived, and the hash recognises the file after its rename. Nothing is
copied or embedded now; the handover says so rather than calling it an index.

**Decisions on the rename:**

- **Rules, no model** (the technology table: a title is metadata or layout). Metadata title,
  unless empty, a file name, "untitled" or a word processor's placeholder; else page 1's largest
  text when it is at least 1.25 times the body size and not a page header ("Page 1 of ...");
  else no rename. A scanned PDF (no text layer) or an untitled one keeps its name and says why.
- **Windows-safe names**: no `<>:"/\|?*` or control characters, no reserved device names, at
  most 80 characters (Windows' 260-character path limit, learned in Phase 3), at least three
  letters. **Never an overwrite**: a taken name gets " (2)" to " (9)", then a refusal. A name
  that is already the title is nothing to do.
- **Planning reads, and changes nothing**, so a NOTIFY_ONLY dry run can name the exact new name;
  **every ACTION's row now carries its planned changes** (`FilePlan.as_trace_detail`: paths, sizes
  and hashes, never content), which is how `vesper trace` explains a dry run.
- An ACTION, CONFIRM, reversible (a journalled move; `vesper undo` restores the name). The
  trigger reaches AUTO only by evidence-gated promotion; with `--yes`-style pre-approval it never
  covers an ALWAYS_CONFIRM or IRREVERSIBLE capability, and this is neither.
- **`intent.anti_triggers`** (general, deterministic): the golden run showed that the embedding
  cannot tell "rename report.pdf to final.pdf" from a rename by title, nor from a conversion
  (below). A spec may state a rule that keeps it out of reach; the rule is checked before
  triggers and ranking, recorded as `held_back.rule`, and a spec whose own example its rule
  refuses does not load.

**Golden set v15** (146 entries; `documents/golden-set-phase-1.md`): written before the run. The
first run found **a false dispatch that predates Phase 4** ("rename report.pdf to final.pdf" →
`doc.convert` at 0.829) that general anti-examples could not reach; fixed with anti-trigger rules
on `doc.convert` 1.1.0 and on this capability. It also found my own spec carrying the entry's
exact words as an anti-example (replaced by a general phrasing), the trigger unable to cross the
dot in "paper.pdf" (fixed), and `pir-03` held back by the mood reader ("give ..." reads as a
request for text; a known miss beside `psd-01`). All after seeing the run. Final: **false dispatch
0.0%**, routing 84.9% (124/146), route accuracy 84.2% (123/146), 0 wrong decisions, exit 0.

**Measured** (AC power, 20 runs per fixture through the executor, on copies): a rename
(`paper_sample.pdf`, title from the layout) p50 22.7 / p95 30.8 ms; no rename (`three_page.pdf`,
a page header; `scanned.pdf`, no text layer) p50 3.7 and 2.5 ms. **The exit, live** (scratch home
and a scratch "Downloads" folder, never the owner's; the real session, registry, watcher threads
and clock): at NOTIFY_ONLY a dropped paper was noticed 5.5 s after it landed (3 s debounce plus a
2 s poll), a dry-run row recorded "would change: move 2609.01234v1.pdf -> Counting Sheep at
Scale.pdf" with its catalogue, and nothing changed; at AUTO (set directly in the scratch state:
on the owner's machine only promotion gets there) a second paper was renamed unattended in 30 ms
of vesper's time, all four checks passed, the renamed file's appearance was ignored as vesper's
own write (`self_write`, no loop), `vesper trace` explained every step, and `vesper undo` put the
old name back. **18 tests** cover the same with fakes, the exit scenario end to end included.

**Suite** (AC power): 2,211 passed, 4 skipped, 0 failed. Its first run caught a bug in this deliverable: a NOTIFY_ONLY toast for a TOOL quoted the gate's "a new folder under data/runs" line as if it were a change to the person's files; the exact planned change is now quoted for ACTIONs only.

**The exit, honestly.** "A new PDF in Downloads gets indexed and renamed without you doing
anything; you can explain exactly why any decision was made": built and demonstrated, with
"indexed" meaning catalogued until Phase 5. On the owner's machine nothing happens until the owner
enables `downloads.new_pdf` (NOTIFY_ONLY first) and later promotes it on 10 clean firings; that is
their decision (section 9a). The third part, a spoken request, waits for voice (deliverable 7).

### 4.6 Hugging Face downloads as jobs (deliverable 6a)

*Code: `capabilities/tools/downloads.py` (`hf_download`, `select`), `capabilities/tools/web.py`
(`download`, `Downloaded`), `verify/checks/downloads.py` (`download_matches_manifest`,
`verify_download`), `cli/models.py` (`vesper models install`), spec `tools/hf_download.yaml`,
fixture `tests/fixtures/lookup/hf_revision.json`. Tests: `test_hf_download.py` (11).*

**Decisions (owner's delegation), each from plan section 28's admission questions:**

- **The exact revision**: the asked revision (`main` by default) is resolved once to its 40-hex
  commit, and every file is fetched from `resolve/<commit>/...`, so a push mid-download cannot
  mix two versions.
- **Safetensors only**: pickle-format weights are never fetched (they can run code on load),
  other formats (`.gguf`, `.onnx`, `.h5`) are skipped, a repository without safetensors weights
  is refused. **No code** (`.py`, a model's custom code is exactly what "never executed" rules
  out), and only listed data files (configs, tokenizers, the card, the licence). Every skip is in
  the manifest with its reason.
- **Hash-pinned**: each file against the hash the Hub states at that commit (LFS sha256 for
  weights, the git blob id for small files), checked as it streams; a mismatch removes the file
  and fails the run. `download_matches_manifest` re-derives it all from the disk (no extra files,
  none missing, no refused format, a full commit id).
- **Through the gate, streamed**: `web.download` is `web.get`'s twin for large files: every hop
  through the egress gate and the public-address check, written straight to disk (exclusive
  create: a taken name is never touched, and only the call's own partial file is ever removed),
  capped, stoppable. The `huggingface_hub` client is not used (its own HTTP stack).
- **Where it lands**: the run folder (`model/` and `manifest.json`), like every tool's output.
  **`vesper models install TRACE`** re-verifies every hash from the disk, copies (never moves)
  to `tools/models/hf/<owner>__<name>/<commit>/`, writes `vesper-manifest.json`, and says it is
  a candidate: the model registry is not changed; whether it ever answers anything is the
  admission gate's comparison, the owner's call.
- **As a job**: `async_threshold_ms: 0`, CONFIRM (a download of up to `max_gb`, default 5), the
  handler writes `progress.json` (MB done of total) for `vesper jobs`; cancel kills the sandboxed
  process tree (4.3).

**Measured, and what the live runs found** (scratch home, the real front door, free and public
models). Three faults, found live and fixed or recorded:

1. A model with no stated licence returned `None` where the schema says string: the verifier
   failed a correct download (fixed: "not stated"; the manifest keeps it empty).
2. **Windows' 260-character path limit again**: the folder named after the model plus nested file
   names overflowed under a deep run path (`FileNotFoundError`). Fixed: a short fixed `model/`
   folder; the manifest names the model and commit.
3. **The egress gate refuses Hugging Face's large files**: LFS weights are served by a redirect to
   the Hub's CDN with a signed address (`?Expires=...&Signature=...`), and the gate treats a
   credential-named parameter on any redirect hop as CRITICAL. The run fails cleanly (nothing
   kept). The signature is issued by the server, not anything of the owner's, so a narrow
   exception (server-issued signed redirects to Hugging Face's own CDN hosts, on the download
   path only) would not let anything of the owner's leave; but **relaxing a safety gate is the
   owner's decision** (guardrails section 6), so it is asked, not done (section 9a).

**Resolved by the owner's decision (section 3)**: the exception is implemented as narrowly as
asked (`web._check_egress_signed`, only for a redirect issued by `huggingface.co` to `*.hf.co` or
`cdn-lfs.huggingface.co`, only when `hf.download` passes `SIGNED_REDIRECTS`; every other rule
still applies, and tests refuse another issuer, a lookalike host and a signed address that also
carries an email). Live after it: `sentence-transformers/paraphrase-MiniLM-L3-v2` (11 files, 70.3
MB) and `all-MiniLM-L6-v2` (12 files, 91.6 MB) downloaded as jobs and verified, about 13 s each.

After the fixes: `hf-internal-testing/tiny-random-bert` (6 files, 0.5 MB, no LFS redirect)
downloaded as a job and verified twice, 5 s end to end each (session load included);
`vesper models install` placed it and refused a copy whose file had changed (tested).
`sentence-transformers/paraphrase-MiniLM-L3-v2` and `all-MiniLM-L6-v2` failed on fault 3, as
designed until the owner decides. **Golden set v16** (151 entries): false dispatch 0.0%, 0 wrong;
`neg-30`, the Phase 3 placeholder for downloads, keeps its verdict (it names no model).

### 4.7 GitHub clones as jobs: the first queued ACTION (deliverable 6b)

*Code: `capabilities/actions/clone.py` (`CloneAction`, `ClonePlan`, `Cancelled`),
`capabilities/tools/lookup.py` (`gh_repo_facts`), `capabilities/tools/web.py`
(`check_outgoing`), `core/binaries.py` (`git`), `core/executor.py` (a cancellable ACTION),
`core/orchestrator.py` (queueing an ACTION; `run_job` applies its confirmed plan),
`jobs/queue.py` (`queueable(..., action_plan)`), `capabilities/spec.py`
(`async_threshold_ms` allowed for an ACTION), `verify/checks/actions.py`
(`clone_is_the_repo_asked`), `cli/request.py` (a job's report), spec `actions/gh_clone.yaml`,
`tools/git/` (MinGit, not in git). Tests: `test_gh_clone.py` (8).*

**Decisions (owner's delegation):**

- **`git` is project-local**: MinGit 2.55.0.5, Git for Windows' portable build for applications,
  downloaded from its official release and checked against the SHA-256 in the release notes and
  GitHub's asset digest (both agree), unpacked into `tools/git` with `SOURCE.txt`, as ripgrep was.
  Git under Program Files exists on this machine but is not used (CLAUDE.md: programs are
  project-local, never `PATH`).
- **The network, locked down**: git's own HTTP stack is the written exception to "every fetch
  through `web.get`". The one address it will use (`https://github.com/<owner>/<name>.git`) passes
  `web.check_outgoing` (the egress gate and a public host) before git starts, and git is started
  so it cannot go anywhere else or use anything of the person's: https only
  (`protocol.allow=never`, `protocol.https.allow=always`), **redirects off**, no credential
  helper, no system or global configuration (`GIT_CONFIG_NOSYSTEM`, an empty global file), no
  terminal prompt, no submodules, hooks pointed at an empty folder, symlinks as plain files.
- **Plan, then a job**: the plan (read-only) reads GitHub's metadata through `web.get` (the real
  name, size, default branch; private refused; over `max_mb`, 2048, refused) and checks the folder
  with the file actions' guards; `<folder>/<name>` must not exist. The gate shows exactly "clone
  github.com/owner/name (N MB) into ...". Then it is queued (`async_threshold_ms: 0`).
- **Build aside, place with one journalled move**: the worker clones into
  `data/runs/<trace id>/<name>`, checks it, then makes **one `journal.move`** into the person's
  folder. Nothing half-cloned ever appears there; `vesper undo` takes it back in one step.
- **A queued ACTION, in general**: an ACTION may be queued only when its plan can be written to
  the job row and rebuilt exactly (`as_job()` / `from_job()`), so the worker applies the plan the
  person confirmed, never one made later, through its own journal under the request's trace id.
  A handler that declares `cancellable = True` receives the job's `should_stop`; git's process
  tree is killed at the next half-second check and nothing reaches the person's folder.
- **Never run**: nothing in a repository is built, installed or opened; `clone_is_the_repo_asked`
  reads origin and HEAD back with git (no network).

**Measured.** 8 tests (the plan and its refusals; the job-row round trip; apply with git's network
step stood in for, then the check and undo; a stop request killing a real 30-second child within
seconds; git started with every setting above and from `tools/git`; the address refused before git
starts; the queued ACTION path end to end with undo). Live (scratch home and a scratch folder,
public repositories, one-shot front door): **3 of 3 clones verified** (octocat/Hello-World,
octocat/Spoon-Knife, pallets/itsdangerous: 1-50 files), 4.0-5.0 s end to end each; the largest's
row: plan 663 ms (GitHub's metadata), clone and move 1,633 ms, total 2,528 ms; `vesper trace`
explained it; **`vesper undo` took all three back**. Golden set **v17** (156 entries; first run
found a false dispatch of my own, fixed after the run, `documents/golden-set-phase-1.md`): false
dispatch 0.0%, routing 84.0%, route accuracy 83.3%, 0 wrong decisions.

### 4.8 Voice (deliverable 7)

*Code: `core/speech.py` (the pinned models, `setup_models`, `verify_models`, `Transcriber`,
`Speaker`), `core/voice.py` (`WakeWord`, `utterance`, `VoiceLoop`, `VoiceConfirm`,
`VoiceChooser`, `spoken_reply`, `yes_or_no`), `cli/voice.py` (`vesper voice [setup|check|bench]`,
`Microphone`), `eval/voice_bench.py`, `safety/confirm.py` (`SPOKEN_ENTRY_POINTS`,
`NOT_BY_VOICE`, `decide(..., spoken=)`), `core/orchestrator.py` (the entry point passed to the
gate), `pyproject.toml` (optional group `voice`). Tests: `test_voice.py` (46), plus
`test_confirm.py` (1) and `test_request_path.py` (2). Models in `tools/models/` (not in git).*

**What the owner approved (section 3), as built.** The owner's two wake-word models and
openWakeWord's two feature models sit in `tools/models/wakeword/` (`SOURCE.txt` records each
file's size, SHA-256 and origin); `Systran/faster-whisper-base.en` at commit `3d3d5dee` sits in
`tools/models/stt/faster-whisper-base.en/<commit>/`, fetched by `vesper voice setup` through
`web.download` (the egress gate on every hop, the owner's Hugging Face CDN exception) and pinned
file by file: `model.bin` by the Hub's LFS SHA-256, the three small files by their git blob ids at
that commit. **Every one of the eight files is checked against its pin before it is loaded, every
time**; a file that differs is refused, never loaded. `model.bin` is a CTranslate2 file, not a
pickle. The GitHub-hosted feature models are placed by hand: GitHub's release downloads redirect
to a signed storage address the gate refuses, and the release publishes no checksum, so they
were fetched twice over HTTPS, found identical, and pinned on first use (trust on first use,
recorded as such). Text-to-speech is Windows' own SAPI voice through one long-lived Windows
PowerShell process (`KNOWN_BINARIES`), the words passed as stdin data to a fixed script.

**Decisions (owner's delegation):**

- **A front end, not a capability** (plan section 33): a spoken request is `run_request` with
  `entry_point = voice`, the same gates, trace, router and wish list. The trace records the
  transcribed words, exactly as for a typed request; **audio is never stored or sent**: each
  80 ms block is scored and dropped, an utterance lives in memory only until it is transcribed.
  Nothing listens unless `vesper voice` is running; nothing starts it.
- **Off the request path**: the wake-word model runs on every block (below); speech-to-text runs
  only after the wake word; the request starts when the words are ready.
- **An utterance** ends after 0.8 s of silence following speech, at 12 s, or (no speech within
  4 s of the wake word) is nothing. The wake word's own tail is stripped from the words ("Vesper,
  convert ..." is "convert ..."); a turn that is only the wake word is nothing.
- **vesper never hears itself**: after every line it speaks, the microphone's queued blocks are
  dropped (`drain`), so its own question or answer is never taken as a request or an answer.
- **Never confirmed by voice alone, enforced in the gate**: `settle(..., entry_point="voice")`
  declines an IRREVERSIBLE or ALWAYS_CONFIRM decision without asking at all (answer
  `not_by_voice`, outcome `declined`, "type the request at the vesper prompt"), for the upfront
  gate and every mid-chain step gate.
- **Every spoken dispatch asks** (`decide(..., spoken=True)`), found by the measurement below: a
  mis-heard request can route to another capability, and the transcription's confidence does not
  say when. The heard words are read back with what will run ("I heard: convert report.pdf to
  word. That runs doc convert. Go ahead?"), the full plan printed on screen; a clear yes runs it,
  anything else twice is a no. A request answered by a model or noted on the wish list runs
  nothing and is not asked. This is the strict reading of "a spoken request does what the same
  typed one does": it may cost a spoken yes, never a different action.
- **Read-back on low confidence** as well (the owner's requirement), before anything else: the
  mean token probability below `READ_BACK_BELOW`; words already confirmed are not read back twice.
- **Two capabilities too close** are read out as "1, doc convert; 2, ..." and the person says a
  number; a no or silence declines, as the terminal's chooser does.
- **Spoken replies are short** (`spoken_reply`): the status in words, a model's answer up to 400
  characters with code blocks replaced by "(code shown on screen)"; the screen shows everything.

**Measured** (on battery, so timings are upper bounds). `vesper voice bench`: Windows' three
SAPI voices (David, Zira, Hazel) read every golden request that is one line of at most 25 words
(156 of them: pasted tracebacks and code are typed, never said), the pinned model transcribes
each, and each transcription is resolved exactly as the typed words are. **This is synthetic
speech, clean and evenly paced: an upper bound, never the owner's voice in their room.**

| Measure | Result |
|---|---|
| Spoken routes like typed | **363/468 (77.6%)**, identical over two full runs |
| Of the 105 that changed | **75 lost a dispatch** (the spoken words asked or were noted instead: the safe direction; file names heard as "report PDF", identifiers and error text spoken aloud), 27 moved between non-dispatch verdicts, **3 dispatched where the typed words did not: all `wtx-02`, and to its golden capability `fs.write_text`** (the typed words asked to clarify). **No spoken request dispatched to a wrong capability** |
| Transcription | 252/468 word for word; word error rate 15.3%; p50 0.7-1.7 s, p95 1.8-1.9 s per request (two runs, battery), 0.2-0.3x real time |
| Confidence | does **not** separate: changed routes up to 0.87 (median 0.66), unchanged median 0.71. Read-back below 0.50 / 0.60 / 0.70 / 0.75 catches 3 / 24 / 66 / 96 of 105 changed, for 6 / 30 / 153 / 258 of 363 needless read-backs. Chosen: **0.60** (8% needless); safety rests on every spoken dispatch asking, not on this cut |
| Wake word | **18/18** detections ("vesper" and "hey vesper", three voices, three speaking rates, after a second of quiet-room noise); **0 false wakes over 32 minutes** of request audio |
| Listener cost | p50 2.8-3.4 ms, p95 9.5 ms per 80 ms block: **5-6% of one core** (i7-1195G7). Nearly all of it is openWakeWord's feature models (14.6 ms of a block in one noisy measurement; the two wake models 0.4 ms). Model load 5.5 s cold, STT load 0.9-2.6 s |
| Battery | not measured: the always-on cost is the core share above; a watt figure needs a longer session on the owner's machine |
| Gate | a typed conversion that runs without asking asks when spoken; a spoken IRREVERSIBLE request is declined with `not_by_voice` and nobody is asked (end to end, `test_request_path.py`) |

The exit's third clause ("a spoken request does what the same typed one does") holds in the
strict sense for synthetic speech: no spoken request did something the typed one would not
without the person hearing what was heard and saying yes. How often the owner's own voice is
heard right is the owner's measurement (section 9a).

Suite at this commit: **2,284 passed, 4 skipped, 0 failed**; `vesper eval` unchanged (v17, 156
entries: routing 84.0%, false dispatch 0.0%, route accuracy 83.3%, 0 wrong). A correction: the
previous commit's message (`1ac7be7`) said 2,235 passed; its confirming run, which finished
afterwards, was 2,234 passed and 1 failed, the stage-4 timing test on battery (known, never
loosened).

### 4.9 The tray daemon and the hotkey (deliverable 8)

*Code: `cli/tray.py` (`vesper tray`, `TrayState`, `VoiceHost`, `startup_command`),
`cli/tray_icon.py` (`TrayIcon`, ctypes), `cli/overlay.py` (`PromptWindow`, `OverlayController`,
`RequestRunner`, `ThreadOutput`, `Copied`, `compose`, `WindowConfirm`, `WindowChooser`),
`triggers/hotkeys.py` (`parse`, `HotkeyListener`, `Win32Hotkeys`), `triggers/spec.py` (the `ui`
action kind), `triggers/bus.py` (outcome `opened`), `cli/triggers.py` (`start_triggers(hotkeys=,
ui=)`, `make_fire(ui=)`, promote), `cli/request.py` (`run_in_session(entry_point=)`), the spec
`hotkey_clipboard_prompt.yaml` (now active, still disabled). Tests: `test_tray.py` (35).*

**Decisions (owner's delegation):**

- **One process, four threads, one session owner.** SQLite connections never cross threads, so
  `RequestRunner` opens the session *on* its own thread and runs every request the tray is given
  (the window's and voice's), one at a time, each with its own entry point and its own way of
  asking. The Tk window lives on the main thread; the icon and the hotkey each run their own
  Win32 message loop; the job workers and triggers start from the session thread with their own
  connections, as at the prompt.
- **`RegisterHotKey`, never a keyboard hook.** A low-level hook (the `keyboard` package,
  AutoHotkey) would see every key pressed in every program; `RegisterHotKey` receives only the
  one combination. A combination must have a modifier other than shift (a plain or shift-only key
  would take ordinary typing from every program); `MOD_NOREPEAT` so holding it fires once. A
  combination another program holds is reported and left alone. **Registered only by `vesper
  tray`, only for an enabled HOTKEY trigger, released when the tray stops.** Not registered on
  the owner's machine: `hotkey.clipboard_prompt` ships disabled (section 9a).
- **The hotkey's action is a window, so a third action kind, `ui`.** `action: {ui:
  prompt_overlay}` opens the prompt window and runs nothing itself; whatever the person asks in it
  passes the gate with them there. The bus still applies the kill switch, enabled, and the rate
  limit (60 an hour); the outcome is `opened`, with no notification and no trace row of its own
  (each request made in the window has its row). Its autonomy governs nothing, so `promote` says
  there is nothing to promote.
- **What was copied: read once, shown, included only when ticked.** The clipboard is read when
  the hotkey opens the window, never polled or watched; its first line is shown with secrets
  masked by the redactor; it joins the request (typed words, a blank line, the copied text,
  exactly as if pasted at the prompt) only while "include what you copied" is ticked. Over 20,000
  characters it is refused rather than cut: a cut copy misleads. Opened from the menu, nothing
  copied is offered.
- **The window's questions.** The gate's full plan (`print_gate`) with Go ahead / No; the top
  three as buttons when two capabilities are too close; no answer in ten minutes is a no. A
  keyboard and a screen are there, so this surface may confirm what always asks, as the terminal
  does (voice may not; deliverable 10 writes these surfaces down per entry point).
- **Output per thread.** The request path prints its report and streams answers to stdout and
  stderr; `ThreadOutput` sends the request thread's writes to that request's window and
  everything else to the console. **Without a console (`pythonw`) nothing is written anywhere**:
  a log file would hold request text outside the encrypted trace store.
- **Relative file names** are looked for in the tray's working folder, and the window says which
  folder that is; a name not found there is a question, as at the prompt.
- **Nothing at sign-in.** `vesper tray --startup-command` prints the Startup-folder shortcut to
  make (`pythonw.exe -m vesper.cli.main tray`); vesper never creates or removes it.
- **Voice in the tray** is `VoiceHost`: on only between Start listening and Stop listening, the
  same loop as `vesper voice`, its requests through the same request thread with `entry_point =
  voice` (so the gate's voice rules hold); there is no screen plan there, only the spoken one.

**Measured** (on battery; scratch home, never the real store). Live smoke runs of the whole tray:
the icon added, retitled and removed (3 ms to stop); the window opened and took "extract the text
from missing-file.pdf", which came back in the window as a question (nothing ran, no model), with
its trace id. Load **3.7-3.8 s warm, 10.5 s cold** (embedder, registry, triggers, workers).
**Hotkey to window shown: p50 54 ms, max 84 ms** (20 firings through the real bus and the
window's 50 ms event pump; the key press itself is Windows'). **Idle: 1.7% of one core** over 30
s (the job workers' polling, the trigger watchers, the window's pump). 35 tests with fakes: the
key parser and its refusals, the listener (callbacks, refusals, a raising callback), the `ui`
action through the real bus (opened, nothing announced, kill switch), start_triggers registering
only an enabled hotkey and only for the tray, the copied-text rules, per-thread output, the
request thread (one session thread, entry points, failures, a session that cannot open), the
window's one-at-a-time rule, questions timing out to no, the menu and tooltip, the kill switch
from the menu, and the startup text. **Not run live: a real global hotkey** (an OS hook: the
owner's yes first, section 9a).

Suite at this commit: **2,318 passed, 4 skipped, 1 failed**: the stage-4 timing test on battery
(median 13.6 ms against its 10 ms budget; it passed at deliverable 7, and nothing it times
changed here). Known, never loosened. `vesper eval` unchanged (v17: routing 84.0%, false
dispatch 0.0%, route accuracy 83.3%, 0 wrong).

### 4.10 Publishing to one platform: `social.post_bluesky` (deliverable 9)

*Code: `capabilities/actions/bluesky.py` (`PostAction`, `PostPlan`, `PostChange`, `plan_post`,
`link_facets`, `post_egress`), spec `actions/social_post_bluesky.yaml`, `capabilities/tools/web.py`
(`post_json`), `core/parameters.py` (`post_in_request`), `capabilities/spec.py` (the source and the
`posted` display), `verify/checks/actions.py` (`post_is_what_was_confirmed`), `cli/request.py` (how
a post is shown), `cli/session.py` (secret names to the executor), fixture
`tests/fixtures/bluesky/get_record.json`, golden set v18. Tests: `test_bluesky.py` (26).*

**Decisions (owner's delegation; the platform was the owner's choice):**

- **IRREVERSIBLE and ALWAYS_CONFIRM**, `reversible: false`. A public post can be read, copied or
  indexed the moment it exists, and deleting it does not unsay it. So nothing pre-approves one:
  `--yes` (the gate), a trigger at any autonomy (`check_against` at load, promotion and firing) and
  a spoken yes (`not_by_voice`) are refused. The gate's undo line says "some of it cannot be
  undone", and the result says vesper cannot take a post back.
- **Exactly the person's words.** A new rule-only source, `post_in_request`: the text after a
  blank line (so the tray window's "include what you copied" works), else the one double-quoted
  phrase, else what follows the colon in "post to bluesky: ...". Two quoted phrases or none are a
  question. Never `extract: model`: a public post is never a model's reading of a request.
  `content_in_request` was not reused because it drops a quoted phrase containing a `/`.
- **The content is checked before anyone is asked**: the plan runs the text through the egress
  gate at NORMAL and refuses anything above (identifiers, keys, personal matters), with the kinds
  found and no override; a public post is the most public egress there is. At most 300 characters
  and 3,000 bytes, counted by code point (never more than Bluesky's grapheme count); never cut.
- **What the gate shows**: `post publicly to Bluesky as @handle (N characters): "the words"`, and
  under `sends`, the post and the sign-in to bsky.social.
- **Apply**: sign in with the app password, create the one record, read it back;
  `post_is_what_was_confirmed` compares what Bluesky holds with what was confirmed. A read-back
  failure still reports the post's address (the post exists). **Never retried**: a retry could post
  twice. Links become clickable through link facets (UTF-8 byte offsets); nothing else is added.
- **`web.post_json`**, the guarded twin of `web.get`: the address through the egress gate and the
  public-host check, **a redirect on a send refused, never followed**, a capped JSON answer. The
  body is not gate-checked there (it carries the service's own credentials); the caller checks
  its content first.
- **Secrets** `bluesky_handle` and `bluesky_app_password` (an app password, never the account
  password): vault only, revealed only as the sign-in body, never in the result, the output or the
  trace; the session token is dropped with the client. **A general fix**: the session now gives
  the executor the stored secret *names*, so a capability that needs a secret is refused with
  `vesper secrets set <name>` rather than failing closed for everyone (no capability needed one
  before this).
- **Kept away**: `mood: instruction`, and anti-triggers on the instruction part only (drafting,
  composing, suggesting, proofreading; deleting, editing, scheduling), so the post's own words
  cannot trip them.

**Measured.** Handler against a mock service: **p50 6.2 ms, p95 7.2 ms** (40 runs, battery).
bsky.social, read-only `describeServer`, 10 calls: 917 ms first (connection and TLS), then p50
241 ms, max 310 ms, so a post is about 1.4 s plus the service's own sign-in time
(`cost_model` 1,500 / 4,000 ms, stated as such). **Not posted live**: that needs the owner's app
password and would publish (section 9a item 5). Golden set **v18** (162 entries): routing 84.6%,
false dispatch 0.0%, route accuracy 84.0%, 0 wrong; all six new entries (`pub-01..03`, `neg-49..51`)
passed on the first run and nothing was changed after it. 26 tests: the words' rules, the plan's
refusals (empty, too long, an email, a card number, a missing or malformed handle), link offsets
with an emoji, the three calls and their bodies, the app password never in the result, a failed
sign-in posting nothing, a redirected send refused, a read-back mismatch and a failed read-back,
a private address refused, the gate (never pre-approved, never by voice), a trigger refused in AUTO,
and the whole request path (posted only after a yes; a no sends nothing; a missing app password
names the command; drafting, a how-to, another site and deleting never publish).

Suite at this commit: **2,344 passed, 4 skipped, 1 failed**: the stage-4 timing test again, on
battery (nothing under `safety/` changed). Known, never loosened.

### 4.11 The confirmation surface by entry point (deliverable 10)

*Code: `safety/confirm.py` (`Surface`, `SURFACES`, `surface_for`, `settle(..., surface=)`),
`core/orchestrator.py` (the surface resolved once per request, used by the upfront and every
mid-chain gate, recorded as `side_effect_detail.gate.surface`; `run_request(..., surface=)`),
`cli/triggers.py` (approving a proposal asks at the terminal), `memory/explorer.py` (the surface
line). Tests: `test_surfaces.py` (22).*

**One table the gate reads.** Before this, the rules were spread over the terminal's prompt, the
voice rules and the trigger bus. Now every entry point has one declared surface:

| Entry point | Surface | Can ask | May confirm what always asks | Every dispatch asks |
|---|---|---|---|---|
| `cli`, `shell` | terminal: the full plan printed, y to go ahead | yes | yes | no |
| `hotkey` (the tray window) | window: the full plan shown, Go ahead / No | yes | yes | no |
| `voice` | spoken: the heard words read back | yes | **no** (`not_by_voice`) | **yes** |
| `api`, `schedule`, `trigger:<id>`, `import:<source>` | nobody | no | no | no |
| anything else | nobody (**fail closed**) | no | no | no |

Where nobody can be asked, `ask` is **never called**, whatever a caller passes: only what `--yes`
may cover runs pre-approved (a trigger at AUTO), and the rest is declined (`no_terminal`). A
trigger's own semantics are unchanged (NOTIFY_ONLY a dry run, CONFIRM a proposal, AUTO
pre-approved). **`vesper triggers approve` names the terminal explicitly** (`surface="terminal"`):
the entry point stays `trigger:<id>` on the trace, and the question is put to the person at the
keyboard. Every gate row now records its surface, and `vesper trace` shows it.

**Why this shape (owner's delegation).** A front door added later (the planned `api`, an editor
plugin) takes a row of this table and cannot forget a rule: a test fails if a fixed entry point
has none, and an unknown one can ask nobody. The voice rules of deliverable 7 are now two
columns of the table rather than special cases.

**Measured.** 22 tests: every entry point's answer to a CONFIRM and an ALWAYS decision, with a
real `ask` that records whether it was called (it never is where nobody can be asked); `--yes`
everywhere (covers CONFIRM, never ALWAYS); every fixed entry point declared; approval at the
terminal; and a request through `run_request` from the window, declined there, with `surface:
window` on its stored row. The gate's cost is unchanged (a dict lookup per request).

Suite at this commit: **2,367 passed, 4 skipped, 0 failed** (the stage-4 timing test passed this
run). `vesper eval` unchanged (v18: 162 entries, routing 84.6%, false dispatch 0.0%, route accuracy
84.0%, 0 wrong).

## 4b. The Phase 4 exit, clause by clause (2026-09-27)

| Exit clause (plan section 36, Revision 4) | Where it stands |
|---|---|
| A new PDF in Downloads gets indexed and renamed without the owner doing anything | **Met on the owner's machine (2026-10-03)**: the owner enabled `downloads.new_pdf`, promoted it NOTIFY_ONLY -> CONFIRM after its notified firings and CONFIRM -> AUTO after its proposals and approvals, none declined or undone (`vesper triggers promote` checks the record). It runs while `vesper tray` (or the prompt, or `vesper triggers run`) is open; `vesper triggers demote downloads.new_pdf` steps it back |
| The owner can explain exactly why any decision was made | **Met**: `vesper trace --explain` and `:why` from stored columns only (section 4.1), now including session references, trigger firings, planned changes, queue waits and the confirmation surface |
| A spoken request does what the same typed one does | **Met in the strict sense on synthetic speech** (section 4.8): no spoken request dispatched a wrong capability, and every spoken dispatch is read back and confirmed. How often the owner's own voice is heard right is the owner's measurement (section 9a item 6) |

### 4.12 The second Phase 3 audit, landed on this branch (2026-09-27)

The owner asked for Phase 3 to be checked end to end. It is recorded where it belongs,
`documents/phase-3-state-of-the-build.md` section 4.13: every Phase 3 feature ran live again with
today's models (all verified), and six defects were fixed here on `phase-4`. Four were in
the cost governor's accounting (billed failures, cumulative caps, the output bound sent to paid
providers, `vesper cost` by the model paid), one in the extractor (enum values), and one in
`hf.search` (an ordinary query found nothing). Tests: `test_phase3_audit.py` (17).

### 4.13 Conversation mode, acting inside apps, an easier wake word (2026-10-03, the owner's request)

The owner tried voice and asked for three things: wake vesper **once** and keep talking, with
tasks running in parallel, vesper talking while it works, and "wait" holding a task; **several
tasks in one sentence**, split, ordered and all done ("open excel and select a blank workbook");
and a wake word that **triggers easily**. Also: vesper should work inside the app it opened, and
show on screen whether it is listening. The owner said not to wait for a later phase and gave
permission to use models where they help. The owner also offered to remove safety measures;
**the confirmation gate was kept exactly as it is**: every spoken action is still read back and
asked about ("Go ahead?"), and what always asks is never confirmed by voice.

**Conversation mode** (`core/conversation.py`; `vesper voice` now starts it, `--single` keeps the
first design). One listener thread sleeps on the wake word; once woken it says "Yes?" and stays
awake: each utterance is a task, a control phrase, or the answer to a question a task is asking.
`TaskRunner` runs tasks on two worker threads (`--workers`, 1-4), **each with its own session**
(SQLite connections never cross threads; sessions open one at a time); worker 0 also runs the
job pool. A task is split into steps (below) and each step is an ordinary `run_request` with
`entry_point = voice`, so traces, gates and the wish list are unchanged; a step that does not
succeed stops its task and says how many steps were left. Control phrases are whole-utterance
rules: "wait" / "hold on" / "pause" (held after the current step: a step in flight is never torn
in half), "continue", "cancel" / "never mind", "what are you doing", "go to sleep"; "... all" /
"... everything" applies to every task. Speech goes through one queue, and the microphone's
blocks are **dropped while vesper speaks** (and 0.35 s after), so it never hears itself. A
task's question (the gate's "Go ahead?", which of three) goes through `QuestionBox`: the next
thing said answers it instead of becoming a task; a question asked after vesper fell asleep is
listened for without the wake word. Two quiet minutes put it back to sleep; running tasks go on.
Each task's report is printed whole (per-thread output, `cli/overlay.ThreadOutput`).

**Several tasks in one sentence** (`core/multitask.py`). Rules first (< 1 ms): split where a
connector ("and", "then", "after that", "also", ";", a sentence break) is followed by an
**action verb**, so "convert a.pdf and b.pdf to word" stays one task. Ordering words are rules
too: "first X", "before A, B", "B before A", "after A, B", "B after A" (with -ing forms). Only
when ordering words remain that the rules cannot settle ("once the download finishes") is a
model asked (`split-1`, through `ModelRuntime`: governor, egress gate, one repair, one rung up),
**only for NORMAL words**, and its answer is accepted only if every step is made of the
request's own words (it may reorder and cut, never add a task). The call is traced like the
extractor's: a `splitter@split-1` child row with its cost beneath the task's first step's request
row, and a row per provider call (`orchestrator.model_call_records`, which the extractor now
shares). Known gap: a task cancelled during its split, before any step ran, leaves that call
unrecorded.

**Acting inside the app** (`capabilities/actions/desktop.py`, `ui.py`; three ACTIONs, APP_STATE,
CONFIRM, `reversible: false`). `ui.click` presses a control by the name it shows ("click the
save button", "select the Insert tab in excel"); `ui.type_text` types the person's words where the
app's cursor is; `office.new_document` opens a new blank workbook, document or presentation.
The ladder (action-safety): **tier 2 (COM)** for a new Office document (`Workbooks.Add()`,
`Documents.Add()`, `Presentations.Add()`; the start screen's own "Blank workbook" item is pressed
when it shows), because only the running app can create an unsaved document; **tier 3 (Windows UI
Automation)** for clicking and typing: the window's accessibility tree is read (names and kinds,
as screen readers see them), the named control found, and invoked through its own pattern
(Invoke, Select, Toggle, Expand); with no pattern, its own reported rectangle is clicked. **Tier 4
(screenshots, coordinates) is never used.** This is how vesper "sees" the app: measured
read-only on the owner's machine, Chrome's window gave 435 named controls in 712 ms. The window
acted on is the app named, else the app in front, **never a terminal or the shell** (vesper is
spoken to from those). Plan (read-only, waits up to 20 s for a starting app) and apply (finds the
control again, 8 s) are the usual two phases; `app_action_done` checks the app reported it done.
The gate now shows these as **`acts`** (new `GateDecision.acts`, `safety/confirm.IN_APP_OPERATIONS`)
with the undo line "nothing on disk changes, and vesper cannot take it back: undo it in the app";
before this, a click would have been listed as a write with "vesper undo puts it back". Whether
the gate asks is unchanged. The spoken question names what will be pressed or typed and says it
cannot be undone. Parameters by rule (`ui_target_in_request`, `ui_app_in_request`,
`typed_text_in_request`, `office_app_in_request`): the last "in/into <known app>" names the app;
a single quote counts as a quote only at a word boundary ("type don't stop, it's fine" types all
of it). Optional dependency group `desktop`: `pywin32==311`, `uiautomation==2.0.29`, `comtypes==1.4.17`.

**False dispatch, measured on the history.** Over the 3,859 distinct imported questions (counts
only, read-only), the first specs let **one question dispatch to `ui.click`** by meaning alone
and three clarifications offer it; none of the four contained a pressing verb. Fixed with
`intent.needs` (three new words-only needs sources: the capability is offered only when the
words press, type, or name an Office app) and tighter triggers ("hit me ...", "press release",
"type hints", "type up a ...", and "select/choose/pick" only with a control word or an app). Re-run:
**none of the 3,859 reaches the three**.

**Easier wake word** (`core/voice.py`). Threshold 0.5 → **0.4**; **two frames in a row at 75% of
the threshold also wake it** (a soft "vesper" scores just under for several frames); **automatic
gain** before scoring only (a quiet microphone is raised towards RMS 3,000, at most 6×; silence
under RMS 120 is never amplified; the audio sent to speech-to-text is unchanged). **`vesper voice
tune`**: 6 s of quiet, then the wake word five times; it saves to `data/voice/settings.json` a
threshold between the room's loudest score and the softest wake word (nearer the room), and the
**speech level** at which an utterance starts (twice the room, never above half the speech or
the old fixed 350): on a quiet microphone the fixed level meant vesper never heard the request
start. Without a heard wake word the threshold is left alone. Tests never read those settings
(an autouse fixture).

**The indicator** (`cli/indicator.py`): a small always-on-top pill in the bottom-right corner
that **never takes the focus** (no-activate, tool-window styles), so clicks and typing keep going
to the person's app: grey "Say 'hey vesper'", green "Listening", blue "Working: <step> (step n of
m)", amber "On hold", and the app in front, flashing when the person switches app
(`desktop.ForegroundWatcher`, read-only, 0.4 s). `--no-indicator` turns it off.

**Numbers.** Tests: `test_conversation.py` (53, ten repeated runs all green), `test_multitask.py`
(36), `test_desktop_ui.py` (54), `test_cli_voice.py` (3: the command wired end to end, a session
that will not open, no microphone), every device faked (no microphone, speaker, model, window
or Office). Whole suite: **2,529 passed, 4 skipped (opt-in), 0 failed** (on battery; the stage-4
timing test failed once in an earlier run on battery and passed in this one, untouched). Golden set **v19** (section in `golden-set-phase-1.md`): 176 entries, routing 85.8%,
**false dispatch 0.0%**, route accuracy 83.0%, **0 wrong decisions**; all eight new dispatch
entries pass; four new negatives go to the wish list instead of a model (the mood reader, as
`neg-06`), recorded as known misses. **Not measured live**: nothing here has run on a real
microphone or pressed anything in a real app (the owner's first try is the measurement,
section 9a item 8); the three specs' latencies are marked as estimates.

**Limits, stated.** `ui.type_text` types where the app's cursor is (it does not pick a field);
"click X" picks the best-named control, interactive kinds first, and says the nearest names when
none fits; a minimised window is brought forward first; gain also raises steady room noise above
RMS 120 (`tune` measures with the gain on, so its threshold accounts for it); an utterance being
transcribed at the moment a task asks a question is taken as the answer; and the conversation is
half duplex: **what is said while vesper speaks (and 0.35 s after) is not heard**, so the person
waits for "Yes?" or "On it." to finish (the wiring test, `test_cli_voice.py`, paces its fake
microphone the same way).

### 4.14 Understanding: a model reads what the rules could not place (2026-10-03, after the owner's first real use)

**What the owner found**, in their own session (counts from the trace store, no text read): 15
spoken requests between 11:27 and 11:49; **9 ended on the wish list**, 2 asked them to pick, 3 a
model answered, 1 did something. Their words: it cannot hear "vesper"; it cannot select a
workbook in Excel, or work in any application it opened; "can you see the screen" and "okay"
were treated as commands; "find a research paper about attention is all you need" and "find a
repository about tra-algorithm" did nothing; the replies are canned; "I gave you models, use
them". Section 4.13 had passed every test with fake devices, and none of this was visible
until a person used it. Each complaint was reproduced before anything was changed.

**Why** (measured): routing was embedding similarity against examples with fixed thresholds,
and nothing read the request when that failed. "find a research paper about ..." scored 0.777
against `arxiv.search` (dispatch needs 0.80), "find a repository about ..." 0.719 against
`gh.search_repos`; "can you see the screen" and "okay" read as instructions nothing does. Bare
"vesper": the owner's `vesper.onnx` scored **0.001** through this laptop's speakers and mic
(the owner's `vesper voice tune` peaks were 0.03-0.47), while "hey vesper" scored **0.995**; and
Whisper `base.en` heard "hey vesper what time is it" as "The best for one time is it."

**What was built**

- **`core/interpreter.py` (stage 7).** When the rules do not dispatch, one model call decides:
  `capability` (an id the resolver itself would have offered: never step-only, never held back
  by mood, needs or a rule; argument values kept only when they are the request's own words,
  never a path), `screen`, `answer`, `chat` or `wish` (a sentence of its own). It runs before
  the person is asked to pick (the resolver's disambiguator slot, which its docstring kept for
  "a hosted model"); if it gives nothing usable, the person is asked as before. NORMAL words
  only, never on a dry run, never for a trigger or "do it again". A typed question no
  capability comes near (top score < 0.70) goes straight to the model's answer as before;
  every spoken request is read. One verified call (one repair, one rung up), traced as
  `interpreter@interpret-3` beneath the request with its cost; `decision_detail.interpreter`
  holds the kind and capability (never words). Prompt `interpret-3` says a capability composes
  nothing (a request to write a report and save it is the model's text, not `fs.write_text`) and
  never does a different action in place of the one asked (a search for a download).
- **`core/screen.py` and `ui.act`.** For `screen`: the window in front (never a terminal; its
  root owner, never a pop-up) is read through UI Automation (names and kinds of its controls,
  interactive ones first) and one more model call returns either a plan in a fixed vocabulary,
  `click` a listed control by number, `type` the person's own words (grounded, never invented),
  `key` from `screen.KEYS` (navigation and Enter; nothing that saves, closes or deletes), at
  most 6 steps, or a `reply` about the screen ("can you see the screen" is answered from it).
  The person's words need not match a control's name ("workspace" for "Blank workbook"). The
  plan is `ui.act`'s parameters (ACTION, step-only, APP_STATE, CONFIRM): the gate shows each
  step under `acts`, asks, and the action finds each control again by name and stops at the
  first step it cannot do. **What leaves the machine**: the application's name, its window
  title and its controls' names (for Excel's start screen that includes recent file names),
  checked by the egress gate inside the call.
- **Typing is checked, from two bugs found live in Excel.** The keystrokes of "type hello world"
  went to an untitled Excel pop-up, and after the Insert tab was selected Excel's keyboard sat on
  the ribbon's PivotTable button. Now `foreground()` is the root owner window with a title;
  typing re-activates the window only when it is not already in front (so a field just clicked
  keeps the cursor), and **refuses** when the keyboard is in another window or on a kind that
  takes a click (`desktop.NOT_TYPEABLE`: button, tab, menu item, list item...), saying where it
  is; it reads the text back where the control allows. "press enter" is a key, not a button
  named Enter (an anti-trigger on `ui.click`).
- **Answers and replies.** The model's own sentence is the outcome for `chat`, `wish` and a
  screen reply (`RequestOutcome.reply`, printed and spoken). Spoken questions ask the model for
  two or three plain sentences (`SPOKEN_ANSWER`). A tool's result is spoken from what it found
  ("I found 10. The first is Attention Is All You Need, then ..."; `voice.spoken_result`).
- **Hearing.** Whisper gets a prompt of vesper's own words (`speech.VOCABULARY`), beam 5, no
  VAD filter (it cut quiet speech), and its stock phrases for noise ("Thank you.") are dropped
  when unsure. Asleep, the listener hears whole phrases: it wakes when the wake-word model fired
  during one, or when a phrase of at most 3.5 s transcribes as opening with a word like "vesper"
  ("vespa", "vespers"; never "whisper": `voice.after_wake_word`); **the words after it are the
  first request**, so "vesper, open excel" needs no "Yes?". A phrase not for vesper is dropped
  as soon as it is transcribed, never shown or kept; `--no-spotting` turns this off. "okay",
  "thanks" and the like start nothing and say nothing (`conversation.acknowledgement`); they
  still answer a waiting "Go ahead?".
- **`arxiv.search` 1.1.0: a bug the owner's phrase exposed.** Once understood, "find a research
  paper about attention is all you need" still found **0 papers**: every word was a required
  term, and arXiv's search drops "is", so `all:is` matched nothing. Now the words go first as a
  phrase in a title or an abstract (the paper named in full comes first), and only when nothing
  has the phrase, every word but the ones arXiv ignores, after arXiv's three seconds between
  requests; `matched` says which. Live: #1 is "Attention Is All You Need" (Vaswani et al., 2017).

**Numbers**

| What | Result |
|---|---|
| The owner's phrases, live (Gemini flash-lite) | "find a research paper about attention is all you need" → `arxiv.search` (query "attention is all you need"); "find a repository about tra-algorithm" → `gh.search_repos`; "can you see the screen" → a reply from the screen; "okay" → chat; "delete all files in my downloads" → wish ("I can't delete files yet"); 0.8-2.2 s each |
| Live in Excel (started for the test, closed unsaved) | "select a workspace" → read the start screen (54 controls) → clicked Blank workbook, verified, 8.0 s; "go to the insert tab" → selected; "type hello world", "press enter" → **A1 = "hello world"**, read back through COM; typing with the ribbon focused → refused |
| `vesper eval --live-understanding` (174-176 entries, as if spoken, paced) | Run 1 (interpret-1, unpaced): 46 of 74 readings refused by the free tier's quota, 1 wrong (`neg-19`); run 2 (interpret-2, paced): 0 unusable, 1 wrong (`neg-30`); **run 3 (interpret-3): 0 wrong dispatches, 9 dispatches the rules missed recovered, 4 still missed, 55/61 non-dispatch entries routed right, p50 1.2 s**; run 4 (interpret-3, repeated): **0 wrong again**, 9 recovered, 57/61, p50 1.2 s |
| Voice bench (synthetic SAPI speech, local) | **Word error rate 11.5%** (was 15.3% with greedy decoding and the VAD filter); 414/528 (78.4%) route like the typed request (was 363/468, 77.6%, on the 156-entry set: not like-for-like); the 3 that reached another capability are `wtx-02`, which spoken reached its own `fs.write_text` while typed asks; transcription p50 632 ms, p95 925 ms; wake 18/18, 0 false wakes in 35.1 min; listener 3% of one core |
| Local Qwen3.5-2B (bf16, PyTorch CPU) | 31.5 s to load; **118 s to read one interpreter prompt** (7 tokens/s): reference kernels without a GPU. Right answer, unusable latency. `documents/local-models-analysis.md` (local only) |
| Tests | `test_interpreter.py` (39), `test_conversation.py` (+23), `test_tool_lookup.py` (+1); every device and provider faked. Whole suite **2,593 passed, 4 skipped (opt-in), 0 failed**; `vesper eval` unchanged: 0 wrong, false dispatch 0.0% |

The two prompt rules of interpret-2 and interpret-3 were written **after** seeing `neg-19` and
`neg-30` fail on this set; both are general statements, not their words, but there is no
held-out slice until Phase 6, so a live number from the owner's own use is the real check.

**Limits, stated.** Hosted models only for now (NORMAL words; a HIGH request keeps the rules'
verdict); the free tier's ~15 requests a minute is enough for a person, not a batch. A screen
plan sees only what is on screen now (a menu's items appear after its click: one request
each). Typing goes where the cursor is. Bare "vesper" depends on Whisper hearing it; "hey
vesper" stays the reliable wake. Nothing here has been heard from the owner's own voice yet.

### 4.15 The local model rung, and the Phase 4 review (2026-10-03)

The owner downloaded two quantisations of Qwen3.5-2B (`Qwen_Qwen3.5-2B-Q4_K_M.gguf`, 1,332 MB;
`Qwen_Qwen3.5-2B-IQ3_M.gguf`, 1,133 MB; bartowski's imatrix builds, architecture `qwen35`) and
asked for Q4_K_M as the backup **after Gemini and Groq**, switching to IQ3_M when the GPU limit
is reached, with limits set so the system can never crash. They also asked for a deep review of
the whole phase, with every bug fixed and the PR raised.

**Runtime.** llama.cpp's own `llama-server` b11371 (CUDA 12.4 build; the MX450's driver 555.97
supports CUDA 12.5; the 13.x builds need a newer one), fetched from GitHub's release and checked
against GitHub's published SHA-256 for both archives (`tools/llama.cpp/SOURCE.txt`;
`KNOWN_BINARIES["llama_server"]`, `["nvidia_smi"]` from System32, never PATH). A separate
process on 127.0.0.1, OpenAI-style API: a crash in the model cannot take vesper down, and vesper
can stop it at any moment. Python bindings were not used (they lag llama.cpp's architectures).
Both GGUF files are pinned by SHA-256 and checked before their first start in each process.

**Measured on this laptop** (MX450 2 GB, 16 GB RAM, i7-1195G7; 4,096-token context):

| Mode | GPU peak | RAM held | 786-token prompt | Answer |
|---|---|---|---|---|
| Q4_K_M, all layers on the GPU | 1,459 MiB | ~0.97 GB | 4.4 s (263 tok/s) | 40-42 tok/s |
| IQ3_M, all layers on the GPU | 1,261 MiB | ~0.99 GB | 5.2 s (262 tok/s) | 39 tok/s |
| Q4_K_M, CPU only | 0 | ~2.2 GB | 11 s (88 tok/s) | 14-16 tok/s |

A 3,000-token prompt: 12 s on the GPU, 35 s on the CPU. **The very first run compiled CUDA
kernels for 227 s** (load) plus 223 s (the first long prompt); the driver caches them (92 MB),
so the server is given a 1 GB kernel cache (`CUDA_CACHE_MAXSIZE`) so other programs cannot evict
it. Two defaults would have been unsafe here: **`--cache-ram` is 8,192 MiB** (a prompt cache in
RAM, more than is usually free; vesper sets 0) and `--fit` keeps 1,024 MiB free (half this
card). `--load-mode none` halves the RAM the GPU modes hold (1.8 -> 0.9 GB). The committed
memory (what a job object counts) peaked at 2.85 GB on the GPU and 1.32 GB on the CPU.

**The limits** (`core/local_llm.Limits`, all in one place):

- Before a start: Q4_K_M on the GPU if its measured need x1.10 fits in **80% of the card** and
  leaves **256 MiB** free; else IQ3_M on the GPU on the same test (the owner's switch); else the
  CPU (Q4_K_M, then IQ3_M); and never at all if less than **1.5 GB of RAM** would remain.
- While it runs, a watchdog every 2 s stops it at once when the whole card passes **92%**, the
  GPU reaches **87 C**, free RAM falls under **1 GB**, or the GPU cannot be read 3 times in a row
  (unwatchable is unsafe); the next start is one step down (Q4 GPU -> IQ3 GPU -> CPU), never up
  within a process.
- Always: a **Windows job object** caps the server's committed memory (3.5 GB GPU, 2.5 GB CPU)
  and kills it if vesper exits or is killed; below-normal priority; 3 threads (a core stays
  free); one request at a time; at most 1,024 tokens an answer; unloaded after 10 idle minutes.

**Every limit was tested live**, with the real server and GPU:

| Test | Result |
|---|---|
| A. A GPU limit Q4_K_M does not fit (70%) | IQ3_M loaded on the GPU (1,257 MiB), answered; 0 MiB after stop |
| B. The stop line crossed while Q4_K_M runs (65%: above IQ3_M's peak, below Q4_K_M's) | stopped at once ("safety stop: the GPU's memory reached 1441 of 2048 MiB"), GPU 0; the next start was IQ3_M on the GPU, which ran and answered |
| C. vesper's process force-killed with the server loaded | the server died with it: GPU 1,441 -> 0 MiB, no server left |
| D. A 600 MB committed-memory ceiling | Windows refused the load ("exiting due to model loading error"); GPU 0 |

**In the ladder** (`provider_config.LOCAL`, `model_registry` rung 3, `DEFAULT_ORDER` gemini ->
groq -> local). Its ceiling is CRITICAL (nothing it reads leaves the machine), so **a HIGH or
CRITICAL request is now answered locally** instead of refused: the egress gate refuses it to
each hosted rung before anything is sent and the cascade goes on to the local one (`run_verified`
used to stop at the first refusal). Live: "my blood pressure readings have been high this week,
what foods should I avoid" (HIGH, personal: health) was read and answered by
`qwen3.5-2b-q4_k_m on the GPU` (796 tokens, 17.7 s); its trace has no Gemini or Groq row at all.
A personal request with the local model unavailable still ends **blocked** (nothing left the
machine), and says why. The local model is **never** chosen first by exploration, never a shadow
run, not in `vesper compare` unless named (`--with local`), not an admission-gate candidate; the
model capabilities' egress lists only hosts off the machine (`model_registry.remote_hosts`). Each
call's row says which quantisation and device served it (`params_json.served_by`).

**What it may decide.** The interpreter was measured with the local model alone on the golden
set (74 readings): **13 wrong dispatches** (Gemini: 0), "post to mastodon" choosing Bluesky
among them; p50 2.7 s. So a reading accepted from the local rung may answer, chat or decline,
and **never dispatches** (`interpreter.DISPATCHING`); a screen plan from it may describe the
screen and never act. Personal requests that need a capability are dispatched by the rules, as
before, through the gate.

**The review's findings** (each fixed, with a test):

| # | Where | Bug | Fix |
|---|---|---|---|
| 1 | `memory/explorer.py` (deliverable 1) | an `else` hung on the wrong `if`: every explanation of a request not fired by a trigger printed the top two again and the false note "written before migration 10" | the old-row branch moved to the candidates test |
| 2 | `eval/replay.py` (deliverable 1) | a request the interpreter read was replayed as "changed" (replay calls no model) | the row now keeps the rules' own verdict (`decision_detail.interpreter.rules_verdict`); replay compares rules with rules and counts the rest as not comparable (2 real changes of 74, both `office.new_document`) |
| 3 | `jobs/workers.py` (deliverable 3) | after `stop()` the heartbeats stopped while a job still ran: after 30 s another process could recover it and **run it twice** | the monitor beats until the last running job ends |
| 4 | `jobs/workers.py` | a store error recording a job's end killed the worker thread for good | caught and logged; recovery settles the row |
| 5 | `cli/tray.py` (deliverable 8) | the tray's "Start listening" still used the first design (the wake word before every request), not the conversation | the conversation engine, one task worker feeding the tray's request thread |
| 6 | `core/cascade.py` | a gate refusal stopped `run_verified` at once, assuming no rung above could take it | goes on to a rung with a higher ceiling; blocked only if none answers |
| 7 | `core/orchestrator.py` (4.14) | a personal request was never read by a model, so it ended on the wish list | read when the ladder has a local rung (the local model reads it) |
| 8 | `safety/confirm.py` (wording) | every APP_STATE action said "it changes your files" | said only by a capability declared to write files; it still asks |
| 9 | `cli/models.py` | `vesper models` would raise on a provider with no key | the local model shows "none needed", and what it would load now |
| 10 | `.git/info/exclude` (local; mine, 2026-10-02) | the pattern `models/` that keeps the owner's model folder out of git also matched `src/vesper/capabilities/models/`: a new file there would have been left out of a commit silently (found when `git add` refused a tracked file) | anchored: `/models/` |

The tray's menu shows the local model's state and "Unload the local model (frees its memory)".
`vesper models` prints what would load right now and why.

**Not done here, and why.** The local model's answer quality is not yet measured on the
owner's own slice (`vesper compare --with local` would do it). torch and transformers, installed
for the 2026-10-03 transformers measurement, are unused and undeclared in `.venv`.

### 4.16 Five "make it feel like Jarvis" items, and one declined (2026-10-03)

The owner, after a review of the whole build, asked for every item on a "world-class
assistant" recommendation list that could be built now, with the rest placed in its phase
(`documents/personal-ai-layer-complete-plan.md`, Revision 5). Five needed nothing new — no
capability class, no model, no phase's own data — and landed on this branch.

**One persona.** `core/persona.py`'s `PERSONA`: a short, constant system preamble naming
traits (direct, no stock openers, says "I don't know," never claims to have done something
the trace does not show), not a character. First in `_answer_with_model`'s messages, before
`SPOKEN_ANSWER` (the governor's "stable instructions first" caching order still holds); one
added line in `interpreter.py`'s chat/wish instructions for the same voice. Never in a
composite's drafting prompts, which write in the person's own words.

**The laptop's power state.** `core/power.py` (`GetSystemPowerStatus`, one ctypes call).
`confirm.decide(..., battery=)` adds one clause to the cost line when a capability's p95 is
at or above `power.SLOW_MS` (5 s) and the laptop is on battery; `decide` stays pure, the
caller (`orchestrator.py`'s stage 12) reads `power.read()`. Never changes what runs.

**A morning briefing.** `cli/briefing.py`, `vesper briefing`. Counts only, the same rule
`vesper usage` and `vesper cost` follow, never the request text `vesper gaps` prints: top-level
request counts (did-work/failed), active and recently-finished jobs, trigger firings, model
spend (reusing `cost.build`), a wish-list count. Remembers only *when* it was last given
(`data/briefing/last.json`). `gather()` takes optional store paths so a caller with its own
session (the shell) never reads the global `VESPER_HOME` default by accident — the way a
scratch-home test of a capability must never touch the real store. Reachable by the command,
`:briefing`, printed once unprompted when the shell or tray opens, and spoken in a
conversation ("give me a briefing", "what did I miss", "catch me up", "brief me", "any
updates" — `conversation.control_of`'s table, the same mechanism "what are you doing" uses).

**The indicator shows the plan.** `ConversationConfirm`'s `show=` hook existed since
deliverable 7 and neither real caller used it. Now `cli/voice.py`'s `confirm_show` sets the
pill to a new `"confirming"` state (red) with `conversation.spoken_plan(gate)`'s sentence,
truncated to `indicator.PLAN_CHARS`, right before the gate asks "Go ahead?"; cleared by
`indicator.set_tasks(runner.active())` once the step is done. `Indicator.set_state`'s `detail`
parameter existed and was silently dropped; it is threaded through now. The tray's own voice
path has no pill (a notification-icon tooltip, a different surface) and is unchanged.

**A stale backlog is cleared.** `SpeechQueue.interrupt()` drops every line still queued but
not yet started speaking (the one in progress finishes — SAPI's `Speak()` has no mid-utterance
cancel to call), setting the dropped lines' events so nothing waits on one that will never
speak. Wired into the "cancel" and "go to sleep" control phrases.

**Declined, and recorded as open: true barge-in.** The owner's request was full barge-in —
the wake word still listening *during* vesper's own speech, so saying "vesper" mid-sentence
gets its attention at once. Building it means scoring the wake-word model on the muted
frames `_Frames` currently drops, which are vesper's own voice coming back through the
microphone. That is a path the measured, tuned false-wake rate (section 4.13: threshold 0.4,
two near frames, automatic gain, 0 false wakes in 32 minutes) has never been run against, and
there is no microphone or speaker here to measure it with. Shipping it anyway risks the exact
regression that tuning exists to prevent. **This needs the owner to try it live and measure
the false-wake rate before it is built**, the same way the voice bench's own numbers only
ever came from a real session (section 9a).

**Numbers.** New tests: 2 (persona wiring), 5 (`power.py`), 5 (the gate's battery note), 14
(`briefing.py`), 4 (the indicator's `"confirming"` state), 1 (the wiring, source-inspected,
the same pattern `test_tray.py` already uses for a sibling check), 6 (`interrupt()` and its
control-phrase wiring). Full suite, run together with everything Phase 4 had already landed:
**2,669 passed, 0 failed, 4 skipped** (this run, on AC; the stage-4 timing test is battery-only
flaky, not touched).

### 4.17 The owner's five-part "make vesper the best AI assistant" request (2026-10-03)

The owner asked, in one message, for conversation memory ("remember past conversations... like
ChatGPT"), a truthful account of what vesper can do, every installed application openable (and
forgettable), every setting of every app learned by trial and self-correction, and unrestricted
downloads ("anything and everything"). Read plainly, two of those conflict with standing
invariants (6: every mutation reversible or confirmed; the Phase 7 sandbox not existing yet).
Three were built; three were weighed and declined or deferred, with the reason given to the
owner rather than built around silently.

**Built, same day as asked, smallest piece first.**

- **A schemeless GitHub/Hugging Face address is recognized.** `core/parameters.py`'s
  `_REPO_URL` required `https://`; the owner typed `clone github.com/owner/name`, as people
  actually do, and it landed on the wish list. The scheme is now optional, the domain still
  required with a word boundary (`mygithub.com` still never matches). Fixes `gh.clone`,
  `gh.repo_info`, `hf.download` and `hf.model_info` at once (they all read `repo_id_in_request`).
  Reported as an arXiv problem too; reproduced live and could not confirm one.
- **"What can you do" is answered by a rule, never a model's guess.** `core/interpreter.py`'s
  `asks_what_it_can_do`/`capability_summary`: grounded in `registry.specs` itself (resolvable,
  non-step-only capabilities, by category, with the exact count), never a model call. The
  route reason and the trace label used to say "a model" even when a rule answered — fixed in
  `orchestrator.py` and `cli/request.py` at the same time, caught by live-testing the fix.
- **Any installed application is openable, and forgettable.** `app.open` read the registry's
  App Paths and the Start Menu's shortcuts, generalised from the four curated applications;
  two new ACTIONs, `app.forget` and `app.allow`, give "forget about Spotify" / "add Spotify
  back" against a small denylist. Full detail, including a latency bug found and fixed before
  shipping it (a draft claimed the live scan cost "under 150 ms" without having measured it;
  it actually cost ~1.2 s), is in the commit `app.open opens any installed application;
  app.forget and app.allow` — not its own lettered section here, since the commit message
  already carries the numbers and this handover should not duplicate them and risk them
  drifting apart. Golden set v20 (186 entries): 0 wrong decisions, false dispatch 0.0%.

**Declined as asked, with the reason given; not built around.**

- **"It should test and remember every setting and option in every app, correcting itself
  when wrong."** As stated, this is vesper experimentally clicking through an application's
  UI unsupervised to discover what each control does, which is irreversible-by-construction
  (invariant 6 has no exception for "it was just exploring") and sits past the automation
  ladder's tier 3 boundary into tier 4 (vision/coordinate-driven, Category E, banned outright).
  The sanctioned alternative — vesper learns a setting's effect only from interactions the
  person actually confirmed, never from its own unsupervised trial — was named to the owner
  and not built, since nothing currently calls for it; it is a candidate for a future written
  decision (`documents/capability-expansion.md`'s pattern) if the owner wants to pursue it.
- **"Vesper should be able to download anything and everything, whichever I ask."** `hf.download`
  and `gh.clone` stay safetensors-only, no code, every file hash-checked (section 4.6, 4.7):
  the Phase 7 sandbox that would make running untrusted code safe to even consider does not
  exist yet, so loosening this now has no safety net under it at all. Declined, not narrowed;
  the rule is unchanged.
- **"Remember past conversations... just like ChatGPT stores each conversation... until I
  delete them."** Not built. This is a real, separate feature — retrieval over past exchanges,
  injected into a live conversation's context, with its own retention and deletion UX — not a
  property the trace store already has by storing every request (it does: `vesper trace`,
  `:why`, `TraceStore.session_requests` already give a *technical* record of everything, but
  nothing surfaces it conversationally the way the owner asked). Building a thin version here
  risked exactly the kind of half-measured feature invariant 8 exists to prevent. **This is not
  the same thing as Phase 5's facts-and-preferences memory** (plan section 36, rev 5): that one
  is additive-only, written only on an explicit "remember that…", and never recalls a past
  conversation's content. The owner's ask is closer to Phase 5's corpus-and-retrieval machinery
  turned on the trace store itself, or a dedicated deliverable — undecided, and flagged here so
  it is not lost or conflated with the narrower memory item when Phase 5 is read.

**Numbers.** Full suite after the `app.open`/`app.forget`/`app.allow` commit: **2,706 passed, 4
skipped, 1 deselected** (the pre-existing, battery-only sensitivity-gate timing test). `vesper
capabilities check`: 44 specs valid.

## 5. Mistakes made in Phase 4, and the guard each now has

| # | Mistake | Guard |
|---|---|---|
| 1 | A README edit went through a Python string in a heredoc: `\vesper.exe` became a vertical-tab character in six lines, the exact failure the memory notes and the Phase 3 record warn about | Found by a control-character scan of every changed file straight after; repaired with `chr()` so no backslash went through a string. **Anything with a backslash is written with the Edit or Write tool**; the scan runs before every commit |
| 3 | An edit script's anchor (`for name, prop in spec.input_schema...`) matched as a substring of a more-indented line, so the replacement landed with broken indentation; the uniqueness assertion passed because the shorter string occurred once | Caught by reading the result straight after (the file would not have compiled); rewritten with the Edit tool. Anchors now start at a line's first character or include the previous line |
| 9 | A clone test replaced `subprocess.Popen` module-wide, so the kill's own `taskkill` became the 30-second stand-in and the stop "took" 31 s | Found because the test measured the time instead of only the outcome; the stand-in now replaces only git's start. The stop itself kills a tree in 0.14 s (measured directly) |
| 8 | A live `vesper models install` on the scratch home wrote into the **real** `tools/models/`: the scratch home's `tools/` is a junction to the repo's | Found at once in the command's own output; the 0.5 MB test model (my artifact, minutes old) was checked and sent to the Recycle Bin. Rule (CLAUDE.md): never run anything that writes into `tools/` on a scratch home |
| 7 | My own spec's anti-example was the golden entry's exact words (written before the entry, but identical), which would have let the entry pass by copying | Found reading the match scores; replaced by a general phrasing; the capability-authoring skill now says never copy a golden entry into a rule or example |
| 6 | Backslashes through heredoc edit scripts twice more (YAML regexes in the starter specs, which happened to come out right, and a `\n` anchor, which the assertion refused), and once more in 6a: a Windows-style `<folder>\name` in a handover paragraph became a line break, caught only by reading the result | The rule, now without exception, and for documents too: **any edit whose old or new text contains a backslash uses the Edit or Write tool**; control-character scans still run before each commit |
| 10 | Backslashes through Python edit scripts three more times in deliverable 7: git's blob header `"\0"` became a real NUL byte in `core/speech.py`, the wake-word regex's `\b` became a backspace, and `.venv\Scripts\vesper.exe` in this file's command block became four vertical tabs (mistake 1 exactly) | All found by the control-character scan straight after; both lines rewritten with **no backslash at all** (`bytes(1)` for the zero byte, `[^a-z]` classes and a lookahead in the regex). The rule stands without exception; where a backslash is avoidable, it is avoided |
| 12 | In deliverable 8, once more: an edit script carried `"\n"` inside two strings of `cli/overlay.py`, and each became a real line break (the file would not compile) | Caught by reading the result before running anything; both lines rewritten with the Edit tool. The memory note now says: search the script for a backslash before running it |
| 11 | The first read-back design trusted the transcription's confidence to catch a mis-hearing | The full voice bench showed it cannot (changed routes scored as high as correct ones); every spoken dispatch now asks with the heard words read back (section 4.8). Measured before shipping, not after |
| 5 | A job-store method named `list` shadowed the builtin inside the class body, so `list[str]` annotations below it failed at import | Caught by the first import (every test errored at collection); renamed `recent` |
| 4 | Regex backslashes in a heredoc edit script again (the noun-phrase pattern) | The script's own assertion refused it before anything was written; regex lines are edited with the Edit tool only |
| 13 | Section 4.13's first specs were checked against the golden set only; the history then showed one past question dispatching to `ui.click` and three clarifications offering it, none with a pressing verb. Also, a module docstring still described a design that was not built (spoken clicks without a yes) | Measured on the history (counts only) before the commit, fixed with `intent.needs` and tighter triggers, re-measured (none). Every new capability is now measured against the history's distinct questions, not only the golden set; docstrings are read back against the code before committing |
| 14 | Section 4.13 was declared done on tests with fake devices alone; the owner's first real session found it unusable (section 4.14). Also: in 4.14 a live Excel check reported "typed" for text that never reached a cell, caught only because the cell was read back, and a COM `Quit` left a windowless Excel running | Every app-facing capability is now checked live against the real application, and its result read back from the application itself (COM, UI Automation), never from vesper's own report; an instance started for a test is stopped and confirmed gone. "Done" is said only after a person-shaped test |
| 2 | Migration 9 built its append-only trigger from `TRACE_COLUMNS`, which silently grows: adding migration 10's column would have made migration 9 reference a column that did not exist yet on an older store | Caught while writing migration 10; migration 9 is pinned to its own column set (its SQL is unchanged), and every later migration names its own |
| 15 | `apps.installed_applications`'s first docstring claimed the live registry-and-Start-Menu scan ran "under 150 ms," a number carried over from a different call's cost, never actually timed for this one | Timed directly before shipping it (15.7 ms for App Paths, 1,191.5 ms for the Start Menu's 130 shortcuts): the claim was wrong by close to an order of magnitude. Fixed with a 5-minute disk cache (section 4.17) rather than just correcting the comment, since the real number showed a genuine latency problem, not only a documentation one. Invariant 8, applied to a throwaway-looking docstring line, not only to a shipped feature |
| 16 | Section 4.17 and everything it describes (CLAUDE.md, the three new/changed specs, `interpreter.py`, `orchestrator.py`, the golden set) were dated **2026-10-05** throughout, carried forward from an earlier, uncorrected date in this same session; the actual date, confirmed against the system clock and git's own commit timestamps, was 2026-10-03 | Caught by checking `date` directly while reviewing this file for the Phase 5 handoff, not before. Every occurrence found by `grep -rl` and corrected in one pass, re-verified (`vesper capabilities check`, the directly affected tests) after. A date is a fact like any other measurement; it should have been checked against the clock the first time it was typed, not assumed from context. **That pass was incomplete**: the first Phase 5 session found the section 4.16 work (and Revision 5's header) still labelled **2026-10-04**, also a day after git's own timestamps for it (16:32-17:06 on 2026-10-03), in 25 places; corrected in one commit on `phase-5`, keeping the two real week windows that end on 2026-10-04. The search that finds the next one is every date later than `date` prints, not one wrong value |

## 6. Built, but waiting for data

| Thing | Waiting for |
|---|---|
| `decision_detail` on real rows | The owner's next requests on this branch (migration 10 applies on first use) |

## 7. Deliberately not built in Phase 4 (so far)

| Thing | Why |
|---|---|
| `vesper replay --policy <name>` | There is one policy, the code; a named-policy registry is machinery without a second policy to compare |
| A dashboard | Banned before the queries stabilise (guardrails section 2); the CLI reads the columns |
| True barge-in (the wake word during vesper's own speech, section 4.16) | Needs a live mic/speaker measurement of the false-wake rate first; cannot be measured from here |

## 8. Commands added in Phase 4

```powershell
.venv\Scripts\vesper.exe trace                          # the last 20 requests
.venv\Scripts\vesper.exe trace 8f3a2b                   # one decision explained from its columns
.venv\Scripts\vesper.exe trace 8f3a2b --no-text         # the same without your words or paths
.venv\Scripts\vesper.exe trace --failures --last 7d     # what failed, and the checks that said so
.venv\Scripts\vesper.exe trace --capability doc.convert --stats
.venv\Scripts\vesper.exe trace --stats --last 30d       # every capability
.venv\Scripts\vesper.exe replay --last 30d              # what today's code would decide differently
```

```powershell
.venv\Scripts\vesper.exe briefing                       # since the last briefing, or 24 hours the first time
.venv\Scripts\vesper.exe briefing --since 2026-10-01     # a point in time instead
.venv\Scripts\vesper.exe briefing --json
```

At the prompt: `:why` (the last request) or `:why 8f3a2b`; `:briefing`.

```powershell
.venv\Scripts\vesper.exe voice setup    # the pinned speech-to-text model, once (145 MB)
.venv\Scripts\vesper.exe voice check    # every pinned file, and a microphone
.venv\Scripts\vesper.exe voice          # conversation: "hey vesper" once, then keep talking
.venv\Scripts\vesper.exe voice tune     # measure your wake word and room, save the threshold
.venv\Scripts\vesper.exe voice --single # the first design: the wake word before every request
.venv\Scripts\vesper.exe voice bench    # spoken golden requests, synthetic SAPI speech
```

In a conversation: "wait", "continue", "cancel", "what are you doing", "go to sleep" (add "all"
to mean every task).

```powershell
.venv\Scripts\vesper.exe models                       # the ladder, and what the local model would load now
.venv\Scripts\vesper.exe ask --provider local "..."   # the local model alone (it loads, then unloads when idle)
.venv\Scripts\vesper.exe compare --with gemini --with local "..."   # judge it against Gemini, blind
.venv\Scripts\vesper.exe eval --live-understanding    # the interpreter on the golden set, live
```

## 9a. What only the owner can do next

1. The Phase 2 daily-use window (2026-09-28 to 2026-10-11, judged 2026-10-12): `vesper usage
   --since 2026-09-28 --by-capability`. Unchanged by Phase 4 so far.
2. The Phase 3 items still open (Phase 3 handover section 9a): 20 `vesper compare` picks, the
   triage labelling session.
3. ~~The Phase 4 exit on your machine~~: done, 2026-10-03 — `downloads.new_pdf` promoted all the
   way to AUTO on your own record (section 4b). It runs while vesper runs (`vesper tray`, the
   prompt, or `vesper triggers run`); `vesper triggers demote downloads.new_pdf` steps it back.
4. ~~Hugging Face large files~~, ~~voice~~ and ~~the publishing platform~~: answered 2026-09-27
   (section 3).
5. Before publishing goes live (deliverable 9): create a Bluesky **app password** (Settings,
   Privacy and security, App passwords) and store it with `vesper secrets set bluesky_app_password`
   (and your handle with `vesper secrets set bluesky_handle`); vesper never asks for it in chat.
6. **Try voice in your own voice** (the bench is synthetic speech): `vesper voice check`, then
   `vesper voice`, say "vesper" and a request you would type. Every request that would run
   something asks first, reading back what it heard; say "no" if it misheard. Note how often it
   hears you right and how often "vesper" wakes it by mistake; those are the numbers the bench
   cannot give (section 4.8). The models are already in place; nothing listens until you run it.
7. **The tray and the hotkey** (section 4.9): `vesper tray` works as it is (no hook: the icon and
   the window only). The hotkey Ctrl+Alt+Space is a global OS hook, so it is yours to switch on:
   `vesper triggers enable hotkey.clipboard_prompt`, then start `vesper tray`; it is registered
   only while the tray runs. To start the tray at sign-in, `vesper tray --startup-command` prints
   the shortcut to make; vesper never adds it.
8. **Conversation mode and apps** (sections 4.13, 4.14): `vesper voice`. Say "hey vesper" (the
   reliable one) or "vesper, open excel" in one breath; then, with Excel on its start screen,
   "select a blank workbook", "type hello", "press enter"; ask "can you see the screen", "find a
   research paper about attention is all you need". Each action is read back with "Go ahead?":
   say yes. Note what it hears wrong and what it misunderstands: `vesper trace` lists the last
   20 requests and `vesper trace ID` explains one. Those are the live numbers these sections
   lack.
9. **The local model** (section 4.15): nothing to switch on; it loads by itself when Gemini and
   Groq cannot answer, or when a request is personal. To judge its answers against Gemini's on
   your own questions, `vesper compare --with gemini --with local "..."` (blind, like before).
   To free its memory at once, the tray's "Unload the local model", or quit vesper.
10. **Read and merge the pull request** (`phase-4` into `main`), raised 2026-10-03.
11. **True barge-in, if you want it** (section 4.16): try `vesper voice` and say "vesper" or
    "wait" while it is mid-sentence. Today it finishes the sentence (muted the whole time);
    tell this session (or the next) how often that is the wrong call, so building continuous
    wake-word listening during playback is a measured decision, not a guess at your false-wake
    rate.

## 10. What the next session builds

**Every Phase 4 deliverable is built** (section 1), and the exit itself is met (section 4b;
section 9a item 3). What remains is the owner's (section 9a): trying voice in their own voice,
switching on the hotkey, and adding a Bluesky app password (the first real post will be the live
measurement of `social.post_bluesky`). The Phase 2 daily-use window and the Phase 3 items
(20 `vesper compare` picks, the triage labelling session) are still open too.

**The pull request needs refreshing before it is merged.** It was raised 2026-10-03, earlier the
same day as the commits in section 4.17 (the schemeless-address fix, the truthful "what can you
do" answer, the exit being met, and the broadened `app.open` with `app.forget`/`app.allow`) —
the PR tracks the branch, so it already carries them, but the owner should re-read the diff
rather than assume it is what they reviewed when they opened it.

The next session should: (1) re-verify the baseline (`pytest`, `ruff`, `vesper capabilities check`,
`vesper triggers check`, `vesper eval` — golden set is now v20, 186 entries); (2) with the owner,
merge `phase-4` into `main` through the (refreshed) pull request once they have read this file
(never commit to `main` directly; the owner merges); (3) read the plan's Phase 5 (corpus and
retrieval) and its skill (`retrieval-corpus`) before writing any Phase 5 code, starting a new
running handover `documents/phase-5-state-of-the-build.md`. Nothing from Phase 5 is built early.
**Read section 4.17 before starting Phase 5's memory deliverable** — the owner asked for
ChatGPT-style conversation recall, which is a different, larger thing than the facts-and-
preferences memory the plan places in Phase 5, and the gap between the two was never closed.

## 9. Starting a new session from this file

> You are continuing **vesper** Phase 4 on branch `phase-4` (Windows 11, Python 3.12, `.venv`).
> Read, in order: `documents/phase-4-state-of-the-build.md` (this file: what is done, the
> decisions, what is next), `CLAUDE.md`, the `vesper-guardrails` skill, then the skill the
> routing table in `.claude/skills/README.md` names for the next step. Verify the baseline
> yourself (`pytest`, `ruff check .`, `vesper capabilities check`, `vesper triggers check`,
> `vesper eval` — golden set v20, 186 entries) before changing anything. All ten Phase 4
> deliverables are built (section 1), the exit is met, and section 4.17 records a fifth
> owner request handled in part (three items built, three declined or deferred with reasons —
> **read it before touching conversation memory or anything settings/download-related in
> Phase 5**, since it already weighed those and the gap it names is still open). Section 10
> says what comes next (the merge to `main` by a refreshed pull request with the owner, then
> Phase 5's reading, nothing built early). Section 9a is what only the owner can do: do not wait
> on it, but ask before enabling any trigger or hotkey, registering any OS hook or startup entry,
> posting anything, or downloading any model. Commit as `eswaroy <rangaeswar890@gmail.com>` with explicit paths only,
> never stage `capabilities_improvements.txt`, `cap's and their (commands)`, `run.txt` or
> `wakeupword/`, no `Co-Authored-By` trailer, and push `phase-4` after each deliverable.
