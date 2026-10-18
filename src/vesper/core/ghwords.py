"""GitHub's words, by rule (2026-10-17, feature 4 of documents/engineer-features.md).

- **CI**: "is CI passing on owner/name", "did the build pass on D:\\code\\app", "why did CI fail on
  owner/name", "are the checks green on ...", "github actions status for ...". "the build" or
  "the tests" count only with a repository named or said ("repo", "branch", "commit", owner/name
  or a folder): "is the build of the deck done" is not CI.
- **Watching a run until it ends**: "tell me when CI finishes on owner/name", "let me know when
  the build on ... is done", "notify me when the checks on ... pass".
- **Pull requests**: "open pull requests on owner/name", "any new PRs on ...", "what's waiting for
  my review", "my open pull requests". Never "how do I open a pull request", "create a PR" or
  "review my pull request" (asking for a review is not a listing).
- **Release notes**: "release notes for owner/name", "what changed in owner/name v1.2", "changelog
  of the latest owner/name release".
- **Keys in a repository**: "scan D:\\code\\app for leaked keys", "check my repo for secrets", "are
  there api keys committed in ...". A plain "search ... for password" stays fs.search's.
"""

import re

_REPO = r"[A-Za-z0-9][\w.-]{0,38}/[A-Za-z0-9][\w.-]{0,99}"
_STRONG_CI = r"(?:ci|github\s+actions|actions\s+runs?|workflows?|pipelines?|checks|status\s+checks)"
_WEAK_CI = r"(?:the\s+)?(?:builds?|tests)"
_REPO_CUE = re.compile(
    rf"(?:{_REPO}|\b[A-Za-z]:[\\/]|\b(?:repo|repository|branch|commit|push|pull\s+request|pr)\b)",
    re.IGNORECASE,
)
_STATE = (r"(?:pass(?:es|ed|ing)?|green|red|fail(?:s|ed|ing)?|broken|ok(?:ay)?|succeed(?:ed|s)?"
          r"|done|finish(?:ed)?|running|work(?:ing|ed)?)")  # fmt: skip

_CI_ASKED = (
    re.compile(
        rf"\b(?:is|are|did|has|have|was|were|do)\s+(?:the\s+)?(?:my\s+)?{_STRONG_CI}\b"
        rf".{{0,60}}?\b{_STATE}\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(rf"\b{_STRONG_CI}\s+(?:status|results?|runs?)\b", re.IGNORECASE),
    re.compile(
        rf"\bwhy\s+(?:did|is|are|does|do)\s+(?:the\s+)?(?:my\s+)?(?:{_STRONG_CI}|builds?"
        r"|tests)\s+(?:fail|failing|red|broken)",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(rf"\b(?:state|status)\s+of\s+(?:the\s+)?{_STRONG_CI}\b", re.IGNORECASE),
)
_WEAK_CI_ASKED = re.compile(
    rf"\b(?:is|are|did|has|have|was|were)\s+{_WEAK_CI}\b.{{0,60}}?\b{_STATE}\b", re.IGNORECASE
)
_CI_WATCH = (
    re.compile(
        rf"^\s*(?:tell|let)\s+me\s+(?:know\s+)?when\s+(?:the\s+)?(?:my\s+)?(?:{_STRONG_CI}"
        rf"|builds?|tests|run)\b.{{0,60}}?\b(?:finish(?:es|ed)?|is\s+done|are\s+done|done"
        r"|completes?|passes|pass|fails|ends|is\s+green|goes\s+green)\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"^\s*(?:notify|ping|alert)\s+me\s+when\s+(?:the\s+)?(?:my\s+)?(?:{_STRONG_CI}"
        rf"|builds?|tests|run)\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"^\s*(?:watch|keep\s+an\s+eye\s+on)\s+(?:the\s+)?{_STRONG_CI}\s+(?:on|for|of|in)\b",
        re.IGNORECASE,
    ),  # fmt: skip
)
_PRS = r"(?:pull\s+requests?|prs?|merge\s+requests?)"
_PRS_ASKED = (
    re.compile(
        rf"\b(?:what|which|any|list|show(?:\s+me)?|are\s+there|how\s+many|check|see"
        rf"|get\s+me|give\s+me)\b.{{0,30}}?\b(?:open|new|pending|recent|outstanding)?\s*"
        rf"{_PRS}\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        rf"\b(?:waiting|awaiting)\s+(?:for|on)\s+my\s+review\b|\b{_PRS}\s+(?:that\s+)?"
        r"(?:need|needs|needing|awaiting|waiting\s+for)\s+my\s+review\b"
        r"|\bmy\s+review\s+(?:queue|requests?)\b|\breview\s+requests?\s+for\s+me\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(rf"\bmy\s+(?:open\s+)?{_PRS}\b", re.IGNORECASE),
    # the listing said as a noun phrase: "open pull requests on owner/name" (never "open a PR")
    re.compile(
        rf"^\s*(?:the\s+)?(?:open|new|pending|recent|outstanding)\s+{_PRS}\s+(?:on|in|for"
        rf"|of|at)\s+\S",
        re.IGNORECASE,
    ),  # fmt: skip
)
_NOT_PRS = re.compile(
    rf"\bhow\s+(?:do|to|can|should|would)\b|\b(?:create|make|submit|merge|close|approve|draft"
    rf"|write|open\s+a|open\s+an|raise|send)\s+(?:a\s+|an\s+|the\s+|my\s+|this\s+)?(?:new\s+)?"
    rf"{_PRS}|\breview\s+(?:this|the|my|a)\s+(?:\w+\s+)?{_PRS}"
    # reading one pull request over is a review, not a listing ("check my PR for typos" had
    # dispatched gh.pull_requests at 0.804)
    rf"|\b(?:check|look\s+(?:at|over)|go\s+over|proofread|read)\s+(?:my|the|this|a|that)\s+"
    rf"(?:\w+\s+)?{_PRS}\s+(?:for|and)\b",
    re.IGNORECASE,
)
_MY_REVIEW = re.compile(r"\bmy\s+review\b|\breview\s+requests?\b", re.IGNORECASE)
_MINE = re.compile(rf"\bmy\s+(?:open\s+)?{_PRS}\b|\b{_PRS}\s+(?:i|i've|i\s+have)\s+(?:opened|made"
                   r"|sent|raised)\b", re.IGNORECASE)  # fmt: skip
_NOTES = (
    re.compile(r"\b(?:release\s+notes|change\s*-?\s*log)\b", re.IGNORECASE),
    re.compile(
        rf"\bwhat(?:'s|\s+is|\s+has)?\s+(?:new|changed)\s+in\s+(?:the\s+)?(?:latest\s+"
        rf"|newest\s+|last\s+)?(?:release\s+of\s+|version\s+of\s+)?{_REPO}",
        re.IGNORECASE,
    ),
)
_TAG = re.compile(
    r"(?<![\w.])(?:version\s+|release\s+)?(v?\d+(?:\.\d+){1,3}(?:[-.]?(?:rc|alpha|beta|a|b|post"
    r"|dev)\.?\d*)?)(?![\w.])",
    re.IGNORECASE,
)
_SCAN = (
    re.compile(
        r"\b(?:scan|check|audit|inspect|look\s+through)\b.{0,60}?\bfor\s+(?:any\s+)?"
        r"(?:leaked\s+|committed\s+|hard-?coded\s+|exposed\s+|accidental\s+)?(?:secrets|api"
        r"\s+keys?|keys|tokens|passwords|credentials)\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"\bare\s+there\s+(?:any\s+)?(?:leaked\s+|committed\s+|hard-?coded\s+)?(?:api\s+"
        r"keys?|secrets|tokens|passwords|credentials)\s+(?:committed\s+|left\s+)?(?:in|to"
        r"|inside)\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"\b(?:leaked|committed|hard-?coded|exposed)\s+(?:secrets|api\s+keys?|keys|tokens"
        r"|passwords|credentials)\s+in\b",
        re.IGNORECASE,
    ),  # fmt: skip
)


def _span(patterns, text: str) -> str | None:
    for pattern in patterns:
        found = pattern.search(text)
        if found is not None:
            return found.group(0).strip()
    return None


def ci_watch_asked(text: str) -> str | None:
    """The words that ask to be told when a CI run ends, or None."""
    return _span(_CI_WATCH, text)


def ci_asked(text: str) -> str | None:
    """The words that ask how CI is doing, or None. A watch is not a status."""
    if ci_watch_asked(text):
        return None
    found = _span(_CI_ASKED, text)
    if found is None and _REPO_CUE.search(text):
        weak = _WEAK_CI_ASKED.search(text)
        found = weak.group(0).strip() if weak else None
    return found


def prs_asked(text: str) -> str | None:
    """The words that ask for a listing of pull requests, or None."""
    if _NOT_PRS.search(text):
        return None
    return _span(_PRS_ASKED, text)


def pr_scope(text: str) -> str:
    """Which pull requests: "review" (waiting for my review), "mine" (I opened), or "repo"."""
    if _MY_REVIEW.search(text):
        return "review"
    if _MINE.search(text):
        return "mine"
    return "repo"


_WRITE_NOTES = re.compile(
    r"\b(?:write|draft|compose|generate|create|make|prepare)\s+(?:me\s+)?(?:the\s+|some\s+|a\s+)?"
    r"(?:release\s+notes|change\s*-?\s*log)", re.IGNORECASE,
)  # fmt: skip


# "branch main" first, then "the dev branch": one pattern of both let "on branch" hide "main"
_BRANCH = (
    re.compile(r"\bbranch\s+(?P<name>[\w./-]{1,100})", re.IGNORECASE),
    re.compile(r"\b(?P<name>[\w./-]{1,100})\s+branch\b", re.IGNORECASE),
)
_NOT_BRANCH = frozenset({
    "my", "the", "this", "that", "a", "our", "your", "which", "what", "any", "each", "every",
    "default", "current", "same", "on", "of", "in",
})  # fmt: skip


def branch(text: str) -> str | None:
    """The branch said in so many words ("branch main", "the dev branch"), or None (every
    branch). Never read from "on main" alone: owner/name follows "on" just as often."""
    for pattern in _BRANCH:
        for found in pattern.finditer(text):
            name = found.group("name").strip("./-")
            if name and name.casefold() not in _NOT_BRANCH:
                return name
    return None


def notes_asked(text: str) -> str | None:
    """The words that ask for a release's notes, or None (never notes to be written)."""
    if _WRITE_NOTES.search(text):
        return None
    return _span(_NOTES, text)


def tag(text: str) -> str | None:
    """The release named by its version ("v0.12.0", "version 4.57"), or None (the latest)."""
    for found in _TAG.finditer(text):
        before = text[: found.start()]
        if re.search(r"\d[\\/]$|[\\/]$", before):  # part of a path, not a version
            continue
        return found.group(1)
    return None


def scan_asked(text: str) -> str | None:
    """The words that ask to look for keys committed in a repository, or None."""
    return _span(_SCAN, text)
