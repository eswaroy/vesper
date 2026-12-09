# Telugu that is actually read (top-tier E5)

Branch `tt-e5-telugu`, stacked on the Telugu channel's last branch (`tg-t9-proof`). Status:
**built and measured, NOT admitted.** The translator is off until the owner reviews the slice and
types `vesper voice telugu translate on`, which runs the gate and refuses unless it passes.

## 1. Why

Since W12 ([voice-languages.md](voice-languages.md)), Telugu is read by rules (`core/telugu.py`).
Words the rules cannot read stay in Telugu: they are HIGH (`sensitivity.unread_script`), nothing
dispatches from them, and no model answers them. Two earlier tries had failed:

- Qwen wrote fluent but wrong Telugu (2 of 8).
- Whisper's own translation invented content.

The plan (E5) asked whether a model built for Indian languages does better. Its gate is "a
round-trip check on a native-reviewed slice; until it passes, the current rule stands".

## 2. The model (downloaded under the owner's word of 2026-12-06)

AI4Bharat's IndicTrans2, the distilled 200M models, in int8 ONNX conversions. Both are MIT,
pinned by commit, and every file is checked against its hash before loading
(`core/indictrans.BUNDLES`; `vesper voice setup --translate` fetches them through `web.download`):

| Direction | Repository | Commit | Files | Size |
|---|---|---|---|---|
| Telugu to English | `hari31416/indictrans2-indic-en-dist-200M-ONNX-int8` | `a7ecdc0` | 10 | 261.7 MB |
| English to Telugu | `hari31416/indictrans2-en-indic-dist-200M-ONNX-int8` | `1eaa43a` | 10 | 309.3 MB |

Only the ONNX graphs, their configs and the tokenizers' JSON are fetched. The repositories also
ship Python, which is never fetched or run. What the model's own toolkit does around the network
is ported into `core/indictrans.py`:

- Telugu is written in Devanagari by Unicode block offset.
- Language tags go in front of the source.
- Moses-style tokenizing and detokenizing, for English only.
- Numbers, addresses and emails become `<IDn>` placeholders and are put back afterwards.
- Decoding is greedy, with the decoder's cache.

The work runs on onnxruntime on the CPU, two threads. Loading both directions takes 6.4 s; one
reading takes p50 92-96 ms and p95 122-143 ms (AC).

## 3. The slice and the bench

The slice is `eval/golden/telugu_reading.yaml`, version 1, with 64 entries. The building session
wrote it, and it is **not native-reviewed**.

- Each entry is a request as a Telugu speaker might say it to vesper, with the English it means.
- Each has a kind: act, ask, personal or wish.
- Each lists the words a right reading must keep.
- Odd ids are "dev", even ids are "fresh".
- An entry may name the capability its words mean, for when the reference English itself reaches
  nothing.

`vesper eval --telugu` (`eval/telugu_reading.py`) translates each entry, normalises the reading as
heard words are, and decides it exactly as a typed request is decided: the resolver's verdict and
capability, and the router's route. A reading is **right** when all three hold:

- it is decided as its English is, or reaches the capability the entry names;
- it keeps its words;
- a personal matter stays above NORMAL.

The round trip back to Telugu is scored by chrF (character 1-6-grams, β = 2) to see whether it
could flag a wrong reading. `--record` writes counts and ids only to
`eval/results/telugu-reading-v1.json`.

## 4. Measured (AC, 2026-12-09)

| | First run (golden v102) | After the two fixes (golden v103) |
|---|---|---|
| dev: right | 24 / 32 | 26 / 32 |
| dev: wrong dispatches | 2 | 0 |
| fresh: right | 25 / 32 | 26 / 32 |
| fresh: wrong dispatches | 1 | 0 |
| Privacy lost (all 64) | 1 | 1 |
| Read by the rules already (all 64) | 20 | 20 |

**The fresh half is spent.** Both fixes came from reading the first run, which included one fresh
entry (tel-20). The first run's fresh numbers are the unfitted ones: 25 of 32 right and 1 wrong
dispatch.

**The round trip does not separate.** chrF ran from 17.6 to 100 and overlapped between right and
wrong readings. No bar on dev stops at least half of the wrong readings while refusing at most a
tenth of the right ones. That is why the gate (section 6) judges decisions, not chrF.

**What the first run's three "wrong dispatches" were:**

- **tel-11.** The English "turn the screen brightness down" reaches nothing, and the reading
  "Reduce screen brightness" reaches `system.control`, the capability meant. This was the bench's
  error, not the translator's: an entry may now name its capability.
- **tel-47.** "set a team meeting for tomorrow at 3 pm" reached `calendar.agenda`, the reader of
  the owner's `.ics` files. The event reader (`core/eventwords`) did not take "set a ... meeting",
  so `gcal.create_event` was held back.
- **tel-20.** "what time is tomorrow free on my google calendar" reached `calendar.agenda`. The
  free-time reader (`core/slotwords`) did not take "what time is ... free".

The last two are English routing faults that Telugu exposed, and they are fixed in English:

- `eventwords` reads "set a"/"arrange a" a meeting, appointment, call or event. A bare "set" counts
  only before "a"/"an", so "set the meeting notes aside" is still no event.
- `slotwords` reads "what time is <a day> free".
- `calendar.agenda` 1.2.0 refuses an imperative "set/arrange a ..." and any words naming the
  Google Calendar.
- Golden v103 adds `gcl-10..11`, `gfs-08` and `cal-10`: 1,229 entries, 0 wrong, the same 52
  failures as v102.
- Replay of the owner's 30 days: 10 of 167 decisions change, none involving the three
  capabilities (the changes come from earlier branches).

**What the translator still gets wrong:**

- Words for things: "Adjust my Downloads folder" (organise), "archive" (arXiv), "tamil" (Telugu),
  "stone" (write), "dakar" (Docker), "cagull" (Kaggle).
- "I have sugar, what food should I eat?" is the Telugu way of saying diabetes. The gate reads it
  as NORMAL.

## 5. Wired, behind the switch

When the owner has admitted the translator (`telugutranslate.switched_on()`), `speech.
open_transcriber` hands `LanguageTranscriber` a Telugu-to-English `Translator`. If it cannot load,
the problem is said and Telugu goes on by rules only. Only Telugu the rules **cannot** read is
translated. The wake word is kept and never translated.

The request is then marked `read: translated` in `decision_detail.heard`, and four things follow:

- It is **read back in English** before anything runs, as every Telugu request is.
- **Every dispatch asks**, as any spoken one does. What always asks never runs from speech.
- It is **held at HIGH at least** (`orchestrator`, stage 4; `sensitivity_detail.floor =
  translated`). The answering ladder is narrowed to the local rung, and capabilities with a NORMAL
  ceiling are not offered. Nothing a translated request says goes to a hosted model, which is what
  "I have sugar" needs.
- A local reading never dispatches, as before (C3).

## 6. The gate, and the owner's steps

1. `vesper voice telugu review`, at a terminal only. For each entry, the owner marks whether the
   English is what the Telugu means:
   - right;
   - wrong;
   - unnatural: it means that, but no one would say it so.

   It goes on where it stopped. `data/voice/telugu-review.json` keeps ids and marks only, tied to
   a digest of each entry's id, Telugu and English. The bench's own labels may change without a
   new review.
2. `vesper voice telugu translate on` needs Telugu on and the whole slice reviewed. It then runs
   the bench and passes only when, among the entries marked right:
   - there are **0 wrong dispatches**;
   - at least **80%** are read right.

   Lost privacy is counted and said, but the floor keeps such a request on the machine. Otherwise
   the switch refuses and says why.
3. `vesper voice telugu translate off` at any time.

Native speakers may well rewrite part of the slice. A changed entry's English or Telugu needs its
mark again.

## 7. Not done

- The slice's native review, and any measurement in the owner's own voice (`vesper voice trial
  --language te`).
- English to Telugu answers. The other direction is fetched and used only for the round trip:
  vesper still answers in English, and the Telugu voice speaks only what the rules read.
- Translating Telugu typed on the page, the phone or Telegram: only speech goes through this path.
