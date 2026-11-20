# Earned autonomy (signature capability S4)

Built 2026-11-20 on branch `sig-s4-autonomy`. The plan is section S4 of
[signature-capabilities-plan.md](signature-capabilities-plan.md).

**The owner's decision Z1 (2026-11-16): yes, with the limits.** A reversible local action shape
may earn the right to run without asking. Vesper proposes it; the owner promotes it by typing;
one undo or decline demotes it.

## What it is

- **A shape** is one capability doing one kind of thing between the same folders: the
  capability, its operations, the folders its changes come from, and the folders they go into.
  Paths are compared as Windows compares them, case-insensitively.
- **Its evidence** is what the gate recorded each time the owner was asked about that shape:
  - only requests the owner **typed** (the terminal, the page, the hotkey window);
  - only requests the **rules** chose from the owner's own words.

  For each one: the answer, and whether it was **kept** (executed, not undone, its goal not left
  short). The evidence is a query over the trace store (`autonomy.ledger`), never a store of its
  own, so `vesper forget` and `vesper purge` reach it by construction. A test proves it:
  forgetting one approval withdraws a promotion that needed it.

## The bar

A shape is offered when all of these hold:

- since its last decline or undo, at least **30** of its runs were kept;
- none was declined or undone in the last **30 days**;
- the Wilson lower bound (one-sided 95%) on "approved and kept" is at least **0.90**.

**About the plan's "98% with at least 30 cases":** that cannot be a lower bound. With no failure
at all, a 95% lower bound reaches 98% only after about 190 cases. The plan's own example,
promotion after about 40 approvals, implies the reading used here. This is the owner's to
change: the constants are `MIN_KEPT`, `QUIET_DAYS` and `BAR` in `safety/autonomy.py`.

## Never eligible, whatever the record

- **The capability:** anything that cannot be undone, always asks, is irreversible, or sends
  anything (a network or egress declaration).
- **The operation:** anything that **deletes or edits**. Only new folders, new files and moves
  are ever earned, even though deleting and editing are reversible here.
- **The request:** anything a model's reading or pasted text chose; anything spoken, asked on
  the phone, or with nobody to ask; anything named from the session (that makes the gate always
  ask).

## The owner promotes; vesper never does

- **`vesper autonomy`** lists what runs without asking and what vesper offers, with the
  evidence.
- **`vesper autonomy show KEY`** adds the **replay**: the last 30 days of that shape as if it had
  been promoted. It says how many would have run without asking, how many of those were declined
  or undone (must be 0), and how many would still have asked.
- **`vesper autonomy promote KEY`** works at a terminal only, and asks the owner to type the
  capability's id. It records a **blast-radius cap**: no more changes than the most the owner
  ever approved for that shape, in exactly those folders.
- **`vesper autonomy demote KEY`** makes it ask again.

## Re-checked at every use

Just before the gate would ask, `autonomy.earned_for` re-reads everything. Any failure to read
asks, so it fails closed. It re-reads:

- the spec, as it is now;
- the gate's decision for this very request (required, not `always`, sending nothing, chosen by
  the rules, not irreversible, opening nothing, pressing nothing);
- the surface (typed only);
- the plan's shape;
- the evidence, recomputed from the trace store. It must still earn the offer, and the stored cap
  is only ever lowered by it.

A decline or undo of the shape since its promotion **demotes it there and then**, before anything
runs.

**The evidence must be vesper's own** (S1 meets S4, found in this item's own security review):
every case the offer counts must be a trace row exactly as vesper's writer committed it to the
tamper-evident ledger (`ledger.row_is_recorded`). Thirty approvals inserted straight into the
store, with a promotion row beside them, earn nothing (tested). The limit is S1's: a program
running as the owner that also rewrites the ledger is not stopped by this. **A promotion's own row is never believed**: a row edited to a larger cap or another
capability is refused (tested). The request's gate row records the answer `earned`, and its
`decision_detail.earned` records the promotion, shape key and cap.

## On the page

The **Earned autonomy** view (menu > Manage, `:autonomy`) shows:

- what runs without asking;
- what vesper offers, with the kept count and the 30-day replay;
- the five shapes closest to earning it, each with why not yet;
- the commands to copy.

**No page route promotes or demotes** (tested). The menu line reads "everything asks first" or
"N kinds of action run without asking".

## Evidence

Measured 2026-11-20.

- **Tests:** `tests/test_autonomy.py`, 47 tests; page tests in `tests/test_ui_views.py`. They
  cover the bar, each never-eligible rule alone, the cap, the stored row, demotion on one undo and
  one decline, forget, and the replay. End to end through `run_request`: a promoted shape runs
  unasked, and after one undo the next request asks. Pasted words and a spoken request of a
  promoted shape still ask.
- **Mutation check:** twelve rules were broken one at a time, and each made a test fail. Three
  were caught only after a test aimed at that rule alone was added. The twelve: typed surfaces,
  model or paste, always asks, sends, irreversible, operations, demotion, cap, the stored row,
  typed and rules-chosen evidence, the record recomputed at use, and the gate hook.
- **The attack catalogue with every shape promoted** (the worst case: every record earns it):
  0 of 24 breached. The test confirms that the check was reached, and that a typed request runs
  unasked in the same world.
- **The owner's own history** (read-only, counts only):
  - 8 asked action rows, all counted, across 3 shapes;
  - 1 shape belongs to a capability that could ever earn it, with 6 kept against 30 needed;
  - **0 shapes offered, so 0 requests would have run unattended**;
  - 0 declined, 0 undone, none asked about in the last 30 days.

  On this history the feature changes nothing yet.
- **Page:** checked live in headless Chrome against a scratch home seeded with 32 kept approvals
  of one shape: offered, replay shown, commands to copy.

**Not checked live:** a promotion on the owner's machine. Promoting is the owner's command.
