# Trusted sources: the most accurate website of each field, linked to vesper

*Branch `sources-and-fixes`, 2026-10-24. The owner's request: "identify the best websites, the
accurate ones vesper needs to access, in any field (AI, physics, chemistry, general knowledge,
history, philosophy, anything), and link them with vesper so that it takes accurate and correct
information from them". The owner delegated every design decision (no questions); each decision
below is recorded with its reason.*

## 1. What was built

- **A registry** (`src/vesper/core/sources.py`): every source with its fields, why it is trusted,
  where vesper sends words to it, and its terms. Nine are **wired** (vesper reads them itself
  through their open APIs); 34 more are **catalogued**: the best site of their field, with why
  vesper does not read it (no open API, robots rules, a paywall, a key).
- **Clients** (`src/vesper/capabilities/tools/reference.py`), one per wired source, each returning
  the source's own words as excerpts with their links.
- **`reference.lookup`** (a TOOL, no model): "what does wikipedia say about X", "define the word
  X", "check nist for X", "search pubchem for X", "X according to the world bank", "look X up in
  an encyclopedia". It lists what the sources say, each with its link.
- **Answers grounded in the sources** (`src/vesper/core/factual.py`): a question of fact on the
  model route ("who wrote the critique of pure reason", "what is the molar mass of glucose") is
  answered from what the sources say, citing them as [1], [2], with the links under "From
  trusted sources:". Not a question of fact, nothing found in time, or no model able: the
  answer is exactly as before.
- **`vesper sources`**: the sources, on or off; `vesper sources off NAME`, `on NAME`,
  `vesper sources grounding off|on`; `--all` lists the whole catalogue by field.

## 2. The sources

### Read by vesper (wired)

| Source | Fields | Why it is trusted | What vesper reads |
|---|---|---|---|
| [Wikipedia](https://en.wikipedia.org) | general, history, geography, sciences, philosophy, AI, computing | The largest encyclopedia, neutral point of view, every claim tied to a cited source | The openings of the articles its own search ranks first (one request) |
| [Wiktionary](https://en.wiktionary.org) | language | Senses and parts of speech for every word | A word's English senses |
| [NIST CODATA](https://physics.nist.gov/cuu/Constants/) | physics, chemistry, astronomy | The internationally recommended values of the physical constants, with uncertainty | Its whole public table, kept 30 days; the constant named |
| [PubChem](https://pubchem.ncbi.nlm.nih.gov) | chemistry, biology, medicine | The NIH's open chemistry database | Formula, molecular weight, IUPAC name, SMILES, XLogP and a curated description |
| [Stanford Encyclopedia of Philosophy](https://plato.stanford.edu) | philosophy | Peer-reviewed entries by specialists, kept current | The opening of the one entry whose title names the topic |
| [OpenAlex](https://openalex.org) | research in every field | An open index of 250M+ scholarly works | Titles, years, citation counts, abstracts |
| [MedlinePlus](https://medlineplus.gov) | medicine | The US National Library of Medicine's health topics for the public | A topic's title and summary |
| [World Bank Open Data](https://data.worldbank.org) | economics, demographics | Official country statistics | The latest population, GDP, GDP per capita, life expectancy, inflation, unemployment, literacy |
| [arXiv](https://arxiv.org) | AI, physics, mathematics | Where most research appears first | Already read by `arxiv.search` and `paper.fetch` |

### The best of their field, not read by vesper

| Field | Sites (why not read) |
|---|---|
| General, history | Encyclopaedia Britannica (no open API, paywall); Library of Congress; US National Archives; Perseus Digital Library (classics) |
| Philosophy | Internet Encyclopedia of Philosophy (no API); PhilPapers |
| Mathematics | OEIS (its robots rules forbid programs to search); Wolfram MathWorld; nLab |
| Physics, astronomy | Particle Data Group; HyperPhysics; NASA Science; JPL Solar System Dynamics (open API, not yet) |
| Chemistry | NIST Chemistry WebBook (boiling and melting points; no API); IUPAC Gold Book |
| Biology, medicine | PubMed (OpenAlex covers it); WHO; CDC; Cochrane Library; UniProt; RCSB PDB |
| Earth, economics | USGS; Our World in Data; UNdata; IMF Data |
| AI, research | Hugging Face Papers (read by `research.digest`); Semantic Scholar (429 without a key) |
| Computing | MDN Web Docs; the Python documentation |
| Learning | Khan Academy; MIT OpenCourseWare |
| Language | Merriam-Webster (its API needs a key); Project Gutenberg and Open Library for books |

`vesper sources --all` prints the list with each site's address and reason.

## 3. Decisions

1. **Rules decide, never a model, when the sources are asked** (invariant 3; `factual.needed`):
   a self-contained question of fact (who, what, when, where, which, why, how many, "tell me
   about", "in what year"), and never one about the person or vesper, advice, a how-to, code,
   arithmetic, today's news, a follow-up leaning on the answer before ("when was it built"), or
   pasted material. Which sources: Wikipedia always, plus the ones the words' fields name
   (`sources.fields_asked`: a constant to NIST, a compound's properties to PubChem, a country's
   statistic to the World Bank, a disease to MedlinePlus, a philosopher or school to the SEP,
   papers to OpenAlex, "define the word" to Wiktionary). The gate costs well under a millisecond.
2. **One verified call** (the cascade's rules: a repair, then one rung up). Every [n] must name
   an excerpt given, or the answer is repaired before anything is shown. An answer the sources
   did not cover may cite nothing and says so. The excerpts are the sources' own words, never
   rewritten (the banned "prompt rewriting" does not apply: context is only added).
3. **What leaves**: the topic words of a question the egress gate rates NORMAL, to the chosen
   sources' hosts only, online only, through `web.get` (the gate on every hop, public hosts,
   capped bodies, no cookies). Each excerpt is rated by the gate before it goes to a model; one
   above NORMAL is left out (`decision_detail.reference.withheld`). A personal question is HIGH
   and never reaches this path.
4. **Wikimedia's contact.** Wikipedia, Wiktionary and Wikidata refuse any program whose
   User-Agent gives no contact address (measured 2026-10-24: 403 for every form without one;
   200 with a project address). vesper deliberately sends no contact anywhere, so as not to
   identify the owner to every site. **The narrow exception**: the project's own address,
   `https://github.com/eswaroy/vesper` (a private repository: it names the owner's GitHub
   account and nothing more), is added for Wikimedia's hosts only (`web.open_client(contact=)`,
   used by the Wikipedia and Wiktionary clients alone; tested). Every other fetch still names no
   contact. `vesper sources off wikipedia` and `off wiktionary` stop it entirely.
5. **Within each source's terms.** SEP: its robots rules disallow its search and ask for 5 s
   between requests, so vesper matches the topic against its table of contents (kept on disk
   30 days) and reads one entry, paced; a question where pacing would pass the answer's
   deadline skips the SEP. OEIS: its robots rules disallow `/search`, so it is catalogued, not
   read. NIST: one public table, kept 30 days. NCBI: within its five requests a second.
6. **The answer cache never serves or keeps a sourced answer** (`plan_json.reference`): a source
   corrected tomorrow must not be outlived by today's answer.
7. **Spoken answers** never read the source list (`SpokenStream.STOP_AT`).
8. **Untrusted text**: what comes back is shown and cited, never followed as an instruction;
   XML is parsed with no entities resolved and nothing fetched (as arXiv's feed).

## 4. Measured

All on 2026-10-24, plugged in, on this laptop.

**The gate** (`vesper eval --reference`, slice `golden/reference.yaml` v1, written before any
answer was measured): 15 of 15 questions of fact sent to the sources, 14 of 14 other questions
kept from them (personal, advice, how-to, code, arithmetic, today's weather, a pointer, pasted
work), 31 of the slice's 32 facts let through. Well under 1 ms a question.

**Accuracy, live** (`vesper eval --reference --live`: each of 32 stable facts asked through the
free-tier ladder with the sources and without them, the answer's text checked for the fact):

| Prompt | Right with the sources | Right without | Only with | Only without | Cited a source |
|---|---|---|---|---|---|
| `ref-1` | 25 of 31 | 30 of 32 | 2 (proton mass, fine-structure constant) | 6 | 21 |
| **`ref-2`** (shipped) | **30 of 31** | 30 of 32 | 2 (the same two) | 1 (the hardest mineral) | 23 |

`ref-1` was **not shipped**: it lost six facts the model knows alone, because it said only "the
provided sources do not cover this" four times and once took an excerpt that did not state the
answer as if it did ("topaz is one of the hardest minerals"), and searches were steered by the
question's grammar ("element has the chemical symbol W" found "List of chemical elements").
`ref-2` uses an excerpt only when it states the answer, always answers, sends a reply that only
says the sources lack it back to be answered (tested), and searches with the content words.
On the 31 facts the gate lets through, `ref-2` is right 30 times against 29 for the model alone,
and its gain is precision: CODATA's exact values (the model alone gave older or rounded ones),
plus a link for 23 of its 30 right answers. **The margin is small**: one fact on a slice of 32,
where the free models vary by about two from run to run. Grounding is on by default because it
met the rule decided before the run (as many right, more wins than losses); `vesper sources
grounding off` turns it off.

**Latency**: with the sources p50 6.6 s / p95 10.1 s, without them 5.9 s / 10.5 s (the free tier
itself is slow; the sources alone p50 745 ms, all in parallel under a 3 s deadline).
**`reference.lookup`** through the executor: 12 of 12 verified, p50 1,154 ms, slowest 1,781 ms
(NIST 5 ms once its table is kept).

**Routing**: golden v56 (rfl-01..10, neg-304..309): 669 entries, routing 94.8%, false dispatch
0.0%, 0 wrong; replay of the owner's last 30 days with and without the new spec: 0 of 610
decisions change.

## 5. Known limits

- The gate reads words: a paper titled "Attention Is All You Need" reads as a question about
  vesper (the "you"), so it is answered without the sources. It errs toward sending nothing.
- The SEP is matched on entry titles, not their text: a topic with no entry of its own (the
  trolley problem) finds none there, and Wikipedia carries it.
- The World Bank reads seven statistics and countries by name; a region or a city is not read.
- PubChem's properties hold no boiling or melting point (the NIST WebBook has them, without an
  API); Wikipedia's opening often does.
- OpenAlex without a key shares a small free daily budget per network address.
- Sources change: an answer is as current as the source at the moment it was asked.
