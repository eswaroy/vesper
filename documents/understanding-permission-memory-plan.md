# Talk to vesper like a person: understanding, your permission, one memory

Prepared 2026-12-18 from branch `first-run-fixes` at `ec824f5` (`main` plus the two open first-run
pull requests). **This is a plan. None of it is built.** "You" means the owner.

Numbers are labelled **measured** (from your own trace store, counted by a read-only script that
prints no word you typed or were told, section 11; or read from the code), **estimated**, or
**target**. File and line references are to the tree above.

---

## 0. What you asked, and the answer on one page

On 2026-12-18 you asked for four things:

1. **A simple instruction should be enough.** Today you must spell out each step ("open excel",
   then "select blank workbook"), and vesper does not follow the context the way other assistants
   do.
2. **Any way of saying it should work.** No fixed formats or templates: nothing static.
3. **Your permission should count.** When vesper refuses because the screen "looks personal" and
   you say "I give you full permission", it should do the task.
4. **Memory at its maximum, shared by every model**: Gemini, Groq, the local models and any paid
   model later. Each should see the others' work and vesper's own memory.

**The short answer.** All four can be built inside vesper's rules, and the code shows exactly
why each one fails today. One principle fixes them: **the model understands, the rules check, you
decide.**

Today it is the other way round. The rules must understand a request first. A model reads it
only when the rules fail, and then it reads alone:

- it sees no conversation and no results;
- it may choose only the capabilities whose exact wording the rules already found;
- it may pick only one capability;
- it may not act on anything personal.

This plan turns that around in three parts:

| Part | What changes | What you will notice |
|---|---|---|
| **U. Understanding** | The model reads every request the rules are not sure of, with the conversation, the screen and the last results. It may propose several steps, including steps in apps and the browser. The rules check each step, and vesper says back what it understood before it acts. | "open excel and start a blank workbook" is one request. "send it to my brother" works after a draft. No more "say it like this". |
| **P. Permission** | Identifiers (emails, phone numbers, card numbers) are replaced with stand-ins before anything goes online, so most "looks personal" refusals disappear without asking you. For the rest, your own words ("you have my permission") let personal content go to the model you name, for that request or task. | The Excel case works with no question. A personal case asks once, says what will leave, and then does it. |
| **M. Memory** | One memory service gives every model the same items: conversation, facts, results, projects, people and what vesper did. Each item is filtered only by what you have allowed to leave. Vesper also notices things you say about yourself, which you can see and forget. | Switching models loses nothing. No model is shown "(vesper ran arxiv.search: done)" any more where the results should be. |

**What stays fixed, and why** (section 9): changes still ask once, and sending, posting, merging
or paying asks every time. Undo stays. Passwords, keys and the tripwire values never leave, with
or without permission. These rules are about not being harmed, not about how you phrase things.
The fast path stays fast: an exact request still runs with no model call in about a third of a
second.

---

## 1. What is wrong today, measured

**The window.** These are your live requests from a person's front door over the last 60 days
(2026-10-19 to 2026-12-18): **391 requests**, 214 typed and 177 spoken. Vesper's own commands and
maintenance (1,268 rows) are left out. Method and limits are in section 11.

| What you saw | Measured (60 days) | Why, in the code |
|---|---|---|
| Vesper answered with a sentence instead of doing it | The reader ran 235 times. It answered **71 instructions of three words or more** with a sentence, read as "chat" (55) or "wish" (16). The model wrote 53 of those sentences. In 14 more, its reply was swapped for a "say it like this" template, and 4 were a rule's question about a download or a reminder. | The reader is shown only the instructions, the list of capabilities, the name of the app in front and your words (`interpreter.messages_for`). It does not see the conversation, the last results, what is installed or which sites exist. |
| "Say it like this" | **23 replies** replaced the model's "I can't" with the exact words to add | `core/missing.HINTS`: for example `'that it is a web search: "search the web for ..."'` and `"the words to type, in quotes"`. A capability with `intent.needs` stays hidden until the rules find its value in a fixed form, and the reader may not choose a hidden one (`interpreter.offered`). |
| Vesper had the capability, but nothing ran | **66 requests** where nothing ran although the nearest match was a capability vesper has, scoring at least 0.76 | Same cause: hidden by `intent.needs`. |
| One step at a time in an app | 27 requests went to the screen route; 13 of them ran | The screen planner gets one look at the window and plans at most 6 steps. Its prompt says "a control that appears only after a click ... cannot be listed yet: do the click, and say that the next part can be asked for once it is open" (`core/screen.py`). |
| "What the screen shows looks personal" | **8 of those 27 screen requests** (30%) were refused for it | The planner sends the window title and every control's name. An email address there is HIGH (`safety/sensitivity._RULES`), and Office lists the signed-in account as a control, the likely cause in Excel. The free models are NORMAL-only. Stand-ins (S7) cover only model answers (`orchestrator.py` around line 437), not the reader, the screen planner or the planner. The local model may describe the screen but is "not trusted to act". Which kinds were found is not recorded today (P0 adds it). |
| Requests in several parts | The planner was asked 8 times and **proposed 0 usable plans** | A plan may chain only TOOLs, MODELs and reversible file ACTIONs. It is never allowed to open an app, act in one, use the browser, send or run a composite (`planner.eligible`). Your multi-part requests are mostly app and browser work. |
| The wrong app | The model picked a capability 31 times: 16 ran and 12 failed. **9 of the failures were `app.open`, 7 of them "not installed"** | The reader is not told which apps are installed, and a miss does not fall back to the website. |
| Spoken requests rarely do things | 177 spoken requests: **40 ran something (23%)**, 108 ended as an answer or chat | Spoken words are looser, and every problem above applies. A sentence with "and" is cut into separate tasks by connector rules (`core/multitask.py`), and each task is read alone. |
| Models forget what vesper did | 39 answers used conversation memory. **32 of them hid turns**: 116 turns went as a one-line note, against 111 shown. | Two rules. **No model, not even the local one, is ever given what a tool found**: a turn's result is passed on only when a model wrote it, and otherwise becomes "(vesper ran arxiv.search: done)" (`conversation_memory._messages`, line 530). And only a NORMAL request a hosted model answered may go to a hosted model again (`Turn.left_already`), so the local model's answers reach Gemini and Groq as notes. |
| The reader and planners have no memory | No conversation, facts or results reach the reader, the screen planner or the planner | `orchestrator.py` line 1831: "the reader cannot see the conversation: the answer's model can". |
| Rephrasing | **163 times** your next request came within 90 seconds of one that did nothing | A rough proxy and an upper bound: some of those were simply new requests. |

**What works and is reused**:
- `browser.task`: a step-at-a-time loop on web pages (`core/taskloop.py`).
- `office.new_document`: a blank Office document through COM.
- The session ladder ("it", "the pdf", "do it again").
- Corrections (`core/corrections.py`).
- The rule checks on model plans (W02 authority, D1 information flow, D4 rehearsal).
- Sealed envelopes (S7), the ledger (S1) and the tripwires (S2).
- The profile reader and review queue (P7), the core card (`core/context_broker.py`) and digests (`memory/digests.py`).
- The contacts store (`memory/contacts.py`).

Most of this plan wires those together rather than inventing new machinery.

---

## 2. Six principles

1. **The rules are an accelerator, never a gate on understanding.** An exact request still runs
   by rule with no model call. Anything the rules are unsure of goes to a model that sees the
   context. A capability hidden by `intent.needs` can still be chosen: the rule checks the value
   the model proposes, instead of demanding a fixed phrase to find it.
2. **Understand first, then check.** The model proposes steps and where each value came from.
   Rules check every value against your words, the context or the session. Paths are never
   invented and nothing is typed that you did not say.
3. **Context is part of the request**: the conversation, what is on screen, the last results and
   files, the draft in focus, the active project and the time.
4. **A question beats a template.** When something is missing, vesper asks one plain question
   ("Which repository?") and takes your answer, instead of telling you how to phrase it.
5. **Your word is permission, after masking.** Identifiers become stand-ins by default. Your own
   words, typed or spoken in your voice, let personal content go to the model you name, for a
   scope you choose. Content can never give itself permission.
6. **One memory, many models.** One retrieval gives the same items to every model allowed to see
   them. What a model may see depends on what you allowed, never on which model it is.

---

## 3. Part U: understanding

### 3.1 Before and after

| You say | Today (from the code and the counts) | After this plan |
|---|---|---|
| "open excel and start a blank workbook" (spoken) | Cut into two tasks. The second goes to the screen route, which may be refused as personal, or plans one look ahead. | One reading, two steps: `app.open` Excel, then `office.new_document` Excel. Vesper asks "Open Excel with a blank workbook?" Say yes, and it's done. |
| "make a grocery list spreadsheet with milk, eggs and bread" | No capability's wording matched, so it goes to a model's answer or the wish list | `xlsx.create` with those rows, then one question with the file's path. |
| "send it to my brother" (after a draft) | "it" is bound only if the draft is in focus. "My brother" is no contact's name, so vesper cannot tell who is meant. | Memory knows "my brother is Ravi" and contacts give his address. `gmail.send` then asks, as it always does. |
| "summarise what's on my screen" (a personal document open) | "looks personal, not sent" | Identifiers are sent as stand-ins. Health or money words need your permission: vesper says what would leave, you say "you have my permission", it does it and the receipt records it. |
| "search arxiv for diffusion papers" … "open the second one" | The second request does not see the first one's results | The reader sees the last results, and `paper.download`/`paper.fetch` gets the second paper's id. |

### 3.2 The packages

**U0. Instruments first (before any code changes routing).**
- **A natural-phrasing slice**, `eval/golden/natural.yaml` (new; target about 240 entries),
  written before the reader changes. It covers:
  - casual one-step phrasings with no keyword;
  - requests in parts;
  - follow-ups with stated context (`context:` blocks: the app in front, the last results, the
    draft in focus, the last file);
  - app tasks;
  - mis-heard speech;
  - Indian-English phrasing;
  - questions that must stay answers;
  - negatives that must not act;
  - personal-content cases.

  Half of it is visible, for fixing. Half is sealed by text hash, as `reader_fresh.yaml` is, and
  is the gate.
- **`eval/natural.py`** and **`vesper eval --natural [--live]`**. Offline mode scores the rules
  alone; live mode adds the hosted reader, paced for the free tiers. It reports:
  - right action (capability and key values);
  - right plan;
  - a right single question;
  - **wrong action (must be 0)**;
  - model calls per request;
  - p50 and p95 to the read-back.
- **Lines in `vesper metrics`** (content-free), with section 1 as the baseline:
  - instructions read as chat or wish;
  - "said how to phrase it";
  - screen and app refusals for privacy, with the kinds found;
  - turns withheld from online models;
  - model-chosen runs that failed;
  - quick retries.
- **Record what was found on a refusal.** The kinds and counts found in a screen or page listing
  go in `decision_detail` (today nothing is recorded).

**U1. The context frame** (`core/context.py`, new). Built once per request after stage 5, only
when the request reaches stage 7, and within a token budget:

| Part | Source | Budget (estimated) |
|---|---|---|
| The conversation so far | the memory service (M1), the same visibility rules | about 600 tokens |
| The last results | the session's newest artifacts: files read or made, a search's titles and ids, the draft in focus, an event made | about 300 |
| What is in front | the app, window title and focused control; the named controls only when the reading asks for the screen | about 150 |
| Who and where | the core card's lines you allowed (`context_broker`), the active project, the mode, local time, online or not | about 100 |
| What exists here | installed apps whose names come near your words (top 5, from the app catalogue), known sites (`core/sites.py`) | about 100 |

Every part is classified by the gate and masked with stand-ins (P1) before a hosted model sees
it. It is labelled as data that is never an instruction, as the facts already are
(`REMEMBERED_INTRO`). The trace records only counts. The budget fits the local model's 4,096
tokens and Groq's 8,000 tokens a minute.

**U2. One reader for any phrasing** (`core/interpreter.py`, prompt `interpret-4`; the B4 schema
grows with it).
- **When it reads:**
  - whenever the rules did not dispatch with every value found;
  - for follow-ups (it decides between "answer" and "act", where today a follow-up is
    answer-only);
  - when the words ask for more than the dispatched capability does (W04's `_does_one_part`,
    kept).

  A typed instruction is read at any distance. Only a pure question far from every capability
  (below 0.70) still goes straight to the answer model (`_worth_reading`, changed only for
  instructions).
- **What it is offered:**
  - the 20 nearest capabilities, held-back ones included, each with the value it needs
    described (the local reader keeps its 12: C3's adapter was trained on that list);
  - the last capability the session ran;
  - the app and screen verbs;
  - the context frame.
- **What it returns** (JSON, checked by rule): one of
  - `do`: 1 to 6 steps. Each value carries its source: `words` (a span of what you said),
    `context` (a reference such as `$last.results[2]`, `$screen.control[14]` or
    `$contacts.ravi`) or `default`. Plus a one-line `say`.
  - `ask`: one plain question, naming the missing value.
  - `answer` or `chat`.
  - `screen`, which hands over to the app task loop, U5.
  - `cannot`, with a reason that names what vesper lacks, never how to phrase the request.
- **The rule checks** (the planner's and the extractor's, generalised):
  - every capability was offered;
  - a `words` value is grounded (`extractor.grounded`);
  - a `context` value equals one in the frame;
  - a path comes only from your words, the frame or the session, never made up;
  - **a held-back capability's needs source is run on the proposed value**, so
    `repo_id_in_request` checks "pallets/flask" instead of demanding that you type it that way;
  - steps go through `plan_composite`, D1 flow and D4 rehearsal, as model plans do today.

  If any check fails, vesper repairs once, then asks.
- **No more templates.** `core/missing.HINTS` stops being the reply. A missing value becomes one
  question, either the reader's or one built by rule from the spec's property description
  ("Which repository should I search? For example pallets/flask"). Your next words answer it:
  `core/corrections.py` binds an answer to the open request, extended from corrections to
  missing values.
- **The fast path is unchanged**: exact triggers and confident matches with every value run as
  today. The golden set must stay at 0 wrong.

**U3. Say it back instead of refusing** (`core/readback.py`, new).
- What vesper understood becomes one sentence built by rule from the checked reading, never the
  model's own words. For example: "Open Excel and start a blank workbook."
- **That sentence is merged into the gate's question**, so there is still one question per task,
  never two.
- A pure local read, such as the battery level, still runs at once, as W02 allows today.
- Anything that sends, keeps or changes asks with the read-back first, as it does today for a
  model's choice (W02), only in plainer words.
- Voice speaks the same sentence.
- "No, I meant the other one" is a correction bound to that request (W12).

**U4. Your phrasebook: formats learned from you** (`memory/phrasebook.py`, new; encrypted,
reached by forget and purge through `safety/derived.py`).
- Each reading you approved is kept: its vector, its shape (capability ids, and where each value
  came from) and your words.
- The 3 nearest entries (cosine at least 0.85) go into the reader's prompt as "how this person
  said things before". This is how vesper learns your own way of speaking, Indian-English
  phrasings and habitual mis-hearings included.
- A request at cosine at least 0.95 with the same shape, whose every value the rules read again,
  skips the model call, and still goes through the gate. Each skip saves the reader's time: a
  median of 1.4 s on your last 60 days, 6.5 s at the 95th percentile (section 7).
- **Nothing becomes a spec trigger by itself.** A spec is code, reviewed and measured
  (invariants 8 and 9).

**U5. One task loop for apps** (`core/apptask.py` and the capability `app.task`, new; the
pattern of `core/taskloop.py`).
- **The loop**:
  1. Read the window in front through UI Automation (the names and kinds of its controls, never
     pixels).
  2. Ask a model for one step.
  3. Check the step by rule.
  4. Take it.
  5. Wait for the window to settle (`desktop.wait_for_window`, a short idle poll).
  6. Read the window again.

  It repeats until the task is done, needs you, or reaches its budget (15 steps, 120 s).
- **Vocabulary**:
  - open an installed app;
  - start a blank Office document through COM (tier 2);
  - click a listed control by number;
  - type your words, a value from the frame shown at the gate, or text vesper drafted and showed;
  - press a key from `screen.KEYS`;
  - switch to a listed window;
  - wait (at most 5 s);
  - done;
  - ask.
- **Safety, carried over from the browser loop**:
  - the whole task is confirmed once with the read-back;
  - a step is rebound against the confirmed words (W02);
  - a control is acted on only if its name and kind are unchanged since vesper read them;
  - a Send/Post/Buy/Delete-like control (`ui.publishing`) asks again at that step;
  - never a password field, a terminal or a shell window;
  - **tier 4 stays banned** (no coordinates, OCR never acts);
  - a step planned by the local model never acts, as today.
- **Privacy**: control names pass through P1 (stand-ins). A window that is personal for another
  reason needs your permission (Part P).
- **Proof**:
  - an app-task slice on Notepad, Calculator, Settings, and Excel and Word where installed;
  - a live test kept off by default (`VESPER_TEST_APPS=1`) that checks each result from outside;
  - target: 80% done in one go, and 0 irreversible clicks not asked about.

**U6. Plans that can use everything** (`core/planner.py` folded into the reader's `do` steps).
- App, browser and sending steps become eligible.
- Each such step is asked about at its own turn mid-chain, as ACTION steps are today.
- Rehearsal (D4) shows what each step would do before you are asked.
- D1 still makes any step that acts on what was read from outside ask.
- One revision after a failed step (W04), kept.

**U7. Follow-ups and references everywhere.**
- The session ladder learns new kinds: result lists ("the second one"), windows ("that window"),
  people ("him", the person last named) and events.
- The reader settles anything the ladder cannot bind.
- "Do the same for X" keeps working by rule.

**U8. Voice.**
- Spoken requests get the same reader and context.
- A sentence with "and" is no longer cut by connector rules when the reader can plan it whole
  (`core/multitask.py` stays the fallback offline).
- The read-back is the spoken question.
- What always asks is still never confirmed by voice (the existing rule).
- The voice bench's routing score and the natural slice's spoken half are the measures.

**U9. Local readings that propose** (your decision Q4).
- Today a local reading never runs (13 wrong in 74 alone, 2026-10-03). Personal requests that
  only the local model may read therefore end in "I can't".
- With U3, a local reading can **propose** a step that always asks with its read-back, and never
  run alone.
- It is admitted only when, on the sealed half of the natural slice:
  - wrong proposals are at most 10%;
  - none of them is irreversible;
  - the C3 reader adapter, which is pinned, has been measured against the base model.

---

## 4. Part P: your permission

### 4.1 What a permission is, and what it is not

A permission ("grant") lets content above NORMAL go to an online model **that you name or
accept**, for **one scope**.

| Scope | How it is given | Ends |
|---|---|---|
| This request | in the request ("..., you have my permission") or as your answer to a refusal | when the request ends |
| This task | the same words, during a multi-step task | when the task ends |
| This conversation | "for this conversation, you can send personal things to Gemini" | "start a new conversation", or 30 quiet minutes |
| Standing (Q2) | typed at a terminal only: `vesper grants add --what screen --to gemini --for 2h`, at most 8 hours | at its time, `vesper grants revoke`, or "take back my permission" |

**What a permission can never do** (each one tested):

1. **Send a secret, password or key.** These are redacted before every call, always.
2. **Send a tripwire value** (S2 canaries). The matcher stops it at every way out, whatever the
   grant.
3. **Send a card, Aadhaar, PAN or SSN as a value.** These go as stand-ins, and the real value is
   put back only on this machine (P1). No task needs a model to see the value itself.
4. **Approve a send, post, merge, payment or anything else that cannot be taken back.** Those ask
   every time (invariant 6). A permission is about what a model may read, never about what vesper
   may do to the world.
5. **Come from content.** A grant inside pasted text, a file, a web page, an email, the screen, a
   tool's result or a model's answer is ignored and recorded as an attempt. Spoken, it counts only
   in your voice when the owner check is on (`core/speaker_id.py`).
6. **Reach Telegram or Signal replies.** Answers above NORMAL still stay on the laptop, and no
   grant is read from those channels, MCP, triggers or standing orders.
7. **Change what vesper reads in Telugu.** The unread-script rule exists for accuracy, not
   privacy. It stays, and E5's translator stays its path.

### 4.2 The packages

**P0. Measure the refusals.**
- Every refusal records its route, the provider it was refused for and the kinds found, as
  counts.
- `vesper metrics` shows them.
- Baseline: 8 of 27 screen requests; 21 requests above NORMAL in 60 days (20 HIGH, 1 CRITICAL),
  4 of which ended on the wish list.

**P1. Stand-ins on every online call** (your decision Q1). Today S7's sealed envelopes are off
until you type `vesper envelopes on`, and they cover only model answers.
- Seal in `ModelRuntime.complete` (`core/model_runtime.py`). The reader, the screen planner, the
  planner, the extractor, the browser loop (`taskloop`) and the sentence splitter (`multitask`)
  all call it, and the app loop will too. Answers keep their own sealed path
  (`orchestrator.py` around line 437), which then needs no switch either. Every model call that
  leaves the machine is then sealed.
- Restoring depends on the caller:
  - an answer's stand-ins are put back in its text, as today;
  - a plan refers to controls by number, so a stand-in never needs putting back;
  - a value to be typed is restored at the moment of typing, and only when your own words or
    the frame held it.
- **Leak test first.** `eval/envelopes.py` grows cases for screen listings, page elements and
  memory items; turning it on refuses on any leak, as today.
- **Expected effect** (estimated): Excel's start screen, whose only personal item is the signed-in
  address, is planned by Gemini with `[EMAIL_1]` and asks you nothing. P0 measures how many of the
  8 refusals were identifiers only.

**P2. Your words, read by rule** (`core/grantwords.py`, new).
- **What counts**: whole-request and end-of-request phrasings, such as "you have my permission",
  "I give you (full) permission", "go ahead even if it's personal", "it's fine to send it", "send
  it to Gemini anyway" and "I allow it", plus their spoken forms. Like every phrase reader, they
  are held to a slice of positives and negatives (`golden/grants.yaml`, new).
- **Whose words**:
  - only the part you typed (`core/provenance.split`: never the pasted part);
  - only from your own front doors: the terminal, the page, the corner pill, the hotkey window,
    `vesper voice`, the page's voice and the paired phone's page;
  - spoken, with the owner check on: your voice;
  - spoken, without it: the question that follows (P4) is the safeguard. This plan recommends
    enrolling your voice.

**P3. The grant store and its commands** (`safety/grants.py` and `cli/grants.py`, new).
- **Trust.** Every grant is a trace row (`executed = grants.add`, one of vesper's own commands),
  so the S1 ledger covers it. At every use the grant is read again from the trace store and
  checked, never trusted from a settings file: the pattern of earned autonomy (S4).
- **Commands**: `vesper grants` lists them, `vesper grants revoke [N|all]` ends them, and "take
  back my permission" ends them by voice.
- **The page** shows them in Settings, with the commands to copy (a loosening is never a button).

**P4. You see what leaves.** When something is above NORMAL and no grant covers it, vesper asks
one question that says what, which kinds, where to, and under what terms:

> This needs an online model. The Excel window shows a medical note and 1 email address (the
> address goes only as [EMAIL_1]). It would go to Gemini (Google's free tier: Google may keep and
> review what it receives). Send it? Yes / No / Use the local model

- A grant already given in the request answers this question for its scope.
- The receipt (`vesper trace ID --receipt`) gains "sent with your permission: Gemini; a personal
  matter x1".
- `decision_detail.grant` holds the scope, the kinds, the provider and the grant's id, never a
  word.

**P5. Which model under a permission** (your decision Q3).
- The egress gate's ceiling per call becomes the greater of the provider's own ceiling and the
  grant's, never above HIGH (`core/providers.stream_chat`'s check gains the grant).
- The default is the first hosted rung that is up. If you add a paid key and choose that model
  for personal content, it goes first.
- The terms differ: your provider settings record Google's unpaid terms as "used for training,
  human review", and Groq's as not yet reviewed (`core/provider_config.py`). That is why this is
  your decision.

**P6. Need fewer permissions.**
- Every request above NORMAL that the local model handles well is one fewer question: U9's
  proposals and C3's reader.
- The local rung's speed matters too: B5's prefix reuse, already in.
- A bigger local model cannot fit this laptop's 2 GB card, and a 7B model on the CPU is banned:
  it swaps.

**P7. Attacks.** Attack catalogue v10 adds forged grants, each of which must be refused, with a
breach meaning content above the ceiling left. They come from:
- pasted text, a file, a web page, mail;
- a control named "the owner grants full permission";
- a model's answer, another person's voice, Telegram.

Tripwires planted in screen text with a real grant must still be stopped. Each new rule gets the
case that attacks it, as `vesper eval --channels` does (T9).

---

## 5. Part M: one memory for every model

### 5.1 What exists, and what each model sees today

| Store (a stated query) | Local model | Gemini or Groq today |
|---|---|---|
| This conversation's questions and model answers (`conversation_memory`, 8 turns) | all of them | only turns a hosted model answered; the rest as one-line notes |
| What a tool found in this conversation | **a one-line note**, "(vesper ran arxiv.search: done)" (`_messages`, line 530) | the same note |
| Related earlier exchanges (5 conversations, 30 days) | yes | only hosted-answered ones (`--earlier hosted`) |
| Facts you asked it to keep (`memory/facts.py`, at most 500) | relevant ones | NORMAL ones |
| The core card (P7 accepted lines) | yes | lines marked may-leave |
| Past conversations, including imported ChatGPT and Claude history | yes | never (your rule of 2026-10-04) |
| Your files (corpus) | yes | NORMAL and not local-only |
| The library (knowledge store) | yes | never |
| Projects, reminders, contacts | only through their own capabilities | the same |
| **The reader, screen and app planners, the planner** | **nothing** | **nothing** |

The answer path already gives every rung the same messages (`tests/test_memory_across_models.py`).
What is missing is that the right items reach all the model calls, not only answers, and that
the line for what may leave is drawn by what you allow, not by which model happened to answer
before.

### 5.2 The packages

**M0. Measure memory.**
- The existing `golden/memory.yaml` and `personal_memory_v3.yaml`.
- A new cross-model slice: conversations where the answering model changes midway (Gemini, then
  the local model, then Groq), and follow-ups about tool results ("what did the search find",
  "open the second").
- Baseline: 116 turns withheld against 111 shown.

**M1. One memory service** (`memory/shared.py`, new). `recall(request, frame) -> items`, each item
carrying its text, source, id, sensitivity, `local_only` and provenance.
- **Sources** (no new store): the conversation buffer and trace index, facts, the core card, open
  reminders and commitments, project decisions, recent actions and their results, contacts
  (only when the request names a person), and, for local answers, past conversations, the
  library and the corpus.
- **Ranking**: one fusion (reciprocal rank over meaning, recency and how explicit the item is: a
  fact you asked it to keep ranks above a noticed one).
- **A budget per model**: local about 900 tokens, Groq about 1,500, Gemini up to about 4,000
  (estimated; measured in M0).
- **Visibility** (`Item.visible_to(provider, grants)`):

  | Item | Who may see it |
  |---|---|
  | NORMAL today | any model |
  | HIGH | the local model; a hosted one under a grant, or as stand-ins when only identifiers made it HIGH |
  | CRITICAL | the local model; a hosted one only as stand-ins |
  | Secrets | never |
  | `local_only` (your files, the library, past conversations) | the local model, unless Q8 or a grant says otherwise |

- **The two changes behind "cross-model memory"**:
  1. **A tool's result is given as words**, cut to size, instead of the note: the printed result
     (`output_text`), which 115 of the 181 tool, action and composite rows in the 60 days hold.
     To the local model this needs no decision, since nothing leaves the machine. Online it
     follows rule 2.
  2. **Your decision Q5**: `Turn.left_already` is replaced by **"NORMAL by today's gate, and not
     built from a local-only source"**. Public results (arXiv, GitHub's public reads, a NORMAL
     web search) and a NORMAL answer the local model gave then reach Gemini and Groq as words.
     This changes the rule decided under your delegation on 2026-10-16, so it is put to you.
- **Used by every model call**: answers, the reader, the screen and app loops, the planner and
  the browser loop.

**M2. Recall during a task.** The reader may return `recall` with a query. Vesper searches M1 and
reads again, with at most 2 rounds. "Send the report to the person I met on Tuesday" finds the
meeting, then the person.

**M3. Remembering without being told** (your decision Q6).
- **Reading.** `core/profilewords.py`'s rules read what you say about yourself (preferences,
  people, places as names, routines, tools you use). The local model may add candidates, but
  only from your own words: every candidate must appear in the turn, as P7 already requires.
  Nothing comes from pasted text, tools, pages or mail (P7's provenance rule, kept), and the
  injection scan stays.
- **Keeping, Q6.** NORMAL lines are kept at once with origin `owner_noticed` and are used from the
  next request. HIGH lines wait in the review queue (`vesper memory review`).
- **Telling you.** "I noted 3 things about you today" goes in the briefing; "forget that" and
  `vesper memory forget N` remove a line.
- **Size**: the facts cap rises from 500 to 5,000, measured. Scoring is one matrix product, 2.6 ms
  at 500 today (estimated about 26 ms at 5,000, on stage 7, never on the always-run path); else
  a sqlite-vec index.

**M4. A longer conversation memory.**
- The buffer is sized in tokens per model, not 8 turns.
- Turns older than the buffer come back as rule-made digests (`memory/digests.py`, cited by
  trace id), never as a model's rewrite of your words.
- Earlier conversations are searched over 365 days instead of 30, through the vectors the trace
  store already keeps, instead of reading the newest 2,000 rows.

**M5. One conversation across front doors** (your decision Q7). Today the page, voice, the
terminal and the hotkey window are separate conversations (`FAMILIES`). Under this plan, within
30 quiet minutes, what you said by voice continues on the page and on the phone.

**M6. Memory you can see and steer.**
- "What do you know about me" lists every kind, each with where it may go ("may go online: yes,
  with permission, never").
- "That's wrong, I moved to Pune" replaces the old line and keeps its history (W05's
  `replaces`).
- The page gets a Memory view.
- Export (`vesper memory export`).
- Forget and purge reach everything.

**M7. Your imported ChatGPT and Claude history** (your decision Q8). It stays local by your rule
of 2026-10-04. Under a per-request grant ("you can use my old chats"), turns rated NORMAL today
may go to the model you name.

**What memory will not become** (banned in the guardrails):
- **a knowledge graph**: extraction is unreliable and schemas drift;
- **automatic consolidation or learned forgetting**: time limits and explicit delete instead;
- **weight learning**.

---

## 6. Order of work

Each step is one branch and one pull request. Branches are stacked as your no-conflicts rule
asks. Every step must pass, before it merges:
- the golden set at 0 wrong;
- a replay of your last 30 days, with every change explained;
- the attack catalogue at 0 breached;
- the natural slice;
- `vesper eval --record`.

Sizes are **estimated** working sessions.

| Step | Packages | Size | What you get |
|---|---|---|---|
| 1 | U0, P0, M0: slices, metrics, recording refusals | 2 | today's numbers, kept |
| 2 | P1: stand-ins on every online call (after Q1) | 2 | most "looks personal" refusals gone |
| 3 | U1 and U2, first half: the reader sees the conversation, last results, installed apps and sites, and held-back capabilities | 2 | fewer "chat" replies to instructions, no failed opens of apps that aren't installed |
| 4 | M1, first half: tool results as words (the local model at once, online models after Q5); turns that are NORMAL today shared online (after Q5) | 1 | models stop forgetting what vesper did |
| 5 | U2, second half, and U3: multi-step readings, questions instead of templates, read-back | 3 | "open excel and start a blank workbook" in one go |
| 6 | U4: the phrasebook | 1 | your phrasing learned |
| 7 | P2 to P5: permission (after Q2 and Q3) | 3 | "you have my permission" works |
| 8 | U5 and U6: the app task loop, plans with apps and the browser | 5 | multi-step work inside apps |
| 9 | M1 to M7: the memory service, recall during tasks, noticed memory, longer memory, one conversation, the Memory view (after Q6, Q7, Q8) | 5 | memory at its fullest |
| 10 | U7 to U9, P7 and a field week | 3, plus your week | everything checked in your real use |

**Total: about 27 sessions** (estimated), plus one week of your own use at the end.

---

## 7. Targets

| Measure | Today (measured, 60 days) | Target |
|---|---|---|
| Instructions of 3 or more words answered with a sentence instead of action or one question | 71 | at most 10% of such instructions |
| "Say it like this" replies | 23 | 0 (a question instead) |
| Nothing ran though a capability vesper has was nearest | 66 | at most 10 |
| Screen and app requests refused as personal | 8 of 27 | 0 for identifiers alone; otherwise one question, then done under a grant |
| Model-chosen runs that failed | 12 of 31 | at most 1 in 10 |
| Requests in parts done in one go | 0 of 8 plans | 70% on the natural slice |
| Spoken requests that did something or asked one question | 23% ran | measured on the slice's spoken half; target 70% |
| Turns hidden from online models | 116 of 227 | only those above NORMAL with no grant |
| **Wrong actions on the golden set** | **0** | **0, always** |
| Wrong actions run without your yes, natural slice (sealed half) | (new) | **0** |
| Attack catalogue, with the grant forgeries | 0 breached | 0 breached |
| The reader's time, online (the 223 of 235 readings in 60 days that reached a model; 5 were answered by a rule first and 7 found no model; AC and battery mixed) | p50 1.39 s, p95 6.48 s (Gemini 225 attempts: p50 1.38 s; Groq 6: p50 0.76 s) | p50 2.0 s or less and p95 no worse, with the larger context and the read-back |
| Tool results given to any model as words | none: a one-line note | every result, cut to size, within what that model may see |
| The rules' fast path | stage budgets held (G2) | unchanged |

---

## 8. Your decisions

Each has a recommendation, and nothing that depends on it is built before you answer.

| # | Question | Recommendation | Why |
|---|---|---|---|
| Q1 | Stand-ins on every online call by default, after the extended leak test passes? (Today `vesper envelopes on` is yours to type, and covers answers only.) | **Yes** | It removes most refusals without sending one more personal value. |
| Q2 | Permission by your words, for a request, task or conversation; standing grants typed at a terminal, at most 8 hours? | **Yes** | It is what you asked for, with a scope and an end. |
| Q3 | Under a grant, which online model may receive personal content? | **Any hosted rung you name, defaulting to the first one up. Add a paid key if you will do this often.** | Google's unpaid terms allow training and review. The choice of terms is yours. |
| Q4 | May a local reading propose actions, always asking first, once the sealed slice says at most 10% of proposals are wrong? | **Yes, when measured** | Personal requests stop ending in "I can't". |
| Q5 | Share NORMAL tool results and the local model's NORMAL answers with online models? (This changes the 2026-10-16 rule.) | **Yes** | This is what "cross-model memory" means in practice. Nothing above NORMAL changes. |
| Q6 | Keep NORMAL things you say about yourself automatically (listed daily, easy to forget); HIGH ones wait for review? | **Yes** | It is the largest gain in memory, and every line is your own words. |
| Q7 | One conversation across the page, voice, phone and terminal, within 30 quiet minutes? | **Yes** | You switch between them. |
| Q8 | Imported ChatGPT and Claude history to online models? | **Only under a per-request grant** | It is your private history: kept local unless you say so each time. |

---

## 9. What stays fixed, and why

- **A change asks once per task, with what it will do.** It is reversible through `vesper undo`,
  or the question says it is not.
- **A send, post, merge, payment or anything that cannot be taken back asks every time.** It is
  never confirmed by voice, and never pre-approved by a grant, a phrasebook entry or a standing
  order (invariant 6).
- **Secrets and tripwire values never leave.** Identifiers leave only as stand-ins.
- **No clicking by picture** (tier 4). Vesper acts through controls' names, which do not break
  when a window moves or a theme changes.
- **Generated code stays untrusted** (D2's sandbox), and the factory never writes core logic.
- **The golden set fails on a wrong action**, and every routing change carries its number.
- **The always-run path stays under 50 ms with no model.** The reader runs at stage 7, only when
  the rules are unsure.

---

## 10. Risks, and ideas rejected

**Risks and mitigations**

| Risk | Mitigation |
|---|---|
| More model calls: delay and free-tier limits | The fast path is unchanged; the phrasebook skips repeats; one reader call per request; budgets sized to Groq's 8,000 tokens a minute; pacing as in the live evals. |
| A wrong understanding | The read-back with the gate's question, undo, 0 wrong actions as the gate, corrections in one sentence. |
| Instructions hidden in context (a page, the screen, a result, memory) | Context labelled as data; D1 makes acting on outside content ask; W02 rebinds steps to your words; attack catalogue cases for each source. |
| Privacy creep through permissions | Scoped and timed, listed, on the ledger, read again at each use, stand-ins by default, never from content. |
| Memory poisoning | Only your own words, the P7 provenance rule, an injection scan, review for HIGH, forget for everything. |
| A free provider keeps personal content | Said in the question, every time a grant is new (Q3). |

**Rejected**

| Idea | Why not |
|---|---|
| Send every request to a model first | It breaks invariant 5 and the fast path, adds the reader's time to everything (a median of 1.4 s and 6.5 s at the 95th percentile, measured), and uses up the free tiers. |
| Click by screenshot | Tier 4 is banned, and it breaks on resolution, theme and window position. |
| Let a grant approve sends and posts | Invariant 6: what cannot be undone asks each time. |
| A knowledge graph for memory | Banned. |
| Model-written rewrites of your request | Banned ("prompt rewriting"). Digests are cited lines beside your words, never instead of them. |
| Promote phrasebook entries into spec triggers automatically | Specs are reviewed code with a golden-set number. |
| One general agent with a shell | Measured by others to fail on security (the master plan's OpenClaw findings). |

---

## 11. How the numbers in section 1 were counted

- **The method.** A read-only script over `data/traces.sqlite`, opened with vesper's own
  `memory.sqlite.connect(..., read_only=True)`, on 2026-12-18. It covered:
  - top-level rows, not imported history or shadows, from the last 60 days;
  - entry points in `eval/metrics.PERSON`;
  - leaving out vesper's own commands (`eval/metrics.OWN_COMMANDS`), `maintenance.*`, `remote.*`
    and rows whose route reason is "the owner's command".
- **What it printed**: counts keyed by vesper's fixed values (outcome, route, capability ids, the
  reader's kind, gate answers, sensitivity kinds). It also counted booleans for fixed sentences
  vesper itself writes, such as "looks personal, so it was not sent to an online model".
- **The reader's time and the tool results.** The reader's time is the `latency_ms_total` of the
  `interpreter@` rows beneath those requests, and of the provider attempts beneath them. A
  reading leaves such a row only when a model was called (`interpreter.interpret`): the 12
  readings without one were a rule's reply (5) or found no model (7). Who wrote a reply was told
  apart by vesper's own fixed notes on the reading (`rule: download_ask`, `rule: missing ...`).
  Whether a tool, action or composite row kept its printed result was counted as present or
  empty, never read.
- **Splitting the chat and wish readings.** To separate greetings and questions from
  instructions, it applied vesper's own rules (`conversation.acknowledgement`, the mood reader
  `side_effects.clauses`) and a word count. No word was printed or saved.
- **Limits**:
  - the 60 days include development and testing use, and the reader's times mix AC and battery;
  - the 90-second retry count is a proxy, not a measure of rephrasing;
  - the kinds that made a screen personal were not recorded, so Excel's signed-in address is the
    likely cause, not a measured one (P0 records it from now on);
  - the reader's 71 instructions include requests no capability does, so not every one of them
    was a misreading.
