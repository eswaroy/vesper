"""The local model rung: Qwen3.5-2B on this machine, never more than it can safely hold.

The owner's decision (2026-10-03): after Gemini and Groq, a local model answers; it is also the
only model that may answer a request rated HIGH or CRITICAL, because nothing it reads leaves the
machine. Two quantisations of the same model, ``Qwen_Qwen3.5-2B-Q4_K_M.gguf`` (preferred) and
``Qwen_Qwen3.5-2B-IQ3_M.gguf`` (smaller), run by llama.cpp's own ``llama-server`` (b11371, CUDA
12.4, ``tools/llama.cpp/SOURCE.txt``) as a separate process on 127.0.0.1, speaking the same
OpenAI-style API as the hosted rungs. A separate process means a crash in the model can never
take vesper down, and vesper can stop it at any moment.

**The owner's rule: the system must never crash.** Measured on this laptop (MX450, 2 GB; 16 GB
RAM; i7-1195G7), 2026-10-03:

=========================  ==========  ==========  ===========  ==========
mode                       GPU peak    RAM held    800 tokens   answer
=========================  ==========  ==========  ===========  ==========
Q4_K_M, all on the GPU     1,459 MiB   ~0.97 GB    4.4 s        40 tok/s
IQ3_M, all on the GPU      1,261 MiB   ~0.99 GB    5.2 s        39 tok/s
Q4_K_M, CPU only           0           ~2.2 GB     11 s         14 tok/s
=========================  ==========  ==========  ===========  ==========

So, in order (``Limits`` holds every number):

1. **Before starting**, from ``nvidia-smi`` and Windows' free-memory count: Q4_K_M on the GPU if
   its measured need (x1.10) fits in 80% of the card and leaves 256 MiB free; else IQ3_M on the
   GPU on the same test (the owner's "switch to IQ3_M"); else the CPU (Q4_K_M, then IQ3_M); and
   never at all if less than 1.5 GB of RAM would remain for everything else.
2. **While it runs**, a watchdog every 2 s stops it at once when the whole card passes 92% of
   its memory, the GPU reaches 87 C, or free RAM falls under 1 GB; the next start then takes the
   next step down that list (Q4 GPU -> IQ3 GPU -> CPU). The steps never climb back on their own
   within one vesper process.
3. **Always**: a Windows job object caps the server's committed memory (3.5 GB on the GPU, 2.5 GB
   on the CPU: measured peaks 2.85 and 1.32 GB with a 3,000-token prompt) and kills it if vesper
   exits or crashes, so it can never be left holding the GPU; below-normal priority; 3 threads
   (one core stays free); one request at a time; a 4,096-token context; at most 1,024 tokens per
   answer; no prompt cache in RAM (its default is 8 GB); unloaded after 10 idle minutes.

Each GGUF file is checked against its pinned SHA-256 before its first start in a process.

**Several model families, one server (2026-10-07, `documents/local-models-decision.md`).** The
owner added two small specialists beside Qwen3.5-2B: Gemma 3 1B-it (coding, summarizing,
teaching) and OLMo-2-0425-1B-Instruct (math). Each is a ``Family`` with its own pinned files and
its own footprint, measured on this laptop the same way (whole-card peak, RAM held):

=========================  ==========  ===========  ===========  ===========  ==========
2026-10-07, battery        GPU peak    RAM (GPU)    RAM (CPU)    ~1,000 tok   answer GPU
=========================  ==========  ===========  ===========  ===========  ==========
Qwen3.5-2B Q4_K_M          1,459 MiB   ~0.99 GB     ~2.0 GB      2.9 s        38-43 tok/s
Gemma 3 1B-it Q4_K_M       925 MiB     ~0.91 GB     ~1.0 GB      1.6-1.7 s    58-62 tok/s
OLMo 2 1B Q4_K_M           1,423 MiB   ~0.75 GB     ~1.9 GB      2.0 s        63-68 tok/s
=========================  ==========  ===========  ===========  ===========  ==========

(OLMo's peak is nearly Qwen's: its 4,096-token cache is large, 16 layers with no grouped-query
attention.) **One server runs at a time**: a request for another family stops the running one
and starts the asked one (a swap: one load, 1.6-4.6 s measured warm); ``Limits`` is unchanged,
applied to each family's own measured need; a safety stop steps only that family down. Two
models never share the card: no two of these fit in the 80% of it the rung may take.

**The CPU mode runs llama.cpp's CPU-only build** (``tools/llama.cpp-cpu``, the same release):
the CUDA build with the GPU hidden crashed with an access violation in 15 of 39 CPU runs here,
all three families alike; the CPU-only build in 0 of 28, at the same speed. Without it the CPU
mode is refused, never run on the CUDA build.

**One model per machine (top-tier B3, 2026-12-04, ``core/llmlease.py``).** Each vesper process
had its own server, so two front doors asking at once ran two copies (the second on the CPU). Now
the first process that needs a family starts it and publishes it; another process borrows it
(checked first: the owner is alive and the port answers as that model), counts its requests as
use so the owner never idles it out under them, and never stops it. Only one process starts a
family at a time. The owner's job object, watchdog and limits are unchanged; when it exits its
server goes, and the next request elsewhere starts one again.
"""

import contextlib
import hashlib
import os
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MODEL_FOLDER = "qwen3.5-gguf-local"  # under the repository's models/ (kept out of git)
MODEL_FAMILY = "qwen3.5-2b"


@dataclass(frozen=True, slots=True)
class Variant:
    name: str
    file: str
    sha256: str
    size: int
    gpu_mib: int  # measured peak whole-card use with every layer on the GPU (2026-10-03)
    host_gpu_mb: int  # RAM the server holds then
    host_cpu_mb: int  # RAM the server holds on the CPU alone
    family: str = MODEL_FAMILY  # the Family (and provider_config ``model``) it belongs to

    @property
    def model_id(self) -> str:
        return f"{self.family}-{self.name}"


VARIANTS: tuple[Variant, ...] = (
    Variant("q4_k_m", "Qwen_Qwen3.5-2B-Q4_K_M.gguf",
            "57a1085840f497d764a7fc5d346922dbde961efb54cc792ea81d694fd846a1d8", 1_396_198_496,
            gpu_mib=1459, host_gpu_mb=1000, host_cpu_mb=2200),
    Variant("iq3_m", "Qwen_Qwen3.5-2B-IQ3_M.gguf",
            "17a10e2a91e5169d45b70290b3fa5008ed3e4733d8b0ddc983226d2560cf4c40", 1_187_859_552,
            gpu_mib=1261, host_gpu_mb=1000, host_cpu_mb=2000),
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Family:
    """One local model: the folder under ``models/`` holding its pinned files, in order of
    preference. ``model`` is the ``provider_config`` model id of the rung that serves it."""

    model: str
    folder: str
    variants: tuple[Variant, ...]


QWEN = Family(MODEL_FAMILY, MODEL_FOLDER, VARIANTS)
# Measured 2026-10-07 with the server's own flags (the table above): GPU peak whole-card, RAM the
# server's working set at its peak (CPU mode: the CPU-only build). Provenance from the Hub's
# download record, checked against the Hub's listing at that commit and a SHA-256 taken here.
GEMMA3 = Family("gemma-3-1b-it", "gemma-3-1b-it", (
    # ggml-org/gemma-3-1b-it-GGUF at f9c28bcd85737ffc5aef028638d3341d49869c27
    Variant("q4_k_m", "gemma-3-1b-it-Q4_K_M.gguf",
            "8ccc5cd1f1b3602548715ae25a66ed73fd5dc68a210412eea643eb20eb75a135", 806_058_240,
            gpu_mib=925, host_gpu_mb=950, host_cpu_mb=1100, family="gemma-3-1b-it"),
))  # fmt: skip
OLMO2 = Family("olmo-2-0425-1b-instruct", "olmo-2-1b", (
    # allenai/OLMo-2-0425-1B-Instruct-GGUF at 62f8c199538474c3e33ed5d7e0580abd66686a27
    Variant("q4_k_m", "OLMo-2-0425-1B-Instruct-Q4_K_M.gguf",
            "abd8187934a438fbf7cfff0a1de5b9d2793ce913f158794df1951dcba6c93cc6", 935_515_296,
            gpu_mib=1423, host_gpu_mb=800, host_cpu_mb=2000, family="olmo-2-0425-1b-instruct"),
))  # fmt: skip
FAMILIES: dict[str, Family] = {family.model: family for family in (QWEN, GEMMA3, OLMO2)}


@dataclass(frozen=True, slots=True)
class Adapter:
    """A LoRA adapter for one family (top-tier C3: the reader), in ``adapters/`` beside the
    family's files. Loaded at start without being applied (``--lora-init-without-apply``): a
    request asks for it by id (``LocalModel.adapter_id``); every other request is the base model."""

    name: str
    file: str
    sha256: str
    size: int
    family: str = MODEL_FAMILY


# Pinned only once the owner has seen a trained file's name, size and hash and approved it
# (the owner's answer, 2026-12-04): nothing is loaded that is not here. The reader (top-tier C3):
# the size and SHA-256 its Kaggle run's own log printed (run reader-d2d704374ac5, 2026-12-04),
# placed by `vesper reader fetch` on the owner's word of 2026-12-06. Loaded unapplied: only a
# request that asks for it by id reads with it, and a local reading still never dispatches.
ADAPTERS: tuple[Adapter, ...] = (
    Adapter("reader", "reader-lora.gguf",
            "077ee2703de365a9a5bafdd3fcf8015d0c9c781554bf7a6e62b20985d00bf3d1", 21_837_152),
)  # fmt: skip


def family_for(model: str) -> Family:
    """The family a rung's ``model`` names; refused (never guessed) when there is none."""
    try:
        return FAMILIES[model]
    except KeyError:
        raise LocalModelUnavailable(f"{model!r} is not a local model vesper knows") from None


@dataclass(frozen=True, slots=True)
class Limits:
    """Every safety number in one place."""

    gpu_share: float = 0.80  # the model may take at most this share of the card
    gpu_reserve_mib: int = 256  # always left free on the card for everything else
    gpu_headroom: float = 1.10  # measured need x this before a start is allowed
    gpu_stop_share: float = 0.92  # whole-card use above this stops the model at once
    gpu_stop_temp_c: int = 87  # and so does this temperature
    ram_floor_mb: int = 1536  # never start if less than this would remain available
    ram_stop_mb: int = 1024  # stop at once when available RAM falls under this
    commit_gpu_mb: int = 3584  # hard cap on the server's committed memory (job object)
    commit_cpu_mb: int = 2560
    ctx: int = 4096
    max_tokens: int = 1024
    threads: int = max(1, (os.cpu_count() or 2) // 2 - 1)  # physical cores less one
    idle_s: float = 600.0
    start_timeout_s: float = 300.0  # a new driver compiles CUDA kernels once: 227 s measured
    watch_s: float = 2.0
    # B5 (top-tier plan, 2026-11-28): the host-RAM prompt cache and the spacing of the context
    # checkpoints a hybrid model's prefix is reused from (None = the server's own default).
    # Qwen3.5-2B is hybrid (its header's ssm keys): one slot holds one prompt's state, so a
    # reading and an answer evicted each other and every prompt was read from nothing. 192 MiB
    # measured (`vesper eval --prefix-reuse`, AC): a reading's first word 2.3-3.5 s -> 0.67 s, an
    # answer's -> 0.21 s; answers byte-identical, readings the same decision; closer checkpoints
    # added nothing. In the server's memory only: never on disk, gone when it stops.
    cache_ram_mib: int = 192
    checkpoint_min_step: int | None = None

    def __post_init__(self) -> None:
        ceiling = min(self.commit_gpu_mb, self.commit_cpu_mb) // 10
        if not 0 <= self.cache_ram_mib <= ceiling:
            raise ValueError(f"cache_ram_mib must be 0 to {ceiling} (a tenth of the memory cap)")
        if self.checkpoint_min_step is not None and self.checkpoint_min_step < 0:
            raise ValueError("checkpoint_min_step must be 0 or more")


LIMITS = Limits()
BLIND_LIMIT = 3  # GPU readings in a row without an answer before a model on it is stopped


# How every refusal by the limits begins (the memory floor, the card's room): `vesper demo` tells
# it apart from a model that is not there.
UNSAFE_NOW = "the local model cannot run safely now"


class LocalModelUnavailable(RuntimeError):
    """The local model cannot run safely now (or at all); the reason is the message."""


@dataclass(frozen=True, slots=True)
class Gpu:
    total_mib: int
    used_mib: int
    temp_c: int


@dataclass(frozen=True, slots=True)
class Choice:
    variant: Variant
    device: str  # "gpu" | "cpu"
    why: str
    step: int  # its place in the order of preference (0 = Q4_K_M on the GPU)

    @property
    def label(self) -> str:
        return f"{self.variant.model_id} on the {self.device.upper()}"


def options(family: Family | None = None) -> list[tuple[Variant, str]]:
    """The order of preference: every variant on the GPU, then every variant on the CPU."""
    variants = (family or QWEN).variants
    return [(v, "gpu") for v in variants] + [(v, "cpu") for v in variants]


def choose(gpu: Gpu | None, ram_mb: int, limits: Limits = LIMITS, *, skip: int = 0,
           present: Callable[[Variant], bool] = lambda v: True,
           family: Family | None = None, cuda_build: bool = True) -> Choice | str:  # fmt: skip
    """The first safe option at or after ``skip``, or why none is (pure: the tests use it).
    ``family`` is Qwen3.5-2B unless named: every family meets the same ``limits`` with its own
    measured need. ``cuda_build``: whether llama.cpp's CUDA build is installed; without it (vesper
    setup installs the CPU build alone for an old driver or a small card) the card is not used."""
    family = family or QWEN
    refused: list[str] = []
    for step, (variant, device) in enumerate(options(family)):
        if step < skip:
            continue
        if not present(variant):
            refused.append(f"{variant.file} is not in models/{family.folder}")
            continue
        if device == "gpu":
            if gpu is None:
                refused.append("no NVIDIA GPU to use")
                continue
            if not cuda_build:
                refused.append("llama.cpp's CUDA build is not installed (the CPU build is)")
                continue
            if gpu.temp_c >= limits.gpu_stop_temp_c:
                refused.append(f"the GPU is at {gpu.temp_c} C")
                continue
            allowed = min(gpu.total_mib * limits.gpu_share, gpu.total_mib - limits.gpu_reserve_mib)
            need = gpu.used_mib + variant.gpu_mib * limits.gpu_headroom
            if need > allowed:
                refused.append(f"{variant.name} on the GPU needs ~{need:.0f} MiB of the card, "
                               f"over the {allowed:.0f} MiB limit")  # fmt: skip
                continue
            left = ram_mb - variant.host_gpu_mb
            why = (f"GPU: ~{need:.0f} of {allowed:.0f} MiB allowed ({gpu.used_mib} MiB already "
                   f"in use); RAM left ~{left} MB")  # fmt: skip
        else:
            left = ram_mb - variant.host_cpu_mb
            why = f"CPU: RAM left ~{left} MB"
        if left < limits.ram_floor_mb:
            refused.append(f"{variant.name} on the {device.upper()} would leave {left} MB of RAM, "
                           f"under the {limits.ram_floor_mb} MB floor")  # fmt: skip
            continue
        return Choice(variant, device, why, step)
    return f"{UNSAFE_NOW}: " + "; ".join(refused or ["no option left"])


def cuda_build_installed() -> bool:
    """Whether llama.cpp's CUDA build is where vesper looks for it (a stat, no program run)."""
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    try:
        resolve_binary("llama_server")
    except BinaryUnavailableError:
        return False
    return True


# ------------------------------------------------------------------ measuring the machine
def read_gpu(timeout_s: float = 5.0) -> Gpu | None:
    """The NVIDIA card's memory and temperature, or None when there is none (or no answer)."""
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    try:
        smi = resolve_binary("nvidia_smi")
        out = subprocess.run(  # noqa: S603 - a fixed program and fixed arguments
            [str(smi), "--query-gpu=memory.total,memory.used,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=timeout_s, check=False,
            creationflags=_NO_WINDOW,
        )  # fmt: skip
        total, used, temp = (int(part.strip()) for part in out.stdout.strip().splitlines()[0]
                             .split(","))  # fmt: skip
    except (BinaryUnavailableError, OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None
    return Gpu(total, used, temp)


def available_ram_mb() -> int:
    """Physical memory Windows counts as available now (free plus reclaimable)."""
    if sys.platform != "win32":
        return int(os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2**20)
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),  # noqa: RUF012
                    ("total", ctypes.c_ulonglong), ("available", ctypes.c_ulonglong),
                    ("total_page", ctypes.c_ulonglong), ("free_page", ctypes.c_ulonglong),
                    ("total_virtual", ctypes.c_ulonglong), ("free_virtual", ctypes.c_ulonglong),
                    ("free_extended", ctypes.c_ulonglong)]  # fmt: skip

    status = Status()
    status.length = ctypes.sizeof(Status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return int(status.available // 2**20)


_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
_BELOW_NORMAL = 0x00004000 if sys.platform == "win32" else 0


# ------------------------------------------------------------------ the server
@dataclass(frozen=True, slots=True)
class Serving:
    base_url: str
    model_id: str
    choice: Choice


@dataclass(slots=True)
class _State:
    process: Any = None
    choice: Choice | None = None
    port: int = 0
    job: Any = None
    last_used: float = 0.0
    in_use: int = 0
    # Steps down after a safety stop, per family; never climbs back within a process.
    skip: dict[str, int] = field(default_factory=dict)
    stopped_because: str = ""
    verified: set[str] = field(default_factory=set)
    log: deque[str] = field(default_factory=lambda: deque(maxlen=20))
    # Per family: the server exited while loading its pinned adapters (why, from its log), so it
    # runs without them for the rest of this process.
    refused_adapters: dict[str, str] = field(default_factory=dict)


class LocalModel:
    """The one local server of this vesper process: started on demand, watched, stopped. It
    serves one family at a time, and a request for another family swaps it (stop, then start)."""

    def __init__(self, limits: Limits = LIMITS, *, folder: Path | None = None,
                 gpu: Callable[[], Gpu | None] = read_gpu,
                 ram: Callable[[], int] = available_ram_mb, lease: Any = None) -> None:  # fmt: skip
        from vesper.core.paths import home

        self.limits = limits
        # ``folder`` holds every family's files (the tests); otherwise each family has its own
        # folder under models/.
        self._folder = folder
        self._models = home() / "models"
        self._gpu, self._ram = gpu, ram
        self._state = _State()
        self._lock = threading.Lock()  # starting and stopping
        self._calls = threading.Semaphore(1)  # one request at a time (the server has 1 slot)
        self._watcher: threading.Thread | None = None
        self._blind = 0  # GPU readings in a row that got no answer
        # B3: the machine-wide lease (core/llmlease.Lease; None: this process alone, as before)
        # and the server borrowed from another vesper process, if any.
        self._lease = lease
        self._borrowed: Any = None

    def folder(self, family: Family) -> Path:
        return self._folder or self._models / family.folder

    def adapters(self, family: Family) -> list[Adapter]:
        """The family's pinned adapters whose file is here and is the pinned file, in order:
        the server's ids. Every vesper process on the machine reads the same, so a borrowed
        server (B3) is asked by the same id its owner loaded."""
        found: list[Adapter] = []
        if family.model in self._state.refused_adapters:
            return found  # this process's server would not load them (``_start``)
        for adapter in ADAPTERS:
            if adapter.family != family.model:
                continue
            path = self.folder(family) / "adapters" / adapter.file
            if path.is_file() and _pinned(path, adapter.size, adapter.sha256,
                                          self._state.verified):  # fmt: skip
                found.append(adapter)
        return found

    def adapter_id(self, name: str, model: str = MODEL_FAMILY) -> int:
        """The id a request names to apply ``name``; refused when it is not loaded here."""
        family = family_for(model)
        for number, adapter in enumerate(self.adapters(family)):
            if adapter.name == name:
                return number
        refused = self._state.refused_adapters.get(family.model)
        if refused is not None:
            raise LocalModelUnavailable(f"the {name!r} adapter was refused by the local server "
                                        f"when it started ({refused})")  # fmt: skip
        raise LocalModelUnavailable(f"the {name!r} adapter is not pinned and present for {model}")

    # -- what the cascade calls
    @contextlib.contextmanager
    def serving(self, model: str = MODEL_FAMILY) -> Iterator[Serving]:
        """A running server of ``model``'s family for one request; it is neither idled out,
        restarted nor swapped meanwhile (a safety stop still stops it: the request then fails,
        and the next one starts lower)."""
        with self._calls:
            served = self.ensure(model)
            with self._lock:
                self._state.in_use += 1
            using = (self._lease.using(served.choice.variant.family) if self._lease is not None
                     else contextlib.nullcontext())  # fmt: skip
            try:
                with using:
                    yield served
            finally:
                with self._lock:
                    self._state.in_use -= 1
                    self._state.last_used = time.monotonic()

    def ensure(self, model: str = MODEL_FAMILY) -> Serving:
        family = family_for(model)
        with self._lock:
            state = self._state
            running = state.process is not None and state.process.poll() is None
            if running and state.choice and state.choice.variant.family == family.model:
                state.last_used = time.monotonic()
                self._borrowed = None
                return Serving(f"http://127.0.0.1:{state.port}/v1", state.choice.variant.model_id,
                               state.choice)  # fmt: skip
            borrowed = self._borrow(family)
            if borrowed is not None:
                return borrowed
            if running:  # another family holds the server: one model at a time, so swap
                self._kill(f"swapped for {family.model}")
            self._reset()
            if self._lease is None:
                return self._start_own(family)
            from vesper.core.llmlease import Busy

            try:
                with self._lease.starting(family.model, timeout_s=self.limits.start_timeout_s):
                    # Another process may have started it while this one waited.
                    borrowed = self._borrow(family)
                    return borrowed if borrowed is not None else self._start_own(family)
            except Busy as error:
                raise LocalModelUnavailable(str(error)) from None

    def _start_own(self, family: Family) -> Serving:
        state = self._state
        choice = self._choose(family)
        if isinstance(choice, str):
            raise LocalModelUnavailable(choice)
        self._verify(family, choice.variant)
        self._start(family, choice)
        self._borrowed = None
        if self._lease is not None:
            self._lease.publish(family.model, port=state.port, model_id=choice.variant.model_id,
                                device=choice.device, step=choice.step)  # fmt: skip
        return Serving(f"http://127.0.0.1:{state.port}/v1", choice.variant.model_id, choice)

    def _borrow(self, family: Family) -> Serving | None:
        """``family``'s server held by another living vesper process, when it answers as that
        model (never a port taken over by something else after the owner went)."""
        self._borrowed = None
        if self._lease is None:
            return None
        held = self._lease.held(family.model)
        if held is None or not _served_by_llama(held.port):
            return None
        if _served_alias(held.port) != held.model_id:
            return None
        variant = next((v for v in family.variants if v.model_id == held.model_id), None)
        if variant is None or held.device not in ("gpu", "cpu"):
            return None
        self._borrowed = held
        choice = Choice(variant, held.device, f"borrowed from vesper process {held.pid}",
                        held.step)  # fmt: skip
        return Serving(f"http://127.0.0.1:{held.port}/v1", held.model_id, choice)

    def stop(self, reason: str = "stopped") -> bool:
        """Stop this process's own server (a borrowed one is only let go of: it is not ours)."""
        with self._lock:
            running = self._state.process is not None and self._state.process.poll() is None
            self._borrowed = None
            self._kill(reason)
            return running

    def status(self) -> dict[str, Any]:
        state = self._state
        running = state.process is not None and state.process.poll() is None
        first = options(QWEN)
        step = min(state.skip.get(QWEN.model, 0), len(first) - 1)
        borrowed = self._borrowed
        if not running and borrowed is not None:
            return {
                "running": True,
                "model": f"{borrowed.model_id} on the {borrowed.device.upper()}",
                "family": borrowed.family,
                "why": f"borrowed from vesper process {borrowed.pid}",
                "next_start_from": first[step][0].model_id + " on the " + first[step][1].upper(),
                "last_stop": state.stopped_because or None,
                "borrowed_from": borrowed.pid,
            }
        return {
            "running": running,
            "model": state.choice.label if running and state.choice else None,
            "family": state.choice.variant.family if running and state.choice else None,
            "why": state.choice.why if running and state.choice else None,
            "next_start_from": first[step][0].model_id + " on the " + first[step][1].upper(),
            "last_stop": state.stopped_because or None,
            "borrowed_from": None,
        }

    def plan(self, model: str = MODEL_FAMILY) -> Choice | str:
        """What would start now for ``model``, and why (``vesper models``); starts nothing."""
        return self._choose(family_for(model))

    # -- inside
    def _choose(self, family: Family) -> Choice | str:
        folder = self.folder(family)
        return choose(self._gpu(), self._ram(), self.limits,
                      skip=self._state.skip.get(family.model, 0),
                      present=lambda v: (folder / v.file).is_file(), family=family,
                      cuda_build=cuda_build_installed())  # fmt: skip

    def _verify(self, family: Family, variant: Variant) -> None:
        path = self.folder(family) / variant.file
        if str(path) in self._state.verified:
            return
        if path.stat().st_size != variant.size:
            raise LocalModelUnavailable(f"{variant.file} is not the pinned file (size differs)")
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while chunk := handle.read(1 << 22):
                digest.update(chunk)
        if digest.hexdigest() != variant.sha256:
            raise LocalModelUnavailable(f"{variant.file} is not the pinned file (SHA-256 differs)")
        self._state.verified.add(str(path))

    def _start(self, family: Family, choice: Choice) -> None:
        from vesper.core.binaries import BinaryUnavailableError, resolve_binary

        gpu = choice.device == "gpu"
        try:
            # The CPU mode never runs the CUDA build with the GPU hidden: it crashed (the
            # module docstring); without the CPU-only build there is no CPU mode.
            server = resolve_binary("llama_server" if gpu else "llama_server_cpu")
        except BinaryUnavailableError as error:
            raise LocalModelUnavailable(str(error)) from None
        state, limits = self._state, self.limits
        state.port = _free_port()
        self._blind = 0
        arguments = [
            str(server), "-m", str(self.folder(family) / choice.variant.file),
            "--host", "127.0.0.1", "--port", str(state.port), "--alias", choice.variant.model_id,
            "-c", str(limits.ctx), "-np", "1", "--no-webui",
            "--cache-ram", str(limits.cache_ram_mib),
            *(["--checkpoint-min-step", str(limits.checkpoint_min_step)]
              if limits.checkpoint_min_step is not None else []),
            "--reasoning", "off", "-t", str(limits.threads), "--fit", "off",
            *(["-ngl", "all", "--load-mode", "none"] if gpu else ["-ngl", "0", "--device", "none"]),
        ]  # fmt: skip
        loaded = [str(self.folder(family) / "adapters" / a.file) for a in self.adapters(family)]
        if loaded:  # loaded, never applied: a request asks for its adapter by id (C3)
            arguments += ["--lora", ",".join(loaded), "--lora-init-without-apply"]
        process = subprocess.Popen(  # noqa: S603 - absolute path from KNOWN_BINARIES, a list
            arguments, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            text=True, errors="replace", env=_environment(server.parent, gpu=gpu),
            creationflags=_NO_WINDOW | _BELOW_NORMAL, cwd=str(server.parent),
        )  # fmt: skip
        state.process, state.choice = process, choice
        state.job = _contain(process.pid, limits.commit_gpu_mb if gpu else limits.commit_cpu_mb)
        state.log.clear()
        threading.Thread(target=_drain, args=(process, state.log), name="vesper-llm-log",
                         daemon=True).start()  # fmt: skip
        self._watch()
        deadline = time.monotonic() + limits.start_timeout_s
        while time.monotonic() < deadline:
            if state.process is not process and state.stopped_because.startswith("safety"):
                raise LocalModelUnavailable(f"the local model was stopped while loading: "
                                            f"{state.stopped_because}")  # fmt: skip
            if process.poll() is not None:
                said = " | ".join(list(state.log)[-3:])
                self._kill(f"it exited while loading ({process.returncode})")
                if loaded:
                    # A pinned adapter this build will not load never takes the local model
                    # away (C3, pinned before it could be tried live): the base model starts
                    # once more without it, and a request that asks for it is refused, saying why.
                    state.refused_adapters[family.model] = (
                        f"exit {process.returncode}: {said}"[:200])  # fmt: skip
                    return self._start(family, choice)
                raise LocalModelUnavailable(f"the local model did not start (exit "
                                            f"{process.returncode}): {said}"[:400])  # fmt: skip
            if _healthy(state.port):
                state.last_used = time.monotonic()
                return
            self._lock.release()  # let the watchdog stop it while it loads
            try:
                time.sleep(0.5)
            finally:
                self._lock.acquire()
        self._kill(f"it did not load within {limits.start_timeout_s:.0f} s")
        raise LocalModelUnavailable(f"the local model did not load within "
                                    f"{limits.start_timeout_s:.0f} s")  # fmt: skip

    def _watch(self) -> None:
        if self._watcher is not None and self._watcher.is_alive():
            return
        self._watcher = threading.Thread(target=self._watchdog, name="vesper-llm-watchdog",
                                         daemon=True)  # fmt: skip
        self._watcher.start()

    def _watchdog(self) -> None:
        limits = self.limits
        while True:
            time.sleep(limits.watch_s)
            with self._lock:
                state = self._state
                if state.process is None:
                    return
                if state.process.poll() is not None:
                    state.stopped_because = f"it exited by itself (code {state.process.returncode})"
                    self._reset()
                    return
                reason = self._danger()
                if reason:
                    if state.choice is not None:  # only this family steps down
                        state.skip[state.choice.variant.family] = state.choice.step + 1
                    self._kill(f"safety stop: {reason}")
                    return
                idle = time.monotonic() - state.last_used
                if self._lease is not None and state.choice is not None:
                    family = state.choice.variant.family
                    if self._lease.others_in_use(family):
                        continue  # another vesper process is asking it now
                    others = self._lease.others_last_used(family)
                    if others:
                        idle = min(idle, time.time() - others)
                if state.in_use == 0 and state.last_used and idle >= limits.idle_s:
                    self._kill(f"unloaded after {idle / 60:.0f} idle minutes")
                    return

    def _danger(self) -> str:
        limits, choice = self.limits, self._state.choice
        ram = self._ram()
        if ram < limits.ram_stop_mb:
            return f"only {ram} MB of RAM left (the limit is {limits.ram_stop_mb} MB)"
        if choice is not None and choice.device == "gpu":
            gpu = self._gpu()
            if gpu is None:
                # Unwatchable is unsafe: a model on the GPU that cannot be measured is stopped
                # after BLIND_LIMIT readings in a row, and the next start is lower (the CPU).
                self._blind += 1
                if self._blind >= BLIND_LIMIT:
                    return f"the GPU could not be read {self._blind} times in a row"
            else:
                self._blind = 0
                if gpu.used_mib > gpu.total_mib * limits.gpu_stop_share:
                    return (f"the GPU's memory reached {gpu.used_mib} of {gpu.total_mib} MiB "
                            f"(the limit is {limits.gpu_stop_share:.0%})")  # fmt: skip
                if gpu.temp_c >= limits.gpu_stop_temp_c:
                    return (f"the GPU reached {gpu.temp_c} C (the limit is "
                            f"{limits.gpu_stop_temp_c} C)")  # fmt: skip
        return ""

    def _kill(self, reason: str) -> None:
        state = self._state
        process = state.process
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()
        if state.job is not None:
            _close(state.job)
        state.stopped_because = reason
        self._reset()

    def _reset(self) -> None:
        state = self._state
        if state.process is not None and state.process.poll() is not None and state.job:
            _close(state.job)
        if self._lease is not None and state.choice is not None:
            self._lease.withdraw(state.choice.variant.family)
        state.process, state.choice, state.job, state.port, state.in_use = None, None, None, 0, 0


def _healthy(port: int) -> bool:
    import httpx

    try:
        return httpx.get(f"http://127.0.0.1:{port}/health", timeout=2.0).status_code == 200
    except httpx.HTTPError:
        return False


def _served_alias(port: int) -> str | None:
    """The model a server on ``port`` says it serves (its ``--alias``), or None."""
    import httpx

    try:
        answer = httpx.get(f"http://127.0.0.1:{port}/v1/models", timeout=2.0)
        if answer.status_code != 200:
            return None
        data = answer.json().get("data") or []
        return str(data[0].get("id")) if data else None
    except (httpx.HTTPError, ValueError, AttributeError, IndexError):
        return None


def _served_by_llama(port: int) -> bool:
    """Whether the program listening on 127.0.0.1:``port`` is vesper's own pinned llama-server
    (either build). A borrowed server may be sent a personal request, so a port answered by any
    other program is never used, whatever model name it gives."""
    from vesper.core.binaries import BinaryUnavailableError, resolve_binary

    image = _listener_image(port)
    if not image:
        return False
    for name in ("llama_server", "llama_server_cpu"):
        try:
            known = str(resolve_binary(name))
        except BinaryUnavailableError:
            continue
        if os.path.normcase(Path(known).resolve()) == os.path.normcase(Path(image).resolve()):
            return True
    return False


def _listener_image(port: int) -> str | None:
    """The full path of the program listening on 127.0.0.1:``port`` (Windows' own TCP table and
    process record), or None when nobody listens or it cannot be read."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class Row(ctypes.Structure):
        _fields_ = [("state", wintypes.DWORD), ("local_addr", wintypes.DWORD),
                    ("local_port", wintypes.DWORD), ("remote_addr", wintypes.DWORD),
                    ("remote_port", wintypes.DWORD), ("pid", wintypes.DWORD)]  # fmt: skip

    iphlpapi = ctypes.WinDLL("iphlpapi")
    size = wintypes.DWORD(0)
    listeners, inet = 3, 2  # TCP_TABLE_OWNER_PID_LISTENER, AF_INET
    iphlpapi.GetExtendedTcpTable(None, ctypes.byref(size), False, inet, listeners, 0)
    buffer = ctypes.create_string_buffer(size.value)
    if iphlpapi.GetExtendedTcpTable(buffer, ctypes.byref(size), False, inet, listeners, 0):
        return None
    count = ctypes.cast(buffer, ctypes.POINTER(wintypes.DWORD))[0]
    rows = ctypes.cast(ctypes.addressof(buffer) + ctypes.sizeof(wintypes.DWORD),
                       ctypes.POINTER(Row * count)).contents  # fmt: skip
    loopback = 0x0100007F  # 127.0.0.1 as stored (network byte order)
    owner = next((row.pid for row in rows
                  if ((row.local_port & 0xFF) << 8 | (row.local_port >> 8) & 0xFF) == port
                  and row.local_addr in (loopback, 0)), None)  # fmt: skip
    if owner is None:
        return None
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    handle = kernel32.OpenProcess(0x1000, False, owner)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        length = wintypes.DWORD(32768)
        path = ctypes.create_unicode_buffer(length.value)
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
        ]  # fmt: skip
        if not kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(length)):
            return None
        return path.value
    finally:
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle(handle)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _environment(folder: Path, *, gpu: bool) -> dict[str, str]:
    """What the server needs and nothing more. The CUDA kernel cache is kept (227 s to rebuild)
    and enlarged so other programs cannot evict it; the CPU mode hides the GPU entirely."""
    keep = ("SYSTEMROOT", "WINDIR", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "USERPROFILE",
            "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER")  # fmt: skip
    environment = {name: os.environ[name] for name in keep if name in os.environ}
    system = Path(environment.get("SYSTEMROOT", "C:/Windows")) / "System32"
    environment["PATH"] = os.pathsep.join([str(folder), str(system)])
    environment["CUDA_CACHE_MAXSIZE"] = str(1 << 30)
    if not gpu:
        environment["CUDA_VISIBLE_DEVICES"] = "-1"
    return environment


def _drain(process: Any, log: deque[str]) -> None:
    """The server's own messages, kept in memory only (the last 20 lines), for an error."""
    import re

    colour = re.compile(r"\x1b\[[0-9;]*m")
    with contextlib.suppress(Exception):
        for line in process.stderr:
            log.append(colour.sub("", line).rstrip()[:200])


# ------------------------------------------------------------------ Windows job object
def _contain(pid: int, commit_mb: int) -> Any:
    """Put the server in a job: its committed memory capped, killed with vesper. None off
    Windows (where nothing else here runs today)."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("user_time", ctypes.c_int64), ("job_time", ctypes.c_int64),  # noqa: RUF012
                    ("flags", wintypes.DWORD), ("min_ws", ctypes.c_size_t),
                    ("max_ws", ctypes.c_size_t), ("processes", wintypes.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                    ("scheduling", wintypes.DWORD)]  # fmt: skip

    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6),  # noqa: RUF012
                    ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                    ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]  # fmt: skip

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                 wintypes.DWORD]  # fmt: skip
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = Extended()
    # KILL_ON_JOB_CLOSE | PROCESS_MEMORY | DIE_ON_UNHANDLED_EXCEPTION
    info.basic.flags = 0x2000 | 0x0100 | 0x0400
    info.process_memory = commit_mb * 2**20
    kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
    process = kernel32.OpenProcess(0x0100 | 0x0001, False, pid)  # SET_QUOTA | TERMINATE
    if process:
        kernel32.AssignProcessToJobObject(job, process)
        kernel32.CloseHandle(process)
    return job


def _close(job: Any) -> None:
    if sys.platform == "win32" and job:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle(job)  # KILL_ON_JOB_CLOSE: anything still in it ends now


# ------------------------------------------------------------------ the one per process
_SHARED: LocalModel | None = None
_SHARED_LOCK = threading.Lock()


def shared() -> LocalModel:
    """This process's local model (the cascade, `vesper models --local`, and the tray share it)."""
    global _SHARED
    with _SHARED_LOCK:
        if _SHARED is None:
            from vesper.core.llmlease import Lease

            _SHARED = LocalModel(lease=Lease())
            import atexit

            atexit.register(_SHARED.stop, "vesper exited")
        return _SHARED


def _pinned(path: Path, size: int, sha256: str, verified: set[str]) -> bool:
    """Whether ``path`` is the pinned file (its size, then its SHA-256, read once a process)."""
    if str(path) in verified:
        return True
    if path.stat().st_size != size:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 22):
            digest.update(chunk)
    if digest.hexdigest() != sha256:
        return False
    verified.add(str(path))
    return True
