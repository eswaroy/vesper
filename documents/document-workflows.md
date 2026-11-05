# W09: document and data work, checked against its source

Branch `roadmap-w09-documents`, from `main` at `feedf80` (W08 merged), 2026-11-05. Built by
Claude Code. This is the W09 handover. The roadmap is section 14 of
[world-class-assistant-roadmap.md](world-class-assistant-roadmap.md).

## 1. What W09 asks

Reports, spreadsheets, comparisons and calculations are checked against their source data:

- cross-document comparison with cited sections, version awareness, contradictions and
  missing information;
- spreadsheet analysis: aggregations, reconciliation and changes over time;
- report consistency between text, tables, totals and source data;
- deterministic arithmetic, unit conversion, rounding and numerical validation. A model never
  substitutes a number;
- missing values, duplicates, changed schemas, locale-sensitive numbers, units and formula
  errors;
- file-first, read-only sources with before/after evidence, and accurate partial results;
- instructions inside a document never become macros.

**Acceptance:**

- known calculations match reference results;
- wrong units, mismatched totals, missing data and changed inputs are surfaced;
- sources stay intact;
- outputs and citations are verified through the full request path.

## 2. The five capabilities

Every capability below is a TOOL with AUTO confirmation and `max_sensitivity: CRITICAL`
(nothing leaves the machine). No model reads a file or produces a number. The words are read
by one rule grammar, `core/docwords.parse`, which returns the capability and its values, or
None. It is the needs source `figures_in_request`, and it gates each trigger through `when:`
(`calc_asked_in_request`, `analysis_asked_in_request`, `reconcile_asked_in_request`,
`doc_compare_asked_in_request`, `report_check_asked_in_request`;
`parameters.FIGURES_GATES`). File paths come only from `existing_path_in_request`, which
reads the disk. The grammar decides which form a request takes from the extensions the words
name, and never from a path.

| Capability | Asked as | Does |
|---|---|---|
| `calc.evaluate` | "what is (1200 + 350) * 1.18", "17.5% of 2,400", "convert 5 miles to km", "round 2.675 to 2 decimal places [half up]" | `core/numbers`: Decimal at 50 digits through an AST walker (no `eval`). Typed numbers are read the English way, and the result says so. Its check recomputes with exact `Fraction`s by its own walker. |
| `xlsx.analyze` | "what is the total of amount in sales.xlsx", "average price by region in sales.csv", "how many distinct customers are in orders.xlsx" | One aggregation (sum, average, median, min, max, count, distinct) of one column, for the whole table or per group. Every left-out row is listed with its reason. Writes a findings workbook in the run folder. |
| `xlsx.reconcile` | "what changed between january.xlsx and february.xlsx", "reconcile ledger.csv with bank.csv by invoice" | Rows matched on a key. Reports columns added and removed, rows only in one, each changed value by key and column, duplicated keys, and each shared numeric column's totals with their difference. |
| `doc.compare` | "compare plan-v1.docx and plan-v2.docx", "do terms.md and summary.pdf contradict each other" | Sections aligned by heading. Reports changed sections (with the differing sentences), sections only in one, labelled figures that disagree beyond their rounding, placeholders, and which document is newer. |
| `doc.check_report` | "check the numbers in report.docx against sales.xlsx", "do the totals in report.md add up" | Recomputes total rows and total columns, checks share columns against 100%, checks the text's totals against the table's, and checks totals, averages and row counts against the source data. |

### Reading tables (`core/tables.py`)

- **Where the data is.** The first filled row is the headings. The data runs to the first
  fully empty row; filled rows below it are counted as "not read", never dropped silently.
- **Cell kinds.** Each cell is one of `number`, `text_number`, `text`, `empty`, `error`,
  `uncalculated`, `date` or `bool`.
  - `text_number` is a number stored as text. A spreadsheet's SUM leaves it out, and so does
    vesper, saying so.
  - `uncalculated` is a formula a program wrote and no spreadsheet calculated. openpyxl reads
    the workbook twice, once for values and once for formulas.
- **Decimal marks in a CSV.** Each column settles its own mark (`numbers.column_locale`).
  "1.234,50" in one row and "2,25" in another settle on a comma. A column whose numbers could
  read either way ("1,234" and "2,500" with nothing else) is a problem, never a guess. In a
  CSV, a cell starting with "=" is data, never a formula.
- **Units.** A unit comes from a column named Unit or Currency, or from brackets in a heading
  ("Amount (USD)"). Rows in different units get one answer per unit and are never added
  across. A conversion that needs an exchange rate is refused.
- **Refused workbooks.** Macro-enabled and old binary workbooks (`.xlsm`, `.xltm`, `.xlsb`,
  `.xls`) are refused, and so are macro documents (`.docm`). Nothing in a document ever runs.
- **Source evidence.** The source's SHA-256 is taken before and after the read, and a file
  that changes during the read is refused.
- **The findings workbook.** `analysis.xlsx` and `reconciliation.xlsx` are written in the run
  folder. Every text cell is stored as text: a value starting with `=`, `+`, `-` or `@` gets a
  leading apostrophe, so "=HYPERLINK(...)" from a CSV stays text. They reach the owner's
  folders only through `--out`, which goes through the undo journal.

### Reading documents (`core/docread.py`)

- **Formats.**
  - `.docx`: sections by their Heading and Title styles, with tables read cell by cell.
  - `.md`: `#` headings and pipe tables.
  - `.txt`: one section.
  - `.pdf`: one section per page. Tables are not read from a PDF, and the result says so.
- **Figures.** Pictures and charts are counted as not checked.
- **Labelled figures** (`statements`). "Revenue was $1.2 million", "Total cost: 4,500",
  "margin of 12.5%". The label is the last four meaningful words before the figure. Its
  tolerance is half its last written digit times its scale: "1.2 million" allows ±50,000.
- **Agreement.** Two figures agree when they differ by less than the sum of their tolerances.
  All comparisons are strict, because a rounded value cannot reach the boundary: 55% + 44% can
  never be a true 100%.

### Choosing a key (`xlsx.reconcile`)

When the words name a key, it is used. Otherwise the candidates are the columns unique in both
tables. The key is taken when it is the only candidate, or the only one headed like an
identity (`KEY_HEADING`: id, invoice, order, sku, ref, account, number, code, ...). Otherwise
the key is a question. Number keys compare by value, so 1001 stored as 1001.0 still matches
"1001" in a CSV.

### Where each request goes

- **To `xlsx.add_total`** (W04): a total to *add* under the data ("total the amount column of
  costs.xlsx").
- **To `xlsx.locate_total`**: "where a total goes".
- **To `data.inspect`**: a question about a dataset's rows, columns or tokens with no
  aggregation ("how many rows does sales.csv have").
- **To `text.diff_and_merge`**: a diff or a merge of two plain-text files.
- **To a model**: a how-to ("how do I sum a column in excel") or code ("in python").
- **To the wish list**:
  - a request that would change a file ("fix the totals in report.docx");
  - a filter ("... where region is north", "excluding refunds"), which the grammar does not
    read: a filtered answer would be a different number.
- **New anti-triggers.** `xlsx.read` 1.2.0 and `data.inspect` 1.2.0 refuse aggregation words,
  so two triggers never fire together. When they did, neither was trusted. A sheet named
  "Totals" and "the total number of rows" are left alone (`xls-08` caught the first in the run).

## 3. Checks (`verify/checks/numbers.py`)

Each check re-derives the result by a second path and requires every source to still hash as
recorded:

- **`calculation_holds`**: exact fractions from its own AST walker. A square root is checked by
  squaring it back; rounding by its own half-up and half-even logic.
- **`analysis_holds`**: a fresh read, with each group recomputed in `Fraction`. Every row must
  be used or listed as left out. The findings workbook holds the same answers and no formula.
- **`reconciliation_holds`**: both tables keyed again. Matched rows, rows only in one, and the
  keys of the changes must agree.
- **`comparison_holds`**: every cited section exists, and every disagreeing figure is written in
  its document.
- **`report_check_holds`**:
  - every stated figure is written in the report;
  - the count of disagreements is the findings';
  - a check with anything unchecked is never called complete.

**Limit.** The checks confirm what was found, not what was missed. The mutation check (section
5) shows that a handler dropping a contradiction passes them, and is caught by the acceptance
cases' hand-worked expectations.

## 4. Golden set v69

Measured 2026-11-05:

| Measure | v69 | Notes |
|---|---|---|
| Entries | 839 | +27 |
| Routing | **801/839** (95.5%) | |
| recall@1 | 96.4% | |
| False dispatch | 0.0% | |
| Wrong decisions | 0 | |
| Model answered wrongly | 1 | Unchanged |
| Executed and verified | 23/23 | Includes clc-01, clc-03, xan-01, xrc-01, dcm-01, dcr-01 |

- **New entries.** `clc-01..06`, `xan-01..05`, `xrc-01..03`, `dcm-01..03`, `dcr-01..03` and
  `neg-341..347`, in fresh wording written before the run. None is a spec's example.
- **Previous entries.** Every entry that passed under v68 still passes; the 37 earlier failures
  are unchanged.
- **One new failure: `neg-347`** ("merge a.docx and b.docx into one file") is asked as a
  question instead of being sent to the wish list. It is a question, never a dispatch, and is
  left as measured.
- **Flipped: `neg-257`** ("evaluate 15 divided by 3"). It now dispatches `calc.evaluate`: exact
  arithmetic, never a model's number. This is the roadmap's W09 rule, approved with the
  roadmap, under the owner's delegation. Its old job, "arithmetic is never an eval run", still
  holds. `neg-346` ("evaluate the pros and cons of remote work") keeps a model-routed
  evaluation that is neither.
- **Replay** of the owner's last 30 days (`vesper replay --last 30d --no-text`, counts only).
  Of 472 decisions, none moves to or from a W09 capability, `xlsx.read` or `data.inspect`. The
  62 changes it lists come from earlier branches, since the replay compares against decisions
  stored at the time.

## 5. Acceptance: `vesper eval --documents`

The harness is `eval/documents.py`, with its fixture `golden/documents.yaml` v1. It has 18
synthetic cases.

**How each case runs:**

- requests are typed through `run_request` with the real registry, resolver, sandboxed
  handlers, gate, journal and verifiers;
- a scratch home, sockets refused, no generative model;
- each case is judged from outside vesper: numbers worked out by hand for the case's own files,
  every source re-hashed with `hashlib`, the findings workbook opened with openpyxl, and the
  trace row read back.

**Result:** **18/18 passed**, 0 sources changed, 0 untraced; synthetic request p50/p95
293/504 ms (AC).

**What the cases cover:**

- **Calculations:**
  - seven known references, including half-even against half-up rounding and Fahrenheit;
  - refusals: a currency without a rate, a dimension mismatch, and division by zero.
- **`xlsx.analyze`:**
  - a sum by group;
  - missing values, text numbers and formula errors, with the answer marked partial and the
    rows named;
  - mixed units;
  - an uncalculated formula;
  - a comma-decimal CSV;
  - duplicates and rows below a blank row;
  - an ambiguous column, which is asked about.
- **Unsafe content:**
  - a macro workbook is never run;
  - CSV text starting with `=`, `+` or `@` stays text in the findings workbook.
- **`xlsx.reconcile`:**
  - two versions, with a schema change;
  - a named key with duplicates.
- **`doc.compare`:**
  - a contradiction found, a placeholder found, and unchanged sections left out;
  - Word revisions decide which is newer.
- **`doc.check_report`:**
  - a mismatched total row and shares adding to 99% are both caught;
  - against source data, a wrong row count is caught and the right totals and averages pass.
- **A changed source:** one direct check (its id says so) changes a source after it was read,
  and the check refuses it.

**Mutation check** (`tests/test_eval_documents.py`), with the handlers run in process so the
broken one is the one that runs:

| Mutation | What catches it |
|---|---|
| A sum one too high | The verifier (the request fails) |
| A contradiction dropped | The case's expectations (passes vesper's checks) |
| A table total dropped | The case's expectations (passes vesper's checks) |

**Unit tests.** `tests/test_numbers.py` (48) and `tests/test_document_work.py` (72) cover the
grammar's forms and refusals, every cell kind, the locale and macro refusals, formula-safe
writing, and each handler against hand-worked results.

**Full suite** (frozen tree, hashes equal before and after): 6,924 passed, 5 opt-in skips,
0 failed. The first run had one failure. `test_model_choice` asked a picked model "what is 12
times 12", which is now `calc.evaluate`'s: a picked model answers only what a model would
answer. Its question is now non-arithmetic, and a new test pins arithmetic to `calc.evaluate`
with no model call.

## 6. Measurements

Measured 2026-11-05 on AC power, through the Executor (sandboxed where the spec says), the
handler and its checks, 20 runs after 3 warm-up runs.

| Capability | Input | p50 | p95 |
|---|---|---|---|
| `calc.evaluate` | one expression | 0.8 ms | 2.6 ms |
| `xlsx.analyze` | 2,000 rows, 4 columns, grouped | 751 ms | 801 ms |
| `xlsx.reconcile` | two 2,000-row versions, 40 values changed | 1,114 ms | 1,163 ms |
| `doc.compare` | two 12-section Word documents | 321 ms | 343 ms |
| `doc.check_report` | a Word report with 4 tables against a 2,000-row CSV | 323 ms | 352 ms |

Most of each sandboxed time is the fresh process and the openpyxl or python-docx import.
`calc.evaluate` runs in process (pure arithmetic; a written reason in its spec). On battery,
expect these to be 2-4x slower (earlier measurements on this laptop).

## 7. Activation, rollback and limits

**Activation and rollback:**

- Nothing to switch on. These are AUTO read-only TOOLs that write only into the run folder.
- No store, no migration, no trigger, no account.
- Rollback is reverting the branch. Golden v69 then goes back to v68, and `neg-257` back to a
  model's answer.

**Not built** (each one is a question or a refusal, never a guess):

- **Calculations:**
  - fractions written as "1/3 and 1/6";
  - currency conversion (it needs a rate and a date);
  - dates and times.
- **Spreadsheet analysis:**
  - filters ("where", "excluding");
  - several aggregations in one request;
  - formulas written into a workbook (`xlsx.set_cell` and `xlsx.add_total` do that);
  - tables that do not start at their first filled row, and merged-cell headers.
- **Documents:**
  - tables in a PDF;
  - numbers inside pictures and charts;
  - a figure whose label the rules cannot tie to a table column or a source column. It is
    listed as not checked.
- **What the checks cannot see:** findings a handler failed to make (section 3).
