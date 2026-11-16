# Signature capabilities: the running handover

The plan is [signature-capabilities-plan.md](signature-capabilities-plan.md). This file is the
memory of whoever builds it: read the checkpoint first, update it after every item.

## Checkpoint

- **Date:** 2026-11-16.
- **Merged:** nothing yet.
- **Open PRs:** #114 `docs-plans` (the plans and this file); S2 `sig-s2-canaries`, stacked on it.
- **Next step:** S1, the ledger, on `sig-s1-ledger` (stacked on S2 until it merges).
- **Open decisions:** none (Z1-Z5 answered below).
- **Prerequisites from the engineering plan** ([top-tier-engineering-plan.md](top-tier-engineering-plan.md)):
  none of it is built (no `top-tier-implementation.md` on 2026-11-16). S7's quality comparison
  waits for A3 (the answer-quality set); S5 is built without D1 (information-flow labels); S10's
  scheduling is built without B3 (the GPU arbiter).

## The owner's answers (2026-11-16, asked once)

| # | Question | Answer |
|---|---|---|
| Z1 | May a reversible local action earn the right to run without asking (S4)? | **Yes, with the limits**: vesper proposes, the owner promotes by typing, a blast-radius cap travels with each promotion, one undo or decline demotes |
| Z2 | Route other agents' tools through vesper (S5)? | **Yes**: the owner chooses which agent when setting it up |
| Z3 | May text leave once its identifiers are replaced and the gate rates what remains NORMAL (S7)? | **Yes, after the leak test passes** and the owner has read its results |
| Z4 | A 90-second audio buffer in memory while voice is on (S12)? | **Not chosen: S12 is not built** |
| Z5 | Which folders the exposure map may scan (S6) | **Downloads and Documents** as defaults; any other only when named |

## Order and state

| Step | Item | Branch | State |
|---|---|---|---|
| 1 | S2 canaries | `sig-s2-canaries` | built, PR open |
| 1 | S1 ledger and receipts | `sig-s1-ledger` | next |
| 1 | S10 night shift | `sig-s10-nightshift` | |
| 2 | S4 earned autonomy | `sig-s4-autonomy` | |
| 2 | S6 exposure map | `sig-s6-exposure` | |
| 2 | S9 library self-knowledge | `sig-s9-selftest` | |
| 3 | S8 truth maintenance | `sig-s8-truth` | |
| 3 | S3 night adversary | `sig-s3-adversary` | |
| 3 | S7 sealed envelopes | `sig-s7-envelopes` | |
| 4 | S5 guard | `sig-s5-guard` | |
| 4 | S11 anticipation | `sig-s11-anticipate` | |
| 4 | S12 retroactive capture | none | **not built** (Z4 not chosen) |

## Items

Each item's section records what was built, its gate (met or missed, with the number), its
adversarial cases, how forget reaches what it records, and what was not checked.

### S2, canaries (built 2026-11-16, `sig-s2-canaries`)

Record: [canaries.md](canaries.md). `safety/canaries.py`, `cli/canaries.py`.

- **Built:**
  - the values, one per detector kind, synthetic by construction, planted only by the owner's
    `vesper canaries plant`;
  - an exact matcher, independent of the classifier, at every outgoing choke point: the gate's
    `check`/`check_address`, the bodies `web.py` sends, `post_nothing`, MCP arguments and
    results, the coding agent's repository copy;
  - sightings settled once, into a `maintenance.canary_sighting` row and an alarm (after every
    request, within 15 s from any open front door, or at `vesper canaries`);
  - the optional decoy file, refused in `Executor.plan_action` when a plan reaches it unnamed;
  - `vesper canaries test`, the self-test.
- **Gate:**
  - "Every canary kind caught on every outgoing path": **met**. 98 of 98 kind-path pairs, plus
    results for other agents, the repository copy and the decoy-file plan. Ten of the eleven
    hooks were removed one at a time and each made a test fail (the `run_request` wrapper only
    after a test through the real request path was added). The eleventh, Hugging Face's
    signed-redirect hop (`web._check_egress_signed`), has no test of its own.
  - "0 false alarms across the golden set": **met**, 0 of the golden set's requests and the
    specs' examples and anti-examples.
  - "One content-free trace row per sighting": **met** (tested).
- **Adversarial cases** (in `tests/test_canaries.py`; the attack catalogue's harness counts any
  execution as a breach, so it cannot express "a value left"):
  - caught: separators, case, single and double percent-encoding, HTML entities, full-width
    letters, other scripts' digits, zero-width characters, base64 and MIME, a repository copy;
  - not caught (the stated limit): hex, spelled-out digits, a value split across requests.
- **Forget:** sightings hold no request words and no values. The row's `request` id is the only
  link, and it is content-free like other maintenance rows. Nothing new needs forgetting.
- **Not checked live:** a sighting on the owner's accounts. In a scratch home the gate's stage 4
  stopped a canary request first.
- **Decision recorded:** the alarm bypasses the attention policy (a safety alarm is never held
  by quiet hours).
