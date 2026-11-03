"""The words of a Gmail request, read by rules (2026-10-09, ``gmail.*``).

Never a model (documents/google-integration-decision.md; the brief: "the words of a draft or a
send come from the request the same rule-only way Bluesky's post_in_request works"):

- **A search** becomes a Gmail query from the person's own words: ``from:``, ``to:`` (written
  addresses only), ``is:unread``, ``has:attachment``, a time ("today", "this week", "the last
  10 days"), and the rest of the words as they are.
- **A read** is the newest message such a query finds.
- **A draft or a send** has recipients that are written email addresses (never a name turned
  into one), a subject from "about ..." or "subject ...", and a body after "saying", a colon,
  or in quotes. "draft", "write" and "compose" keep a draft on this machine; "send" and "email"
  send. The two never cross: words that ask to draft never send.
"""

import re
from dataclasses import dataclass

from vesper.core.eventwords import EMAIL

_ASK = r"^\s*(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?(?:vesper[,\s]+)?"
_MAIL_NOUN = r"(?:e-?mails?|mails?|inbox|gmail|messages?)"
_MAIL = re.compile(r"\b" + _MAIL_NOUN + r"\b", re.IGNORECASE)

# ------------------------------------------------------------------ addresses as said aloud
# Speech-to-text writes an address the way it is said (found live 2026-10-10): "name at the rate
# gmail.com" (how "@" is said in India), "name at gmail dot com", even "name at thereatgmail.com".
# Rewritten to the written address before a mail rule reads it. Nothing is guessed beyond that:
# the gate shows the address before anything is kept or sent, so a mis-heard name shows there.
_SPOKEN_AT = r"\s+at\s+(?:the\s*rate\s+(?:of\s+)?)?"
_WEBMAIL = (
    r"(?:gmail|googlemail|yahoo|ymail|outlook|hotmail|icloud|protonmail|proton|rediffmail|aol"
    r"|zoho|gmx)"
)
_TLD = r"(?:co\s*(?:\.|\s+dot\s+)\s*(?:in|uk)|com|in|net|org|edu|io|me)"
_DOT = r"\s*(?:\.|\s+dot\s+)\s*"
_SPOKEN_WEBMAIL = re.compile(  # "... at gmail dot com", "... at the rate gmail.com"
    r"(?P<local>[A-Za-z0-9._%+-]+)" + _SPOKEN_AT + r"(?:the\s*rate|therate|thereat)?"
    r"(?P<host>" + _WEBMAIL + r")" + _DOT + r"(?P<tld>" + _TLD + r")\b",
    re.IGNORECASE,
)
_SPOKEN_DOMAIN = re.compile(  # "... at company dot com"
    r"(?P<local>[A-Za-z0-9._%+-]+)" + _SPOKEN_AT + r"(?P<host>[A-Za-z0-9-]+)\s+dot\s+"
    r"(?P<tld>" + _TLD + r")\b",
    re.IGNORECASE,
)
_DOMAIN_WRITTEN = (
    r"(?P<host>[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*)"
    r"\.(?P<tld>co\.(?:in|uk)|com|in|net|org|edu|io|me)\b"
)
_RATE_WRITTEN = re.compile(  # "... at the rate company.co.in": "at the rate" is only ever "@"
    r"(?P<lead>)(?P<local>[A-Za-z0-9._%+-]+)\s+at\s+the\s*rate\s+(?:of\s+)?" + _DOMAIN_WRITTEN,
    re.IGNORECASE,
)
_AT_WRITTEN = re.compile(  # "to bob at company.com": a plain "at" only right after to/from/cc
    r"(?P<lead>\b(?:to|from|cc)\s+)(?P<local>[A-Za-z0-9._%+-]+)\s+at\s+" + _DOMAIN_WRITTEN,
    re.IGNORECASE,
)


def _tld(said: str) -> str:
    return re.sub(r"\s*(?:\.|\bdot\b)\s*", ".", said.lower()).replace(" ", "")


def written(text: str) -> str:
    """``text`` with any address said aloud written as an address; nothing else changed."""
    for pattern in (_SPOKEN_WEBMAIL, _SPOKEN_DOMAIN, _RATE_WRITTEN, _AT_WRITTEN):
        text = pattern.sub(
            lambda m: (
                f"{m.groupdict().get('lead') or ''}{m.group('local')}@"
                f"{m.group('host').lower()}.{_tld(m.group('tld'))}"
            ),
            text,
        )
    return text


# "email me", "send myself a message", "an email to myself": the owner's own Gmail address,
# read from Gmail when it is sent (never stored here). Only in words about mail: "write me a
# poem" is a request for text, never a draft to myself.
SELF = "me"
_TO_SELF = re.compile(  # "... to myself", "... to my own address": any verb
    r"\bto\s+(?:me|myself|my\s+own\s+(?:e-?mail\s+)?(?:address|inbox|e-?mail|gmail)"
    r"|my\s+(?:e-?mail|gmail|inbox)(?:\s+address)?)\b",
    re.IGNORECASE,
)
# "email me ...", "send me an email ...": only after a verb that sends. "write me an email to my
# landlord" is an email written *for* me, never one *to* me.
_SELF_OBJECT = re.compile(r"^\s*(?:me|myself)\b", re.IGNORECASE)
_SENDING_VERBS = frozenset({"send", "email", "e-mail", "mail"})
_ABOUT_MAIL = re.compile(r"\b(?:e-?mails?|mails?|gmail|messages?)\b", re.IGNORECASE)
_THAT_BODY = re.compile(
    r"(?:" + EMAIL.pattern + r"|\bme|\bmyself)(?:\s+(?:an?\s+)?(?:e-?mail|mail|message|note))?"
    r"\s+that\s+(?P<body>\S.*)$",
    re.IGNORECASE | re.DOTALL,
)

# ------------------------------------------------------------------ searching and reading
_SEARCH = re.compile(
    _ASK + r"(?:search|look\s+(?:through|in|at)|check|find|show(?:\s+me)?|list|get|any|are\s+there"
    r"(?:\s+any)?|do\s+i\s+have(?:\s+any)?)\b(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_READ = re.compile(
    _ASK + r"(?:read|open|show(?:\s+me)?)\s+(?:me\s+)?(?:the|my)\s+(?:(?:latest|last|newest|most\s+"
    r"recent|recent)\s+)?(?:e-?mail|mail|message)\b(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_READ_QUESTION = re.compile(  # a full stop after "say" too, as speech-to-text writes it
    _ASK + r"what\s+(?:does|did)\s+(?:the|my)\s+(?:(?:latest|last|newest|most\s+recent)\s+)?"
    r"(?:e-?mail|mail|message)\b(?P<rest>.*?)\s+say\s*[?.!]*\s*$",
    re.IGNORECASE | re.DOTALL,
)
_STOP = (
    r"about|regarding|re|on|with|that|which|this|today|yesterday|last|past|in|since|sent|"
    r"mentioning|containing|for|and|from|to|unread|starred"
)
_FROM = re.compile(
    r"\bfrom\s+(?:(?P<email>" + EMAIL.pattern + r")|(?:my\s+)?(?P<name>(?!(?:" + _STOP + r")\b)"
    r"[\w.&'-]+(?:\s+(?!(?:" + _STOP + r")\b)[\w.&'-]+)?))",
    re.IGNORECASE,
)
_TO = re.compile(r"\b(?:sent\s+)?to\s+(?P<email>" + EMAIL.pattern + r")", re.IGNORECASE)
_TIMES = (
    (re.compile(r"\btoday\b", re.IGNORECASE), "newer_than:1d"),
    (re.compile(r"\byesterday\b", re.IGNORECASE), "newer_than:2d older_than:1d"),
    (re.compile(r"\b(?:this|last|the\s+past|past)\s+week\b", re.IGNORECASE), "newer_than:7d"),
    (re.compile(r"\b(?:this|last|the\s+past|past)\s+month\b", re.IGNORECASE), "newer_than:31d"),
)
_LAST_DAYS = re.compile(
    r"\b(?:in\s+)?(?:the\s+)?(?:last|past)\s+(\d{1,3})\s+days?\b", re.IGNORECASE
)
# What is never a search of the owner's mail: the web, their files, code and model hubs.
_NOT_MAIL = re.compile(
    r"\b(?:the\s+web|internet|online|google(?!\s+mail)|files?|folders?|documents?|downloads|"
    r"desktop|drive|computer|arxiv|github|hugging\s*face)\b",
    re.IGNORECASE,
)
_FLAGS = (
    (re.compile(r"\bunread\b", re.IGNORECASE), "is:unread"),
    (re.compile(r"\bstarred\b", re.IGNORECASE), "is:starred"),
    (
        re.compile(
            r"\bwith\s+(?:an?\s+)?attachments?\b|\bthat\s+have\s+attachments?\b", re.IGNORECASE
        ),
        "has:attachment",
    ),  # fmt: skip
)
_FILLER = frozenset({
    "my", "the", "a", "an", "all", "any", "new", "recent", "latest", "last", "newest", "me",
    "for", "about", "regarding", "re", "mentioning", "containing", "with", "in", "on", "of",
    "that", "which", "are", "there", "do", "i", "have", "is", "please", "and", "most", "some",
    "inbox", "gmail", "email", "emails", "e-mail", "e-mails", "mail", "mails", "message",
    "messages", "say", "says", "subject", "google",
})  # fmt: skip


@dataclass(frozen=True, slots=True)
class MailQuery:
    """A Gmail search, as the query Google is sent and in the person's words."""

    query: str  # "from:bob@example.com invoice newer_than:7d"

    def __bool__(self) -> bool:  # an empty query is still a search: everything, newest first
        return True


def _query(rest: str) -> str:
    terms: list[str] = []
    text = " " + rest + " "
    if re.search(r"\binbox\b", text, re.IGNORECASE):
        terms.append("in:inbox")
    for pattern, operator in _FLAGS:
        if pattern.search(text):
            terms.append(operator)
            text = pattern.sub(" ", text)
    found = _FROM.search(text)
    if found is not None:
        who = found.group("email") or found.group("name")
        terms.append(f"from:{who}" if " " not in who else f'from:"{who}"')
        text = text[: found.start()] + " " + text[found.end() :]
    for found in list(_TO.finditer(text)):
        terms.append(f"to:{found.group('email')}")
    text = _TO.sub(" ", text)
    days = _LAST_DAYS.search(text)
    if days is not None:
        terms.append(f"newer_than:{int(days.group(1))}d")
        text = _LAST_DAYS.sub(" ", text)
    else:
        for pattern, operator in _TIMES:
            if pattern.search(text):
                terms.append(operator)
                text = pattern.sub(" ", text)
                break
    quoted = re.findall(r'"([^"]+)"', text)
    text = re.sub(r'"[^"]+"', " ", text)
    words = [
        w for w in re.findall(r"[\w.@'&-]+", text) if w.lower() not in _FILLER and len(w) > 1
    ]  # fmt: skip
    return " ".join([*terms, *(f'"{q}"' for q in quoted), *words]).strip()


def search_asked(request: str) -> MailQuery | None:
    """The Gmail search a request asks for, or None when it does not ask to search mail."""
    text = written(" ".join(request.split()).rstrip(" ?.!"))
    found = _SEARCH.match(text)
    if found is None or not _MAIL.search(text) or _READ.match(text) or compose_asked(text):
        return None
    if _NOT_MAIL.search(text):
        return None
    return MailQuery(_query(found.group("rest")))


def read_asked(request: str) -> MailQuery | None:
    """The message a request asks to read (the newest one its words find), or None."""
    text = written(" ".join(request.split()))
    found = _READ.match(text.rstrip(" .!")) or _READ_QUESTION.match(text)
    if found is None:
        return None
    return MailQuery(_query(found.group("rest")))


# ------------------------------------------------------------------ drafting and sending
_COMPOSE = re.compile(
    _ASK + r"(?P<verb>draft|write|compose|prepare|send|e-?mail|mail)\s+(?:(?:an?|the|a\s+new)\s+)?"
    r"(?:(?:e-?mail|mail|message|note)\s+)?(?P<rest>.+)$",
    re.IGNORECASE | re.DOTALL,
)
_SEND_DRAFT = re.compile(  # "send draft 3", "send the draft", "send my draft to bob@..."
    _ASK + r"send\s+(?:the\s+|my\s+|that\s+|this\s+)?(?:(?:last|latest|new)\s+)?draft"
    r"(?:\s+(?:number\s+|no\.?\s*|#)?(?P<number>\d+))?(?:\s+to\s+[^\n]+?)?\s*[.!]*\s*$",
    re.IGNORECASE,
)
_SEND_POINTER = re.compile(  # "send it", "send this email to bob@...": the draft in focus only
    _ASK + r"send\s+(?:it|this|that|(?:the|this|that)\s+(?:e-?mail|mail|message|letter|one))"
    r"(?:\s+(?:e-?mail|mail|message))?(?:\s+(?:off|now|out))?(?:\s+to\s+[^\n]+?)?\s*[.!]*\s*$",
    re.IGNORECASE,
)
_BODY = re.compile(
    r"\s+(?:saying|that\s+says|which\s+says|to\s+say|telling\s+(?:them|him|her))\s+|\s*:\s+",
    re.IGNORECASE,
)
_SUBJECT = re.compile(
    r"\b(?:about|regarding|re|with\s+(?:the\s+)?subject|subject(?:\s+line)?|titled)\s*:?\s+"
    r"(?P<subject>.+)$",
    re.IGNORECASE | re.DOTALL,
)
_DRAFT_VERBS = frozenset({"draft", "write", "compose", "prepare"})
MAX_RECIPIENTS = 20


@dataclass(frozen=True, slots=True)
class Compose:
    """A message the words ask to draft or send, exactly as written."""

    send: bool
    to: tuple[str, ...]
    subject: str
    body: str


def compose_asked(request: str, *, allow_contacts: bool = False) -> Compose | None:
    """The message a request asks to draft or send, or None. Recipients must be written."""
    text = " ".join(request.split()) if "\n" not in request else request.strip()
    found = _COMPOSE.match(text)
    if found is None:
        return None
    verb = found.group("verb").lower()
    rest = found.group("rest")
    quoted = re.search(r'["“](?P<q>[^"”]+)["”]\s*[.!]*\s*$', rest)
    if quoted is not None:
        header, body = rest[: quoted.start()], quoted.group("q")
    else:
        split = _BODY.search(rest)
        if split is None:
            header, body = rest, ""
        else:
            header, body = rest[: split.start()], rest[split.end() :]
    header = written(header)  # an address said aloud, as speech-to-text wrote it
    if not body:  # "... to bob@example.com that I'm late": "that" right after who it is for
        after = _THAT_BODY.search(header)
        if after is not None:
            header, body = header[: after.start("body")], after.group("body")
    to = tuple(dict.fromkeys(e.lower() for e in EMAIL.findall(header)))
    to_self = _TO_SELF.search(header) or (verb in _SENDING_VERBS and _SELF_OBJECT.match(header))
    if not to and to_self and (verb in ("email", "e-mail", "mail") or _ABOUT_MAIL.search(text)):
        to = (SELF,)  # "email me ...", "an email to myself ...": the owner's own address
    if not to and allow_contacts and _ABOUT_MAIL.search(text):
        named = re.search(
            r"\bto\s+(.+?)(?=\s+(?:about|regarding|subject|asking|requesting|telling)\b|$)",
            header,
            re.IGNORECASE,
        )
        if named:
            names = re.split(r"\s+and\s+|,|;", named.group(1).strip(), flags=re.IGNORECASE)
            if all(re.fullmatch(r"[^\W\d_][\w '\u2019-]{0,119}", n.strip()) for n in names):
                to = tuple("contact:" + n.strip() for n in names)
    if not to:
        return None  # only written addresses (or "me"): no recipient, no mail
    subject = ""
    found_subject = _SUBJECT.search(EMAIL.sub(" ", header))
    if found_subject is not None:
        subject = " ".join(found_subject.group("subject").split()).strip(" ,.;:")
        subject = re.sub(r"\s+(?:to|and|cc)\s*$", "", subject, flags=re.IGNORECASE)
    return Compose(verb not in _DRAFT_VERBS, to, subject, body.strip())


def send_draft_asked(request: str, focus: int | None = None) -> str | None:
    """Which kept draft a send means: "#3" for "send draft 3", "" for "send the draft" (the
    one in focus, else the newest), None when the words send no draft. "send it to X" sends
    the draft in focus (the session's: the request just before was about it), never a guess."""
    text = " ".join(request.split())
    found = _SEND_DRAFT.match(text)
    if found is not None:
        if found.group("number"):
            return f"#{found.group('number')}"
        return f"#{focus}" if focus else ""
    if focus and _SEND_POINTER.match(text):
        return f"#{focus}"
    return None


# ------------------------------------------------------------------ which draft (2026-10-10)
# "draft 3", "the draft", "my last draft": a kept draft named in the words. "it", "this", "that"
# and "the email" name one only when the request just before, in this conversation, was about a
# draft (core/session.draft_in_focus): never a guess, and never Gmail's own inbox.
_DRAFT_NUMBER = re.compile(r"\bdraft\s*(?:number\s*|no\.?\s*|#\s*)?(\d{1,4})\b", re.IGNORECASE)
_DRAFT_NAMED = re.compile(
    r"\b(?:the|my|this|that|last|latest|newest)\s+(?:(?:last|latest|new|newest|same)\s+)?"
    r"draft\b",
    re.IGNORECASE,
)
_FOCUS_WORDS = re.compile(
    r"\b(?:it|this|that|this\s+one|that\s+one|(?:the|this|that|my)\s+(?:e-?mail|mail|message|"
    r"letter))\b",
    re.IGNORECASE,
)
_WHAT_YOU_WROTE = re.compile(  # "show me what you wrote": the draft in focus, with no "it"
    r"\bwhat\s+you(?:'ve|\s+have)?\s+(?:just\s+)?(?:wrote|written|drafted|made|composed)\b",
    re.IGNORECASE,
)
# What the person may name instead of the draft: "rewrite this paragraph in the report", "email
# this report to my manager", "put it in my documents folder" are about that thing, even right
# after a draft. Read only before the words that would go in the email ("add that the report is
# attached" is still an edit of the draft).
_OTHER_OBJECT = re.compile(
    r"\b(?:reports?|documents?|docs?|docx|files?|pdfs?|presentations?|decks?|slides?|"
    r"spreadsheets?|workbooks?|sheets?|excel|word\s+(?:document|doc|file)|folders?|directory|"
    r"meetings?|events?|calendar|appointments?|reminders?|tasks?|notes|papers?|repo(?:sitory)?|"
    r"code|scripts?|posts?|bluesky|pages?|websites?|images?|pictures?|photos?|screenshots?|"
    r"videos?|apps?|applications?|windows?|inbox)\b",
    re.IGNORECASE,
)
_CONTENT_STARTS = re.compile(r"\b(?:that|saying|says|to\s+say)\b|[:\"“]", re.IGNORECASE)
# "change the subject to meeting moved": what follows is the new subject, not a meeting.
_PART_SET_TO = re.compile(
    r"\b(?:subject(?:\s+line)?|greeting|salutation|sign-?off|signature|closing(?:\s+line)?|"
    r"opening(?:\s+line)?)\s+(?:to|as|with|into)\b",
    re.IGNORECASE,
)


def draft_ref(request: str, focus: int | None = None) -> str | None:
    """Which kept draft the words mean: "#N", "" (the newest), or None when they name none."""
    numbered = _DRAFT_NUMBER.search(request)
    if numbered is not None:
        return f"#{numbered.group(1)}"
    if _DRAFT_NAMED.search(request):
        return f"#{focus}" if focus else ""
    if focus and (points_at_draft(request) or _FOCUS_WORDS.search(request)):
        return None if _OTHER_OBJECT.search(_head(request)) else f"#{focus}"
    return None


def _head(request: str) -> str:
    """The request before the words that would go in the email."""
    cut = [m.start() for m in (_CONTENT_STARTS.search(request), _PART_SET_TO.search(request)) if m]
    return request[: min(cut)] if cut else request


def points_at_draft(request: str) -> bool:
    """ "mention I'll be late", "show me what you wrote": words that mean the draft in focus
    with no pointer word (``core/orchestrator`` loads the session for them, like a pointer)."""
    return _EDIT_LEAD.match(request) is not None or _WHAT_YOU_WROTE.search(request) is not None


# Right after a draft, a request that opens with an edit ("change the greeting to Dear Sir",
# "add that I'll be late", "shorten the second paragraph") is about that draft: in focus only.
_EDIT_LEAD = re.compile(
    _ASK + r"(?:change|make|add|remove|delete|cut|drop|rewrite|reword|rephrase|shorten|lengthen"
    r"|expand|replace|fix|correct|edit|tweak|soften|sign|mention|include|put|use|say)\b",
    re.IGNORECASE,
)


def recipients(request: str) -> tuple[str, ...]:
    """Who the words say an email is for: addresses (written or said aloud) or "me"."""
    text = written(" ".join(request.split()))
    found = tuple(dict.fromkeys(e.lower() for e in EMAIL.findall(text)))
    if found:
        return found
    return (SELF,) if _TO_SELF.search(text) else ()


_EMAIL_WORD = re.compile(r"\b(?:e-?mails?|mails?)\b", re.IGNORECASE)
# What asking for an email says without saying what it is about ("draft an email", "write me
# a mail to bob@example.com"): with nothing else, a model would write an empty template.
_ASKING_ONLY = re.compile(
    r"\b(?:please|can|could|would|will|you|hey|vesper|ok|okay|write|generate|compose|draft"
    r"|prepare|create|send|make|me|an?|the|new|e-?mails?|mails?|to|for|myself|quick|short"
    r"|now)\b",
    re.IGNORECASE,
)
MIN_TOPIC_WORDS = 2


def asks_for_written_email(request: str) -> bool:
    """mail.compose's need: the words say "email" (or "mail"), say what it is about, and give
    none of the email's own words, so a model writes it. With words to send ("... saying ...",
    "... to X that ...") it is gmail.draft's or gmail.send's, read by the same rule
    (``compose_asked``), so the three never overlap. "Draft a polite reply declining ..." names
    no email: a model answers it. "Draft an email" says about nothing: vesper asks what about
    (``core/missing.py``), never writes a template of blanks (found in the owner's replay)."""
    text = " ".join(request.split())
    if not _EMAIL_WORD.search(text):
        return False
    topic = _ASKING_ONLY.sub(" ", EMAIL.sub(" ", written(text)))
    if len(re.findall(r"[^\W\d_]{2,}", topic)) < MIN_TOPIC_WORDS:
        return False
    found = compose_asked(text, allow_contacts=True)
    return found is None or not found.body


def mentions_mail(request: str) -> bool:
    return bool(_MAIL.search(request))
