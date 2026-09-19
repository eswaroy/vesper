# The Phase 2 starter capabilities — step 5

*2026-09-18. The four capabilities that complete the starter twelve
(`documents/starter-twelve-swaps.md`): `fs.organise`, `fs.search`, `web.fetch_clean`,
`paper.fetch`. Each section is written when its capability lands.*

## `fs.organise` — the Phase 2 exit criterion

*Spec `capabilities/specs/actions/fs_organise.yaml`; handler
`capabilities/actions/organise.py`; check `organised_by_rule`.*

Moves the files at the top of a folder into subfolders by fixed rules — **by type**
(extension → Documents, Images, Spreadsheets, Presentations, Audio, Video, Archives,
Installers, Code, Other), **by date** (`YYYY-MM` of the modification time), or **by type
and date** (`<category>/<YYYY-MM>`). Left alone, always: subfolders (so a project folder
on the desktop is never touched), hidden and system files, downloads still in progress,
Office lock files. A taken name gets a number (`report (1).pdf`), never an overwrite;
existing category folders are reused. An ACTION (step 4): read-only plan, the gate
shows every move and always asks (`confirmation: CONFIRM`), every move journalled,
`vesper undo` reverses the request.

**From the request.** Two new extractor sources, both generic (no capability id):

- `folder_in_request` — a written folder path, or a Windows known folder named in words
  ("my downloads", "desktop", "my documents", …), located by `SHGetKnownFolderPath`, which
  follows redirection (OneDrive, another drive). Never assumed to be `~/Downloads`. Two
  folders, or one Windows cannot locate, is a question.
- `choice_in_request` — an enum value written as words: "by type and date" is one choice
  (`type_and_date`), "by date and type" too; the longest phrase wins.

**Only for instructions.** The spec declares `intent.mood: instruction`, and the resolver
then offers `fs.organise` only when the request contains an instruction clause (step 1's
mood reader). "how should I organise my downloads folder" matched by trigger *and* scored
0.945 by embedding; it now matches nothing. Both the trigger and the embedding route are
covered: fixing the regex alone would have left the embedding to dispatch it.

**Measured.** A 50-file folder by type and date, 20 runs through the executor (plan,
journalled apply, verification): p50 188 ms, p95 213 ms. 306 changes: plan 0.48 s, apply
1.2 s. On a scratch copy of the fixture (a path with a space and "ñ"): dry run, confirmed
run, verified, and `vesper undo` put back 16 of 16 changes.

**The golden set, version 2.** `neg-13` ("organise my downloads folder by type and date")
expected no capability because `fs.organise` did not exist; the owner approved flipping it
to a dispatch (dispatch only, never executed) and adding `neg-15` ("how should I organise
my downloads folder", expects no capability). Version 2: routing 92.9% (52/56), recall@1
95.2% (40/42), false dispatch 0.0%, refusal 85.7% (12/14). Not like-for-like with
version 1 (`documents/golden-set-phase-1.md`).

**Found while building it, fixed:**

- **Ambiguity fell back to the default.** "by type or date" names two choices, and the
  extractor applied the default whenever no single value was found. A default now applies
  only when the request says nothing; two values are asked about (every source).
- **The undo preview said "cannot" for steps that then succeeded** — a folder vesper made
  is empty by the time it is removed, once the moves out of it are reversed. The preview
  now accounts for the steps before each one.
- **Change lists repeated the full folder path on every line.** The gate and the result now
  name the folder once and write each change relative to it — the same exact files.
- **A trigger for a written path.** A long quoted path pushed the folder word out of reach
  of the first trigger and diluted the embedding (like `path-03`); "organise" followed by a
  drive path now triggers directly.
- **`capabilities/actions/ruff.toml`**, which `pyproject.toml` asked for once the folder
  existed: it lifts only the Windows-module bans (probed both ways).

**Choices made under the standing rules:**

- The rules are fixed in code (categories, month granularity, what is left alone), not
  configurable, so the same folder always gets the same plan.
- Only top-level files move: organising a folder never reaches into its subfolders.
- `neg-15`'s phrasing is the owner's: the history has no how-to about organising a folder
  (4 questions mention organising files or folders; none asks how), and inventing one
  labelled as sourced would break the golden set's provenance rule.
- The real exit test on the owner's Downloads is the owner's to run: a dry run would print
  private file names into the session, and a real run moves their files.

## `fs.search` — which files are called this, and which mention it

*Spec `capabilities/specs/tools/fs_search.yaml`; handler `capabilities/tools/files.py`;
check `search_results_hold`.*

A read-only TOOL. One search, two answers, both from ripgrep: files whose **names**
contain the term (`rg --files`), and **lines** that contain it (`rg --json`, fixed string,
case-insensitive, at most 3 per file). ripgrep's defaults decide what is searched —
hidden files, `.gitignore`d files and binary files are skipped. Results are capped at 50,
and a capped result says so. Nothing is written, not even into the run folder. The result
can hold lines from private files; it stays local (no network, `max_sensitivity:
CRITICAL`). The check re-derives every claim from the disk: each named file exists and
carries the term, each quoted line is that line of that file and contains the term.

**ripgrep** is the official prebuilt 15.1.0 release in `tools/ripgrep/`, verified against
its published SHA-256 (`SOURCE.txt`), resolved through `KNOWN_BINARIES`. The PyPI package
has no Windows wheel: pip tried to build it from source, which pulled a Rust toolchain
into a cache outside the repo and failed; nothing was installed that way.

**From the request.** The folder is `folder_in_request` (a path or a known folder). The
term is a new generic source, `term_in_request`: a quoted phrase, or the words after the
**last** marker ("mentions", "containing", "named", "called", "about", "for", …), stopping
before "in <folder>"; leading filler ("the", "word") is dropped. "search my files for the
one that mentions the invoice" looks for "invoice" — and asks which folder, because "my
files" names none vesper can locate. No term, or no folder, is a question.

**Not restricted to instructions**, unlike `fs.organise`: "which file mentions the
invoice?" is a request to search, and answering it means looking. A question *about*
searching ("how do I search inside files on windows") falls below the floor through an
anti-example.

**Measured.** Sandboxed and verified through the executor, a 500-file tree (~500 KB of
text in 10 folders, 72 files matching, capped at 50), 20 runs: p50 228 ms, p95 321 ms.

**The golden set, version 3** (owner-approved). `neg-12` now expects `fs.search` (dispatch
only). Its replacement negative, `neg-16` ("search the web for the latest python release
notes", from a real "@Web search" request), tests the risk `fs.search` introduces: a web
search must not become a search of the owner's files. The first candidate, "how do I find
the file path of the jdk" (the history's only how-to about finding files), was rejected by
the owner: it passed only by scoring 0.675, under the floor, and the design does not
require refusing it. Version 3: routing 93.0% (53/57), recall@1 95.3% (41/43), false
dispatch 0.0%, refusal 85.7% (12/14).

**Choices made under the standing rules:** both answers from one tool rather than two
capabilities (the twelve holds one `fs.search`); ripgrep's own skip rules rather than
custom ones; three lines per file; a cap that is reported, not hidden.

## `web.fetch_clean` — one page, as the text a person would read

*Spec `capabilities/specs/tools/web_fetch_clean.yaml`; handler
`capabilities/tools/web.py`; check `clean_page_matches_its_summary`.*

A TOOL that fetches one `http`/`https` address with httpx and keeps the main text with
trafilatura (menus, adverts, footers, scripts and styles dropped) as Markdown in the run
folder, the page's title as its heading. Plain-text pages are kept as they are. A PDF is
refused with the capabilities that read one; a page built by scripts in the browser, with
no text in its HTML, is refused as "no main text", never saved empty. trafilatura 2.2.0
(Apache-2.0) was installed from wheels only.

**What leaves the machine is the address**, so it is guarded where it leaves:

- It passes `EgressGate` at the NORMAL ceiling inside the handler, as well as the
  orchestrator's check (`max_sensitivity: NORMAL`): an address with an email or a key in
  it is refused before any connection. `user:password@` addresses never get further.
- **Public addresses only.** The host is resolved and every address it gives must be
  public, on every redirect hop, before that hop is requested: this machine, the local
  network, link-local and cloud-metadata addresses are refused. A resolver can answer
  differently between the check and the connection; that gap is accepted for a tool that
  fetches addresses its owner typed.
- At most 5 MB (declared or streamed) and 5 redirects; timeouts on every step; no cookies.

**From the request.** A new generic source, `url_in_request`, inferred from `format: url`:
one written address (`https://…`, or `www.…`, which gains `https://`); sentence punctuation
is dropped, a bracket that belongs to the address is kept (`…/Sourdough_(bread)`). Two
addresses are a question, none is a question.

**Routing.** A long address dilutes the embedding: typed requests scored 0.717–0.760 (`read
this page <address>`, `give me the article at <address> without the ads`). A trigger
carries them: the request (or a sentence in it) opens with "fetch/grab/scrape", or with
"get/read/save/give me" plus a page word ("the text", "this page"), followed by an address
that is not a PDF, arXiv or a DOI (those are `paper.fetch`'s). It fires on none of the
4,367 imported questions. A looser first form fired on 2, both wrong (a request for the
steps to download something from an address, and a line inside a pasted log), which is why a
sentence may not start at a line break and `fetch(` (code) never matches. 17 hand cases,
all as intended.

**Neither web capability steals the other's requests.** `neg-16` ("search the web for the
latest python release notes") stays refused: it scores 0.531 for `web.fetch_clean` and
0.560 for `fs.search`. **Without either web anti-example it still scores 0.686 and 0.701**,
under the 0.76 floor, so the anti-examples add margin but are not what holds it. "search
online for …", "google …" and "look up … on the internet" all score under 0.70 against
both. A web *search* is not built: nothing in the twelve does it.

**Measured.** Sandboxed and verified through the executor, four public pages of 2,300–7,500
words (the Python docs, a PEP, gnu.org, sqlite.org), five runs each: p50 1,873 ms, p95
2,655 ms, including the sites' own response times; ~0.8 s is importing httpx and
trafilatura. The first real run took 14.2 s: trafilatura's metadata pass hunts for dates
and authors (5.8 s on a 267 KB page) when only the title was used. The title is now read
from the page itself (`og:title`, `<title>`, first `<h1>`). The golden set is unchanged
(version 3: routing 93.0%, recall@1 95.3%, false dispatch 0.0%, refusal 85.7%, 14/14
verified, 0 model calls).

**Choices made under the standing rules:**

- **No contact address in the User-Agent.** Wikipedia refuses any program whose agent
  gives no contact (tested: 403 without, 200 with). A contact would identify the owner to
  every site they fetch, and a made-up one would be dishonest, so vesper sends
  `vesper/<version> (personal page fetcher)` and a 403 says why. The owner can overrule
  this.
- Public addresses only: a page on the local network is more likely private, and its text
  would land in traces that may later reach a hosted model.
- trafilatura's fallback extractors stay on: fast mode gave identical text on the largest
  page for ~15% less time.
- `side_effects: FILESYSTEM_WRITE` (the text is written into the run folder, like
  `pdf.extract_text`) with `requires_network: true`; the gate does not ask, because
  nothing of the owner's changes.
- **Noted for step 6, not built:** the gate's preview lists reads, writes, undo and cost,
  but not what leaves the machine ("sends: the address, to docs.python.org"). That belongs
  with the egress-path work.

## `paper.fetch` — a paper, in the sections it really has

*Spec `capabilities/specs/tools/paper_fetch.yaml`; handler `capabilities/tools/paper.py`;
check `paper_sections_hold`.*

A TOOL (the swap record says why it is not a COMPOSITE): fetch, extract, split, all
deterministic. Choosing which sections to read is a model's job over this output, later.

**Which paper.** An arXiv id (`1706.03762`, `arXiv:1706.03762v5`, the old `hep-th/9901001`
form), an arXiv `abs`/`pdf`/`html` address, or the address of any PDF. arXiv papers come
from `export.arxiv.org`, the host arXiv asks programs to use: title and authors from its
API (parsed with lxml, entities and network off), the PDF from its `pdf` path. Both fetches
go through `web.get`, the one guarded path `web.fetch_clean` also uses (egress gate, public
addresses on every hop, a size cap: 50 MB for a PDF). The PDF and a Markdown file (title,
authors, source, one heading per section) are written to the run folder.

**Why not DOIs or titles.** In the imported history, 9 questions carry an arXiv id and 19
say "arxiv"; **none carries a DOI**. So a DOI is refused with what to give instead, and
resolving publishers' landing pages waits for evidence. Titles are not looked up ("the
attention paper" is a question, never a guess): finding a paper is a search, and no
starter capability searches.

**Sections.** A PDF's own outline (bookmarks) names the sections exactly: each entry is
found on its page (or the next), and where the same words appear twice — a figure
labelled "Multi-Head Attention" above the section of that name — the line that looks like
a heading (bold or larger) wins. Standalone "Abstract"/"References" lines, which outlines
usually leave out, are added. Without an outline, the layout decides: short lines larger
or bolder than the body text, numbered ("3.2 Training") or with a standard name, and
letter-numbered appendices ("A. Proofs") only after the references, so a title such as
"A Survey of …" is never a heading. The result says which (`method`: outline, layout,
none); a paper where neither finds a heading is returned whole, as "Full text". Printed
pieces of one row are joined first: LaTeX sets "3.1" and its title apart, and read
separately the number looked like a page number and was dropped. Ligatures are expanded
("Classification", not "Classiﬁcation").

**The check** holds the result to its two files, without fetching again: the PDF opens with
the pages reported, and the Markdown holds exactly the reported sections — titles, levels,
order, word counts — on pages that exist, in page order.

**From the request.** A new generic source, `paper_in_request`: arXiv addresses and ids,
DOIs (passed on, so the refusal can say what to do) and other addresses. An id inside an
arXiv address counts once, and two versions of one paper are one paper. Two papers are a
question; none is a question.

**Routing.** A trigger in the same shape as `web.fetch_clean`'s: an instruction verb
opening the request or a sentence, then an arXiv reference (an address, `arXiv:<id>`, or
"arxiv" near an id) or **the address of a PDF**. The PDF part settles the one conflict
between the two web capabilities: `get the text of <address>.pdf` scored 0.890 for
`web.fetch_clean` and 0.849 for `paper.fetch` (MULTI_STEP); `web.fetch_clean` refuses PDFs
and its trigger leaves them to `paper.fetch`, which returns any PDF's text. It fires on
none of the 4,367 imported questions; 10 hand cases, all as intended. "find papers on …",
"search arxiv for …" and "summarise this paper" match nothing; "what does the methods
section of arxiv 1706.03762 say" asks (0.772).

**Measured.** Sandboxed and verified through the executor, four arXiv papers (12–16 pages;
two split by outline, two by layout), five runs each, 3 s apart as arXiv asks: 20 of 20
verified, p50 1,102 ms, p95 1,974 ms. A first attempt at the same measurement stopped on a
`ReadTimeout` from `export.arxiv.org`; the same requests then answered in 18–1,545 ms. It
is reported as a failure with its reason, and not retried: the executor never retries a
handler failure. On the ResNet paper (no outline) the layout reader found all 17
sections, including appendices A–C after the references.

**Found while building it, fixed:** vesper's output **crashed when piped or redirected** on
Windows whenever a result held a character cp1252 cannot encode (a paper's "ﬁ", a file
name in another script from `fs.search`) — after the work had run. `vesper` now replaces
such a character with "?" in a pipe; a console is unaffected. This predates step 5.

**Choices made under the standing rules:** arXiv through `export.arxiv.org`, not the faster
`arxiv.org`, because arXiv asks programs to; no DOI or title lookup until the history shows
them; the PDF kept beside the Markdown (the sections are a reading aid, the PDF is the
paper); a new display form, `sections`, so a result reads as an outline.

## Step 5, all four

| Capability | Class | Measured p50 / p95 | Golden set |
|---|---|---|---|
| `fs.organise` | ACTION | 188 / 213 ms | v2: `neg-13` flipped, `neg-15` added |
| `fs.search` | TOOL | 228 / 321 ms | v3: `neg-12` flipped, `neg-16` added |
| `web.fetch_clean` | TOOL | 1,873 / 2,655 ms | unchanged |
| `paper.fetch` | TOOL | 1,102 / 1,974 ms | unchanged |

Golden set version 3, after all four: routing 93.0% (53/57), recall@1 95.3% (41/43), false
dispatch 0.0%, refusal 85.7% (12/14), clarify 5.3%, 14/14 executed and verified, 0 model
calls. The starter twelve now has ten built; `project.scaffold_docs` and `notes.compose`
are Phase 3 composites.
