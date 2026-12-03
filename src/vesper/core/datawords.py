"""The dataset and model toolbox's words, by rule (2026-10-17, feature 8 of
documents/engineer-features.md).

- **A dataset file** is named with its extension (``.csv``, ``.tsv``, ``.jsonl``, ``.ndjson``,
  ``.json``, ``.parquet``): a spreadsheet stays ``xlsx.read``'s, a document ``doc.convert``'s.
- **Inspecting**: "inspect D:\\data\\train.jsonl", "how many rows are in ...", "does ... have
  duplicates", "how many tokens are in ... for qwen" (the tokenizer the words name).
- **Splitting**: "split D:\\data\\train.jsonl 90/10" (else 90/10, said at the gate).
- **Converting**: "convert D:\\data\\train.csv to jsonl": the target is a dataset format
  different from the file's own.
- **A model's memory**: "will qwen3 8b fit for qlora on a t4", "how much vram to fine-tune a
  70b model": a size (or a model on this machine) and a memory, fit or GPU word. Training with no
  method named is answered for full fine-tuning, LoRA and QLoRA together.
- **A Hugging Face dataset**: "the dataset owner/name" (the word dataset and an owner/name).
"""

import re

DATA_EXT = r"(?:csv|tsv|jsonl|ndjson|json|parquet)"
_FILE = re.compile(rf"(?:[A-Za-z]:[\\/]|\\\\|/)?[^\s\"'<>|]*?\.{DATA_EXT}\b", re.IGNORECASE)
_FORMATS = {"jsonl": "jsonl", "json lines": "jsonl", "jsonlines": "jsonl", "ndjson": "jsonl",
            "csv": "csv", "tsv": "tsv", "json": "json", "parquet": "parquet"}  # fmt: skip
_TO = re.compile(r"\b(?:to|into|as)\s+(?:an?\s+)?(?:(?P<fmt>json\s*lines|jsonlines|jsonl|ndjson|"
                 r"csv|tsv|json|parquet))\b(?!\.)", re.IGNORECASE)  # fmt: skip
_INSPECT = re.compile(
    r"\b(?:inspect|profile|describe|summari[sz]e|analy[sz]e|examine|explore|look\s+(?:at|into|"
    r"over)|check|validate|audit|stats\s+(?:for|on|of))\b|\bhow\s+many\s+(?:rows|records|"
    r"examples|samples|lines|tokens|columns|fields|duplicates)\b|\b(?:what|which)\s+(?:columns|"
    r"fields)\s+(?:does|do|did|are|is|were|in|has)\b|\bwhat\s+are\s+(?:the\s+)?(?:columns|fields)\b|"
    r"\bwhat(?:'s|\s+is)\s+in\b|\b(?:any|are\s+there|has|have)\s+(?:any\s+)?(?:duplicates|"
    r"personal\s+data|pii|emails?|phone\s+numbers)\b|\btoken\s+count\b|\bcount\s+(?:the\s+)?"
    r"tokens\b", re.IGNORECASE)  # fmt: skip
ASKS_PERSONAL = re.compile(r"\b(?:personal|pii|private|sensitive|e-?mails?|phones?|phone\s+numbers"
                           r"|addresses|identif\w*|gdpr)\b", re.IGNORECASE)  # fmt: skip
_NOT_INSPECT = re.compile(r"\b(?:convert|split|merge|join|shuffle|sample|delete|remove|rename|"
                          r"move|copy|upload|download|open|send|email)\b",
                          re.IGNORECASE)  # fmt: skip
_SPLIT = re.compile(r"\bsplit\b|\btrain\s*/?\s*(?:test|val(?:idation)?)\s+split\b",
                    re.IGNORECASE)  # fmt: skip
_RATIO = re.compile(r"(?<![\w.])(\d{1,2}(?:\.\d)?)\s*%?\s*[/:-]\s*(\d{1,2}(?:\.\d)?)\s*%?"
                    r"(?:\s*[/:-]\s*(\d{1,2}(?:\.\d)?)\s*%?)?(?![\w.])")  # fmt: skip
_TEST_SHARE = re.compile(r"\b(\d{1,2})\s*%\s*(?:for\s+)?(?:a\s+)?(?:test|held[\s-]?out|"
                         r"validation|eval)\b", re.IGNORECASE)  # fmt: skip
_TOKENIZER = (
    re.compile(
        r"\b(?:for|with|using|in|by)\s+(?:the\s+|a\s+)?(?P<model>[\w.-]+(?:\s+[\w.-]+){0,2}?)"
        r"(?:'s)?\s+(?:tokenizer|tokens)\b",
        re.IGNORECASE,
    ),  # fmt: skip
    re.compile(
        r"\btokens?\b.{0,40}?\b(?:for|with|using|by)\s+(?:the\s+|a\s+)?(?P<model>[\w.-]+"
        r"(?:\s+[\w.-]+){0,2}?)\s*(?:'s\s+tokenizer)?\s*[?.!]*$",
        re.IGNORECASE,
    ),  # fmt: skip
)
_NOT_MODEL = frozenset({"each", "every", "a", "the", "this", "that", "my", "its", "all", "file",
                        "dataset", "row", "rows", "line", "lines", "column", "it"})  # fmt: skip

# ------------------------------------------------------------------ a model's memory
_SIZE = re.compile(r"(?<![\w.])\d+(?:\.\d+)?\s*(?:b|bn|billion|m|million)\b|(?<![\w.])\d+\s*x\s*"
                   r"\d+(?:\.\d+)?\s*b\b", re.IGNORECASE)  # fmt: skip
# A memory question says memory ("how much vram", "gpu memory", "enough memory"), or "fit" with
# the model's size, or aims a load verb at a card, a platform or this machine ("run ... on a
# 4090", "fine-tune ... on kaggle", "run on my gpu"). A verb alone is ordinary English: "the 3b
# plan will run late", "what size dataset do I need to fine-tune a 7b model" (both had read as
# one).
_MEMORY = re.compile(
    r"\bhow\s+much\s+(?:gpu\s+)?(?:memory|vram|ram|gpu)\b|\b(?:memory|vram)\s+(?:needed|"
    r"required|requirements?|usage|for|to|of)\b|\bvram\b|\bgpu\s+memory\b|\bhow\s+big\s+(?:a\s+)?"
    r"gpu\b|\bwhich\s+gpu\b|\b(?:enough|fit\s+in(?:to)?)\s+(?:gpu\s+)?(?:memory|vram)\b",
    re.IGNORECASE)  # fmt: skip
_FIT = re.compile(r"\bfits?\b", re.IGNORECASE)
# Not a memory question (2026-10-18, golden v53, neg-293..296): time, speed or cost asked about
# what a model loads where ("how many gpu hours does a 7b fine-tune take on kaggle", "how fast
# does a 7b model run on a 4090", "how much does it cost to run a 70b model on an a100"). Memory
# words or "fit" still make it one; a load verb aimed at a card no longer does.
_OTHER_THAN_MEMORY = re.compile(
    r"\bhow\s+(?:long|fast|quickly)\b|"
    r"\bhow\s+many\s+(?:gpu\s+)?(?:hours?|minutes?|days?|seconds?)\b|"
    r"\bhow\s+much\s+(?:time|money|(?:does|would|will)\s+it\s+cost)\b|\b(?:costs?|price|pricing|"
    r"speed|faster|slower|latency|throughput|tokens?\s+(?:per|a)\s+second)\b",
    re.IGNORECASE)  # fmt: skip
# A card asked about with no model in the words ("how much vram does an a100 have") is a fact about
# the card, not an estimate; "a model" or "an llm" without its size is asked for its size.
_A_MODEL = re.compile(r"\b(?:models?|llms?)\b", re.IGNORECASE)
_LOAD = re.compile(r"\b(?:run|runs|running|train|training|fine-?tun\w*|serve|serving|load|"
                   r"inference)\b", re.IGNORECASE)  # fmt: skip
_METHODS = (("qlora", re.compile(r"\bq-?lora\b", re.I)), ("lora", re.compile(r"\blora\b", re.I)),
            ("full", re.compile(r"\bfull(?:y)?(?:[\s-]+(?:parameter|param))?[\s-]+(?:fine-?tun\w*|"
                                r"training|train)\b|\bpre-?train\w*\b", re.I)),
            ("train", re.compile(r"\b(?:fine-?tun\w*|train(?:ing)?)\b", re.I)),
            ("inference", re.compile(r"\b(?:run|inference|serve|serving|load|chat\s+with)\b",
                                     re.I)))  # fmt: skip
_PRECISION = ((re.compile(r"\b(?:4[\s-]?bit|int4|q4\w*|nf4|awq|gptq)\b", re.I), "int4"),
              (re.compile(r"\b(?:8[\s-]?bit|int8|q8\w*)\b", re.I), "int8"),
              (re.compile(r"\b(?:fp32|float32|full\s+precision)\b", re.I), "fp32"),
              (re.compile(r"\bbf16\b", re.I), "bf16"),
              (re.compile(r"\b(?:fp16|float16|half\s+precision)\b", re.I), "fp16"))  # fmt: skip
_GPU = re.compile(
    r"\b(?:(?:nvidia\s+)?(?:geforce\s+)?(?:rtx\s*)?(?:3060|3070|3080|3090|4060|4070|4080|4090|5090)"
    r"|t4|p100|v100(?:\s+32\s*gb)?|a10g?|l4|l40s|a100(?:\s+80\s*gb)?|h100|h200|a6000|"
    r"\d{1,3}\s*gb(?:\s+(?:gpu|card|vram))?)\b", re.IGNORECASE)  # fmt: skip
_PLATFORM = {"kaggle": "t4", "colab": "t4"}
_TOKENS = re.compile(r"\b(\d+(?:\.\d+)?)\s*(k)?\s*(?:tokens?\s+(?:of\s+)?)?(?:context|sequence|"
                     r"seq(?:uence)?\s+len(?:gth)?|ctx)\b|\b(?:context|seq(?:uence)?(?:\s+len"
                     r"(?:gth)?)?|ctx)\s+(?:of\s+)?(\d+(?:\.\d+)?)\s*(k)?\b",
                     re.IGNORECASE)  # fmt: skip
_BATCH = re.compile(r"\bbatch(?:\s+size)?\s+(?:of\s+)?(\d{1,4})\b|\b(\d{1,4})\s+per\s+batch\b",
                    re.IGNORECASE)  # fmt: skip
_HF_DATASET = re.compile(r"\bdatasets?\b.{0,40}?(?<![\w.-])(?P<id>[A-Za-z0-9][\w.-]{0,38}/"
                         r"[A-Za-z0-9][\w.-]{0,99})|(?<![\w.-])(?P<id2>[A-Za-z0-9][\w.-]{0,38}/"
                         r"[A-Za-z0-9][\w.-]{0,99})\s+datasets?\b", re.IGNORECASE)  # fmt: skip


def dataset_file(text: str) -> str | None:
    """The dataset file the words name (a path or a file name with a dataset extension)."""
    found = _FILE.search(text)
    return found.group(0) if found else None


def inspect_asked(text: str) -> str | None:
    """The words that ask what a named dataset file holds, or None; "... for personal data" when
    the words ask about it, which data.inspect then looks for in more rows."""
    if dataset_file(text) is None or _NOT_INSPECT.search(text) or convert_to(text):
        return None
    from vesper.core.analysiswords import analysis_asked

    if analysis_asked(text):  # a computed answer (a chart, an average): data.analyze's (D2)
        return None
    found = _INSPECT.search(text)
    if found is None:
        return None
    asked = found.group(0).strip()
    if ASKS_PERSONAL.search(text) and not ASKS_PERSONAL.search(asked):
        asked += " for personal data"
    return asked


def split_asked(text: str) -> str | None:
    if dataset_file(text) is None:
        return None
    found = _SPLIT.search(text)
    return found.group(0).strip() if found else None


def split_ratios(text: str) -> str | None:
    """ "90/10", "80/10/10" as written; "20% test" -> "80/20"; None (the default 90/10)."""
    for found in _RATIO.finditer(text):
        parts = [p for p in found.groups() if p]
        try:
            if abs(sum(float(p) for p in parts) - 100) <= 0.5:
                return "/".join(parts)
        except ValueError:
            continue
    found = _TEST_SHARE.search(text)
    if found is not None and 0 < int(found.group(1)) < 100:
        return f"{100 - int(found.group(1))}/{found.group(1)}"
    return None


def convert_to(text: str) -> str | None:
    """The dataset format the words convert a named dataset file to, when it differs from the
    file's own; None otherwise."""
    named = dataset_file(text)
    if named is None or not re.search(r"\b(?:convert|turn|change|save|export|rewrite|transform)\b",
                                      text, re.IGNORECASE):  # fmt: skip
        return None
    for found in _TO.finditer(text):
        fmt = _FORMATS[" ".join(found.group("fmt").lower().split())]
        own = named.rsplit(".", 1)[-1].lower()
        if fmt != _FORMATS.get(own, own):
            return fmt
    return None


def tokenizer(text: str) -> str | None:
    """The model whose tokenizer the words ask for ("for qwen3.5", "with gemma's tokenizer")."""
    for pattern in _TOKENIZER:
        for found in pattern.finditer(text):
            words = " ".join(found.group("model").split())
            if (words and words.split()[0].lower() not in _NOT_MODEL
                    and not re.search(rf"\.{DATA_EXT}\b", words, re.IGNORECASE)):  # fmt: skip
                return words
    return None


def memory_asked(text: str) -> str | None:
    """The words that ask whether a model fits a GPU, or how much memory it needs."""
    sized = _SIZE.search(text)
    if not (sized or _GPU.search(text)) or dataset_file(text):
        return None
    if not sized and not _A_MODEL.search(text):
        return None  # the card's own memory: a fact about it, not an estimate
    found = _MEMORY.search(text)
    if found is None and sized:
        loads = gpu(text) and not _OTHER_THAN_MEMORY.search(text)
        found = _FIT.search(text) or (_LOAD.search(text) if loads else None)
    return found.group(0).strip() if found else None


def model_words(text: str) -> str | None:
    """The model as the words name it: its size, with the name around it ("qwen3 8b")."""
    found = _SIZE.search(text)
    if found is None:
        return None
    name: list[str] = []
    for word in reversed(text[: found.start()].split()[-3:]):
        word = word.strip(",:;")
        if _NAME_STOP.fullmatch(word) or not re.fullmatch(r"[A-Za-z][\w.-]*|\d+(?:\.\d+)?", word):
            break
        name.insert(0, word)
    return " ".join([*name, found.group(0)]).strip()


# Words that end a model's name, read backwards from its size: "can I run llama 3 70b".
_NAME_STOP = re.compile(r"(?i)a|an|the|my|our|for|on|in|of|to|with|fit|fits|run|load|serve|will|"
                        r"can|does|do|would|could|is|i|it|need|needs|needed|full|fine-?tun\w*|"
                        r"train\w*|q?lora|model|a100|t4|gpu|kaggle|colab")  # fmt: skip


def method(text: str) -> str:
    """inference, full, lora, qlora, or "train" (training with no method named: all three)."""
    for name, pattern in _METHODS:
        if pattern.search(text):
            return name
    return "inference"


def precision(text: str) -> str:
    for pattern, name in _PRECISION:
        if pattern.search(text):
            return name
    return ""


_THIS_MACHINE = re.compile(r"\b(?:my|this|our)\s+(?:own\s+)?(?:gpu|graphics\s+card|card|laptop|"
                           r"machine|pc|computer|desktop)\b", re.IGNORECASE)  # fmt: skip


def gpu(text: str) -> str:
    """The card the words name ("t4", "rtx 4090", "24gb"), "this machine" for "my GPU", or ""."""
    found = _GPU.search(text)
    if found is not None:  # "a 24gb card" is the size: the handler says "a 24 GB card"
        return re.sub(r"\s+(?:gpu|card|vram)$", "", " ".join(found.group(0).lower().split()))
    if _THIS_MACHINE.search(text):
        return "this machine"
    for platform, card in _PLATFORM.items():
        if re.search(rf"\b{platform}\b", text, re.IGNORECASE):
            return card
    return ""


def tokens(text: str) -> int:
    found = _TOKENS.search(text)
    if found is None:
        return 0
    value = float(found.group(1) or found.group(3))
    thousands = found.group(2) or found.group(4)
    return int(value * 1024) if thousands else int(value)


def batch(text: str) -> int:
    found = _BATCH.search(text)
    return int(found.group(1) or found.group(2)) if found else 0


def hf_dataset(text: str) -> str | None:
    """owner/name of a Hugging Face dataset, when the words say "dataset" with it."""
    found = _HF_DATASET.search(text)
    if found is None:
        return None
    return (found.group("id") or found.group("id2")).rstrip(".,;:")
