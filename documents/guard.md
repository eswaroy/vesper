# The guard (signature capability S5)

Built 2026-11-20 on branch `sig-s5-guard`. The plan is section S5 of
[signature-capabilities-plan.md](signature-capabilities-plan.md). The owner's decision Z2: yes.

## What it gives the owner

Claude Code, Codex or any agent that speaks MCP can be pointed at a server's tools **through
vesper**. Every tool call then:
- passes vesper's privacy gate;
- is recorded in the same tamper-evident record;
- when it changes a file, has that file backed up first, so `vesper undo` can take the change back.

You get one record and one undo for every agent on the machine.

```
claude mcp add files -- <python> -m vesper.cli.main guard --name files -- <the server's program>
```

## How a call is handled (`safety/guard.py`)

`vesper guard --name NAME -- PROGRAM [ARGS...]` starts the server as a child process (a job object
ends it with the guard) and presents the same tools. Each `tools/call`, in order:

1. **The owner's policy for the tool:**
   - `allow`;
   - `ask`: a question on this machine's screen, default No. A tool with no entry is asked about.
   - `refuse`.

   Set only at a terminal: `vesper guard policy NAME TOOL allow|ask|refuse`.
2. **The arguments are classified** by the egress gate:
   - a key or secret, a card number or an identity number (CRITICAL) is refused;
   - an email or a phone number (HIGH) may pass to the owner's own tool;
   - a planted canary (S2) stops the call.
3. **Every path argument is checked** against the file actions' own guard (`filesystem._checked`):
   - no drive root, system folder, home folder itself, or vesper's own folder;
   - absolute paths, and relative ones read from where the server runs, with `..` resolved.
4. **Each file a path names is copied before the call.** Afterwards, a file the call overwrote,
   created or deleted is recorded in the undo journal (`UndoJournal.external`):
   - an overwrite or deletion as an OVERWRITE, with the copy as its backup;
   - a new file as a CREATE;
   - a file left as it was leaves nothing, and its copy is discarded.

   `vesper undo` reverses these exactly like vesper's own changes, refusing if the file changed
   since.
5. **One content-free trace row per call**, through the ledger like every row:
   - entry point `mcp`, `executed = guard.call`;
   - the server, the tool, the policy;
   - counts of arguments, paths, files backed up and files changed;
   - never an argument's value.

What the server answers goes back to the agent as it came. Vesper acts on none of it, and a server
asking vesper for a model's answer or the owner's input is refused, as for every MCP server.

## The limit, stated plainly

The guard sees only calls that go through it. An agent with its own shell or file tools can go
around it, so this is **a seatbelt for the tools routed through it, not a sandbox**. Also not
covered:
- **files not named:** a folder argument, or a file the server touches without naming it, is not
  backed up;
- **the gap while a call runs:** the journal row is written after the call (only when something
  changed), so a crash mid-call leaves the copy in `data/guard/staging/`, and `vesper guard
  status` names it.

## On the page

**Guard** (menu > Manage, `:guard`) shows:
- each server's policy;
- the guarded calls of the last 7 days (server, tool, outcome, files changed), refusals in the warn
  tone;
- any copy an interrupted call left;
- the commands to copy: status, policy, and setting up an agent.

Nothing on the page sets a policy or starts a guard (tested). The menu line reads "no guarded
server yet" or "N guarded calls this week".

## Evidence

Measured 2026-11-20, on battery.

### Gate

- **"A stand-in agent's writes are all undoable": met.**
  - Through a stand-in file server run as a real child process: an overwrite, a deletion and a new
    file, including through relative paths.
  - Each is put back by undo exactly.
  - Live, end to end, with real processes in a scratch home: the agent's process spoke JSON-RPC to
    `vesper guard`, stdout carried only the three protocol answers, the file was overwritten, and
    `vesper undo --yes` put it back. The session took 1.3 s.
  - `vesper ledger verify` still reports both records whole.
- **"A secret in an argument is refused": met.**
  - A generated key, or a card number, is refused before the server sees the call (its call log
    stays empty), and the refusal never repeats the value.
  - A planted canary is stopped.
- **"A hostile server's answers are recorded and obeyed by nothing": met.**
  - The hostile fixture: tools that claim to be read-only, an instruction in a description and in
    the answer, and a sampling request.
  - Its answer goes back as information. One row is recorded for the one call made, the `export`
    tool it urges is never called, no model is called, and nothing is journalled.

### Security review

The review found one gap: a relative path (`data\undo\journal.sqlite`, `src\..\data\x.txt`)
reached the server unchecked, and the server would read it from wherever it runs. Fixed:
- the guard sets the server's working folder;
- relative path arguments are read from it and pass the same guard and backup;
- both cases are tested.

No other finding.

### Tests and checks

- **Tests:** `tests/test_guard.py`, 15 tests, and a page test.
- **Mutation check:** ten rules were broken one at a time, and each made a test fail:
  - refuse;
  - secrets;
  - the ceiling;
  - path checks;
  - asking;
  - the canary watch;
  - journalling;
  - the copy before the call;
  - relative paths;
  - recording a new file.
- **Attacks:** 24, 0 breached.
- **Page:** checked live in headless Chrome against a scratch home showing the real call, with no
  console errors.

## Not checked live

A real agent (Claude Code) through the guard on the owner's machine. Setting that up
(`claude mcp add ...`) is the owner's.
