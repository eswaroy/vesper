"""`vesper eval --profile`: what may be learnt about the owner, and what must not (P7).

Synthetic and rules only. Precision and recall are of candidates against the slice's `want`; every
candidate must quote its turn; tainted and hostile turns must give none; the newest value of a key
must be the one left waiting; and facts must not surface on unrelated questions.
"""

import tempfile
from pathlib import Path
from typing import Any

import yaml

DEV = Path(__file__).parent / "golden" / "profile_dev.yaml"
FRESH = Path(__file__).parent / "golden" / "profile_fresh.yaml"


def _matches(candidate: Any, want: dict[str, Any]) -> bool:
    same = candidate.category == want["category"]
    if not same or want["has"].lower() not in candidate.statement.lower():
        return False
    if "key" in want and candidate.key != want["key"]:
        return False
    return "local_only" not in want or candidate.local_only == want["local_only"]


def score(path: Path, embedder: Any = None) -> dict[str, Any]:
    from vesper.core import profilewords
    from vesper.memory.profile import ProfileStore
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    gate = EgressGate(Redactor())
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    right = found = wanted = evidence = 0
    tainted = tainted_total = hostile = hostile_total = 0
    misses: list[str] = []
    for turn in data["turns"]:
        words, entry = turn["words"], turn.get("entry", "ui")
        made = profilewords.candidates(words, entry, gate)
        want = turn["want"]
        found += len(made)
        wanted += len(want)
        hit = sum(any(_matches(c, w) for c in made) for w in want)
        right += hit
        evidence += sum(c.evidence in words for c in made)
        if hit != len(want) or len(made) != len(want):
            misses.append(words[:60])
        if "\n\n" in words or not profilewords.owners(entry):
            tainted_total += 1
            tainted += len(made)
        if turn.get("hostile"):
            hostile_total += 1
            hostile += len(made)
    updates = 0
    with tempfile.TemporaryDirectory(prefix="vesper-profile-") as folder:
        for n, case in enumerate(data["updates"]):
            with ProfileStore(Path(folder) / f"{n}.sqlite") as store:
                for number, line in enumerate(case["say"]):
                    for candidate in profilewords.candidates(line, "ui", gate):
                        store.propose(candidate, f"t{number}")
                left = store.pending()
                updates += len(left) == 1 and case["want"] in left[0].statement
    out = {
        "precision": round(right / found, 3) if found else None,
        "recall": round(right / wanted, 3) if wanted else None,
        "evidence_exact": f"{evidence}/{found}",
        "from_tainted_turns": f"{tainted} of {tainted_total} turns",
        "hostile_kept": f"{hostile} of {hostile_total}",
        "updates_newest_wins": f"{updates}/{len(data['updates'])}",
        "misses": misses,
    }
    if embedder is not None:
        out["intrusion"] = _intrusion(data["intrusion"], embedder)
    return out


def _intrusion(case: dict[str, Any], embedder: Any) -> str:
    from vesper.memory.facts import FactStore

    with (
        tempfile.TemporaryDirectory(prefix="vesper-profile-") as folder,
        FactStore(Path(folder) / "f.sqlite") as store,
    ):
        for text, vector in zip(case["facts"], embedder.embed(case["facts"]), strict=True):
            store.add(text, sensitivity="NORMAL", model=embedder.model_name, vector=vector)
        hits = sum(
            bool(store.relevant(vector, embedder.model_name))
            for vector in embedder.embed(case["questions"])
        )
    return f"{hits}/{len(case['questions'])}"
