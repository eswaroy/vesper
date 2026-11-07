"""The owner's spoken languages (W12, documents/voice-languages.md).

English always; **Telugu when the owner switches it on** (``vesper voice language on te``, kept in
``data/voice/settings.json``, the owner's answer of 2026-11-06). Nothing here widens what a voice
may do: the wake word stays English, the owner check and every gate rule are the same in each
language, and what cannot be read by rule is never dispatched.

**A script the safety rules cannot read.** The egress gate's personal-matter rules and the
resolver's embedder read English. Words in an Indian script are therefore never treated as
ordinary: ``unread_script`` makes them HIGH (``safety/sensitivity.classify``: they stay on this
machine), no capability is dispatched from them by meaning (``core/resolver``), and **no model
answers them**: asked eight plain questions in Telugu, the local model wrote fluent Telugu that was
wrong six times, once about a fever (documents/voice-languages.md section 5), so a fixed sentence
says it cannot read them yet (``unread_reply``). The Telugu rules (``core/telugu.py``) read what
they can into English first; only those English words reach dispatch.
"""

from vesper.safety.sensitivity import holds_unread_script, unread_script

__all__ = ["holds_unread_script", "unread_script"]

TELUGU = "te"
KNOWN = {TELUGU: "Telugu"}
SETTING = "languages"


def selected() -> tuple[str, ...]:
    """The languages switched on beyond English, as the settings hold them; unknown ones and an
    unreadable setting count as none (fail closed: English only)."""
    from vesper.core.voice import load_settings

    held = load_settings().get(SETTING)
    if not isinstance(held, list):
        return ()
    return tuple(code for code in KNOWN if code in held)


def set_selected(code: str, on: bool) -> tuple[str, ...]:
    from vesper.core.voice import load_settings, save_settings

    if code not in KNOWN:
        raise ValueError(f"{code!r} is not a language vesper knows ({', '.join(KNOWN)})")
    settings = load_settings()
    now = set(selected())
    now = now | {code} if on else now - {code}
    settings[SETTING] = sorted(now)
    save_settings(settings)
    return tuple(sorted(now))


def is_telugu(character: str) -> bool:
    return 0x0C00 <= ord(character) <= 0x0C7F


def has_telugu(text: str) -> bool:
    return any(is_telugu(c) for c in text)


# Fixed lines said in Telugu after a Telugu request; everything else is the English words the
# request ran as, so the owner hears what will actually run.
_PHRASES = {
    TELUGU: {
        "on_it": "సరే.",
        "on_it_more": "సరే, మిగతా వాటితో పాటు.",
        "read_back": "విన్నది: {words}. సరేనా?",
        "unread": "తెలుగులో ఇది నాకు ఇంకా చదవడం రాదు.",
    }
}


def phrase(key: str, language: str, english: str, **fill: str) -> str:
    line = _PHRASES.get(language, {}).get(key, english)
    return line.format(**fill) if fill else line


def unread_reply() -> str:
    """What is said for words no rule could read: in Telugu when it is on, and in English always,
    so the sentence is understood whatever was said. Nothing was run, and nothing left."""
    english = "I can't read that yet: please say it in English. Nothing was run or sent."
    if TELUGU in selected():
        return f"{_PHRASES[TELUGU]['unread']} {english}"
    return english
