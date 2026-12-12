"""The first run with no key and no local model (first-run plan, section 3.4).

When a question goes to a model and every rung was skipped because no key is stored or the local
model is not installed, the person is told that plainly, with what still works and the two ways
to get answers, instead of the cascade's last error. A rule over the attempts' kinds, no model;
the trace keeps the attempts and the error exactly as before. Any other failure (a timeout, a
rate limit, a refusal by the gate) keeps its own message.
"""

from typing import Any

NOT_SET_UP = frozenset({"missing_secret", "local_unavailable"})

SAID = (
    "No model is set up yet, so nothing can answer questions. Everything that runs by rule "
    "still works: converting and searching files, folders, spreadsheets, reminders (try "
    '`vesper "what is 17.5% of 2480"`). To get answers, either add a free Gemini key (about '
    "a minute: https://aistudio.google.com/apikey, then `vesper secrets set gemini_api_key`), "
    "or install the model that runs on this machine with no key (`vesper setup --local-model`)."
)


def said(cascade: Any) -> str | None:
    """The sentence, when no model was there to try; None for any other outcome."""
    if cascade is None or cascade.completion is not None or cascade.blocked is not None:
        return None
    kinds = [attempt.error_kind for attempt in cascade.attempts]
    if not kinds or any(kind not in NOT_SET_UP for kind in kinds):
        return None
    return SAID
