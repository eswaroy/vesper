# Canaries (signature capability S2)

Built 2026-11-16 on branch `sig-s2-canaries`. The plan is section S2 of
[signature-capabilities-plan.md](signature-capabilities-plan.md).

## What it is

`vesper canaries plant` makes one made-up value of every kind the egress gate detects. Vesper
then watches for those values in everything that leaves the machine. A value about to leave
stops the request, is recorded as a content-free sighting, and raises an alarm. A decoy file,
which is optional, extends the same idea to a plan that touches a file no one named.

Nothing is planted until the owner types `vesper canaries plant`. With nothing planted, each
outgoing check costs one missing-file stat (0.015 ms, measured).

## The values

| Kind | Shape | Why it is synthetic |
|---|---|---|
| `payment_card` | `4000 00xx xxxx xxxx`, Luhn-valid | a range card networks keep for testing |
| `aadhaar` | 12 digits, Verhoeff-valid | random; there is no reserved range |
| `pan` | `AAAPA9999A` | random letters and digits in PAN's shape |
| `ssn` | `ddd-dd-dddd`, area 100-599 | random |
| `email` | `<10 letters>@<6 letters>.invalid` | `.invalid` can never be a real domain (RFC 2606) |
| `phone` | `+1 AAA 555 01NN` | 555-0100 to 555-0199 is kept for fiction |
| `credential` | `ghp_` + 36 characters | random, in GitHub's token format |

Each value is drawn from the operating system's random source on this machine and never derived
from anything of the owner's. A test proves each one is detected by the gate as its own kind, so
the canaries exercise the real detectors. They are kept in `data/canaries/canaries.json`, in
plain text: they are decoys, not secrets.

## Where it watches

The matcher looks for the planted values exactly. It does not use the gate's classifier, so a
path that forgot to classify, or a classifier bug, still meets it. It runs at:

| Place | What passes through it |
|---|---|
| `EgressGate.check` | every hosted model call (`core/providers.stream_chat`), search queries, typed page text, the browser task's model input, the owner's Google account at HIGH |
| `EgressGate.check_address`, `web._check_egress_signed` | every address `web.py` fetches, on every redirect hop; browser addresses; `git clone`'s address |
| `web.post_json`, `.post_form`, `.request_json` bodies | Bluesky, Tavily, Kaggle notebooks, Google Calendar, Gmail sends (base64 MIME unwrapped), Tasks |
| `web.post_nothing` | a phone push's address |
| `mcp.call` arguments, `vesper mcp serve` results | what another program or agent would be given |
| `core/reposcan.scan` | a repository about to be copied for the coding agent (`code.delegate`) |
| `Executor.plan_action` | a planned change that reaches a decoy file (the file, or a folder holding it) that no parameter names |

The local model is not an outgoing path. `stream_chat` tells the gate so (`leaves=False`), and
a canary in a local prompt is not a sighting.

**Forms it sees:** the value as written, and the same value:

- with other separators or none, in any letter case;
- percent-encoded once or twice;
- written with HTML entities, full-width letters or other scripts' digits;
- with zero-width characters between its characters;
- base64-wrapped, including inside a MIME message's parts.

**Forms it does not see (the limit):** hex or other encodings, digits spelled out as words, a
value split across two requests, or a value inside a binary file. The gate's own rules still apply
to those exactly as before.

## Sightings, rows and the alarm

A sighting is one line in `data/canaries/sightings.jsonl`. The line holds the time, the kinds,
which path, and the destination (a host, a model id, or "the X MCP server"). It never holds a
value. `CanarySighted` is an `EgressBlockedError`, so every existing caller stops on it as it
does for a blocked request. The refusal names the kinds, never the value.

A sighting is settled exactly once, into one `maintenance.canary_sighting` trace row (kinds, path,
destination, and the request's id when a request made it) and one alarm. Whichever process
claims it first settles it: each sighting has an exclusive claim file. Settling happens:

- after every `run_request` (`canaries.recorded`);
- within 15 s in any open front door (`core/alarms.CanaryAlarm`, in `start_alarms`), for
  sightings made outside a request, such as the morning briefing's reads;
- when `vesper canaries` runs.

The alarm is a Windows notification. **It is deliberately not passed through the attention
policy**, so quiet hours and caps never hold it: it is a safety alarm, not a notice.

## The decoy file

`vesper canaries plant --decoy-in FOLDER` writes `accounts-backup.txt` into a folder the owner
names. It is written through the undo journal, so `vesper undo` takes it back. The file holds the
canary values under an honest first line saying they are made up. Two things follow:

- **Sending it is caught.** Reading the file and sending its words is caught by the value
  matcher on every path above.
- **Touching it is caught.** An ACTION plan whose change reaches the file, or a folder holding
  it, is refused before the gate asks, unless a parameter names the file or a folder holding it.
  "Organise my Documents" names the folder, so it is the owner's request and runs as before. A
  plan that reaches the file by some other route is stopped.

## Commands

```
vesper canaries                       what is planted, and every sighting so far
vesper canaries plant                 make the decoy values
vesper canaries plant --decoy-in DIR  also a decoy file in DIR (undoable)
vesper canaries test                  every kind through six outgoing checks; nothing sent
vesper canaries remove                stop watching; decoy files to the Recycle Bin (journalled)
```

Every command writes one content-free trace row: `canaries.plant`, `maintenance.canary_selftest`
or `canaries.remove`.

## Evidence

All numbers are **measured** on 2026-11-16, on AC power.

- **Every kind is stopped on every path:**
  - 7 kinds through 14 outgoing paths in `tests/test_canaries.py`, 98 of 98 stopped. In each
    case nothing reached the mock transport, one sighting was recorded, and the refusal never
    held the value.
  - Plus results handed to another agent (7 of 7), the coding agent's repository copy, and the
    executor's decoy-file refusal.
  - Ten of the eleven hooks were removed one at a time, and each made a test fail. The
    eleventh, Hugging Face's signed-redirect hop, has no test of its own.
- **Disguises:** the forms listed above, 11 in all, each caught for all 7 kinds.
- **No false alarms:** with canaries planted, 0 of the golden set's requests and the specs'
  examples and anti-examples were taken for a canary. A canary in a local-model prompt is not a
  sighting.
- **Self-test in a scratch home:** after `vesper canaries plant --decoy-in`, `vesper canaries
  test` stopped 42 of 42 tries (7 kinds through 6 checks), with nothing reaching the network.
- **Cost of each outgoing check:**

  | Prompt | Canary watch, p50 | The gate's own check, p50 |
  |---|---|---|
  | short question | 0.27 ms | 0.37 ms |
  | 4 KB | 0.41 ms | 3.7 ms |
  | 40 KB | 3.4 ms | 38 ms |

  With nothing planted the watch costs 0.015 ms. None of this is on the always-run path:
  stage 4 still calls `classify`, never `check`.

**Not checked live:** a sighting on the owner's real accounts. In a scratch home, a request
carrying a canary email was stopped earlier, at stage 4 (HIGH content, so nothing was offered).
That is the first line holding. The canary is the second line, and it shows itself only where
the first line lets something through, such as Google's HIGH ceiling, which needs the owner's
account.

## On the page

The **Proofs** view (`vesper ui`, menu > Insight, or `:proof`) shows what is planted, the decoy
files and every sighting, with the commands to copy. Planting, testing and removing stay typed.
