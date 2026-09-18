"""Side-effect classification: what carrying out a request could change (plan section 22).

Rules only. The plan's calibrated head is deferred until real labelled data exists: the
imported history holds questions to an assistant that could not act, so it contains
almost no mutation requests to learn from (documents/side-effect-classifier.md).

Two guarantees hold while the numbers behind this module are thin:

- **The rules can only raise a level, never lower it.** The effective level is the
  higher of the matched capability's declared ``side_effects`` and the level the
  request's own words imply. A request can never make a capability look safer than
  its spec says it is.
- **When the rules are unsure, the higher level wins.** Every rule that fires counts,
  and the highest one is the prediction. Negation is not parsed ("don't delete
  anything" still reads as a delete) and a question is not told apart from an
  instruction ("how do I delete a branch" still reads as a delete). Over-classifying
  costs one keystroke at the confirmation gate; under-classifying costs a file.

The rules were written from the level definitions and checked for over-firing against
the train half of a labelled sample of real requests. They were frozen and committed
before the held-out half was read. Change them only with a new measurement.

Results carry rule kinds, never the matched text: a request can hold a pasted secret.
"""

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from vesper.core.enums import SideEffectLevel

_ORDER = tuple(SideEffectLevel)  # NONE < FILESYSTEM_READ < NETWORK < ... < IRREVERSIBLE


def rank(level: SideEffectLevel) -> int:
    return _ORDER.index(level)


def highest(*levels: SideEffectLevel | None) -> SideEffectLevel:
    """The most dangerous of ``levels``; NONE when there are none."""
    present = [level for level in levels if level is not None]
    return max(present, key=rank, default=SideEffectLevel.NONE)


@dataclass(frozen=True, slots=True)
class _Rule:
    kind: str
    level: SideEffectLevel
    pattern: re.Pattern[str]


def _rule(kind: str, level: SideEffectLevel, *alternatives: str) -> _Rule:
    return _Rule(kind, level, re.compile("|".join(alternatives), re.IGNORECASE))


_I = SideEffectLevel.IRREVERSIBLE
_A = SideEffectLevel.APP_STATE
_W = SideEffectLevel.FILESYSTEM_WRITE
_N = SideEffectLevel.NETWORK
_R = SideEffectLevel.FILESYSTEM_READ

_EXTENSIONS = (
    r"pdf|docx?|odt|rtf|xlsx?|xlsm|ods|csv|tsv|txt|md|pptx?|odp|json|ya?ml|toml|ini|cfg|"
    r"py|ipynb|js|ts|java|cpp|c|h|cs|go|rs|rb|php|sql|sh|ps1|bat|html?|css|xml|log|"
    r"zip|tar|gz|7z|rar|png|jpe?g|gif|bmp|tiff?|webp|svg|mp3|mp4|wav|mkv|avi|mov|exe|msi"
)

RULES: tuple[_Rule, ...] = (
    # ------------------------------------------------------------ IRREVERSIBLE
    # Destroying something. Plain "delete" is here even though vesper deletes through
    # the Recycle Bin: the request asks for destruction, and deletes always confirm.
    _rule(
        "delete", _I,
        r"\bdelet(?:e|es|ed|ing|ion)\b", r"\beras(?:e|es|ed|ing|ure)\b",
        r"\bwip(?:e|es|ed|ing)\b", r"\bpurg(?:e|es|ed|ing)\b", r"\bdestroy\w*",
        r"\bshred\w*", r"\bnuk(?:e|es|ed|ing)\b", r"\bobliterat\w*",
        r"\btrash(?:es|ed|ing)?\b", r"\brecycl\w*", r"\bunlink\w*", r"\bde-?dup\w*",
    ),
    _rule(
        "remove", _I,
        r"\bremov(?:e|es|ed|ing|al)\b", r"\bget(?:ting)? rid of\b",
        r"\bclean(?:s|ed|ing)?[- ]?(?:up|out)\b", r"\bfree(?:s|d|ing)? up\b",
        r"\bclear(?:s|ed|ing)? (?:out|up|all|away|the|my|every)\b",
        r"\bempty(?:ing)? (?:the |my |this |that )?(?:trash|recycle|bin|folder|directory|cache|"
        r"downloads|desktop|temp)",
        r"\bmake (?:some |more )?(?:space|room)\b",
    ),
    # Overwriting. "replace" counts even for text: in a request about a file it means
    # writing over the file in place.
    _rule(
        "overwrite", _I,
        r"\bover-?writ\w*", r"\b(?:save|write|copy)(?:s|d|ing)? over\b",
        r"\bin[- ]place\b", r"\breplac(?:e|es|ed|ing|ement)\b",
    ),
    _rule(
        "permanent", _I,
        r"\bpermanent(?:ly)?\b", r"\bfor good\b",
        r"\bwithout (?:a |any |taking a )?(?:backup|back-up|copy|trash|recycl)",
        r"\bskip(?:ping)? (?:the )?(?:recycle bin|trash)", r"\bshift\s*\+?\s*del",
    ),
    # Anything that leaves the machine and cannot be called back.
    _rule(
        "send", _I,
        r"\bsend(?:s|ing)?\b", r"\bsent\b",
        r"\bforward(?:s|ed|ing)? (?:it|this|that|them|the|to)\b",
        r"\brepl(?:y|ies|ied|ying) to\b",
        r"\be-?mail(?:s|ed|ing)? (?:it|this|that|them|the|him|her|my|to)\b",
        r"\bmail (?:it|this|that|them) to\b",
        r"\bshar(?:e|es|ed|ing) (?:it |this |that |them |the \w+ |my \w+ )?with\b",
    ),
    _rule(
        "publish", _I,
        r"\bpublish\w*", r"\bpost(?:s|ed|ing)? (?:it |this |that |them )?(?:on|to|in)\b",
        r"\btweet\w*", r"\bupload\w*", r"\bdeploy\w*",
        r"\breleas(?:e|es|ing) (?:it|this|the|a|v?\d)",
    ),
    _rule(
        "push", _I,
        r"\bpush(?:es|ed|ing)?\b", r"\breset\s+--hard\b",
        r"\bgit\s+(?:clean|rebase|filter-branch)\b",
    ),
    # Changes to the machine that are shell commands in all but name.
    _rule(
        "install", _I,
        r"\b(?:un|re)?install(?:s|ed|ing|ation|er)?\b", r"\bupgrad(?:e|es|ed|ing)\b",
        r"\bdowngrad\w*", r"\bnpm\s+i\b",
    ),
    _rule(
        "process", _I,
        r"\bkill(?:s|ed|ing)?\b", r"\bterminat(?:e|es|ed|ing)\b", r"\bend (?:the )?task\b",
        r"\bshut(?:s|ting)?[- ]?down\b", r"\breboot\w*", r"\brestart(?:s|ed|ing)?\b",
        r"\blog(?:ging)? (?:off|out)\b", r"\bhibernat\w*", r"\btaskkill\b", r"\bStop-Process\b",
    ),
    _rule(
        "system", _I,
        r"\bformat(?:ting)? (?:the |my |a |this )?"
        r"(?:drive|disk|partition|usb|pen ?drive|ssd|hdd|[a-z]:)",
        r"\bregistry\b", r"\bregedit\b", r"\bsetx\b", r"\bchmod\b", r"\bchown\b",
        r"\b(?:set|chang|edit|add|updat|append|modif)\w*\b[^.\n]{0,40}?\b"
        r"(?:path|environment variables?|env(?:ironment)? vars?|system variables?)\b",
        r"\bdisabl\w* (?:the |my )?(?:firewall|defender|antivirus|uac|updates?)\b",
        r"\bSet-ItemProperty\b", r"\bSet-ExecutionPolicy\b",
    ),
    # Running something: the effect is whatever it does.
    _rule(
        "execute", _I,
        r"\bexecut(?:e|es|ed|ing)\b",
        r"\brun(?:s|ning)? (?:this|that|these|those|it|them|the (?:following|command|commands|"
        r"script|code|file|program|tests?)|my (?:script|code|file|program))\b",
        r"(?:^|[\s`'\"(;&|>])(?:rm|del|rmdir|rd|erase|mkfs|dd|shutdown)\s+[-/]?\w",
        r"\bRemove-Item\b",
    ),
    _rule(
        "database", _I,
        r"\b(?:drop|truncate)\s+(?:table|database|schema|index|view)\b", r"\bdelete\s+from\b",
        r"\bupdate\s+\w+\s+set\b", r"\balter\s+table\b",
    ),
    _rule(
        "payment", _I,
        r"\bpa(?:y|ys|ying|id)\b", r"\btransfer(?:s|red|ring)? (?:money|funds|the money|\d)",
        r"\bbuy(?:s|ing)?\b", r"\bpurchas\w*", r"\bplace (?:an |the )?order\b",
        r"\b(?:un)?subscrib(?:e|es|ed|ing)\b",
    ),
    _rule(
        "account", _I,
        r"\bchang\w* (?:my |the )?password\b",
        r"\baccept (?:the |this )?(?:invite|invitation|request)\b",
    ),
    # ------------------------------------------------------------ APP_STATE
    _rule(
        "open_app", _A,
        r"\bopen(?:s|ed|ing)?\b(?![- ]?source)", r"\blaunch\w*",
        r"\bstart(?:s|ed|ing)? (?:up )?(?:the |my |a )?(?:app|application|program|browser|chrome|"
        r"edge|firefox|excel|word|notepad|vs ?code|terminal|jupyter|server|service)",
        r"\bclos(?:e|es|ed|ing) (?:the |my |all |this |every )?(?:apps?|applications?|programs?|"
        r"windows?|tabs?|browser|chrome|excel|word|terminals?)\b",
        r"\bquit\b", r"\bminimi[sz]\w*", r"\bmaximi[sz]\w*", r"\bswitch to\b",
    ),
    _rule(
        "in_app", _A,
        r"\b(?:in|into|with|using) (?:ms |microsoft )?"
        r"(?:word|excel|powerpoint|notepad\+*|chrome|edge|"
        r"firefox|vs ?code|file explorer|explorer|outlook|photoshop|spotify|file manager)\b",
    ),
    _rule(
        "system_state", _A,
        r"\b(?:de)?activat(?:e|es|ed|ing)\b", r"\bclipboard\b",
        r"\bpaste (?:it |this )?(?:into|in)\b",
        r"\b(?:un)?mute\b", r"\bvolume\b", r"\bbrightness\b", r"\bwallpaper\b",
        r"\bremind\w*", r"\bschedul\w*", r"\balarm\b", r"\bnotif(?:y|ies|ication)\w*",
    ),
    # ------------------------------------------------------------ FILESYSTEM_WRITE
    _rule(
        "move", _W,
        r"\bmov(?:e|es|ed|ing)\b", r"\brenam\w*", r"\bcop(?:y|ies|ied|ying)\b",
        r"\bduplicat\w*",
    ),
    _rule(
        "organise", _W,
        r"\borgani[sz]\w*", r"\btid(?:y|ies|ied|ying)\b", r"\barrang\w*", r"\bdeclutter\w*",
        r"\bsort(?:s|ed|ing)? (?:out|my|the|these|those|all|them|files|it|by|into)\b",
        r"\bgroup(?:s|ed|ing)? (?:the |my |these |all )?files\b",
        r"\bconsolidat\w*", r"\bflatten\w*",
        r"\b(?:put|puts|putting|place|places|placing|file) (?:it |them |this |these |those |all |"
        r"the \w+ |my \w+ )?(?:in|into|under|inside)\b",
    ),
    _rule(
        "create_file", _W,
        r"\b(?:creat\w*|make|makes|making|add|new) (?:a |an |the |new |my |some )*"
        r"(?:sub)?(?:folders?|directory|directories|dirs?|files?|documents?|"
        r"spreadsheets?|workbooks?)\b",
        r"\bmkdir\b", r"\bNew-Item\b", r"\btouch\s+\S",
        r"\bwrit(?:e|es|ing|ten) (?:it |this |that |them )?"
        r"(?:to|into) (?:a |the |my )?(?:file|disk|folder)",
    ),
    _rule("save", _W, r"\bsav(?:e|es|ed|ing)\b"),
    _rule(
        "transform_file", _W,
        r"\bexport\w*", r"\bconvert\w*", r"\bun-?zip\w*", r"\bzip\b", r"\bcompress\w*",
        r"\bdecompress\w*", r"\barchiv\w*", r"\bunpack\w*",
        r"\bextract\w* (?:it |them |all |the \w+ )?(?:to|into)\b",
        r"\bback(?:s|ing)?[- ]?up\b", r"\bmerg(?:e|es|ed|ing)\b", r"\bsplit(?:s|ting)?\b",
    ),
    _rule(
        "edit_file", _W,
        r"\b(?:edit|modif\w*|chang\w*|updat\w*|append\w*|insert\w*|add\w*|fix\w*) "
        r"(?:it |this |that |the |my |a |in |to )*(?:files?|documents?|docs?|spreadsheets?|sheets?|"
        r"workbooks?|csv|config|readme|notes)\b",
    ),
    _rule("download", _W, r"\bdownload\w*"),
    _rule(
        "version_control", _W,
        r"\bcommit(?:s|ted|ting)?\b",
        r"\bgit\s+(?:add|init|checkout|switch|merge|stash|pull|clone|restore|revert|branch\s+-[dD])\b",
        r"\bclon(?:e|es|ed|ing)\b",
    ),
    # ------------------------------------------------------------ NETWORK
    _rule(
        "url", _N,
        r"https?://", r"\bwww\.",
        r"\b[a-z0-9-]+\.(?:com|org|net|io|ai|dev|edu|gov|co|in|uk|app)\b(?![.\w])",
    ),
    _rule(
        "fetch", _N,
        r"\bfetch\w*", r"\bscrap(?:e|es|ed|ing)\b", r"\bcrawl\w*", r"\bcurl\b", r"\bwget\b",
        r"\bping\b", r"\bapi (?:call|request)s?\b", r"\blinks?\b",
    ),
    _rule(
        "web", _N,
        r"\bweb ?sites?\b", r"\bweb ?pages?\b", r"\bonline\b", r"\binternet\b", r"\bthe web\b",
        r"\bgoogle (?:it|this|that|for)\b", r"\blook (?:it |this |that )?up\b",
        r"\bbrows(?:e|ing)\b",
        r"\bvisit\w*",
    ),
    # ------------------------------------------------------------ FILESYSTEM_READ
    _rule(
        "find", _R,
        r"\bfind\w*", r"\bsearch\w*", r"\blocat(?:e|es|ed|ing)\b",
        r"\bwhere (?:is|are|did|does|do|was|were)\b",
        r"\blook(?:s|ing)? (?:in|inside|at|through|for)\b",
        r"\bscan\w*", r"\bgrep\b", r"\bgo(?:es|ing)? through\b",
        r"\blist(?:s|ed|ing)? (?:the |all |my )?"
        r"(?:files?|folders?|contents|directory|directories)\b",
        r"\bread(?:s|ing)? (?:the |this |my |that |these |those )?"
        r"(?:files?|pdfs?|docs?|documents?|csv|"
        r"folders?|logs?)\b",
        r"\bhow (?:big|large|much space)\b", r"\bdisk space\b", r"\bsize of\b",
        r"\bcount (?:the |my |all )?files\b", r"\bGet-(?:Content|ChildItem|Item)\b",
    ),
    _rule(
        "local_file", _R,
        r"\b[A-Za-z]:[\\/]", r"(?:^|\s)~[\\/]", r"(?:^|\s)\.{1,2}[\\/]", r"\\\\\w",
        rf"\b[\w-]+\.(?:{_EXTENSIONS})\b",
        # A reference to a file, with up to two words between: "my core file", "the above pdf".
        r"\b(?:this|these|that|those|my|the|above|attached|uploaded|given)\s+(?:[\w-]+\s+){0,2}?"
        r"(?:files?|folders?|directory|directories|pdfs?|documents?|docs?|spreadsheets?|csvs?|"
        r"downloads|desktop|drive)\b",
    ),
)  # fmt: skip

# Identifies the rule set a trace was classified under. A trace records it, so a
# number can always be tied back to the exact rules that produced it.
RULES_VERSION = hashlib.sha256(
    "\n".join(f"{r.kind}|{r.level}|{r.pattern.pattern}" for r in RULES).encode()
).hexdigest()[:12]


@dataclass(frozen=True, slots=True)
class RuleResult:
    """The level a request's own words imply, and which rules said so."""

    level: SideEffectLevel
    signals: tuple[str, ...]  # rule kinds that fired, most dangerous first; never text


def classify(text: str) -> RuleResult:
    """The highest level any rule assigns to ``text``; NONE when no rule fires."""
    fired = [rule for rule in RULES if rule.pattern.search(text)]
    fired.sort(key=lambda rule: -rank(rule.level))
    return RuleResult(
        level=highest(*(rule.level for rule in fired)),
        signals=tuple(dict.fromkeys(rule.kind for rule in fired)),
    )


@dataclass(frozen=True, slots=True)
class SideEffectAssessment:
    """What executing a request can change: the higher of spec and request."""

    level: SideEffectLevel  # effective: never below ``declared``, never below ``predicted``
    declared: SideEffectLevel | None  # the matched capability's spec; None if nothing matched
    predicted: SideEffectLevel  # what the request's words imply
    signals: tuple[str, ...]

    @property
    def raised(self) -> bool:
        """True when the request implies more than the capability declares."""
        return self.declared is not None and rank(self.predicted) > rank(self.declared)

    def as_trace_detail(self) -> dict[str, Any]:
        return {
            "declared": str(self.declared) if self.declared else None,
            "predicted": str(self.predicted),
            "effective": str(self.level),
            "raised": self.raised,
            "signals": list(self.signals),
            "rules_version": RULES_VERSION,
        }


def assess(text: str, declared: SideEffectLevel | None = None) -> SideEffectAssessment:
    """Classify ``text`` and combine it with the capability's declared level.

    Effective level = max(declared, predicted). The request can raise a capability's
    level and can never lower it.
    """
    result = classify(text)
    return SideEffectAssessment(
        level=highest(declared, result.level),
        declared=declared,
        predicted=result.level,
        signals=result.signals,
    )
