"""Telugu spoken words read by rules into the English vesper's readers take (W12,
documents/voice-languages.md). No model, no translation.

Why rules: measured on synthetic Telugu (section 2 of the record), Whisper's own translate task
**invents content** ("రేపు ఉదయం తొమ్మిది గంటలకు నాకు గుర్తు చేయి", remind me tomorrow morning at nine,
came back as "Let it cook for about 5 minutes on low flame"), so nothing a translation wrote may
reach dispatch. ``read(native)`` is a ``Reading`` or None:

- ``yes`` / ``no``: exact words only for a yes; a no also takes one letter's difference, because a
  mis-hearing may only ever fail towards no (a heard "వద్దీ" is వద్దు; "బాబు" for ఆపు matches nothing);
- ``control``: wait, continue, cancel, sleep, status, thanks, the briefing;
- ``choice``: a number said to pick from a list;
- ``correction``: a new time ("రేపు కాదు ఎల్లుండి", "రేపు తొమ్మిది గంటలకు మార్చు"), or "the other one";
- ``request``: the common forms, verb last as Telugu says them, words glossed and loanwords
  written back in English ("ఎక్సెల్ తెరువు" is "open excel", "రిమైండర్" is "reminder"), so code-switched
  speech reads the same. A word the rules do not know is written out in Latin letters and the
  reading is marked unsure.

None means the rules cannot read it: its Telugu words then go to the local model and nothing is
dispatched (``core/languages.unread_script``). A request is always read back in English before
anything runs, and every gate rule still applies to the English words.
"""

import re
import unicodedata
from dataclasses import dataclass

_INVISIBLE = re.compile("[‌‍​﻿]")
SAME_VERB = {"చెయ్యి": "చేయి", "చేయు": "చేయి", "చేయండి": "చేయి", "చెయ్యండి": "చేయి", "చెయ్": "చేయి"}

YES = frozenset({"అవును", "ఔను", "సరే", "సరి", "కానివ్వు", "ఓకే", "చేయి", "తప్పకుండా"})
NO = frozenset({"వద్దు", "వద్దండి", "కాదు", "కాదండి", "లేదు", "లేదండి", "చేయకు", "చేయొద్దు",
                "చెయ్యొద్దు", "చెయ్యకు"})  # fmt: skip
POLITE = frozenset({"అండి", "ప్లీజ్", "దయచేసి", "ఇక", "మరి"})
CONTROLS = {
    "ఆపు": "cancel", "ఆపేయి": "cancel", "ఆపండి": "cancel", "రద్దు చేయి": "cancel", "రద్దు": "cancel",
    "ఆగు": "wait", "ఆగండి": "wait", "కాసేపు ఆగు": "wait", "ఒక్క నిమిషం ఆగు": "wait",
    "కొనసాగించు": "continue", "కొనసాగు": "continue", "కొనసాగించండి": "continue",
    "నిద్రపో": "go to sleep", "పడుకో": "go to sleep",
    "ఏం చేస్తున్నావు": "what are you doing", "ఏమి చేస్తున్నావు": "what are you doing",
    "స్థితి": "status", "స్టేటస్": "status",
    "థాంక్స్": "thanks", "ధన్యవాదాలు": "thanks",
    "బ్రీఫింగ్ ఇవ్వు": "brief me", "బ్రీఫింగ్": "brief me",
}  # fmt: skip
CHOICES = {"ఒకటి": "one", "మొదటిది": "first", "రెండు": "two", "రెండోది": "second", "రెండవది": "second",
           "మూడు": "three", "మూడోది": "third", "మూడవది": "third"}  # fmt: skip

DAYS = {"ఈరోజు": "today", "ఇవాళ": "today", "ఇవ్వాళ": "today", "నేడు": "today", "రేపు": "tomorrow",
        "ఎల్లుండి": "the day after tomorrow", "సోమవారం": "on monday",
        "మంగళవారం": "on tuesday", "బుధవారం": "on wednesday", "గురువారం": "on thursday",
        "శుక్రవారం": "on friday", "శనివారం": "on saturday", "ఆదివారం": "on sunday"}  # fmt: skip
PARTS = {"ఉదయం": "am", "పొద్దున్న": "am", "పొద్దున": "am", "మధ్యాహ్నం": "pm", "సాయంత్రం": "pm",
         "రాత్రి": "pm"}  # fmt: skip
_HOUR_WORDS = {"ఒకటి": 1, "ఒంటి": 1, "రెండు": 2, "మూడు": 3, "నాలుగు": 4, "ఐదు": 5, "అయిదు": 5, "ఆరు": 6,
               "ఏడు": 7, "ఎనిమిది": 8, "తొమ్మిది": 9, "పది": 10, "పదకొండు": 11, "పన్నెండు": 12}  # fmt: skip
_HOUR_STEMS = {"ఒంటి": 1, "రెండిం": 2, "మూడిం": 3, "నాలుగిం": 4, "ఐదిం": 5, "అయిదిం": 5, "ఆరిం": 6,
               "ఏడిం": 7, "ఎనిమిదిం": 8, "తొమ్మిదిం": 9, "పదిం": 10, "పదకొండిం": 11, "పన్నెండిం": 12}  # fmt: skip
_HOUR_MARK = frozenset({"గంటలకు", "గంటకు", "గంటలు", "గంట", "కి", "కు"})

# Words glossed in a request's object. Loanwords first: code-switching is how these are said.
GLOSS = {
    "రిమైండర్": "reminder", "రిమైండర్లు": "reminders", "రిమైండర్స్": "reminders", "మెయిల్": "mail", "మేల్": "mail",
    "ఈమెయిల్": "email", "మెయిల్స్": "mails", "ఎక్సెల్": "excel", "వర్డ్": "word", "క్రోమ్": "chrome",
    "పవర్పాయింట్": "powerpoint", "నోట్ప్యాడ్": "notepad", "గిట్హబ్": "github", "కాలిక్యులేటర్": "calculator",
    "మీటింగ్": "meeting", "క్యాలెండర్": "calendar", "టాస్క్": "task", "టాస్క్లు": "tasks", "ఫైల్": "file",
    "ఫోల్డర్": "folder", "పేపర్": "paper", "పేపర్లు": "papers", "బ్యాంక్": "bank", "కాల్": "call",
    "బ్యాటరీ": "battery", "వాల్యూమ్": "volume", "వాల్యూం": "volume", "బ్లూటూత్": "bluetooth", "వైఫై": "wi-fi",
    "బ్రౌజర్": "browser", "టాబ్": "tab", "టాప్": "tab",
    "ట్యాబ్": "tab", "డ్రాఫ్ట్": "draft", "డ్రాఫ్ట్లు": "drafts", "ప్రాజెక్ట్": "project",
    "యూట్యూబ్": "youtube", "గూగుల్": "google", "అర్క్సివ్": "arxiv", "స్పీడ్": "speed", "మోడల్": "model",
    "నా": "my", "నాకు": "", "ఈ": "this", "ఆ": "that", "రేపటి": "tomorrow's", "ఈరోజు": "today's",
    "సమావేశం": "meeting", "సమావేశాలు": "meetings", "పని": "task", "పనులు": "tasks", "ఉత్తరం": "letter",
    "గురించి": "about", "కోసం": "for", "మరియు": "and", "వాతావరణం": "weather", "కొత్త": "new",
    "అమ్మ": "mom", "నాన్న": "dad",
}  # fmt: skip
_SUFFIXES = ("కి", "కు", "ని", "ను", "లో", "తో", "గా", "మీద", "పై")
# Verb last, as Telugu says a request: the longest tail wins.
VERBS = {
    "తెరువు": "open", "తెరవండి": "open", "ఓపెన్ చేయి": "open", "ఓపెన్": "open",
    "చూపించు": "show", "చూపు": "show", "చూపించండి": "show", "షో చేయి": "show",
    "చదువు": "read", "చదివి వినిపించు": "read", "వినిపించు": "read",
    "వెతుకు": "search for", "వెతకండి": "search for", "సెర్చ్ చేయి": "search for",
    "రద్దు చేయి": "cancel", "క్యాన్సిల్ చేయి": "cancel",
    "తొలగించు": "delete", "డిలీట్ చేయి": "delete",
    "పంపు": "send", "పంపించు": "send", "సెండ్ చేయి": "send",
    "ఆన్ చేయి": "turn on", "ఆఫ్ చేయి": "turn off", "పెంచు": "turn up", "తగ్గించు": "turn down",
}  # fmt: skip
_REMIND = ("గుర్తు చేయి", "గుర్తు చేయండి", "రిమైండర్ పెట్టు", "రిమైండ్ చేయి")
_QUESTION_TAILS = {"ఏమిటి": "what are", "ఏవి": "what are"}
_FIXED = {"సమయం ఎంత": "what time is it", "టైమ్ ఎంత": "what time is it",
          "బ్యాటరీ ఎంత": "what is my battery percentage",
          "నా బ్యాటరీ ఎంత": "what is my battery percentage"}  # fmt: skip
_OTHER = frozenset({"మరొకటి", "ఇంకొకటి", "ఇంకోటి", "వేరేది", "ఇంకో", "మరో", "వేరే"})
_CHANGE = frozenset({"మార్చు", "మార్చండి", "పెట్టు", "చేయి"})


@dataclass(frozen=True, slots=True)
class Reading:
    kind: str  # yes | no | control | choice | correction | request
    english: str  # what the English readers are given
    sure: bool = True  # every word was known; False: a word was written out in Latin letters


def clean(native: str) -> list[str]:
    text = _INVISIBLE.sub("", unicodedata.normalize("NFC", native))
    # By category, not \w: Python's \w does not take a Telugu vowel sign (Mn, Mc).
    text = "".join(" " if unicodedata.category(c)[0] in "PSZ" else c for c in text)
    text = text.replace("ఈ రోజు", "ఈరోజు")
    return [SAME_VERB.get(token, token) for token in text.split()]


def _near(word: str, known: frozenset[str]) -> bool:
    """One letter's difference from a known word of three letters or more: for a no only."""
    if word in known:
        return True
    for other in known:
        if abs(len(word) - len(other)) > 1 or len(other) < 3:
            continue
        if _one_edit(word, other):
            return True
    return False


def _one_edit(a: str, b: str) -> bool:
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) <= 1
    short, long = (a, b) if len(a) < len(b) else (b, a)
    return any(long[:i] + long[i + 1 :] == short for i in range(len(long)))


def _hour(token: str) -> tuple[int, bool] | None:
    """A token that is an hour: (hour, half past). "తొమ్మిది", "తొమ్మిదింటికి", "పదిన్నరకు", "9"."""
    if token.isdigit():
        return (int(token), False) if 1 <= int(token) <= 12 else None
    base = token[:-2] if token.endswith(("కు", "కి")) else token
    half = base.endswith("న్నర")
    stem = base[: -len("న్నర")] if half else base
    if stem in _HOUR_WORDS:
        return _HOUR_WORDS[stem], half
    for word, value in _HOUR_STEMS.items():
        if stem.startswith(word) and stem[len(word) :] in ("టి", "గంట", ""):
            return value, half
    return None


@dataclass(slots=True)
class _Time:
    day: str = ""
    part: str = ""
    hour: int = 0
    half: bool = False

    def english(self) -> str:
        words = [self.day] if self.day else []
        if self.hour:
            minutes = ":30" if self.half else ""
            words.append(f"at {self.hour}{minutes}{self.part}")
        elif self.part:
            words.append({"am": "morning", "pm": "evening"}[self.part])
        return " ".join(words)

    def __bool__(self) -> bool:
        return bool(self.day or self.hour)


def _take_time(tokens: list[str]) -> tuple[_Time, list[str]]:
    """The day, part of the day and hour the tokens state, and the tokens left over."""
    found = _Time()
    rest: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in DAYS and not found.day:
            found.day = DAYS[token]
        elif token in PARTS and not found.part:
            found.part = PARTS[token]
        elif not found.hour and (hour := _hour(token)) is not None and (
            index + 1 < len(tokens) and tokens[index + 1] in _HOUR_MARK
            or token.endswith(("న్నర", "కి", "కు")) or token.isdigit()
            or found.day or found.part
        ):  # fmt: skip
            found.hour, found.half = hour
            if index + 1 < len(tokens) and tokens[index + 1] in _HOUR_MARK:
                index += 1
        else:
            rest.append(token)
        index += 1
    return found, rest


_LATIN = {
    "అ": "a", "ఆ": "aa", "ఇ": "i", "ఈ": "ee", "ఉ": "u", "ఊ": "oo", "ఋ": "ru", "ఎ": "e", "ఏ": "e",
    "ఐ": "ai", "ఒ": "o", "ఓ": "o", "ఔ": "au", "క": "k", "ఖ": "kh", "గ": "g", "ఘ": "gh", "చ": "ch",
    "ఛ": "chh", "జ": "j", "ఝ": "jh", "ట": "t", "ఠ": "th", "డ": "d", "ఢ": "dh", "ణ": "n", "త": "t",
    "థ": "th", "ద": "d", "ధ": "dh", "న": "n", "ప": "p", "ఫ": "ph", "బ": "b", "భ": "bh", "మ": "m",
    "య": "y", "ర": "r", "ల": "l", "వ": "v", "శ": "sh", "ష": "sh", "స": "s", "హ": "h", "ళ": "l",
    "ఱ": "r", "ం": "m", "ః": "h", "ఁ": "n",
}  # fmt: skip
_MATRAS = {"ా": "aa", "ి": "i", "ీ": "ee", "ు": "u", "ూ": "oo", "ృ": "ru", "ె": "e", "ే": "e",
           "ై": "ai", "ొ": "o", "ో": "o", "ౌ": "au", "్": ""}  # fmt: skip
_CONSONANTS = frozenset("కఖగఘచఛజఝటఠడఢణతథదధనపఫబభమయరలవశషసహళఱ")


def romanise(word: str) -> str:
    """A Telugu word in plain Latin letters, as it sounds: a name or a word the rules do not know,
    so the read-back can be understood and ``parameters`` sees ordinary words."""
    out: list[str] = []
    for position, letter in enumerate(word):
        following = word[position + 1] if position + 1 < len(word) else ""
        if letter in _MATRAS:
            out.append(_MATRAS[letter])
        elif letter in _LATIN:
            out.append(_LATIN[letter])
            if letter in _CONSONANTS and following not in _MATRAS:
                out.append("a")
        else:
            out.append(letter)
    return "".join(out)


def _gloss(tokens: list[str]) -> tuple[str, bool]:
    """The tokens in English where known, in Latin letters where not: (words, all known)."""
    words: list[str] = []
    sure = True
    for token in tokens:
        if token in POLITE:
            continue
        if token in GLOSS:
            words.append(GLOSS[token])
            continue
        for suffix in _SUFFIXES:
            if token.endswith(suffix) and token[: -len(suffix)] in GLOSS:
                words.append(GLOSS[token[: -len(suffix)]])
                break
        else:
            if token.isascii():
                words.append(token)  # already English: code-switched as Latin letters
            else:
                words.append(romanise(token))
                sure = False
    return " ".join(w for w in words if w), sure


def _tail(
    tokens: list[str], table: dict[str, str] | tuple[str, ...]
) -> tuple[str, list[str]] | None:
    """The longest phrase of ``table`` the tokens end with, and what comes before it."""
    joined = " ".join(tokens)
    for phrase in sorted(table, key=len, reverse=True):
        if joined == phrase:
            return phrase, []
        if joined.endswith(" " + phrase):
            return phrase, joined[: -len(phrase) - 1].split()
    return None


_WAKE_WORDS = (("హే", "వెస్పర్"), ("హాయ్", "వెస్పర్"), ("వెస్పర్",), ("హే", "విస్పర్"), ("విస్పర్",))


def after_wake_word(native: str) -> tuple[bool, str]:
    """(whether the words open with the wake word as Telugu writes it, what follows). It says
    only what was written: a phrase while asleep was already checked in English first."""
    tokens = clean(native)
    for wake in _WAKE_WORDS:
        if tuple(tokens[: len(wake)]) == wake:
            return True, " ".join(tokens[len(wake) :])
    return False, native


def read(native: str) -> Reading | None:
    tokens = clean(native)
    if not tokens:
        return None
    meaningful = [t for t in tokens if t not in POLITE]
    joined = " ".join(meaningful)
    if not meaningful:
        return None
    if joined in CONTROLS:
        return Reading("control", CONTROLS[joined])
    # "A కాదు B": what follows the no is the new value, what comes before it the old one. Only an
    # exact no: one letter off, రద్దు (cancel) would read as వద్దు.
    no_at = next((i for i, t in enumerate(meaningful) if t in NO), None)
    if no_at is not None:
        after, _ = _take_time(meaningful[no_at + 1 :])
        if after:
            return Reading("correction", f"no, {after.english()}")
    time_said, rest = _take_time(meaningful)
    if time_said and all(t in _CHANGE for t in rest):
        return Reading("correction", f"make that {time_said.english()}")
    if any(t in _OTHER for t in meaningful) and (no_at is not None or len(meaningful) <= 3):
        noun, _ = _gloss([t for t in meaningful if t not in _OTHER and t not in NO])
        return Reading("correction", f"no, the other {noun.replace('my ', '').strip() or 'one'}")
    if all(_near(t, NO) for t in meaningful) or (no_at is not None and len(meaningful) <= 3):
        return Reading("no", "no")  # a no anywhere in a short answer wins, as in English
    if all(t in YES for t in meaningful) and len(meaningful) <= 3:
        return Reading("yes", "yes")
    if len(meaningful) == 1 and meaningful[0] in CHOICES:
        return Reading("choice", CHOICES[meaningful[0]])
    if joined in _FIXED:
        return Reading("request", _FIXED[joined])
    return _request(meaningful, time_said, rest)


def _request(tokens: list[str], when: _Time, rest: list[str]) -> Reading | None:
    remind = _tail(rest, _REMIND)
    if remind is not None:
        about, sure = _gloss(remind[1])
        spoken = when.english()
        head = f"remind me {spoken}".strip()
        return Reading("request", f"{head} to {about}" if about else head, sure)
    found = _tail(rest, VERBS)
    if found is not None:
        verb = VERBS[found[0]]
        thing, sure = _gloss(found[1])
        if not thing:
            return None
        spoken = when.english()
        if verb in ("turn up", "turn down"):
            return Reading("request", f"{verb} the {thing}", sure)
        words = f"{verb} {thing}"
        return Reading("request", f"{words} {spoken}".strip(), sure)
    asked = _tail(tokens, _QUESTION_TAILS)
    if asked is not None and asked[1]:
        thing, sure = _gloss(asked[1])
        if thing and sure:  # an open question in unknown words is the local model's
            return Reading("request", f"{_QUESTION_TAILS[asked[0]]} {thing}")
    return None
