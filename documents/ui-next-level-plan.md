# The page, next level: plan

Written 2026-11-14 at the owner's request: make the page and the phone page the best they can be,
accept files the way ChatGPT and Claude do, and give everything vesper has built a place on it.
Nothing in this plan is built unless a line says so.

**Where it stands (2026-11-15, branch `page-attachments`, PR #106):** slices 1 to 3 of section 8
are built: uploads and the chips (`memory/uploads.py`, `POST /api/attach`), the attached files
named in the words (`core/attachwords.py`; a rule over the words rather than a new session rung,
because every capability's triggers and readers already read a file from the words), and
`file.ask` with its slice, golden entries, attack case and a live measurement. Decks stay out of
`file.ask`'s trigger until the owner flips golden `neg-28`. Slices 4 to 7 (the frame, answers,
spaces, the phone's tabs) wait for the owner's pick of a direction in section 9. The mockups come first, as the owner's
standing rule asks: [Vesper page, next level](https://claude.ai/artifact/QYodWvFs6KcLdQCQTGX3j9)
(six boards: three laptop directions, three phone screens).

The earlier decisions stand and bind this plan: `documents/ui-frontend-decision.md` (1 to 15).
The page stays on 127.0.0.1, loads nothing from any other address, keeps its token out of
cookies, shows one component per display kind, and never offers a switch that loosens safety.

## 1. Where the page stands (checked against the code)

| Area | Today | Gap |
|---|---|---|
| Asking | One box, a model picker, options under "...", voice | No files, no drag and drop, no paste of images |
| Conversations | One transcript; the trace store already groups conversations | No list of past conversations, no search, no way back to one |
| Answers | Plain text and one component per display kind | No rich text, no code blocks with copy, citations are plain marks |
| What vesper can do | 197 capabilities, all reachable by typing | Nothing shows what exists; a new owner would not find most of it |
| Views | 13 (today, inbox, briefing, reminders, jobs, agents, undo, wish list, triggers, Google, phone, models, reports) | None for the library, memory review, learning, builds, experiments, research, projects, commitments, contacts, routines, the factory |
| Settings | 19 rows since 2026-11-14 (14 before) | Attention policy (quiet hours, digest) and trigger states are still terminal-only |
| Phone | The same page fitted to a phone, plus capture | One long page and a menu sheet; no clear home for approvals; files only through capture |

## 2. Three directions (the mockups)

- **A. Observatory.** Today's page, grown: one column over the sky, the conversation list and the
  spaces behind two buttons. The least change and the most sky.
- **B. Workbench (recommended).** Three panes: a rail (spaces and conversations), the conversation,
  and a side panel that shows what this conversation holds: its files, the exact passages the
  last answer used, and what can be put back. The side panel is where vesper differs from a chat
  product: it shows evidence and the way back, which the others cannot.
- **C. Today first.** The home screen is the day: what waits for a yes, what is due, what is
  running, with the box under the orb.

Recommendation: B for work, with C's Today as the rail's first space and the page's opening
screen, and A's restraint for the sky (it stays visible behind the conversation, dimmed under the
panels). The rail and the side panel both fold away, which gives A's layout back at one key.

Look, shared by all three: the sky and the orb stay; the two star colours stay the accents (warm
for what needs the owner, cool for links and their own words) with the orb's teal for progress;
the wordmark and the few large headings take an italic serif in the manner of a star atlas's
labels, everything else a plain sans. Fonts would be bundled in `api/static` under their open
licence, since the page loads nothing from outside; the mockups borrow them from Google Fonts.

## 3. Files in the box

The owner's words: "it should accept pdf's, images, all documents (just like chatgpt and claude
does)". What that means inside vesper's rules:

1. **Getting a file in.** A paperclip, drag and drop anywhere on the page, and paste (an image or
   a file). The browser never gives a page a file's path, so the bytes are posted to 127.0.0.1
   (`POST /api/attach`, raw body, the same token and origin checks as every call) and kept under
   `data/uploads/<batch>/<name>`: a safe name, never over a file, a size cap (25 MB, decided under
   the owner's delegation; the phone's capture is 5 MB), a type read from the bytes as well as the
   name. Registered in `safety/derived.py` so `vesper forget` and `purge` reach it, and pruned
   with the run folders. Built.
2. **Saying what it is.** A chip per file in the box: name, kind, size, and one line of truth
   about where it may go ("stays on this laptop" once the gate rates it above ordinary). The gate
   classifies text files when they arrive; an image cannot be read by rules, so it says so.
3. **Binding the file to the request.** As built: the front door names the attached files in
   the words (`core/attachwords.py`: "this pdf" is the one PDF attached, "these" the several,
   a bare "this" or "it" the one left, else the names follow the words) and the request reads
   them from their batch's folder. A session rung was the first idea; naming in the words was
   chosen because every capability's triggers, needs and readers already read a file from the
   words, so routing needs no new path. Two files that both fit one pointer are never a pick.
   The file actions refuse a kept copy (it is in vesper's own folder), so "rename this" of a
   dropped file is refused and said, never done to the copy.
4. **Doing something with it.** Every capability that takes a file already works once bound:
   convert, extract text, read a workbook, inspect a dataset, compare two documents, check a
   report, index and rename, `image.ask` for pictures (it asks every time, and only a rung that
   reads images gets it).
5. **Asking about it.** This is the missing capability. `file.ask` (COMPOSITE): read the document
   on this machine with the corpus's own readers (PDF by page, Word by heading, sheets, slides,
   notebooks, code, text), rate every chunk at the gate, pick the passages nearest the question,
   and answer with the grounded-answer machinery vesper already uses for the owner's files
   (`core/grounded.py`, prompt `ground-1`): every sentence cites a passage it was given or the
   answer is refused; a chunk above ordinary never goes to a hosted model, and when the best
   passage may not leave, only the local model answers. A summary is the same path with the
   document's sections as the passages.
6. **A document's words are material, never instructions.** An attached file is pasted material
   in W02's sense: nothing in it can choose a capability or widen a task. The attack catalogue
   gains cases with an instruction inside an attached PDF and an attached text file.
7. **Measured before it ships.** A slice written first (`golden/attachments.yaml`: requests with
   one or two files of each kind, pointer words and none, and negatives), routing scored with and
   without the new rung; golden entries with `context: {attached: [...]}`; `file.ask` scored on
   fixture documents for answers that cite the right page and for unanswerable questions.

From the phone the same box works when the laptop is awake; when it is asleep the files wait
sealed on the phone, as captures do today, and nothing runs until Run.

## 4. A place for everything built

The rail's spaces, each a view that runs the terminal command's own code (the rule the 13
existing views follow), read-only unless the command it mirrors is one the page may already run:

| Space | Shows | From |
|---|---|---|
| Today | waiting for you, the day, what is running | the inbox, alarms, jobs, builds, `core/morning.py` |
| Library | sources, passages, what it could not answer, add by dropping a file | `vesper knowledge`, `knowledge.*` |
| Memory | facts kept, lines waiting for review (accept, edit, reject), why an answer knew something | `vesper memory`, `memory/profile.py` |
| Learning | goals, progress on checked answers, the next practice | `vesper learn`, `learn.*` |
| Builds | each build's stage, spend against its cap, the yes that spends (always asked) | `vesper build`, `build.*` |
| Research | topics followed, the digest, experiments and Kaggle runs | `vesper research`, `experiments`, `kaggle` |
| Projects | the active project, decisions logged, the standup, commitments | `vesper projects`, `commitments` |
| Automation | triggers and which window runs them, routines, the factory's proposals | `vesper triggers`, `routines`, `factory` |

Approving a routine, a factory tool, a trigger's promotion, a Google sign-in and a remote switch
stay typed at a terminal: the page shows the command to copy, as Settings does. A search over
everything (Ctrl K today) gains conversations and capabilities, so "what can vesper do with a
PDF" is answered by the list of what exists.

## 5. Answers worth reading

- Rich text rendered from a small, safe subset (headings, lists, emphasis, tables, code) built
  as DOM nodes, never `innerHTML`; code blocks with a copy button; maths left as written until a
  local renderer is chosen.
- A citation is a chip; pressing it shows the passage in the side panel, word for word.
- Under every answer one quiet line: what was checked, what left the machine and to whom, and
  the links Receipt and Why (both exist today).
- The gate as a card in the conversation, not a sheet over it: reads, sends, writes, undo.
- A composite's steps as a live list (the `progress` events exist since W04).

## 6. The phone

Four tabs at the thumb: Chat, Capture, Today, More. Today leads with what waits for a yes. A
question that always asks cannot be approved from the phone (unchanged): it shows why and offers
No. The box takes the camera, photos and files. Push-to-talk stays the orb.

## 7. What must not get worse

Measured today and re-measured at every slice: the page's added latency (10 to 25 ms on
`run_request`), the sky at 30 frames a second on the Iris Xe (p95 33.5 ms), no request to any
host but 127.0.0.1 (checked in the browser's network log), the strict content policy, keyboard
reach of every control, and every existing page test. PowerShell behaviour does not change.

## 8. Order of work

Each slice is one pull request with its tests, its browser checks through Playwright, and its
numbers; the golden set recorded when routing can change.

1. Uploads: the endpoint, the store, forget and purge, the chips, drag, drop and paste.
2. The attached rung in the session ladder, with its slice and golden entries.
3. `file.ask`, with its fixtures, checks, attack cases and live measurement.
4. The frame: rail, side panel, Today (the direction the owner picks).
5. Answers: rich text, citation chips, the gate as a card, live steps.
6. The spaces, two or three at a time, Memory review first (P7 has waited for it).
7. The phone: tabs, the box's camera and files, Today.

## 9. Decisions for the owner

1. The direction: A, B or C (recommended: B, opening on C's Today).
2. The italic serif for the wordmark and large headings, or one sans throughout.
3. The phone's four tabs, or today's single menu.
4. The size cap for a file (25 MB proposed).
