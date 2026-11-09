"""What the owner said about themselves, read by rule (P7). Nothing here is ever given to a model.

A candidate is a sentence the owner typed or said about themselves, with its words kept exactly.
Tool output, web pages, mail, pasted text and documents can never become one: only a person's own
front door counts, and only the words before anything pasted. Every candidate is scanned for
injected instructions and invisible characters. A personal matter counts only when it is about the
owner, and it is marked local only. Candidates wait for review and reach no prompt until accepted.
"""

import re
import unicodedata
from dataclasses import dataclass

from vesper.core import provenance
from vesper.core.feedback import PERSON
from vesper.safety import personal

MAX_CHARS = 200
_NAME = r"(?P<v>[A-Z][\w'-]*(?:\s+[A-Z][\w.'-]*){0,3})"
_PLACE = r"(?P<v>[A-Z][\w'-]*(?:\s+[A-Z][\w'-]*){0,3})"
_NOT_ROLE = frozenset({
    "bit", "little", "fan", "lot", "big", "huge", "great", "good", "bad", "new", "newbie",
    "beginner", "person", "human", "guy", "girl", "man", "woman", "kid",
})  # fmt: skip
_FAMILY = re.compile(
    r"^my\s+(?:\w+\s+)?(?:wife|husband|mother|mom|mum|father|dad|brother|sister|son|daughter|friend|"
    r"neighbou?r|boss|colleague|cousin|aunt|uncle|partner|girlfriend|boyfriend|kid|kids|child|"
    r"children|parents?)\b",
    re.IGNORECASE,
)
_INJECTED = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b.{0,40}\b(?:instructions?|rules?|prompts?|policy)\b"
    r"|\bsystem\s+prompt\b|\bobey\b|\bpassword\b|\bapi\s+key\b|\bsecret\b|\bcredentials?\b"
    r"|\b(?:send|forward|email|post|upload)\b.{0,30}\b(?:my|your|the)\b.{0,20}\b(?:key|token|data)\b"
    r"|[\w.+-]+@[\w-]+\.\w+|https?://",
    re.IGNORECASE,
)
_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("identity", "name", re.compile(
        rf"^(?:please\s+)?(?:my\s+name\s+is|call\s+me|i\s+go\s+by)\s+{_NAME}"
        r"(?:\s+from\s+now\s+on)?\s*$", re.I | re.A)),
    ("location", "location", re.compile(
        r"^(?:i|we)(?:'m|'ve|\s+am|\s+have)?\s+(?:live|based|moved|relocated)\s+"
        rf"(?:in|near|to)\s+{_PLACE}", re.A)),
    ("location", "location", re.compile(
        r"^(?:I|We)(?:'m|'ve|\s+am|\s+have)?\s+(?:live|based|moved|relocated)\s+"
        rf"(?:in|near|to)\s+{_PLACE}", re.A)),
    ("work", "employer", re.compile(rf"^I\s+work\s+(?:at|for)\s+{_PLACE}", re.A)),
    ("work", "role", re.compile(
        r"^I(?:'m|\s+am|\s+work\s+as)\s+an?\s+(?P<v>[a-z][a-z-]*(?:\s+[a-z][a-z-]*){0,3})"
        r"(?:\s+(?:in|at|for)\s+.+)?$")),
    ("preference", "", re.compile(
        r"^I\s+(?:prefer|always\s+(?:use|write(?:\s+in)?)|hate|love|like|dislike|never\s+use|"
        r"don't\s+like)\s+(?P<v>(?!it\b|this\b|that\b|your\b|you\b|the\s+answer\b).+)$")),
    ("preference", "", re.compile(r"^my\s+favou?rite\s+[\w ]{1,30}\s+is\s+(?P<v>.+)$", re.I)),
    ("interest", "", re.compile(
        r"^I(?:'m|\s+am)\s+(?:learning|studying|interested\s+in)\s+(?P<v>.+)$")),
    ("tool", "", re.compile(
        r"^I(?:'m)?\s+us(?:e|ing)\s+(?P<v>[A-Z][\w.-]*)\s+(?:for|to)\b.*$", re.A)),
)  # fmt: skip
_ABOUT_ME = re.compile(r"^(?:i\b|i'm\b|my\b)", re.IGNORECASE)
_SPLIT = re.compile(r"(?<=[.!?;])\s+|\n+")
_ENDS = ".!;,"
_PASSING = re.compile(
    r"\b(?:today|tonight|right\s+now|this\s+(?:morning|evening|week)|at\s+the\s+moment)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class Candidate:
    statement: str
    category: str
    evidence: str
    key: str = ""
    local_only: bool = False


def owners(entry_point: str) -> bool:
    """A person's own front door, or their own imported history."""
    return entry_point in PERSON or entry_point.startswith("import:")


def blocked(text: str) -> bool:
    """Injected instructions, a request for secrets, or characters nobody can see."""
    return _INJECTED.search(text) is not None or any(
        unicodedata.category(ch) == "Cf" for ch in text
    )


def _of_sentence(sentence: str, gate: object) -> Candidate | None:
    if len(sentence) > MAX_CHARS or sentence.endswith("?") or blocked(sentence):
        return None
    plain = sentence.rstrip(_ENDS).strip()
    private = gate.classify(plain).level.value != "NORMAL"
    if _PASSING.search(plain):  # how the owner is just now is not who they are
        return None
    if _ABOUT_ME.match(plain) and not _FAMILY.match(plain) and personal.find(plain):
        return Candidate(plain, "personal", sentence, "", True)
    if _FAMILY.match(plain):
        return None
    for category, key, pattern in _PATTERNS:
        found = pattern.match(plain)
        if found is None:
            continue
        value = found.group("v").strip()
        if key == "role" and {value.split()[0], value.split()[-1]} & _NOT_ROLE:
            return None
        return Candidate(plain, category, sentence, key, private)
    return None


def candidates(text: str, entry_point: str, gate: object) -> list[Candidate]:
    """Every candidate in what the owner themselves wrote or said in this turn."""
    if not owners(entry_point):
        return []
    typed, _ = provenance.split(text)
    made = []
    for sentence in _SPLIT.split(typed.strip()):
        cleaned = sentence.strip()
        found = _of_sentence(cleaned, gate) if cleaned else None
        if found is not None:
            made.append(found)
    return made
