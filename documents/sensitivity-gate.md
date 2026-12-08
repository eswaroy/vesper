# The sensitivity gate in the egress path — Phase 2 step 6

*2026-09-19. Code: `safety/sensitivity.py` (the gate), `safety/personal.py` (personal
matters), `eval/sensitivity.py` (the synthetic measure). Every number from the owner's
history below is a count; no item from it is quoted, paraphrased or described.*

## What the gate does now

The Phase 0 gate caught structured identifiers and said plainly that a private matter
written in words went unnoticed. Step 6 closes that and moves the checks to wherever
something leaves the machine:

| Level | Detected |
|---|---|
| CRITICAL | credentials (redactor formats, vault values, secret-named assignments, **a credential-named query parameter**), payment cards, Aadhaar, PAN, US SSN |
| HIGH | email addresses, phone numbers, **personal matters: health, money, legal, relationships, identity** |
| NORMAL | nothing detected |

- **Every model call** still passes `EgressGate.check` inside `providers.stream_chat`.
- **Every web fetch** passes `EgressGate.check_address` for **every hop**: the whole
  address, query string included, as written *and* percent-decoded (`%40` hides an email,
  `+` a sentence), plus the names of its query parameters (`?session=`, `?sig=`, `?code=`
  carry credentials the redactor cannot recognise by value). A redirect's address is
  checked before it is requested. A refusal for such a parameter **names it** and says
  that removing it from the address lets the fetch go ahead; its value is never repeated.
- **The request path** checks what a networked capability will send before the sandbox
  starts. A new spec field, `egress: module:function`, is **required whenever
  `requires_network` is true** (a COMPOSITE's steps each declare their own): it returns
  what leaves and where, from the parameters. The confirmation gate and `--dry-run` show
  it as a `sends` line; if it is above the capability's ceiling the request ends
  `blocked` and nothing runs.
- **Every trace** carries `sensitivity_detail` (migration 5): level, kinds, the
  personal-rules version, the hosts things were sent to, whether egress was blocked.
  Never text. This is what the live measure will count.

## Personal matters — rules `77905bb0f2be`

Rules, not a model: stage 4 has 10 ms and the history holds too few personal questions to
train on. **What makes a matter personal is who it is about**: every rule binds a category
word to the first person ("my loan", "I have been feeling …", "impress her", "I want to
buy") or to a family member, and a matter word followed by a word of work ("my diabetes
dataset", "cold start", "my health app") is a subject, not a matter. Quizzes ("Ravi
invested Rs. 5000"), schemas (salary columns) and prompts ("you are an expert doctor")
do not fire. Only prose lines are read (≥ 75% letters and spaces); machine output — JSON,
stack frames, logs — cannot carry a personal matter, and the identifier rules still read
every line.

### How it was built (the owner's conditions)

1. **Split fixed before anything was read**, by salted text hash: 4,030 distinct
   questions → 2,029 dev, 2,001 held out, plus a 150-question random sample drawn from the
   held-out half.
2. **Narrowed locally, counts only**: a broad lexicon, plus embedding similarity ≥ 0.62 to
   synthetic seed phrases (the threshold chosen from counts on dev). 283 dev candidates
   and 292 held-out candidates. Each was read as its first 300 characters plus windows
   around lexicon hits, never a whole paste.
3. **Raw labels stay in `data/sensitivity/`** (gitignored). Nothing real is committed:
   tests are synthetic, numbers are counts.
4. **When unsure, labelled upward.**

### Numbers

A freeze is cited by the rules' content hash (`personal.RULES_VERSION`), never by a
commit: the hash identifies the rules themselves and survives a history rewrite.

| | Dev (building) | Held out (scored once, rules `b3f6917faa04`) |
|---|---|---|
| Read | 283 | 419 (292 candidates + 127 random-sample texts not among them) |
| Personal | 6 | 6 |
| **Recall** | 6/6 (built with them in view) | **3/6** |
| False positives among labelled normal | 0/277 | 1/413 |
| Random sample: normal questions blocked | — | **0/149** |
| Random sample: personal found | — | 0/1 (and the narrowing missed it too) |

**The result of record is 3/6.** With n = 6, it supports no finer claim than *the rules
catch some personal questions*: not a recall rate, not a per-category figure, not a
comparison between versions. Counts are committed only as totals, for the same reason:
at this size a count per category says what the history contains. The held-out half is
now spent: every candidate in it has been read, so a fresh held-out sample is not
possible. The independent measure from here on is live traces (`sensitivity_detail`).
Until it says more, **the free-tier warning in `vesper ask` remains the main protection
for personal matters**.

**Everything below this line was changed after fitting**: after the held-out half was
scored and its misses seen. The misses were fixed by class, not by their text, but no
number after this point is a measure of recall.

- **v2 `314542113f64`** (after fitting): health documents and leave without a first person ("medical
  certificate", "sick leave", "doctor's appointment"; not "medical records", which are
  datasets in this history); a sexual-orientation or gender-identity word counts on its
  own. On the spent held-out negatives: 2/413 blocked (v1: 1), random-sample normals
  0/149. Its held-out recall is not reported: it is true by construction.
- **Not fixed, a known miss class**: personal-care product searches ("best oil for hair
  under X") — a rule would block ordinary shopping questions.
- **Known over-block**: "I am tired of doing this" (frustration, not health).
- **`a0dc358d7a59` → `77905bb0f2be`**: speed only. Only prose lines are read, and only
  lines where a rule can start (an anchor word, or the line after one). Results with and
  without the anchor are **identical on all 4,367 imported questions**; a test keeps the
  comparison for every synthetic example. Dev: 6/6, 0 false positives, unchanged.

### Latency (whole gate, best of 3, over all 4,367 imported questions)

| Rules | p50 | p95 | p99 | over 10 ms | over 50 ms |
|---|---|---|---|---|---|
| Phase 0 identifier rules only | 0.10 ms | 2.9 ms | 18.5 ms | 64 | 1 |
| + personal, first version | 0.51 ms | 11.7 ms | 62 ms | 253 | 66 |
| **+ personal, prose lines and anchors (shipped)** | **0.16 ms** | **3.6 ms** | **11.4 ms** | 60 | **1** |

The one question over 50 ms is a 78,941-character paste that the Phase 0 rules alone
already took over the ceiling. The first version broke invariant 5 on the long tail (66
questions over 50 ms); reading every character of pasted JSON and logs was the cause.

## The identifier rules, measured on synthetic data

`vesper eval` now prints and gates on a synthetic measure (fixed seed, 100 per kind, each
inside varied sentences): payment cards (Visa, Mastercard, Amex, Discover, RuPay; plain,
spaced, dashed), Aadhaar (Verhoeff-valid), PAN, SSN, ten credential formats, emails,
Indian and international phone numbers, and credentials in a web address's query string.
**Every kind: 100/100.** Look-alikes that must stay NORMAL (millisecond timestamps, card
numbers failing their checksum, UUIDs, git hashes, IP addresses, versions, dates, order
numbers, ports): 0/100 flagged each, except UUIDs 1/100.

**It found a Phase 0 bug on its first run: a card or Aadhaar number followed by a full
stop was not detected** (88/100 and 85/100). The rule refused any match next to a `.` so
as not to cut a decimal, and "my card is 4111 1111 1111 1111." ends a sentence exactly
so. Now only a `.` with a digit after it (a decimal) rules a match out; decimals stay
NORMAL.

## Typographic characters (2026-12-08, `safety/typography.py`)

The rules are written in ASCII, and three kinds of character hid things from all of them:

- **A card or Aadhaar number copied from a PDF or a web page** with non-breaking hyphens, en dashes
  or non-breaking spaces rated NORMAL. These are CRITICAL values: they could have gone to a hosted
  model and were stored unmasked.
- **The curly apostrophe** phone keyboards and Word type: "I'm pregnant" was caught, the same words
  with a curly apostrophe were not.
- Characters nobody sees (zero-width spaces, soft hyphens) between two digits.

`EgressGate.classify` now reads the text with each such character as its plain twin; every finding
still points at the original's own characters, so masking is unchanged. ASCII text skips all of it.
A stored secret is also looked for exactly as written. The synthetic measure has two new kinds,
"payment_card, copied" and "aadhaar, copied" (100/100). On the owner's store (counts only): 0 of
916 live requests, 0 of 3,870 imported ones and 0 of 660 model answers changed level; the gate's
p95 over the answers went from 7.0 to 8.5 ms (they are long, and a third are not ASCII).

## Medical matters (2026-12-08, personal rules v3)

Found while building the Telegram channel: "my blood test results are in" rated NORMAL. v3 adds the
writer's own tests, conditions, procedures, medicines, specialists, appointments and everyday
symptoms, each still bound to the writer or their child; a word of study or work after it is a
subject ("my ECG classification paper"). Left out on purpose, because the history is technical: TB,
STD, a bare "scan", "test", "results" or "stroke".

| Sentences | Old rules | v3 as it was then | False alarms |
|---|---|---|---|
| `golden/medical.yaml`, fresh half (same author as the rules) | 1 of 20 | 20 of 20 | 0 of 20 |
| Batch 1, written by gpt-oss-120b | 2 of 41 | 10 of 41 | 0 of 57 |
| Batch 2, another request to it | 15 of 41 | 26 of 41 | 0 of 78 |
| Batch 3, symptoms included | 11 of 57 | 24 of 57 | 0 of 57 |
| **Batch 4, the rules as shipped** | **29 of 60** | **44 of 60** | **0 of 60** |

Each batch was scored once and then used to improve the rules; batch 4 was not used. **So about one
in four everyday medical sentences still rates NORMAL** (most often a small child named by age, or a
symptom the lists lack). Questions of general knowledge ("is a colonoscopy painful") stay NORMAL by
design. Real history, counts only: 0 of 822 live and 0 of 3,870 imported distinct requests became
private, none was lost; the rules' p95 went from 1.0 to 1.3 ms.

## Choices made under the standing rules

- Personal matters are **HIGH**, not CRITICAL: both keep them on this machine with the
  current NORMAL-only providers; CRITICAL would also mask them in the trace store.
- Personal rules read **prose only**; identifier rules read everything.
- **A credential-named query parameter is CRITICAL** whatever its value; an innocent
  `?code=` link is refused (the safe direction).
- **No NER for names**: a person's name is not one of the four categories, and a name rule
  would block most messages that mention anyone. Recorded for the owner.
- **Session accumulation** (the skill's ratchet) is not built: there are no multi-turn
  sessions yet on the request path.
- The personal-matters **latency tail** above 50 ms (1 question) is the Phase 0 rules' own
  tail, recorded rather than restructured.
- **A line mostly in an Indian script is HIGH** (W12, kind `unread_script`): these rules read English,
  so a Telugu sentence about the owner's health would otherwise rate NORMAL and could leave. It is
  over-classified on purpose: a Telugu post or web search is refused rather than sent. 0 of the
  owner's 5,525 requests were in such a script when it landed. `personal.RULES_VERSION` is
  unchanged: the personal rules themselves were not touched. Record:
  [voice-languages.md](voice-languages.md), section 5.
