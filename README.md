# vesper

A personal capability router over deterministic tools, OS actions and a tiered model pool, with learned verification and two self-extension loops.

- **Design:** [`documents/personal-ai-layer-complete-plan.md`](documents/personal-ai-layer-complete-plan.md)
- **Execution plan:** [`documents/vesper-build-plan.md`](documents/vesper-build-plan.md)
- **Environment findings:** [`documents/week0-spike-results.md`](documents/week0-spike-results.md)
- **State of the build:** [`documents/phase-0-1-state-of-the-build.md`](documents/phase-0-1-state-of-the-build.md) — what Phases 0 and 1 shipped, every measurement, and the decisions behind them

**Status:** Phases 0-3 built and on `main` (Phase 2's exit is the owner's real-use test; Phase 3's is the owner's judgement of the golden-set number); nine more tier-1 capabilities and a prompt, a wish list, numbered undo and model comparison added under the owner's written decisions ([the record](documents/capability-expansion.md)). **Phase 4** (ambient and async) is under way on branch `phase-4`: [the running handover](documents/phase-4-state-of-the-build.md).

```powershell
.venv\Scripts\vesper.exe "convert report.pdf to word"
```

resolves the request, fills the parameters from it, runs the tool, verifies the result and records the whole decision — **with no model call anywhere on that path**. `vesper eval` scores it against a hand-verified golden set: routing accuracy 92.7%, false dispatch 0.0% ([the baseline](documents/golden-set-phase-1.md)).

## Setup (Windows)

All dependencies are project-local: Python packages in `.venv/`, standalone programs in `tools/`. Nothing is installed system-wide.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev,tools]"
.venv\Scripts\pre-commit.exe install
```

LibreOffice is unpacked into `tools/libreoffice/` — see the spike results for the verified install steps.

## API keys

Keys live in Windows Credential Manager — never in files, environment variables, or chat. Run these in **PowerShell or the VS Code terminal** (hidden input needs a real console):

```powershell
.venv\Scripts\vesper.exe secrets set gemini_api_key   # paste the key; input is hidden
.venv\Scripts\vesper.exe secrets set groq_api_key
.venv\Scripts\vesper.exe secrets list                 # names only, never values
.venv\Scripts\vesper.exe secrets rm groq_api_key      # asks before deleting
```

## The prompt: just say what you want

```powershell
.venv\Scripts\vesper.exe          # opens the prompt; nothing to type in front of your request
```

```text
vesper ready (19 capabilities, loaded in 0.6 s). Say what you want; :help lists the rest; :exit leaves.
vesper> convert report.pdf to word
vesper> convert it to pdf           "it": the file the last request made (shown before use)
vesper> do the same for notes.md    the last request again, with another file
vesper> set B3 to 45 in budget.xlsx on my desktop
vesper> :why                what vesper decided for the last request, and why
vesper> :undo list          what can be undone, numbered, newest first
vesper> :undo 3             undo the 3rd one, whichever task it was
vesper> :gaps               what you asked for that vesper cannot do yet
```

It is the same request path as typing `vesper "..."`, loaded once, so every request after the first
starts warm. **"It", "that file", "the pdf", "the report" and "do it again"** refer back to what
this session made or used (a one-shot command and the prompt share the session for 30 minutes).
Exactly one file must fit, or vesper asks which; it never guesses a path, and anything that would
change your files shows the file it picked and asks first, every time. Ratings (`:good`, `:bad`), `:ask <question>` (a hosted model, free tier: nothing
private), `:models` and `:compare <question>` work in place.

**A question no tool answers is answered by a model** (Phase 3): `vesper "what is the time
complexity of binary search"` streams the answer from the free-tier model, after the same
sensitivity gate and cost governor as `vesper ask`. An instruction nothing does ("install pandas
for me") is never handed to a model: it is noted on your wish list. `--dry-run` says which it
would be and sends nothing. The same question asked again later (or put another way) is
answered from the earlier answer, instantly, unless it is time-sensitive ("latest", "today",
prices...); `--fresh` asks the model again, and `vesper cache` shows how often a reused answer
was wrong.

**Nothing it cannot do is lost.** A request that no capability handles says so, is noted, and shows
up in the wish list, whether typed as one command or at the prompt (spoken requests will land there
too, from Phase 4):

```powershell
.venv\Scripts\vesper.exe gaps                # most-asked first, with the closest capability and what would satisfy it
.venv\Scripts\vesper.exe gaps --days 14 --json
.venv\Scripts\vesper.exe gaps --export       # a private markdown copy under data/reports/
```

**Undo any task, not just the last.** `vesper undo --list` numbers what can be undone and says what
each did; `vesper undo --nth 4` undoes that one and leaves the later ones alone (and warns when a
later task touched the same files).

**Which model answers you better?** `vesper models` lists them and whether each has a key.
`vesper compare "explain write-ahead logging"` asks each model the same question, shows the answers
blind and in a random order, and records which you pick; `vesper models --results` shows what your
picks say, and `vesper compare --history` shows each past comparison: your question, every answer,
who wrote it and which you picked (`--last N`, 0 for all). Nothing changes the default: that stays a measured decision.

## Doing things

Type what you want. No subcommand, because the request is the point.

```powershell
.venv\Scripts\vesper.exe "convert report.pdf to word"        # relative paths are fine
.venv\Scripts\vesper.exe "extract the text from report.pdf"
.venv\Scripts\vesper.exe --dry-run "bundle this project"     # decide, show, stop
.venv\Scripts\vesper.exe --out . "convert notes.md to docx"  # copy the result here too
```

More things it does, on your say-so (each shows the change first and asks; `vesper undo` puts
back everything except opening a program):

```powershell
& $vesper "create a new folder called Projects on my desktop"
& $vesper "create a text file called notes.txt on my desktop saying buy milk"
& $vesper "open my downloads folder"          # opens things, so it cannot be undone (it says so)
& $vesper "launch excel"
& $vesper "create a new excel file called budget on my desktop"
& $vesper "set B3 to 45 in budget.xlsx on my desktop"     # shows old and new value, asks, undoable
& $vesper "show me A1:C10 of budget.xlsx on my desktop"
& $vesper 'add the line "meeting moved to friday" to report.docx on my desktop'
& $vesper 'replace "colour" with "color" in report.docx on my desktop'   # says how many places
```

**"Make me a presentation about the water cycle"** writes a real deck (Phase 3): a model
composes the slides' text (only the topic leaves the machine), pandoc builds the `.pptx`, and
both are checked before you see it. `--out .` copies it where you are.

**Search, read-only**: "search arxiv for papers about speculative decoding", "search github for
note taking apps", "find embedding models on hugging face", "tell me about pallets/flask on
github", "is BAAI/bge-small-en-v1.5 available as safetensors". Only your search words leave the
machine; nothing is downloaded or cloned.

**"Create skills.md for this project"**, run inside a code project, writes a `README.md`,
`ARCHITECTURE.md` and `skills.md` for it (Phase 3). Only an **outline** leaves the machine
(file paths, top-level names and signatures, first docstring lines, the README's opening; never
code bodies, never credential files), and it asks first. A model drafts the documents and is
held to the outline: a document that names a file the project does not have is sent back.
Then it shows the exact files it will create and **asks again**. It writes new files only: a
document already there is left as it is and listed. `vesper undo` removes what it wrote.

**"Make study notes from arXiv 1706.03762"** (or "teach me <a paper's address>") fetches the
paper and writes Word study notes that teach it: the idea in short, key findings, techniques,
limitations and a glossary, **every claim citing the section it comes from** (a citation of a
section the paper does not have is sent back). The short version prints at once. What leaves
is an extract of the public paper, without its authors' contact lines; the notes say how much
of the paper they were written from.

**"Write a report on time zones as a Word document"** writes a Word file: a model composes it
(only the topic leaves the machine), pandoc builds it, and both are checked. It never makes up
your own figures: where a document needs your data, it says `[to fill in: ...]` and tells you how
many such places there are. Without "Word" or ".docx" in the request, you get the answer as text.

Seven tools work on text and files: `doc.convert`, `pdf.extract_text`, `docx.create_from_markdown`,
`pptx.create_from_markdown` (markdown text to a slide deck, one slide per heading, checked against
the markdown), `text.diff_and_merge`, `code.context_bundle` and `env.diagnose_error` — paste a
terminal error at that last one and it reads *this machine* to tell you what is wrong.

It asks rather than guesses. A file the request names that is not on disk, a request
that offers two target formats, or two capabilities that score too closely all come
back as a question. Results are written under `data/runs/` and reported by path;
`--out` copies them where you ask and never overwrites.

```powershell
.venv\Scripts\vesper.exe capabilities list          # what it can do
.venv\Scripts\vesper.exe capabilities match "..."   # why it chose that, scores and all
.venv\Scripts\vesper.exe eval                       # the golden-set score
```

## Asking a model

```powershell
.venv\Scripts\vesper.exe ask what is write-ahead logging   # answer streams; summary line on stderr
.venv\Scripts\vesper.exe ask --provider groq "..."          # one provider, no fallback
Get-Content notes.txt | .venv\Scripts\vesper.exe ask        # question from a pipe
.venv\Scripts\vesper.exe rate good                          # or: rate bad [--trace <id>]
```

Every model call passes a cost governor first ($20 a month, $0.15 a request; both providers are
free tiers today, so it has nothing to refuse yet). `vesper cost` shows this month's spend
against the budget, by tier, model and day.

Your online providers are **free tiers**: Google may use what you send and humans may review it.
So vesper never sends them anything it rates personal: credentials, card/Aadhaar/PAN/SSN numbers,
email addresses, phone numbers, and private matters about you or your family (health, money,
legal, relationships, identity). **Those questions are answered by the local model on this
computer instead**, and nothing leaves it. Every question is logged to `data/traces.sqlite` on
this machine.

### The local model

vesper tries three models in order: Gemini, then Groq, then **Qwen3.5-2B on this computer**
(`models/qwen3.5-gguf-local/`, run by llama.cpp from `tools/llama.cpp/`). The local one loads only
when a request needs it (both online models failed, or the request is personal) and unloads
after 10 idle minutes. It is kept within strict limits so the computer never runs short:

- it uses the Q4_K_M file on the GPU when that fits in 80% of the GPU's memory with 256 MiB to
  spare; otherwise the smaller IQ3_M file; otherwise the CPU; never if less than 1.5 GB of RAM
  would be left;
- while it runs it is stopped at once if the GPU's memory passes 92%, the GPU reaches 87 C, or
  free RAM falls under 1 GB, and the next start uses the smaller option;
- Windows caps its memory and ends it if vesper closes or crashes.

It answers questions and replies, but **never chooses an action on its own**: measured, it picks
the wrong capability far more often than Gemini does, so anything it would do is left to vesper's
rules and asked about first.

```powershell
.venv\Scripts\vesper.exe models                                  # the order, and what the local model would load now
.venv\Scripts\vesper.exe ask --provider local "..."              # ask the local model directly
.venv\Scripts\vesper.exe compare --with gemini --with local "..." # judge its answers against Gemini's, blind
```

The very first time it runs on the GPU, the graphics driver prepares the model's code for this
card, which takes about four minutes once; after that it starts in about 7 seconds.

## Importing past chats

Put the claude.ai data export in `exported_data/claude/` (gitignored), then:

```powershell
.venv\Scripts\vesper.exe import claude --dry-run   # counts only, writes nothing
.venv\Scripts\vesper.exe import claude             # import + embed on this machine
```

Then see what you actually ask for:

```powershell
.venv\Scripts\vesper.exe analyze tasks   # counts on screen; keywords + examples in a private report
```

The private report is written to `data/reports/` and never committed.

Everything stays local: the embedding model (bge-small-en-v1.5, 127 MB, downloaded once to `tools/models/` and hash-verified) runs on the CPU. Only counts are printed. Re-running is safe — nothing is imported twice.

## Why did it do that?

Every request is recorded with the decision behind it, and `vesper trace` reads it back. Every
number it prints is a stored column; nothing is re-run to explain it.

```powershell
.venv\Scripts\vesper.exe trace                        # the last 20 requests
.venv\Scripts\vesper.exe trace 8f3a2b                 # one decision: triage, candidates and scores, thresholds, route, gate, checks, cost
.venv\Scripts\vesper.exe trace 8f3a2b --no-text       # the same without your words or paths
.venv\Scripts\vesper.exe trace --failures --last 7d   # what failed, and the checks that said so
.venv\Scripts\vesper.exe trace --stats --last 30d     # per capability: uses, verified, p50/p95, asked, undone
.venv\Scripts\vesper.exe replay --last 30d            # which past decisions today's code would change (runs nothing)
```

At the prompt, `:why` explains the request you just made.

## Your own files (Phase 5, being built)

vesper can index folders you choose so it can search them later. **Nothing is indexed until you
add a folder**, and some things are never read whatever you add: vesper's own private folders,
anything a `.gitignore` ignores, files named like credentials (`.env`, keys), cloud placeholders
that are not on this disk, and hidden or build folders. Card numbers and similar identifiers are
masked and secrets redacted before anything is stored; the index is encrypted with the trace
store's key when the trace store is.

```powershell
.venv\Scripts\vesper.exe corpus preview D:\notes   # what it would read (counts; opens nothing)
.venv\Scripts\vesper.exe corpus add D:\notes       # add it (--local-only: never sent to a hosted model)
.venv\Scripts\vesper.exe corpus exclude D:\notes\private   # never read this
.venv\Scripts\vesper.exe corpus index      # index what changed (mtime, then content hash)
.venv\Scripts\vesper.exe corpus            # sources and totals
.venv\Scripts\vesper.exe corpus remove D:\notes    # take it out again
```

Indexing is about 11 chunks a second on this laptop's CPU (a 3,700-chunk folder took six minutes
the first time and 50 ms the next). `vesper "reindex my files"` and the `corpus.nightly_reindex`
trigger run the same incremental update.

Then ask about them, the way you would ask a colleague: `vesper "what did I decide about the
cache threshold in vesper"`. When your files have something close to the question, the answer
is written from excerpts of them and cites each one (file, heading, page); if they turn out not
to hold it, you get an ordinary answer. Text from a folder you marked `--local-only`, or anything
personal, is only ever shown to the local model. Saying "in my notes" or "my files" always looks.
`vesper trace` shows which excerpts were used and why (a FILES block).

`vesper corpus add --library` also makes searchable what you asked vesper to make: papers it
fetched, study notes it wrote, documents and decks it drafted (kept with the request that made
them: `vesper forget` of that request removes them too).

Ask about a picture: `vesper "what does the error in screenshot.png say"`. It asks before
sending the image (vesper cannot check what a picture shows, and it goes to Google's free
tier), answers in words, and never clicks or types anything because of it.

Some windows show no control vesper can name (a canvas, a game, a remote desktop). `vesper ocr
enable windows` lets it read such a window's text with Windows' own OCR (offline, nothing
downloaded), so "can you see the screen" gets an answer there too. It is off until you turn it
on, and vesper never clicks or types anything because of what it read that way.

Tell it things to keep: `vesper "remember that I prefer short answers"`. Only an explicit
"remember that" is kept, and later answers use it when it is relevant. `vesper memory` lists
what is kept; `vesper memory forget N` removes one. It never keeps a card or ID number.

Your calendar, read-only: export it as an `.ics` file, `vesper calendar add FILE`, then ask
"what's on my calendar today" (or tomorrow, this week, or a day by name). vesper only reads it.

Offline, vesper notices on its own (or add `--offline`): anything that needs the network is not
offered, and questions go to the local model only.

## Triggers: vesper acting on events

A trigger watches for something (a new file in a folder, a time of day, a webhook from an editor)
and says what vesper would do about it. **Every trigger ships disabled and NOTIFY_ONLY**: it
notifies, and changes nothing, until you enable it and later promote it on its record.

```powershell
.venv\Scripts\vesper.exe triggers                     # every trigger, its state and last run
.venv\Scripts\vesper.exe triggers dry-run health.weekly   # what it would do, now, as a dry run
.venv\Scripts\vesper.exe triggers enable project.docs_stale --path C:\code\myproject
.venv\Scripts\vesper.exe triggers pause               # the kill switch: nothing fires
.venv\Scripts\vesper.exe triggers run                 # run the enabled ones here until Ctrl+C
```

**The Phase 4 exit, in one trigger**: `downloads.new_pdf` catalogues a new PDF in your Downloads
(title, pages, text, content hash) and renames it to its title, journalled so `vesper undo` puts
the old name back. It starts disabled and NOTIFY_ONLY: enable it with `vesper triggers enable
downloads.new_pdf`, watch what it says it would do, and promote it once its record justifies it.
By hand: `vesper "rename paper.pdf to its title"`.

Enabled triggers also run while the prompt is open. `vesper trace` explains a triggered request
exactly as a typed one (its entry point is `trigger:<id>`).

## Long work runs as a job

Anything that takes longer than its capability's threshold (downloads, clones, indexing: nothing
built before Phase 4 is slow enough) is confirmed first and then queued. At the prompt it runs in
the background and a Windows notification says when it is done; a one-shot command waits for it
and shows progress (Ctrl+C stops it). A job interrupted by a crash or a shutdown is picked up again
the next time vesper starts.

Downloading a public Hugging Face model is one: `vesper "download BAAI/bge-small-en-v1.5 from
hugging face"` fetches its safetensors weights and config files at one exact commit, checks every
file's hash, and never fetches pickle weights or code. `vesper models install <trace>` checks them
again and places them under `tools/models/`; nothing loads or runs them.

Cloning is another: `vesper "clone psf/requests into my documents"` shows the repository, its
size and the exact new folder, asks, clones in the background into vesper's own folder, and only
then moves the finished clone into place. `vesper undo` takes it back. Nothing in the repository
is ever run or installed.

```powershell
.venv\Scripts\vesper.exe jobs              # recent jobs: state, progress, trace id
.venv\Scripts\vesper.exe jobs --watch      # refreshed until nothing is running
.venv\Scripts\vesper.exe jobs cancel 3f2a  # stop one
.venv\Scripts\vesper.exe jobs work         # run what is queued, then stop
```

## Speak to it

`vesper voice` is a conversation. Say "hey vesper" **once**; vesper says "Yes?" and keeps
listening. Or say it all in one breath: "vesper, open excel". Then say what you want, one thing
after another, in your own words, even while earlier things
are still running: tasks run side by side, and vesper tells you what it did. One sentence can
hold several tasks ("open excel and select a blank workbook", "before you open word, download
the report"): vesper splits them and does them in order. Say "wait" to hold the newest task,
"continue" to release it, "cancel" to drop it, "what are you doing" for a report, and "go to
sleep" when you are done (two quiet minutes do the same); add "all" to mean every task. A small
pill in the bottom-right corner shows whether vesper is listening, what it is working on, and the
app in front; it never takes the focus from your app.

Every spoken request does exactly what the same typed request does: the same gates, the same
trace (entry point `voice`). Everything runs on this machine, and **the audio is never stored or
sent**: only the transcribed words reach the trace. If vesper is unsure what it heard, it reads
it back first. Anything that would act (open an app, press or type in one, change files) is read
back with "Go ahead?": answer yes or no. **Anything irreversible or that always asks (deleting,
publishing) is never confirmed by a spoken yes**: vesper declines it and you type it at the
prompt. Nothing listens unless `vesper voice` is running.

**You do not need exact commands.** When vesper's fast rules do not recognise a request, a model
reads it and decides: run one of vesper's tools ("find a research paper about attention is all
you need" searches arXiv), answer a question, act in the app in front, or simply reply ("okay",
"thanks" start nothing). Typed requests get the same understanding.

**Inside any app**, vesper reads the window the way a screen reader does (the names of its
buttons, tabs, items and fields, through Windows UI Automation; never screenshots) and acts on
what you mean: "select a workspace" on Excel's start screen clicks Blank workbook; "go to the
insert tab", "type hello world", "press enter"; "can you see the screen" describes it. Every
action is shown and asked about first. Typing refuses when the cursor is on a button or a tab
rather than in a field. vesper cannot take a click or typing back: the app's own undo can.
**What leaves your computer** for this: the request's words and, when it is about the app in
front, that window's title and its controls' names (Excel's start screen lists your recent
files), sent to the free Gemini or Groq models, through vesper's privacy gate; nothing rated
personal is sent.

```powershell
.venv\Scripts\pip.exe install -e ".[voice,desktop]"  # speech, and acting inside apps
.venv\Scripts\vesper.exe voice setup          # the pinned speech-to-text model, once (145 MB)
.venv\Scripts\vesper.exe voice check          # every pinned model file, and a microphone
.venv\Scripts\vesper.exe voice tune           # measure your wake word and room, once
.venv\Scripts\vesper.exe voice                # the conversation, until Ctrl+C
.venv\Scripts\vesper.exe voice --single       # the wake word before every request
.venv\Scripts\vesper.exe voice --no-spotting  # wake only on the wake-word model
.venv\Scripts\vesper.exe voice bench          # how spoken golden requests route (synthetic)
```

If "hey vesper" is hard to trigger, run `vesper voice tune`: it listens to your room for six
seconds and to your wake word five times, and sets how easily vesper wakes and how quietly you
may speak (saved in `data/voice/settings.json`).

The wake-word models are placed by hand in `tools/models/wakeword/` (`SOURCE.txt` there lists
each file's hash); every model file is checked against its pinned hash before it is loaded.

## Keep it in the tray

`vesper tray` keeps one warm vesper in the notification area: the job workers, your enabled
triggers, a prompt window, and voice when you switch it on. Left-click the icon for the prompt
window; right-click for the menu (pause or resume triggers, start or stop listening, quit). The
window takes a request like the prompt does, and asks its questions in the window.

The hotkey **Ctrl+Alt+Space** opens the window on what you copied: it shows the first line
(passwords and keys masked) and includes it after your words only while its box is ticked. The
clipboard is read when you press the key, never watched. The hotkey is a trigger you enable, and
only the tray registers it:

```powershell
.venv\Scripts\vesper.exe triggers enable hotkey.clipboard_prompt
.venv\Scripts\vesper.exe tray                    # the icon; Quit in its menu, or Ctrl+C
.venv\Scripts\vesper.exe tray --startup-command  # how to start it at sign-in (you add it)
```

## Post to Bluesky

One platform, one post at a time, and only after you say yes to the exact words:
`vesper "post to bluesky: finished the tray today"`, or put the words in double quotes. vesper
shows the text and your handle and asks every time; `--yes`, triggers and a spoken yes can never
post. A post that would publish an identifier, a key or something personal is refused before
anything is asked. vesper cannot take a post back; delete it on Bluesky if you need to.

Use an **app password** (Bluesky: Settings, Privacy and security, App passwords), never your
account password:

```powershell
.venv\Scripts\vesper.exe secrets set bluesky_handle         # yourname.bsky.social
.venv\Scripts\vesper.exe secrets set bluesky_app_password   # asked for, never shown
```

## Everyday commands

```powershell
.venv\Scripts\vesper.exe --version     # the CLI
.venv\Scripts\python.exe -m pytest     # tests
.venv\Scripts\ruff.exe check .         # lint (includes the guardrail bans)
.venv\Scripts\pre-commit.exe run --all-files
```

## Is it working, and is it worth it? (Phase 6)

```powershell
.venv\Scripts\vesper.exe eval                   # the golden set (and your held-out slice, in aggregate)
.venv\Scripts\vesper.exe eval --history         # every recorded score, oldest first
.venv\Scripts\vesper.exe holdout label          # you, at your terminal: label the held-out slice
.venv\Scripts\vesper.exe health                 # does every capability still work here?
.venv\Scripts\vesper.exe health --list          # what is set aside, and why
.venv\Scripts\vesper.exe metrics                # tool coverage %: how much needs no model at all
```

`vesper health` runs every capability's smoke test on committed fixtures (nothing is sent; an
action only touches scratch copies) and sets aside what no longer works, so vesper says so
instead of failing. `vesper metrics` counts only: how many of your requests were handled with no
model call, what the rest became, and what your ratings, re-asks and undos say.

## Layout

Python code lives in `src/vesper/`, following section 37 of the plan. Only the folders the current phase needs exist.

| Path | Holds | In git |
|---|---|---|
| `src/vesper/` | Application code | yes |
| `tests/` | Tests | yes |
| `documents/` | Plans and findings | yes |
| `.claude/skills/` | Guardrails and build skills | yes |
| `data/` | Live data — local disk only, never cloud-synced | **no** |
| `exported_data/` | Private chat-history exports | **no** |
| `tools/` | Local programs (LibreOffice) | **no** |
| `.venv/` | Python environment | **no** |
