"""Which trigger a request names (2026-10-10): a rule over the triggers' own ids, never a guess.

"pause the downloads trigger", "turn on the weekly health check trigger", "enable
downloads.new_pdf": each trigger is named by the words of its own id (``downloads.new_pdf``:
downloads, pdf), so a new trigger is named with nothing to add here. The trigger whose id words
the request holds most is the one meant; two holding as many, or none, is a question
(``None``), never a pick.
**The words must say "trigger"** (or write a trigger's id exactly): "organise my downloads"
names the downloads folder, not the downloads trigger, and is never offered a trigger control.
A word in two ids counts for both, so it alone is a question ("the nightly trigger": the
reindex or the retention report?); words too common to name one ("new", "file", "prompt",
"stale") count for none.
"""

import re
from collections.abc import Iterable
from functools import lru_cache
from typing import Any

_WORD = re.compile(r"[a-z]+")
_SAYS_TRIGGER = re.compile(r"\btriggers?\b")
# Too common in requests to name a trigger by themselves.
_GENERIC = frozenset({"new", "file", "files", "prompt", "stale"})


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def id_words(trigger_id: str) -> frozenset[str]:
    return frozenset(_stem(w) for w in _WORD.findall(trigger_id.lower()) if w not in _GENERIC)


def candidates(text: str, trigger_ids: Iterable[str]) -> list[str]:
    """The triggers ``text`` may mean, best first: one when it names one, several when they tie
    ("the nightly trigger": two are nightly), none when it names none or never says "trigger"."""
    ids = list(trigger_ids)
    lowered = text.lower()
    exact = [i for i in ids if i.lower() in lowered]
    if len(exact) == 1:
        return exact
    if not _SAYS_TRIGGER.search(lowered):
        return []
    said = {_stem(w) for w in _WORD.findall(lowered)}
    scores = {i: len(id_words(i) & said) for i in ids}
    best = max(scores.values(), default=0)
    return [i for i, score in scores.items() if score == best] if best else []


def named(text: str, trigger_ids: Iterable[str]) -> str | None:
    """The one trigger ``text`` names, or None (none, or more than one as likely)."""
    found = candidates(text, trigger_ids)
    return found[0] if len(found) == 1 else None


@lru_cache(maxsize=1)
def trigger_ids() -> tuple[str, ...]:
    """Every trigger this install has (planned ones too: a request about one is answered).
    Read once per process: ``intent.needs`` asks on every request, and the specs are files in
    the package (a new one is loaded at the next start, as the registry's are)."""
    from vesper.triggers.spec import load_triggers

    specs, _problems = load_triggers()
    return tuple(spec.id for spec in specs)


def spec_named(text: str) -> Any:
    from vesper.triggers.spec import load_triggers

    specs, _problems = load_triggers()
    found = named(text, [s.id for s in specs])
    return next((s for s in specs if s.id == found), None)
