"""Keeping an idea, and seeing what was kept (W13), in words on any front door: the same store as
the phone's capture box (``memory/inbox.py``). A capture runs nothing: that is the page's Run."""

import time
import uuid
from typing import Any

from vesper.capabilities.errors import PreconditionError

SHOWN = 30


def _store() -> Any:
    from vesper.memory import inbox as memory

    return memory.InboxStore(key=memory.store_key())


def add(words: str = "") -> dict[str, Any]:
    from vesper.api.phone import project_in, waits_in
    from vesper.memory import inbox as memory
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate, Sensitivity

    said = " ".join(str(words or "").split())
    if not said:
        raise PreconditionError('say what to keep: "keep this idea: ..."')
    if len(said) > memory.MAX_WORDS:
        raise PreconditionError("that is too long to keep here: save it as a file")
    gate = EgressGate(Redactor())
    found = gate.classify(said)
    if found.level is Sensitivity.CRITICAL:
        raise PreconditionError("vesper never keeps a card number, an ID number or a key "
                                f"({', '.join(found.kinds)}); nothing was kept")  # fmt: skip
    said, wait = waits_in(said)
    with _store() as store:
        capture, _ = store.add(uuid.uuid4().hex, "idea", said, project=project_in(said),
                               wait_for=wait, sensitivity=str(found.level))  # fmt: skip
    where = f" for {capture.project}" if capture.project else ""
    return {"capture_id": capture.id, "words": said, "project": capture.project,
            "said": f"Kept{where}: {said}. It runs nothing until you press Run."}  # fmt: skip


def listing(asked: str = "") -> dict[str, Any]:
    from vesper.memory import inbox as memory

    if not memory.default_path().is_file():
        return {"captures": [], "count": 0, "said": "Nothing is kept yet."}
    now = time.time()
    with _store() as store:
        kept = store.all(("new", "running"))
    rows = []
    for capture in kept[:SHOWN]:
        item = capture.as_item(now)
        days = item["age_s"] // 86400
        when = f"{days} days ago" if days else f"{item['age_s'] // 3600} h ago"
        late = ", too old to run" if item["expired"] else ""
        rows.append(f"{item['id']}: {item['words'] or '(shared)'} ({item['kind']}, {when}{late})")
    said = f"{len(kept)} kept." if kept else "Nothing is waiting."
    return {"captures": rows, "count": len(kept), "said": said}
