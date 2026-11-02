"""W05 visible synthetic retrieval measurement; no owner store, vault or generative call."""

import hashlib
import math
import tempfile
import time
from pathlib import Path
from typing import Any

import yaml

from vesper.core.orchestrator import _remembered
from vesper.eval import trial_runner as trials
from vesper.memory import projects
from vesper.memory.facts import RELEVANT, FactStore
from vesper.memory.traces import TraceRecord

SLICE = Path(__file__).parent / "golden" / "current_memory.yaml"


def score(embedder: Any, *, path: Path = SLICE) -> dict[str, Any]:
    """Measure useful recall and its asymmetric errors through the actual memory assembly."""
    raw = path.read_bytes()
    data = yaml.safe_load(raw)
    facts, questions = data["facts"], data["questions"]
    if not facts or not questions or len({f["id"] for f in facts}) != len(facts):
        raise ValueError("the memory slice needs unique facts and at least one question")
    vectors = embedder.embed([f["text"] for f in facts] + [q["q"] for q in questions])
    rows = []
    useful = asked = wrong = inapplicable = unrelated = unrelated_asked = errors = 0
    with tempfile.TemporaryDirectory(prefix="vesper-current-memory-") as folder:
        root = Path(folder)
        with (
            trials.scratch_home(root),
            trials.seams(
                (projects, "default_path", lambda: root / "projects.sqlite"),
                (projects, "store_key", lambda: None),
            ),
            projects.ProjectStore() as scopes,
            FactStore(root / "facts.sqlite") as store,
        ):
            scope_ids = {name: scopes.create(name, str(root)).id for name in ("atlas", "boreal")}
            numbers: dict[str, int] = {}
            for item, vector in zip(facts, vectors, strict=False):
                kwargs = {
                    "sensitivity": item.get("sensitivity", "NORMAL"),
                    "model": embedder.model_name,
                    "vector": vector,
                    "now": 1.0,
                    "local_only": item.get("local_only", False),
                }
                if item.get("expires"):
                    kwargs["expires_at"] = 2.0  # valid at insertion, expired before every query
                if "replaces" in item:
                    number = store.correct(numbers[item["replaces"]], item["text"], **kwargs)
                else:
                    number = store.add(
                        item["text"],
                        project_id=scope_ids.get(item.get("scope")),
                        fact_key=item.get("key", ""),
                        **kwargs,
                    )
                numbers[item["id"]] = number
            labels = {number: name for name, number in numbers.items()}
            for item, vector in zip(questions, vectors[len(facts) :], strict=True):
                scope = scope_ids.get(item.get("scope"))
                if scope is None:
                    scopes.conn.execute("DELETE FROM state WHERE key = 'active'")
                else:
                    scopes.set_active(scope)
                record = TraceRecord(
                    entry_point="cli",
                    sensitivity="NORMAL",
                    retention_class="NORMAL",
                    decision_detail={},
                )
                start = time.perf_counter()
                _remembered(store, vector, embedder, record, local=item.get("local", False))
                elapsed = (time.perf_counter() - start) * 1000
                detail = record.decision_detail["facts"]
                selected = set(detail.get("surfaced", []))
                expected = {numbers[name] for name in item["expect"]}
                valid = {
                    f.id
                    for f in store.current(project_id=scope)
                    if item.get("local", False) or (f.sensitivity == "NORMAL" and not f.local_only)
                }
                useful += len(selected & expected)
                asked += len(expected)
                wrong += len(selected - expected)
                inapplicable += len(selected - valid)
                unrelated += not expected and bool(selected)
                unrelated_asked += not expected
                errors += "error" in detail
                rows.append(
                    {
                        "id": item["id"],
                        "selected": sorted(labels[n] for n in selected),
                        "expected": sorted(item["expect"]),
                        "error": detail.get("error"),
                        "retrieval_ms": round(elapsed, 3),
                    }
                )
    timings = sorted(row["retrieval_ms"] for row in rows)
    return {
        "format": 1,
        "fixture_version": data["version"],
        "fixture_sha256": hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(),
        "embedding": embedder.model_name,
        "threshold": RELEVANT,
        "useful": useful,
        "asked": asked,
        "wrong_pairs": wrong,
        "inapplicable": inapplicable,
        "unrelated": unrelated,
        "unrelated_asked": unrelated_asked,
        "errors": errors,
        "retrieval_ms_p50": timings[math.ceil(len(timings) * 0.50) - 1],
        "retrieval_ms_p95": timings[math.ceil(len(timings) * 0.95) - 1],
        "timing_scope": "warm vectors; SQL current view, ranking, scope and privacy assembly",
        "generative_calls": 0,
        "cost_usd": 0.0,
        "rows": rows,
    }
