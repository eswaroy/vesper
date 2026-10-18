"""``ml.memory_estimate``: will a model fit on a GPU, for inference or for training (2026-10-17,
feature 8 of the engineer features; documents/engineer-features.md section 8).

**A formula, never a model**, every assumption stated in the result, and measured against
published practice (``eval/golden/memory_fit.yaml``: QLoRA's 65B on one 48 GB GPU, a 7B full
fine-tune that needs more than an 80 GB card, and so on). It answers "about": real frameworks
differ by a few GB; within 15% of the card it says "tight", never "fits".

**What is counted** (bytes):

- the weights: parameters x bytes per parameter (fp32 4, fp16/bf16 2, int8 1, int4 0.5; QLoRA's
  4-bit NF4 with its scales 0.5625);
- training: full fine-tuning with AdamW in mixed precision 16 per parameter (weights 2, gradients
  2, fp32 master weights and two moments 12); LoRA and QLoRA train about 0.5% of the parameters
  (rank 16 on every linear layer: 0.6% of a 7B model, 0.3% of a 65B one) at those 16 bytes each,
  every optimizer state counted on the GPU (QLoRA's paged optimizer may move some to RAM);
- inference: the KV cache, 2 x layers x tokens x batch x hidden x the share of key-value heads
  (a quarter: grouped-query attention, as most current models use) x 2 bytes;
- training activations, gradient checkpointing assumed: tokens x batch x hidden x
  (2 x layers + 34) bytes (Korthikanti et al. 2022: each layer's fp16 input kept, 2sbh, and one
  layer's working set recomputed, 34sbh with flash attention);
- the runtime: 0.5 GB for CUDA's own context, and 10% for fragmentation and workspace.

The model's layers and hidden size come from its own ``config.json`` when the model is on this
machine, else from its size class (stated).
"""

import json
import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

GB = 1024**3
CUDA_CONTEXT_GB = 0.5
FRAGMENTATION = 0.10
TIGHT = 0.85  # above this share of the card, "tight": frameworks differ by a few GB
TRAINABLE_SHARE = 0.005  # LoRA and QLoRA: rank 16 on every linear layer, 0.3-0.6% of a model
KV_SHARE = 0.25  # grouped-query attention: a quarter of the heads hold keys and values
DEFAULT_TOKENS = {"inference": 4096, "full": 2048, "lora": 2048, "qlora": 2048}
BYTES = {"fp32": 4.0, "fp16": 2.0, "bf16": 2.0, "int8": 1.0, "int4": 0.5, "nf4": 0.5625}
DEFAULT_PRECISION = {"inference": "fp16", "full": "bf16", "lora": "bf16", "qlora": "nf4"}
METHODS = ("inference", "full", "lora", "qlora")
# Size classes when no config.json is at hand: (up to billions, layers, hidden).
SHAPES = ((1.5, 24, 2048), (4.5, 32, 2560), (9.5, 32, 4096), (15.0, 40, 5120),
          (36.0, 64, 5120), (80.0, 80, 8192), (math.inf, 96, 12288))  # fmt: skip
# Memory a card offers, GB (the nominal size; the 0.5 GB context is counted on the need side).
GPUS = {
    "t4": 16, "p100": 16, "v100": 16, "v100 32gb": 32, "a10": 24, "a10g": 24, "l4": 24,
    "a100": 40, "a100 80gb": 80, "h100": 80, "h200": 141, "l40s": 48, "a6000": 48,
    "rtx 3060": 12, "rtx 3070": 8, "rtx 3080": 10, "rtx 3090": 24, "rtx 4060": 8,
    "rtx 4070": 12, "rtx 4080": 16, "rtx 4090": 24, "rtx 5090": 32,
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Estimate:
    params_b: float
    method: str
    precision: str
    tokens: int
    batch: int
    layers: int
    hidden: int
    shape_from: str  # "config.json of <folder>", or "size class"
    weights_gb: float
    training_gb: float  # gradients and optimizer states
    cache_gb: float  # inference: the KV cache; training: the activations
    runtime_gb: float
    total_gb: float
    gpu: str
    gpu_gb: float | None
    verdict: str  # "fits", "tight", "does not fit", or "" when no GPU was named

    def as_result(self) -> dict[str, Any]:
        return asdict(self)


def estimate(params_b: float, method: str = "inference", precision: str = "", *,
             tokens: int = 0, batch: int = 1, layers: int = 0, hidden: int = 0,
             shape_from: str = "", gpu: str = "",
             gpu_gb: float | None = None) -> Estimate:  # fmt: skip
    """The memory ``params_b`` billion parameters need for ``method`` at ``precision``."""
    if method not in METHODS:
        raise ValueError(f"method is one of {METHODS}")
    precision = precision or DEFAULT_PRECISION[method]
    if method == "qlora" and precision in ("int4", "nf4"):
        precision = "nf4"
    if precision not in BYTES:
        raise ValueError(f"precision is one of {sorted(BYTES)}")
    tokens = tokens or DEFAULT_TOKENS[method]
    batch = max(1, batch)
    if not (layers and hidden):
        layers, hidden = shape(params_b)
        shape_from = "its size class"
    params = params_b * 1e9
    weights = params * BYTES[precision]
    if method == "full":
        training = params * (16.0 - BYTES[precision]) if precision != "fp32" else params * 12.0
    elif method in ("lora", "qlora"):
        training = params * TRAINABLE_SHARE * 16.0
    else:
        training = 0.0
    if method == "inference":
        cache = 2 * layers * tokens * batch * hidden * KV_SHARE * 2.0
    else:  # Korthikanti et al.'s terms are bytes already: 2sbh per layer kept, 34sbh recomputed
        cache = tokens * batch * hidden * (2 * layers + 34)
    subtotal = (weights + training + cache) / GB
    runtime = CUDA_CONTEXT_GB + FRAGMENTATION * subtotal
    total = subtotal + runtime
    verdict = ""
    if gpu_gb:
        verdict = ("fits" if total <= TIGHT * gpu_gb else "tight" if total <= gpu_gb
                   else "does not fit")  # fmt: skip
    return Estimate(params_b, method, precision, tokens, batch, layers, hidden, shape_from,
                    round(weights / GB, 2), round(training / GB, 2), round(cache / GB, 2),
                    round(runtime, 2), round(total, 2), gpu, gpu_gb, verdict)  # fmt: skip


def shape(params_b: float) -> tuple[int, int]:
    """(layers, hidden) for a model of ``params_b`` billion parameters, by size class."""
    for limit, layers, hidden in SHAPES:
        if params_b <= limit:
            return layers, hidden
    return SHAPES[-1][1], SHAPES[-1][2]


# ------------------------------------------------------------------ reading the model's size
_SIZE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(b|bn|billion|m|million)\b", re.IGNORECASE)
_MOE = re.compile(r"(?<![\w.])(\d+)\s*x\s*(\d+(?:\.\d+)?)\s*b\b", re.IGNORECASE)


# A mixture of experts copies only the feed-forward layers; the experts share the rest. The
# published totals: Mixtral 8x7B 46.7B (Mistral AI, 2023-12-11), 8x22B 141B (2024-04-17), not 56
# and 176. Any other: the feed-forward layers are about 78% of a dense model of the expert's
# size, so N x M is M x (0.22 + 0.78 N): 46.9B and 142B for those two.
MOE_TOTALS = {(8, 7.0): 46.7, (8, 22.0): 141.0}
MOE_SHARED = 0.22


def params_from(words: str) -> float | None:
    """Billions of parameters said in the words ("8B", "1.5 billion", "350M"), or None. A mixture
    of experts ("8x7B") is counted whole, every expert in memory, with what they share once."""
    found = _MOE.search(words)
    if found is not None:
        experts, size = int(found.group(1)), float(found.group(2))
        return MOE_TOTALS.get(
            (experts, size), round(size * (MOE_SHARED + (1 - MOE_SHARED) * experts), 1)
        )
    found = _SIZE.search(words)
    if found is None:
        return None
    value = float(found.group(1))
    return value / 1000.0 if found.group(2).lower().startswith("m") else value


_NOT_GENERATIVE = ("embed", "rerank", "pii", "docling", "minicheck", "bge", "gliner", "kokoro",
                   "parakeet", "whisper")  # fmt: skip


def local_config(words: str, roots: list[Path]) -> tuple[float | None, int, int, str]:
    """(billions, layers, hidden, folder) from a model on this machine whose folder holds every
    word the request names it by, its size included ("qwen3 8b": rlm-qwen3-8b-v0.1, never
    qwen3-embed-local): its config.json, and its safetensors headers for the size. An embedder
    or reranker only when the words say so. (None, 0, 0, "") when none matches."""
    wanted = [w for w in re.split(r"[\s_]+", words.lower()) if w]
    asks_other = any(n in words.lower() for n in _NOT_GENERATIVE)
    for root in roots:
        if not root.is_dir():
            continue
        for folder in sorted(root.iterdir()):
            name = folder.name.lower()
            config = folder / "config.json"
            if not wanted or not config.is_file() or not all(w in name for w in wanted):
                continue
            if not asks_other and any(n in name for n in _NOT_GENERATIVE):
                continue
            try:
                data = json.loads(config.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            data = data.get("text_config", data) if isinstance(data, dict) else {}
            layers = int(data.get("num_hidden_layers") or 0)
            hidden = int(data.get("hidden_size") or 0)
            return _safetensors_billions(folder), layers, hidden, folder.name
    return None, 0, 0, ""


def _safetensors_billions(folder: Path) -> float | None:
    """The parameter count read from the safetensors headers alone (no weight is loaded)."""
    total = 0
    for path in sorted(folder.glob("*.safetensors")):
        try:
            with path.open("rb") as handle:
                size = int.from_bytes(handle.read(8), "little")
                if not 0 < size <= 100_000_000:
                    return None
                header = json.loads(handle.read(size))
        except (OSError, ValueError):
            return None
        for name, tensor in header.items():
            if name == "__metadata__" or not isinstance(tensor, dict):
                continue
            count = 1
            for dim in tensor.get("shape") or []:
                count *= int(dim)
            total += count
    return round(total / 1e9, 3) if total else None


THIS_MACHINE = "this machine"
# Seam for the tests: () -> GB of this machine's card, or None (nvidia-smi, through local_llm).
gpu_reader: Any = None


def _this_machine_gb() -> float | None:
    if gpu_reader is not None:
        return gpu_reader()
    from vesper.core import local_llm

    found = local_llm.read_gpu()
    return round(found.total_mib / 1024, 1) if found is not None else None


def model_roots() -> list[Path]:
    """Model folders on this machine whose config.json gives a model's shape (tests replace)."""
    from vesper.core.paths import home, tools_dir

    return [home() / "models", tools_dir() / "models"]


_LABEL = {"inference": "running it", "full": "full fine-tuning", "lora": "LoRA",
          "qlora": "QLoRA"}  # fmt: skip
_VERDICT = {
    "fits": ", which fits",
    "tight": ", which is tight",
    "does not fit": ", which does not fit",
}


def memory_estimate(asked: str = "", model: str = "", method: str = "inference",
                    precision: str = "", gpu: str = "", tokens: int = 0,
                    batch: int = 0) -> dict[str, Any]:  # fmt: skip
    """ml.memory_estimate's handler: the estimate for each method asked, against the card."""
    from vesper.capabilities.errors import PreconditionError

    params_b = params_from(model)
    local_b, layers, hidden, folder = local_config(model, model_roots()) if model else (
        None, 0, 0, "")  # fmt: skip
    if params_b is None:
        params_b = local_b
    if not params_b:
        raise PreconditionError('say the model\'s size, like "8b" or "70b"')
    gpu_gb = None
    if gpu == THIS_MACHINE:
        gpu_gb = _this_machine_gb()
        if gpu_gb is None:
            raise PreconditionError("this machine's GPU memory could not be read (nvidia-smi)")
    elif gpu:
        gpu_gb = gpu_memory(gpu)
        if gpu_gb is None:
            raise PreconditionError(f"vesper does not know {gpu}'s memory: say it, like 24gb")
    methods = ("full", "lora", "qlora") if method == "train" else (method,)
    estimates = [
        estimate(params_b, m, precision if m != "qlora" else "", tokens=tokens, batch=batch,
                 layers=layers, hidden=hidden, shape_from=f"config.json of {folder}" if folder
                 else "", gpu=gpu, gpu_gb=gpu_gb).as_result()
        for m in methods
    ]  # fmt: skip
    if gpu_gb and re.fullmatch(r"\d+\s*gb", gpu.strip().lower()):
        where = f" on a {gpu_gb:g} GB card"  # named by its size alone
    else:
        where = f" on {gpu} ({gpu_gb:g} GB)" if gpu_gb else ""
    parts = []
    for found in estimates:  # said aloud too: "QLoRA in nf4 needs about 6.7 GB, which fits"
        verdict = _VERDICT.get(found["verdict"], "")
        parts.append(f"{_LABEL[found['method']]} in {found['precision']} needs about "
                     f"{found['total_gb']:.1f} GB{verdict}")  # fmt: skip
    label = model.strip() or f"{params_b:g}B"
    said = f"{label}{where}: " + "; ".join(parts) + "."
    first = estimates[0]
    breakdown = [
        f"{_LABEL[e['method']]}: weights {e['weights_gb']} GB, training states "
        f"{e['training_gb']} GB, {'KV cache' if e['method'] == 'inference' else 'activations'} "
        f"{e['cache_gb']} GB, runtime {e['runtime_gb']} GB"
        for e in estimates
    ]
    assumptions = [
        f"{first['tokens']:,} tokens, batch {first['batch']}; {first['layers']} layers of "
        f"{first['hidden']:,} from {first['shape_from']}",
        "LoRA and QLoRA train about 0.5% of the parameters (rank 16 on every linear layer)",
        "gradient checkpointing and flash attention for training; a quarter of the heads "
        "holding keys and values for inference",
        "within 15% of the card it is tight: frameworks differ by a few GB",
    ]  # fmt: skip
    if _MOE.search(model):
        assumptions.append(f"a mixture of experts: {params_b:g}B in all, every expert in memory, "
                           "the layers they share counted once")  # fmt: skip
    return {"model": label, "params_b": params_b, "estimates": estimates, "said": said,
            "breakdown": breakdown, "assumptions": assumptions}  # fmt: skip


def gpu_memory(name: str) -> float | None:
    """A card's memory in GB by its name, or None."""
    key = " ".join(name.lower().replace("nvidia", "").replace("geforce", "").split())
    key = re.sub(r"^(\d{4})\b", r"rtx \1", key)
    if key in GPUS:
        return float(GPUS[key])
    found = re.search(r"(\d+)\s*gb", key)
    if found is not None:
        return float(found.group(1))
    return None
