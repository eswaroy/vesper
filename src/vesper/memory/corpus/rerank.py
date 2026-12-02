"""The second stage of retrieval: a cross-encoder reranks the first stage's top hits (top-tier B2).

Row: discriminative. The first stage (BM25 and bge-small, fused) stays as it is: it is fast and
finds the right chunk in its top 5 nine times in ten, but first only half the time. A
cross-encoder reads the question and each candidate together and scores how well the one answers
the other, which a bi-encoder's single vector cannot.

- **Only the owner's approved files** (2026-12-02, ``documents/b2-download-batch.md``): three
  rerankers as ONNX graphs, each pinned by commit, size and SHA-256 (git blob id for small text
  files), fetched by ``vesper rerank setup`` through ``web.download`` into
  ``tools/models/rerank/``. Never pickle, never code. A file that does not match its pin is never
  loaded.
- **bge-reranker-base is quantized here**, as the list says: BAAI publishes only its fp32 graph,
  so onnxruntime's dynamic quantization writes ``model.int8.onnx`` beside it from the verified
  file, and that result's own SHA-256 is pinned in ``DERIVED`` once measured. The fp32 file is
  kept (the owner deletes).
- **On the CPU, off the always-run path:** used only for a question that reaches the owner's
  files, and only once it is admitted by measurement.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from vesper.core import speech
from vesper.core.speech import Pinned

MAX_TOKENS = 512  # question and passage together
BATCH = 8


class RerankError(RuntimeError):
    """A reranker's files are missing, not the pinned ones, or not a graph this code reads."""


@dataclass(frozen=True, slots=True)
class Model:
    name: str
    repo: str
    commit: str
    weights: str  # the ONNX file's path inside the repository
    pins: tuple[Pinned, ...]
    quantize: bool = False  # True: served as int8 made here from the pinned fp32 graph

    @property
    def folder(self) -> str:
        return f"rerank/{self.repo.split('/')[-1]}/{self.commit}"

    def path(self, file: str) -> Path:
        return speech.models_dir() / self.folder / file.rsplit("/", 1)[-1]

    def served(self, *, quantized: bool = True) -> Path:
        """The graph that is loaded: the download, or the int8 graph made here from it
        (``quantized=False``: the pinned fp32 graph itself, for measurement)."""
        weights = self.path(self.weights)
        return weights.with_name("model.int8.onnx") if self.quantize and quantized else weights


def _model(name: str, repo: str, commit: str, weights: tuple[str, int, str],
           tokenizer: tuple[int, str, bool], config: tuple[int, str], *,
           quantize: bool = False) -> Model:  # fmt: skip
    hub = f"https://huggingface.co/{repo}/resolve/{commit}"
    folder = f"rerank/{repo.split('/')[-1]}/{commit}"
    file, size, digest = weights
    pins = (
        Pinned(f"{folder}/{file.rsplit('/', 1)[-1]}", size, digest, f"{hub}/{file}"),
        Pinned(f"{folder}/tokenizer.json", tokenizer[0], tokenizer[1], f"{hub}/tokenizer.json",
               git_blob=tokenizer[2]),
        Pinned(f"{folder}/config.json", config[0], config[1], f"{hub}/config.json",
               git_blob=True),
    )  # fmt: skip
    return Model(name, repo, commit, file, pins, quantize)


# The owner's approved list (2026-12-02). Sizes and hashes from Hugging Face's API at each commit.
MODELS: dict[str, Model] = {
    "minilm": _model(
        "minilm", "cross-encoder/ms-marco-MiniLM-L12-v2",
        "7b0235231ca2674cb8ca8f022859a6eba2b1c968",
        ("onnx/model_qint8_avx512_vnni.onnx", 34_311_898,
         "148a402605f68037609b081d3f4e85154f49cd89f9e93990cfbe8120ae34410c"),
        (711_396, "688882a79f44442ddc1f60d70334a7ff5df0fb47", True),
        (791, "bbc41782cb3876f78241487991bd9c17fb7aa1b4"),
    ),
    "mxbai": _model(
        "mxbai", "mixedbread-ai/mxbai-rerank-base-v1", "800f24c113213a187e65bde9db00c15a2bb12738",
        ("onnx/model_quantized.onnx", 244_290_378,
         "4c2b8acf7c8053c4a1cc0f5625c45939affbd912eedf19998ff8e5c56770858e"),
        (8_649_139, "32f09d02dcb997643f7f1388eb7d695de0d95bef", True),
        (967, "4335ace9f28f73fee50b48a5b142efae33688a48"),
    ),
    "bge": _model(
        "bge", "BAAI/bge-reranker-base", "2cfc18c9415c912f9d8155881c133215df768a70",
        ("onnx/model.onnx", 1_112_459_588,
         "15b9a8c3da82eddf263df571281166e00e9308fe19d077084b642ebfcaf06d2b"),
        (17_098_107, "9eb652ac4e40cc093272bbbe0f55d521cf67570060227109b5cdc20945a4489e", False),
        (799, "ff248a5f7d76e27b10778b3c593c9fba1df4c448"),
        quantize=True,
    ),
}  # fmt: skip

# SHA-256 of a graph made here (quantized), recorded the first time it was made and checked at
# every load after. None: not yet made on this machine, so it is made and then reported.
DERIVED: dict[str, str | None] = {"bge": None}


def problems(name: str, *, quantized: bool = True) -> list[str]:
    """What is wrong with a model's files (empty: every file is there and is the pinned one)."""
    found = speech.verify_models(pins=MODELS[name].pins, setup=f"vesper rerank setup {name}")
    model = MODELS[name]
    if not found and model.quantize and quantized:
        served = model.served()
        if not served.exists():
            found.append(f"{served.name}: not made yet (vesper rerank setup {name})")
        elif DERIVED.get(name) and _sha256(served) != DERIVED[name]:
            found.append(f"{served.name}: not the graph made from the pinned file")
    return found


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def setup(name: str, client: Any = None, resolve: Any = None) -> list[str]:
    """Fetch a model's missing pinned files, check them all, and make its int8 graph if the list
    says so; returns what was fetched or made."""
    model = MODELS[name]
    try:
        done = list(speech.setup_models(client, resolve, pins=model.pins))
    except speech.SpeechModelError as error:
        raise RerankError(str(error)) from None
    if model.quantize and not model.served().exists():
        done.append(f"{model.served().name} (sha256 {quantize(name)})")
    return done


def quantize(name: str) -> str:
    """Write the int8 graph from the verified fp32 one (onnxruntime's dynamic quantization);
    returns its SHA-256. Written beside it under a temporary name, then renamed: never over a
    file, and a stopped run leaves no half graph under the served name."""
    try:
        from onnxruntime.quantization import QuantType, quantize_dynamic
    except ImportError as error:  # onnxruntime's quantizer needs the onnx package
        raise RerankError(
            f"{name}: quantizing needs the onnx package, which is not installed ({error})"
        ) from None

    model = MODELS[name]
    found = speech.verify_models(pins=model.pins)
    if found:
        raise RerankError("; ".join(found))
    served = model.served()
    if served.exists():
        raise RerankError(f"{served.name} is already there")
    partial = served.with_name(served.name + ".partial")
    quantize_dynamic(str(model.path(model.weights)), str(partial), weight_type=QuantType.QInt8)
    partial.replace(served)  # the name is new (checked above): nothing is overwritten
    return _sha256(served)


class Reranker:
    """One logit per (question, passage) pair: higher means the passage answers it better. The
    retriever's ``Reranker`` protocol (``model_name``, ``score``): it reorders its fused top
    ``CANDIDATES`` with this."""

    def __init__(self, session: Any, tokenizer: Any, *, name: str) -> None:
        self.session, self.tokenizer, self.name = session, tokenizer, name
        model = MODELS[name]
        self.model_name = f"{model.repo}@{model.commit[:12]}"
        self.inputs = [i.name for i in session.get_inputs()]

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        out: list[float] = []
        pairs = [(query, passage) for passage in passages]
        for start in range(0, len(pairs), BATCH):
            encodings = self.tokenizer.encode_batch(pairs[start : start + BATCH])
            width = max(len(e.ids) for e in encodings)

            def padded(field: str, encodings: Any = encodings, width: int = width) -> np.ndarray:
                rows = [list(getattr(e, field)) + [0] * (width - len(e.ids)) for e in encodings]
                return np.array(rows, dtype=np.int64)

            fields = {"input_ids": "ids", "attention_mask": "attention_mask",
                      "token_type_ids": "type_ids"}  # fmt: skip
            feed = {name: padded(fields[name]) for name in self.inputs if name in fields}
            logits = np.asarray(self.session.run(None, feed)[0], dtype=np.float64)
            out.extend(float(row[0]) for row in logits.reshape(len(encodings), -1))
        return out


def load(name: str, *, threads: int = 3, quantized: bool = True) -> Reranker:
    """The reranker for an approved model, only from files that match their pins
    (``quantized=False``: a quantized-here model's pinned fp32 graph, for measurement)."""
    found = problems(name, quantized=quantized)
    if found:
        raise RerankError("; ".join(found))
    import onnxruntime as ort
    from tokenizers import Tokenizer

    model = MODELS[name]
    tokenizer = Tokenizer.from_file(str(model.path("tokenizer.json")))
    tokenizer.enable_truncation(max_length=MAX_TOKENS)
    tokenizer.no_padding()
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads
    try:
        session = ort.InferenceSession(
            str(model.served(quantized=quantized)), options, providers=["CPUExecutionProvider"]
        )
    except Exception as error:  # noqa: BLE001 - a graph onnxruntime cannot load is refused
        why = f"{name}: onnxruntime refused the graph ({type(error).__name__})"
        raise RerankError(why) from None
    return Reranker(session, tokenizer, name=name)
