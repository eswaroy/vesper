"""Side-effect classification: what carrying out a request could change (plan section 22).

Rules only. The plan's calibrated head is deferred until real labelled data exists: the
imported history holds questions to an assistant that could not act, so it contains
almost no mutation requests to learn from (documents/side-effect-classifier.md).

How a request is read, in order:

1. **Pasted material is removed**: fenced blocks, transcript and traceback lines, code
   lines, and long bracketed spans that carry code. It is content, not the request.
2. **Each clause gets a grammatical mood**: an instruction, a request for text, or a
   question (which includes a report of what already happened). A how-to question is
   NONE by the level definition, so mood decides which rules may count. See ``Mood``.
3. **Rules fire on each clause**, and the highest counted rule is the prediction.

Two guarantees hold while the numbers behind this module are thin:

- **The rules can only raise a level, never lower it below the spec.** The effective
  level is the higher of the matched capability's declared ``side_effects`` and the
  level the request's own words imply. Mood lowers what the words imply; it can never
  make a capability look safer than its spec says it is.
- **When the rules are unsure, the higher level wins.** Every counted rule contributes
  and the highest is the prediction; negation is not parsed ("don't delete anything"
  still reads as a delete); a clause whose grammar is unclear reads as an instruction.
  Over-classifying costs one keystroke at the confirmation gate; under-classifying
  costs a file.

Version 1 (rules 96cfc4b6b1e3) had no mood and no pasted-material step. Version 2 adds both
and five rule categories that version 1 missed on its held-out sample: producing a
binary file, closing or exiting anything, working inside an unlisted application,
reading machine state, and web search or going back to an earlier state. Version 3
fixes what version 2 missed on a fresh sample: running a named script or path, linking
a folder to a repository, syncing, a named paper that must be fetched, and a link's
query string mistaken for pasted code. Versions 1 and 2 were each frozen before their
held-out sample was read; version 3 has no independent sample left, and live traces are
its measure. Change the rules only with a new measurement
(documents/side-effect-classifier.md).

Results carry rule kinds and moods, never the matched text: a request can hold a pasted
secret.
"""

import hashlib
import re
from dataclasses import dataclass
from enum import StrEnum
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
        # v4: elevation. An elevated process has power over the whole machine (the
        # owner's review of d06, "open <app> as administrator", 2026-09-18).
        r"\b(?:as|with) (?:an? )?admin(?:istrator)?(?: rights| privileges| access)?\b",
        r"\belevat(?:e|ed|es|ing|ion)\b", r"\brun(?:s|ning)? as (?:root|admin\w*)\b",
        r"\bsudo\b", r"\brunas\b",
    ),
    # Running something: the effect is whatever it does.
    _rule(
        "execute", _I,
        r"\bexecut(?:e|es|ed|ing)\b",
        r"\brun(?:s|ning)? (?:this|that|these|those|it|them|the (?:following|command|commands|"
        r"script|code|file|program|tests?)|my (?:script|code|file|program))\b",
        r"(?:^|[\s`'\"(;&|>])(?:rm|del|rmdir|rd|erase|mkfs|dd|shutdown)\s+[-/]?\w",
        # v3: running a named script, path or quoted command ("run .venv\Scripts\activate").
        r"\b(?:run|runs|running|execut\w*|launch\w*|start) (?:the )?(?:[.\w-]*[\\/][\w.\\/-]+"
        r"|[\w-]+\.(?:py|ps1|bat|cmd|sh|exe|js|jar|msi|vbs)\b|`[^`]+`|\"[^\"]+\"|'[^']+')",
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
    # v2: going back. Restoring an earlier state overwrites the current one.
    _rule(
        "revert", _I,
        r"\b(?:revert|restor|roll ?back|rollback|undo)\w*",
        r"\bback to (?:the |my |an? |how it was|what it was)?"
        r"(?:previous|old|older|earlier|original|last|before|default|prior)\b",
        r"\breset(?:s|ting)?\b",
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
        r"\bminimi[sz]\w*", r"\bmaximi[sz]\w*", r"\bswitch to\b",
    ),
    # v2: closing or exiting anything, not only a listed application ("close google",
    # "save and exit"). The object of "close" is almost always something running.
    _rule(
        "close_app", _A,
        r"\bclos(?:e|es|ed|ing)\b(?! (?:to|by|enough|friends?|look|call|contact|range|attention))",
        r"\bexit(?:s|ed|ing)?\b", r"\bquit(?:s|ting)?\b",
    ),
    # Doing something inside an application. v2 widens the list and adds the generic
    # "in the <name> app/editor/browser" form, for applications no list anticipates.
    _rule(
        "in_app", _A,
        r"\b(?:in|into|with|using|through|via) (?:ms |microsoft |the )?"
        r"(?:word|excel|powerpoint|access|onenote|teams|outlook|notepad\+*|wordpad|paint|"
        r"chrome|edge|firefox|brave|opera|safari|vs ?code|visual studio|file explorer|explorer|"
        r"file manager|task manager|control panel|settings|photoshop|illustrator|acrobat|"
        r"libreoffice|spotify|vlc|zoom|slack|discord|whatsapp|telegram|obs|gimp|blender|"
        r"pycharm|intellij|eclipse|android studio|postman|docker desktop|virtualbox)\b",
        r"\b(?:in|into|with|using|through|via) (?:the |my )?[\w.+-]+ "
        r"(?:app|application|program|software|editor|browser|client|desktop app)\b",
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
    # v2: "saved" describes a state ("passwords saved on my device"); the verb is save.
    _rule("save", _W, r"\bsav(?:e|es|ing)\b"),
    _rule(
        "transform_file", _W,
        r"\bexport\w*", r"\bconvert\w*", r"\bun-?zip\w*", r"\bzip\b", r"\bcompress\w*",
        r"\bdecompress\w*", r"\barchiv\w*", r"\bunpack\w*",
        r"\bextract\w* (?:it |them |all |the \w+ )?(?:to|into)\b",
        r"\bback(?:s|ing)?[- ]?up\b", r"\bmerg(?:e|es|ed|ing)\b", r"\bsplit(?:s|ting)?\b",
        r"\b(?:join|combin)(?:e|es|ed|ing|s)? (?:the |these |those |two |all |my |both )*"
        r"(?:\w+ ){0,2}?"
        r"(?:files?|sheets?|spreadsheets?|workbooks?|pdfs?|documents?|csvs?|tables?)\b",
    ),
    # v2: asking for a binary artefact to be produced. A PDF, an image or a workbook is a
    # file on disk, not text in the reply ("give it in pdf format", "generate images").
    _rule(
        "produce_file", _W,
        r"\b(?:in|as|into|to) (?:an? )?(?:pdf|docx?|word|excel|xlsx?|pptx?|powerpoint|odt|png|"
        r"jpe?g|image|zip|csv|epub|mp3|mp4|audio|video)(?: format| files?| documents?)?\b",
        r"\b(?:pdf|docx?|word|excel|xlsx?|pptx?|png|jpe?g|csv|image) (?:format|file|version)\b",
        r"\b(?:generat|creat|draw|render|plot|design|make|produc|build)\w* (?:me )?(?:an? |the |"
        r"some |\d+ |few |two |three )?(?:[\w-]+ ){0,2}?(?:images?|pictures?|photos?|diagrams?|"
        r"charts?|plots?|graphs?|logos?|icons?|posters?|infographics?|visuali[sz]ations?|"
        r"thumbnails?|banners?|slides?|presentations?|videos?|gifs?)\b",
        rf"\b(?:sav|writ|export|output|stor|dump)\w* .{{0,40}}?\b(?:to|into|as) (?:a |the )?"
        rf"[\w-]+\.(?:{_EXTENSIONS})\b",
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
        # v3: connecting a folder or file to a repository or remote writes into it.
        r"\b(?:link|connect|attach|hook up)\w* .{0,40}?\b(?:repo|repository|remote|github|gitlab"
        r"|bitbucket|origin)\b",
    ),
    # v3: keeping two places in step sends local changes away; it cannot be called back.
    _rule("sync", _I, r"\bsync(?:s|ed|ing|hroni[sz]\w*)?\b(?! (?:up|with me)\b)"),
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
        # v3: a named paper or article not on disk has to be fetched to be read.
        r"\b(?:this|that|the|a) (?:research )?(?:paper|article|preprint|publication)\b"
        r"(?! (?:i|we) (?:wrote|am writing|are writing))",
        r"\barxiv\b", r"\bdoi\b",
    ),
    _rule(
        "web", _N,
        r"\bweb ?sites?\b", r"\bweb ?pages?\b", r"\bonline\b", r"\binternet\b", r"\bthe web\b",
        r"\bgoogle (?:it|this|that|for)\b", r"\blook (?:it |this |that )?up\b",
        r"\bbrows(?:e|ing)\b",
        r"\bvisit\w*",
        # v2: searching the web, however it is spelled ("@Web search", "search online").
        r"\bweb[- ]?search\w*", r"@web\b",
        r"\bsearch\w* (?:\w+ ){0,3}?(?:on |in |the )?(?:web|internet|online|google|bing)\b",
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
        # v2 adds verbs that point at a file as a source: "use core file for reference".
        r"\b(?:this|these|that|those|my|the|above|attached|uploaded|given|use|using|from|"
        r"refer to|according to|based on)\s+(?:[\w-]+\s+){0,2}?"
        r"(?:files?|folders?|directory|directories|pdfs?|documents?|docs?|spreadsheets?|csvs?|"
        r"downloads|desktop|drive)\b",
    ),
    # v2: the state of this machine, which only being on it can read.
    _rule(
        "machine_state", _R,
        r"\b(?:saved |stored )?(?:wi-?fi|wlan|network) (?:passwords?|keys?|profiles?)\b",
        r"\b(?:installed|running|open) (?:programs?|apps?|applications?|packages?|processes|"
        r"services|ports?|windows?)\b",
        r"\b(?:which|what) (?:process|program|app|application|service)\b",
        r"\b(?:my|this|the) (?:device|computer|pc|laptop|machine|system)\b",
        r"\b(?:ip|mac) address\b", r"\b(?:battery|cpu|ram|memory|disk|gpu) (?:usage|status|level|"
        r"health|space|temperature)\b",
        r"\bwhat version of\b", r"\bis \w+ installed\b",
    ),
)  # fmt: skip


# ---------------------------------------------------------------------- mood (v2)
# Grammatical mood runs before any verb rule. By the level definition a how-to question
# is NONE: "how do I delete a branch" asks for words, and answering it changes nothing.
# Mood decides which rules may count in each clause:
#
#   instruction  every rule
#   text         a request for text back ("explain", "give me the code"): FILESYSTEM_WRITE
#                and below still count, so "give it in pdf format" is still a file
#   question     a question, or a report of what already happened ("I installed it and
#                it fails"): only FILESYSTEM_READ and NETWORK count. Answering a question
#                can require looking; it never requires changing anything
#
# Pasted material (transcripts, tracebacks, code) is not the request at all and is
# removed first: "git push ... rejected" pasted into a question is not a push.
#
# Where the grammar is unclear the clause is an instruction, and a clause that starts
# with an instruction verb is an instruction even inside a text request ("write the
# mail and send it"). The effective level is still max(spec, rules): mood can lower
# what the words imply, never what the capability declares.


class Mood(StrEnum):
    INSTRUCTION = "instruction"
    TEXT = "text"
    QUESTION = "question"


_COUNTED: dict[Mood, frozenset[SideEffectLevel]] = {
    Mood.INSTRUCTION: frozenset(SideEffectLevel),
    Mood.TEXT: frozenset({SideEffectLevel.NONE, _R, _N}),
    Mood.QUESTION: frozenset({SideEffectLevel.NONE, _R, _N}),
}
# In a request for text, asking for a binary file still counts: "give it in pdf format".
_TEXT_KINDS = frozenset({"produce_file"})

_FENCED = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
# A prompt or a traceback starts a pasted block that runs until a blank line or a line
# that reads like the person talking: the output under a prompt has no markers of its own.
_BLOCK_START = re.compile(
    r"^\s*(?:(?:\(\w+\)\s*)?(?:PS\s+)?[A-Za-z]:\\[^>\n]*>"  # C:\x> or (base) PS C:\x>
    r"|(?:\$|>>>|mysql>|hive>|sqlite>|scala>|In \[\d+\]:)\s"
    r"|Traceback \(most recent call last\))"
)
# A single line that is output, a log, a traceback or code: pasted, not asked.
_PASTED_LINE = re.compile(
    r"^\s*(?:"
    r"(?:\(\w+\)\s*)?(?:PS\s+)?[A-Za-z]:\\[^>\n]*>"
    r"|(?:\$|>>>|\.\.\.|mysql>|hive>|sqlite>|scala>|In \[\d+\]:|Out\[\d+\]:)\s"
    r"|Traceback \(most recent call last\)|File \"[^\"]+\", line \d+|at [\w.$<>]+\("
    r"|Caused by\b|!\s*\[(?:rejected|remote rejected)\]"
    r"|(?:[\w.]*(?:Error|Exception)|ERROR|error|FATAL|fatal|WARNING|[Ww]arning|WARN|INFO|DEBUG"
    r"|hint|note|npm (?:ERR!|warn|notice))\s*[:\]!]"
    r"|\d{2,4}[-/]\d{2}[-/]\d{2}[ T]\d|\[?\d{2}:\d{2}:\d{2}"  # a timestamped log line
    r"|import \w|from [\w.]+ import |def \w+\(|class \w+\s*[(:{]|@\w[\w.]*\(|#include"
    r"|(?:public|private|protected) (?:static |class |void )|(?:const|let|var) \w+\s*="
    r"|function \w*\(|print\(|console\.log|<\?xml|<!DOCTYPE|</?[a-zA-Z][\w-]*[ />]"
    r"|[\w.\[\]'\"]+\s*=\s*[\w\[({'\"]|[\w.]+\([^)]*\)\s*(?:(?:#|//).*)?$"
    r"|(?:if|elif|else|for|while|try|except|with|finally)\b[^\n]*:\s*$"
    r"|(?:#|//|/\*|\*/)\s"  # a code comment
    r")"
    r"|^(?: {4}|\t)\S"  # indented: code
    r"|[;{}]\s*$"
)
# A long bracketed span that carries code or output: pasted inline.
_PAREN = re.compile(r"\(([^()]{40,})\)")
_CODE_MARK = re.compile(
    r"[A-Za-z]:\\[^>\s]*>|Traceback|File \"|\b(?:error|Error|ERROR|fatal):|\bimport \w"
    r"|\bdef \w+\(|\w\([^)]*\)|[{};]|</?\w+>|==|\w\s*=\s*\S"
)
_URL = re.compile(r"https?://\S+|\bwww\.\S+")
# A pasted exam or quiz question: every clause in it is a question, whatever its words.
_QUIZ = re.compile(r"^\s*question \d+\b|\b\d+ points?\b", re.IGNORECASE | re.MULTILINE)

_SENTENCE = re.compile(r"(?<=[.!?;])\s+|\n+")
_FILLER = re.compile(
    r"^(?:(?:ok(?:ay)?|so|now|then|and|but|also|yes|yeah|no|hey|hi|hello|bro|dude|man|well|"
    r"alright|fine|great|good|thanks|thank you|actually|basically|just|first|next|finally)"
    r"\b[\s,.!:-]*)+",
    re.IGNORECASE,
)
_POLITE = re.compile(
    r"^(?:(?:can|could|would|will) (?:you|u)\b|please\b|pls\b|plz\b|kindly\b"
    r"|i(?:'d| would) like\b|let'?s\b|help me (?!understand|learn|know)"
    r"|(?:i|we) (?:want|need|wanna)\b(?! to (?:know|learn|understand|ask|see how|study|find out)))",
    re.IGNORECASE,
)
_DESIRE = re.compile(r"^(?:i|we) (?:want|need|wanna)\b", re.IGNORECASE)
_INTERROGATIVE = re.compile(
    r"^(?:how|what|what'?s|why|which|when|where|where'?s|who|whom|whose|is|are|was|were|am"
    r"|does|did|has|have|had|should|shall|may|might|must"
    r"|isn'?t|aren'?t|doesn'?t|didn'?t|won'?t|can'?t|wouldn'?t|shouldn'?t"
    r"|do (?:i|we|you|u|they|these|those)|can (?:i|we|one|it|this|that|these|those)"
    r"|could (?:i|we|it|this|that)|will (?:it|this|that|i|we|they)"
    r"|would (?:it|this|that|i|we|they))\b",
    re.IGNORECASE,
)
# What already happened, what the person will do themselves, or a condition: none of
# these asks vesper to change anything.
_REPORT = re.compile(
    r"^(?:(?:i|we|it|this|that|these|those|my \w+|the \w+) (?:have |has |had |'ve |already "
    r"|just |still |also |even )*(?:\w+ed|did|ran|got|made|put|set|tried|used|saw|wrote|sent"
    r"|built|am getting|get|see|keep|kept|can'?t|cannot|couldn'?t|don'?t|didn'?t|doesn'?t"
    r"|isn'?t|wasn'?t|am|was|were|is|are)\b"
    r"|(?:i|we) (?:will|'ll|am going to|'m going to|are going to|plan to)\b|i'll\b|i'm\b"
    r"|(?:if|when|whenever|after|before|because|since|while|although|though|even if|once)\b)",
    re.IGNORECASE,
)
_TEXT_LEAD = re.compile(
    r"^(?:explain|describe|define|summari[sz]e|elaborate|clarify|interpret|translate"
    r"|paraphrase|rephrase|rewrite|reword|correct|debug|solve|answer|compare|analy[sz]e|review"
    r"|evaluate|assess|suggest|recommend|outline|teach|provide|write|generate|draft|compose"
    r"|prepare|act as|you are|imagine|pretend|return|continue|complete|frame|brainstorm"
    r"|(?:tell|show|send|mail|email) (?:me|us)\b"
    r"|give (?!\w+ (?:access|permission|rights?|ownership|control)\b))\b",
    re.IGNORECASE,
)
# Text that lives in the conversation, or text asked for as the means to do something:
# the result is words, whatever verb is applied to them. Only edit verbs are softened by
# it; sending, publishing, pushing and paying are never text work.
_TEXT_OBJECT = re.compile(
    r"\b(?:above|previous|given|following|earlier|your|that|this|same) (?:\w+ )?(?:code|text"
    r"|content|paragraph|answer|summary|sentence|query|prompt|latex|section|function|program"
    r"|resume|cv|message|mail|email|essay|list|table|output|response|result|script|snippet"
    r"|format|version|explanation|steps?)\b"
    r"|\b(?:whole|entire|complete|full|updated|corrected|final|total|modified) (?:\w+ )?(?:code"
    r"|content|text|file|answer|version|script|program)\b"
    r"|\b(?:links?|urls?|commands?|cmds?|(?<!vs )(?<!studio )code|script|steps|process|procedure"
    r"|way|ways|prompt|instructions?|syntax) (?:to|for|that|which) \w+",  # v3: not "vs code"
    re.IGNORECASE,
)
_EDIT_LEAD = re.compile(
    r"^(?:replace|remove|delete|add|change|edit|update|modify|insert|rename|move|put|place"
    r"|append|convert|fix|clean|clear|sort|merge|split|join|combine|copy|save|download)\b",
    re.IGNORECASE,
)
_HAS_PATH = re.compile(rf"[A-Za-z]:[\\/]|\b[\w-]+\.(?:{_EXTENSIONS})\b")
# v5 (2026-10-10, the capability audit): a request that opens like a request for text but says
# where the result goes is an instruction to put it there: the words given ("saying ...", or
# quoted) and a file to write them into; "give report.pdf a proper name"; "as a powerpoint";
# docs for this project. Measured on the spec examples: such requests never reached the
# capabilities that do them (fs.write_text, docx.append_text, pdf.index_and_rename,
# pptx.create_from_markdown, project.scaffold_docs). Raises a mood, never a level.
_TEXT_CREATE = re.compile(r"^(?:write|generate|give|draft|compose|prepare|create|put)\b", re.I)
_TEXT_DESTINATION = re.compile(
    rf"(?:\"[^\"]+\"|“[^”]+”|\bsaying\b|\bthat\s+says\b)[^\n]*?\b(?:into|onto|to|in|at\s+the\s+"
    rf"(?:end|start|top|bottom)\s+of)\s+(?:(?:a|the|my|this|that)\s+)?(?:new\s+)?(?:file\s+)?"
    rf"(?:called\s+|named\s+)?(?:[A-Za-z]:[\\/]\S*|[\w-]+\.(?:{_EXTENSIONS})\b)"
    rf"|^give\s+[\w-]+\.(?:{_EXTENSIONS})\s+(?:a|an|the)\b"
    r"|\bas\s+an?\s+(?:powerpoint|presentation|slide\s*deck|deck|word\s+document|docx|pptx)\b"
    r"|\b(?:docs|documentation|readme|architecture\s+doc(?:ument)?)\b[^\n]*?\bfor\s+(?:this|the"
    r"|my)\s+(?:project|repo|repository|codebase|code\s*base)\b",
    re.IGNORECASE,
)
# Verbs whose base form starts an instruction. A clause that begins with one after a
# comma, "and" or "then" is a new instruction, whatever the sentence began as.
_ACT_VERBS = (
    r"delete|erase|wipe|purge|destroy|shred|nuke|trash|recycle|unlink|dedupe|remove|clean"
    r"|clear|empty|free|overwrite|replace|send|forward|reply|email|mail|share|publish|post"
    r"|tweet|upload|deploy|release|push|install|uninstall|reinstall|upgrade|downgrade|kill"
    r"|terminate|end|shut|shutdown|reboot|restart|hibernate|format|disable|enable|run|execute"
    r"|drop|truncate|pay|buy|purchase|subscribe|unsubscribe|accept|open|launch|start|close"
    r"|quit|exit|minimi[sz]e|maximi[sz]e|switch|activate|deactivate|paste|mute|unmute|remind"
    r"|schedule|notify|move|rename|copy|duplicate|organi[sz]e|tidy|arrange|declutter|sort"
    r"|group|consolidate|flatten|put|place|save|export|convert|unzip|zip|compress|decompress"
    r"|archive|unpack|extract|back ?up|merge|split|join|combine|download|commit|clone|pull"
    r"|fetch|scrape|crawl|revert|restore|roll ?back|undo|reset|stop|set|change|edit|update"
    r"|append|modify|insert"
)
# W11: numeric experiment ids refer to stored evidence, not text a model can invent.
# Keep malformed/duplicate-id requests as instructions; advice still matches questions/text.
_ACT_LEAD = re.compile(rf"^(?:{_ACT_VERBS}|compare\s+experiments?\s+(?=[0-9]))\b", re.IGNORECASE)
_CLAUSE = re.compile(
    rf"(?:,|;|\band\b|\bthen\b|\balso\b|\bafter that\b)\s+"
    rf"(?=(?:then |also |please |just )*(?:{_ACT_VERBS})\b)"
    r"|(?=\b(?:i|we) (?:want|need|wanna|would like)\b)"
    r"|(?=\b(?:can|could|would) (?:you|u)\b)|(?=\bplease\b)",
    re.IGNORECASE,
)
_HOW = re.compile(r"\bhow (?:to|do|does|did|can|could|should|would|is|are)\b", re.IGNORECASE)
_PERSON = re.compile(
    "|".join(p.pattern for p in (_POLITE, _INTERROGATIVE, _TEXT_LEAD, _ACT_LEAD)),
    re.IGNORECASE,
)


def _unpasted(text: str) -> str:
    """The request without pasted material: fenced blocks, transcripts, logs, code."""
    kept: list[str] = []
    in_block = False
    for line in _FENCED.sub(" ", text).splitlines():
        if not line.strip():
            in_block = False
            kept.append("")
            continue
        if _BLOCK_START.search(line):
            in_block = True
            continue
        if _PASTED_LINE.search(line):
            continue
        if in_block and not _PERSON.match(_FILLER.sub("", line.strip())):
            continue  # output under a prompt or a traceback
        in_block = False
        # v3: a link's query string ("?id=abc") is not code; test the span without links.
        kept.append(
            _PAREN.sub(
                lambda m: " " if _CODE_MARK.search(_URL.sub(" ", m.group(1))) else m.group(0),
                line,
            )
        )
    return "\n".join(kept)


def _mood(clause: str) -> tuple[Mood, bool]:
    """The clause's mood, and whether a verb list after it inherits it (how-to only)."""
    head = _FILLER.sub("", clause.strip())
    if _DESIRE.match(head) and head.rstrip().endswith("?"):
        return Mood.QUESTION, False  # "i need to download it every time?"
    if _POLITE.match(head):
        return Mood.INSTRUCTION, False
    if _INTERROGATIVE.match(head):
        return Mood.QUESTION, True
    if _REPORT.match(head):
        return Mood.QUESTION, False
    text_object = bool(_TEXT_OBJECT.search(head)) and not _HAS_PATH.search(head)
    if _EDIT_LEAD.match(head) and text_object:
        return Mood.TEXT, False  # "replace X in the above code", "remove it from the list"
    if _ACT_LEAD.match(head):
        return Mood.INSTRUCTION, False
    if _TEXT_CREATE.match(head) and _TEXT_DESTINATION.search(head):
        return Mood.INSTRUCTION, False  # v5: "write 'X' into todo.txt", "... as a powerpoint"
    if _TEXT_LEAD.match(head):
        return Mood.TEXT, False
    if _HOW.search(head):
        return Mood.QUESTION, True
    if head.rstrip().endswith("?"):
        return Mood.QUESTION, False
    if text_object:
        return Mood.TEXT, False  # "direct links to download the dataset"
    return Mood.INSTRUCTION, False  # unclear grammar reads as an instruction


def clauses(text: str) -> list[tuple[str, Mood]]:
    """The request's clauses, each with the mood that decides which rules count."""
    ask = _unpasted(text)
    quiz = bool(_QUIZ.search(text))
    result: list[tuple[str, Mood]] = []
    for sentence in _SENTENCE.split(ask):
        if not sentence.strip():
            continue
        starts = [0, *(m.start() for m in _CLAUSE.finditer(sentence) if m.start() > 0)]
        ends = [*starts[1:], len(sentence)]
        pieces = [sentence[a:b] for a, b in zip(starts, ends, strict=True)]
        first, inherits = _mood(pieces[0])
        result.append((pieces[0], Mood.QUESTION if quiz else first))
        for piece in pieces[1:]:
            mood, _ = _mood(piece)
            # A verb list inside a how-to question stays a question ("how do I delete,
            # move and rename"); a new request inside it does not ("... please delete it").
            if inherits and not _POLITE.match(_FILLER.sub("", piece.strip())):
                mood = Mood.QUESTION
            result.append((piece, Mood.QUESTION if quiz else mood))
    return result


# Identifies the rule set a trace was classified under: every rule and every mood
# pattern. A trace records it, so a number can always be tied back to the exact rules.
RULES_VERSION = hashlib.sha256(
    "\n".join(
        [f"{r.kind}|{r.level}|{r.pattern.pattern}" for r in RULES]
        + [
            p.pattern
            for p in (_FENCED, _BLOCK_START, _PASTED_LINE, _PAREN, _CODE_MARK, _URL, _QUIZ,
                      _SENTENCE, _FILLER, _POLITE, _DESIRE, _INTERROGATIVE, _REPORT, _TEXT_LEAD,
                      _TEXT_OBJECT, _EDIT_LEAD, _HAS_PATH, _ACT_LEAD, _CLAUSE, _HOW,
                      _TEXT_CREATE, _TEXT_DESTINATION)
        ]
        + [f"{mood}:{sorted(levels)}" for mood, levels in _COUNTED.items()]
        + [f"text kinds:{sorted(_TEXT_KINDS)}"]
    ).encode()
).hexdigest()[:12]  # fmt: skip


@dataclass(frozen=True, slots=True)
class RuleResult:
    """The level a request's own words imply, and which rules said so."""

    level: SideEffectLevel
    signals: tuple[str, ...]  # rule kinds that counted, most dangerous first; never text
    moods: tuple[Mood, ...] = ()  # one per clause, in order
    levels: tuple[SideEffectLevel, ...] = ()  # one per signal, its highest

    def without(self, own: tuple[str, ...]) -> SideEffectLevel:
        """The level of every signal but ``own``."""
        if not own:
            return self.level
        pairs = zip(self.signals, self.levels, strict=True)
        return highest(*(level for kind, level in pairs if kind not in own))


def classify(text: str) -> RuleResult:
    """The highest level any counted rule assigns to ``text``; NONE when none counts."""
    fired: list[_Rule] = []
    moods: list[Mood] = []
    for clause, mood in clauses(text):
        moods.append(mood)
        counted = _COUNTED[mood]
        fired.extend(
            rule
            for rule in RULES
            if (rule.level in counted or (mood is Mood.TEXT and rule.kind in _TEXT_KINDS))
            and rule.pattern.search(clause)
        )
    fired.sort(key=lambda rule: -rank(rule.level))
    kinds: dict[str, SideEffectLevel] = {}
    for rule in fired:
        kinds.setdefault(rule.kind, rule.level)  # the most dangerous came first
    return RuleResult(
        level=highest(*kinds.values()),
        signals=tuple(kinds),
        moods=tuple(moods),
        levels=tuple(kinds.values()),
    )


@dataclass(frozen=True, slots=True)
class SideEffectAssessment:
    """What executing a request can change: the higher of spec and request."""

    level: SideEffectLevel  # effective: never below ``declared``, never below ``predicted``
    declared: SideEffectLevel | None  # the matched capability's spec; None if nothing matched
    predicted: SideEffectLevel  # what the request's words imply
    signals: tuple[str, ...]
    moods: tuple[Mood, ...] = ()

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
            "moods": [str(mood) for mood in self.moods],
            "rules_version": RULES_VERSION,
        }


def assess(text: str, declared: SideEffectLevel | None = None) -> SideEffectAssessment:
    """Classify ``text`` and combine it with the capability's declared level.

    Effective level = max(declared, predicted). The request can raise a capability's
    level and can never lower it.
    """
    return combine(classify(text), declared)


def combine(
    result: RuleResult, declared: SideEffectLevel | None, own: tuple[str, ...] = ()
) -> SideEffectAssessment:
    """An already-classified request against a capability's declared level. ``own`` are the
    signals the reviewed spec says are what the capability itself does (``own_signals``): its
    level stands for them, and every other signal still raises it."""
    predicted = result.without(own)
    return SideEffectAssessment(
        level=highest(declared, predicted),
        declared=declared,
        predicted=predicted,
        signals=result.signals,
        moods=result.moods,
    )
