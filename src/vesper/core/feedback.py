"""Rating what vesper just did: one key on the page, a few words by voice, ``:good``/``:bad`` and
``vesper rate`` (2026-10-18, feature 11 of the engineer features; documents/engineer-features.md
section 11).

Training vesper's own small models (the plan's Phase 9) is blocked by missing data
(``documents/fine-tuning-blockers.md``): 25 ratings in 279 live answers when last counted. What is
built is the capture, so labels accrue from now on:

- **by voice**, a whole utterance only (``spoken_rating``): "good answer", "great answer", "that
  was a good answer", "thumbs up" (good); "bad answer", "wrong answer", "that was wrong", "that's
  not right", "thumbs down", "not helpful" (bad). Anything longer stays a request ("that was
  wrong, the meeting is at five" is a correction, not a rating), and a bare "great", "right" or
  "thanks" stays an acknowledgement (``conversation.acknowledgement``): nothing is rated by a word
  that also means "okay";
- **the target** of a rating said without a trace id is the conversation's newest request, made
  within ``WITHIN_S`` (ten minutes) at the same front doors (``latest``): a rating of something
  long past would be a guess, and vesper does not guess;
- **the channel** is kept with the rating (``implicit_signals.rated_via``: key, button, command,
  voice, reaction, which is a thumb on a Telegram answer; and ``rated_at``), so a later training
  set can weigh a deliberate press against a spoken aside, and see how long after the answer it
  came.

A rating is ``explicit_feedback`` on the request's own row, as ``vesper rate`` always wrote it;
the other verdict replaces it. Nothing leaves the machine.
"""

import re
import time
from collections.abc import Sequence
from typing import Any

WITHIN_S = 600.0  # a rating said without a trace id is for what was just done
VIA = ("key", "button", "command", "voice", "reaction")
# Every front door a person types or speaks at: the lists tests/test_ui_entry_points.py ties.
PERSON = ("cli", "shell", "voice", "hotkey", "ui", "ui_voice", "ui_remote", "ui_remote_voice",
          "signal", "telegram", "telegram_voice", "vscode")  # fmt: skip

_SAID = r"(?:(?:that was|that's|that is|it was|it's|this was|this is) )?(?:a )?(?:really |very )?"
_THAT = r"(?:that was|that's|that is|it was|it's|this was|this is)"
# "that's right", "correct", "perfect" alone mean yes as often as good: they stay out (the
# acknowledgements are conversation._ACK's), so a yes to something else is never a rating.
_GOOD = re.compile(
    rf"^{_SAID}(?:good|great|perfect|helpful|excellent|nice|useful) "
    r"(?:answer|one|job|response|reply)$"
    r"|^(?:the |that |this )?answer (?:was|is) (?:good|great|right|correct|helpful|perfect)$"
    rf"|^{_THAT} (?:really |very )?helpful$"
    r"|^thumbs? up$|^rate (?:that|it|this) (?:good|thumbs up)$"
)
_BAD = re.compile(
    rf"^(?:no )?{_SAID}(?:bad|wrong|poor|unhelpful|terrible|useless|incorrect) "
    r"(?:answer|one|response|reply)$"
    r"|^(?:no )?(?:the |that |this )?answer (?:was|is) (?:bad|wrong|incorrect|not right|"
    r"not helpful|useless|unhelpful)$"
    rf"|^(?:no )?{_THAT} (?:wrong|not right|incorrect|not helpful|unhelpful|useless)$"
    r"|^thumbs? down$|^not (?:helpful|a good answer|right)$"
    r"|^rate (?:that|it|this) (?:bad|thumbs down)$"
)
_TRIM = re.compile(r"[^a-z' ]+")
_WAKE = re.compile(r"^(?:hey |okay |ok )?vesper ")


def spoken_rating(text: str) -> int | None:
    """1 (good), -1 (bad), or None: the words are a request, an acknowledgement, or anything else.
    The whole utterance must be the rating; "vesper," before it is allowed."""
    said = " ".join(_TRIM.sub(" ", text.lower().replace("’", "'")).split())
    said = _WAKE.sub("", said)
    if _GOOD.match(said):
        return 1
    if _BAD.match(said):
        return -1
    return None


def rate(writer: Any, trace_id: str, verdict: int, via: str, *, now: float | None = None) -> bool:
    """Rate one request: ``explicit_feedback`` on its own row, the channel beside it."""
    if verdict not in (1, -1) or isinstance(verdict, bool):
        raise ValueError(f"a rating is 1 (good) or -1 (bad), got {verdict!r}")
    if via not in VIA:
        raise ValueError(f"a rating comes by {', '.join(VIA)}, got {via!r}")
    when = round(time.time() if now is None else now)
    return writer.record_feedback(
        trace_id, explicit_feedback=verdict, implicit_signals={"rated_via": via, "rated_at": when}
    )


def latest(
    store: Any, entry_points: Sequence[str], *, now: float | None = None, within_s: float = WITHIN_S
) -> dict[str, Any] | None:
    """The newest request made at these front doors within ``within_s``: what a rating said
    without a trace id is about. None when there is none that recent."""
    now = time.time() if now is None else now
    found = [row for row in (store.latest_request(entry) for entry in entry_points) if row]
    newest = max(found, key=lambda row: row["ts"], default=None)
    if newest is None or now - float(newest["ts"]) > within_s:
        return None
    return newest


def rate_latest(
    verdict: int,
    *,
    writers: Sequence[Any],
    store: Any,
    entry_points: Sequence[str],
    via: str,
    now: float | None = None,
) -> str:
    """A rating said in a conversation: the newest request of ``entry_points`` within ten minutes,
    read on a connection of this thread's own (``store.another()``), after every writer of the
    conversation has written what it holds. What vesper says back."""
    if not writers:
        return "I can't keep a rating yet: vesper's session has not opened."
    for writer in writers:
        writer.flush()  # the answer just given is in the store before it is looked for
    with store.another() as mine:
        target = latest(mine, entry_points, now=now)
    if target is None:
        return "There's nothing from the last ten minutes to rate."
    rate(writers[0], target["id"], verdict, via, now=now)
    return f"Noted: {'good' if verdict > 0 else 'bad'}."
