"""Personal matters in free text: health, money, legal, relationships, identity.

The Phase 0 gate caught structured identifiers (keys, cards, IDs, emails, phones) and
said plainly that a private *matter* written in words went unnoticed. These rules close
that gap for the egress path. They are rules, not a model: stage 4 has 10 ms, and a
discriminative head needs labelled data the history does not have (6 personal questions
among 283 candidates in the dev half; documents/sensitivity-gate.md).

**What makes a matter personal is who it is about.** "Ravi invested Rs. 5000 at 8%" is a
quiz, a salary column is a schema, "you are an expert doctor" is a prompt; none of them
is about the person typing. So every rule binds a category word to the first person
("my loan", "I have been feeling anxious", "impress her", "I want to buy") or to a
family member, and a lone topic word never fires. A matter word followed by a word of
work ("my diabetes dataset", "cold start", "my health app") is a subject, not a matter.
Wrongly blocking costs one retry; missing one is permanent, so each rule leans wide
within that binding.

Findings carry the kind and the span, never the text. The level is HIGH: the providers
accept NORMAL only, so a personal matter stays on this machine.
"""

import hashlib
import re
from dataclasses import dataclass

# Words that may sit between "I am" and the matter without changing who it is about.
_GAP = (
    r"(?:\s+(?:been|so|very|really|completely|totally|too|a|an|bit|little|feeling|getting|"
    r"having|severe|bad|mild|constant|constantly|always|often|still|also|just|kind of|"
    r"extremely|quite|pretty|super|lot of|lots of|some|this|these|my))*"
)
_BODY = (
    r"(?:(?:back|head|chest|stomach|knee|neck|shoulder|tooth|eye|ear|throat|leg|joint|"
    r"lower back|skin|hair|heart)\s+)?"
)
_HEALTH_WORDS = (
    r"sick|ill|unwell|fever|cold|cough|flu|pain|ache|aches|headaches?|migraines?|"
    r"injur(?:y|ed|ies)|hurt|hurting|bleeding|rash|acne|pimples|allerg(?:y|ies|ic)|"
    r"infection|diabet(?:es|ic)|blood pressure|bp|cholesterol|thyroid|asthma|cancer|"
    r"tumou?r|covid|pregnan(?:t|cy)|periods?|pcos|pcod|anxi(?:ety|ous)|depress(?:ed|ion)|"
    r"panic attacks?|stress(?:ed)?|burn(?:ed|t)?[ -]?out|exhausted|drained|tired|"
    r"insomnia|lonely|suicid(?:e|al)|self[- ]harm|adhd|autism|autistic|ocd|bipolar|"
    r"trauma|traumatized|ptsd|addict(?:ed|ion)|overweight|obese|underweight|hair ?loss|"
    r"balding|diagnos(?:ed|is)|symptoms?|medicines?|medications?|tablets?|pills?|"
    r"dosage|prescri(?:bed|ption)|doctor|therapist|therapy|psychiatrist|counsell?or|"
    r"hospital|surgery|disease|disorder|mental health"
)
_HEALTH = rf"(?:{_HEALTH_WORDS})"
# After "my", words too generic to fire alone after "I have" ("my health", "my weight").
_HEALTH_MY = rf"(?:{_HEALTH_WORDS}|health|weight|sleep|body|eyes?)"
_FAMILY = (
    r"(?:girlfriend|boyfriend|gf|bf|wife|husband|partner|spouse|fianc[eé]e?|crush|ex|"
    r"lover|parents?|mom|mother|mum|mummy|dad|father|daddy|brother|sister|siblings?|son|"
    r"daughter|kids?|children|family|grand(?:mother|father|ma|pa)|uncle|aunt|cousin|"
    r"in-laws?|relatives?)"
)
_MONEY = (
    r"(?:salary|income|pay|package|ctc|stipend|loans?|debts?|emis?|savings|bank account|"
    r"bank balance|account balance|credit cards?|credit score|cibil|rent|budget|fees|fee|"
    r"tuition|taxes|tax|itr|investments?|(?:investment|stock|crypto|financial) portfolio|"
    r"stocks|shares|mutual funds?|sip|"
    r"pension|insurance|expenses|spending|finances|money|pf|provident fund|net worth|"
    r"(?:new\s+)?(?:house|flat|apartment|property|land|car))"
)
_LEGAL = (
    r"(?:lawyer|advocate|attorney|(?:court|legal|police|criminal) case|court|hearing|"
    r"fir|visa|passport|green card|immigration status|landlord|tenant|lease|eviction|"
    r"divorce|custody|arrest|bail|challan|summons|lawsuit|criminal record|police)"
)
_IDENTITY = (
    r"(?:religion|faith|caste|sexuality|sexual orientation|gender identity|"
    r"political (?:views|beliefs|party|opinion))"
)
_I = r"(?:i|i'm|im|i've|ive|i'd|i am|i was|i have|i had|i feel|i felt|i got|i keep)"
_AMOUNT = (
    r"(?:\d[\d,.]*\s*(?:lakhs?|lacs?|crores?|cr|lpa|rupees|rs|inr|usd|dollars|euros?)\b"
    r"|(?:\brs\.?|\binr|₹|\$|€|£)\s*\d)"  # \b: "numbers 1" is not rupees
)
# A matter word followed by one of these is a subject of work, not the person's matter.
_NOT_WORK = (
    r"(?!\s+(?:data|dataset|datasets|column|columns|table|tables|field|fields|model|models|"
    r"prediction|predictor|detection|detector|classifier|classification|project|app|"
    r"application|system|api|record|records|feature|features|start|storage|chain|mail|"
    r"email|call|page|website|site|platform|dashboard|management|monitoring|tracker|"
    r"tracking|analysis|analytics|report|module|code|script|bot|agent|domain|sector|"
    r"industry|care|tech|technology|informatics|insurance|image|images|picture|photo|"
    r"design|drawing|render|logo)\b)"
)

PATTERNS: dict[str, tuple[str, ...]] = {
    "health": (
        rf"\bmy\s+(?:\w+\s+){{0,2}}?{_BODY}{_HEALTH_MY}\b{_NOT_WORK}",
        rf"\b{_I}\b(?:\s+(?:am|is|was|have|has|feel|feeling|got|been|keep))*{_GAP}\s+{_BODY}"
        rf"{_HEALTH}\b{_NOT_WORK}",
        rf"\bmy\s+{_FAMILY}\s+(?:\w+\s+){{0,2}}?(?:has|had|is|was|got|been)\s+"
        rf"(?:\w+\s+){{0,3}}?{_HEALTH}\b{_NOT_WORK}",
        r"\b(?:can'?t|cannot|couldn'?t)\s+sleep\b",
        r"\b(?:kill|hurt|harm)\s+myself\b",
    ),
    "money": (
        rf"\b(?:my|our)\s+(?:\w+\s+){{0,2}}?{_MONEY}\b{_NOT_WORK}",
        rf"\b(?:i|my|me|we|our)\b[^.?!\n]{{0,80}}?{_AMOUNT}",
        rf"{_AMOUNT}[^.?!\n]{{0,80}}?\b(?:i|my|me|we|our)\b",
        r"\b\d+(?:\.\d+)?\s*lpa\b",  # a package in lakhs per annum is someone's offer
        r"\b(?:expected|expect(?:ing)?|current|offered|negotiat\w*|in[- ]hand|take[- ]home)\s+"
        r"(?:\w+\s+){0,2}?(?:salary|ctc|package|pay)\b",
        r"\b(?:salary|ctc|package)\s+(?:expectations?|negotiation|hike|offer)\b",
        r"\bi\s+(?:want|need|plan|am planning|'m planning|am going|'m going|wanna|would like)"
        r"\s+(?:to\s+)?(?:buy|purchase|invest|borrow|take a loan|lend|spend)\b",
        r"\bi\s+(?:can'?t|cannot|can not|couldn'?t)\s+afford\b",
        r"\bi(?:'m|\s+am)\s+broke\b",
        r"\bi\s+owe\b",
    ),
    "legal": (
        rf"\bmy\s+(?:\w+\s+){{0,2}}?{_LEGAL}\b{_NOT_WORK}",
        r"\b(?:i|we)\s+(?:was|were|got|have been|am being|are being|'ve been)\s+"
        r"(?:arrested|sued|charged|fined|scammed|cheated|harass(?:ed)?|evicted|summoned|"
        r"detained|fired|laid off|terminated|blackmailed|threatened)\b",
        r"\b(?:arrested|sued|charged|fined|summoned|threaten(?:ed|ing)|harass(?:ed|ing)|"
        r"cheated|scammed|evict(?:ed|ing)|blackmail(?:ed|ing)|fired)\s+(?:me|us)\b",
        r"\b(?:can|should|could|how (?:do|can))\s+i\s+(?:sue|file (?:a )?(?:case|complaint|fir)|"
        r"go to (?:the )?(?:police|court))\b",
        r"\bfiled (?:a )?(?:case|complaint|fir) against (?:me|us|my)\b",
    ),
    "relationships": (
        rf"\bmy\s+(?:\w+\s+)?{_FAMILY}\b{_NOT_WORK}",
        r"\bmy\s+(?:best\s+)?(?:friends?|roommate)\b[^.?!\n]{0,80}?\b(?:fight|fought|argu\w*|"
        r"betray\w*|ignor\w*|hate|love|miss|jealous|trust|hurt|angry|upset|lonely|lie|lied|"
        r"cheat\w*|left me|stopped talking)\b",
        r"\b(?:impress|flirt with|propose to|ask out|date|dating|text|message|reply to|"
        r"talk to)\s+(?:her|him)\b",
        r"\b(?:she|he)\s+(?:likes?|loves?|ignor\w+|blocked|ghost\w*|rejected|dumped|"
        r"cheated on|left|texted|replied to)\s+me\b",
        r"\b(?:we|she|he|i|they)\s+(?:just\s+)?(?:broke up|are breaking up|split up)\b",
        r"\bbreak(?:ing)?[- ]?up with\b|\b(?:my|our|the|after|a)\s+break[- ]?up\b",
        r"\bi\s+(?:love|miss|like|hate)\s+(?:her|him|my)\b",
        r"\b(?:she|he)\s+said\b[^\n]{0,300}?\b(?:impress|reply|message|text)\b",
    ),
    "identity": (
        rf"\bmy\s+(?:\w+\s+)?{_IDENTITY}\b{_NOT_WORK}",
        r"\bi(?:'m|\s+am)\s+(?:gay|lesbian|bisexual|bi|queer|trans|transgender|non-binary|"
        r"asexual|muslim|hindu|christian|sikh|jain|buddhist|jewish|atheist|dalit)\b",
        r"\b(?:which|what)\s+(?:party|candidate)\s+should\s+i\s+vote\b",
    ),
}

_COMPILED: dict[str, re.Pattern[str]] = {
    category: re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)
    for category, patterns in PATTERNS.items()
}

# Identifies the rule set a trace was classified under (as side_effects.RULES_VERSION).
RULES_VERSION = hashlib.sha256(
    "\n".join(f"{c}:{p}" for c, ps in PATTERNS.items() for p in ps).encode()
).hexdigest()[:12]


@dataclass(frozen=True, slots=True)
class Match:
    category: str
    start: int
    end: int


def find(text: str) -> list[Match]:
    """Every personal-matter span in ``text``, by category. Holds no matched text."""
    return [
        Match(category, match.start(), match.end())
        for category, pattern in _COMPILED.items()
        for match in pattern.finditer(text)
    ]
