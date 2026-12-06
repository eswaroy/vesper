# One vesper process (E1): a design note for the owner's approval

*Top-tier plan item E1, decision Q5: "Yes, after a design note the owner approves (extending
`vesper core`)". Written 2026-12-06. **Nothing in this note is built.** It says what E1 would
change, how each stage is checked, and the decisions that are yours. Read it, then answer the five
questions at the end.*

## 1. What the plan asked for, and what is already true

The plan (written 2026-11-27) gave E1 four aims. Two of them have since been met by other work.

| The plan's aim | Today |
|---|---|
| Triggers fire whichever front door is open | **Already true.** Since 2026-11-14 the first vesper to start holds the triggers (`triggers/owner.py`), the page included. Since 2026-11-22 `vesper core` holds them when it runs. |
| Nothing can fire twice | **Already true.** One trigger holder per machine, one core, and the alarms claim each notice once (a conditional update or an exclusive file). |
| One long-running service owns the session | **Not yet.** The core opens a session for the alarms, but every front door opens one of its own (below). |
| A typed request starts in tens of milliseconds | **Not yet.** A one-shot command loads the embedding model and the registry every time: 3.8 s, measured below. |

So what E1 still has to do is narrower than the plan says:

1. **One warm copy** of what a request needs (the embedding model, the registry and its vectors,
   the stores), shared by every way in.
2. **Thin front doors** that hand their requests to it.

### Who opens a session today

| Front door | Sessions it opens | Each loads the embedding model and registry |
|---|---|---|
| `vesper core` | 1 | yes |
| `vesper ui` (the page, its voice, the pill) | 1 | yes |
| `vesper tray` (icon, hotkey window) | 1 | yes |
| `vesper voice` (a conversation) | 1 per worker, 2 workers | yes, twice in one process |
| `vesper mcp serve` (your other agents) | 1 | yes |
| the prompt (`vesper`) | 1, for as long as it is open | yes |
| a one-shot `vesper "..."` | 1, every time | yes, every time |

## 2. Measured today

*AC power, on a scratch home with the real models (so no request of yours is read or written),
after the test suite had finished. Each number is the median and p95 of the runs stated.*

| What | p50 | p95 |
|---|---|---|
| Python starting, nothing imported (15 runs) | 44 ms | 48 ms |
| Python plus what a thin client imports (the core's connection code) | 117 ms | 122 ms |
| `vesper --version` | 291 ms | 343 ms |
| **A typed request, a whole process** (`vesper --dry-run "what is my battery percentage"`) | **3,814 ms** | 3,896 ms |
| **The same request in a process that has everything loaded** (30 runs) | **15.6 ms** | 20.9 ms |

- **Loading is 99.6% of a typed request.** Opening a session took 2.86 s. A second session in the
  same process took 1.92 s, because the embedding model and the registry load again.
- **Memory:** a process holding one session used 236 MB (20 MB before it). With two sessions it
  used 409 MB, so each session costs about 174 MB.
- **Where opening a session goes** (one run each, no profiler):

  | Part | Time |
  |---|---|
  | Reading the 257 capability specs | 1,169 ms |
  | &nbsp;&nbsp;of which pure-Python YAML parsing | 963 ms |
  | The check that no two triggers collide | 366-601 ms |
  | Importing every handler | 426 ms |
  | The embedding model | 393 ms |
  | The rest (intent vectors, health marks, the stores) | about 500 ms |

  The September record measured 0.65-0.73 s to a decision with 18 specs (`startup-latency.md`).
  With 257 specs, the registry is now most of the cost.

On your machine now, two vesper processes each hold a session: the core (247 MB) and the MCP
server your other agent started (187 MB). Opening the page would make three. Free memory was
1.9 GB of 16 GB while the test suite ran and 2.2 GB after it, and free memory is what stopped C3's
live check today. Every front door that loads its own copy of the models costs memory, and on this
laptop that matters as much as start-up time.

## 3. The design

### 3.1 Warm parts, and lanes

A **session** today is one object. E1 splits it in two:

- **The warm part, loaded once per process:** the embedding model, the registry with its intent
  vectors and health marks, the vault's redactor and the egress gate, the trace writer, the answer
  cache's index, the model client, the shadow runner and the job store.
- **A lane:** one thread that owns everything SQLite opens per thread: the trace store's read
  connection, the undo journal, and the corpus, library, facts and past-conversations
  connections. SQLite connections never cross threads (the rule since Phase 0), so a lane is
  where a request runs.

Opening a lane opens only its own connections, which costs milliseconds; it never loads a model.
`open_session` keeps its signature, so every front door, test and `run_request` call is
unchanged. It gains one optional argument, the warm part to reuse.

**This stage is useful on its own, before any process boundary changes.** `vesper voice`'s two
workers would share one embedding model instead of loading it twice. The core, the page and the
tray would each load one copy, as now. No transport is added.

**What has to be made safe for several lanes at once** (each is checked by a test that runs it
from several threads):

- `Registry.refresh_health()`, which `run_request` calls first: it swaps the health marks, so it
  needs a lock;
- the embedding model's tokenizer and session (ONNX Runtime's run is thread-safe; the tokenizer
  wrapper is checked);
- the answer cache's in-memory index (it grows when an answer is stored);
- every module-level switch a front door sets: `cli/request.UNDERSTAND`, `REFERENCES`,
  `gateway.IN_CORE` and any others. An audit lists them, and a test fails on a new one that is
  not in the list.

### 3.2 The terminal as a remote console

The terminal's code does not move or change. A forwarded `vesper "..."` runs the very same
`cmd_request`, with the same arguments, on a lane in the core. The only differences are where the
lane's printed lines go and where its questions are answered:

- **What the request prints** goes back to your terminal line by line. The page already routes
  printing per thread (`ThreadOutput`); a lane's output goes to its client.
- **Every question** (the gate's "Go ahead?", the top-three pick, "which folder?") is an
  `input()` call today. On a lane, `input()` and `sys.stdin.isatty()` read a per-thread stand-in
  for the terminal. It sends the prompt to your terminal, and your terminal reads your answer
  with its own `input()`.
- **The exit code** comes back at the end, so scripts that read it are unaffected.

What you see is therefore byte for byte what you see today. A test proves it: a parity check runs
every golden request as a dry run both ways and compares the printed text and the exit code. This
is the same rule the page has followed since 2026-10-04 ("PowerShell behaviour must not change").

**What is forwarded:** only a typed request (`vesper "..."`) and the prompt (`vesper` with no
words). Every subcommand (`vesper undo`, `vesper store ...`, `vesper google auth`, `vesper holdout
label`, `vesper quality label` and the rest) runs in its own process exactly as today. That keeps
"typed by you, at a terminal" commands checking a real terminal, never a declared one.

**The fast path:** `cli/main.py` checks for a running, current core before it builds the full
argument parser. Building the parser imports every command: `vesper --version` takes 291 ms,
against 117 ms for Python with a client's imports. The client imports almost nothing else.

**Honest target.** "Tens of milliseconds" holds for the work inside the core: 15.6 ms p50 for the
request above, warm. It does not hold for starting Python: Python with a client's imports already
takes 117 ms. **The target is under 250 ms p50 from pressing Enter to the first line**, against
3,814 ms today. About 140 ms is expected: 117 ms to start, a few ms for the local connection, then
the request's own work. A native client (a small compiled program) could reach tens of
milliseconds. That is a new binary to review and pin, and it is not proposed.

**Ctrl+C.** Today it interrupts whatever is running, and W03's recovery settles a change it
stopped halfway. Forwarded, Ctrl+C asks the core to stop the request: a question waiting for you
is answered No, and a chain stops after its current step ("Stopped as you asked", as on the
page). A second Ctrl+C leaves your terminal at once, and the request is told to stop as before.
Nothing is ever cut off in the middle of a change. That is safer than today, and it is a change
you will notice.

**Your folder and environment.** A file named without a folder is looked for in your terminal's
folder, so the client sends its folder with every request (the page already does, `cwd`). The core
itself works from a neutral folder of its own. A test then fails if any request reads the core's
folder in place of the one sent.

Two things read the caller's process and must not run in the core:

- `env.diagnose_error` diagnoses the environment it runs in (its Python, its PATH, `JAVA_HOME`).
  In the core, it would diagnose the core's environment, not your terminal's.
- Anything else the audit finds reading `os.environ` for the caller's own values.

These are listed as **caller-bound** capabilities. A request that resolves to one runs in your
terminal's own process, as today, and says nothing different.

### 3.3 The page, the tray and the MCP server

- **The page.** `vesper ui` today starts a process that serves the page. With a core running, the
  core serves the page itself: the same server, the same access rules (launch code, token header,
  `Host` and `Origin` checks, 127.0.0.1 only) and the same port, 47613. `vesper ui` becomes "make
  sure the core serves the page, then open the browser". The page's voice and the phone's way in
  come along unchanged, because they are part of the page's server.
- **The tray.** The icon, the hotkey and the prompt window need Tk and a Windows message loop on
  their own main thread. They stay a small process that sends requests to the core. The window
  answers the gate as it does today. The pill already listens to the page's event stream.
- **`vesper mcp serve`.** It speaks the MCP protocol on stdin/stdout to your other agent. It stays
  that small process, and each tool call runs on a core lane, saving its own copy of the models.

### 3.4 What stays its own process

- **`vesper voice`** (the laptop's microphone, the wake word, Whisper). It holds native audio and
  speech code, and a crash there should never take your alarms and triggers with it. After stage
  1 it loads one model copy instead of two. It still attaches to the core for notices, as today.
- **The local model.** It is `llama-server`, already its own process, shared through B3's lease.
- **Anything that draws a window with Tk.** Tk must own its process's main thread. The pill's
  arrangement there once crashed `vesper ui` at shutdown (0xC0000005, a blocked console read). It
  stays out of the core.

### 3.5 When the core is not there, stops, or runs old code

- **No core running:** a front door works exactly as today, cold, on its own session. A typed
  command never starts the core. Starting it is yours: `vesper core start`, or at sign-in
  (`vesper core startup on`, typed only).
- **The core stops mid-request:** your terminal says so ("vesper core stopped while working on
  this; `vesper recover check` shows what was left"), and W03's recovery settles it when a vesper
  next opens. Nothing is retried by itself. The core is not restarted by itself either, because a
  crash loop is worse than a cold start.
- **Old code:** a running core keeps the code it started with. After a `git pull` or a merged pull
  request, it would answer with old behaviour. It is already true today that a merge reaches
  `vesper ui` only after a restart. The core notes its source files' versions when it starts and
  checks them every few seconds. Once they change, it takes no new forwarded request. The front
  door then runs the request itself, cold, and says once "vesper core runs older code: `vesper core
  restart`". A new `vesper core restart` is added.

## 4. What does not change

- **The gate, every surface and every rule it enforces.** A forwarded request keeps its own entry
  point (`cli`, `shell`, `ui`, `hotkey`, `mcp`), so `confirm.SURFACES` decides as before.
- **What counts as a terminal.** A lane counts as a terminal only when your client's own stdin and
  stdout are a console, the same test as `isatty` today. With no console, nothing is asked and
  only what `--yes` covers runs.
- **Who can reach the core.** Only the core's 127.0.0.1 server, with this run's token, read from
  `data/core/core.json` in your own profile. A call carrying an `Origin` or `Sec-Fetch-Site` header
  (a web page) is refused, and so is a wrong `Host`.

  **What is new:** your request's words now cross that local connection. They never leave the
  machine, are never logged, and are written only to the encrypted trace store, as today.
- **The boundary is your Windows account, as now.** A program running as you can already run
  `vesper` in a console and type "y". With the core, a program that reads your token file can do
  the same through the core. Neither is a new power: both need your account.
- **Golden set and replay.** E1 changes no decision. Every stage runs `vesper eval` (the numbers
  must be identical) and `vesper replay --last 30d` (0 decisions may change).

## 5. Stages, each with its own gate

| Stage | What | The gate |
|---|---|---|
| 0 | **Before E1 and without it:** the capability specs read with libyaml's C parser. It ships in the same `yaml` package, already installed. Parsing drops from 963 to 129 ms, identical on all 257 files. That is about 0.8 s off every start of every vesper process, and it decides nothing differently, so it needs no answer from you: I build it as its own small pull request. **Built** (`tt-e1-load`): a whole process 4,318 -> 3,131 ms p50, reading the specs 1,274 -> 229 ms (AC, beside the test suite: upper bounds). | a test that both parsers read every spec identically; the duplicate-key refusal kept; golden identical; start-up measured before and after |
| 1 | Warm parts and lanes, used first inside `vesper voice`, then `vesper ui` | the thread-safety tests; golden and replay identical; the memory measured before and after |
| 2 | The terminal and the prompt as remote consoles of the core | the parity check (every golden request printed identically, same exit codes); latency p50 and p95; no terminal still asks nothing; killing the core mid-request on a scratch home leaves nothing done twice |
| 3 | The page served by the core; the tray and the MCP server as thin clients | the page's browser checks (headless Chrome, scratch home); the tray tried by you, live; the MCP server's tests |
| 4 | Removing the old in-process paths | **never in E1.** The old front doors stay as the fallback for when no core runs (the plan's risk table) |

Each stage is its own branch and pull request, and each leaves vesper fully working if the next
one never comes. The plan's estimate was 5-6 sessions, and I keep it: stage 1 takes 2, stage 2
takes 2, and stage 3 takes 2.

## 6. Decisions for you

| | Question | Recommended | Why |
|---|---|---|---|
| E1-a | How front doors talk to the core | **Extend the core's 127.0.0.1 server and token** | One server, already reviewed and tested; the page needs HTTP anyway. The other option is a keyed named pipe, as the browser bridge uses. It could be limited to your Windows account by its access list, but it adds a second protocol to keep safe. |
| E1-b | A typed command when no core runs | **Run as today, cold; never start the core by itself** | Starting a background process because you typed a command would be a surprise, and the core's start-up is your switch. |
| E1-c | Which front doors move | **Stages 1-3 as above; `vesper voice` stays its own process** | Native audio code should never take the alarms down with it. |
| E1-d | A core running old code | **It refuses forwarded requests; the front door runs them cold and says `vesper core restart`** | Old behaviour after a merge is a silent wrong answer. A cold request is only slower. |
| E1-e | Ctrl+C on a forwarded request | **Stop after the current step; a waiting question is a No** | Never cuts off a change halfway, unlike today. |

Answer "yes to all as recommended", or name the ones you want differently. Stage 1 starts only
after your answer.

## 7. Risks, and what limits them

| Risk | Limited by |
|---|---|
| One process holds everything, so one crash stops everything | Tk windows, native audio and the local model stay in their own processes. Front doors fall back to working cold. W03 settles anything left halfway. |
| A thread-safety bug that only shows under load | Every shared part gets a test from several threads. Lanes share no SQLite connection. Stage 1 runs inside `vesper voice` first, where two workers already run at once. |
| The terminal behaves differently through the core | The parity check on every golden request, kept as a test. |
| A long page request makes a typed command wait | Each front door has its own lane. A typed command never queues behind a question on the page. |
| Memory grows in one long-lived process | The core's memory is measured over a day of your use in stage 2, and a growing number is a stop. |

## 8. Not in E1

- Moving `vesper voice`'s microphone into the core.
- A native (compiled) terminal client.
- Starting the core by itself, or restarting it by itself.
- Any change to what is decided, asked or allowed.
