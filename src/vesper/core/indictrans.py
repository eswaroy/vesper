"""IndicTrans2 between Telugu and English, on this machine (top-tier E5,
documents/telugu-reading.md).

**Measured, not admitted: nothing on a front door translates until the owner's gate passes.** Today
Telugu is read by rules (``core/telugu.py``) and what they cannot read is said to be unread, because
Qwen wrote fluent, wrong Telugu and Whisper's translation invented content (W12). AI4Bharat's
IndicTrans2 (MIT) was built for India's languages; this module runs its distilled 200M models, both
directions, as ONNX on the CPU.

- **The files** are one person's ONNX export of AI4Bharat's models (``hari31416``, MIT kept),
  chosen because AI4Bharat's own copies are gated and load only through code shipped beside the
  weights, which vesper never runs. Pinned by commit and hash (``BUNDLES``), fetched only by
  ``vesper voice setup --translate`` through ``web.download``. ONNX graphs and tokenizer JSON are
  data; the bundles' ``translate.py`` and ``tokenization_indictrans.py`` are never fetched.
- **The text preparation is ported**, never installed: IndicTransToolkit's ``IndicProcessor``
  (punctuation, digits, placeholders for addresses and long numbers, script unification into
  Devanagari) and the Indic NLP Library's Telugu normaliser, trivial tokeniser, detokeniser and
  transliterator, all MIT, read from their sources and written here for Telugu and English only.
  English uses a smaller tokeniser and detokeniser than Moses's (``tokenize_english``,
  ``detokenize_english``): the differences are in rare punctuation, and the measurement decides.
- **Decoding** is greedy with the decoder's cached keys and values, as the bundle's own helper does.
"""

from __future__ import annotations

import re
import string
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.core.speech import Pinned, SpeechModelError, models_dir, verify_models

TELUGU, ENGLISH = "tel_Telu", "eng_Latn"
READ_TELUGU, WRITE_TELUGU = "telugu-to-english", "english-to-telugu"
_TELUGU_BLOCK, _DEVANAGARI_BLOCK = 0x0C00, 0x0900
_COORDINATED_LAST = 0x6F  # the Indic NLP Library's coordinated range: offsets 0x00-0x6F
_DANDAS = "\u0964\u0965"
MAX_NEW_TOKENS = 128
SETUP = "vesper voice setup --translate"


# ------------------------------------------------------------------ the pinned files
@dataclass(frozen=True, slots=True)
class Bundle:
    repo: str
    commit: str
    folder: str  # under tools/models/
    files: tuple[Pinned, ...]
    source: str  # FLORES code of the words given
    target: str  # FLORES code of the words wanted


def _bundle(repo: str, commit: str, source: str, target: str,
            files: dict[str, tuple[int, str]]) -> Bundle:  # fmt: skip
    folder = f"translate/{repo.split('/', 1)[1]}/{commit}"
    hub = f"https://huggingface.co/{repo}/resolve/{commit}"
    pins = tuple(Pinned(f"{folder}/{name}", size, digest, f"{hub}/{name}",
                        git_blob=len(digest) == 40)
                 for name, (size, digest) in files.items())  # fmt: skip
    return Bundle(repo, commit, folder, pins, source, target)


BUNDLES: dict[str, Bundle] = {
    READ_TELUGU: _bundle(
        "hari31416/indictrans2-indic-en-dist-200M-ONNX-int8",
        "a7ecdc0ba73148c6e1d051ca372332471d8aff4f", TELUGU, ENGLISH, {
            "config.json": (1_370, "35405f014dd62747bf5e6e6bb073df7d28b2e1a0"),
            "generation_config.json": (163, "542cc0f13b067a9bd56e0334c422a1e51de28e19"),
            "tokenizer_meta.json": (70, "5e96ac2a4beb1d7e9eddacc9a216ee72033052ce"),
            "tokenizer_src.json": (23_876_630,
                                   "d15ba1265a61b3b66122aab74e888442093a2c711f51b0f9896108661e1d346c"),
            "tokenizer_tgt.json": (3_899_748, "9391b28a9a7cc193f80d3c0d4c98204d5e81a7b5"),
            "encoder_model.onnx": (831_436,
                                   "79dd1c3d9f90f8bbd48effcc2d150616ac3a97525c8081481f14cd5095567ca6"),
            "encoder_model.onnx.data": (
                120_068_096, "6c402df00dfc45a69607e0231e1e5fd884508b19ca664836c94dd61bfa1ba137"),
            "decoder_model.onnx": (1_585_382,
                                   "845cdbaf0ee97d3c8ddff249a2e2d6e475d7ae1781157fcc6d0d651405bb8dd6"),
            "decoder_with_past_model.onnx": (
                1_398_395, "bcc818db56bc681fab2d50ca31b99dbcb5f82abbce4dccc92946edf5906fa86e"),
            "decoder_shared.onnx.data": (
                110_052_040, "abe939ce4d60bcbb9744790640188686c8af084083eb50d63bdbb7266a325d9a"),
        }),
    WRITE_TELUGU: _bundle(
        "hari31416/indictrans2-en-indic-dist-200M-ONNX-int8",
        "1eaa43a3fb76f382f1b22c76e56f6ab4926ad68b", ENGLISH, TELUGU, {
            "config.json": (1_371, "75dac0ee17edc02e87ef9ea9aba2c4fc71ce6782"),
            "generation_config.json": (163, "542cc0f13b067a9bd56e0334c422a1e51de28e19"),
            "tokenizer_meta.json": (70, "15e3d80e8e4b315abc4f77ce1c7292416582153b"),
            "tokenizer_src.json": (3_906_621, "b70e558656d7f1c767a805a3e6d29f1dbccbfead"),
            "tokenizer_tgt.json": (23_869_629,
                                   "51b05cd37636765e158146534d54452be558df32c6ab06ba4caeecdd0266a580"),
            "encoder_model.onnx": (831_399,
                                   "87c3d6c6fbc48d9d7081927f3bd59915d5443a06cb63460e0d3705bae74de5a9"),
            "encoder_model.onnx.data": (
                73_791_488, "71a4d119514411a3cb3f9d76d2d88d5c4eac7c8e907397d62d5b29e2468a0c16"),
            "decoder_model.onnx": (2_037_502,
                                   "58c0fafb7ba0f343acba8643a386fab08143d49ef24472cefaecc87080f44e75"),
            "decoder_with_past_model.onnx": (
                1_850_479, "a2e9a87ff7563f5fc87fe8102188be37fb66771cf30970e649ca67be7f895497"),
            "decoder_shared.onnx.data": (
                203_048_944, "902314746ac629ae2ff584709c03eecdb0b3f7be4fb70ce0ff1bfbe66f14e574"),
        }),
}  # fmt: skip


def all_pins() -> tuple[Pinned, ...]:
    return tuple(pin for bundle in BUNDLES.values() for pin in bundle.files)


def problems(direction: str | None = None) -> list[str]:
    pins = BUNDLES[direction].files if direction else all_pins()
    return verify_models(pins=pins, setup=SETUP)


def setup(client: Any = None, resolve: Any = None) -> list[str]:
    """Fetch the missing files of both directions, then check every one (``vesper voice setup
    --translate``)."""
    from vesper.core.speech import setup_models

    return setup_models(client, resolve, pins=all_pins())


# ------------------------------------------------------- scripts and the Telugu normaliser
def _shift(text: str, source: int, target: int) -> str:
    out = []
    for c in text:
        offset = ord(c) - source
        out.append(chr(target + offset) if 0 <= offset <= _COORDINATED_LAST and c not in _DANDAS
                   else c)  # fmt: skip
    return "".join(out)


def to_devanagari(text: str) -> str:
    """Telugu letters to the Devanagari letter in the same place of its block (IndicTrans2's
    script unification; the Indic NLP Library's ``UnicodeIndicTransliterator``)."""
    return _shift(text, _TELUGU_BLOCK, _DEVANAGARI_BLOCK)


def from_devanagari(text: str) -> str:
    return _shift(text, _DEVANAGARI_BLOCK, _TELUGU_BLOCK)


_REMOVED = ("\ufeff", "\ufffe", "\u2060", "\u00ad", "\u200c", "\u200d")
_PUNCTUATION_FOLD = (("„", '"'), ("“", '"'), ("”", '"'), ("–", "-"), ("—", " - "), ("´", "'"),
                     ("‘", "'"), ("‚", "'"), ("’", "'"), ("''", '"'), ("´´", '"'),
                     ("…", "..."))  # fmt: skip
_TELUGU_COLON = re.compile("([\u0c00-\u0c7f]):")


def normalize_telugu(text: str) -> str:
    """The Indic NLP Library's ``TeluguNormalizer`` with its defaults (nasals, chandras kept)."""
    for mark in _REMOVED:
        text = text.replace(mark, "")
    text = text.replace("\u200b", " ").replace("\u00a0", " ")
    for old, new in _PUNCTUATION_FOLD:
        text = text.replace(old, new)
    text = text.replace("\u0c64", "\u0964").replace("\u0c65", "\u0965")
    text = text.replace("\u0c46\u0c56", "\u0c48")
    return _TELUGU_COLON.sub("\\1\u0c03", text)


# ------------------------------------------------------------------ the Indic tokeniser
_INDIC_PUNCTUATION = re.compile("([" + re.escape(string.punctuation) + _DANDAS + "])")
_NUMBER_RUN = re.compile(r"([0-9]+ [,.:/] )+[0-9]+")


def _join_numbers(text: str) -> str:
    out, last = [], 0
    for match in _NUMBER_RUN.finditer(text):
        out.append(text[last : match.start()])
        out.append(match.group(0).replace(" ", ""))
        last = match.end()
    out.append(text[last:])
    return "".join(out)


def tokenize_indic(text: str) -> list[str]:
    """``indic_tokenize.trivial_tokenize``: punctuation apart, a run of digits and
    separators whole."""
    spaced = _INDIC_PUNCTUATION.sub(r" \1 ", text.replace("\t", " "))
    return _join_numbers(re.sub(" +", " ", spaced).strip(" ")).split(" ")


_LEFT_ATTACH = re.compile(r" ([!%)\]},.:;>?" + _DANDAS + "])")
_RIGHT_ATTACH = re.compile(r"([#$(\[{<@]) ")
_BOTH_ATTACH = re.compile(r" ([-/\\]) ")


def detokenize_indic(text: str) -> str:
    """``indic_detokenize.trivial_detokenize``."""
    text = _join_numbers(text)
    text = _LEFT_ATTACH.sub(r"\1", _BOTH_ATTACH.sub(r"\1", text))
    text = _RIGHT_ATTACH.sub(r"\1", text)
    for quote in "'\"`":
        marks, seen = [], 0
        for c in text:
            if c == quote:
                marks.append("@RA" if seen % 2 == 0 else "@LA")
                seen += 1
            else:
                marks.append(c)
        text = ("".join(marks).replace("@RA ", quote).replace(" @LA", quote)
                .replace("@RA", quote).replace("@LA", quote))  # fmt: skip
    return text


# ------------------------------------------------------------------ English, smaller than Moses
_NONBREAKING = frozenset({"Mr", "Mrs", "Ms", "Dr", "St", "Prof", "Sr", "Jr", "vs", "etc", "e.g",
                          "i.e", "No", "Mt", "Ave", "Rd"})  # fmt: skip
_SPECIAL = re.compile(r"([^\w\s.'`,\-])")


def tokenize_english(text: str) -> list[str]:
    """Moses's English tokeniser in short: symbols apart, commas not between digits apart,
    contractions as Moses splits them ("What's" -> "What 's"), and a full stop apart only where a
    sentence ends: never from an abbreviation ("a.m.", "Dr.")."""
    text = " ".join(text.split())
    text = _SPECIAL.sub(r" \1 ", text)
    text = re.sub(r"([^\d]),", r"\1 , ", text)
    text = re.sub(r",([^\d])", r" , \1", text)
    text = re.sub(r"([^A-Za-z])'([^A-Za-z])", r"\1 ' \2", text)
    text = re.sub(r"([^A-Za-z\d])'([A-Za-z])", r"\1 ' \2", text)
    text = re.sub(r"([A-Za-z])'([^A-Za-z])", r"\1 ' \2", text)
    text = re.sub(r"([A-Za-z])'([A-Za-z])", r"\1 '\2", text)
    words = text.split()
    out: list[str] = []
    for i, word in enumerate(words):
        stem = word[:-1]
        if word.endswith(".") and stem and not _keeps_its_stop(stem, words[i + 1 :]):
            out.extend((stem, "."))
        else:
            out.append(word)
    return out


def _keeps_its_stop(stem: str, rest: list[str]) -> bool:
    if "." in stem and any(c.isalpha() for c in stem):
        return True  # "a.m.", "U.S."
    if stem in _NONBREAKING or (len(stem) == 1 and stem.isupper()):
        return bool(rest)
    return bool(rest) and rest[0][:1].islower()


_ATTACH_LEFT = frozenset({".", ",", "?", "!", ":", ";", "%", ")", "]", "}"})
_CONTRACTIONS = (
    "'s",
    "'re",
    "'ve",
    "'ll",
    "'m",
    "'d",
    "n't",
    "'S",
    "'RE",
    "'VE",
    "'LL",
    "'M",
    "'D",
)


def detokenize_english(pieces: list[str]) -> str:
    """Moses's English detokeniser in short; a full stop after a word ending in one is dropped."""
    out = ""
    quotes = 0
    attach_next = False
    for piece in pieces:
        if not piece:
            continue
        if piece == "." and out.endswith("."):
            continue
        if piece == '"':
            quotes += 1
            if quotes % 2:
                out += ("" if not out else " ") + piece
                attach_next = True
            else:
                out += piece
            continue
        if attach_next or not out or piece in _ATTACH_LEFT or piece.startswith(_CONTRACTIONS):
            out += piece
        else:
            out += " " + piece
        attach_next = piece in {"(", "[", "{", "$"}
    return out


# ------------------------------------------------------- IndicProcessor, for two languages
_DIGITS = {ord(c): str(i % 10) for i, c in enumerate(
    "\u0c66\u0c67\u0c68\u0c69\u0c6a\u0c6b\u0c6c\u0c6d\u0c6e\u0c6f"
    "\u0966\u0967\u0968\u0969\u096a\u096b\u096c\u096d\u096e\u096f")}  # fmt: skip
_PUNC_REPLACEMENTS = (
    (re.compile(r"\r"), ""), (re.compile(r"\(\s*"), "("), (re.compile(r"\s*\)"), ")"),
    (re.compile(r"\s:\s?"), ":"), (re.compile(r"\s;\s?"), ";"), (re.compile("[`´‘‚’]"), "'"),
    (re.compile("[„“”«»]"), '"'), (re.compile("[–—]"), "-"), (re.compile(r"\.\.\."), "..."),
    (re.compile(" %"), "%"), (re.compile(r" [?!;]"), lambda m: m.group(0).strip()),
)  # fmt: skip
_URL = re.compile(
    r"\b(?<![\w/.])(?:(?:https?|ftp)://)?(?:(?:[\w-]+\.)+(?!\.))(?:[\w/\-?#&=%.]+)+(?!\.\w+)\b"
)
_NUMERAL = re.compile(
    r"(~?\d+\.?\d*\s?%?\s?-?\s?~?\d+\.?\d*\s?%|~?\d+%|\d+[-\/.,:']\d+[-\/.,:'+]\d+(?:\.\d+)?"
    r"|\d+[-\/.:'+]\d+(?:\.\d+)?)")  # fmt: skip
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}")
_OTHER = re.compile(r"[A-Za-z0-9]*[#|@]\w+")
_DEVANAGARI_ID_SPELLINGS = ("आईडी", "आई . डी . ", "आई . डी .", "आई. डी. ", "आई. डी.", "आय. डी. ",
                            "आय. डी.", "आय . डी . ", "आय . डी .", "आइ . डी . ", "आइ . डी .",
                            "आइ. डी. ", "आइ. डी.", "ऐटि", "आयडी", "ऐडि", "आइडि")  # fmt: skip


def _punctuation(text: str) -> str:
    for pattern, replacement in _PUNC_REPLACEMENTS:
        text = pattern.sub(replacement, text)
    text = re.sub(" {2,}", " ", text)
    text = re.sub(r"\) ([.!:?;,])", r")\1", text)
    text = re.sub(r"(\d) %", r"\1%", text)
    text = re.sub(r"\"([,.]+)", r'\1"', text)
    return re.sub(r"(\d) (\d)", r"\1.\2", text).strip()


def _placeholders(text: str) -> tuple[str, dict[str, str]]:
    """Addresses, long numbers and handles stand aside as <IDn> while the model reads, and every
    spelling the model is known to write such a mark back in is mapped to the original."""
    mapping: dict[str, str] = {}
    serial = 1
    for pattern in (_EMAIL, _URL, _NUMERAL, _OTHER):
        for found in dict.fromkeys(pattern.findall(text)):
            if pattern is _URL and len(found.replace(".", "")) < 4:
                continue
            if (
                pattern is _NUMERAL
                and len(found.replace(" ", "").replace(".", "").replace(":", "")) < 4
            ):
                continue
            for mark in ("ID", "id"):
                for shape in ("<{m}{n}>", "< {m}{n} >", "[{m}{n}]", "[ {m}{n} ]", "[{m} {n}]",
                              "<{m}{n}]", "< {m}{n}]", "<{m}{n} ]"):  # fmt: skip
                    mapping[shape.format(m=mark, n=serial)] = found
            for spelling in _DEVANAGARI_ID_SPELLINGS:
                for shape in ("<{m}{n}>", "< {m}{n} >", "< {m} {n} >", "<{m} {n}]", "< {m} {n} ]",
                              "[{m}{n}]", "[{m} {n}]", "[ {m}{n} ]", "[ {m} {n} ]", "{m} {n}",
                              "{m}{n}"):  # fmt: skip
                    mapping[shape.format(m=spelling, n=serial)] = found
            text = text.replace(found, f"<ID{serial}>")
            serial += 1
    return re.sub(r"\s+", " ", text).replace(">/", ">").replace("]/", "]"), mapping


@dataclass(frozen=True, slots=True)
class Prepared:
    text: str  # what the source tokeniser reads: "tel_Telu eng_Latn ..."
    placeholders: dict[str, str] = field(default_factory=dict)


def prepare(text: str, source: str, target: str) -> Prepared:
    """``IndicProcessor.preprocess_batch`` for one sentence (inference: placeholders on)."""
    text = _punctuation(text).translate(_DIGITS)
    text, placeholders = _placeholders(text)
    if source == ENGLISH:
        body = " ".join(tokenize_english(text.strip()))
    elif source == TELUGU:
        body = to_devanagari(" ".join(tokenize_indic(normalize_telugu(text.strip()))))
        body = body.replace(" ् ", "्")
    else:
        raise ValueError(f"only {TELUGU} and {ENGLISH} are prepared here, not {source}")
    return Prepared(f"{source} {target} {body.strip()}", placeholders)


def finish(decoded: str, target: str, placeholders: dict[str, str]) -> str:
    """``IndicProcessor.postprocess_batch`` for one sentence."""
    for mark, original in placeholders.items():
        decoded = decoded.replace(mark, original)
    if target == ENGLISH:
        return _AM_PM.sub(r"\1m", detokenize_english(decoded.split(" ")))
    return detokenize_indic(from_devanagari(decoded))


# The model writes "six p. m." and "8 a.m."; vesper's time readers take "pm" and "am".
_AM_PM = re.compile(r"\b([ap])\. ?m\.(?=\s|$)")


# ------------------------------------------------------------------ the round trip's measure
def chrf(hypothesis: str, reference: str, *, order: int = 6, beta: float = 2.0) -> float:
    """Character n-gram F-score, 0-100 (Popovic 2015): n-grams of 1 to ``order`` characters with
    spaces removed, precision and recall averaged over the orders, recall weighted ``beta``."""
    from collections import Counter

    hyp, ref = "".join(hypothesis.split()), "".join(reference.split())
    precisions, recalls = [], []
    for n in range(1, order + 1):
        h = Counter(hyp[i : i + n] for i in range(len(hyp) - n + 1))
        r = Counter(ref[i : i + n] for i in range(len(ref) - n + 1))
        if not h or not r:
            continue
        common = sum((h & r).values())
        precisions.append(common / sum(h.values()))
        recalls.append(common / sum(r.values()))
    if not precisions:
        return 0.0
    p, r = sum(precisions) / len(precisions), sum(recalls) / len(recalls)
    if p == 0 and r == 0:
        return 0.0
    return 100 * (1 + beta**2) * p * r / (beta**2 * p + r)


# ------------------------------------------------------------------ the model
@dataclass(frozen=True, slots=True)
class Translation:
    text: str
    prepared: str
    tokens: int
    ms: float


class Translator:
    """One direction of IndicTrans2, its files checked against their pins before loading."""

    def __init__(self, direction: str, *, threads: int = 2, folder: Path | None = None) -> None:
        import json

        import onnxruntime as ort
        from tokenizers import Tokenizer

        if folder is None:
            found = problems(direction)
            if found:
                raise SpeechModelError("; ".join(found))
            folder = models_dir() / BUNDLES[direction].folder
        self.bundle = BUNDLES[direction]
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        options.inter_op_num_threads = 1

        def session(name: str) -> Any:
            return ort.InferenceSession(str(folder / name), sess_options=options,
                                        providers=["CPUExecutionProvider"])  # fmt: skip

        self._encoder = session("encoder_model.onnx")
        self._first = session("decoder_model.onnx")
        self._next = session("decoder_with_past_model.onnx")
        self._layers = (len(self._first.get_outputs()) - 1) // 4
        self._source = Tokenizer.from_file(str(folder / "tokenizer_src.json"))
        self._target = Tokenizer.from_file(str(folder / "tokenizer_tgt.json"))
        meta = json.loads((folder / "tokenizer_meta.json").read_text(encoding="utf-8"))
        generation = json.loads((folder / "generation_config.json").read_text(encoding="utf-8"))
        self._source_size, self._target_size = (
            int(meta["src_dict_size"]),
            int(meta["tgt_dict_size"]),
        )
        self._unknown = int(meta["unk_id"])
        self._start = int(generation.get("decoder_start_token_id", 2))
        self._end = int(generation.get("eos_token_id", 2))

    def translate(self, text: str, *, max_new_tokens: int = MAX_NEW_TOKENS) -> Translation:
        import numpy as np

        started = time.perf_counter()
        prepared = prepare(text, self.bundle.source, self.bundle.target)
        encoded = self._source.encode(prepared.text)
        ids = np.array([[i if i < self._source_size else self._unknown for i in encoded.ids]],
                       dtype=np.int64)  # fmt: skip
        mask = np.array([encoded.attention_mask], dtype=np.int64)
        hidden = self._encoder.run(
            ["last_hidden_state"], {"input_ids": ids, "attention_mask": mask}
        )[0]
        out = [self._start]
        step = np.array([[self._start]], dtype=np.int64)
        past: list[Any] = []
        for i in range(max_new_tokens):
            if i == 0:
                result = self._first.run(None, {"input_ids": step, "encoder_hidden_states": hidden,
                                                "encoder_attention_mask": mask})  # fmt: skip
            else:
                feed = {"input_ids": step, "encoder_attention_mask": mask}
                for layer in range(self._layers):
                    base = layer * 4
                    feed[f"past_key_values.{layer}.decoder.key"] = past[base]
                    feed[f"past_key_values.{layer}.decoder.value"] = past[base + 1]
                    feed[f"past_key_values.{layer}.encoder.key"] = past[base + 2]
                    feed[f"past_key_values.{layer}.encoder.value"] = past[base + 3]
                result = self._next.run(None, feed)
            logits, fresh = result[0], list(result[1:])
            # The cached step returns only the decoder's own keys and values: the encoder's stay.
            past = fresh if i == 0 or len(fresh) == len(past) else _keep_encoder(past, fresh)
            chosen = int(np.argmax(logits[0, -1, :]))
            out.append(chosen)
            if chosen == self._end:
                break
            step = np.array([[chosen]], dtype=np.int64)
        safe = [i if i < self._target_size else self._unknown for i in out]
        decoded = self._target.decode(safe, skip_special_tokens=True)
        finished = finish(decoded, self.bundle.target, prepared.placeholders)
        return Translation(
            finished, prepared.text, len(out) - 1, (time.perf_counter() - started) * 1000
        )


def _keep_encoder(past: list[Any], fresh: list[Any]) -> list[Any]:
    """Interleave a cached step's decoder keys and values with the encoder's from before."""
    kept: list[Any] = []
    for layer in range(len(fresh) // 2):
        kept += [fresh[2 * layer], fresh[2 * layer + 1], past[4 * layer + 2], past[4 * layer + 3]]
    return kept
