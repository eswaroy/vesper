"""The first run with no key and no local model (first-run plan, section 3.4).

When a question goes to a model and every rung was skipped because no key is stored and the
local model is not installed (by its files: an installed model that cannot run now, under
vesper's memory floor for instance, keeps that reason), the person is told that plainly, with
what still works and the two ways to get answers, instead of the cascade's last error. A rule
over the attempts' kinds, no model; the trace keeps the attempts and the error exactly as
before. Any other failure (a timeout, a rate limit, a refusal by the gate) keeps its own message.
"""

from typing import Any

NOT_SET_UP = frozenset({"missing_secret", "local_unavailable"})

SAID = (
    "No model is set up yet, so nothing can answer questions. Everything that runs by rule "
    "still works: converting and searching files, folders, spreadsheets, reminders (`vesper "
    "demo` shows them in three minutes). To get answers, either add a free Gemini key (about "
    "a minute: https://aistudio.google.com/apikey, then `vesper secrets set gemini_api_key`), "
    "or install the model that runs on this machine with no key (`vesper setup --local-model`)."
)


def _local_model_installed() -> bool:
    try:
        from vesper.core import installer, paths

        return installer.local_model_present(paths.home())
    except Exception:  # noqa: BLE001 - unknown is not "not set up": keep the real error
        return True


# Above NORMAL no hosted model is ever sent the words, so a key would not help: only the model
# on this machine may answer (found drawing the README's picture of `vesper demo`, 2026-12-13).
PRIVATE = (
    "This is private, so only the model that runs on this machine may answer it, and it is not "
    "set up. Install it with `vesper setup --local-model`: it answers here and sends nothing. "
    "Everything that runs by rule still works."
)


def said(cascade: Any, *, sensitivity: Any = None) -> str | None:
    """The sentence, when no model was there to try; None for any other outcome."""
    if cascade is None or cascade.completion is not None or cascade.blocked is not None:
        return None
    kinds = [attempt.error_kind for attempt in cascade.attempts]
    if not kinds or any(kind not in NOT_SET_UP for kind in kinds):
        return None
    if _local_model_installed():
        return None
    private = str(getattr(sensitivity, "value", sensitivity) or "NORMAL").upper() != "NORMAL"
    return PRIVATE if private else SAID
