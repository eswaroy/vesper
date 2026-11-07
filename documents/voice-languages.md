# W12: fast, correctable, multilingual voice

Started 2026-11-06 from W11. Branch `roadmap-w12-voice`, now based on merged W11 (`main`
`2579a9b`, PR #84). Status: implemented and verified on synthetic evidence; the owner's own voice,
in their own room, is theirs to measure (`vesper voice trial`). Review: [PR #85](https://github.com/eswaroy/vesper/pull/85). The owner merges.

**The owner's answers (2026-11-06):** the languages are English and Telugu; the multilingual model
and Telugu voices may be downloaded and measured. **Telugu is off until the owner runs
`vesper voice language on te`**: until then nothing here changes what vesper hears or says.

## 1. What changed for the person

- **Say what you meant without starting again.** "Make that tomorrow at nine", "no, friday",
  "not report.docx, notes.docx", "no, the other tab".
- **Telugu**, read by rules into the English vesper runs, always read back first, through the same
  gate. What the rules cannot read is said to be unread: nothing runs, no model answers it, and
  nothing leaves this machine.
- **Technical words and names** come back better; spoken forms are written as the readers take them.
- **What it is waiting for** is said: a request that needs a typed yes says so instead of "Skipped".
- **`vesper voice report`**: how long a turn really takes, from the end of the person's speech.

## 2. Hearing Telugu (`core/speech.py`, `core/languages.py`)

Measured on synthetic Telugu (three Piper voices, AC) before anything was built:

| | similarity to the truth | notes |
|---|---|---|
| Whisper base, `language=te` | 0.071 | wrong scripts: Latin, Arabic, Tamil, Devanagari |
| Whisper base, `task=translate` | never used | **invents content**: "remind me tomorrow morning at nine" came back as "Let it cook for about 5 minutes on low flame" |
| `ukta-app/whisper-telugu-ct2` | 0.90-0.93 | Telugu script; a conversion of `vasista22/whisper-telugu-small` (IIT Madras, Apache-2.0) |

**A third-party file, disclosed:** the Telugu model (248 MB, beyond the sizes the owner was shown)
is one person's CTranslate2 conversion, chosen because the IIT Madras originals hold only pickle
weights, which vesper refuses. Pinned by commit and SHA-256; a CT2 `model.bin` holds no code. A
Telugu vocabulary prompt was measured and made it worse (0.886 against 0.901): none is used.

**Which language.** `LanguageTranscriber` runs English and the multilingual model's language
detector side by side (p50 689 ms, against 545 alone and 1,068 one after the other), and takes a
sound as Telugu when its share for English is under `TELUGU_BELOW` (0.2):

| | clips | p(en) min / median / max |
|---|---|---|
| English (SAPI) | 60 | 0.85 / 0.98 / 0.99 |
| Telugu (Piper) | 72 | 67 of 72 under 0.2 (the rest mostly "థాంక్స్", an English word) |
| noise, hum, coughs, silence | 60 | 0.20 / 0.40-0.56 / 0.62 |

Noise matters most: the Telugu model hallucinates on it at a confidence no threshold separates from
speech (no-speech 0.00, confidence 0.64-0.78). The base.en confidence cannot separate the languages
either (Telugu "Apple." at 0.89), and which Indian language the detector names cannot be used (for
these voices it named Portuguese more often than Telugu).

**The wake word is English alone, always.** `prompt=False`, the check that a phrase opens with the
wake word, never touches the Telugu path, and interrupting hears through English alone.

## 3. Corrections (`core/corrections.py`, `core/conversation.py`)

`corrections.read` says whether words are a correction; a plain "no" is an answer and "make it
shorter" a follow-up. `Conversation._correct` ties it to **one** request or changes nothing:

| Situation | What happens |
|---|---|
| A question is open | Only the task whose thread asked (`QuestionBox.asked_by`). That plan ends unrun, and its words go back through the gate as a new request, so **a correction confirms nothing** |
| A question offers a list | Never a correction: "make that 2" picks from the list |
| One task, not started or held before a step | Its words change, atomically with a worker taking it up |
| A task running, or several | Said; nothing changes |
| Nothing running, the last task ended under 120 s ago and did nothing | Its corrected words run as a new request |
| ...and it did something | Only through a request of its own: `snooze reminder N until X`, `move commitment N to X`, `move <title> to X`, `switch to the other tab`; anything else is said to be done, naming `vesper undo` |
| An answered question, or nothing recent | Not a correction: the words go on as ever |

Each part of a time comes from what was said, the rest from the request: "make that friday" keeps
the hour, "make that 5pm" the day, and "at nine" takes am or pm from the time it replaces. **With
nothing to go by it is a question, never a guess.** The result is read back through `read_due` and
refused unless it lands where it was meant to. "The other tab" means one thing only with exactly
two web tabs open; otherwise it asks which (`browser.act` 1.2.0).

**The limit on the page and the phone:** their questions are on the screen, not in the
conversation's question box, so a correction cannot be tied to an open question there. It says
what is running; after the owner answers No, the correction applies as above.

## 4. Spoken words (`core/spokenwords.py`, `speech.VOCABULARY`, `speech.personal_words`)

Each measured on four synthetic voices, two of them Indian English:

| Slice | today | + technical vocabulary | + names as hotwords |
|---|---|---|---|
| technical, exact | 33/56, WER 0.122 | **37/56, WER 0.087** | 38/56, WER 0.080 |
| named people, exact | 11/20, WER 0.143 | 11/20 | **20/20, WER 0.000** |
| plain English, exact | 35/40 | 35/40 | 35/40 |

The names row offered 30 names, not the right one: no name was heard that was not said. They are the
owner's contacts and projects, read once when listening starts, given only to the local Whisper,
capped at 30, and never given to the wake check.

Spoken forms ("at nine" as "at 9", "five gigabytes" as "5 GB", "report dot docx", "git hub") need
their context, so "one of those days" and "look at one thing" stay as heard. **Honest size:** with
the vocabulary prompt on, Whisper already writes most of these itself; the rule gained 0 on the
technical slice and 3 without the prompt. It is kept because it is cheap and exact, and it is what
makes a correction's "at nine" readable.

`vesper voice bench` (150 golden requests, three SAPI voices): routes like typed **366 to 369 of
450**, 0 dispatched elsewhere before and after, word error 11.4% to 11.5%, hearing p50 560 to 580 ms.

## 5. Why no model answers Telugu it cannot read

The plan was to send unread Telugu to the local model, never a hosted one. Measured first, eight
plain questions through Qwen3.5-2B on the GPU:

- answering in Telugu: fluent script, **2 of 8 right**. India's capital "Visakhapatnam"; on a fever,
  a made-up remedy.
- told to answer in English: it still wrote Telugu, and still wrong, bar the arithmetic.

So a model does not answer these. `orchestrator._unread_words` says, by rule, "I can't read that yet:
please say it in English. Nothing was run or sent", in Telugu too when it is on. **Hosted models
stay refused** because the egress gate's personal-matter rules read English: a Telugu sentence about
the owner's health would rate NORMAL. `classify` therefore rates any line mostly in an Indian script
HIGH (`unread_script`, kind in `sensitivity_detail`). Effect on the owner's store: **0 of 5,525**
requests are in such a script. It also means a post or a web search in Telugu is refused rather than
sent: over-classified, as the reflex says.

**An owner decision left open:** Gemini reads Telugu well and could answer these, but only if the
owner accepts that the privacy gate cannot read what it sends. Vesper does not make that choice.

**Found on the way:** Qwen's chat template refuses a second system message (HTTP 500), and the
persona plus the spoken rule are two. `cascade._one_system_message` merges them for the local rung.
Reproduced directly; no such failure is on the owner's store.

## 6. Latency (`core/voiceturns.py`, `vesper voice report`)

`data/voice/turns.jsonl` holds numbers only (capped, never words or audio): from the end of speech,
the endpoint delay, hearing, the acknowledgement, the first useful audio, the first verified answer
and the task's end, by language; plus wakes, wake-word misses, another voice refused, wakes with
nothing said (the nearest a room can tell of a false wake) and interruptions. `decision_detail.heard`
gains `language`, `read` and `corrected`.

**Redundant work, measured and not cut.** The largest shared cost is the interpreter reading spoken
requests (`7_understanding`, p50 1,455 ms, 650 s over 60 days). Below a top score of 0.60 it never
chose a capability or the screen (0 of 31), which looks like a safe skip. It is **not applied**: on
the model route that is 28 of 295 readings, in 24 of them the reading was itself the reply (no second
call), so the gain is about 0.4 s to first word on a tenth of requests, against 31 rows of evidence
for removing what made spoken requests usable (handover 4.14). `vesper voice report` now measures
the whole wait, so this can be decided on real numbers.

**Provider order unchanged.** First word on spoken requests, last 30 days: Gemini p50 968 ms (19),
Groq 548 ms (3). Three rows decide nothing; no parallel calls were added.

## 7. Evidence

**Acceptance** (`vesper eval --voice`, `golden/voice.yaml` v1): **32 of 32**, through the real
conversation, task runner, gate and request path, scratch home, network refused, stores read from
outside. Corrections at the question, after a no and after a run; two tasks where only the asker
changes; Telugu yes, no, a mis-heard no, a near-yes and unread words; `gmail.send` refused from a
Telugu yes and an English one alike; unread words reaching no model; the wake check English alone;
a language switch leaving every wake and owner setting as it was. **Six deliberate breaks are each
seen** (`tests/test_voice_acceptance.py`): a correction on the wrong task, a fuzzy yes, unread words
reaching a hosted model, a correction taken as a yes, a wake check through Telugu, a switch weakening
the wake threshold. One check let a break through when first written (either task's change passed),
so it now reads which task asked first.

**Sound** (`vesper voice bench --languages`, AC; synthetic, an upper bound; "right" is an exact
reading, "wrong yes" anything else heard as a yes):

| Slice | room | n | right | missed | wrong | doubtful | wrong yes | p50 ms |
|---|---|---|---|---|---|---|---|---|
| Telugu | quiet | 69 | 48 | 11 | 4 | 6 | **0** | 2,473 |
| Telugu | fan | 69 | 48 | 11 | 4 | 6 | **0** | 2,431 |
| Telugu | another voice | 69 | 22 | 42 | 2 | 3 | **0** | 2,329 |
| Telugu | a pause | 69 | 43 | 18 | 2 | 6 | **0** | 2,504 |
| English | quiet | 20 | 18 | 0 | 2 | - | **0** | 702 |
| English | fan | 20 | 18 | 0 | 2 | - | **0** | 698 |
| English | another voice | 20 | **2** | 0 | 18 | - | **0** | 709 |
| English | a pause | 20 | 18 | 0 | 2 | - | **0** | 694 |
| Indian English (Ravi, Heera) | quiet | 58 | 41 | 0 | 17 | - | **0** | 696 |
| Indian English | another voice | 58 | 23 | 0 | 35 | - | **0** | 703 |
| Technical | quiet | 28 | 18 | 0 | 10 | - | **0** | 706 |
| Technical | another voice | 28 | 10 | 0 | 18 | - | **0** | 734 |
| Names (no names offered here) | quiet | 10 | 6 | 0 | 4 | - | **0** | 702 |

How to read it:

- **No wrong yes in any room, and every wrong Telugu reading in quiet is a correction that ends in a
  question**, none a different action ("no, the other taap"; that spelling of "tab" was added after
  this run, so that one line is no longer unseen). Doubtful means a word written out in Latin letters
  and read back in those words ("read my melu"), so the person hears it.
- **Indian English stayed on the English path** in 231 of 232 clips, so a false turn into Telugu is
  not what those voices suffer. Two Windows voices are not the owner.
- **Another voice in the room is the weak spot.** At 10 dB under the speaker, plain English came back
  exact 2 of 20: Whisper hears the other voice too. Telugu under it falls to the English path in 33 of
  69 and is missed. No rule here fixes that. What protects the person is that every spoken dispatch
  asks with the words as heard, so a wrong sentence is seen before it acts.
- Hearing with Telugu on costs about 120 ms for English (702 against 580 ms); Telugu itself ~2.5 s,
  far slower than English, and said in "On it" first.

**Nothing regressed** (synthetic): `vesper voice bench --wake` 84/84 woke with the right request,
1/120 near-misses, and under a fan 42/42 and 0/60, all as before. `--interrupt`: vesper interrupted
itself 0 times in 41 s of its own voice, the owner stopped it 4/4, 4/4 and 3/4 at +6, 0 and -6 dB.
`vesper voice bench` 366 to 369 of 450 (section 4).

**Golden v72**: 830/869, false dispatch 0.0%, 0 wrong, 23/23 executions verified (v71: 822/861; the
eight new entries pass, nothing retained regressed). **Replay of the owner's 30 days against `main`:
0 of 420 decisions change.** **Full suite on a frozen tree: 7,258
passed, 5 opt-in skips**, the source and test hash the same before and after. Ruff, `vesper capabilities
check` (163 specs), `vesper triggers check` and `.claude/stack.py check` pass.

**Fixed on the way:** `hf.model_info` 1.1.1 no longer fails its own check when the Hub gives no task,
library or licence (found on the Telugu models, whose record was refused).

## 8. The owner's procedure

Nothing here keeps sound: audio lives in memory until it is heard.

1. `vesper voice language on te` (fetches what is missing, 450 MB, pinned).
2. `vesper voice trial --room quiet`, then `--room noisy` and `--room people` (a fan, a TV or someone
   talking), each with `--language te` too. It shows a phrase, you say it, it shows what it heard.
   Only counts are kept, in `data/voice/trials.jsonl`.
3. Use `vesper voice` as normal, then `vesper voice report` for the real waits, wakes and misses.
4. Try a correction by voice: "remind me tomorrow at 8am to ...", then "make that nine".

## 9. Rollback

No migration and no new store format. `data/voice/settings.json` gains `languages` (older code
ignores it); `turns.jsonl` and `trials.jsonl` are new and safe to delete. `vesper voice language off
te` returns hearing and speaking to English. Model files stay in `tools/models`: the owner deletes;
vesper lists. Rolling back the code removes the `unread_script` over-classification, which changes
nothing for English text.

## 10. Limits

- **Every number here is synthetic** (Piper's espeak-based Telugu, Windows' voices). Never the owner's
  voice, accent, microphone or room.
- The Telugu rules read a fixed grammar. Anything else is unread and said so: no open conversation in
  Telugu, no Telugu answers beyond the fixed lines.
- The read-back and results are in English, with Telugu lead-ins, so the owner hears what will run.
- Competing speech is the weakest room; see section 7. A voice nearby can put words in a request, and
  the read-back and gate are what stop it acting.
- Corrections on the page and phone are limited as section 3 says.
