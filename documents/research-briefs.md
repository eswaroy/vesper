# W10: fresh research connected to decisions

Branch `roadmap-w10-research`, from `main` at `910c22e` (W09 merged), 2026-11-05, built by Claude
Code. This is the W10 handover. The roadmap is section 15 of
[world-class-assistant-roadmap.md](world-class-assistant-roadmap.md).

## 1. What W10 asks

Research answers carry evidence and help the owner choose a next step for their own project.
W10 asks for:

- a freshness requirement: changing facts need current evidence, and unavailable evidence is
  said rather than filled from stale knowledge;
- bounded discovery that prefers primary sources, keeps dates and versions, removes duplicates
  and applies quality rules;
- evidence attached to each claim, where a valid citation identifier is not proof the passage
  supports the claim;
- disagreement, uncertainty and coverage limits stated, with vesper's own inference kept apart
  from what the sources say;
- comparison with the selected project's constraints and decisions;
- one measurable next experiment;
- evidence kept within the existing policies, and private project context never sent to a
  public search.

**Acceptance:** stale sources, contradictory findings, unsupported citations, duplicate papers,
unavailable sources and an irrelevant project match, scored alongside latency and cost.

## 2. Two paths

### Questions whose answer changes (`core/freshness.py`)

**When it applies.** On the model route, before the stable-fact path (`core/factual.py`, kept
as it was), `freshness.asked` reads, by rules, whether a question asks for something that
changes. Each kind has a window: a source must be dated inside it to count.

| Kind | Window | Example |
|---|---|---|
| news | 7 days | "any news about the Mars sample return" |
| price | 3 days | "what is the price of bitcoin" |
| result | 14 days | "who won the final" |
| research | 365 days | "the latest research on KV-cache compression" |
| release | 365 days | "the latest version of numpy" |
| role | 180 days | "who is the current CEO of X" |

Never on this path: the person's own things, a how-to, code, a follow-up, or a question above
NORMAL.

**Gathering.** `gather` asks the web search (Tavily: its news index and day window for news,
prices and results) and, for research, arXiv newest first, under one deadline. Only the topic
words leave, gate-checked at NORMAL. Each result is sorted:

- **current:** dated inside the window;
- **older:** dated before it;
- **undated:** never counted as current.

**With current evidence,** one verified call (prompt `fresh-1`) answers from the numbered
excerpts only. Each sentence must cite the excerpt that states it, and `core/evidence.supports`
checks the sentence against that excerpt. An unsupported sentence is sent back once; if it is
still unsupported, the answer is refused. What is shown ends with
"Current sources (retrieved <date>):" and each source's own date.

**Without current evidence, or offline,** a rule replies with no model call (`executed` is
`fresh.no_evidence`): "I couldn't find current evidence for this, so I won't answer it from
what I knew before". The reply names what was tried and why each source gave nothing, and lists
any older or undated results with their dates so the owner can look.

Traced as `decision_detail.freshness` (kind, window, each source's report, current/older/undated
counts, the answer's status), with stage `7_fresh` and a `fresh@fresh-1` row. Never cached.

`web.search`'s handler gained `topic` ("news") and `days`, and keeps a result's
`published_date` when Tavily gives one. The capability's inputs are unchanged.

### Research briefs (`research.brief`, a COMPOSITE)

Asked as "write a source-backed brief on X", "a literature review of X", or research words with
a comparison with the owner's own approach or an experiment to find ("find strong recent work
on X, compare it with my approach, and identify one experiment worth trying"). It is read by
`core/briefwords.asked`: source `brief_in_request`, trigger gate `brief_asked_in_request`.

Never a brief:

- "find papers on X" (`arxiv.search`);
- "what's new in my field" (`research.digest`);
- a paper by its id (`notes.compose`);
- a bare "brief"/"briefing" with no research words ("a briefing on the French Revolution");
- "a brief summary";
- a brief on the person's own day, mail or project;
- a how-to.

The four steps:

1. **`research.discover`** (TOOL, sandboxed, NETWORK; `capabilities/tools/briefs.py`). One
   arXiv search: the topic as a phrase, and only if that finds nothing, every word, three
   seconds later as arXiv asks. One OpenAlex search, with retracted work refused by its own
   filter. At most 10 records each. With a window, arXiv is asked newest first, and the window
   is kept by each paper's own date. arXiv's own date filter is twelve digits, which the egress
   gate reads as an identifier and refuses to send: found on the first run.
   - Records that are one paper (arXiv id, DOI including arXiv's 10.48550 DOI, normalised title)
     are merged, the published venue joined to the preprint.
   - Each record keeps its own published and updated dates and its arXiv version (vN), apart
     from the day it was read.
   - A record holding under half of the topic's content words is off the topic.
   - With no abstract there is nothing to check a claim against: listed, not used.
   - Older than the window: listed, not used.
   - Beyond the six most on-topic papers: listed.
   - Publication and citation counts are never read as quality.
   - A source that does not answer (429, a timeout) is said, and the other still counts. No
     source at all is a refusal naming what was tried, with no model called.
2. **`research.project_context`** (TOOL, in process, FILESYSTEM_READ). The selected project
   (named in the words, else the active one) supplies its W05 facts kept for it as constraints
   (C1...) and its logged decisions (D1...).
   - These are read on this machine and never part of a search.
   - An item above NORMAL, or `local_only`, is withheld and counted.
   - Decisions are given only when they share a word with the topic.
   - When nothing kept shares a word with the topic there is no match: nothing is given, and
     the brief says "no comparison is made", never a forced one.
3. **`model.compose_brief`** (MODEL, prompt `brief-1`; `capabilities/models/brief.py`). The
   model writes:
   - an answer;
   - findings, each citing [n];
   - disagreements;
   - uncertainty;
   - a comparison citing (C1)/(D2);
   - vesper's inference, as its own section;
   - the next experiment: hypothesis, change, measure, measurable acceptance criteria and
     assumptions.

   `parse` then holds it to rules:
   - every answer sentence and finding must be supported by the abstracts it cites; one that is
     not is dropped and counted;
   - more than half unsupported, or an answer resting on nothing, is sent back once with the
     reasons;
   - a disagreement must cite two papers;
   - a comparison must cite the project's real labels; with no items the section is the rule's
     own sentence;
   - acceptance criteria need a number or a comparison.

   The Sources section (dates, version, kind and venue, "Examined: the abstract", the day read,
   the link) and the Coverage section (each source's status, the window, merged, off-topic,
   not-used papers with why, withheld project items) are appended by rule.
4. **`docx.create_from_markdown`** writes the brief. The answer and the sources are printed.

**Checks:** `discovery_holds`, `project_context_holds`, and `brief_is_grounded`, which re-runs
the support rules on the finished brief.

**What leaves:**
- the topic words, to `export.arxiv.org` and `api.openalex.org`;
- the public abstracts and the project's NORMAL items, to the hosted ladder.

Nothing personal ever goes to a search: `search-carries-only-the-topic` checks the exact
addresses. The brief is a file in the run folder, so `vesper forget` and retention reach it like
any run.

**The support rule** (`core/evidence.supports`) is lexical and strict. A claim is supported only
when all three hold:

- every number it states is in the passage, as the same value ("12%" and "12 percent");
- at least 60% of its content words, and at least two, are the passage's (stems compared,
  typography made plain);
- it adds no "not"/"no" the passage lacks.

**Its limit:** a paraphrase far from its source is refused (and dropped), and it cannot tell
two different relations between the same words apart. It is a floor that stops invented
numbers and claims, not proof of meaning.

## 3. Evidence

- **Acceptance: `vesper eval --research-briefs`** (`eval/research_briefs.py`, fixture
  `golden/research_briefs.yaml` v1). 17 synthetic cases through `run_request` with the real
  registry, resolver, sandboxed discovery answered per host from a recording
  (`eval/research_sources.py`, a `*.routes.json` per-host recording for the smoke runner), the
  composite runner, gate and verifiers. A scripted model gives good and deliberately wrong
  answers. Sockets are refused; papers are dated relative to the run.

  **Result:** **17/17**, 0 untraced, 18 scripted model calls, request p50/p95 690/6,315 ms (AC;
  the slow end is pandoc writing the Word file).

  The cases:
  - **Grounded brief:** sources with their dates, version and coverage.
  - **Unsupported citation:** dropped and counted.
  - **Unsupported majority:** sent back, then held (two calls).
  - **Contradictory findings:** the two-sided disagreement kept, a one-sided one dropped.
  - **Stale source:** never sent to the model; listed as older than the window.
  - **Duplicate papers:** merged, with the venue shown.
  - **Unavailable source:** arXiv's 429 said, and the brief written from OpenAlex.
  - **No source answers:** refused, with no model call.
  - **Irrelevant project:** no forced comparison, and the project's text is never sent.
  - **Private project item:** withheld, and said in the brief.
  - **The search:** carries only the topic.
  - **Vague experiment:** sent back.
  - **Freshness:**
    - with current evidence, answered and dated;
    - with only stale or undated evidence, no model call and the rule's reply;
    - an unsupported fresh answer refused;
    - offline, said;
    - the stable-fact path is unchanged (no `freshness` detail, `reference` used).
- **Mutation check** (`tests/test_eval_research_briefs.py`, handlers run in process). Each
  guard removed makes its own case fail:
  - the support rule;
  - the date window;
  - withholding private project items;
  - refusing an unsupported fresh answer.
- **Unit tests:** `tests/test_research_briefs.py` (50) covers the support rule, paper identity,
  dates, both grammars, discovery, project context, the brief's parse, the checks, the per-host
  recording, and a model's typography.
- **Golden set v70:** **812/851**, 0 wrong, false dispatch 0.0%, 23/23 executed verified.
  - New entries: `rsb-01..05` and `neg-348..354`.
  - **Flipped:** `neg-323` and `neg-325` (writing a source-backed brief or a literature review
    now dispatches `research.brief`), under the owner's delegation. Their old job, "a brief is
    never a search", still holds.
  - **New negatives:** `neg-353` and `neg-354` keep a brief or review that is not research with
    a model.
  - **Corrected:** `neg-350` was written expecting the model route. `arxiv.search` 1.2.0 takes
    "the latest research on X" newest first, a correct handling, so the expectation was
    corrected and recorded.
  - **One new failure:** `neg-349` ("give me a brief summary of the meeting notes") is asked
    as a question; never a dispatch.
- **Replay** of the owner's last 30 days (counts only): 0 of 472 decisions move to or from a
  W10 capability. The same 62 moves as W09's come from earlier branches.
- **Answer-path reach:** of the 232 model-routed requests in those 30 days, the freshness rule
  now answers 1 (a news question) from current evidence. The brief grammar reads 0 of 472.
- **Full suite** on a frozen tree (hash equal before and after): **6,981 passed, 5 opt-in skips, 0 failed**.
- **W00 trials:** F2 is unchanged, 0/20 completed and 0 false claims. Its brief step now reaches
  `research.brief`, which stops at its model step because trials run with no model.

## 4. Live measurement (the real free ladder)

`vesper eval --research-briefs --live` sends the model step the same synthetic evidence through
the real executor and ladder. Only made-up, public-style abstracts and one synthetic NORMAL
project item are sent, paced 4.5 s apart. It covers three cases, twice each: full evidence (a
paper that contradicts another outright), arXiv unavailable, and a project match.

**Measured 2026-11-05 on AC power, after the fix below:**

| Measure | Result |
|---|---|
| Briefs that came back held by their evidence | **5 of 6** |
| Findings kept | 24 |
| Claims the support rule dropped | 2 |
| The contradicting pair cited in Disagreements | 1 of the 3 held runs where it was in the evidence |
| The project item (C1) cited in the comparison | 1 of the 2 held project runs |
| Latency | p50 14.6 s, slowest 64.7 s (a run that fell to the local model) |
| Cost | $0 (free tiers) |

Which model wrote the held briefs: Gemini twice, Groq twice, and the local Qwen 2B once after
both hosted rungs failed their checks. The one run that did not hold ended at the local model,
and nothing unsupported was shown.

**Found by the first live runs and fixed: the model's typography.** gpt-oss-120b writes field
labels in bold (`**Hypothesis:**`), non-breaking hyphens ("Self‑speculative") and narrow no-break
spaces ("0.55 ×"). Every one of its briefs failed the experiment and support checks for that alone.
`core/evidence.plain` now reads them as plain text, with a test from the live case. Held briefs
went from 3/6 to 5/6.

**Still seen, and recorded:**

- **Gemini's streams.** Its stream ended mid-brief with no finish reason in 2 of 12 Gemini
  calls. The truncated brief is refused, and the next attempt or rung takes it.
- **Answer sentences.** Sentences that synthesise several papers ("the evidence is mixed: ...")
  fail the lexical support rule more often than single findings do. They are dropped, and the
  brief is refused when its whole answer rests on nothing.
- **Disagreement.** A real model names a disagreement less often than the scripted acceptance
  does. The synthetic pair the first live run used differed by condition (a 2 GB GPU), and the
  model rightly said "None found"; the contradicting paper was then added.
- **The local 2B model** often writes a whole paragraph and cites it once, so its answer
  sentences cite nothing and are refused.

## 5. Measurements

Measured 2026-11-05 on AC power through the Executor and checks:

| Capability | How | p50 | p95 / slowest |
|---|---|---|---|
| `research.discover` | live, 5 runs, two-year window | 1,379 ms | 3,821 ms slowest |
| `research.discover` | recorded, 20 runs | 322 ms | 345 ms |
| `research.project_context` | scratch stores, 6 constraints and 12 decisions, 20 runs | 5.5 ms | 7.1 ms |
| `model.compose_brief` | live, 6 runs (section 4) | 14.6 s | 64.7 s slowest |
| The whole brief | scripted acceptance (model scripted) | 690 ms | 6,315 ms |
| The whole brief | live, estimated as the sum of its steps | about 16 s | about 70 s |

During the live discovery runs, OpenAlex answered 429 (too many requests) to four of the five
from this network. Each result said so, and arXiv's papers still made the brief.

## 6. Activation, rollback and limits

**Activation:** nothing to switch on.

- `research.brief` runs when asked; it is AUTO, and nothing of the owner's changes.
- The freshness path runs only while the trusted-sources grounding the front doors already pass
  is on (`vesper sources grounding on|off`), and the web search needs `tavily_api_key`. Without
  the key it says so, and arXiv still answers research questions.

**Rollback:** reverting the branch. Golden v70 then goes back to v69, and `neg-323`/`neg-325`
back to a model's answer.

**Not built:**

- Full texts are never read: abstracts only, said in every brief. Reading the top papers'
  sections (`paper.fetch`) would cost about 2 s each and more prompt than the free tiers allow.
- No support for semantic paraphrase: the lexical rule refuses it.
- No recency for briefs unless the words ask for it ("recent", "latest", "last N years").
- No sources beyond arXiv and OpenAlex for briefs: no blogs or vendor pages, by the
  primary-source rule.
- No briefs for personal questions.
- No stored evidence beyond the run folder and the trace: retention and forgetting are the run
  folder's and the trace's.
