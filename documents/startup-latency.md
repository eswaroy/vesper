# Start-up latency — 2026-09-25

*Why this exists: the stop rule (guardrails, Phase 2 step 8) says feature work stops when use
falls and latency and reliability must be fixed. The owner's first week on the new machine showed
p50 3.4 s and p95 41 s per request. This records what was measured, what was fixed, and what
was not.*

## What was measured, and what was wrong with the measurements

The first numbers were taken on **battery power with the CPU at about a third of its clock**
(1,006 of 2,918 MHz), which inflated everything; the laptop was later on AC power and the
numbers roughly halved. Three of my own benchmarks were also wrong and were discarded rather than
recorded: one compared against an old checkout that had no embedding model (so it failed fast and
looked fast), one built the registry without the intent-vector cache the real path uses (adding
~0.9 s to both sides), and one measured a process that had errored. **Each run in the final
script must exit successfully, or its time is not recorded.** Numbers below are medians of 7
runs, old and new code side by side on the same machine, same model and data (`VESPER_HOME`).

## The finding

Every `vesper` command builds the whole argument parser first, and building it imported every
command's module. `vesper.cli.eval` (the golden-set scorer: registry, sensitivity and side-effect
scorers, the trace store) and `vesper.cli.capabilities` imported the registry, numpy and the SQLite
extensions at the top of the file, so **`vesper --version` paid about 0.55 s for the golden-set
machinery** and about 1 s in all before it printed a version. (`importtime`: `vesper.cli.main`
896 ms cumulative, `vesper.cli.eval` 553 ms, `vesper.eval.side_effects` 382 ms, `sqlite_vec`
230 ms, numpy 226 ms.)

## The fix

Those imports moved inside the commands that use them, and `--golden` now defaults to `None` and
is resolved when `eval` runs. Building the parser imports none of numpy, onnxruntime, sqlite_vec,
sqlcipher3, pymupdf, trafilatura, openpyxl, python-docx, the registry, the golden-set code, the
side-effect rules or the trace store. `tests/test_cli_startup.py` guards that in a fresh process;
it fails on the old code (six of those modules were loaded).

| Command | Before | After |
|---|---|---|
| `vesper --version` | 363 ms (661 ms on a busier run) | **106 ms** (181 ms) |
| `vesper capabilities list` | 401 ms (626 ms) | **237 ms** (262 ms) |
| A typed request, cold (parser, registry, embedding model, resolve) | 1,427 ms | 1,442 ms, **unchanged** |

The last row is honest: a typed request needs the registry and the embedding model whichever way
the imports are ordered, so this change does not help it. Every command that does not resolve a
request (`undo`, `usage`, `store`, `secrets`, `capabilities`, `--version`, `--help`) does.

## Where a typed request's time goes (a quiet machine on AC power, in process)

| Step | Time |
|---|---|
| Build the parser | ~50 ms |
| Load the embedding model (numpy, onnxruntime, tokenizer, the 133 MB ONNX session) | **~390-400 ms** |
| Import and load the registry (parse 18 specs, import every handler, read the vector cache) | ~120-160 ms |
| Embed the request | ~4 ms |
| Resolve (first call) | ~45 ms |
| **Total to a decision** | **~0.65-0.73 s** |

## What was not done, and why

- **A pre-optimised ONNX model file** would cut some of the ~390 ms session load, but it can change
  the vectors in the last decimal places, and the resolver's thresholds (floor 0.76, direct 0.80,
  gap 0.05) were *measured* on the current vectors. It needs its own golden-set measurement first
  (invariant 8), so it was left.
- **A warm background process** that keeps the model and registry loaded would remove the ~0.5 s
  entirely, but it is a service with a lifecycle, and belongs with Phase 4's trigger bus and job
  queue rather than being bolted on now. **Update 2026-09-25:** the cheap version of the same idea
  is built without a service: plain `vesper` opens a prompt (`vesper shell`) that loads the
  embedding model and the registry once and answers every later request warm, for as long as the
  terminal is open. The permanent version (a tray process that is also listening for the wake word)
  is still Phase 4.
- **Battery power.** A laptop on battery clocked down to a third of its speed made every request
  about twice as slow as the code is. That is a setting, not code: plug in, and check the Windows
  power mode.
