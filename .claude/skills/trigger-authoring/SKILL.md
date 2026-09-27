---
name: trigger-authoring
description: Author and review vesper TriggerSpec YAML and the trigger bus — file watchers, schedules, hotkeys, webhooks. Covers the six mandatory safety properties (loop guard, rate limits, global kill switch, NOTIFY_ONLY default, no IRREVERSIBLE in AUTO, identical tracing), debounce and file-lock handling, and autonomy promotion criteria. Load before writing anything under triggers/, adding a watched folder or scheduled job, changing a trigger autonomy level, or debugging a trigger that fired repeatedly or unexpectedly.
---

# Ambient triggers

The system must act on events, not only on typed requests. This is what separates a system you live with from a tool you open.

It is also the subsystem most capable of doing damage unattended. **Ambient automation that misbehaves does so repeatedly, and while you are asleep.**

Load `vesper-guardrails` first. Anything a trigger fires that mutates state also needs `action-safety`.

---

## 1. TriggerSpec

```yaml
# triggers/specs/downloads_pdf.yaml
id: downloads.new_pdf
source: FILE_WATCH               # FILE_WATCH | SCHEDULE | HOTKEY | WEBHOOK | MANUAL
enabled: true

config:
  path: C:/Users/<you>/Downloads
  patterns: ['*.pdf']
  events: [created]
  debounce_ms: 3000              # wait for the write to finish
  ignore_if_locked: true

conditions:                      # RULES ONLY — no models on the trigger path
  - file_size_mb: {lt: 100}
  - filename_not_matches: '^~\$'

action:
  capability: pdf.index_and_rename
  params:
    source_path: '{event.path}'

autonomy: AUTO                   # NOTIFY_ONLY | CONFIRM | AUTO
rate_limit:
  max_per_hour: 20
  max_per_day: 100
loop_guard:
  max_depth: 2                   # trigger-caused work may not re-trigger indefinitely
  ignore_self_writes: true
on_failure: NOTIFY               # NOTIFY | SILENT | DISABLE_TRIGGER
```

---

## 2. The six mandatory safety properties

Every trigger has all six. A spec missing any of them does not load.

1. **Loop guard.** A trigger-initiated action writes a depth marker into the trace. Work produced by a trigger cannot re-trigger beyond `max_depth`. Also ignore writes made by the system's own process ID. *Without this, "rename the PDF" fires "new PDF detected" fires "rename the PDF" forever, at disk speed.*
2. **Rate limits per trigger**, enforced **before** the action fires, not after.
3. **Global kill switch.** `vesper triggers pause` stops everything. A tray icon shows active/paused state. This must work even if the bus is wedged.
4. **Autonomy defaults to `NOTIFY_ONLY`** for every new trigger. Promote to AUTO only after watching it behave.
5. **No trigger may fire an `IRREVERSIBLE` capability in AUTO mode.** Enforced by the registry at load time, not by convention.
6. **Every triggered run is traced identically to a typed request**, with `entry_point: trigger:<id>` and the trigger id.

---

## 3. Sources

| Source | Library | Use |
|---|---|---|
| File watch | `watchdog` | New downloads, screenshot folder, project dirs, inbox folders |
| Schedule | Windows Task Scheduler via `schtasks`, or in-process APScheduler | Nightly reindex, weekly health checks, daily digest, retention purge |
| Hotkey | Windows `RegisterHotKey` by ctypes (**never** a keyboard hook: `keyboard`/AutoHotkey see every keystroke) | "Run capability on clipboard", "explain selection" |
| Webhook | Local FastAPI on **127.0.0.1** | Editor plugins, phone over Tailscale |
| Manual | CLI | Everything else |

The webhook server binds `127.0.0.1` only. Remote access goes through Tailscale, never by binding `0.0.0.0`.

---

## 4. File-watch specifics — where the bugs actually are

- **Debounce is not optional.** A file "created" event fires when the first byte lands. A 200MB download processed at byte 1 yields a corrupt read. `debounce_ms: 3000` plus `ignore_if_locked` handles the common case.
- **Check the file is closed**, not merely unchanged. On Windows, try an exclusive open and treat a lock error as "still writing".
- **Ignore temp and partial files**: `*.crdownload`, `*.part`, `*.tmp`, `~$*` (Office lock files). The `^~\$` condition exists for exactly this.
- `watchdog` on Windows emits **duplicate events** for a single logical change. Deduplicate on (path, event, coarse timestamp).
- A folder watch on a Drive- or OneDrive-synced directory sees sync churn as user activity. Prefer local paths, or add conditions that exclude the sync pattern.
- Recursive watches on large trees are expensive. Watch the narrowest directory that works.

## 5. Schedule specifics

- Prefer `schtasks` for anything that must survive a reboot or run when vesper is not up.
- Every scheduled job is **idempotent** — it will be run twice eventually (missed-run catch-up, manual retry, DST).
- Long jobs go through the job queue, not inline in the scheduler thread. See the async queue in the plan, section 24.
- Schedule overnight work with the laptop's sleep behaviour in mind; a missed nightly reindex must catch up on the next run, not skip silently.

---

## 6. Autonomy promotion

```
NOTIFY_ONLY  -> observe -> CONFIRM -> observe -> AUTO
```

Promote only when, over a real observation window:

- The trigger fired **only** when you would have wanted it to (trigger precision, a tracked metric)
- Zero undos on the work it produced
- Zero rejections at the confirmation gate
- The capability it fires is not `IRREVERSIBLE` (which can never reach AUTO)

Demote on any undo or rejection. This mirrors the autonomy dial in `action-safety`, and the `IRREVERSIBLE` exemption is identical and equally permanent.

---

## 7. Conditions are rules, never models

The trigger path has no model on it. `conditions` are a small fixed vocabulary — size, extension, name regex, age, path prefix, free disk. If a decision genuinely needs judgment, the trigger fires a capability at `NOTIFY_ONLY` and the judgment happens inside the normal traced lifecycle, where it is budgeted, gated and logged.

---

## 8. Starter triggers — all begin at NOTIFY_ONLY

| Trigger | Action |
|---|---|
| New PDF in Downloads | Extract text, index into corpus, rename by title |
| New file in `~/Screenshots` | OCR, index, rename by content |
| Daily 07:00 | Corpus incremental reindex |
| Weekly Sunday 02:00 | Capability smoke tests + health report |
| Daily 23:00 | Retention purge, budget rollup |
| Hotkey `Ctrl+Alt+Space` | Capability prompt on clipboard contents |
| Project folder change | Regenerate project docs if stale (stays NOTIFY_ONLY) |

---

## 9. Trigger run records

```sql
CREATE TABLE trigger_runs (
  id TEXT PRIMARY KEY, trigger_id TEXT, ts REAL, event_json TEXT,
  trace_id TEXT, outcome TEXT, depth INTEGER
);
```

`depth` is the loop-guard counter. Every run links to its `trace_id` so `vesper trace --explain` works identically for ambient and typed requests.

**Trigger precision** — fired usefully vs fired noisily — is a tracked metric in `evaluation`. A trigger below acceptable precision gets demoted or disabled, not tuned indefinitely.

---

## 10. Guardrails

- All six mandatory safety properties present, or the spec does not load
- New triggers start at `NOTIFY_ONLY`, always
- `IRREVERSIBLE` capabilities can never be fired by a trigger in AUTO
- Rate limits enforced before firing
- Loop guard with `max_depth` and self-write filtering
- `vesper triggers pause` works even when the bus is wedged
- Debounce and lock-check every file watch
- No model on the trigger condition path
- Every triggered run traced identically to a typed request
- Scheduled jobs idempotent
- Webhooks bound to 127.0.0.1 only

**When adding a trigger, state explicitly what the worst case looks like if it fires 1000 times in an hour.** If that answer is not acceptable, the rate limit or the autonomy level is wrong.

---

## 11. As built (Phase 4, deliverable 4)

| Piece | Where | Notes |
|---|---|---|
| Spec | `triggers/spec.py`, `triggers/specs/*.yaml` | `status: planned` + `planned_reason` for a trigger whose action is not built; `action.request` is the words as typed (the trace's text, and what the side-effect rules read); templates may use only `{event.path}`, `{event.name}`, `{event.folder}`, `{event.time}`. `vesper triggers check` validates against the registry |
| Bus | `triggers/bus.py` | kill switch → enabled → conditions → loop guard → rate limit → autonomy; every event a `trigger_runs` row; a raising `fire` is recorded `failed`, never crashes the bus |
| Store | `triggers/store.py` | runs (outcome, depth, trace id), per-machine state (enabled, autonomy, folder, last fired); kill switch = the file `data/triggers/PAUSED` |
| File watch | `triggers/watchers.py` | **polling** `os.scandir`, 2 s (no `watchdog`: no duplicate events, nothing missed across sleep, no dependency); baseline at start; size+mtime stable for `debounce_ms`; `r+b` open as the lock check; vesper's own folders and drive roots refused; `journal_writer` finds vesper's own writes in the undo journal |
| Schedule | `triggers/scheduler.py` | `daily HH:MM`, `weekly sun HH:MM`, `every 30m`; new schedules start counting, a missed run is caught up once; `schtasks_command` is shown by `vesper triggers schedule-command`, never registered |
| Webhook | `triggers/webhook.py` | stdlib, 127.0.0.1 only (no host setting exists), vault token `webhook_token`, 16 KB JSON body, only `path` reaches the event; started by `vesper triggers run` only |
| Firing | `cli/triggers.make_fire` | `run_request(..., preset=Preset(...), entry_point="trigger:<id>")`: dry run for NOTIFY_ONLY and CONFIRM, pre-approved for AUTO; maintenance reports write their own `trigger:<id>` row |
| Hotkey | `triggers/hotkeys.py`, `cli/tray.py` | `RegisterHotKey` for exactly the enabled combination (a modifier other than shift required; `MOD_NOREPEAT`); registered **only by `vesper tray`**, only for an enabled HOTKEY trigger, released when the tray stops; a combination another program holds is reported, never worked around. The backend is injected: tests never register a real hotkey |
| UI action | `action: {ui: prompt_overlay}` (`UI_ACTIONS`) | the third action kind beside `capability` and `maintenance`: opens a window for the person who pressed the key and runs nothing itself (what they ask passes the gate with them there). Outcome `opened`, no notification, no trace row of its own (the requests made in it have theirs); rate limit and kill switch still apply; `promote` says there is nothing to promote |

Run where: the prompt starts enabled triggers; `vesper triggers run` runs them (and webhooks) in the foreground; `vesper tray` (deliverable 8) is their permanent home and the only place hotkeys are registered. Every starter ships `enabled: false`: enabling one is the owner's decision (`vesper triggers enable ID [--path]`).
