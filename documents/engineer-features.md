# The engineer features: record and handover

Branch `engineer-features`, created 2026-10-16 from `jarvis-features` at `f8ea11a` (PR #44, not
yet merged). The owner's request, after the recommendations for an assistant made for an AI
engineer: build every one, in the recommended order, "very effectively and accurately"; "they all
need to work perfectly (they should not create any problem between features)".

| # | Feature | State |
|---|---|---|
| 0 | Remove the plaintext snapshots | the owner's: it needs their recovery file and passphrase (below) |
| 1 | Training runs on Kaggle | built (section 1) |
| 3 | Hand coding work to coding agents | next |
| 2 | Research radar | to come |
| 4 | GitHub watcher | to come |
| 6 | MCP in both directions | to come |
| 7 | Project memory | to come |
| 5 | Evaluation for the owner's LLM apps | to come |
| 8 | Dataset and model toolbox | to come |
| 9 | Deeper Google | to come |
| 10 | vesper writes its own tools | to come |
| 11 | Training vesper's own small models | to come |
| 12 | Reach it from the phone | to come |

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
