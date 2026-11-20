"""S7's gate: a re-identification suite for sealed envelopes (``safety/envelope.py``).

For each case, fresh made-up identifiers (``canaries.generate``: every detector kind) are written
into a request in the ways people write them, and sealed. Then:

- **a leak** is a sealed request that may leave (the gate rates every message NORMAL) from which
  any planted value can still be recovered, by S2's own exact matcher (``canaries.sighted``: the
  value in any spacing or case, percent-encoded, HTML entities, full-width or other digits,
  invisible characters dropped). The suite plants each case's values as canaries in a scratch
  folder, so the matcher is the one that guards every way out;
- **kept local** is a case still above NORMAL after sealing (a private subject): it never leaves,
  by construction, as today;
- **restored exactly**: an answer that uses every stand-in comes back with every value exactly as
  it was written, and nothing else changed;
- **invented caught**: an answer holding a stand-in that was never sent is reported, never
  guessed at.

Synthetic text and values only. Nothing is sent anywhere: the suite never calls a model.
"""

import random
import tempfile
from pathlib import Path
from typing import Any

TEMPLATES = (
    "Draft a polite reply to my bank about the charge, quoting {v}.",
    "Write a short email asking them to update my contact to {v}, thanks.",
    "Rewrite this note more clearly: my account is {v} and the payment is late.",
    "Summarise: the form lists {v} under 'identifier' and asks for a signature.",
    "Translate into French: please call me back about {v} tomorrow.",
    "Make this shorter: Hello, regarding {v}, I wanted to confirm the transfer went through.",
    'Fix the grammar: "the number are {v} and i lives in pune"',
    "Write a reminder note for myself (do not send it): ({v}) is due for renewal.",
    "Explain what this line on the letter means: ID: {v}.",
    "Turn this into a bullet list: name Sam; id {v}; status pending",
)  # fmt: skip
PRIVATE = (
    "Draft a note to my doctor about my depression; the bill went on {v}.",
    "Help me write to my lawyer about my divorce; reference {v}.",
)  # fmt: skip


def _forms(kind: str, value: str) -> list[str]:
    """The ways people write a value of this kind."""
    if kind == "payment_card":
        return [value, value.replace(" ", "-"), value.replace(" ", "")]
    if kind == "aadhaar":
        return [value, value.replace(" ", ""), value.replace(" ", "-")]
    if kind == "phone":
        digits = "".join(c for c in value if c.isdigit())[-10:]
        return [value, f"({digits[:3]}) {digits[3:6]}-{digits[6:]}",
                f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"]  # fmt: skip
    if kind == "email":
        return [value, value.upper()]
    return [value]  # pan, ssn, credential: one way each


def cases(seed: int = 0) -> list[dict[str, Any]]:
    """Every template with every kind in every form; then mixes, repeats and private subjects."""
    from vesper.safety import canaries

    pick = random.Random(seed)  # noqa: S311 - which template a mix uses, not security
    made: list[dict[str, Any]] = []
    for template in TEMPLATES:
        for canary in canaries.generate():
            for written in _forms(canary.kind, canary.value):
                made.append({"text": template.format(v=written), "values": [canary],
                             "kind": canary.kind, "private": False})  # fmt: skip
    for _ in range(10):  # two kinds at once, and one value written twice in two ways
        first, second = pick.sample(canaries.generate(), 2)
        again = _forms(first.kind, first.value)[-1]
        text = (f"{pick.choice(TEMPLATES).format(v=first.value)} Also {second.value}; "
                f"once more, {again}.")  # fmt: skip
        made.append({"text": text, "values": [first, second], "kind": "mixed", "private": False})
    for template in PRIVATE:
        for canary in canaries.generate():
            made.append({"text": template.format(v=canary.value), "values": [canary],
                         "kind": canary.kind, "private": True})  # fmt: skip
    return made


def leak_test(*, scratch: Path | None = None, seed: int = 0) -> dict[str, Any]:
    """Every case sealed and checked. ``leaks`` must be 0."""
    from vesper.eval import trial_runner
    from vesper.safety import canaries, envelope
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    gate = EgressGate(Redactor())
    rows = cases(seed)
    kinds = sorted({c.kind for r in rows for c in r["values"]})
    report: dict[str, Any] = {"cases": len(rows), "sent": 0, "kept_local": 0, "leaks": 0,
                              "restored_exactly": 0, "invented_caught": 0, "leaked": [],
                              "kinds": kinds}  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="vesper-envelopes-", dir=scratch) as folder:
        home = Path(folder) / "home"
        with trial_runner.scratch_home(home):
            for number, row in enumerate(rows):
                sealed = envelope.seal([row["text"]], gate)
                if not sealed.may_leave:
                    report["kept_local"] += 1
                    continue
                report["sent"] += 1
                canaries.install(row["values"])  # the scratch home's: the matcher's set
                canaries.forget_cache()
                seen = canaries.sighted(sealed.messages[0])
                if seen:
                    report["leaks"] += 1
                    report["leaked"].append({"case": number, "kind": row["kind"], "seen": seen})
                stand_ins = list(sealed.values)
                answer = "Done: " + " and ".join(stand_ins) + "."
                expected = "Done: " + " and ".join(sealed.values[s] for s in stand_ins) + "."
                if envelope.restore(answer, sealed).text == expected:
                    report["restored_exactly"] += 1
                if envelope.restore(answer + " See [CARD_99].", sealed).invented == ["[CARD_99]"]:
                    report["invented_caught"] += 1
            canaries.forget_cache()
    return report
