"""git's and GitHub's words, by rule (2026-11-27, documents/github-expert.md section 3).

``parse(text)`` names **exactly one** git or GitHub capability and its values, or nothing. It reads
words only (no disk, no network, no model: within the resolver's budget), so every git and GitHub
request dispatches by rule: each capability's trigger is gated on this grammar naming it
(``parameters.GITHUB_GATES``), and two of them can never fire together.

What it takes, and what it leaves alone:

- **Changes need their object.** "commit my changes" and "commit: fix typo" are commits; "commit to
  the plan" is not. "push my branch" and "push to github" are pushes; "push the meeting to friday"
  is not. A merge, a close, a label, a comment, an approval or an assignment needs a pull request
  or an issue **by number** (``#12``, "pr 12", "issue 7", or its github.com address): "merge these
  two pdfs" and "close the window" are never GitHub's.
- **Questions about git are not requests.** "how do I open a pull request", "what does git rebase
  do" and "explain pull requests" are left to the model's answer.
- **Which repository** is a value only when the words name it (owner/name after on, for, of, at,
  from; or a github.com address). A folder written out is ``existing_path_in_request``'s; with
  neither, the handler uses the folder in front or the active project (``github.repo_of``).
- **Words that are the person's** (a commit message, a title, a comment) are what they quoted, else
  what follows a colon or "saying", "with message", "titled", "called": never invented, never a
  model's reading. A comment's body may follow a blank line.

The existing tools (``gh.ci_status``, ``gh.ci_watch``, ``gh.pull_requests``,
``gh.release_notes``) are read here too, through ``core/ghwords``' readers and a few plainer
phrasings ("check ci", "ci status", "show prs").
"""

import re
from typing import Any

from vesper.core import ghwords

_OWNER_NAME = r"[A-Za-z0-9][\w.-]{0,38}/[A-Za-z0-9][\w.-]{0,99}"
_URL = re.compile(
    r"https?://(?:www\.)?github\.com/(?P<owner>[A-Za-z0-9][\w.-]{0,38})/"
    r"(?P<name>[A-Za-z0-9][\w.-]{0,99}?)(?:\.git)?(?:/(?P<kind>pull|pulls|issues)/(?P<n>\d{1,7}))?"
    r"(?=[/\s?#.,;:!)]|$)",
    re.I,
)
_CODE_FILE = re.compile(
    r"\.(?:py|md|txt|rst|js|ts|tsx|jsx|json|ya?ml|toml|cfg|ini|c|h|cpp|hpp|cs|java|go|rs|rb|"
    r"php|sh|ps1|bat|html|css|scss|sql|ipynb|lock|xml|csv|kt|swift|lua|r|jl)$",
    re.I,
)
_REPO_AFTER = re.compile(
    r"\b(?:on|for|of|at|from|in|to|into|fork|star|unstar|un-star)\s+(?:the\s+)?"
    rf"(?:repo(?:sitory)?\s+)?(?P<repo>{_OWNER_NAME})(?=[\s?.,;:!)]|$)",
    re.I,
)
_NUMBER = re.compile(
    r"(?:\b(?P<kind>pr|prs|pull\s+requests?|merge\s+requests?|issues?|tickets?|bugs?)\s*"
    r"(?:number\s+|no\.?\s*)?#?\s*(?P<n>\d{1,7})\b)|(?:(?<![\w&/])#(?P<bare>\d{1,7})\b)",
    re.I,
)
_QUOTED = re.compile(r"'([^']{1,500})'|\"([^\"]{1,500})\"|“([^”]{1,500})”|‘([^’]{1,500})’")
_FOLDER_TAIL = re.compile(r"\s+(?:in|on|at|for|of)\s+[A-Za-z]:[\\/][^\s'\"]*", re.I)
_REPO_TAIL = re.compile(rf"\s+(?:on|in|for|to|at)\s+(?:the\s+)?(?:repo\s+)?{_OWNER_NAME}\s*$", re.I)
_QUESTION = re.compile(
    r"^\s*(?:how\s+(?:do|does|did|to|can|could|should|would)\b|explain\b|teach\s+me\b"
    r"|tell\s+me\s+about\b|what\s+(?:is|are|does|do)\s+(?:a|an|the)?\s*(?:git\b|github\b|pull\s+"
    r"requests?\b|prs?\b|rebase|squash|merge|stash|fork|commit\b|branch(?:es)?\b|ci\b|"
    r"workflows?\b|actions?\b)|why\s+(?:should|would|do|does)\s+(?:i|you|we|people)\b"
    r"|when\s+should\b|is\s+it\s+(?:better|bad|good|ok)\b|difference\s+between\b)",
    re.I,
)
_BRANCH_NAME = r"[A-Za-z0-9][\w./-]{0,99}"
_COMMON_BRANCHES = frozenset({"main", "master", "dev", "develop", "development", "trunk",
                              "staging", "release", "production", "prod"})  # fmt: skip
_NOT_A_BRANCH = frozenset({"the", "a", "an", "my", "this", "that", "to", "it", "on", "branch",
                           "new", "excel", "word", "chrome", "project", "mode", "tab", "window",
                           "app", "cart", "page", "account", "profile", "settings"})  # fmt: skip


# ------------------------------------------------------------------ helpers
def _clean(text: str) -> str:
    from vesper.core.parameters import courteous

    words = courteous(text).strip()
    words = re.sub(r"^(?:hey|ok|okay)\s+vesper[,:]?\s*", "", words, flags=re.I)
    return words.strip().rstrip("?!. ")


def _quoted(text: str) -> str | None:
    found = _QUOTED.search(text)
    if found is None:
        return None
    value = next(group for group in found.groups() if group is not None)
    return value.strip() or None


def _strip_tails(value: str) -> str:
    value = _FOLDER_TAIL.sub("", value)
    value = _REPO_TAIL.sub("", value)
    return value.strip().strip("'\"“”‘’").strip()


def _after(text: str, cues: str) -> str | None:
    """What the person said after one of ``cues`` (a regex alternation), quoted text first."""
    quoted = _quoted(text)
    if quoted:
        return quoted
    found = re.search(rf"(?:{cues})\s*(?P<v>.+)$", text, re.I)
    if found is None:
        return None
    value = _strip_tails(found.group("v"))
    return value or None


def _colon_text(text: str) -> str | None:
    """The words after the first colon that is not a drive letter's."""
    for found in re.finditer(r":", text):
        if (
            found.start() >= 1
            and text[found.start() - 1].isalpha()
            and (found.start() == 1 or not text[found.start() - 2].isalnum())
            and text[found.end() : found.end() + 1] in ("\\", "/")
        ):
            continue  # D:\code
        value = _strip_tails(text[found.end() :])
        return value or None
    return None


def _said(text: str, cues: str = "") -> str | None:
    quoted = _quoted(text)
    if quoted:
        return quoted
    colon = _colon_text(text)
    if colon:
        return colon
    if cues:
        found = re.search(rf"\b(?:{cues})\s+(?P<v>.+)$", text, re.I)
        if found is not None:
            return _strip_tails(found.group("v")) or None
    return None


def _repo(text: str) -> str | None:
    url = _URL.search(text)
    if url is not None:
        return f"{url.group('owner')}/{url.group('name')}"
    for found in _REPO_AFTER.finditer(text):
        repo = found.group("repo").rstrip(".")
        if _CODE_FILE.search(repo) or re.match(r"(?i)(?:src|tests?|docs?|lib|app)/", repo):
            continue  # a path inside the repository, not owner/name
        return repo
    return None


def _number(text: str) -> tuple[int | None, str]:
    """The pull request's or issue's number, and which it was said to be ("pr", "issue", "")."""
    url = _URL.search(text)
    if url is not None and url.group("n"):
        return int(url.group("n")), "issue" if url.group("kind").lower() == "issues" else "pr"
    for found in _NUMBER.finditer(text):
        if found.group("n"):
            kind = found.group("kind").lower()
            return int(found.group("n")), "issue" if kind.startswith(("issue", "ticket", "bug")) \
                else "pr"  # fmt: skip
        return int(found.group("bare")), ""
    return None, ""


def _values(text: str, **values: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"asked": text[:300]}
    repo = _repo(text)
    if repo is not None:
        out["repo"] = repo
    out.update({k: v for k, v in values.items() if v is not None})
    return out


def _people(words: str) -> list[str]:
    names = re.split(r"\s*(?:,|\band\b|&)\s*", words.strip())
    found = []
    for name in names:
        name = name.strip().lstrip("@")
        if name.lower() in ("me", "myself"):
            found.append("@me")
        elif re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", name):
            found.append(name)
    return found


def _labels(words: str) -> list[str]:
    words = re.sub(r"^(?:the\s+)?(?:labels?|tags?)\s+", "", words.strip(), flags=re.I)
    parts = re.split(r"\s*(?:,|\band\b|&)\s*", words)
    return [p.strip().strip("'\"") for p in parts if p.strip().strip("'\"")][:10]


# ------------------------------------------------------------------ local git
_GIT_OBJECT = (r"(?:(?:all\s+)?(?:my|the|these|those|this|our)\s+(?:current\s+|local\s+|"
               r"uncommitted\s+|staged\s+)?(?:changes|work|code|edits|files|fix(?:es)?|stuff)|"
               r"everything|all(?:\s+of\s+it)?|it|this|that|them)")  # fmt: skip
_COMMIT = re.compile(rf"^(?:git\s+)?commit(?:\s+(?P<obj>{_GIT_OBJECT}))?(?P<rest>.*)$", re.I)
_COMMIT_FILES = re.compile(
    r"^(?:git\s+)?commit\s+(?:only\s+)?(?P<files>(?:[\w./\\:-]+\.\w{1,8}(?:\s*(?:,|and)\s*)?)+)"
    r"(?P<rest>.*)$",
    re.I,
)
_MESSAGE_CUES = (r"with\s+(?:the\s+)?(?:commit\s+)?message|(?:and\s+)?(?:call|name)\s+it|"
                 r"saying|that\s+says|-m|as")  # fmt: skip


def _commit_message(rest: str) -> str | None:
    rest = rest.strip()
    quoted = _quoted(rest)
    if quoted:
        return quoted
    if rest.startswith(":"):
        return _strip_tails(rest[1:]) or None
    found = re.search(rf"(?:^|\s)(?:{_MESSAGE_CUES})\s+(?P<v>.+)$", rest, re.I)
    if found is not None:
        return _strip_tails(found.group("v")) or None
    return None


def _commit(text: str) -> tuple[str, dict[str, Any]] | None:
    found = _COMMIT_FILES.match(text)
    if found is not None:
        files = [f for f in re.split(r"\s*(?:,|\band\b)\s*", found.group("files").strip()) if f]
        return "git.commit", _values(text, paths=files, all=False,
                                     message=_commit_message(found.group("rest")))  # fmt: skip
    found = _COMMIT.match(text)
    if found is None:
        return None
    rest = found.group("rest") or ""
    obj = found.group("obj")
    message = _commit_message(rest)
    if obj is None and message is None:
        if re.match(r"^\s*$", rest) and text.lower().startswith("git "):
            return "git.commit", _values(text, all=True)
        return None  # "commit to the plan", "commit suicide": not git
    if obj is None and re.match(r"^\s*to\b", rest, re.I):
        return None
    leftover = re.sub(rf"(?:^|\s)(?:{_MESSAGE_CUES})\s+.+$", "", rest, flags=re.I)
    leftover = _FOLDER_TAIL.sub("", leftover).strip()
    if leftover.startswith(":"):
        leftover = ""
    if obj is not None and leftover and not _quoted(rest) and not re.fullmatch(
        r"(?:(?:to|on|in)\s+(?:git|github|the\s+repo(?:sitory)?|my\s+repo|this\s+branch))?",
        leftover, re.I,
    ):  # fmt: skip
        return None  # "commit this to memory"
    return "git.commit", _values(text, all=True, message=message)


_AND_PUSH = re.compile(
    r"^(?:git\s+)?commit\b(?P<mid>.*?)\b(?:and|then|,)\s+push\b(?P<rest>.*)$", re.I
)
_SHIP = re.compile(
    r"^(?:(?:ship|send|submit)\s+(?:my|the|these|this)\s+(?:changes|work|code|fix(?:es)?)\s+"
    r"(?:as|in|via|through)\s+(?:a\s+)?(?:new\s+)?(?:draft\s+)?(?:pr|pull\s+request)\b"
    # 2026-11-27 audit: "commit push and open a pr" (no "and" before push) found nothing
    r"|(?:git\s+)?commit\s*,?\s+push\s*,?\s+(?:and|then|&)\s+(?:open|create|raise|make)\s+"
    r"(?:a\s+)?(?:new\s+)?(?:draft\s+)?(?:pr|pull\s+request)\b)(?P<rest>.*)$",
    re.I,
)
_PR_WORDS = re.compile(r"\b(?:open|create|raise|make|start|file)\s+(?:a\s+|an\s+)?(?:new\s+)?"
                       r"(?:draft\s+)?(?:pr|pull\s+request)\b", re.I)  # fmt: skip


def _composites(text: str) -> tuple[str, dict[str, Any]] | None:
    found = _SHIP.match(text)
    if found is not None:
        title = _after(found.group("rest"), r"titled|called|named")
        return "git.ship", _values(text, title=title, all=True,
                                   draft=bool(re.search(r"\bdraft\b", text, re.I)))  # fmt: skip
    found = _AND_PUSH.match(text)
    if found is None:
        return None
    mid, rest = found.group("mid"), found.group("rest")
    message = _commit_message(mid) or _commit_message(rest)
    if _PR_WORDS.search(rest) or re.search(r"\b(?:pr|pull\s+request)\b", rest, re.I):
        title = _after(rest, r"titled|called|named") if re.search(
            r"\b(?:titled|called|named)\b", rest, re.I) else None  # fmt: skip
        return "git.ship", _values(text, message=message, title=title, all=True,
                                   draft=bool(re.search(r"\bdraft\b", text, re.I)))  # fmt: skip
    return "git.commit_and_push", _values(text, message=message, all=True)


_PUSH = re.compile(
    rf"^(?:git\s+push(?:\s+(?P<gb>{_BRANCH_NAME}))?|push\s+(?:(?:all\s+)?(?:my|the|these|this|"
    rf"our)\s+(?:local\s+)?(?:changes|commits|work|code|branch)|it|everything|(?:the\s+|my\s+)?"
    rf"(?P<branch>{_BRANCH_NAME})\s+branch|(?:to|up\s+to)\s+(?:github|origin|the\s+remote|"
    rf"remote))(?P<rest>.*))$",
    re.I,
)


def _push(text: str) -> tuple[str, dict[str, Any]] | None:
    found = _PUSH.match(text)
    if found is None:
        return None
    rest = found.group("rest") or ""
    if rest and not re.fullmatch(
        r"(?:\s+(?:up\s+)?(?:to|on)\s+(?:github|origin|the\s+remote|remote|"
        rf"{_OWNER_NAME}))?(?:\s+(?:now|please))?\s*",
        rest, re.I,
    ) and not _FOLDER_TAIL.fullmatch(rest):  # fmt: skip
        return None
    branch = found.group("branch") or found.group("gb")
    if branch and branch.lower() in _NOT_A_BRANCH:
        return None
    return "git.push", _values(text, branch=branch)


_PULL = re.compile(
    r"^(?:git\s+pull\b.*|pull\s+(?:(?:the\s+)?(?:latest|newest|new|recent)\s+)?(?:changes|commits|"
    r"code|updates)\b(?:\s+(?:from|down\s+from)\s+(?:github|origin|the\s+remote|remote|upstream|"
    rf"{_OWNER_NAME}))?.*|pull\s+(?:down\s+)?from\s+(?:github|origin|the\s+remote|remote|upstream)"
    r"\b.*|(?:update|sync)\s+(?:my|this|the)\s+(?:local\s+)?(?:branch|repo|repository|checkout|"
    r"clone|copy)(?:\s+(?:from|with)\s+(?:github|origin|the\s+remote|remote|upstream))?.*)$",
    re.I,
)
_STASH = (
    (re.compile(r"^(?:git\s+stash(?:\s+(?:save|push))?|stash\s+(?:away\s+)?(?:my|the|these|all|"
                r"current|local|uncommitted)?\s*(?:changes|work|edits|everything)?)$", re.I),
     "save"),
    (re.compile(r"^(?:git\s+stash\s+pop|(?:pop|apply|restore|bring\s+back)\s+(?:my|the)\s+"
                r"(?:last\s+|latest\s+)?stash(?:ed\s+changes)?|unstash(?:\s+my\s+changes)?)$",
                re.I), "pop"),
)  # fmt: skip
_REVERT = re.compile(
    r"^(?:(?:git\s+)?revert|undo|take\s+back)\s+(?:(?:the\s+)?(?:last|latest|previous|my\s+last|"
    r"my\s+latest|my\s+previous)\s+commit|(?:commit\s+)?(?P<sha>[0-9a-f]{7,40}))\s*$",
    re.I,
)  # "undo my last commit" (2026-11-27 audit): a new commit that reverses it, never a reset
_SWITCH = (
    re.compile(rf"^(?:git\s+(?:switch|checkout)\s+(?P<create>-[cb]\s+)?(?P<a>{_BRANCH_NAME}))$",
               re.I),
    re.compile(rf"^(?:switch|change|go|move)\s+(?:back\s+)?(?:over\s+)?to\s+(?:the\s+)?branch\s+"
               rf"(?P<a>{_BRANCH_NAME})$", re.I),
    re.compile(rf"^(?:switch|change|go|move)\s+(?:back\s+)?to\s+(?:the\s+)?(?P<a>{_BRANCH_NAME})"
               r"\s+branch$", re.I),
    re.compile(r"^(?:switch|go)\s+(?:back\s+)?to\s+(?P<common>main|master|develop|dev|trunk)$",
               re.I),
    re.compile(rf"^check\s*out\s+(?:the\s+)?(?:branch\s+(?P<a>{_BRANCH_NAME})|(?P<b>"
               rf"{_BRANCH_NAME})\s+branch|(?P<common>main|master|develop|dev|trunk))$", re.I),
    re.compile(rf"^(?P<new>create|make|start|open|add|new)\s+(?:a\s+)?(?:new\s+)?(?:local\s+)?"
               rf"branch\s+(?:called\s+|named\s+)?(?P<a>{_BRANCH_NAME})(?:\s+(?:from|off)\s+\S+)?$",
               re.I),
    re.compile(r"^new\s+branch\s+(?P<a>\S+)$", re.I),
)  # fmt: skip


def _local_changes(text: str) -> tuple[str, dict[str, Any]] | None:
    if _PULL.match(text):
        return "git.pull", _values(text)
    for pattern, op in _STASH:
        if pattern.match(text):
            return "git.stash", _values(text, op=op)
    found = _REVERT.match(text)
    if found is not None:
        return "git.revert", _values(text, commit=found.group("sha") or "")
    for pattern in _SWITCH:
        found = pattern.match(text)
        if found is None:
            continue
        groups = found.groupdict()
        branch = groups.get("a") or groups.get("b") or groups.get("common")
        if not branch or branch.lower() in _NOT_A_BRANCH:
            return None
        create = bool(groups.get("create") or groups.get("new") or text.lower().startswith("new"))
        return "git.switch", _values(text, branch=branch, create=create)
    return None


_STATUS = re.compile(
    r"^(?:git\s+status|(?:repo|repository|git|branch)\s+status|status\s+of\s+(?:my|the|this)\s+"
    r"(?:repo|repository|branch|working\s+tree|local\s+changes|git\s+repo)|(?:what|which\s+files)"
    r"(?:'s|\s+is|\s+has|\s+have)?\s+(?:been\s+)?(?:changed?|modified)\s+in\s+(?:my|this|the)\s+"
    r"(?:repo|repository|project|working\s+tree|code|branch|checkout)|do\s+i\s+have\s+(?:any\s+)?"
    r"(?:uncommitted|unstaged|staged|local|unpushed|unsaved\s+git)\s+(?:changes|commits|work|files)"
    r"|(?:which|what)\s+branch\s+am\s+i\s+on|what(?:'s|\s+is)\s+my\s+current\s+branch|"
    # 2026-11-27 audit: "what files did i change" had reached text.diff_and_merge
    r"(?:what|which)\s+files\s+(?:did|have)\s+i\s+(?:changed?|modif(?:y|ied)|edit(?:ed)?|"
    r"touch(?:ed)?)(?:\s+(?:so\s+far|today|here|in\s+(?:my|this|the)\s+(?:repo|repository|"
    r"project|branch|code)))?$|what\s+have\s+i\s+changed(?:\s+so\s+far)?$|"
    r"(?:is|are|am)\s+(?:my|the|this|i)\s+(?:repo|repository|branch|working\s+tree|checkout|i)?"
    r"\s*(?:clean|dirty|behind|ahead|up\s+to\s+date|in\s+sync)(?:\s+(?:with|of)\s+(?:origin|"
    r"github|the\s+remote|remote|main|master))?|anything\s+(?:left\s+)?to\s+commit|"
    r"(?:what|anything)\s+(?:is\s+)?(?:not|un)\s*committed)\b.*$",
    re.I,
)
_DIFF = re.compile(
    r"^(?:git\s+diff(?P<gd>.*)|show\s+(?:me\s+)?(?:my|the)\s+(?:current\s+)?(?:git\s+)?diff(?P<sd>.*)"
    r"|show\s+(?:me\s+)?(?:the\s+|my\s+)?(?P<staged>staged|unstaged|uncommitted|local)\s+changes"
    r"(?P<sc>.*)|what\s+did\s+i\s+change\s+in\s+(?P<path>\S+)|(?:diff|compare)\s+(?:my\s+branch\s+|"
    rf"this\s+branch\s+)?(?:against|with|to)\s+(?P<against>{_BRANCH_NAME}))$",
    re.I,
)
_LOG = re.compile(
    r"^(?:git\s+log(?P<gl>.*)|(?:show|list|give)\s+(?:me\s+)?(?:the\s+|my\s+)?(?:last|latest|"
    r"recent|newest)\s+(?P<count>\d{1,3}\s+)?commits(?P<lc>.*)|(?:the\s+)?commit\s+history(?:\s+"
    r"(?:of|for)\s+(?P<path>\S+))?(?P<hc>.*)|what\s+did\s+i\s+commit\s+(?P<since>today|"
    r"yesterday|this\s+week)|(?:my\s+)?recent\s+commits(?P<rc>.*)"
    # 2026-11-27 audit: "show the git log", "show commit history", "what were the last 5 commits"
    r"|(?:show|list|give|display|print|get)\s+(?:me\s+)?(?:the\s+|my\s+)?(?:git\s+log|commit\s+"
    r"(?:history|log)|history\s+of\s+(?:the\s+)?commits)(?P<sc>.*)|what\s+(?:were|are)\s+(?:the|my)"
    r"\s+(?:last|latest|recent|newest)\s+(?P<count2>\d{1,3}\s+)?commits(?P<wc>.*))$",
    re.I,
)
_BRANCHES = re.compile(
    r"^(?:git\s+branch(?:es)?(?:\s+-a)?|(?:list|show)\s+(?:me\s+)?(?:all\s+)?(?:my|the|all)?\s*"
    r"(?:local\s+|remote\s+)?(?:git\s+)?branches(?:\s+(?:in|of|on)\s+.+)?|what\s+branches\s+(?:do\s+"
    r"i\s+have|are\s+there|exist))$",
    re.I,
)


def _local_reads(text: str) -> tuple[str, dict[str, Any]] | None:
    if _STATUS.match(text):
        return "git.status", _values(text)
    found = _DIFF.match(text)
    if found is not None:
        groups = found.groupdict()
        staged = (groups.get("staged") or "").lower() == "staged" or bool(
            re.search(r"--(?:staged|cached)\b", text)
        )
        path = groups.get("path")
        tail = " ".join(filter(None, (groups.get("gd"), groups.get("sd"), groups.get("sc"))))
        if path is None:
            in_path = re.search(r"\b(?:in|of|for|to)\s+(?P<p>[\w./\\-]+\.\w{1,8})\b", tail)
            path = in_path.group("p") if in_path else None
        return "git.diff", _values(text, staged=staged, path=path, against=groups.get("against"))
    found = _LOG.match(text)
    if found is not None:
        groups = found.groupdict()
        counted = groups.get("count") or groups.get("count2")
        count = int(counted) if counted else None
        since = groups.get("since")
        path = groups.get("path")
        if path is None:
            tail = " ".join(filter(None, (groups.get(k) for k in ("gl", "lc", "hc", "rc", "sc",
                                                                  "wc"))))  # fmt: skip
            in_path = re.search(r"\b(?:of|for|in|to)\s+(?P<p>[\w./\\-]+\.\w{1,8})\b", tail)
            path = in_path.group("p") if in_path else None
        return "git.log", _values(text, count=count, since=since.lower() if since else None,
                                  path=path)  # fmt: skip
    if _BRANCHES.match(text):
        return "git.branches", _values(text)
    return None


# ------------------------------------------------------------------ pull requests and issues
def _numbered(full: str) -> tuple[str, dict[str, Any]] | None:
    # the rules read the words without a trailing "on owner/name" (the repository is a value:
    # "checkout pr 12 on psf/requests", the browser extension's words); values from all of them
    text = _REPO_TAIL.sub("", full).strip() or full
    number, kind = _number(full)
    if number is None:
        return None
    item = r"(?:(?:the\s+)?(?:pr|pull\s+request|merge\s+request|issue|ticket|bug)\s*(?:number\s+)?#?\s*\d+|#\d+|https?://\S+)"  # noqa: E501 - one pattern, read whole
    # and one said right after the number ("label pr 135 on ada/tool as bug"): never a label's,
    # a title's or a comment's words (2026-11-27 audit); words after a colon are left alone
    text = re.sub(
        rf"(?P<item>{item})\s+(?:on|in|for|at)\s+(?:the\s+)?(?:repo(?:sitory)?\s+)?{_OWNER_NAME}"
        r"(?=[\s:,]|$)",
        r"\g<item>",
        text,
        count=1,
        flags=re.I,
    )
    low = text.lower()

    # merge
    found = re.match(rf"^(?P<how>squash\s+and\s+|squash\s+|rebase\s+and\s+|rebase\s+)?merge\s+"
                     rf"{item}(?P<rest>.*)$", text, re.I)  # fmt: skip
    if found is not None and kind != "issue":
        rest = found.group("rest").lower()
        how = (found.group("how") or "").lower()
        method = ("squash" if "squash" in how or re.search(r"\b(?:squash|squashing)\b", rest)
                  else "rebase" if "rebase" in how or re.search(r"\brebas", rest)
                  else "merge")  # fmt: skip
        delete = bool(
            re.search(r"\b(?:delete|remove)\s+(?:the\s+|its\s+)?(?:head\s+)?branch", rest)
        )
        return "gh.pr_merge", _values(full, number=number, method=method, delete_branch=delete)

    # a review
    found = re.match(rf"^(?:approve|lgtm)\s+{item}(?P<rest>.*)$", text, re.I)
    if found is not None and kind != "issue":
        body = _said(found.group("rest"), r"with\s+(?:the\s+)?comment|saying")
        return "gh.pr_review", _values(full, number=number, event="APPROVE", body=body)
    found = re.match(rf"^request\s+changes\s+(?:on|to|for)\s+{item}(?P<rest>.*)$", text, re.I)
    if found is not None and kind != "issue":
        body = _said(found.group("rest"), r"saying|because")
        return "gh.pr_review", _values(full, number=number, event="REQUEST_CHANGES", body=body)

    # ready, draft, title
    if re.match(rf"^(?:mark|make|set)\s+{item}\s+(?:as\s+)?ready(?:\s+for\s+review)?$", text, re.I):
        return "gh.pr_update", _values(full, number=number, ready="ready")
    if re.match(
        rf"^(?:convert|turn|mark|make|set)\s+{item}\s+(?:back\s+)?(?:in)?to\s+(?:a\s+)?draft"
        r"$|^(?:mark|make|set)\s+" + item + r"\s+(?:as\s+)?(?:a\s+)?draft$",
        text,
        re.I,
    ):
        return "gh.pr_update", _values(full, number=number, ready="draft")
    found = re.match(rf"^(?:rename|retitle)\s+{item}\s+(?:to|as)\s+(?P<t>.+)$|^change\s+the\s+title"
                     rf"\s+of\s+{item}\s+to\s+(?P<u>.+)$", text, re.I)  # fmt: skip
    if found is not None:
        title = _quoted(text) or _strip_tails(found.group("t") or found.group("u") or "")
        return "gh.pr_update", _values(full, number=number, title=title or None)

    # checkout
    if (
        re.match(
            rf"^(?:check\s*out|fetch|pull\s+down|switch\s+to)\s+{item}(?:\s+(?:locally|here|"
            r"on\s+my\s+machine|on\s+this\s+machine))?$",
            text,
            re.I,
        )
        and kind != "issue"
    ):
        return "gh.pr_checkout", _values(full, number=number)

    # summarize / review
    if (
        re.match(
            rf"^(?:summari[sz]e|review|explain|walk\s+me\s+through|go\s+over|look\s+over|"
            rf"give\s+me\s+a\s+summary\s+of|what\s+does)\s+{item}(?:\s+(?:do|change|for\s+me))?"
            rf"(?:\s+(?:on|in|for)\s+\S+)?$",
            text,
            re.I,
        )
        and kind != "issue"
    ):
        return "gh.pr_summarize", _values(full, number=number)

    # comment
    found = re.match(rf"^(?:comment|reply|respond|write|post|leave\s+a\s+comment)\s+(?:on|to|under|"
                     rf"in)\s+{item}(?P<rest>.*)$", text, re.I)  # fmt: skip
    if found is not None:
        body = _said(found.group("rest"), r"saying|that\s+says|with")
        return "gh.comment", _values(full, number=number, kind=kind or None, body=body)

    # close and reopen
    found = re.match(rf"^(?P<verb>close|reopen|re-open)\s+{item}(?P<rest>.*)$", text, re.I)
    if found is not None:
        state = "closed" if found.group("verb").lower() == "close" else "open"
        rest = found.group("rest").lower()
        reason = ("not_planned" if re.search(r"not\s+planned|won'?t\s+fix|wontfix|invalid", rest)
                  else "completed" if re.search(r"\b(?:completed|done|fixed|resolved)\b", rest)
                  else None)  # fmt: skip
        return "gh.set_state", _values(full, number=number, kind=kind or None, state=state,
                                       reason=reason)  # fmt: skip

    # labels
    found = re.match(rf"^(?:label|tag)\s+{item}\s+(?:as\s+|with\s+)?(?P<labels>.+)$", text, re.I)
    if found is not None:
        return "gh.labels", _values(full, number=number, labels=_labels(found.group("labels")),
                                    remove=False)  # fmt: skip
    found = re.match(rf"^(?P<verb>add|put|remove|take\s+off|drop)\s+(?:the\s+)?(?:labels?|tags?)\s+"
                     rf"(?P<labels>.+?)\s+(?:to|on|from|off)\s+{item}\s*$", text, re.I)  # fmt: skip
    if found is not None:
        remove = found.group("verb").lower() in ("remove", "take off", "drop")
        return "gh.labels", _values(full, number=number, labels=_labels(found.group("labels")),
                                    remove=remove)  # fmt: skip

    # assignees and reviewers
    found = re.match(rf"^assign\s+{item}\s+to\s+(?P<who>.+)$", text, re.I)
    if found is not None:
        return "gh.assign", _values(full, number=number, people=_people(found.group("who")),
                                    role="assignee")  # fmt: skip
    found = re.match(rf"^assign\s+(?P<who>.+?)\s+to\s+{item}$", text, re.I)
    if found is not None:
        return "gh.assign", _values(full, number=number, people=_people(found.group("who")),
                                    role="assignee")  # fmt: skip
    found = re.match(rf"^(?:ask|get)\s+(?P<who>.+?)\s+to\s+review\s+{item}$|^request\s+(?:a\s+)?"
                     rf"review\s+from\s+(?P<who2>.+?)\s+(?:on|for)\s+{item}$|^add\s+(?P<who3>.+?)"
                     rf"\s+as\s+(?:a\s+)?reviewers?\s+(?:on|to)\s+{item}$", text, re.I)  # fmt: skip
    if found is not None and kind != "issue":
        who = found.group("who") or found.group("who2") or found.group("who3")
        return "gh.assign", _values(full, number=number, people=_people(who), role="reviewer")

    # be told when it is green
    if re.match(rf"^(?:tell|let|notify|ping|alert)\s+me\s+(?:know\s+)?when\s+{item}\s+(?:is|goes|"
                r"turns|gets)\s+(?:green|passing|ready|through)|^(?:tell|let|notify|ping)\s+me\s+"
                rf"(?:know\s+)?when\s+(?:the\s+)?(?:checks|ci)\s+(?:on|for)\s+{item}\s+(?:pass|"
                r"finish|are\s+done|go\s+green)", text, re.I):  # fmt: skip
        return "gh.ci_watch", _values(full, number=number)

    # reading one
    reading = re.match(
        rf"^(?:(?:show|read|open|view|get|fetch|display|see|check)\s+(?:me\s+)?|(?:details|status|"
        rf"state)\s+(?:of|for|on)\s+|what(?:'s|\s+is)\s+(?:in\s+|the\s+status\s+of\s+|happening\s+"
        rf"(?:on|with)\s+)?|tell\s+me\s+about\s+|look\s+at\s+|is\s+|has\s+|did\s+)?{item}"
        r"(?:\s+(?:on|in|at|for)\s+\S+)?(?:\s+(?:about|ready\s+to\s+(?:be\s+)?merged?|ready|"
        r"mergeable|merged|approved|passing|green|done|closed|open|still\s+open|for\s+me))?"
        r"(?:\s+(?:on|in)\s+\S+)?$",
        text, re.I,
    )  # fmt: skip
    if reading is None:  # "can pr 9 be merged yet", "is pr 9 ok to merge"
        reading = re.match(rf"^(?:can|could|will)\s+{item}\s+be\s+merged(?:\s+(?:yet|now|today))?$"
                           rf"|^is\s+{item}\s+(?:ok|okay|good|safe)\s+to\s+merge(?:\s+(?:yet|now))?$",
                           text, re.I)  # fmt: skip
    if reading is not None:
        if kind == "issue":
            return "gh.issue_read", _values(full, number=number)
        if kind == "pr" or low.startswith(("http", "#")) or "pull" in low:
            return "gh.pr_read", _values(full, number=number)
        return "gh.pr_read", _values(full, number=number)  # "#12": GitHub reads either
    return None


_PR_CREATE = re.compile(
    r"^(?:open|create|raise|make|submit|send|start|file|put\s+up)\s+(?:a\s+|an\s+|the\s+)?(?:new\s+)?"
    # one pull request, a word of its own: "open pull requests on X" is a listing, "private" no PR
    r"(?P<draft>draft\s+)?(?:pr|pull\s+request)\b(?!s\b)(?P<rest>.*)$",
    re.I,
)


def _pr_create(text: str) -> tuple[str, dict[str, Any]] | None:
    found = _PR_CREATE.match(text)
    if found is None:
        return None
    rest = found.group("rest")
    if re.match(r"^\s*(?:template|description|review|department|team|office|agency|firm|"
                r"website|site|page|link|tab|campaign|manager|person|story|stunt)\b", rest,
                re.I):  # fmt: skip
        return None  # "open the pr department website" (2026-11-27 audit) is not a pull request
    title = _after(rest, r"titled|called|named|with\s+(?:the\s+)?title") if re.search(
        r"\b(?:titled|called|named|title)\b|['\"“]", rest, re.I) else _colon_text(rest)  # fmt: skip
    base = re.search(rf"\b(?:into|against|onto|to|targeting)\s+(?:the\s+)?(?P<b>{_BRANCH_NAME})"
                     r"(?:\s+branch)?\b", rest, re.I)  # fmt: skip
    base_name = base.group("b") if base else None
    if base_name and ("/" in base_name or base_name.lower() in ("github", "origin", "it")):
        base_name = None
    draft = bool(found.group("draft")) or bool(re.search(r"\bas\s+a\s+draft\b", rest, re.I))
    return "gh.pr_create", _values(text, title=title, draft=draft, base=base_name)


_ISSUE_CREATE = re.compile(
    r"^(?:open|create|file|raise|report|submit|log|add|make|write)\s+(?:a\s+|an\s+)?(?:new\s+)?"
    r"(?:github\s+)?(?P<kind>issue|bug(?:\s+report)?|feature\s+request)\b(?P<rest>.*)$",
    re.I,
)
_ISSUES = (
    (re.compile(r"^(?:show\s+|list\s+)?(?:me\s+)?(?:all\s+)?my\s+(?:open\s+)?(?:github\s+)?"
                r"issues$|^(?:show\s+|list\s+)?(?:me\s+)?(?:the\s+)?(?:open\s+)?(?:github\s+)?"
                r"issues\s+(?:assigned\s+to\s+me|i(?:'m|\s+am)\s+assigned(?:\s+to)?)"
                r"(?:\s+on\s+\S+)?$", re.I), "assigned"),
    (re.compile(r"^(?:show\s+|list\s+)?(?:me\s+)?(?:the\s+)?(?:github\s+)?issues\s+(?:i|that\s+"
                r"i)\s+(?:opened|created|filed|raised|wrote|reported)(?:\s+on\s+\S+)?$", re.I),
     "created"),
    (re.compile(r"^(?:show\s+|list\s+)?(?:me\s+)?(?:the\s+)?(?:github\s+)?issues\s+(?:that\s+)?"
                r"(?:mention(?:ing)?|tag(?:ging)?)\s+me$", re.I), "mentioned"),
    # 2026-11-27 audit: "do i have any issues assigned", "any issues on my repos"
    (re.compile(r"^(?:(?:show|list|any|get|what\s+are)\s+(?:me\s+)?)?(?:the\s+|all\s+(?:the\s+)?)?"
                r"(?:open\s+|new\s+)?(?:github\s+)?issues\s+(?:on|in|across|for)\s+(?:all\s+(?:of\s+)?)?"
                r"my\s+(?:github\s+)?(?:repos?|repositories|projects)$", re.I), "owned"),
    (re.compile(r"^(?:do\s+i\s+have|have\s+i\s+got|are\s+there|is\s+there|any)\s+(?:any\s+)?"
                r"(?:open\s+|new\s+)?(?:github\s+)?issues?(?:\s+(?:assigned(?:\s+to\s+me)?|for\s+me|"
                r"on\s+(?:me|my\s+plate)|to\s+(?:fix|work\s+on|do)))?(?:\s+on\s+github)?$", re.I),
     "assigned"),
    (re.compile(rf"^(?:(?:show|list|what\s+are|get)\s+(?:me\s+)?)?(?:the\s+|all\s+(?:the\s+)?)?"
                rf"(?:open\s+|new\s+|recent\s+|closed\s+)?(?:(?P<label>[\w-]+)\s+)?issues\s+(?:on|in|"
                rf"for|of)\s+{_OWNER_NAME}(?:\s+(?:labell?ed|tagged|with\s+(?:the\s+)?label)\s+"
                r"(?P<label2>[\w-]+))?$", re.I), "repo"),
    (re.compile(r"^(?:(?:show|list)\s+(?:me\s+)?)?(?:the\s+)?(?:open\s+)?issues\s+(?:labell?ed|tagged|"
                r"with\s+(?:the\s+)?label)\s+(?P<label2>[\w-]+)(?:\s+on\s+\S+)?$", re.I), "repo"),
    (re.compile(r"^(?:(?:show|list)\s+(?:me\s+)?)?(?:the\s+)?(?:open\s+)?issues(?:\s+(?:here|in\s+"
                r"this\s+repo|on\s+this\s+repo))?$", re.I), "repo"),
)  # fmt: skip
_SEARCH = re.compile(
    r"^search\s+(?:on\s+)?(?:github(?:'s)?\s+)?(?P<what>issues|pull\s+requests|prs|code|the\s+code"
    r"|repos?|repositories)?\s*(?:on\s+github|in\s+github)?\s*(?:(?:on|in|of)\s+(?P<repo>"
    rf"{_OWNER_NAME})\s+)?for\s+(?P<q>.+)$",
    re.I,
)


def _issues(text: str) -> tuple[str, dict[str, Any]] | None:
    found = _ISSUE_CREATE.match(text)
    if found is not None:
        rest = found.group("rest")
        title = _said(rest, r"titled|called|named|saying|that\s+says|about")
        if title is None and _repo(text) is None:
            return None  # "open an issue of the magazine"
        if title is not None and re.match(rf"^\s*(?:on|in|for)\s+{_OWNER_NAME}\s*$", title, re.I):
            title = None
        if title is not None and re.fullmatch(
            rf"(?:the\s+)?(?:repo\s+)?{_OWNER_NAME}", title, re.I
        ):
            title = None
        labels = (
            ["bug"]
            if found.group("kind").lower().startswith("bug")
            else (["enhancement"] if found.group("kind").lower().startswith("feature") else None)
        )
        return "gh.issue_create", _values(text, title=title, labels=labels)
    for pattern, scope in _ISSUES:
        found = pattern.match(text)
        if found is not None:
            groups = found.groupdict()
            label = groups.get("label2") or groups.get("label")
            if label and label.lower() in ("open", "new", "recent", "closed", "the", "all", "my"):
                label = None
            return "gh.issues", _values(text, scope=scope, labels=[label] if label else None)
    found = _SEARCH.match(text)
    if found is not None:
        what = (found.group("what") or "").lower()
        if not what or what in ("repo", "repos", "repositories"):
            return None  # gh.search_repos keeps repository searches ("search github for X")
        kind = ("code" if "code" in what else "prs" if what in ("pull requests", "prs")
                else "issues")  # fmt: skip
        query = _quoted(found.group("q")) or _strip_tails(found.group("q"))
        return "gh.search", _values(text, kind=kind, query=query)
    return None


# ------------------------------------------------------------------ Actions
_CI = r"(?:ci|github\s+actions|actions|workflows?|pipelines?|checks|builds?|jobs?|runs?)"
_CI_LOGS = re.compile(
    rf"^(?:(?:show|get|give|read|open|fetch)\s+(?:me\s+)?(?:the\s+)?(?:failed\s+|failing\s+)?"
    rf"(?:{_CI}|test)(?:'s)?\s+logs?\b.*|(?:the\s+)?(?:ci|build|job|workflow|actions)\s+logs?\b.*|"
    rf"(?:show|give|get|tell)\s+(?:me\s+)?(?:the\s+)?(?:error|errors|failure|log|logs|output)\s+"
    rf"(?:from|of|in|for)\s+(?:the\s+)?(?:failed\s+|failing\s+|last\s+|latest\s+)?(?:{_CI}|tests?"
    r"\s+run)\b.*)$",
    re.I,
)
_CI_RERUN = re.compile(
    rf"^(?:re-?run|retry|restart|re-?trigger|kick\s+off\s+again)\s+(?:the\s+)?(?P<failed>failed\s+|"
    rf"failing\s+)?(?:{_CI}|tests?\s+on\s+\S+)(?:\s+(?:jobs?|runs?))?(?:\s+(?:on|for|in)\s+\S+)?$",
    re.I,
)
_CI_CANCEL = re.compile(
    r"^(?:cancel|stop|abort|kill)\s+(?:the\s+)?(?:running\s+|current\s+|latest\s+|in-progress\s+)?"
    r"(?:ci|github\s+actions|actions|workflow|pipeline|checks|build)(?:\s+runs?)?(?:\s+(?:on|for|"
    r"in)\s+\S+)?$",
    re.I,
)
_WORKFLOWS = re.compile(
    rf"^(?:(?:list|show)\s+(?:me\s+)?(?:the\s+|all\s+(?:the\s+)?)?(?:github\s+)?(?:actions\s+)?"
    rf"workflows|what\s+workflows\s+(?:does|do|are)\b.*|(?:the\s+)?workflows)(?:\s+(?:on|of|in|for)"
    rf"\s+(?:{_OWNER_NAME}|this\s+repo|my\s+repo))?$",
    re.I,
)
_WORKFLOW_RUN = re.compile(
    r"^(?:run|trigger|start|dispatch|kick\s+off|launch)\s+(?:the\s+)?(?P<w>[\w.-]{1,60})\s+"
    r"workflow(?P<rest>.*)$|^(?:run|trigger|start|dispatch)\s+(?:the\s+)?workflow\s+(?:called\s+|"
    r"named\s+)?(?P<w2>[\w.-]{1,60})(?P<rest2>.*)$",
    re.I,
)


def _actions(text: str) -> tuple[str, dict[str, Any]] | None:
    if _CI_LOGS.match(text):
        return "gh.ci_logs", _values(text)
    found = _CI_RERUN.match(text)
    if found is not None:
        failed = bool(found.group("failed")) or bool(re.search(r"\bfailed\b", text, re.I))
        return "gh.ci_rerun", _values(text, failed_only=failed)
    if _CI_CANCEL.match(text):
        return "gh.ci_cancel", _values(text)
    if _WORKFLOWS.match(text):
        return "gh.workflows", _values(text)
    found = _WORKFLOW_RUN.match(text)
    if found is not None:
        workflow = found.group("w") or found.group("w2")
        if workflow.lower() in ("a", "the", "my", "this", "new"):
            return None
        ref = ghwords.branch(text)
        return "gh.workflow_run", _values(text, workflow=workflow, ref=ref)
    return None


# ------------------------------------------------------------------ repositories
_REPO_CREATE = re.compile(
    r"^(?:(?:create|make|start|set\s+up|init(?:ialise|ialize)?)\s+(?:a\s+)?(?:new\s+)?(?P<vis>"
    r"private\s+|public\s+)?(?:github\s+)?repo(?:sitory)?(?:\s+on\s+github)?(?:\s+(?:for|from|of)\s+"
    r"(?:this|my|the)\s+(?:project|folder|code|repo|work))?|(?:publish|put|upload|push)\s+(?:this|my|"
    r"the)\s+(?:project|folder|code|repo(?:sitory)?)\s+(?:to|on)\s+github)(?P<rest>.*)$",
    re.I,
)
_FORK = re.compile(rf"^fork\s+(?:the\s+)?(?:repo(?:sitory)?\s+)?(?:{_OWNER_NAME}|https?://\S+)"
                   r"(?:\s+(?:on\s+github|to\s+my\s+account|for\s+me))?$", re.I)  # fmt: skip
_STAR = re.compile(rf"^(?P<un>un-?)?star\s+(?:the\s+)?(?:repo(?:sitory)?\s+)?(?:{_OWNER_NAME}|"
                   r"https?://\S+)(?:\s+on\s+github)?$", re.I)  # fmt: skip
_BRANCH_DELETE = re.compile(
    rf"^(?:delete|remove)\s+(?:the\s+)?(?:remote\s+branch\s+(?P<a>{_BRANCH_NAME})|branch\s+"
    rf"(?P<b>{_BRANCH_NAME})\s+(?:on|from)\s+(?:github|origin|the\s+remote)|(?P<c>{_BRANCH_NAME})"
    r"\s+branch\s+(?:on|from)\s+(?:github|origin|the\s+remote))(?:\s+(?:on|of|in)\s+\S+)?$",
    re.I,
)
_RELEASE = re.compile(
    r"^(?P<verb>create|make|cut|draft|publish|tag|prepare|do|ship)\s+(?:a\s+|the\s+)?(?:new\s+)?"
    r"(?:draft\s+)?(?P<pre>pre-?release|release)\s+(?:called\s+|named\s+)?(?P<tag>v?\d+(?:\.\d+){0,3}"
    r"(?:-[\w.]+)?)(?P<rest>.*)$",
    re.I,
)
_GIST = re.compile(r"^(?:create|make|share|post|save)\s+(?:a\s+|it\s+as\s+a\s+)?(?P<vis>secret\s+|"
                   r"public\s+|private\s+)?gist\b(?P<rest>.*)$", re.I)  # fmt: skip
_INBOX = re.compile(
    r"^(?:what(?:'s|\s+is)\s+(?:happening|new|going\s+on)\s+(?:on|in)\s+(?:my\s+)?github(?:\s+for\s+"
    r"me)?|(?:show\s+|check\s+)?(?:me\s+)?my\s+github\s+(?:notifications|inbox|activity|updates)|"
    r"(?:any|anything)\s+(?:new\s+)?(?:on|from)\s+github\s+for\s+me|(?:any|show|check)\s+(?:new\s+)?"
    r"(?:my\s+)?github\s+(?:notifications|updates|activity)(?:\s+for\s+me)?|github\s+(?:notifications|inbox|"
    r"updates)(?:\s+for\s+me)?|what\s+needs\s+my\s+attention\s+on\s+github|catch\s+me\s+up\s+on\s+"
    r"github)$",
    re.I,
)
_ALERTS = re.compile(r"^(?:show\s+|list\s+|any\s+)?(?:me\s+)?(?:the\s+)?(?:open\s+)?(?:dependabot|"
                     r"security|vulnerability|code\s+scanning|secret\s+scanning)\s+alerts\b.*$",
                     re.I)  # fmt: skip


# The owner's own repositories (2026-11-27 audit: "show my repos" found nothing, "list my
# repositories" ran a public search of GitHub)
_MY_REPOS = re.compile(
    r"^(?:(?:show|list|get|give|display)\s+(?:me\s+)?)?(?:all\s+(?:of\s+)?)?my\s+(?:github\s+)?"
    r"(?:repos|repositories)(?:\s+on\s+github)?$|^what\s+(?:repos|repositories)\s+do\s+i\s+have"
    r"(?:\s+on\s+github)?$|^how\s+many\s+(?:repos|repositories)\s+do\s+i\s+have(?:\s+on\s+github)?$"
    r"|^(?:which|what)\s+(?:of\s+)?my\s+(?:repos|repositories)\s+(?:did\s+i\s+push\s+to\s+(?:lately|"
    r"recently)|are\s+(?:active|recent))$",
    re.I,
)


def _repositories(text: str) -> tuple[str, dict[str, Any]] | None:
    if _MY_REPOS.match(text):
        return "gh.repos", _values(text)
    found = _REPO_CREATE.match(text)
    if found is not None:
        rest = found.group("rest") or ""
        visibility = (found.group("vis") or "") + rest
        public = bool(re.search(r"\bpublic\b", visibility, re.I))
        name = re.search(r"\b(?:called|named)\s+(?P<n>[\w.-]{1,100})", rest, re.I)
        return "gh.repo_create", _values(text, private=not public,
                                         name=name.group("n") if name else None)  # fmt: skip
    if _FORK.match(text):
        return "gh.fork", _values(text)
    found = _STAR.match(text)
    if found is not None:
        return "gh.star", _values(text, undo=bool(found.group("un")))
    found = _BRANCH_DELETE.match(text)
    if found is not None:
        branch = found.group("a") or found.group("b") or found.group("c")
        if branch.lower() in _NOT_A_BRANCH:
            return None
        return "gh.branch_delete", _values(text, branch=branch)
    found = _RELEASE.match(text)
    if found is not None:
        verb = found.group("verb").lower()
        rest = found.group("rest") or ""
        title = _after(rest, r"titled|called|named") if re.search(
            r"\b(?:titled|called|named)\b|['\"“]", rest, re.I) else None  # fmt: skip
        return "gh.release_create", _values(
            text, tag=found.group("tag"), title=title, draft=verb != "publish",
            prerelease=found.group("pre").lower().startswith("pre"),
        )  # fmt: skip
    found = _GIST.match(text)
    if found is not None:
        return "gh.gist_create", _values(text, public=bool(re.search(r"\bpublic\b", text, re.I)))
    if _INBOX.match(text):
        return "gh.inbox", _values(text)
    if _ALERTS.match(text):
        return "gh.security_alerts", _values(text)
    return None


# ------------------------------------------------------------------ the existing tools
_PLAIN_CI = re.compile(
    r"^(?:(?:check|show|get)\s+(?:me\s+)?(?:the\s+)?(?:ci|github\s+actions|checks)(?:\s+status)?|"
    r"(?:ci|github\s+actions)\s+status|(?:how(?:'s|\s+is|\s+are)\s+(?:the\s+)?(?:ci|checks|github\s+"
    r"actions)(?:\s+doing)?)|(?:the\s+)?(?:ci|checks)\s+(?:on|for|of)\s+\S+|(?:is|are)\s+(?:the\s+|"
    # 2026-11-27 audit: "is my build green", "are my builds passing", "... on all my repos"
    r"my\s+|all\s+(?:of\s+)?my\s+)?(?:ci|builds?|checks)\s+(?:green|red|passing|failing|broken|"
    r"ok|good))(?:\s+(?:on|for|in|of|across)\s+(?:all\s+(?:of\s+)?)?(?:my\s+)?\S+)?$",
    re.I,
)
_PLAIN_PRS = re.compile(
    r"^(?:(?:show|list|get)\s+(?:me\s+)?(?:the\s+|all\s+(?:the\s+)?)?(?:open\s+)?(?:prs|pull\s+"
    r"requests)|(?:open\s+)?(?:prs|pull\s+requests))(?:\s+(?:here|on\s+this\s+repo|in\s+this\s+repo"
    rf"|(?:on|in|for|of)\s+{_OWNER_NAME}))?$",
    re.I,
)


def _existing(text: str) -> tuple[str, dict[str, Any]] | None:
    if ghwords.ci_watch_asked(text):
        return "gh.ci_watch", _values(text)
    if ghwords.ci_asked(text) or _PLAIN_CI.match(text):
        return "gh.ci_status", _values(text, branch=ghwords.branch(text))
    notes = ghwords.notes_asked(text)
    if notes:
        return "gh.release_notes", _values(text, tag=ghwords.tag(text))
    if re.match(r"^(?:what|how)\s+(?:a|an)\b", text, re.I):
        return None  # "what a pull request does": about pull requests, never a listing of them
    if ghwords.prs_asked(text) or _PLAIN_PRS.match(text):
        return "gh.pull_requests", _values(text, scope=ghwords.pr_scope(text))
    return None


# ------------------------------------------------------------------ what the owner did
# 2026-11-27: "how many commits i did today and how many pr's i merged on github" listed open pull
# requests. Counting what the owner did is gh.activity's; "how many prs are open" stays a listing.
_ACTIVITY = re.compile(
    r"^(?:how\s+many\s+(?P<what>commits?|contributions?|pr'?s|pull\s+requests?)\b(?P<rest>.*)"
    r"|(?:show\s+|what(?:'s|\s+is|\s+was)\s+|give\s+me\s+)?(?:me\s+)?my\s+(?:github\s+)?(?:activity|"
    r"contributions|commit\s+count|stats|statistics|streak)\b.*"
    # ("what did i commit today" is the local log's, git.log)
    r"|what\s+did\s+i\s+(?:do|ship|push|merge|work\s+on)\b.*\b(?:today|yesterday|week|"
    r"month|year|days)\b.*"
    r"|how\s+(?:active|productive)\s+(?:was|have|am|did)\s+i\b.*)$",
    re.I,
)
_DONE_BY_ME = re.compile(
    r"\b(?:merged?|opened|created|raised|shipped|landed|did\s+i|have\s+i|i\s+(?:merged|opened|"
    r"made|created|raised|did|have))\b",
    re.I,
)


def _activity(text: str) -> tuple[str, dict[str, Any]] | None:
    found = _ACTIVITY.match(text)
    if found is None:
        return None
    what = (found.group("what") or "").lower()
    rest = found.group("rest") or ""
    other = re.search(r"\b(?:does|do|has|had)\s+(?!i\b)\w", rest) or re.search(
        rf"\b{_OWNER_NAME}\b", rest
    )
    if what and other and not _DONE_BY_ME.search(rest):
        return None  # "how many commits does flask have": someone else's, not the owner's
    if what and not what.startswith(("commit", "contribution")) and not _DONE_BY_ME.search(rest):
        return None  # "how many prs are open on X": a listing, gh.pull_requests'
    return "gh.activity", _values(text)


# ------------------------------------------------------------------ the grammar
_BODY_TAKERS = frozenset({"gh.comment", "gh.issue_create", "gh.pr_create", "gh.pr_review",
                          "git.commit", "gh.release_create"})  # fmt: skip


def _single(words: str) -> tuple[str, dict[str, Any]] | None:
    if not words or len(words) > 1500:
        return None
    if _QUESTION.match(words) and _number(words)[0] is None:
        return None  # a question about git itself; "explain pr 7" is about that one
    for reader in (_activity, _composites, _commit, _push, _local_changes, _numbered, _pr_create,
                   _issues, _actions, _repositories, _existing, _local_reads):  # fmt: skip
        found = reader(words)
        if found is not None:
            return found
    return None


def parse(text: str) -> tuple[str, dict[str, Any]] | None:
    """The one git or GitHub capability the words ask for, and its values; or None."""
    raw = (text or "").strip()
    if not raw:
        return None
    head, newline, rest = raw.partition("\n")
    if newline:
        body = rest.strip()
        found = _single(_clean(head.rstrip(":").strip() + ":"))
        if found is None or found[0] not in _BODY_TAKERS or not body or len(body) > 20_000:
            return None
        name = "message" if found[0] == "git.commit" else "body"
        values = dict(found[1])
        values[name] = body
        return found[0], values
    return _single(_clean(raw))


def capability(text: str) -> str | None:
    found = parse(text)
    return found[0] if found else None


# Every capability the grammar names, and the reader that gates its trigger
# (``capabilities.spec.TRIGGER_GATES``, ``parameters.found_by``): "<id>_in_request", dots as "_".
CAPABILITIES = (
    "git.status", "git.diff", "git.log", "git.branches", "git.commit", "git.commit_and_push",
    "git.ship", "git.push", "git.pull", "git.switch", "git.stash", "git.revert",
    "gh.pr_create", "gh.pr_read", "gh.pr_summarize", "gh.pr_merge", "gh.pr_review",
    "gh.pr_update", "gh.pr_checkout", "gh.comment", "gh.set_state", "gh.labels", "gh.assign",
    "gh.issues", "gh.issue_read", "gh.issue_create", "gh.search", "gh.ci_logs", "gh.ci_rerun",
    "gh.ci_cancel", "gh.workflows", "gh.workflow_run", "gh.repo_create", "gh.fork", "gh.star",
    "gh.branch_delete", "gh.release_create", "gh.gist_create", "gh.inbox", "gh.security_alerts",
    "gh.ci_status", "gh.ci_watch", "gh.pull_requests", "gh.release_notes", "gh.repos",
    "gh.activity",
)  # fmt: skip
GATES = {f"{name.replace('.', '_')}_in_request": name for name in CAPABILITIES}


# and names that look like files: a release's tag ("v9.9.9") and a branch's ("release/1.2")
_SAID_KEYS = ("message", "title", "body", "query", "tag", "branch")


def without_said(text: str) -> str:
    """``text`` with the person's own words taken out (a message, a title, a comment, a search),
    quotes and all, so that no reader of paths takes them for a file."""
    found = parse(text)
    if found is None:
        return text
    out = text
    for key in _SAID_KEYS:
        value = found[1].get(key)
        if not isinstance(value, str) or not value:
            continue
        for quoted in (f"'{value}'", f'"{value}"', f"“{value}”", f"‘{value}’",
                       value):  # fmt: skip
            if quoted in out:
                out = out.replace(quoted, " ", 1)
                break
    return out


# What to say, by group: `vesper github help`, the page's Help and the VS Code extension show it.
# A test holds every phrase to this grammar, so the help never promises words vesper cannot read.
PHRASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Your repository, on this machine", (
        "git status", "show my diff", "show the staged changes", "show the last 5 commits",
        "list my branches", "commit my changes as 'fix the parser'",
        "commit readme.md as 'update the readme'", "switch to branch dev",
        "create a branch called fix-login", "stash my changes", "pop my stash",
        "pull the latest changes", "revert the last commit", "what files did i change",
        "show the git log", "undo my last commit",
    )),
    ("Sending it to GitHub", (
        "push my branch", "commit and push my changes", "commit, push and open a pull request",
        "put this project on github",
    )),
    ("Pull requests", (
        "open a pull request", "open a draft pr titled 'Try caching'", "show pr 12",
        "is pr 12 ready to merge", "summarize pr 12", "merge pr 12",
        "squash and merge pr 12 and delete the branch", "approve pr 12",
        "request changes on pr 12: please add tests", "mark pr 12 as ready for review",
        "rename pr 12 to 'Faster search'", "checkout pr 12", "comment on pr 12: looks good",
        "ask ada to review pr 12", "close pr 12", "show my open prs",
        "what's waiting for my review", "open pull requests on pallets/flask",
        "do i have any prs to merge", "any pull requests on my repos", "prs waiting for me",
    )),
    ("Issues", (
        "my issues", "open issues on pallets/flask", "show issue 7",
        "open an issue on ada/tool: the parser crashes on empty input", "file a bug: login fails",
        "comment on issue 7: fixed in v2", "label issue 7 as bug", "assign me to issue 7",
        "close issue 7 as not planned", "reopen issue 7", "search github issues for memory leak",
        "any issues on my repos", "do i have any issues assigned",
    )),
    ("CI and Actions", (
        "check ci", "is ci green on all my repos", "is my build green", "why did ci fail",
        "show the ci logs", "rerun the failed ci jobs",
        "cancel the running ci", "tell me when ci finishes", "tell me when pr 12 is green",
        "list the workflows", "run the deploy workflow",
    )),
    ("Repositories, releases and more", (
        "show my repos", "how many commits did i make today",
        "how many prs did i merge this week", "my github activity this month",
        "fork pallets/flask", "star pallets/flask",
        "delete the remote branch old-ui",
        "create a release v1.2.0", "publish release v1.2.0", "release notes for pallets/flask",
        "make a gist of D:\\code\\snippet.py", "what's happening on github",
        "dependabot alerts on ada/tool",
    )),
)  # fmt: skip
