# Standing checks: "tell me only when it changes" (top-tier D5)

D5 has two halves: standing checks (master plan B5), and the build loop with a real worker (P10).
**This record covers the first half only.** The build loop needs A1 (a real coding agent and
Docker, with the owner present, spending the owner's plan), so it is **deferred to A1** and not
started here.

## What was there

Standing orders (`core/orderwords.py`, `memory/orders.py`, `core/orders.py`; the OpenClaw-inspired
features, `documents/openclaw-features.md`) already gave most of B5:

- the owner's own words, with the schedule first;
- approval typed at a terminal, only for a TOOL that is AUTO and at most NETWORK (`approvable`),
  after a dry run of the words;
- runs in vesper core, with no model at run time;
- paused when the words reach anything else;
- said through the one notification policy (W08's hub: quiet hours, caps, focus).

So no monitor could reach an ACTION, and nothing but the owner's typed approval made one.

What B5 asks for that was missing:

1. **Silence when nothing is new.** Every run said its result, every time.
2. **B5's limits:**
   - a 15-minute floor (there were no minute schedules at all, so an hour was the shortest);
   - at most 20 checks;
   - switched off after ten failures in a row (a failing order kept failing aloud, forever).

## What happens now

**The words.** An order that ends with one of these phrases is a **check**:

- "... and tell me only when it changes"
- "; only tell me if it changed"
- "... let me know only if there's something new"
- "... tell me only if it's different"
- also "notify me" and "ping me"

`orderwords.propose_asked` strips the phrase before reading the request. It also adds
`tell: changes` to the schedule, whose `said` reads "every hour, only when it changes", so every
list (`vesper orders`, the page's Orders view) shows it with no change of its own.

**Minute schedules.**

| Said | Read as |
|---|---|
| "every 15 minutes", "every 20 minutes", "every 30 minutes", "every 45 minutes" | that schedule |
| "every half hour", "every half an hour" | every 30 minutes |
| "every 5 minutes" (under the floor) | a question: "every 15 minutes at the most often" |
| "every 25 minutes" (does not fit an hour) | a question naming what fits |

A minutes schedule falls on the clock (09:15, 09:30, ...), never "from when it was made"
(`memory/orders.next_due`).

**Quiet.** When a check's run is executed, the core hashes its result sentence (SHA-256 of the
whitespace-normalized sentence) and compares it with the last one it said:

- Same: nothing is said, and the run is recorded with outcome `unchanged`.
- Different: the sentence is said and its hash kept.

The first run always speaks. Only the hash is kept, in the order store's new `order_watch` table
(order id, digest, failures). The words are never kept. Forgetting an order removes its row.

**Limits.**

- **At most 20 checks:** `OrderStore.add` refuses a 21st live check with "stop one first". Ordinary
  orders are not counted.
- **Ten failures in a row pause any order:**
  - the count resets on a run that executes;
  - the tenth failure sets the order to `paused` with why ("it failed ten times in a row ...:
    approve it again to run it") and says so once.
- **Active hours:** quiet hours stay the hub's, as for every notice.
- **Waiting for an idle GPU:** does not apply, because an order calls no model.

**Routing.** The resolver hands anything `propose_asked` reads to `orders.propose`, so the grammar
is the routing.

## Measured

**Golden v99** (`chk-01..05`, `neg-448..451`):

- routing 1,160 of 1,200; recall@1 786 of 806; false dispatch 0.0%; **0 wrong**; extraction wrong
  values 0.
- `neg-450` ("can github notify me only when CI fails") goes to the wish list, not a model. That
  is the mood reader reading "notify me" as an instruction, the same pre-existing kind as
  `neg-430`. It is recorded as a known miss and not tuned. No order reads it: it has no schedule.

**The reader's cost** (battery, 2,000 calls each):

| Request | p50 | p95 |
|---|---|---|
| A check's words | 84-89 µs | 110-113 µs |
| Words that are not an order | 6-11 µs | 11-12 µs |

**Limits proved on a clock stand-in** (`tests/test_standing_checks.py`, 16 tests):

- a check says its first finding, keeps quiet on a repeat, and speaks on a change;
- an ordinary order still says every result;
- nine failures, one success, then ten failures pause it on the tenth;
- the 21st check is refused, while a 21st ordinary order is kept;
- the kept row holds no word of the result;
- forgetting an order removes its watch row;
- the order rules still refuse `fs.organise` and `gmail.send`.

The order tests that were already there (`test_standing_orders.py`, the Orders view) pass
unchanged.

## Limits

- **"Changed" means the sentence changed.** A result whose sentence carries a time or a count
  that moves on every run (for example "checked 3 minutes ago") will speak every time. No
  capability on the approvable list says such a thing today, but a new one could. B5's "worth
  telling you?" test by the local model is **not built**: no model decides at run time, as the
  standing orders' rule says.
- B5's acceptance number, **useful notices 80% or better in a labelled trial, is the owner's** to
  measure on the checks they make. It is not claimed here.
- Free-tier quota: a check calls no model. A networked read (GitHub, arXiv) every 15 minutes is 4
  calls an hour, within each service's own limit.
- Creating a check is still a standing order. Nothing runs until `vesper orders approve N` is
  typed.
