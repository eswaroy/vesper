"""Reading a request about training runs on Kaggle, by rules (2026-10-16, feature 1 of the
engineer features). No model, no disk: the resolver asks these within its budget.

- ``run_asked``: a verb that starts work ("train", "run", "start", "launch", "kick off"), the
  word Kaggle, and a notebook or script ("finetune.ipynb", "train.py", "my notebook"): "train
  finetune.ipynb on kaggle with a T4". The file itself is read by the usual path rule
  (``existing_path_in_request``), never guessed.
- ``status_asked``: "how's my training run doing?", "is my kaggle run done?", "status of my
  kaggle job", "what's the loss of my run". Whose run, and what kind, must be said: "my run",
  "my kaggle job", "my training run"; never "how's my job interview going".
- ``quota_asked``: "how much GPU time do I have left on Kaggle?", "my kaggle quota".
- ``accelerator``: "on a T4" -> t4, "P100" -> p100, "on the CPU" / "without a GPU" -> cpu, else
  gpu (Kaggle's own default GPU); ``run_name``: the words naming one run ("my finetune run").
"""

import re

_ASKING = r"^\s*(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:please\s+)?"
_RUN = re.compile(
    _ASKING + r"(?:train|run|start|launch|kick\s+off|fire\s+up|execute|push)\b"
    r"(?=.*\bkaggle\b)(?=.*(?:\.ipynb\b|\.py\b|\bnotebook\b|\bscript\b))",
    re.IGNORECASE | re.DOTALL,
)
# What a run is called: "run" alone after "my", or a kind said with Kaggle or training.
_KIND = r"(?:(?:kaggle|training)\s+(?:run|job|notebook)|kaggle\s+training|run)"
_NAME = r"(?:[\w.-]+\s+){0,2}?"
_TAIL = r"(?:\s+(?:on|in)\s+kaggle)?(?:\s+(?:now|right\s+now|so\s+far|yet))?\s*[?.!]*\s*$"
_STATUS = re.compile(
    _ASKING + r"(?:"
    r"how(?:'s|\s+is)\s+my\s+" + _NAME + _KIND + r"(?:\s+(?:doing|going|looking|coming\s+along))?"
    r"|how(?:'s|\s+is)\s+(?:the|my)\s+(?:kaggle\s+)?training\s+(?:doing|going)"
    r"|is\s+my\s+"
    + _NAME
    + _KIND
    + r"\s+(?:done|finished|complete|over|still\s+running|running|stuck)"
    r"|(?:what(?:'s|\s+is)\s+)?(?:the\s+)?(?:status|progress)\s+of\s+my\s+"
    + _NAME
    + _KIND
    + r"|(?:check|show)(?:\s+on)?\s+my\s+"
    + _NAME
    + _KIND
    + r"|what(?:'s|\s+is)\s+the\s+(?:training\s+)?loss\s+(?:of|on|in)\s+my\s+"
    + _NAME
    + _KIND
    + r")"
    + _TAIL,
    re.IGNORECASE,
)
_QUOTA = re.compile(
    _ASKING + r"(?:"
    r"how\s+much\s+(?:kaggle\s+)?(?:gpu|tpu)\s+(?:time|quota|hours?)\s+(?:do\s+i\s+have\s+)?"
    r"(?:left|remaining|is\s+left)?(?:\s+(?:on|in)\s+kaggle)?"
    r"|(?:what(?:'s|\s+is)\s+)?(?:my\s+)?kaggle\s+(?:gpu\s+)?(?:quota|gpu\s+hours?|gpu\s+time)"
    r"(?:\s+(?:left|remaining|this\s+week))?"
    r"|how\s+many\s+(?:kaggle\s+)?gpu\s+hours\s+(?:do\s+i\s+have\s+)?(?:left|remaining)"
    r"(?:\s+(?:on|in)\s+kaggle)?"
    r"|(?:check|show)\s+my\s+kaggle\s+(?:gpu\s+)?(?:quota|hours|usage)"
    r")\s*[?.!]*\s*$",
    re.IGNORECASE,
)
_GPU_WORDS = re.compile(r"\b(?:gpu|tpu|cuda)\b", re.IGNORECASE)
_KAGGLE = re.compile(r"\bkaggle\b", re.IGNORECASE)
_T4 = re.compile(r"\bt4\b", re.IGNORECASE)
_P100 = re.compile(r"\bp100\b", re.IGNORECASE)
_CPU = re.compile(r"\b(?:on\s+(?:the\s+|a\s+)?cpu|cpu\s+only|without\s+(?:a\s+)?gpu|no\s+gpu)\b",
                  re.IGNORECASE)  # fmt: skip
_NAMED = re.compile(
    r"\bmy\s+(?P<name>(?:[\w.-]+\s+){0,2}?)(?:kaggle\s+|training\s+)?(?:run|job|notebook)\b",
    re.IGNORECASE,
)
_NOT_A_NAME = {"kaggle", "training", "last", "latest", "current", "new", "first", "gpu", "t4"}


def run_asked(text: str) -> str | None:
    found = _RUN.match(text)
    return found.group(0).strip() if found else None


def status_asked(text: str) -> str | None:
    found = _STATUS.match(text)
    return found.group(0).strip() if found else None


def quota_asked(text: str) -> str | None:
    found = _QUOTA.match(text)
    if found is None:
        return None
    said = found.group(0)
    if not _KAGGLE.search(said) and not _GPU_WORDS.search(said):
        return None
    return said.strip()


def accelerator(text: str) -> str:
    """cpu, t4, p100 or gpu (Kaggle's default GPU): what the words ask the run to use."""
    if _CPU.search(text):
        return "cpu"
    if _T4.search(text):
        return "t4"
    if _P100.search(text):
        return "p100"
    return "gpu"


def run_name(text: str) -> str:
    """The words that name one run ("my finetune run" -> "finetune"); "" for the latest."""
    for found in _NAMED.finditer(text):
        words = [w for w in found.group("name").split() if w.lower() not in _NOT_A_NAME]
        if words:
            return " ".join(words)
    return ""
