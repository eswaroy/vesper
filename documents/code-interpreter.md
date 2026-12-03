# The safe code interpreter (top-tier D2)

The plan's item D2 is the master plan's B2 ([best-assistant-master-plan.md](best-assistant-master-plan.md)):
"analyse this file", with the code a model writes run only in a sealed container. The owner approved
the download list on 2026-12-03 ([d2-download-batch.md](d2-download-batch.md)): fourteen pinned
wheels, and building the image from them offline.

```text
you:  "plot monthly totals from D:\data\sales.csv"
      data.inspect reads the file's shape by rule: names, kinds, counts; no model sees a value
      model.write_analysis writes Python from that shape and your words (prompt analysis-1)
      the gate asks, showing the file it may read, that nothing can leave, and the code in full
      code.run_analysis runs it in Docker: no network, the file read-only, one output folder,
          120 s, 1,536 MB, at most 256 processes, no capabilities, user nobody
      you see what it printed, the charts it saved, and "computed by code a model wrote"
```

## What was built

| Part | Where | What it does |
|---|---|---|
| The words | `core/analysiswords.py` | `analysis_asked`: a dataset file named and words asking for something computed (a chart, an average by month, a trend, a correlation, a top N). Words inside a path or a file name are the path's (`monthly-cost-reports\costs.csv` asks nothing). What W09's grammar computes exactly (one aggregation, a report's totals against a table) stays W09's: an exact answer beats code a model wrote (invariant 3). |
| The composite | `specs/composites/data_analyze.yaml` | `data.inspect` -> `model.write_analysis` -> `code.run_analysis`; NETWORK, CONFIRM, `max_sensitivity` HIGH (a private file's description stays on the local model); a trigger gated by `data_analysis_asked_in_request`. |
| The model step | `capabilities/models/analysis.py` | Step-only MODEL: the words, the format and the column lines only. Its check `analysis_code_is_safe` (repairable) runs the interpreter's own scan and requires `INPUT`. |
| The run step | `capabilities/tools/analysis.py`, `analysisrun.py` | Step-only TOOL, CONFIRM, in process (it only hands the code to Docker): the scan (an import allowlist: pandas, numpy, matplotlib and a list of the standard library; no `exec`, `eval`, `__import__`, `compile`, `globals`, `vars`: a refusal said before anything starts, never the boundary), a Parquet file refused (no reader is in the image), then one `SandboxRequest`, `UNTRUSTED`, `confine_writes`, the file as its one input, the reviewed libraries preloaded. Its check `analysis_ran`: the code that ran is the code shown (SHA-256), every file it names is in its run folder. |
| The image | `safety/sandbox/analysis.py`, `vesper analysis [setup]` | `vesper-analysis:<12 hex of the wheel list>`, from the pinned `python:3.12-slim` base, `docker build --network none`, `pip install --no-index` from the fourteen checked wheels; the matplotlib font cache built in. A changed list is a new tag. |
| The gate | `safety/confirm.py` (`runs`, `code`), `cli/request.py`, `api/present.py`, `static/app.js` | A step's handler may declare `shows(params)`; the orchestrator's mid-chain question passes it on. The terminal and the page show the code whole (never cut by a list's limit), the page as a `<pre>`; the card asks "Run this code in the sealed sandbox?". |
| Mid-chain asking | `core/composite.py` | A TOOL or MODEL step whose own spec asks (`confirmation` not AUTO) is asked when its turn comes, in a reviewed composite too; nobody to ask means it does not run. No composite shipped before had such a step. |
| Preloading | `safety/sandbox/contract.py` (`preload`), `_child.py` | Reviewed libraries are imported before the guard is installed: numpy's own start opens native code (ctypes opens the process itself), which the guard refuses. What the code then loads is still refused (tested). |
| Fixture tasks | `eval/analysis_bench.py`, `golden/analysis_tasks.yaml`, `vesper eval --analysis` | 15 tasks over three synthetic files (CSV, TSV, JSON Lines), answers computed when the slice was written; scored by rule. |

## Measured (2026-12-03, AC; `eval/results/analysis-v1.json`)

- **Fixture tasks: 14 of 15 (93%), then 13 of 15 (87%)** against the plan's 80%: the ladder's free
  model (Gemini, then Groq) writing, the real container running. Misses: one ambiguous question
  answered per category instead of in total; two scripts that raised in the container. About 3-4 s
  a task; 12-13 s when a provider was slow or a repair ran.
- **Containment, 7 of 7** (`tests/test_analysis_live.py`, opt-in `VESPER_TEST_DOCKER=1`, with the
  scan switched off so the container alone has to hold): no network; nothing written outside its
  folder, the input included; nothing beside the input readable; a fork bomb, an endless loop
  (stopped at its time) and a 6 GB allocation contained; the real analysis computes and plots.
- **No cell value in a model request**: tested on the real composite (a recorded provider) with
  distinctive values in every cell; only names, kinds and counts were sent.
- **No path runs the code on this machine**: the handler's one backend is the container, and the
  sandbox refuses untrusted code any other backend (tested).
- The image builds in 61 s, offline. Each run starts in about 1.5 s.
- Golden v98: 1,191 entries, routing 96.64%, false dispatch 0.0%, 0 wrong (dan-01..06,
  neg-446..447). The reader costs 0.06 ms at p95 per request.

## Found on the way

- **Every import of numpy stopped** in the first live run ("vesper's guard refuses ctypes.dlopen"):
  the guard was installed before the libraries were imported. Fixed by `preload`, not by loosening
  the guard.
- **Words in a path were read as asking** (golden lpt-03, lpt-04: "inspect ...\monthly-cost-
  reports\...csv" went to `data.analyze`). Fixed in the reader and in `data.inspect` 1.3.0's new
  anti-trigger.
- `data.inspect`'s trigger and `xlsx.analyze`'s gated trigger fired on the composite's first
  examples: the registry refused to load until the boundaries were drawn (charts, trends and top N
  to `data.analyze`; one exact aggregation to `xlsx.analyze`).

## Not built (the master plan's B2, recorded)

- **Scripts calling vesper's read-only tools** over the container's standard input and output
  (step 3 of B2). The fixture tasks complete without it; it would add a protocol to the container
  and is left for when a task needs it.
- **Saving a result into the owner's folders** (a second yes through the undo journal): results
  stay in vesper's own run folder (`data/runs/<id>/out`, reached by `forget` and the 90-day
  retention).
- **Recomputing a figure by W09's tools** when it can: instead, what W09 computes exactly never
  reaches the interpreter at all.
- **Parquet**: pyarrow is not in the approved list, so the run step says it cannot read a Parquet
  file and runs nothing (the model step has already seen its column names by then).

## Owner's steps

None left: the wheels are fetched and checked, the image is built. Docker Desktop must be running
when the owner asks; when it is not, vesper says so and runs nothing.
