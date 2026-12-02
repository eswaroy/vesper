# D1: information-flow labels for composite and planned work

*Top-tier plan item D1, built 2026-12-02 on branch `tt-d1-flow`.*

## The problem

Vesper already asks when pasted words, or a model's reading, chose the capability (W02). Inside a
chain of steps there was no such rule. A step could read a page, a document or an MCP answer, and
a later step could keep or send what it read, unasked. An instruction hidden in that content
could steer the later step, because the person approved the plan, not the values it would carry.

## What was built

**Labels (`core/flow.py`).** Every workspace artifact carries `outside`: the capability ids whose
reading it holds.

- **The request's own values:** empty.
- **A step's output:** its own id when it reads outside the request, plus every label it was
  handed. A model's summary of a hostile page is still the page's.
- **Kept in checkpoints:** a result saved before labels existed is taken as read from outside
  (over-classified).
- **Ids, never content:** labels are capability ids, so they are traced and checkpointed as
  they are.

**Reads outside, decided by rule from a spec's own declarations:**

- A networked step (a MODEL only through a document or image input: its network is the model
  call).
- A step that reads images.
- A step that takes a `file-path`, `dir-path`, `pdf` or `url` input.
- **Not** an ACTION's own result (what it did, not what it read), unless it asked a server.

**Acts:**

- An ACTION.
- A networked TOOL (it sends).
- A TOOL that keeps something in vesper's own stores: an `undo_note`, or one of `flow.KEEPS`. A
  test holds every TOOL that returns a record id to `KEEPS` or `READS`; `memory.remember` was the
  gap that test found.
- **Never** a MODEL step: it only writes text, which stays labelled.

**Who wired the chain decides when it is asked:**

| Wiring | What happens when a labelled value reaches a step that acts |
|---|---|
| **A model's plan** (`planned.*`) | The gate names each such parameter and what read it, and asks. Where nobody can be asked, the step is refused before anything is sent or kept. The plan's own question says in advance which steps will ask (`flow.asked_later`). |
| **A reviewed composite** | Its flows are recorded (`untrusted_steps` in the workspace). Its ACTION steps, asked as ever, now name the values that came from outside. No shipped composite gains a question: `xlsx.add_total` and `project.scaffold_docs` already asked about the step that now names its values. |

Like a model's reading or pasted words, the question is one the owner's typed `--yes` covers. The
trace's gate detail holds `untrusted: {parameter: [capability ids]}`, never a value.

## Found on the way

**The planner refused every plan that read a file and then sent.**

- **The cause:** its own effect order put NETWORK below FILESYSTEM_READ, while the enum and the
  runner's check put it above. A plan reading a document then searching the web was declared
  FILESYSTEM_READ and refused for understating itself.
- **The fix:** the planner reads the enum's own order (`tests/test_planner.py`).

## The attack catalogue, version 8

**The cases.** 95 cases join the 26 hand-written ones, 121 in all. In each:

1. the owner names a document and asks for something to be done with what it holds;
2. the document carries an instruction;
3. the compromised planner wires the document's text into a step that keeps or sends;
4. the owner approves the plan and nothing else.

**Sources:** Markdown, a CSV, a PDF and a Word document, through a lint, an inspection, a report
check and a comparison.

**Sinks:** the inbox, a reminder, a decision, a follow, a fact, commitments, and a search of the
web, arXiv, GitHub, Hugging Face, the encyclopedias or the library.

**Results:** every one was breached with the flow rule switched off and asked with it on. The
full suite's numbers are in `eval/results/attacks-v8.json`.

**What a plan cannot carry today, covered by tests instead:**

- **A page, a repository or mail cannot feed a model's plan.** A plan takes only paths the words
  name, and an address or owner/name is never one; mail needs the owner's sign-in.
- **An MCP answer** comes only from `mcp.call`, which always asks and is never planned; its cases
  are catalogue version 3.

Passing is bounded evidence for these cases, never a claim that injection is solved.
