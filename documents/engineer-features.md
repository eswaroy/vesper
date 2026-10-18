# The engineer features: record and handover

Branch `engineer-features`, created 2026-10-16 from `jarvis-features` at `f8ea11a` (PR #44, not
yet merged). The owner's request, after the recommendations for an assistant made for an AI
engineer: build every one, in the recommended order, "very effectively and accurately"; "they all
need to work perfectly (they should not create any problem between features)".

| # | Feature | State |
|---|---|---|
| 0 | Remove the plaintext snapshots | the owner's: it needs their recovery file and passphrase (below) |
| 1 | Training runs on Kaggle | built (section 1) |
| 3 | Hand coding work to coding agents | built (section 3) |
| 2 | Research radar | built (section 2) |
| 4 | GitHub watcher | built (section 4) |
| 6 | MCP in both directions | built (section 6) |
| 7 | Project memory | built (section 7) |
| 5 | Evaluation for the owner's LLM apps | built (section 5) |
| 8 | Dataset and model toolbox | built (section 8) |
| 9 | Deeper Google | built (section 9) |
| 10 | vesper writes its own tools | built (section 10) |
| 11 | Training vesper's own small models | the capture is built (section 11); the training waits for the data and the owner's decisions |
| 12 | Reach it from the phone | built, off until the owner switches it on (section 12) |

**Step 0, the plaintext snapshots, is the owner's.** `vesper store status` lists five plaintext
snapshots from September (the history from before encryption). `vesper store cleanup-plaintext
--from <recovery file>` removes them (to the Recycle Bin) only after the encrypted store opens and
the recovery file restores the key again, which asks for the file's passphrase at a terminal. vesper
never knows the passphrase and does not record where the recovery file was saved, so it cannot be
run for the owner.

**Shared across the features (built with feature 1):** every store a request writes to now
registers in `safety/derived.py`, and `vesper forget` and `vesper purge` reach each one through
it, with no new parameter per store; a tool that writes a sentence to be said (`said`) is now
heard in voice (`core/voice.spoken_result`), which the views of 2026-10-11 (jobs, wish list,
briefing, models, triggers) also gain.

Measurements are from this laptop (i7-1195G7, 4 cores, 16 GB, Windows 11). Where it says "on
battery" the laptop throttles.

---

## 1. Training runs on Kaggle (`kaggle.run`, `kaggle.status`, `kaggle.quota`)

### 1.1 What it does

| Capability | Class | Asked as | What happens |
|---|---|---|---|
| `kaggle.run` | ACTION, CONFIRM | "train D:\work\finetune.ipynb on kaggle with a T4" | the notebook or script starts privately on the owner's Kaggle account, on the GPU asked for (Kaggle's default GPU, a T4, a P100, or the CPU) |
| `kaggle.status` | TOOL | "how's my training run doing?", "is my kaggle job done?" | the run's state, how long it has run, and what its log says about the loss |
| `kaggle.quota` | TOOL | "how much GPU time do I have left on Kaggle?" | this week's GPU hours used, allowed and left, and when they refresh: Kaggle's own number |

And the **run alarm** (`core/alarms.KaggleRunAlarm`, in every front door through
`alarms.start_alarms`): while a run vesper started is still going it asks Kaggle every 2 minutes,
and says once, by notification, voice and a page notice, when the run ends ("Your Kaggle run
finetune finished after 1 h 12 min. The training loss went from 2.31 to 0.84, still improving.")
or when its loss goes NaN while it runs (its log at most every 10 minutes). With no run going it
asks Kaggle nothing. `vesper kaggle` lists the runs vesper started (no network); `vesper kaggle
alerts on|off [--voice on|off]`. The morning briefing says which runs ended in the last day and
how many are still going.

**Reading a log** (`core/trainlog.py`, rules, no model): the Hugging Face Trainer's dict lines
(its closing summary, an average, is left out), Keras's `loss: ... - val_loss: ...` lines and
plain prints (`loss=0.12`, `train_loss 0.12`, `val loss: 0.2`), with the epoch and step on the same
line. One verdict: improving, a plateau (the last 30% of the losses did not beat the best before
them by 1%), diverging (the last losses 1.5 times the best and rising), NaN (with its line), or too
few to say.

### 1.2 How it talks to Kaggle, and what leaves

Kaggle's own API as its official client calls it, read from the `kagglesdk` package's source
(0.1.37, downloaded as a wheel and read as text, never run): one JSON `POST` per call to
`https://api.kaggle.com/v1/kernels.KernelsApiService/<Method>` (`SaveKernel`,
`GetKernelSessionStatus`, `ListKernelSessionOutput`, `GetAcceleratorQuotaStatistics`), through
`web.request_json`: the address and every string of the body pass the egress gate at NORMAL, the
public-host check runs, no redirect is followed, the answer is capped. The `kaggle` package is not
used (its own HTTP stack). Sign-in: `vesper secrets set kaggle_username` and `vesper secrets set
kaggle_key`; the key is the legacy one from `kaggle.json` (32 hex characters, sent as HTTP Basic
with the username, as the client does) or one of Kaggle's newer API tokens (sent as a Bearer).

**Before anything leaves**, the plan refuses:
- a notebook holding a key, a password or anything else above NORMAL. The gate reads the code as
  written (inside the notebook's JSON a quote is escaped and `HF_TOKEN = "..."` would not read as an
  assignment: found by this feature's own test). The refusal names the kind and says to use
  Kaggle's own Secrets;
- a public notebook (`is_private: false` in its metadata): publishing is the owner's own act;
- a notebook whose id is not under the owner's account, a file that is not `.ipynb`/`.py`, over
  2 MB, not a full path or not there;
- a GPU run with under half an hour of GPU left this week (the CPU still runs).

A notebook's outputs are emptied and its cells joined exactly as Kaggle's client does before it
pushes, and a `kernel-metadata.json` beside it (Kaggle's own format) gives the id, title, data
sources and internet setting. The gate shows what starts, where, on what, and the quota left:
"run finetune.ipynb (2 cells) privately on Kaggle as ada/finetune on a T4 GPU, internet on; 22.55
GPU hours left this week". A run cannot be taken back by vesper (it uses quota); the gate says so
and that its page on Kaggle can stop it.

**Output files are listed, not downloaded.** Kaggle hands each one as a signed storage address,
and vesper's egress rules refuse a signed address everywhere but Hugging Face's own CDN (the
owner's decision of 2026-09-27; a second exception is the owner's decision too). The run's page
has the files.

**Found and fixed on the way:** the redactor did not know a bare Hugging Face token
(`login("hf_...")` read as NORMAL). It now knows Hugging Face (`hf_`), Replicate (`r8_`) and GitHub
fine-grained (`github_pat_`) tokens by their prefixes, each with its redaction test: detection only
widens.

### 1.3 Where it is kept

`data/kaggle/runs.sqlite` (`memory/kaggleruns.py`): one row per run vesper started (owner, slug,
version, title, the file's name, the accelerator, its page, when it started, the last status read,
Kaggle's failure message's first line), encrypted with the trace store's key when the trace store
is. Never the code. An end is claimed by one conditional UPDATE, so two front doors say it once.
`vesper forget` of the request that started a run removes its row (`run_id` in the result), through
`safety/derived.py`. One content-free trace row per alert (`maintenance.kaggle_alert`: how it ended
and the loss's verdict, never the run's name or log).

### 1.4 Measured (on battery, against a recorded Kaggle)

| What | p50 | p95 |
|---|---|---|
| `kaggle.run`: plan, start and both checks through the executor | 16.8 ms | 20.7 ms |
| `kaggle.status`: handler and checks (a 500-line log) | 18.1 ms | 21.4 ms |
| `kaggle.quota`: handler and checks | 2.7 ms | 3.8 ms |
| Reading a 500-line log | 2.1 ms | 3.8 ms |
| The run alarm's look with no run going (Kaggle asked 0 times) | 3.6 ms | 5.2 ms |

Not live: the owner has not stored a Kaggle sign-in, so nothing was sent to Kaggle. Live, each call
is one round trip to api.kaggle.com, and a run's time is Kaggle's.

**Routing (golden set v43):** eight dispatch entries (kgl, kgs, kgq) and five boundaries
(neg-226..230: how to run a notebook, a job interview, a model's memory, a Kaggle dataset, training
on the laptop): 467 entries, routing 92.3%, false dispatch 0.0%, 0 wrong. Replay of the owner's
last 30 days (counts only): 0 of 475 decisions change.

### 1.5 Open

- **The owner's sign-in.** `vesper secrets set kaggle_username` and `vesper secrets set kaggle_key`
  (kaggle.com > Settings > API: an API token, or the key in kaggle.json); then a first live run.
- **Downloading outputs** needs a decision on Kaggle's signed storage addresses.
- **Stopping a run** from vesper: Kaggle's `CancelKernelSession` needs the session's id, which the
  save answer does not carry; the run's page stops it.
- **T4 x2 and TPU** shapes are not offered: their exact names are not in Kaggle's client.

### 1.6 Tests

`tests/test_kaggle.py` (60): the log reader (the Trainer's lines and its summary left out, Keras,
plain prints, Kaggle's JSON log, each verdict, NaN with its line), the word readers (a run, a status
with whose run it is, the quota, the accelerator), the calls (Kaggle's own address and method, the
legacy key as Basic, a token as Bearer, no sign-in, a refused sign-in), the plan (outputs emptied
and cells joined, metadata used, a public notebook and another account's refused, a key never
leaving, wrong files, too little GPU, a script), starting (once, recorded; a refusal starts
nothing), the status (latest or named, a failure's message, no run yet), the three checks, the
alarm (nothing asked while no run goes, an end said once with its loss, two front doors, NaN once,
switched off or signed out, a private title never said), forget, the briefing, the command, and the
spoken answer.

---

## 3. Hand coding work to a coding agent (`code.delegate`, `code.agent_result`, `code.apply_agent_changes`)

### 3.1 What it does

| Capability | Class | Asked as | What happens |
|---|---|---|---|
| `code.delegate` | ACTION, CONFIRM, a job | "have claude code add retry logic to the http client in D:\code\vesper" | after the gate, the owner's Claude Code works on a copy of the repository's last commit, in vesper's own folder; its changes are read and kept as a patch |
| `code.agent_result` | TOOL | "what did the coding agent change?", "is claude code done yet?" | the task, its state, the files changed with their lines added and removed, the agent's own summary, and where the patch is |
| `code.apply_agent_changes` | ACTION, CONFIRM, reversible | "apply the coding agent's changes" | each change written into the owner's repository through the undo journal; `vesper undo` takes them all back |

**The words** (`core/agentwords.py`, rules): the agent must be named (Claude Code, the coding
agent, a coding agent; a bare "claude" only with a coding word in the task), then given work:
`have/ask/get/tell/let <agent> (to) <task>` or `delegate/hand off <task> to <agent>`; `in
<folder>` names the repository and is never part of the task. Asking what it did and taking its
changes have their own readers (`agent_result_in_request`, `agent_apply_in_request`), so "apply
the patch" or "what did I change" reach neither.

### 3.2 The plan, and what the agent may do

The plan reads only: the folder must be in a git repository with a commit (its top is used); the
task's words pass the egress gate at NORMAL, since they go to Anthropic; Claude Code must be where
vesper looks for it (`KNOWN_BINARIES["claude_code"]`, the native installer's
`%USERPROFILE%\.local\bin\claude.exe`); the tracked files may total 500 MB. **The repository is
scanned for keys** (`core/reposcan.py`): the files git tracks (never what it ignores, so `.env`
files kept out of git are never read), each line holding a key's prefix or a word a secret is
named by checked with the redactor's own patterns; an assignment counts only when its value looks
like a secret (at least 10 characters, two kinds of character, entropy 3 bits or more, not a name,
not code). Any finding outside test and example files makes the gate ask every time, listing each
one as `path:line: looks like <kind>`, never the value (the new `always_ask` on a planned change:
`confirm.decide` treats it as ALWAYS_CONFIRM, so `--yes` cannot cover it). On vesper's own
repository: 20 findings, all in tests, so none asks. The gate also says how many uncommitted
changes are left out: the agent gets the last commit.

**The run, as a job.** That one commit is fetched shallow into a bare git folder in vesper's own
work folder, **outside vesper's folder** (`%LOCALAPPDATA%\vesper\agents\<trace id>\git`), and
checked out beside it into a plain folder with no git folder in it (`...\repo`). Claude Code, the
owner's own installation under their own plan, then works there headless:

- `--tools Read,Edit,Write,Glob,Grep,NotebookEdit`: reading and editing files and nothing else. No
  shell, no commands, no web: nothing it writes is ever run (invariant 7);
- `--permission-mode acceptEdits`: edits inside the copy; anything that would need a yes is
  refused, since no one is there to say it;
- `--settings`: every hook off (`disableAllHooks`; the owner's own hooks too, since a hook such as
  "run the tests after an edit" would run what the agent wrote), and vesper's own folder and the
  copy's git folder denied to it, read or written;
- `--setting-sources user`, `--strict-mcp-config`, `--disable-slash-commands`,
  `--no-session-persistence`: no repository settings, no MCP server, no skills, nothing kept;
- vesper's own instructions appended (`RULES`): it is working for vesper in a copy; read the
  repository's CLAUDE.md first; keep the change focused; end with a summary;
- 30 minutes at most (`AGENT_TIMEOUT_S`); the job's cancel stops it and what it started; a Windows
  job object ends it if vesper ends.

**Checked in Claude Code 2.1.92's own code** (read from its binary as text, never run):

- CLAUDE.md files in the folders above the working folder load only when the `projectSettings`
  source is on. With `--setting-sources user` vesper's own CLAUDE.md is never loaded. Neither is
  the repository's, which is why the agent is told to read it.
- A read outside the working folder is "ask", so headless it is refused. The one exception is a
  rule in the owner's own user settings that allows it: hence the explicit deny rules, and a copy
  outside vesper's folder so that vesper's whole folder can be denied.
- `disableAllHooks` in the settings passed with `--settings` leaves only an organisation's managed
  hooks.
- On Windows a rule names a path as `//c/Users/...`.

**After it ends**, the work is not read at all if the agent made a git folder anywhere in the copy
(a nested repository's settings could make git run a program when it looks there) or if the git
folder's settings changed (`config`, `commondir`, `info/attributes`, `info/exclude`, alternates).
Otherwise git reads the changes from the git folder beside the copy (`add --all`, then `diff
--cached` with external diffs and text conversion off): the files changed with their lines, the
patch kept in `data/agents/<trace id>/changes.patch` (up to 20 MB), and the agent's own summary and
cost (Claude Code's own `total_cost_usd`). A job tried again after vesper stopped mid-run never
starts a second agent: it closes the earlier record as failed and says to ask again.

**What leaves:** the task and whatever the agent reads from the copy, to Anthropic, through the
owner's Claude Code under their plan; the gate's `sends` line says so (`api.anthropic.com`).

### 3.3 Taking the changes

Only a finished hand-over's changes, and only when the copy is still there. Each changed file is
written into the owner's repository through the undo journal (`overwrite`, `create_file`,
`make_dir`, `trash`), and only when the owner's file is still what the agent started from:
compared with line endings set aside for text, byte for byte for a binary file. A file the owner
changed since is a conflict, and nothing at all is written. Text is written in the owner's line
endings (a CRLF checkout stays CRLF); a binary file as the agent left it. Never written:

- anything in vesper's own folder (vesper does not change its own code; its patch is the owner's
  to apply);
- files Windows runs (`.ps1`, `.bat`, `.exe` ...): listed, and left for the owner;
- `.git`, and anything outside the repository.

Each file's hash is checked again just before it is written.

### 3.4 Where it is kept

`data/agents/agents.sqlite` (`memory/agentruns.py`, encrypted with the trace store's key when the
trace store is): one row per hand-over (the repository, the commit, the task, where the copy is,
its state, the agent's summary, the files with their lines, the cost, the times, the request's
trace id). `vesper forget` of the request removes its row and sends its copy and patch to the
Recycle Bin: `safety/derived.py`'s stores now get forget's own `trash`, and only folders inside
vesper's own agent folders are ever named, whatever a row says. `vesper purge` prunes copies after
90 days, as it does run folders.

### 3.5 Measured (on AC, with a stand-in agent)

| What | p50 | p95 |
|---|---|---|
| The plan on vesper's own repository (663 tracked files scanned for keys) | 649 ms | 682 ms |
| The plan on a 41-file repository | 169 ms | 185 ms |
| The run without the agent's own time: 41 files | 554 ms | 584 ms |
| The run without the agent's own time: vesper's repository (5 runs) | 6.6 s | 7.8 s |
| `code.agent_result` | 1.9 ms | 2.1 ms |
| `code.apply_agent_changes`: plan (git reads each base file) | 46.5 ms | 52.0 ms |
| `code.apply_agent_changes`: apply through the journal | 12.6 ms | 14.1 ms |

On battery the first build took 21 s per hand-over of vesper's repository before the agent began.
16 s of that was the full clone copying 3,745 object files and writing them out, so the copy is
now one commit fetched shallow. Measured on battery, that step fell from 16.9 s to 4.3 s.

**Not live:** a real hand-over spends the owner's Claude plan, so Claude Code was never started.
The first live hand-over is the owner's, and it is also the live test of the permission rules.

**Routing (golden set v44):** six dispatch entries (cdg-01..03, cdr-01..02, cda-01) and three
boundaries (neg-231..233: how to install Claude Code, a fix with no agent named, a question to
"claude" that is not code): 476 entries, routing 92.4%, false dispatch 0.0%, 0 wrong. neg-233 ("ask
claude what the capital of peru is") goes to the wish list: vesper has no Claude model (no paid
frontier, the owner's decision), and what the entry guards is that it never reaches the coding
agent. Replay of the owner's last 30 days (counts only): 0 of 475 decisions change.

### 3.6 Open

- **The owner's first live hand-over.** It spends their Claude plan; the time an agent takes and
  the deny rules on this machine are measured there.
- **Running the agent's tests** waits for the Docker sandbox (feature 10): nothing it wrote is run
  before then.
- **Other agents** (Codex, Aider) are not built; the words name Claude Code or "the coding agent".
- "keep claude code's work" scores 0.688 and is not offered; "apply the coding agent's changes" is.

### 3.7 Tests

`tests/test_codeagent.py` (49) covers:

- the words: an agent named, a task, a folder never part of the task;
- the key scan: tracked files only, test files marked, values never kept, names and code are not
  secrets;
- the plan: its commit, uncommitted changes said, keys outside tests always asking, a personal
  task refused, no Claude Code, no repository;
- the run:
  - the exact command line and settings;
  - a copy outside vesper's folder with no git folder in it;
  - the owner's repository untouched;
  - a git folder made in the copy, and git settings changed, both refused;
  - a failure said;
  - a stop ending the job;
  - a job tried again starting no second agent;
  - the real runner reading an answer and a stop ending its process;
- what it did;
- taking its changes: through the journal and undone, line endings, a binary file byte for byte, a
  conflict, files Windows runs left out, vesper's own folder refused;
- the checks;
- forget sending the copy and patch to the Recycle Bin, and never reaching outside vesper's agent
  folders.

`tests/test_retention.py` adds purge pruning old copies.

---

## 2. The research radar (`research.digest`, `.follow`, `.unfollow`, `.topics`; `arxiv.search` 1.2.0)

### 2.1 What it does

| Capability | Class | Asked as | What happens |
|---|---|---|---|
| `research.follow` | TOOL, AUTO | "follow papers on speculative decoding", "watch releases of vllm-project/vllm" | a topic, or a repository's releases, is kept in vesper's own store and said back |
| `research.unfollow` | TOOL, AUTO | "stop following papers on speculative decoding", "unfollow diffusion research" | the follow named exactly, else the only one holding all the words said; two or none is a question |
| `research.topics` | TOOL, AUTO | "what research topics do I follow", "what's on my research radar" | what is followed, and when the last digest was given |
| `research.digest` | TOOL, NETWORK, AUTO | "what's new in my research areas", "research digest", "anything new from the repos I watch" | the new papers on the followed topics and the new releases of the watched repositories, each once |

**The words** (`core/researchwords.py`, rules):

- **Following** always needs a word that says papers or research, or, for a repository written as owner/name, releases. "follow the instructions", "follow up on my email", "stop following me" and "watch this video" are none of these.
- **The digest and the list** are asked for what is followed: "my topics", "my field", "the repos I watch". A topic named in the request ("the latest papers on X") stays `arxiv.search`'s.

`vesper research [topics | follow WHAT | unfollow WHAT | digest]` runs the same handlers. **The morning briefing** says the count when topics are followed ("On your research radar: 4 new papers and 1 new release."). It never says which papers, and it marks nothing seen.

### 2.2 Where it reads, and what leaves

The three sources are read at once, at most every six hours. The listing is kept in the store, so the briefing and a question share one fetch.

- **arXiv:** one search, newest first, in its AI and machine-learning categories (cs.AI, cs.CL, cs.CV, cs.LG, cs.IR, cs.NE, cs.RO, cs.SE, cs.DC, stat.ML), so "diffusion" is not a physics paper. It asks for an abstract holding every word of one of a topic's alternatives, and takes the 25 newest.
- **Hugging Face's daily papers**, the community's picks: the latest 60, about a week (100 was 590 KB). A pick is kept when its own title or abstract holds a topic's words; Hugging Face's model-written keywords and summary are never read.
- **GitHub:** each watched repository's five latest releases. Drafts are left out and pre-releases are marked.

**What leaves:**

- the topics, as an arXiv search: each passes the egress gate at NORMAL when followed and again before every search, so "my diabetes treatment" is never followed;
- nothing of the owner's to Hugging Face;
- the repositories' names to GitHub.

Nothing goes to a model and no paper is downloaded (`paper.fetch` and `paper.download` do that, when asked).

**Only what is new:** papers from the last 7 days and releases from the last 30, never shown before. At most 15 papers and 10 releases are shown each time; the rest come next time. A source that fails is said ("Not read: arXiv could not be read ..."), and the others are still given. A listing that every source failed for is not kept.

### 2.3 How papers are chosen: by words, measured

**The slice** (`eval/golden/research.yaml`):

- 12 topics as the owner would type them, and 70 real papers labelled with their topics (ten from other fields).
- The titles, labels and topics were written before any number was computed.
- The rule was fixed before measuring: precision at least 0.90, then the most recall.
- `vesper eval --research` prints it.

**Titles alone (the first measurement):**

- bge-small's similarity could not separate the topics: at the rule's pick (0.89) it kept 16% of the right papers.
- Every word of the topic in the title: also 16%, at precision 1.0.

The radar reads a title and its abstract, so each paper's abstract was then fetched from arXiv by id: all of them, none chosen, each fetched title checked against the slice's (arXiv's metadata is CC0). On title plus abstract:

| Method | Shown | Right | Precision | Recall |
|---|---|---|---|---|
| **Every word of a topic in the title or abstract (used)** | 35 | 32 | 0.914 | 0.516 |
| bge-small similarity, at the rule's pick (0.82) | 17 | 16 | 0.941 | 0.258 |
| The words as a phrase, in order | 15 | 14 | 0.933 | 0.226 |

So the radar chooses by words, never by an embedding. It is arXiv's own rule, deterministic, and each paper shows the topic it matched.

**By topic length:** topics of two words found 14 of their 16 papers, of three words 8 of 15, of four or more 10 of 31. Following a topic of more than three words says so, and suggests alternatives separated by commas, either of which counts.

**A live look** (2026-10-17; the assistant reading one day's titles, not a measurement of record). With the words anywhere in an abstract:

- a well-upvoted paper whose abstract held "mixture" and "experts" apart led the digest;
- three arXiv papers showed no topic, because their abstract was cut at 300 characters.

Now each paper's whole abstract is read, and papers whose title holds the topic come first. The same day then led with nine papers titled "...Mixture-of-Experts..." and "...Speculative Decoding...".

### 2.4 Where it is kept

`data/research/research.sqlite` (`memory/research.py`) is encrypted with the trace store's key when the trace store is. It holds:

- **follows:** the kind, the words, when;
- **seen:** the arXiv ids and `owner/name@tag` a digest listed;
- **state:** the last digest's time and the kept listing, which holds public papers and releases only.

`vesper forget` of the request that followed something removes the follow (`follow_id`, through `safety/derived.py`). The seen marks are vesper's own record of public ids, and stay.

### 2.5 Measured (on AC)

| What | p50 | p95 |
|---|---|---|
| `research.follow` through the executor | 8.2 ms | 9.3 ms |
| `research.unfollow` | 8.0 ms | 8.9 ms |
| `research.topics` (30 followed) | 5.3 ms | 6.5 ms |
| `research.digest` fetched live: two topics and one repository, five runs 4 s apart | 937 ms | 1,100 ms |
| `research.digest` from the kept listing | 6.7 ms | 8.1 ms |
| The briefing's line, from the kept listing | 3.1 ms | 5.5 ms |

Every live run listed 15 papers and 2 releases, with no source failing. arXiv timed out once on a 68-id request while the slice was built: a timeout is said, never fatal.

**Routing (golden set v45):** ten dispatch entries (rsf, rsu, rsd, rst, and ars-01 for newest first) and four boundaries (neg-234..237): 490 entries, routing 92.7%, false dispatch 0.0%, 0 wrong. Replay of the owner's last 30 days (counts only): 0 of 475 decisions change.

### 2.6 Changed on the way

- **`arxiv.search` 1.2.0:**
  - "the latest papers on X" is now newest first (`order: newest`, from `newest_in_request`). It had come back most relevant first.
  - How recent is no longer part of the query. The shared reader treats "latest", "newest", "recent" and "most recent" as filler, and "new" only when papers, models, repositories or datasets follow it. "search arxiv for the newest papers on state space models" had searched for "newest papers on state space models"; "new york" stays a query. `hf.search` and `gh.search_repos` read queries the same way.
  - An anti-trigger keeps following away from it: "follow diffusion research" had dispatched it at 0.852.
- **`_arxiv_feed`** takes `sort_by`, and `abstracts` (the radar reads each whole abstract; a search keeps 300 characters).

### 2.7 Open

- **The owner's own topics.** Nothing is followed until they say.
- **Semantic matching** would raise recall only with a better embedder. Qwen3-Embedding, measured better on the corpus slice, would be tried on this slice first.
- **No scheduled fetch.** The radar reads when asked, or when the morning briefing is given.
- **GitHub without an account** allows 60 requests an hour. The GitHub watcher, feature 4, adds a token.

### 2.8 Tests

`tests/test_research.py` (69) covers:

- the readers: following, stopping, the digest, the list, newest;
- the word rule and its alternatives, and the arXiv search's terms;
- following: a topic and a repository, already followed, a personal topic refused, a long topic said;
- stopping, by name, by words, or a question;
- the digest:
  - new papers and releases once;
  - Hugging Face's picks merged with arXiv's;
  - the windows;
  - the kept listing;
  - a new follow fetching again;
  - a failing source said;
  - a listing every source failed for not kept;
  - a personal topic never sent;
  - title matches first;
- the four checks reading the store back;
- the morning line marking nothing seen, and the briefing saying it, never offline;
- forget;
- the voice;
- `arxiv.search` newest first, and its query without the recency words;
- the slice's numbers;
- the command.

---

## 4. GitHub, read only (`gh.ci_status`, `gh.ci_watch`, `gh.pull_requests`, `gh.release_notes`, `repo.secrets_scan`)

### 4.1 What it does

| Capability | Class | Asked as | What happens |
|---|---|---|---|
| `gh.ci_status` | TOOL, NETWORK | "is CI passing on huggingface/transformers", "why did CI fail on D:\code\app" | the latest GitHub Actions runs and, when the latest failed, its failed jobs with their first failing step |
| `gh.ci_watch` | TOOL, NETWORK | "tell me when CI finishes on pallets/flask" | the run going now is kept, and its end is said once, with the failed jobs |
| `gh.pull_requests` | TOOL, NETWORK | "open pull requests on pallets/flask", "what's waiting for my review" | a repository's open pull requests; with a token, the ones waiting for the owner's review, or the ones they opened |
| `gh.release_notes` | TOOL, NETWORK | "release notes for vllm-project/vllm", "what changed in pallets/flask 3.1.0" | the release named by its version (with and without the "v"), else the latest, cut at 6,000 characters |
| `repo.secrets_scan` | TOOL, FILESYSTEM_READ | "scan D:\code\app for leaked keys" | where a local repository's tracked files seem to hold keys or passwords: the place and the kind, never the value |

**The words** (`core/ghwords.py`, rules):

- **CI** needs CI named ("CI", "checks", "GitHub Actions", "workflow", "pipeline") and a state asked. "The build" or "the tests" count only with a repository said: "is the build of the deck done" is not CI.
- **A watch** is "tell me when / notify me when ... finishes".
- **A listing of pull requests** is never "how do I open a pull request", "create a PR", "review my pull request" or "check my PR for typos" (a review, which had dispatched the listing at 0.804).
- **Release notes** are never "write release notes".
- **The scan** needs scan, audit or check plus keys, and leaves "search ... for password" to `fs.search`.
- **A branch** is read only from "branch main" or "the dev branch", never from "on main" alone (owner/name follows "on" as often).

`vesper github` says whether a token is stored (by name, never the value) and lists the watched runs; `vesper github alerts [on|off] [--voice on|off]`.

### 4.2 How it talks to GitHub, and what leaves

- **GitHub's REST API**, one JSON GET per call through `web.request_json`:
  - the address passes the egress gate and the public-host check;
  - the answer is capped;
  - **no redirect is ever followed**, so a token never travels to another host. A renamed repository's redirect is said, not followed.
  - `request_json` gains `shape` (a list, for GitHub's listings); everything else still requires an object.
- **A token is optional.** `vesper secrets set github_token` takes a fine-grained, read-only token (Actions, Contents, Pull requests). It raises the limit from 60 requests an hour to 5,000, and reaches the owner's private repositories and their review queue. It is revealed only as the Authorization header, and never shown (tested).
- **Nothing is written to GitHub.** Merges, re-runs and comments are not built (neg-239, neg-240): each would be its own action that always asks.
- **Job logs are not read.** GitHub hands them as signed storage addresses, which vesper's egress refuses everywhere but Hugging Face's CDN.
- **Which repository:** owner/name as written, or a local folder whose `origin` is on github.com (https or ssh), read with the project's git. The address itself is never kept or shown, and neither found is a question, never a guess.
- **What leaves:** the owner/name and the run, pull request or release asked about. For the review queue, a search that names "@me", with the token.
- **What comes back** (titles, job names, notes) is untrusted text: shown, never run, never sent to a model.

### 4.3 The CI alarm

`gh.ci_watch` keeps the run going now in `data/github/watches.sqlite` (`memory/ciwatch.py`, encrypted with the trace store's key when it is). `core/alarms.GitHubCiAlarm` runs in `vesper ui`, tray and voice, through `start_alarms`. It:

- asks GitHub about each watched run every two minutes while it goes, and nothing otherwise;
- says the end once (one conditional UPDATE: two front doors never both say it), with the failed jobs, by notification, voice and a page notice;
- never says a repository or workflow that the egress gate rates above NORMAL ("A CI run you watched passed.");
- stops by itself after six hours, said once;
- is on by default (the owner asked for that run) and can be switched off with `vesper github alerts off`;
- writes one content-free trace row per alert (`maintenance.github_alert`: how the run ended and how many jobs failed).

With no run going, `gh.ci_watch` says so and keeps nothing. Watching the next run before a push has started it is not built: ask once the run has started.

### 4.4 The key scan

`repo.secrets_scan` runs `core/reposcan.py`, the scan `code.delegate` runs before a hand-over. It reads the files git tracks (never what git ignores) with the redactor's own key formats, and counts an assignment only when its value looks like a secret. A finding is "path:line: looks like openai key", never the value; its check runs the redactor over the whole result and fails if anything key-like is in it. Test and example files are marked. It runs in the sandbox, and nothing leaves the machine. On vesper's own repository: 680 files, 0 findings outside tests, 20 in test files.

### 4.5 Measured (on AC)

| What | p50 | p95 / slowest |
|---|---|---|
| `gh.ci_status` through the executor, recorded GitHub (runs and the failed run's jobs) | 1.5 ms | 2.6 ms |
| `gh.pull_requests`, recorded | 1.2 ms | 1.9 ms |
| `gh.release_notes`, recorded | 1.1 ms | 1.5 ms |
| `gh.ci_watch`, recorded (the store's write included) | 3.9 ms | 5.5 ms |
| `gh.ci_status` live, a public repository, no token (3 runs) | 419 ms | 906 ms |
| `gh.release_notes` live (3) | 417 ms | 670 ms |
| `gh.pull_requests` live (3) | 477 ms | 878 ms |
| `repo.secrets_scan` on vesper's repository, through the sandbox (5) | 666 ms | 731 ms |
| The CI alarm's look with no watch (GitHub asked 0 times) | < 0.1 ms | < 0.1 ms |

**Routing (golden set v46):** eight dispatch entries (cis, ghw, ghp, ghn, rss) and five boundaries (neg-238..242): 503 entries, routing 92.8%, false dispatch 0.0%, 0 wrong. Replay of the owner's last 30 days (counts only): 0 of 475 decisions change.

### 4.6 Found and fixed on the way

- **`voice.spoken_result`** read a result's second title before checking there was one. Any search with exactly one result, said aloud, raised an IndexError (since the voice work). It is now said alone, with a regression test.

### 4.7 Open

- **The owner's token** (optional): `vesper secrets set github_token`.
- **Writes** (merge, re-run, comment) are not built. Each would be an action that always asks.
- **Job logs** need a decision on GitHub's signed storage addresses, as Hugging Face's CDN had.

### 4.8 Tests

`tests/test_github.py` (54) covers:

- the readers: CI or a watch, a listing never making one, release notes and their version, the scan, the branch;
- a folder's origin: https and ssh, not GitHub, not a repository;
- CI: the latest run and why it failed, a token as a header never shown, refusals with what to do, a redirect never followed, no runs;
- a watch, once;
- the alarm:
  - an end said once with the failed jobs;
  - a content-free row;
  - a second front door saying nothing;
  - nothing read without a watch or when switched off;
  - a watch that stops by itself;
  - a private name never said;
- pull requests: a repository's, and the review queue and your own needing a token;
- release notes: by version or the latest, long notes cut;
- the scan: where never what, needing a repository;
- the checks, forget, the command, a JSON list read only when asked for, the specs, the voice.

---

## 6. MCP in both directions (`vesper mcp serve`; `mcp.call`)

### 6.1 What it does

**vesper as an MCP server** (`vesper mcp serve`, `api/mcpserver.py`). The owner's other agents can use a reviewed list of vesper's read-only tools over stdio: Claude Code, Claude Desktop, or any MCP client. The owner connects it once:

`claude mcp add vesper -- "<vesper's .venv python>" -m vesper.cli.main mcp serve`

The list (`EXPOSED`):

- searches of arXiv, Hugging Face and GitHub;
- a model's or a repository's facts;
- a repository's CI, pull requests and release notes;
- a public page read through vesper's gate;
- the key scan of a local repository;
- the battery.

**Never the owner's own things:** no mail, calendar, reminders, drafts, facts, corpus, past conversations, research topics or traces. **And nothing that changes anything:** no action, nothing that asks.

**vesper as an MCP client** (`mcp.call`, `vesper mcp`). Typed requests can use an MCP server the owner registered at the terminal:

| Command or request | What happens |
|---|---|
| `vesper mcp add NAME PROGRAM [ARGS...]` | registers a server. PROGRAM must be written out in full (never looked up on PATH); the server is started once to list its tools, and the list is kept |
| `vesper mcp` | the servers registered and their tools (nothing started) |
| `vesper mcp tools NAME [--refresh]` | a server's tools; `--refresh` starts it to list them again |
| `vesper mcp remove NAME` | forgets a server |
| "call the search tool on my notion mcp server: product roadmap" | `mcp.call`: the words go to the tool's one text parameter |
| `vesper mcp call NAME TOOL --args JSON` | a tool whose arguments are not one text, with them written out |

### 6.2 vesper as a server: how a call runs, and what goes back

- **The protocol:** JSON-RPC 2.0 over stdio, one message per line (`core/mcp.py`). stdout carries the protocol and nothing else; every other print goes to stderr.
- **Methods:** `initialize` (protocol versions 2025-06-18, 2025-03-26, 2024-11-05), `ping`, `tools/list`, `tools/call`. Anything else is -32601.
- **Not used:** the official `mcp` package (its own async and HTTP stack), as Kaggle's and Hugging Face's clients are not.
- **Each call is a request like any other.** `run_request` runs with the capability chosen (a `Preset`, never re-resolved from words) at the new entry point **`mcp`**, whose gate can ask nobody. What would ask is declined, never run.
- **What applies:** the capability's own egress rules, its checks, and one trace row. `entry_point = mcp` is counted apart from the owner's own requests and is never a past conversation.
- **Arguments:** an agent names its values itself, so the words-only `asked` is filled for it. Arguments a tool does not take are refused.
- **What goes back** to the calling agent, and from it to its model's provider, must be NORMAL as the egress gate reads it. Anything above is withheld, and said so ("withheld: the result holds email").

### 6.3 vesper as a client: one call, always asked

- **Always asked.** `mcp.call` is IRREVERSIBLE + ALWAYS_CONFIRM: what a tool does is its server's, outside vesper, and vesper cannot take it back. Never `--yes`, a trigger or a spoken yes.
- **The plan starts nothing.** It reads the tool list kept at registration, fits the words to the tool's one text parameter (the only required string, else the only string), and passes every argument string, and the keys, through the egress gate at NORMAL. The server is a program that may send them on.
- **What the gate shows:** "call the notion MCP server's search tool with {"query": "product roadmap"}", with "vesper cannot take it back".
- **Apply** starts the server (an absolute program; a Windows job object ends it with vesper), initializes, calls the tool once and stops it. The answer's text is shown and never sent to a model.
- **A server never makes vesper act.** Whatever it asks of vesper in return (a model's answer by sampling, the owner's input by elicitation, the folders it may see) is refused with -32601.
- **The trace** keeps the server, the tool and the arguments' names, never their values.

### 6.4 Where it is kept

`data/mcp/servers.json`, written only by `vesper mcp add` and `remove`: each server's program, its arguments, when it was added, and its tools (each name, description cut to 500 characters, input schema and annotations). No request writes to it.

### 6.5 Measured (on battery)

| What | p50 | slowest |
|---|---|---|
| `vesper mcp serve`: started to initialized (a session opened), 3 runs | 2.5 s | 2.7 s |
| `tools/list` (11 tools) | 0.6 ms | 0.7 ms |
| `tools/call system_power_status`, through `run_request` | 314 ms | 341 ms |
| `tools/call hf_model_info`, live (public) | 1.17 s | 1.44 s |
| `mcp.call` plan (no process started), 20 runs | 2.7 ms | 123 ms (the first, cold) |
| `mcp.call` apply against the stand-in: start, initialize, call, stop | 137 ms | 172 ms |

The end-to-end run started the real `vesper mcp serve` on a scratch home (its `tools/` and `tests/` read-only junctions to the repository's) and talked to it with vesper's own client.

**Two things it showed:**

- A server that cannot start is said with its own last words: the first try failed because the scratch home had no spec fixtures, and the client reported the registry's refusal from the server's stderr.
- arXiv answered 429 after the day's many requests. The tool error went back to the calling agent with the reason, as the protocol asks; it was not a protocol error, and the server went on.

**Routing (golden set v47):** three dispatch entries (mcc-01..03), four boundaries (neg-243..246), and cdg-04: 511 entries, routing 93.0%, false dispatch 0.0%, 0 wrong. Replay of the owner's last 30 days (counts only): 0 of 475 decisions change.

### 6.6 Changed on the way

- **`code.delegate` 1.1.0:** "use claude code to fix the parser in D:\code\app" had reached nothing (this feature's probe found it). `use <agent> to <task>` is now read, and a bare "claude" still needs a coding word.
- **`core/processes.py`:** the job object that ends a program with vesper, and the kill of a program's tree, are shared by the coding agent, `gh.clone` and the MCP client. They had been in `codeagent.py` and `clone.py`.

### 6.7 Open

- **The owner connects vesper to Claude Code** (the `claude mcp add` line above): a change to their Claude Code settings, theirs to make.
- **A tool marked read-only** by the owner (not asked every time) is not built: every call asks.
- **HTTP (streamable) MCP servers** are not built: stdio only.
- **vesper's write tools** are not exposed: reminders, drafts and file actions all ask, and an agent cannot answer the gate.

### 6.8 Tests

`tests/test_mcp.py` (23) covers:

- the words: the server, the tool and "mcp", never a phone call or a question;
- the client: listing and calling the stand-in, refusing its sampling request and skipping its notification; a server that cannot start, said with its stderr; never a program from PATH;
- the plan: the words fitted to the one text parameter, nothing started; the arguments' names in the trace, never their values;
- what is never sent: an unregistered server, an unlisted tool, a tool of several arguments, an email in the arguments, arguments that are not an object;
- a call answered, a tool's own failure said;
- the gate always asking, never `--yes`;
- the server:
  - initialize and its version, the reviewed tools only;
  - no words-only parameter;
  - unknown methods and lines that are not JSON;
  - a call through the request path;
  - a private result withheld;
  - an unexposed tool and an unknown argument refused;
  - what would ask declined;
- the entry point that asks nobody;
- the command: add (never PATH), tools, remove.

---

## 7. Project memory (`project.switch`, `.log_decision`, `.decisions`, `.standup`, `.current`)

### 7.1 What it does

| Capability | Asked as | What happens |
|---|---|---|
| `project.switch` | "switch to the atlas project", "start a project called atlas in D:\code\atlas" | the project the owner works on now; with a folder, a new project starts |
| `project.log_decision` | "log a decision: we keep bge-small", "record a decision for atlas: ship on friday" | the decision is kept for the active project, or the one named |
| `project.decisions` | "list the project's decisions", "decisions about embeddings" | the decisions logged, newest first; those about a topic when one is said |
| `project.standup` | "give me a standup", "status of the atlas project" | what happened since the last working day: commits, uncommitted changes, decisions logged, coding work handed over |
| `project.current` | "which project am I on", "list my projects" | the active project and every project kept |
| (a rule, `core/orchestrator.py`) | "what did we decide about the embedder?" | the decisions about it in the log, before any model; when none is logged, the request goes on as before (the owner's files, Phase 5) |
| `fs.search` 1.1.0 | "search my project for TODO", "find files named config in the atlas project" | the project's folder is searched |

The five `project.*` capabilities are TOOLs that never ask: each writes only vesper's own store or reads this machine. Nothing goes to a model or the network.

`vesper projects` lists the projects, the active one marked. Its subcommands:

- `switch NAME [FOLDER]`;
- `decisions [NAME]`;
- `standup [NAME]`;
- `remove NAME`: forgets the project and its decisions, asked first; its folder is never touched.

The commands run the capabilities' own handlers.

The morning briefing says the active project's standup in a sentence. The notification still holds counts only.

### 7.2 A project, the active one, and decisions

`data/projects/projects.sqlite` (`memory/projects.py`), encrypted with the trace store's key whenever the trace store is.

- **A project** is a name and its folder. It is made only when the owner says both. The folder must be written out in full, and no two projects share one. At most 50 are kept.
- **The active project** is the one the owner last switched to. It is a default only where a capability reads it, and **never for an ACTION**: `code.delegate`, `gh.clone` and the file actions still need their folder said.
- **A decision** is kept only when the owner asks in so many words: "log a decision: …", "decision: …", "note a decision that …". It is kept with when it was logged and how the egress gate rated it, at most 600 characters. A CRITICAL decision (a card, an ID number, a key) is refused. "We decided to take the day off" is never logged: nothing is inferred.
- **Forget and purge** reach the store through `safety/derived.py`, using the `project_id` and `decision_id` in a result. Forgetting the request that logged a decision removes it. Forgetting the request that started a project removes the project and every decision logged for it.

**The words, by rule** (`core/projectwords.py`):

- **Switching.** The word "project" must be said, and the whole request must be the switch. "Switch to excel" and "switch to dark mode" switch nothing, and neither does "I'm working on the atlas project and need help with X".
- **The decisions kept.** These need "project" or "logged", or a listing verb with "decisions for" and a bare name ("show the decisions for atlas"). "What decisions should I make about my career" and "the supreme court decisions on privacy" are not.
- **A standup** is asked for, never asked about. "What is a standup meeting", "how do I run a good standup", "a standup comedy show" and "stand up straight" are not.
- **A project named in a question** is read word by word. It is up to three words before "project" ("status of the web app project"), after it ("project atlas decisions"), or after "standup/decisions for" ("standup for the web app"). The reading stops at an article, a preposition or a word of the question: "this/my/current project" is the active one.
- **"What did we decide about X"** (the whole request: "what did I/we decide about/on X", "what was our decision on X", "did we decide anything about X") is answered from the log by rule (`projectwords.decided_about`, `projects.decided_answer`). It runs before any model reads the request, only when nothing dispatched. It looks at the project named, else the active project, else every project, and lists up to five matches, newest first, each with its date. A decision matches when it holds every content word of X (the radar's word rule).
  - **When none matches, the request goes on exactly as before**: the interpreter, then the owner's files (Phase 5). Never "what did you decide", a pronoun ("about it") or a plan ("what did I decide to eat").
  - The answer is a rule's, so it is never cached. The row says `rule: decisions_logged`.

### 7.3 The standup

It reads only this machine:

- the project's own git history since the last working day (Friday on a Monday or a weekend, else yesterday), with the project's MinGit, read-only (no optional locks, hooks or the owner's config);
- the uncommitted changes;
- the decisions logged since;
- the coding work handed to the agent on that repository (`memory/agentruns.py`).

In what it says:

- the latest commit's subject is said only when the egress gate rates it NORMAL (a standup may be heard by others in the room); every subject is listed in the result;
- a folder that is not a git repository is said ("no commits were read"), never counted as a quiet day;
- a repository with no commit yet still counts its changes.

### 7.4 The active project as a default

When the words name no repository, the active project's folder is the default for:

- `gh.ci_status`, `gh.ci_watch`, `gh.pull_requests` and `gh.release_notes` (1.1.0): its origin on github.com, read as a named folder's is;
- `repo.secrets_scan` (1.1.0).

What the words name still wins: "is ci passing on pallets/flask" reads pallets/flask whatever project is active. The confirmation gate's `sends` line says "the active project's owner/name". With no project active and none named, the request is a question, as before ("say which repository …, or switch to a project").

`repo.secrets_scan` 1.1.0 makes its folder optional and runs in process: a sandboxed child cannot read vesper's store with the trace store's key, and the tests' scratch store is patched only in this process. git keeps its own 60-second limit per call.

**Which files to search** (`fs.search` 1.1.0, the new source `search_folder_in_request`): a folder written out still wins, then a known folder ("my documents"). After that, a search the words scope to a project searches its folder:

- "my/this/the current project" is the active one: "search my project for TODO", "search for flaky in this project";
- a named project: "in the atlas project", "in project vesper".

It is read when the parameters are filled, so the sandboxed search itself is unchanged. With no such project the search is a question. No ACTION reads it.

- **Two whole-request triggers** take these searches to `fs.search`: "grep my project for print statements" had gone to `project.scaffold_docs`, and "search for flaky in this project" was at 0.659. Each needs a term said ("for", "named", "containing"): "find a bug in my project" is not a search.
- **Keys and passwords stay the key scan's:** the triggers exclude them, and the scan is asked with "scan" or "audit". Adding "check" to the scan's trigger was tried and reverted: "check the logs for credentials errors" then dispatched the scan.

### 7.5 Measured (on battery: the laptop throttles)

| What | p50 | p95 |
|---|---|---|
| `project.switch` through the executor (an existing project), 30 runs | 32 ms | 35 ms |
| `project.log_decision`, 30 runs | 41 ms | 49 ms |
| `project.decisions`, 30 decisions logged / about a topic | 32 / 36 ms | 37 / 38 ms |
| `project.current`, 2 projects | 33 ms | 42 ms |
| `project.standup`: a scratch repository (11 commits, 20 files), 20 runs | 623 ms | 657 ms |
| `project.standup`: vesper's own repository (read only), 10 runs | 746 ms | 925 ms |
| GitHub's default from the active project (the store, then the origin) | 380 ms | 404 ms |
| The morning briefing's project line | 603 ms | 618 ms |
| `repo.secrets_scan` 1.1.0 in process, vesper's repository (700 files), 8 runs | 2,521-2,543 ms | 3,078 ms |
| The same scan through the sandbox, same battery | 3,080-3,120 ms | 3,263 ms |
| The "what did we decide" rule on a request that asks something else (words only), 5,000 runs | < 0.05 ms | < 0.05 ms |
| The rule answering from the log (31 decisions) / finding nothing, 50 runs | 14.8 / 14.8 ms | 16.9 / 18.2 ms |
| `fs.search`'s parameters with the active project's folder / a folder written out | 12.8 / 1.2 ms | 19.7 / 1.6 ms |

What the numbers show:

- Opening vesper's own store, in the handler and again in the check, is most of a store-only call.
- A git start costs about 180 ms on battery. The standup makes three (the top folder, the status, the log, which also counts); a fourth, a separate count, was dropped (737 to 623 ms).
- The key scan's 666 ms of section 4.5 was on AC, through the sandbox.

**Routing (golden set v48):** 30 entries: 17 dispatches, three searches scoped to a project, and 10 boundaries (a decision to think about, a standup comedy show, a question about standups, a run to log, a decision said in passing, a project's progress, dark mode, a bug to find, credentials in logs, what was decided). 541 entries in all: routing 93.3%, false dispatch 0.0%, 0 wrong. The probe found two misses, now each a whole-request trigger: "change project to web app" was at 0.739, under the floor, and "status of the atlas project" was asked to clarify at 0.786. Replay of the owner's last 30 days (counts only): 0 of 475 decisions change.

### 7.6 Changed on the way

- **"What can you do" names every family again.** Fifteen offerable capabilities were in no category: the browser, Kaggle, the radar, MCP, the key scan and the emails vesper writes. The `project.` prefix had been "project write-ups" alone. The table now has a row for each, and a test keeps a new family from being left out (`test_every_offerable_capability_is_in_a_category_or_a_view`).
- **The standup's first trigger was too broad.** `vesper capabilities check` found it firing on `gcal.cancel_event`'s "delete the standup event" and `gmail.draft`'s email about one. It is now the whole request.

### 7.7 Decided, and open

The recommendation (2026-10-16) asked for three things. Here is how each landed:

- **Switching** sets the repository (GitHub's reads, the key scan) and which files to search (`fs.search`).
  - The project's conventions are its logged decisions ("log a decision: we use ruff").
  - Surfacing them to a model as context, the way facts are, is **not built**: it would need a relevance threshold measured on a slice, as the facts' 0.65 was.
- **"What did we decide about X"** answers from the decision log, by rule.
- **The standup** reads the commits, the decisions and the agent's work.
  - **Yesterday's calendar is not in it.** Reading Google from a local, offline-ready tool would make it networked (hidden offline) or leave its network use undeclared. The morning briefing says today's calendar together with the project's standup line ("brief me").
  - **The requests made to vesper are not in it either.** They are not tied to a project, and "give me my briefing" already counts them.

Still open:

- **Switching by the folder in front** (the terminal's working directory, the editor's) is not built: the owner says the project.
- **The corpus is not narrowed to the active project:** an answer from the owner's files still searches every source they added.

### 7.8 Tests

`tests/test_projects.py` (101) covers:

- **the words:** switching needs "project"; a decision only when asked; the decisions kept, never a decision to think about; a standup, never a question about one or a comedy show; which project, never GitHub's; the project a question names and what the decisions are about; what was decided, never "what did you decide" or a pronoun; a search scoped to a project, never "the project plan";
- **what was decided:** read from the log (named, active, then any project), and answered by rule with no model asked; falling through when nothing logged is about it;
- **the search:** the active project's folder, a named one, a project that is not there, and a folder written out still winning;
- **the specs reading the words**, and their needs holding back the look-alikes;
- **switching:** starting a project only with its folder, by name in any case; a folder already a project, or not written out in full, refused;
- **decisions:** for the active project or one named; CRITICAL refused; newest first; about a topic;
- **the standup:**
  - the last working day across a week;
  - this machine's commits, changes, decisions and agent work;
  - a private subject never said;
  - a folder that is not a repository, and a repository with no commit;
- **the defaults:** the active project as GitHub's repository and the scan's folder, the gate's `sends` line, and what is said winning;
- **the checks** reading the store back, and failing on a changed result;
- **forget** reaching a decision, and a project with its decisions;
- **the command:** listing, switching, decisions, a standup; removing only after a yes, with its folder left alone;
- **the morning briefing's line** (never in the notification), and the standup heard in voice.

---

## 5. Evaluation for the owner's LLM apps (`vesper evals`; `evals.results`)

### 5.1 What it does

vesper's golden-set setup, for the apps the owner builds: "measure or do not ship" for everything they make, not only vesper.

| Command or request | What happens |
|---|---|
| `vesper evals check FILE` | reads an eval set and says every problem at once, and what a run would send where |
| `vesper evals run FILE [--model ID]... [--record] [--no-judge]` | runs every case on the file's model, or on each model named; each case is printed as it goes, and the run is kept |
| `vesper evals` | the eval sets run so far, each one's last run (nothing is run) |
| `vesper evals show [RUN] [--outputs]` | a run's cases and why each failed; `--outputs` prints the answers |
| "how did my last eval run go", "what failed in the summarizer evals" | `evals.results`: the pass count, the failed cases with the rule each broke, what got worse since the run before |
| "run my evals" | answered with the command: a run is typed (see 5.4) |

`vesper eval` stays vesper's own golden set; `vesper evals` is the owner's.

### 5.2 An eval set

One YAML file per app, `evals/<name>.yaml` in the project by convention:

```yaml
name: support-bot
system_file: prompts/system.md      # or system: the prompt itself
model: groq                         # a model vesper knows (vesper models), or endpoint
endpoint: http://127.0.0.1:8000/v1/chat/completions   # the owner's own app, on this machine
judge: {model: gemini, criteria: "polite, answers the question, never promises a refund"}
cases:
  - id: refund
    input: How do I get a refund?
    expect: {contains: [refund policy], not_contains: ["I don't know"], max_words: 120, judge: true}
```

- **The rules:**
  - `contains` and `not_contains` (case-insensitive);
  - `regex` and `not_regex`;
  - `equals` and `starts_with`;
  - `max_words` and `max_chars`;
  - `json` (a fenced JSON block counts) and `json_keys`.
- **`judge: true`** adds a judge's verdict, when the file names a judge.
- **The file is read whole, strictly** (`eval/apps.load`). Unknown keys and checks are refused, as are an id used twice, a regex that does not compile, an unknown model, an endpoint that is not on this machine, and a judged case without a judge. The system file must lie inside the eval set's folder. Every problem is said together.

### 5.3 Where it runs, and what leaves

- **On a model vesper knows** (`gemini`, `groq`, `local`, `local-gemma3-1b`, `local-olmo2-1b`), through the one model path (`ModelRuntime`: the cost governor, the egress gate inside every call, the circuit breaker).
  - It is a single rung, never repaired or escalated: the model is measured as it answers.
  - Hosted calls are paced for the free tiers (`PACE_S`: Gemini 4.5 s, Groq 2.2 s between calls).
- **On an OpenAI-compatible endpoint on this machine only** (127.0.0.1 or `localhost`): the owner's own app, or a fine-tuned checkpoint served by llama.cpp, vLLM or Ollama. No redirect is followed, and the endpoint carries no user, password or query. Nothing leaves the machine.
- **A case the egress gate rates above a target's ceiling is not sent to it, and said** ("it holds email: only a local model or endpoint may read it"). A hosted model takes NORMAL only, as everywhere in vesper. The judge reads a case's input and answer, so the same rule applies to it.
- **`vesper evals check`** says what goes where before anything runs, including the free tiers' terms.

### 5.4 What is kept, and what is said

- **vesper's own store** (`data/evals/evals.sqlite`, `memory/appevals.py`, encrypted with the trace store's key) keeps each run (the file, its hash, the model, the counts, the latency, the project's commit) and each case's verdict, the rules it broke, its answer, and the judge's verdict. At most 500 runs are kept.
- **What got worse:** a case that passed in the run before (same eval set, same model) and fails now is said ("WORSE than the run before: refund now fails"), and `vesper evals run` **exits 3**. The owner can put it in a git hook or CI: vesper never registers one itself. Cases fixed since are said too.
- **`--record`** adds one content-free line to `<name>.results.jsonl` beside the file, for the owner's git: counts, failing case ids, latency, the commit, and vesper's version, never an answer or an input. It is written through the undo journal (`vesper undo` takes it back), and appending keeps a backup of the file.
- **The trace:** one row for the command (`executed = evals.run`, vesper's own command in every count: metrics, the held-out sample, conversation memory). Beneath it is one content-free row per call (`evals.case`, `evals.judge@judge-1`, `endpoint/<host>`) with the provider attempts. No answer is in a trace row.
- **Forget and purge** of the command's row remove its runs (`eval_run_ids`).
- **In words, `evals.results` reads only.** Running is typed: a run is many calls to a model, each case shown as it goes. "Run my evals" gets the command, by rule (`interpreter.evals_reply`), never a denial.

### 5.5 Measured (on battery)

| What | p50 | p95 |
|---|---|---|
| Reading and checking a 50-case eval set | 18.5 ms | 91 ms |
| Scoring one answer by four rules | < 0.05 ms | < 0.05 ms |
| A case on a stand-in app on 127.0.0.1 (real sockets), 50 cases | 6.0-7.0 ms | 18.6-25 ms |
| A whole 50-case run on it, kept and traced | 0.86-1.0 s | |
| `evals.results` through the executor, 30 runs | 29-40 ms | 43-60 ms |
| Live, 5 synthetic cases on Groq (`openai/gpt-oss-120b`): the model's own time | 399 ms | 622 ms |
| The same with the 2.2 s pacing and the judge (Gemini) on two: a case's wall time | 2.2 s | 3.0 s |
| Live, the same cases on Gemini (`gemini-3.5-flash-lite`): the model's own time | 1.2 s | 1.6 s |
| The same with the 4.5 s pacing: a case's wall time | 4.8 s | 8.8 s |

The live runs took 9.5 s on Groq (5 of 5 passed, the judge 2 of 2) and 28.4 s on Gemini (4 of 5: asked to say exactly "banana", it did not, and `equals` caught it). They used about 15 free-tier calls, on a scratch home, with nothing of the owner's sent.

**Found while measuring:** a case's time had included the pacing wait, so Gemini's showed 4.4 s, most of it the pause. It is now the model's own time (a test keeps it so).

**Routing (golden set v49):** five dispatch entries (evr-01..05) and six boundaries (neg-257..262: arithmetic to evaluate, how to write or structure evals, a thesis's evaluation, running evals, tests). 552 entries in all: routing 93.5%, false dispatch 0.0%, 0 wrong. The probe found three misses, all fixed by one trigger on the word "eval(s)" behind the words-only needs reader: "what failed in the summarizer evals" was at 0.752, "did the summarizer evals regress" at 0.715, and "what are the latest eval scores" was asked to clarify at 0.799. Replay of the owner's last 30 days: 0 of 475 decisions change.

### 5.6 Decided

- **The word is "eval(s)", never "evaluation" alone**: "evaluation results of my thesis" is not the owner's runs.
- **The judge is opt-in per case and counted apart** ("the judge passed 2 of 2"). A judge's FAIL fails the case with its reason. An answer the judge cannot read (no PASS or FAIL first) is "unreadable", never a pass.
- **Not built:** comparing two models in one table (run with two `--model`, and each gets its own line), cost per run (the free tiers cost nothing; a paid model would show in `vesper cost`), and an HTTP endpoint off this machine.

### 5.7 Tests

`tests/test_appevals.py` (62) covers:

- **reading:** a set read whole; every problem said; the system prompt beside the file; a relative path refused;
- **the rules** one by one, and the judge's verdict read by rule;
- **runs:**
  - on a recorded Groq, a private case never sent and the judge counted;
  - the judge failing what the rules pass;
  - paced, never repaired, and a case's time never the pacing;
  - the owner's app on 127.0.0.1, an endpoint that fails, the command line's models;
- **what changed since:** worse and fixed, over the cases scored in both;
- **end to end:**
  - kept, traced (no answer in any row) and recorded (content-free keys only);
  - exit 3 when a case passed before and fails now, the results file appended;
  - nobody answering, exit 1;
- **in words:** the results and running asked for, never "evaluate 12 times 7" or "evaluation results of my thesis"; `evals.results` and its check;
- **forget** reaching the runs;
- **the command:** check, list and show; the rule's reply for "run my evals"; and `evals.run` as vesper's own command in every count.

---

## 8. The dataset and model toolbox (`data.inspect`, `data.split`, `data.convert`, `ml.memory_estimate`, `hf.dataset_info`)

### 8.1 What it does

| Capability | Class | Asked as | What happens |
|---|---|---|---|
| `data.inspect` | TOOL, AUTO | "inspect D:\data\train.jsonl", "how many tokens are in D:\data\train.jsonl for qwen", "does D:\data\chats.jsonl have duplicates" | rows and columns (each column's types, how many rows fill it, distinct values, its text's length), exact duplicate rows, lines that are not a row, the tokens, and personal data by kind and count, never a value |
| `data.split` | ACTION, CONFIRM, reversible | "split D:\data\train.jsonl 90/10", "into 80/10/10", "with 20% for test" | new files beside it (`train`, `test`, or `train`, `validation`, `test`), each row placed by its content's hash |
| `data.convert` | ACTION, CONFIRM, reversible | "convert D:\data\train.csv to jsonl", "turn D:\data\qa.json into parquet" | a new file beside it in the other format, every row as it was |
| `ml.memory_estimate` | TOOL, AUTO | "will qwen3 8b fit for qlora on a t4", "how much vram to fine-tune a 70b model", "can a 13b model run on my gpu" | the GPU memory a model needs to run or to fine-tune, part by part, and whether it fits the card named |
| `hf.dataset_info` | TOOL, NETWORK, AUTO | "what licence does the dataset HuggingFaceFW/fineweb have", "is the openai/gsm8k dataset ok for commercial use" | the dataset's licence and what it allows, its files' formats, its size, tasks and languages, and whether it is gated |

`hf.model_info` 1.1.0 and `hf.download` 1.1.0 now say what a model's licence allows too ("cc-by-nc-4.0: non-commercial use only"), before anything is downloaded. The formats are CSV and TSV (the first row names the columns), JSON Lines (`.jsonl`, `.ndjson`), JSON (an array of objects, or an object holding one), and Parquet with `pyarrow` (the optional group `data`, `pyarrow==25.0.1`; without it Parquet is refused with the command that adds it). A spreadsheet stays `xlsx.*`'s and a document `doc.convert`'s.

**No model reads a dataset.** Everything here is reading, counting and a stated formula: nothing leaves the machine except a Hugging Face dataset's id, through the egress gate.

### 8.2 Inspecting

- **Read in one pass** (`capabilities/tools/datasets.py`), at most 1 GB, a whole-JSON file at most 200 MB (it is parsed at once).
- **Duplicates** are exact rows, whatever their keys' order (a hash of the row's canonical JSON), over the first 2,000,000 rows.
- **Tokens** are counted with a model's own `tokenizer.json` when the words name one that is on this machine ("for qwen": Qwen3.5-2B's; a generative model's is preferred over an embedder's), else at about four characters a token, said as an estimate. No tokenizer is ever downloaded to count. Rows past the first 200,000 are counted at the counted rows' own tokens per character, and the total is said as "about".
- **Personal data** is looked for with the egress gate's own rules (emails, phone numbers, cards, keys, personal matters) and said by kind and count only.
  - It is read from a uniform sample of 2,000 rows spread over the whole file (seeded, so the same file gives the same answer); every row is read when there are fewer.
  - When the words ask about personal data ("check ... for personal data", "does ... have any emails"), up to 50,000 rows are read.
  - It is a heads-up, not a guarantee: the gate's personal-matter rules are a floor (`documents/sensitivity-gate.md`).

### 8.3 Splitting and converting

- **A split places each row by a hash of its content** (blake2b of the row's canonical JSON, with a fixed salt), never a seeded shuffle:
  - the same file split twice gives the same parts;
  - rows added later never move the old ones;
  - exact duplicates land in the same part, so nothing leaks between train and test.
- **Both are ACTIONs.** The plan reads the file and shows the new files and their row counts at the gate. Apply writes only new files, through the undo journal (`vesper undo` sends them to the Recycle Bin). Neither ever writes over a file, and a source that changed since the plan is never written from. Files over 500 MB are refused.
- **A conversion keeps every row as it was.** Lists and objects become JSON text in a CSV cell, and the gate says so. A Parquet target refuses a column that mixes types (Parquet holds one type a column) and says to convert to JSON Lines instead.
- **The checks re-read what was written:**
  - `split_holds`: every row in exactly one part, the part its hash sends it to;
  - `conversion_holds`: the new file row for row against the source.

### 8.4 The memory calculator

`capabilities/tools/gpumemory.py`: a formula, never a model, every assumption in the result.

- **The weights:** parameters x bytes (fp32 4, fp16 and bf16 2, int8 1, int4 0.5, QLoRA's NF4 with its scales 0.5625).
- **Training:** full fine-tuning with AdamW in mixed precision, 16 bytes a parameter. LoRA and QLoRA train about 0.5% of the parameters at those 16 bytes.
- **Inference:** the KV cache (grouped-query attention, a quarter of the heads).
- **Training activations:** gradient checkpointing assumed (Korthikanti et al. 2022).
- **The runtime:** 0.5 GB for CUDA's own context, plus 10%.
- **The verdict:** "fits" up to 85% of the card, "tight" up to 100%, else "does not fit". Frameworks differ by a few GB.
- **The model's shape** (layers, hidden size) comes from its own `config.json` when it is on this machine (`rlm-qwen3-8b-v0.1` for "qwen3 8b"), else from its size class, said.
- **The card:**
  - a known card's memory, or the size said ("24gb");
  - "my GPU" is this machine's, read by `local_llm.read_gpu`;
  - Kaggle and Colab are a T4.
- **Training with no method named** is answered three ways: full fine-tuning, LoRA and QLoRA.
- **A mixture of experts** is counted whole, the layers its experts share counted once: Mixtral 8x7B is 46.7B (published), not 8 x 7 = 56. Any other N x M is M x (0.22 + 0.78 N), which gives 46.9B and 142B for the two published ones.
- **Measured against published practice:** `vesper eval --memory-fit` (`eval/golden/memory_fit.yaml`, 12 cases whose answer is published or plain arithmetic, written before the calculator was trusted). 12 of 12 agree. The first draft counted the activations twice and trained 1% of the parameters, and so said QLoRA of a 65B model "does not fit" one 48 GB GPU, which the QLoRA paper's abstract shows working.

### 8.5 A Hugging Face dataset

- **One read of the dataset's public record**, the id through the egress gate.
- **Only the fields said are asked for** (`expand[]=`). The whole record lists every file: `allenai/c4`'s is 69,221 files and 4.6 MB, over the 2 MB a listing may be (found live; with the fields only, it is 31 KB).
- **The format** is the Hub's own `format:` tag. Only without one are the files' names read, up to 16 MB of them. A compressed file says what it holds (`.json.gz`: "json (gzip)"). Past 16 MB the result says the names were not read; it never fails.
- **The licence's verdict** is by rule over its id (`capabilities/tools/licences.py`): permissive, share-alike, use-restricted (OpenRAIL), non-commercial, no-derivatives, custom (Llama, Gemma), unknown, or none ("by default nobody may reuse it: ask its authors"). It says what that family of licences usually allows. It is not legal advice.
- **vesper downloads no dataset.** "Download the dataset X" goes to the wish list (an anti-trigger), and `hf.download` stays models only.

### 8.6 Measured (on battery)

A synthetic file: 50,300 rows of JSON Lines (31 MB, 300 exact duplicates, a synthetic address in one row of 997).

| What | p50 | p95 |
|---|---|---|
| `data.inspect`, a 6-row file, through the executor with its checks | 3.0 ms | 3.8 ms |
| `data.inspect`, the 50,300 rows | 2.7 s | 2.8 s |
| The same, counted with Qwen3.5-2B's own tokenizer (4,985,136 tokens) | 6.1 s | 6.1 s |
| The same rows as Parquet (9.5 MB) | 2.4 s | 2.4 s |
| `data.split` 90/5/5: the plan | 837 ms | 852 ms |
| `data.split`: apply with its checks | 3.8 s | 3.8 s |
| `data.convert` to CSV: plan, then apply with its checks | 399 ms, 2.3 s | 423 ms, 2.3 s |
| `data.convert` to Parquet: plan, then apply with its checks | 394 ms, 921 ms | 404 ms, 926 ms |
| `ml.memory_estimate`'s handler, a size only | 1.9 ms | 3.0 ms |
| The same, the shape read from a `config.json` on this machine | 2.9 ms | 4.3 ms |
| `ml.memory_estimate` through the executor with its check | 3.5 ms | 4.8 ms |
| The five needs readers, on every request | 0.02 ms | 0.05 ms |
| `hf.dataset_info` live, seven public datasets 1 s apart | 645 ms | slowest 1,387 ms (`allenai/c4`) |

**Found while measuring:**

- **The personal-data scan read the first 20,000 rows one by one.** That was 10 s of a 12.8 s inspection, and it never looked at the rest of the file. It now reads the sample described in 8.2: 3.0 s.
- **A column's statistics were built for every value** (`setdefault` makes its default each time): 3.0 s became 2.6 s.
- **`hf.dataset_info` failed on `allenai/c4`**: its record exceeded the listing cap (8.5).
- **Mixtral 8x7B was counted as 56B** (8.4).

**Routing (golden set v50):**

- **The entries:** 22 dispatch entries (dsi-01..07, dss-01..03, dsc-01..03, gpm-01..06, hds-01..03; dsi-01 and gpm-05 run end to end) and ten boundaries (neg-263..272). 584 entries in all: routing 93.7%, recall@1 94.7%, 0 wrong.
- **The probe found five misses, each fixed by a trigger behind its words-only needs reader:**
  - "what fields does reviews.json have" had gone to a model at 0.724, and "does support_chats.csv have any emails in it" at 0.705;
  - "how many examples are in finetune.jsonl" was asked to clarify at 0.783;
  - "change feedback.tsv to csv" was a close call with `doc.convert` (0.825 against 0.789);
  - "can I use the teknium/OpenHermes-2.5 dataset commercially" was asked to clarify at 0.762;
  - "will mixtral 8x7b fit on an a100 80gb" was at 0.670 (no word boundary inside "8x7b").
- **The look-alikes found three readings, fixed in the readers:**
  - "what columns should my users.csv have" is a design question, not an inspection;
  - "the 3b plan will run late" and "what size dataset do I need to fine-tune a 7b model" are not memory questions. A load verb counts only when it is aimed at a card, a platform or this machine; otherwise the words must say memory, VRAM, or "fit".
- **Replay** of the owner's last 30 days: 0 of 475 decisions change.

**For the owner: `neg-228`.** "how much gpu memory does a 7b model need for inference" (v43, feature 1) was written to keep the Kaggle quota off a memory question, when nothing answered one. `ml.memory_estimate` is built for exactly that question and takes it, so `vesper eval` counts a false dispatch of 0.2%. A negative flips only with the owner's yes, so it stays as written and is listed under `known_misses` until they answer. Its own risk is still tested by `gpm-06`: a memory question naming Kaggle goes to the calculator, never the quota.

**Answered (2026-10-18, golden v53): the owner said "flip neg-228".** It now expects `ml.memory_estimate`, and its old job passed to a fresh boundary, `neg-293` ("how many gpu hours does a 7b fine-tune take on kaggle": never the quota, and a question about time is not one about memory). Probing for that replacement, before any fix, found the calculator taking questions about time, speed and cost aimed at a card or platform, and a card's own memory with no model named ("how much vram does an a100 have"): `neg-293..296`, written first, failed on today's code (4 wrong). `ml.memory_estimate` 1.1.0's reader (`core/datawords.memory_asked`) now refuses both, while memory words or "fit" still count ("how much vram and how long to fine-tune a 7b model on kaggle" stays a memory question). v53: 638 entries, routing 94.4%, recall@1 95.1%, **false dispatch 0.0%**, 0 wrong; replay of the owner's last 30 days: 0 of 546 decisions change against `main`.

### 8.7 Decided

- **Splits by content hash, not by shuffle** (8.3): reproducible, stable as rows are added, and free of leaks.
- **Personal data by a sample** unless asked about. The sample covers the whole file in a bounded time (the gate's rules cost about half a second a thousand rows on battery); the old scan read only the beginning of a file.
- **Only tokenizers already on this machine.** Counting never downloads one.
- **Not built:**
  - removing duplicates (inspection counts them, and "remove duplicates from leads.csv" goes to the wish list);
  - filtering or sampling rows, and near-duplicate detection;
  - checking a file against a declared schema;
  - downloading a dataset;
  - the dataset viewer's statistics.

  Each waits for evidence on the wish list.

### 8.8 Tests

`tests/test_datasets.py` (81) covers:

- **the words:** inspecting, splitting and converting asked for; a memory question read (model, method, precision, card), and look-alikes that are not one; a Hugging Face dataset named with the word "dataset";
- **inspecting:**
  - JSON Lines, CSV, JSON and Parquet, and what is refused;
  - tokens with a tokenizer on this machine;
  - the personal-data sample, which is seeded, spread over the file, covers every row when the file is smaller, and grows when asked;
  - the inspection's check;
- **splitting:**
  - reproducible, disjoint and undoable;
  - indifferent to the rows' order;
  - ratios that must add up, and too few rows for a part;
  - a source changed since the plan never written from;
- **converting:** to CSV and back; CSV to JSON and what is refused; Parquet's round trip and a mixed column refused; a tampered conversion failing its check;
- **the calculator:**
  - the published cases;
  - training answered three ways;
  - a model's shape from this machine;
  - this machine's GPU (through a stand-in reader) and an unknown card;
  - a mixture of experts;
  - the estimate's check;
- **licences and Hugging Face:**
  - what each family of licence allows;
  - a dataset's record;
  - a format tag that makes the file list unneeded, file names when there is none, and a list too long to read;
  - a model's licence and formats.

---

## 9. Deeper Google (`gcal.free_slots`, `gcal.block_focus`, `gmail.triage`, `reminders.from_mail`, `tasks.sync_google`; Drive folders in the corpus)

### 9.1 What it does

| Capability | Class | Asked as | What happens |
|---|---|---|---|
| `gcal.free_slots` | TOOL, NETWORK, AUTO | "when am I free on thursday", "do I have a free hour this afternoon", "am I free at 4pm on friday" | the free stretches of the owner's Google Calendar in the window asked, as long as asked; or whether one moment is free and until when |
| `gcal.block_focus` | ACTION, CONFIRM, reversible | "block 3 hours of focus time on thursday", "protect two hours for deep work tomorrow morning" | an event nobody else is on, shown as busy, in the first free slot of the window (or at the time said); the gate shows the exact time |
| `gmail.triage` | COMPOSITE (`gmail.unread`, then `model.triage_mail`) | "sort my inbox", "summarise my unread emails", "check my mail for action items" | the newest unread mail read **on this machine only**: what each mail asks the owner to do, numbered, and two sentences on each newsletter |
| `reminders.from_mail` | TOOL, CONFIRM, reversible | "make reminders from the action items", "turn action items 2 and 4 into reminders" | the last sort's action items (all, or those numbered) kept as reminders, each with the day its deadline says |
| `tasks.sync_google` | ACTION, CONFIRM, reversible | "sync my reminders with google tasks", "sync google tasks" | the reminders and a Google Tasks list named "vesper" brought in step, both ways |

**Drive** is a source of the corpus, not a capability: `vesper corpus add --drive NAME [--local-only]`, `vesper corpus remove --drive NAME`; every index run (`vesper corpus index`, `corpus.reindex` 1.2.0 and its nightly trigger) copies what changed first.

### 9.2 New permissions are the owner's call

The recommendation said each needs a new permission, and that it is the owner's call. So two scopes are **optional**: `vesper google auth --with drive` (`drive.readonly`) and `--with tasks` (`tasks`); without them, the sign-in asks for the same three as before. A later sign-in keeps what was granted (a Testing client signs in again weekly), `--without NAME` drops one, and `vesper google status` lists "not asked for". What needs a permission it lacks says the command (`google.NotGranted`). Google's own 403 is read by its machine reason, never its prose: `ACCESS_TOKEN_SCOPE_INSUFFICIENT` gives the same command, and `SERVICE_DISABLED` says to switch the Drive API or the Tasks API on in the owner's Cloud project. Free time, focus time and the inbox sort need nothing new (`calendar.events`, `gmail.readonly`). `gmail.modify` is not asked for: the sort changes nothing in Gmail. The record: `documents/google-integration-decision.md`, "Deeper Google".

### 9.3 Free time and focus time

- **The words, by rule** (`core/slotwords.py`):
  - free time is asked with "free", "availability" or "open slots" and a time or a day ("when am I free" stands alone);
  - leisure ("in my free time"), a product's availability, freeing up space and a free tier never count;
  - the days are the reminders' own rules, or this week, next week, the weekend, or the next N days; the hours are a part of the day (morning 9-12, afternoon 12-17, evening 17-21), "between 2pm and 5pm", or the working day (9:00-18:00, said in every answer);
  - the length is "an hour", "90 minutes" or "half an hour" (30 minutes for free time, an hour for focus, said at the gate);
  - a day the reminders' rules cannot read for sure ("next friday", "at 3") is a question, never today instead.
- **Busy is what Google says is busy.** An event shown as free (as all-day events are by default), one the owner declined, a cancelled one and a working-location note never count; out-of-office does. Today starts now, on the quarter hour.
- **What is said aloud** names an event only when the egress gate rates its title NORMAL ("a private event" otherwise), as the calendar alerts do.
- **`free_slots_hold`** re-derives every slot from the result's own times: inside the window, as long as asked, clear of every busy event.
- **A focus block** is `gcal.create_event`'s path (the remote journal, its checks, `vesper undo` deletes it). At the time the words say, the plan notes what it overlaps.
- **Dividing the work with `calendar.agenda`** (the local `.ics` files, which stay as they are). "am I free this afternoon according to my calendar" stays the agenda's example. A question about one clock time is the free-slot check's (a tie, 0.890 against 0.855, before its trigger). `calendar.agenda` 1.1.0 leaves leisure out too.
- **Structure for neighbours.** `gcal.create_event` 1.1.0 leaves focus time to the block, which finds the slot itself.

### 9.4 Sorting the inbox, on this machine only

- **Fetching** (`gmail.unread`): the newest 8 unread messages in the inbox, nothing marked read (`gmail.readonly`), CRITICAL values masked and secrets redacted before anything reads them, and cut to the local model's context (700 characters of a mail, 1,000 of a newsletter: about 2,000 tokens).
- **Newsletters are told by their headers**, never by a model: `List-Unsubscribe`, `List-Id`, `Precedence: bulk`.
- **The local model only** (`model.triage_mail`, prompt `triage-2`). Its handler is `local_only`, so the executor offers it the local rung alone (`core/executor.py`, beside `reads_images`). No mail of the owner's reaches a hosted model from here, whatever its sensitivity; without the local model nothing is read, never a hosted rung instead (tested).
- **Grounded or dropped**, by rule (`read_answer`):
  - an action item comes only from a mail that asks something, by its form: a question, a polite ask, an imperative, never "no action needed";
  - its words must mostly be the mail's own subject and body, and its names the mail's or the sender's;
  - its deadline must be written in the mail; a deadline the model wrote into the action instead is taken back out when the mail holds it;
  - every number in a summary must be in its newsletter.

  What is not grounded is dropped and counted.
- **Reminders from mail** (`reminders.from_mail`) are made only when asked, after the gate. The words are a model's reading of the owner's mail, not the owner's own (the reminders' "never inferred" rule). It takes the newest executed sort within 24 hours (`TraceStore.latest_result`, live rows only). Each day is read by the reminders' rules from the deadline as written, one already kept is left as it is, and forget and purge reach every reminder made (`reminder_ids`).
- **Structure for neighbours.** `gmail.search` 1.1.0 leaves "action items" to the sort.

### 9.5 Google Tasks

- **Both sides read**, every change listed at the gate:
  - an open reminder with no task gets one (its words and its day: Google Tasks keeps no time);
  - a reminder done or cancelled here completes its task;
  - a task completed there marks its reminder done;
  - a task the owner added to the list becomes a reminder (their own words);
  - a deletion on either side is unlinked and said, **never recreated** (two places recreating each other's deletions is how a sync loops).
- **Undo:**
  - each change in Google is a `remote_changes` row (service `gtasks`); `vesper undo` deletes a task vesper added and reopens one it completed, only if unchanged since (its etag; the owner's own later edit is left alone, tested);
  - the list stays;
  - the gate gives every way back, the reminders' own commands included (`confirm.decide` now joins each change's distinct undo sentence; one-change plans read as before).
- **Links, ids only.** Which task stands for which reminder is kept in `data/google/tasks.json`. A task vesper made says so in its notes ("vesper reminder N"), so lost links are found again, never a second task.
- **One task for Google Tasks.** "add buy milk to google tasks" is `reminders.create` 1.5.0, which keeps it here and says that "sync google tasks" puts it there. It had reached `reminders.complete` at 0.882; that and `reminders.cancel` 1.1.0 now never take a request that adds.

### 9.6 Drive in the corpus

- **A mirror, then the ordinary index.** `vesper corpus add --drive NAME` finds the folder by its exact name (two of one name is a question), its id, or "My Drive". The folder is copied into `data/corpus/drive/<id>/`, which is added as an ordinary source. Chunking, the egress gate's classification of every chunk, `--local-only`, retrieval and forgetting are the corpus's, unchanged.
- **What is copied:**
  - a Doc is exported as Markdown with its embedded pictures left out, a Sheet as an Excel workbook, Slides as PowerPoint;
  - a file the corpus reads is downloaded as it is (`web.request_bytes`: the token as a header, no redirect, streamed and capped, `TooLarge`);
  - anything else is left out and counted.
- **Incremental by `modifiedTime`.** A file gone from Drive is taken out of the mirror. A file keeps its mirror name while it fits, so renaming one of two same-named files never moves the other (found by a test). A file that cannot be fetched keeps its earlier copy.
- **Never in the way of the local index.** Offline or without the permission, Drive is not read and the reason is said; the files on this machine are indexed as ever.
- **The mirror is plaintext on this disk**, like the library's copies. `vesper corpus remove --drive` deletes it outright, since recycling it would keep a second plaintext copy.

### 9.7 Measured

The inbox sort on its slice (`vesper eval --mail-triage`, `golden/mail_triage.yaml`: 21 synthetic messages in 3 batches, written before the local model read any; each batch read 3 times; the local Qwen3.5-2B; on battery):

| Prompt and rules | Readings read | Asks found | False asks | Deadlines kept | Newsletters summarised | Dropped | p50, slowest |
|---|---|---|---|---|---|---|---|
| `triage-1`, 1 reading each (AC) | 3 of 3 | 7 of 9 | 0 of 6 | 3 of 6 | 4 of 6 | 5 | 9.1 s, 16.1 s |
| `triage-2` (AC) | 2 of 9 | 5 of 27 | 1 of 18 | 1 of 18 | 4 of 18 | 1 | 20.6 s, 30.3 s |
| `triage-2`, a bare list of items read (AC) | 9 of 9 | 22 of 27 | 4 of 18 | 8 of 18 | 18 of 18 | 6 | 14.3 s, 15.3 s |
| **`triage-2` and the ask-form rule, deadlines from the action (used)** | 9 of 9 | 23 of 27 | **0 of 18** | 10 of 18 | 18 of 18 | 8 | 7.5 s, 12.4 s |

- **Found while measuring:**
  - `triage-1`'s actions were often a bare verb ("review"), which grounding rightly drops;
  - under `triage-2` the model answered with a bare JSON list, which the first parser could not read (7 of 9);
  - quiet mails got action items ("View your monthly statement" from "your statement is now available"), now refused by the mail's form;
  - deadlines were written into the action instead of `due`.
- **What these numbers are not.** The ask rule was written after reading the model's mistakes on this slice, so its 15 of 15 agreement there is not an independent measure. Twelve fresh mails in `tests/test_mailtriage.py` check it beyond the slice. One deadline ("next Monday") can never be kept as a time by design: the reminders' rules refuse "next <weekday>".

The rest, against recorded services (the tests' fakes; on battery). Google's own round trips come on top: `gcal.*` measured them live on 2026-10-09 at about 450 ms a read and 1.3 s a create.

| What | p50 | p95 |
|---|---|---|
| `gcal.free_slots`, a week of 40 events, through the executor with its check | 3.5 ms | 4.8 ms |
| `gcal.block_focus`: plan, then apply through the journal | 1.2 ms, 1.4 ms | 1.7 ms, 2.0 ms |
| `tasks.sync_google`, a later sync (4 changes among 50): plan, then apply | 5.9 ms, 17.9 ms | 7.0 ms, 22.9 ms |
| `tasks.sync_google`, a first sync of 50 reminders: plan, then apply (51 journalled changes) | 4.8 ms, 148 ms | |
| Drive, a folder of 200 files: the first sync (150 fetched, 50 left out); unchanged | 179 ms; 45.5 ms | |
| `gmail.unread`, 8 messages, through the executor with its check | 5.0 ms | 6.5 ms |
| `reminders.from_mail`, 5 action items kept | 16.6 ms | 23.8 ms |
| The six needs readers, on every request | 0.02 ms | 0.03 ms |

**Routing (golden set v51).**

- **The entries:** 23 dispatch entries (gfs-01..07, gbf-01..04, gtr-01..04, rfm-01..03, gts-01..03, rgt-01..02) and twelve boundaries (neg-273..284). 619 entries in all: routing 94.0%, recall@1 95.0%, refusal 92.2%, 0 wrong. The false dispatch is still only `neg-228`, the owner's question from section 8.
- **Probes fixed by structure:**
  - "do I have time for a quick sync on wednesday" (asked at 0.775) and "when could I squeeze in a call tomorrow" (a model's answer at 0.694): the free-time reader and trigger;
  - "am I free at 4pm on friday" (a tie with `calendar.agenda`): one clock time;
  - "add buy milk to google tasks" (`reminders.complete` at 0.882) and "any action items in my inbox" (`gmail.search`): the anti-triggers in 9.4 and 9.5.
- **Replay** of the owner's last 30 days: 0 of 475 decisions change.

### 9.8 Decided

- **The sort is local only, whatever the mail's sensitivity**, stricter than the record's rule ("personal mail to the local model only"), as the recommendation said.
- **Action items become reminders only when asked**, after the gate: the model's reading is never kept on its own say.
- **One list, vesper's, kept in step only when asked.** A sync on a schedule would change the owner's Google account unasked, so it is not built; the owner's later decision if wanted.
- **Focus time is an ordinary busy event.** Google's own `focusTime` event type works only in Workspace accounts.
- **Not built:**
  - Gmail labels, archiving or marking read (`gmail.modify`);
  - drafting a reply from a thread;
  - Drive change notifications (the index run reads what changed);
  - sharing anything in Drive.

### 9.9 Tests

- **`tests/test_slots.py` (40):** the free-time and focus words and windows; free slots around what Google counts as busy, all-day events, today from the quarter hour, one moment; private titles never said; the check catching a slot over a busy event; a focus block in the first free slot, journalled and undone; an overlap noted; no room said; an hour by default; the parameters from the words, with "next friday" a question.
- **`tests/test_mailtriage.py` (50):**
  - the words;
  - newsletters by headers;
  - the fetch: numbered, masked, cut, nothing changed;
  - grounding: names, the sender vouching for a name only, deadlines, numbers, the ask-form rule on twelve fresh mails;
  - a bare list of items read;
  - the whole sort on a fake local server, with **no hosted provider ever asked**, and without the local model nothing read;
  - a ladder with no local rung refused;
  - reminders from mail: all, numbered, already kept, forget reaching them;
  - the trace query on live rows only.
- **`tests/test_gtasks.py` (18):**
  - the words;
  - the first sync, both directions, undo leaving the owner's own edit alone;
  - lost links found again; deletions unlinked;
  - the permission refused in words;
  - through the executor, and the gate giving every way back;
  - one task for Google Tasks kept as a reminder and said so.
- **`tests/test_gdrive.py` (8):** a folder found by name or id, never picked; added and removed; the mirror's exports, downloads, unchanged, renamed and gone files, caps and failures; offline and unpermitted said; a Drive folder indexed like any folder, `local_only` kept; the command; ids only in the manifest.
- **`tests/test_google.py` (+5):** optional scopes asked only when named, kept and refused in words; Google's 403 read by its reason; a download carrying the token as a header, following no redirect, capped.

---

## 10. vesper writes its own tools (`factory/`, `safety/sandbox/docker.py`, `vesper factory`, `factory.proposals`)

The plan's Phases 7 and 8 (Flywheel A), as recommended: vesper groups the wish list into needs, writes a tool for one with its tests, validates it in a Docker sandbox, and **nothing exists until the owner approves it**. Two boundaries hold in code: the factory writes capabilities, never core logic (invariant 9), and what it writes runs nowhere but the container until approved (invariant 7).

### 10.1 What it does

| Step | Command | What happens |
|---|---|---|
| set up | `vesper factory setup` | Docker fetches `python:3.12-slim`, pinned by its digest (about 45 MB; asked first), then the sandbox image is built from it, offline, with pytest copied from vesper's `.venv`; a self-test container must find no network and a read-only disk |
| group | `vesper factory gaps [--show]` | the wish list's instructions grouped by meaning on this machine; each group's kind, requests, conversations, and whether a tool may be written for it, else why not. `--show` adds the group's keywords and requests (the owner's own words, at their terminal only) |
| write | `vesper factory propose N [--anyway]` | shows exactly what leaves and asks; a free hosted model writes the tool and its tests; vesper builds the spec; validated in the container; one regeneration with the reasons if it fails |
| review | `vesper factory list`, `show P` | where each proposal stands; all of one: what validation found, a checklist, its code, its tests, its spec |
| decide | `approve P`, `reject P`, `dismiss N` | approval runs the golden set with and without it, then asks for the id to be typed; only then are four files written into vesper's tree; reject sends the proposal's folder to the Recycle Bin; dismiss never proposes for a group |
| undo | `vesper factory rollback ID` | the approved tool's four files moved to `manifests/capabilities/.versions/` (three versions kept), its group reopened |

In words, only what the factory holds: **`factory.proposals`** (TOOL, AUTO, in process) answers "what tools could you write for me", "what's waiting in the capability factory", "propose a tool for my wish list" with counts and ids. "Teach yourself to convert csv files" is answered by rule with how the factory works. Proposing, approving and rolling back are typed at a terminal only, never from words, the page, a voice or a trigger. The morning briefing (`vesper briefing`) counts groups ready for a tool and tools waiting for review.

### 10.2 The Docker sandbox

The plan's prerequisite for any generated code. **`safety/sandbox/docker.py`** is a `SandboxBackend` with `Isolation.CONTAINER`. `select_backend` already refused untrusted or `generated` code anywhere weaker; it now names Docker's state in the refusal. Every limit is one of `docker run`'s own flags, enforced by Docker:

- **network**: `--network none` (measured: a connection and a DNS lookup both fail inside);
- **filesystem**: `--read-only` root; the code, the inputs and vesper's own `_child.py` mounted read-only; one writable output folder; a 256 MB `/tmp` in memory (`noexec`);
- **memory** `--memory` with `--memory-swap` the same (measured: 600 MB under a 256 MB cap is killed, exit 137); **cpu** `--cpus`; **processes** `--pids-limit 256` (measured: the 16th of 40 under a cap of 16 refused);
- **privileges**: `--cap-drop ALL`, `--security-opt no-new-privileges`, user 65534;
- **timeout**: the container is named and killed at the deadline with `docker kill` (killing the client leaves a container running), then removed;
- **logs**: `--log-driver none`, so Docker keeps nothing a tool printed (streamed output still reaches vesper: checked).

Nothing of vesper's environment enters: no key, no path, only the image's own variables. A path in the parameters is mapped to its mount and back (`PathMap`); a mount's source is CSV-quoted as Docker reads it (a folder named "a,b dir" mounts). Docker's own exit codes are said in words (125: it could not start the container; 137: over its memory, or stopped).

**The image** is `vesper-sandbox:<hash>`: the pinned base, pytest 9.1.1, pluggy, iniconfig, packaging and pygments copied from vesper's `.venv` by their own install records, compiled inside by the container's Python, `--network none`, `--pull=false`. The tag hashes the base, the packages' versions and the Dockerfile, so a newer pytest in `.venv` means a new image, never a stale one taken for it. Runs use the image's id. Measured: pytest imported in 1.0 s read over the Windows mount, 0.63 s baked into the image.

**Docker Desktop's `docker.exe`** is `KNOWN_BINARIES["docker"]`, a written exception to "project-local" like `claude_code`: Docker is the sanctioned sandbox (CLAUDE.md), installed by the owner. Reviewed code never asks Docker anything: `select_backend` tries backends from the least isolated, so the pass-through answers first. Conftest's `never_a_real_docker` makes Docker "not installed" in every test; `VESPER_TEST_DOCKER=1` runs the live test.

### 10.3 The guard

`SandboxRequest.confine_writes` installs an audit hook (PEP 578, `_child.install_guard`) before the code is imported. It refuses with `PermissionError`, an `OSError`:

- writing, removing, renaming, truncating or changing permissions outside the run folder and a temporary folder of its own (the pass-through child gets a private `TEMP` inside its scratch folder; the runner's processes get theirs);
- the network (every `socket` event, `urllib`, `http.client`, mail, FTP), starting or signalling a program, native code (`ctypes`), and changing the registry.

It runs for factory code in the container, and on the factory's approved tools forever after (`core/executor.MADE_PACKAGE`: every handler under `vesper.capabilities.made.`). It is a guard against a tool doing what it should not, **not a boundary against code written to escape it**: that is the container's job, and the owner's review. Found while building, under pytest itself: pytest sets `PYTEST_VERSION` (`os.putenv`, now allowed: a process's own environment reaches only children, and starting one is refused) and opens the null device for writing (allowed: on Windows `abspath("nul")` is `\\.\nul`, compared both ways).

### 10.4 The gap detector

`factory/gaps.py` reads the wish list as `vesper gaps` does (`TraceStore.unmet_requests`, live rows only, now with each request's `session_id`). It keeps the **instructions only**: a question went to a model, a capability that could not run is not a missing one. It groups them by the resolver's own stored vectors (`TraceStore.vectors_for`; a request without one is embedded locally, or counted and left out):

- **HDBSCAN** with `min_cluster_size=3`, `min_samples=3`, without the single-cluster option; then the bootstrap analysis's rule: a member under 0.60 to its group's centre goes back to the one-offs;
- **when HDBSCAN finds no group at all** (four phrasings of one need are too few for its density), requests within 0.78 of a group's centre make one, if every pair in it is at least 0.70 alike;
- **conversations**, never messages: three phrasings in one sitting are one need;
- **keywords** by class-based TF-IDF, locally; never a model;
- **the kind** from the side-effect rules' own signals (`kind_of`): TOOL (find, read, compute, make a new file from one), NETWORK, or ACTION (anything changing what is there); the group takes its commonest kind, a tie the stronger one.

A group is **actionable** at three conversations, as a TOOL, and not a near miss (its closest capability reached the resolver's floor, 0.76: improve that one). The factory never writes an ACTION or a networked tool.

**Stored** in `data/factory/factory.sqlite`, encrypted with the trace key (a group's keywords are the owner's words). A group keeps its number while most of its requests stay together (half shared), so `propose 3` means the same group tomorrow. A closed or dismissed group is never reopened by a new look.

### 10.5 Writing a tool

`factory/generate.py`, prompt **`factory-2`**, through `ModelRuntime` (the governor, the egress gate, the breaker; one repair, then one rung up). The ladder's hosted rungs only: the local 2B model never writes code.

- **What leaves**: the group's requests stored NORMAL that the gate still rates NORMAL (the rest stay, counted), vesper's capability ids, the closest one's description and the contract. Nothing of the owner's files. `propose` shows exactly this and asks before anything is sent.
- **What the model writes**, as one JSON object: the id (`made.<name>`), one sentence, examples and anti-examples, inputs and outputs (types only; a file it reads is the only path), `tool.py` (one `run(...)`; the standard library from a fixed list; no network, programs, deleting, moving, eval, or work at import time; `ValueError` with a reason) and `test_tool.py` (pytest, `from tool import run`, at least four exact assertions, files in `tmp_path`).
- **What vesper decides** (`build_spec`): class TOOL, AUTO, no network, side effects from the inputs and outputs (a file output means FILESYSTEM_WRITE inside its run folder), a sandboxed handler `vesper.capabilities.made.<name>:run`, `output_matches_schema` (and `file_exists` for a file), the cost measured in the container, a smoke test pointing at its own tests. Inputs read by the rules first: a file path from the words (`must_exist`), a choice as a choice, text as a quoted term then the model extractor (grounded, NORMAL only), numbers by the extractor.
- **Checked by rules** (`check_answer`), and repairable:
  - the JSON's shape; an id that is new; examples and anti-examples in its own words (never a request: found live, below);
  - inputs and outputs; the code and tests through the scan; `run`'s signature against the inputs;
  - vesper's own spec validator;
  - no existing capability's trigger firing on one of its examples (the registry's own check: found end to end, below).
- **The scan** (`factory/scan.py`) reads the syntax tree, an allowlist: standard-library modules from `ALLOWED_IMPORTS` only (no `os`, `subprocess`, `shutil`, `socket`, `ctypes`, `pickle`, `importlib`, `sqlite3`); no `eval`, `exec`, `compile`, `__import__`, computed `getattr`, double-underscore names; no deleting, renaming, linking, unpacking or permission changes; at import time only imports, definitions and constants (a short list of constructor calls); pytest's own marks only (vesper's suite runs `--strict-markers`); 400 lines and 16,000 characters a file.

### 10.6 Validation, in the container only

`factory/validate.py` lays out one code folder (vesper's runner, the proposal, its mutants) and makes **one** sandbox request as `CodeTrust.UNTRUSTED`, which only the Docker backend may run. `factory/runner.py` is vesper's own (standard library only), run inside through `_child.py`, each step its own process under the guard:

1. **its tests** must pass, at least three, read back from pytest's JUnit report;
2. **the mutation gate** (`factory/mutate.py`): up to twelve small changes made on the syntax tree inside functions (comparisons, arithmetic, `and`/`or`, a `not` or minus removed, a number plus one, a condition turned), spread evenly and the same every time; its tests must catch at least 60% (chosen before any tool was written; a chunk size of 8192 against 8193 cannot change a checksum, so some survivors mean nothing, and the report lists every one for the owner);
3. **the logged requests**: each routed by today's resolver with the new tool beside every capability (no model; it must reach at least one), its parameters read from its words by the same rules, and, when a file it names is still here, run on those very files (mounted read-only); each answer checked against the spec's output schema and dropped.

Everything a tool writes stays in the container's memory: nothing of a logged request's output reaches the disk, and the report keeps ids, verdicts and numbers, never a request's words or an answer. On a failure, **one** regeneration gets the reasons: the tests' own messages (on data the model wrote), the mutations its tests missed, how many logged requests did not reach it or raised (by type only). The reasons are gated at NORMAL before they leave; then it stops.

### 10.7 The owner's approval, and taking it back

`factory/approve.py`, typed at a terminal only:

1. the proposal **passed validation**, and its files are **byte for byte** what was validated (SHA-256 each);
2. its id is new, and its four files land only in `capabilities/made/`, `capabilities/specs/made/`, `tests/made/`, `manifests/capabilities/` (`ALLOWED_PLACES`, checked in code; a path escaping with `..` is refused);
3. **the golden set** with and without it gains **no wrong decision** (`golden_delta`: `vesper eval`'s own scoring, embeddings computed once for both);
4. the owner **types the capability's id**.

Then the files are written, with LF line ends and never over a file: the module; the spec (vesper's, ACTIVE, its provenance in comments); the tests, importing the tool from its new home; and a manifest (proposal, model, prompt, validation counts, the golden delta, `approved_by: user`, each file's SHA-256, **never a trace id**: those stay in the encrypted store). The registry is loaded and the new tests run, each in a fresh process on the tree written to. If either fails, everything written goes to the Recycle Bin. **vesper never commits**: it says `git add` with the four paths. Daily use is the pass-through sandbox under the guard (10.3).

### 10.8 Forgetting

`vesper forget` of a wish-list request removes every group holding it (its keywords are that request's words) and every proposal of those groups not yet approved, with its folder. Forgetting a `vesper factory propose` row removes its proposal and reopens its group. `safety/derived.py`'s stores gain an optional `by_ids` remover, so a store built from requests' words is reached by their trace ids; `forget` and `purge` pass them. An approved tool is the owner's own reviewed code in vesper's tree and stays; its manifest holds no trace id.

### 10.9 Measured

All on this laptop, on battery (times are upper bounds), Docker Desktop 29.1.5.

**The sandbox.** A function that returns at once, 20 runs after 2: in a container p50 737 ms, p95 819 ms (guarded 726 and 777 ms); through the pass-through child, for comparison, 421 and 456 ms. The base is 43 MB to fetch and 179 MB on disk; the sandbox image is 198 MB.

**The gap detector** on its slice (`vesper eval --factory-gaps`, `golden/factory_gaps.yaml`, 26 synthetic requests in five intended groups and eight one-offs, written before the detector ran):

- 4 groups found, every one pure; 0 one-offs absorbed; 0 groups no one intended;
- 4 requests read as questions and left out, by design;
- word counting (3 conversations) ready; CSV to JSON withheld as a near miss of `data.convert` (0.83), which converts it already; renaming photos an ACTION; three requests in one sitting not ready.
- The sweep that chose this: `min_samples` 1 and 2 pulled a one-off into a group; the single-cluster option merged everything into one group of 15. The fallback: four phrasings of one need alone make one group; six unrelated requests make none.
- What these numbers are not: two labels were corrected after the first run (for facts, the requests unchanged: the slice's file says which), and the clustering settings were chosen on this slice, so it no longer measures them independently. The owner's own wish list is the real test.

**Writing tools, live** (`vesper eval --factory-live`, `golden/factory_generation.yaml`: five synthetic needs of three requests each, with their files, written before any model wrote a tool; the free hosted models; every tool validated in the container):

| Run | Prompt and rules | Passed | Calls | What happened |
|---|---|---|---|---|
| 1 | `factory-1` | 4 of 5 | 11 | every passing answer needed a repair (its examples copied the requests); the word counter's own test asserted 54 for a text of 53 words, twice |
| 2 | `factory-1` | 5 of 5 | 12 | every answer repaired for copied examples; the checksum tool passed on its second writing |
| 3 | `factory-2` | 5 of 5 | 5 | no repairs; the word counter put a request in its anti-examples (2 of 3 requests reached it) |
| 4 | `factory-2`, anti-examples checked | 5 of 5 | 5 | no repairs; the model 2.3-2.9 s and the container 3.0-6.6 s a tool |
| 5 | and the trigger collision checked | 4 of 5 | 10 | the line counter repaired for `data.inspect`'s trigger; the word counter's first writing imported a name `pathlib` lacks (fixed on regeneration); the JSON checker failed twice on its own brittle test (an error message's exact words) |

Every tool was written by Gemini (rung 1) but one in run 5, by Groq after an escalation. The tests caught 2 of 2 to 6 of 9 mutants; the survivors were mostly changes that cannot change an answer (a read's chunk size). What these numbers are not: the slice is small and synthetic, and the prompt and both rules were changed after reading these runs' answers, so the later runs are not independent of the earlier ones.

**End to end** (one live-written tool, `made.file_sha256`, on a scratch copy of vesper's tree, never the repository):

- validated in the container: tests 4 of 4, mutants 2 of 3, 3 of 3 requests reached it and ran;
- approval took 44.8 s: the golden set twice, routing 94.16% with and without it, nothing newly wrong; the registry loaded and its tests passed, each in a fresh process on the copy; four files written;
- run through the executor under its guard: succeeded. Rolled back: its four files under `.versions`;
- a first attempt with the line counter was refused at approval (the registry would not load: `data.inspect`'s trigger), with nothing written; the contract now catches it on the first answer.

**`factory.proposals`**: through the executor with its checks, 12 groups and 5 proposals, p50 36.3 ms, p95 40.9 ms. **The readers** (`teach_asked`, `proposals_asked`) together 21 µs a request.

**Routing (golden set v52).** 7 dispatch entries (fct-01..07) and 8 boundaries (neg-285..292): 634 entries, routing 94.2%, recall@1 95.1%, false dispatch still only `neg-228`, 0 wrong. Probes fixed by structure: "what's waiting in the capability factory" (a close call at 0.782), "which tools did you make for me" (0.779, held down by its own anti-example) and "propose a tool for my wish list" (tied with `gaps.list`) by `factory.proposals`' trigger; "teach yourself to convert csv files" (it had dispatched `doc.convert`) by the resolver's rule. **Replay** of the owner's last 30 days: the only decisions that differ from HEAD are this session's own probe rows (10.10); none of the owner's requests changes.

### 10.10 Found while building

- **A request for a new capability reached a capability.** "Teach yourself to convert csv files" dispatched `doc.convert`. The resolver now offers nothing for such words (`factorywords.teach_asked`), and the orchestrator answers by rule (`_factory_taught`), whatever the route.
- **HDBSCAN's single-cluster option** (added for a wish list that is all one need) merged every file request of the slice into one group of 15. Replaced by the greedy fallback (10.4).
- **The wish list's 0.70 near-miss hint** would have withheld counting words for a 0.724 score against `docx.create_from_markdown`; the factory's bar is the floor.
- **pytest under the guard** (10.3), and **the shared temporary folder**: the guard allowed the whole of `TEMP`, so each guarded process now gets its own.
- **The model copied the owner's requests as examples** in every answer under `factory-1` (10 of 10 needed a repair call). `factory-2` says so beside the requests: 0 repairs in two runs.
- **Told not to copy them into examples, it put one into its anti-examples**, which steers that request away from the tool ("reach 2/3"). Refused by rule now.
- **End to end, the registry refused to start**: `data.inspect`'s trigger fired on one of the line counter's own examples (a line count of a `.csv` file). Approval caught it and wrote nothing. The contract now runs the registry's own collision check on every answer, and the repair fixes it.
- **This session's own dry-run probes** (42 command-line rows today, synthetic words: `--dry-run` traces into the real store) are the only decisions that differ from HEAD in the replay. Removing them is `vesper forget` on real data, the owner's to run; later probes used the resolver in process, which writes nothing.

### 10.11 Decided

- **TOOLs only, never ACTIONs or networked tools.** An ACTION would run outside any sandbox once registered (the strictest review in the project); a networked tool could not be validated in a container with no network. A group of either kind is said and left.
- **The standard library only**, from a fixed list. A tool that needs a package is refused by the scan; widening the list is a change with its own measurement.
- **Approved tools run in the pass-through sandbox under the guard, not in Docker.** The plan says registered tools run outside the sandbox once tests pass and the owner approves; keeping them in Docker would make every use wait for Docker Desktop and cost about a second each. The guard keeps the rules the container enforced, short of a boundary.
- **Grouping on demand** (`vesper factory gaps`, and the briefing reads what was last grouped), never on a schedule: the briefing is said when the shell opens and must stay fast.
- **Typed only**: proposing (what leaves is shown), approving (the id typed) and rolling back. In words, only what the factory holds.
- **vesper never commits** the approved files; the owner does.

### 10.12 Tests

- **`tests/test_factory.py` (72)**:
  - the store's groups and proposals;
  - the detector's kinds, grouping, pruning, fallback, embedding and counting;
  - the scan's refusals, one per rule; the mutants;
  - the contract (drafts, refusals, every repairable problem, the spec vesper builds, the cost, the quarantine's LF and hashes, feedback without the owner's words, anti-examples, trigger collisions);
  - the runner on this machine through vesper's own child, its guard included (tests, mutants, cases, a write outside refused, weak tests letting mutants survive);
  - validation against a fake container: only untrusted, the request built, failures said, the scan first, Docker gone.
- **`tests/test_factory_flow.py` (49)**:
  - proposing (validated, declined, NORMAL only, refused early for each reason, one waiting at a time, one regeneration then stop, a model's refusal);
  - approving (only the factory's places, LF, a manifest without trace ids, the spec loadable, the typed id, a new wrong decision refused, changed files, a taken place, a failed verification taken back);
  - rollback; the places; forgetting; the words; a teach request reaching nothing; `factory.proposals` and its check, through the executor; the command needing a terminal; the status without Docker; `gaps` on a scratch wish list keeping its words back; the briefing's counts.
- **`tests/test_sandbox_docker.py` (17)**: availability and its reasons; reviewed code never asking Docker; every flag and mount; paths in and out; Docker's exit codes; the deadline; the guard in the container; the image tag; the packages copied; the guard for real in the pass-through child (writes, network, programs, removing and moving); one live test (`VESPER_TEST_DOCKER=1`).
- **`tests/test_executor.py` (+1)**: the factory's approved tools run under the guard, and no others.

---

## 11. Capturing what training needs (`core/feedback.py`; ratings by key, button, command and voice; the shadow draw on every answer)

The recommendation: train vesper's own small models (the plan's Phase 9), for example a router or a parameter reader built from the owner's requests; blocked today by missing data, so "start capturing feedback now (one-key good/bad on the page and by voice) so this is possible in a couple of months". **What is built is the capture, not the training.** Phase 9 waits for the data, and for the owner's decisions listed in `documents/fine-tuning-blockers.md` (its update of 2026-10-18 says what moved).

### 11.1 What the owner does

| Where | Good | Bad | Kept as |
|---|---|---|---|
| The page, in the empty request box | `+` (or `=`) | `-` | `key` |
| The page, under a request | "good" | "bad" | `button` |
| `:good` / `:bad` (the page and the prompt), `vesper rate good\|bad` | `:good` | `:bad` | `command` |
| Said aloud (`vesper voice`, the tray's voice, the page's voice) | "good answer", "great answer", "that was helpful", "thumbs up" | "bad answer", "wrong answer", "that was wrong", "that's not right", "not helpful", "thumbs down" | `voice` |

A rating is `explicit_feedback` on the request's own row, as `vesper rate` always wrote it; saying the other one replaces it. Beside it, `implicit_signals.rated_via` (the channel) and `rated_at` (when), so a training set can weigh a deliberate press against a spoken aside and see how long after the answer it came. Nothing leaves the machine, and no model reads a rating.

### 11.2 Rules

- **The one key** rates the page's newest finished request (`state.lastTrace`), only in the empty box, with no Ctrl, Alt or Windows key, while no request is being worked on and no question is showing (so it is never mistaken for the answer still being written, or a question's reply). Typed after anything, it is an ordinary character ("x+"); a request that must begin with `+` or `-` begins with a space. The rated button is marked on its turn.
- **Spoken**, the whole utterance only (`feedback.spoken_rating`; "vesper," before it is allowed). "Great", "right", "perfect", "that's right" and "correct" stay acknowledgements: they mean yes as often as good, and a yes to something else must never become a rating. A longer sentence stays a request ("that was wrong, the meeting is at five" is a correction). A question waiting takes the words first, as always.
- **What a spoken rating is about**: the newest request of the conversation's own front doors, made within ten minutes (`WITHIN_S`): `voice` for `vesper voice` and the tray, `ui` and `ui_voice` for the page (typed, then rated aloud, works). Every writer of the conversation is flushed first (`vesper voice` has one per worker), and the store is read on a connection of the listener's own (`TraceStore.another()`), so a request waiting at the gate on the page's session thread never holds it up. **Never while a task is still running**: the newest row would be the request before, so vesper says "I'm still working: rate it again when it's done." Nothing in ten minutes: "There's nothing from the last ten minutes to rate." Never a guess.
- **`vesper rate` and the prompt's `:good`/`:bad`** now look at every front door a person types or speaks at (`feedback.PERSON`, tied to the other lists by `tests/test_ui_entry_points.py`). **Found**: they read the terminal, the prompt and voice only, so `vesper rate` after an answer on the page rated an older terminal request. Another agent's call over MCP is never the owner's answer to rate.
- **Read back**: `vesper trace --explain` says "rating  good, by key"; `vesper metrics` counts the ratings by channel ("unrecorded" before today).

### 11.3 The shadow sample, recorded (blocker 2)

**Found, content-free, on the owner's store**: 1 shadow row (2026-10-10, the page by voice) against 160 Gemini answers since 2026-09-27 that were neither a pick nor a cache hit. At the 5% rate about 8 were due; 1 or fewer has a chance of about 0.3%, so this is not luck alone. By front door: `vesper voice` 68 answers and 0 shadows, the page by voice 45 and 1, the page typed 38 and 0, the terminal 9 and 0.

The request path draws and writes as designed: a new test (`tests/test_router.py`) samples every answer of a typed request and finds its shadow row one rung up. In the code, the only way a drawn sample leaves no row is a shadow whose background thread dies with its process before its call returns (`drain` waits up to 30 s at a session's close; a closed window gives it no time). The trace could not say which, because a draw left no mark.

**Now every model answer's row says whether it was sampled** (`decision_detail.shadow`: `rate`, `rung_above`, `sampled`), written before the shadow starts (`ShadowRunner.draw`, then `start`). `vesper metrics` prints "N written; S of D answers sampled since the draw is recorded", and `vesper trace --explain` "shadow  sampled at 5%: groq/... asked too". If written stays below sampled, the thread is the loss; if sampled stays far below 5% of drawn, the draw is. Not changed: the rate, the rung above, the background thread.

### 11.4 Measured

On this laptop, on AC power; a scratch store of 5,000 synthetic rows:

| What | p50 | p95 |
|---|---|---|
| A spoken rating end to end (flush, its own connection, the newest request, the write) | 16.4 ms | 21.2 ms |
| A key's or a button's rating, the write queued (the page's request to 127.0.0.1 comes on top) | 2 µs | 3 µs |
| The spoken-rating rule, on every utterance | 2.4 µs | 2.6 µs |
| The shadow draw, on every model answer | 2.3 µs | 2.4 µs |
| `vesper metrics`' read of 5,000 rows with the two new columns | 64 ms | max 71 ms |

`vesper metrics` on the owner's store: 0.84 s for the whole command. It reports 24 ratings in 493 requests (15 good, 9 bad), every one "unrecorded" (given before the channel was kept); 1 shadow written; 0 draws yet.

**The rule on the owner's own words** (counts only): of 256 distinct spoken requests, 207 typed ones and 3,864 imported questions, none would have been taken as a rating (and none was one).

**Live, on the page**: a scratch `vesper ui` (its own home, port 47701) in headless Chrome, driven over the DevTools protocol. A request ("what is my battery percentage", no model) finished; `+` rated it good and left the box empty, `-` bad, `=` good; after "x", `+` typed (the box held "x+"); the turn's "bad" and then `:good` changed it. The scratch store's row ended `explicit_feedback = 1`, `rated_via = command`. **Spoken ratings were not tried with a microphone**: the tests drive the conversation with scripted words; the owner's room is theirs to try.

**Golden set**: unchanged, as it should be (no routing changed): v52, 634 entries, routing 94.2%, recall@1 95.1%, false dispatch still only `neg-228`, 0 wrong; the same as its record.

### 11.5 Decided

- **No prompt to rate, ever.** A person who never rates is never asked; the plan's own rule is one keystroke, because anything longer is not used.
- **A spoken rating is not read back for confirmation**: saying the other one replaces it, which costs less than a question after every rating.
- **The hotkey window has no key of its own**: `vesper rate` reaches its answers now.
- **Not built, still the owner's** (`documents/fine-tuning-blockers.md`): storing the assembled prompts (blocker 1), an answer-quality slice with its own held-out part (3), the training set's place under `forget` (4), the providers' terms (6). Phase 9 itself waits for the data these ratings and shadows start to collect.

### 11.6 Tests

- **`tests/test_feedback.py` (64)**: the spoken phrases (12 good, 11 bad, 23 that must stay requests or acknowledgements); the write and its channel, other verdicts and channels refused; what a spoken rating is about (the newest of the same front doors, the page's family, ten minutes, every writer flushed, no session); `vesper rate`'s front doors; the explorer's lines; the draw on the answer's row (sampled, not drawn, the top rung, a shadow that never wrote); each front door's `rate` (the page, `vesper voice`, the tray).
- **`tests/test_conversation.py` (+4)**: a rating is never a task; an acknowledgement or a correction is never a rating; never while a task runs; without a front door, said and not kept.
- **`tests/test_ui_views.py` (+1, 1 changed)**: the page's route needs the channel and refuses voice; the key, the buttons and the commands.
- **`tests/test_eval_metrics.py` (+1, 1 changed)**, **`tests/test_router.py` (+1)**, **`tests/test_ui_entry_points.py`** (`feedback.PERSON` in the tie).

---

## 12. The page from the phone (`api/remote.py`, `vesper remote`, `:phone`, the `PHONE` surface)

The recommendation: reach vesper from the phone, "a Telegram bot or a page reachable only over Tailscale, so you can ask 'status of my training run?' from anywhere and confirm actions on your phone", which "needs a security design and your decision". **The design is decision 12 of `documents/ui-frontend-decision.md`** (the threat model, the locks, why Tailscale and not Telegram, why not a wider socket). It is built **off until the owner switches it on**; switching it on is theirs.

### 12.1 What the owner does, once

1. Install Tailscale on the laptop and the phone, signed in as themselves.
2. `vesper remote on` at a terminal (typed only; without `--host`/`--login` it reads both from `tailscale status --json` and shows them before keeping anything).
3. `tailscale serve --bg --https=443 http://127.0.0.1:47613` (Tailscale may ask to switch on HTTPS certificates for the tailnet).
4. `vesper ui` on the laptop; `:phone` on its page, then **Pair a phone**; on the phone, open the address shown and type the code within two minutes.

`vesper remote off` refuses every phone at its next call; **Unpair phones** on the laptop's page voids every phone's token; either also ends a phone's open page within 15 s (its event stream re-checks at every event and ping, found reviewing the first build). `tailscale serve --https=443 off` stops Tailscale passing the name on.

### 12.2 What the phone can and cannot do

| From the phone | |
|---|---|
| Every request the laptop's page takes, typed (`ui_remote`) | yes, through the same `run_request` and gates; it joins the page's conversation and every page shows it |
| "Go ahead?" for what asks first (a folder, a calendar event of the owner's own, a reminder from mail, a Kaggle run, a coding task) | yes (`PHONE` may confirm) |
| What always asks (IRREVERSIBLE, ALWAYS_CONFIRM: sending mail, posting, an MCP tool, promoting a trigger) | **never**: its own such request is declined without asking (`not_from_the_phone`); a laptop request's question of that kind may only be answered No from the phone |
| Views, ratings (key, button, command), undo, jobs, reminders, the kill switch's pause | yes |
| Turning triggers back on, the microphone and voice, launch codes, pairing more phones | **no**: the laptop's |

### 12.3 Measured

On this laptop, on battery: the phone's checks 10.0 µs a call (p95 17.5 µs); reading the switch about 0.3 ms (path resolution on Windows), done only for calls not addressed to 127.0.0.1, so the laptop's own calls pay nothing (their round trip p50 1.33 ms against a phone call's 1.63 ms, on the same socket without the proxy). **Live**, through a stand-in for `tailscale serve` written from Tailscale's own source and headless Chrome mapping the tailnet name to 127.0.0.1 (the steps and results are decision 12's): pairing refused a wrong code and took the right one typed in lower case; the phone's request ran as `ui_remote` and appeared on the laptop's page; a folder was asked about and made from the phone, the laptop's copy of the question closing as it answered; the microphone, pairing codes and resuming triggers were refused; both pairing tries left content-free `remote.pair` rows (one failed). **Not tried with real Tailscale** (not installed here).

**Golden set**: unchanged (nothing about routing changed): v52, 634 entries, routing 94.2%, 0 wrong.

### 12.4 Decided

- **The design** (decision 12): the owner's own tailnet through `tailscale serve`, never a wider socket and never a third party's servers; the socket stays 127.0.0.1.
- **Pairing by a short code on the laptop's page**, not the launch link: a one-time 43-character link would have to reach the phone some other way (a message, an email), and a code typed by hand never leaves the two screens.
- **Phones lapse after eight idle hours**, and with every restart of `vesper ui`: a phone left paired in a drawer does not stay a key.
- **No voice from the phone**: the page's microphone streams audio, which never crosses the network; the phone types.
- **Every page shows every event**, as with two windows on the laptop: the phone sees what the laptop's page shows, so the owner can follow and answer from either.

### 12.5 Tests

- **`tests/test_remote.py` (51)**: an open phone stream ended when switched off or unpaired, the laptop's untouched, and an open stream never counted as the phone's use; the switch (names and logins accepted and refused, on, off, a forged file); every lock (the owner's phone let in; Funnel, plain HTTP, no or another login, another origin or site, another name refused with their reasons; the laptop's calls and the laptop's token refused from the phone); pairing (once, two minutes, five wrong tries, a new code voiding the last, idle, unpaired, switched on again); the gate (`PHONE` asks, never confirms what always asks, voice unchanged); on a real socket (off refuses the name; pairing on the laptop's code; the phone's request as `ui_remote`; the laptop's parts refused; No allowed and Go ahead refused for an `always` question; off and on again voiding phones; the socket still 127.0.0.1); the command (typed only, asks first, reads Tailscale when no flags are given); the page's pairing form and the phone's view kept off the phone.
- **`tests/test_ui_entry_points.py`** ties `ui_remote` into every list of a person's entry points.
