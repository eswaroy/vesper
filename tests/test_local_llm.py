"""The local model rung (2026-10-03): which quantisation, where, and when it must stop.

Nothing here starts llama-server or reads the GPU: the GPU and RAM readings are fakes, and the
server is a fake process. The real limits were measured live (core/local_llm.py's table).
"""

import hashlib
import json
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from vesper.core import cascade, local_llm
from vesper.core.cascade import Check, run_cascade, run_verified
from vesper.core.enums import Tier
from vesper.core.local_llm import LIMITS, Choice, Gpu, Limits, LocalModel, choose
from vesper.core.policy import ModelPolicy
from vesper.core.provider_config import GEMINI, GROQ, LOCAL
from vesper.safety.sensitivity import EgressGate

CARD = 2048  # the MX450's MiB
PLENTY = 8000  # MB of RAM available


def pick(used=0, ram=PLENTY, temp=50, skip=0, limits=None, gpu=True):
    return choose(Gpu(CARD, used, temp) if gpu else None, ram, limits or Limits(), skip=skip)


# ------------------------------------------------------------------ which model, where
def test_q4_on_the_gpu_when_the_card_is_free():
    chosen = pick()
    assert (chosen.variant.name, chosen.device) == ("q4_k_m", "gpu")
    assert "MiB allowed" in chosen.why


def test_iq3_when_q4_would_pass_the_gpu_limit():
    # Q4 needs 1,459 x 1.10 = 1,605 MiB; with 100 MiB in use that is over the 1,638 limit.
    chosen = pick(used=100)
    assert (chosen.variant.name, chosen.device) == ("iq3_m", "gpu")


def test_the_cpu_when_neither_fits_on_the_card():
    chosen = pick(used=400)
    assert (chosen.variant.name, chosen.device) == ("q4_k_m", "cpu")


def test_a_hot_gpu_is_not_used():
    assert pick(temp=88).device == "cpu"


def test_no_gpu_means_the_cpu():
    assert pick(gpu=False).device == "cpu"


def test_never_started_when_ram_would_fall_under_the_floor():
    # The GPU modes hold ~1 GB, the CPU modes ~2 GB: 2,400 MB available leaves too little.
    refused = pick(used=400, ram=2400 + 1536 - 1000 - 500)
    assert isinstance(refused, str) and "floor" in refused
    assert pick(ram=1000).__class__ is str


def test_a_safety_stop_moves_one_step_down_and_never_up():
    assert pick(skip=1).variant.name == "iq3_m"  # after Q4 on the GPU was stopped
    assert pick(skip=2).device == "cpu"
    assert isinstance(pick(skip=4), str)


def test_a_missing_file_is_skipped_with_the_reason():
    chosen = choose(Gpu(CARD, 0, 50), PLENTY, present=lambda v: v.name != "q4_k_m")
    assert chosen.variant.name == "iq3_m"
    refused = choose(None, PLENTY, present=lambda v: False)
    assert "is not in models/" in refused


def test_without_the_cuda_build_a_card_with_room_still_runs_on_the_cpu():
    """vesper setup installs only the CPU build for an old driver or a small card: the GPU
    steps are skipped with the reason, never started and failed (first-run plan)."""
    chosen = choose(Gpu(CARD, 0, 50), PLENTY, cuda_build=False)
    assert chosen.device == "cpu"
    refused = choose(Gpu(CARD, 0, 50), PLENTY, cuda_build=False, present=lambda v: False)
    assert "is not in models/" in refused
    only_gpu = choose(Gpu(CARD, 0, 50), 2_000, cuda_build=False)
    assert "CUDA build" in only_gpu


def test_the_running_model_knows_whether_the_cuda_build_is_here(tmp_path, monkeypatch):
    from vesper.core import binaries

    monkeypatch.setitem(binaries.KNOWN_BINARIES, "llama_server", lambda: tmp_path / "none.exe")
    assert local_llm.cuda_build_installed() is False
    present = tmp_path / "llama-server.exe"
    present.write_bytes(b"MZ")
    monkeypatch.setitem(binaries.KNOWN_BINARIES, "llama_server", lambda: present)
    assert local_llm.cuda_build_installed() is True


def test_the_limits_are_the_measured_safe_ones():
    limits = Limits()
    assert limits.gpu_share == 0.80 and limits.gpu_stop_share == 0.92
    assert limits.ram_floor_mb == 1536 and limits.ram_stop_mb == 1024
    assert limits.gpu_stop_temp_c == 87 and limits.idle_s == 600
    assert limits.threads >= 1 and limits.ctx == 4096 and limits.max_tokens == 1024
    assert LOCAL.options["max_tokens"] == limits.max_tokens


# ------------------------------------------------------------------ the server, faked
class FakeProcess:
    def __init__(self):
        self.returncode = None
        self.stderr = iter(())
        self.pid = 4242

    def poll(self):
        return self.returncode

    def terminate(self):
        self.returncode = 0

    def kill(self):
        self.returncode = -9

    def wait(self, timeout=None):
        return self.returncode


@pytest.fixture
def started(monkeypatch, tmp_path):
    """A LocalModel whose files (every family's) are fakes pinned to themselves, and whose
    server is a fake. Each binary resolves to ``<name>.exe``, so a test can see which ran."""
    fakes = {}
    for family in local_llm.FAMILIES.values():
        variants = []
        for real in family.variants:
            body = real.model_id.encode() * 64
            (tmp_path / real.file).write_bytes(body)
            variants.append(replace(real, sha256=hashlib.sha256(body).hexdigest(), size=len(body)))
        fakes[family.model] = replace(family, variants=tuple(variants))
    monkeypatch.setattr(local_llm, "FAMILIES", fakes)
    monkeypatch.setattr(local_llm, "QWEN", fakes[local_llm.MODEL_FAMILY])
    launched: list[list[str]] = []
    processes: list[FakeProcess] = []

    def popen(arguments, **kwargs):
        launched.append(arguments)
        processes.append(FakeProcess())
        return processes[-1]

    monkeypatch.setattr(local_llm.subprocess, "Popen", popen)
    monkeypatch.setattr(local_llm, "_contain", lambda pid, mb: None)
    monkeypatch.setattr(local_llm, "_healthy", lambda port: True)
    monkeypatch.setattr("vesper.core.binaries.resolve_binary",
                        lambda name: tmp_path / f"{name}.exe")  # fmt: skip
    readings = SimpleNamespace(gpu=Gpu(CARD, 0, 50), ram=PLENTY)
    model = LocalModel(Limits(watch_s=0.01, idle_s=3600), folder=tmp_path,
                       gpu=lambda: readings.gpu, ram=lambda: readings.ram)  # fmt: skip
    yield SimpleNamespace(model=model, launched=launched, readings=readings, processes=processes)
    model.stop("test over")


def wait_for(condition, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_it_starts_the_chosen_file_with_the_safe_flags(started):
    served = started.model.ensure()
    assert served.model_id == "qwen3.5-2b-q4_k_m" and served.base_url.startswith("http://127.")
    flags = started.launched[0]
    assert flags[flags.index("-m") + 1].endswith("Qwen_Qwen3.5-2B-Q4_K_M.gguf")
    for pair in (["--host", "127.0.0.1"], ["--cache-ram", "192"], ["-c", "4096"], ["-np", "1"],
                 ["--reasoning", "off"], ["-ngl", "all"], ["--load-mode", "none"]):  # fmt: skip
        assert flags[flags.index(pair[0]) + 1] == pair[1]
    assert "--no-webui" in flags
    assert started.model.ensure() is not None and len(started.launched) == 1  # reused


def test_the_watchdog_stops_it_when_the_card_fills_and_the_next_start_is_smaller(started):
    started.model.ensure()
    started.readings.gpu = Gpu(CARD, 1900, 60)  # 93% of the card: over the 92% limit
    assert wait_for(lambda: not started.model.status()["running"])
    assert started.model.status()["last_stop"].startswith("safety stop: the GPU's memory")
    started.readings.gpu = Gpu(CARD, 0, 50)
    assert started.model.ensure().model_id == "qwen3.5-2b-iq3_m"  # one step down, as asked


def test_the_watchdog_stops_it_when_ram_runs_low_or_the_gpu_is_hot(started):
    started.model.ensure()
    started.readings.ram = 900
    assert wait_for(lambda: not started.model.status()["running"])
    assert "RAM" in started.model.status()["last_stop"]
    started.readings.ram = PLENTY
    started.model.ensure()
    started.readings.gpu = Gpu(CARD, 1300, 88)
    assert wait_for(lambda: not started.model.status()["running"])
    assert "88 C" in started.model.status()["last_stop"]


def test_it_unloads_when_idle_but_never_during_a_request(started, monkeypatch):
    model = started.model
    model.limits = Limits(watch_s=0.01, idle_s=0.05)
    entered = threading.Event()
    release = threading.Event()

    def busy():
        with model.serving():
            entered.set()
            release.wait(2)

    worker = threading.Thread(target=busy)
    worker.start()
    assert entered.wait(2)
    time.sleep(0.2)
    assert model.status()["running"]  # in use: never idled out
    release.set()
    worker.join(2)
    assert wait_for(lambda: not model.status()["running"])
    assert "idle" in model.status()["last_stop"]


def test_a_file_that_is_not_the_pinned_one_is_refused(started, tmp_path):
    pinned = local_llm.QWEN.variants[0]  # the fixture's fake pin
    (tmp_path / pinned.file).write_bytes(b"x" * pinned.size)
    with pytest.raises(local_llm.LocalModelUnavailable, match="SHA-256 differs"):
        started.model.ensure()
    assert started.launched == []


def test_a_server_that_dies_while_loading_is_reported(started, monkeypatch):
    def dying(arguments, **kwargs):
        process = FakeProcess()
        process.returncode = 1
        return process

    monkeypatch.setattr(local_llm.subprocess, "Popen", dying)
    monkeypatch.setattr(local_llm, "_healthy", lambda port: False)
    with pytest.raises(local_llm.LocalModelUnavailable, match="did not start"):
        started.model.ensure()


def test_the_cpu_mode_hides_the_gpu_and_keeps_the_kernel_cache(tmp_path):
    gpu_env = local_llm._environment(tmp_path, gpu=True)
    cpu_env = local_llm._environment(tmp_path, gpu=False)
    assert "CUDA_VISIBLE_DEVICES" not in gpu_env and cpu_env["CUDA_VISIBLE_DEVICES"] == "-1"
    assert gpu_env["CUDA_CACHE_MAXSIZE"] == str(1 << 30)
    assert not any("KEY" in name or "TOKEN" in name for name in gpu_env)


# ------------------------------------------------------------------ in the ladder
def test_exploration_never_puts_the_local_model_first():
    import random

    policy = ModelPolicy(epsilon=0.99, rng=random.Random(7))
    for _ in range(50):
        choice = policy.choose((GEMINI, GROQ, LOCAL))
        assert choice.order[0].tier is not Tier.LOCAL and choice.order[-1] is LOCAL


class FakeServed:
    def __init__(self, url):
        self.base_url = url
        self.model_id = "qwen3.5-2b-q4_k_m"
        self.choice = Choice(local_llm.VARIANTS[0], "gpu", "test", 0)


class FakeLocal:
    """A LocalModel stand-in serving a mocked endpoint (fakes.Recorder routes by host)."""

    def __init__(self, available=True):
        self.available, self.calls, self.models = available, 0, []

    def serving(self, model=local_llm.MODEL_FAMILY):
        import contextlib

        @contextlib.contextmanager
        def held():
            if not self.available:
                raise local_llm.LocalModelUnavailable("the local model cannot run safely now")
            self.calls += 1
            self.models.append(model)
            yield FakeServed("http://127.0.0.1:9999/v1")

        return held()

    def status(self):
        return {}


def test_the_local_model_answers_only_after_both_hosted_ones_fail(monkeypatch):
    local = FakeLocal()
    monkeypatch.setattr(local_llm, "shared", lambda: local)
    down = lambda request: __import__("httpx").Response(503, json={"error": "down"})  # noqa: E731
    recorder = Recorder({GEMINI_HOST: down, GROQ_HOST: down, "127.0.0.1": ok("local answer")})
    vault = vault_with_keys()
    result = run_cascade((GEMINI, GROQ, LOCAL), [{"role": "user", "content": "hello"}],
                         vault=vault, gate=EgressGate(vault.redactor()), client=recorder.client(),
                         on_text=lambda piece: None)  # fmt: skip
    assert result.completion.text == "local answer"
    assert recorder.hosts() == [GEMINI_HOST, GROQ_HOST, "127.0.0.1"]
    assert result.attempts[-1].served_by == "qwen3.5-2b-q4_k_m on the GPU"
    sent = json.loads(recorder.requests[-1].content)
    assert sent["max_tokens"] == 1024  # every local answer is bounded


def test_a_personal_request_goes_to_the_local_model_and_never_leaves(monkeypatch):
    local = FakeLocal()
    monkeypatch.setattr(local_llm, "shared", lambda: local)
    recorder = Recorder({"127.0.0.1": ok('{"ok": true}')})
    vault = vault_with_keys()
    personal = "my blood test results came back and my doctor is worried, what now"
    result = run_verified((GEMINI, GROQ, LOCAL), [{"role": "user", "content": personal}],
                          lambda text: Check(True, "ok", value=text), vault=vault,
                          gate=EgressGate(vault.redactor()), client=recorder.client())  # fmt: skip
    assert result.succeeded and result.config is LOCAL
    assert recorder.hosts() == ["127.0.0.1"]  # nothing reached Gemini or Groq


def test_a_personal_request_with_no_local_model_is_blocked_and_says_why(monkeypatch):
    monkeypatch.setattr(local_llm, "shared", lambda: FakeLocal(available=False))
    recorder = Recorder({})
    vault = vault_with_keys()
    personal = "my blood test results came back and my doctor is worried, what now"
    result = run_verified((GEMINI, GROQ, LOCAL), [{"role": "user", "content": personal}],
                          lambda text: Check(True, "ok"), vault=vault,
                          gate=EgressGate(vault.redactor()), client=recorder.client())  # fmt: skip
    assert result.blocked is not None and recorder.requests == []
    assert "local" in result.error and "cannot run safely" in result.error
    assert result.attempts[-1].error_kind == "local_unavailable"


def test_the_cascade_module_keeps_its_name_for_the_attempt_kind():
    assert cascade.Attempt.__dataclass_fields__["served_by"].default is None


# ------------------------------------------------------------------ what the local model may decide
def _runtime_answering(text, monkeypatch, *, tier):
    """A ModelRuntime stand-in whose accepted output came from a provider of ``tier``."""
    from vesper.core.cascade import VerifiedResult
    from vesper.core.model_runtime import ModelCall

    class Runtime:
        def complete(self, messages, check, max_tokens=None, **_constraints):
            verdict = check(text)
            config = LOCAL if tier is Tier.LOCAL else GEMINI
            result = VerifiedResult(verdict.value, object(), config, (), False, None, False,
                                    None, None)  # fmt: skip
            return ModelCall(SimpleNamespace(reason=None), result)

    return Runtime()


def test_a_local_reading_may_answer_but_never_dispatch(monkeypatch):
    from vesper.capabilities.registry import Registry
    from vesper.core import interpreter
    from vesper.core.enums import ResolutionPath
    from vesper.core.resolver import Resolution, Verdict

    registry = Registry.load()
    nothing = Resolution(Verdict.NO_CAPABILITY, ResolutionPath.NONE, "nothing")
    dispatch = '{"kind": "capability", "capability": "arxiv.search", "arguments": {}}'
    local_runtime = _runtime_answering(dispatch, monkeypatch, tier=Tier.LOCAL)
    local = interpreter.interpret("find papers about attention", nothing, registry, local_runtime)
    assert local.kind == "none" and "not trusted to dispatch" in local.notes[0]
    hosted_runtime = _runtime_answering(dispatch, monkeypatch, tier=Tier.HOSTED)
    hosted = interpreter.interpret("find papers about attention", nothing, registry, hosted_runtime)
    assert hosted.kind == "capability"
    answer = interpreter.interpret("how are you", nothing, registry,
                                   _runtime_answering('{"kind": "answer"}', monkeypatch,
                                                      tier=Tier.LOCAL))  # fmt: skip
    assert answer.kind == "answer"


def test_a_local_screen_plan_may_describe_but_never_act(monkeypatch):
    from test_desktop_ui import EXCEL
    from vesper.capabilities.actions.desktop import Control
    from vesper.core import screen

    seen = screen.Screen(EXCEL, (Control("Blank workbook", "ListItem"),))
    plan = screen.plan_screen("select a workspace", seen,
                              _runtime_answering('{"steps": [{"click": 1}]}', monkeypatch,
                                                 tier=Tier.LOCAL))  # fmt: skip
    assert plan.steps == () and "not trusted to act" in plan.problem
    reply = screen.plan_screen("can you see it", seen,
                               _runtime_answering('{"reply": "Excel is open."}', monkeypatch,
                                                  tier=Tier.LOCAL))  # fmt: skip
    assert reply.reply == "Excel is open."


def test_a_gpu_that_cannot_be_read_is_not_used(started):
    """Unwatchable is unsafe: after 3 readings without an answer the model on the GPU stops,
    and with no reading the next start is on the CPU."""
    started.model.ensure()
    started.readings.gpu = None
    assert wait_for(lambda: not started.model.status()["running"])
    assert "could not be read 3 times" in started.model.status()["last_stop"]
    assert started.model.ensure().choice.device == "cpu"


# ------------------------------------------------------------------ several families (2026-10-07)
GEMMA, OLMO = "gemma-3-1b-it", "olmo-2-0425-1b-instruct"


def test_every_family_meets_the_same_limits_with_its_own_measured_need():
    # 600 MiB already in use: Gemma (925 MiB x 1.10) still fits in the 1,638 allowed; Qwen's
    # smaller quantisation (1,261 x 1.10) does not, so Qwen goes to the CPU.
    gemma = choose(Gpu(CARD, 600, 50), PLENTY, family=local_llm.GEMMA3)
    assert (gemma.variant.model_id, gemma.device) == ("gemma-3-1b-it-q4_k_m", "gpu")
    assert pick(used=600).device == "cpu"
    # OLMo's 4,096-token cache makes it nearly Qwen's size: 100 MiB in use is too much.
    assert choose(Gpu(CARD, 100, 50), PLENTY, family=local_llm.OLMO2).device == "cpu"
    assert local_llm.Limits() == Limits()  # one set of limits, for every family


def test_each_family_is_pinned_and_has_its_own_folder():
    for family in local_llm.FAMILIES.values():
        assert family.variants and all(v.family == family.model for v in family.variants)
        assert all(len(v.sha256) == 64 and v.size > 100_000_000 for v in family.variants)
    folders = [family.folder for family in local_llm.FAMILIES.values()]
    assert len(set(folders)) == len(folders)


def test_an_unknown_family_is_refused_never_guessed(started):
    with pytest.raises(local_llm.LocalModelUnavailable, match="not a local model"):
        started.model.ensure("llama-3-70b")
    assert started.launched == []


def test_a_request_for_another_family_swaps_the_one_server(started):
    first = started.model.ensure()
    assert first.model_id == "qwen3.5-2b-q4_k_m"
    swapped = started.model.ensure(GEMMA)
    assert swapped.model_id == "gemma-3-1b-it-q4_k_m"
    assert len(started.launched) == 2 and started.processes[0].returncode is not None
    status = started.model.status()
    assert status["family"] == GEMMA and status["last_stop"] == f"swapped for {GEMMA}"
    assert started.model.ensure(GEMMA) is not None and len(started.launched) == 2  # reused
    flags = started.launched[1]
    assert flags[flags.index("-m") + 1].endswith("gemma-3-1b-it-Q4_K_M.gguf")
    assert flags[flags.index("--alias") + 1] == "gemma-3-1b-it-q4_k_m"


def test_a_safety_stop_steps_only_that_family_down(started):
    started.model.ensure()
    started.readings.gpu = Gpu(CARD, 1900, 60)  # over the 92% stop line
    assert wait_for(lambda: not started.model.status()["running"])
    started.readings.gpu = Gpu(CARD, 0, 50)
    assert started.model.ensure(OLMO).model_id == "olmo-2-0425-1b-instruct-q4_k_m"
    assert started.model.ensure(OLMO).choice.device == "gpu"  # OLMo starts from the top
    assert started.model.ensure().model_id == "qwen3.5-2b-iq3_m"  # Qwen stays one step down


def test_the_cpu_mode_runs_the_cpu_only_build_and_the_gpu_mode_the_cuda_one(started):
    started.model.ensure(GEMMA)
    assert started.launched[0][0].endswith("llama_server.exe")
    started.model.stop("test")
    started.readings.gpu = None  # no GPU to read: the CPU
    assert started.model.ensure(GEMMA).choice.device == "cpu"
    assert started.launched[1][0].endswith("llama_server_cpu.exe")


def test_without_the_cpu_only_build_the_cpu_mode_is_refused(started, monkeypatch):
    from vesper.core.binaries import BinaryUnavailableError

    def resolve(name):
        if name == "llama_server_cpu":
            raise BinaryUnavailableError("llama_server_cpu is not installed")
        return Path(f"{name}.exe")

    monkeypatch.setattr("vesper.core.binaries.resolve_binary", resolve)
    started.readings.gpu = None
    with pytest.raises(local_llm.LocalModelUnavailable, match="llama_server_cpu"):
        started.model.ensure()
    assert started.launched == []  # never the CUDA build with the GPU hidden


def test_a_specialist_is_served_through_the_local_rung(monkeypatch):
    from vesper.core.provider_config import LOCAL_GEMMA3, LOCAL_OLMO2

    local = FakeLocal()
    monkeypatch.setattr(local_llm, "shared", lambda: local)
    recorder = Recorder({"127.0.0.1": ok("4")})
    vault = vault_with_keys()
    for config in (LOCAL_OLMO2, LOCAL_GEMMA3):
        result = run_cascade((config,), [{"role": "user", "content": "what is 2 + 2"}],
                             vault=vault, gate=EgressGate(vault.redactor()),
                             client=recorder.client(), on_text=lambda piece: None)  # fmt: skip
        assert result.completion.text == "4" and result.attempts[-1].tier is Tier.LOCAL
    assert local.models == [OLMO, GEMMA]
    assert recorder.hosts() == ["127.0.0.1", "127.0.0.1"]  # never off the machine
    sent = json.loads(recorder.requests[0].content)
    assert sent["temperature"] == 0.0 and sent["max_tokens"] == 1024  # OLMo: greedy, bounded


def test_a_personal_request_may_reach_a_specialist(monkeypatch):
    from vesper.core.provider_config import LOCAL_OLMO2

    monkeypatch.setattr(local_llm, "shared", lambda: FakeLocal())
    recorder = Recorder({"127.0.0.1": ok("ok")})
    vault = vault_with_keys()
    personal = "my blood test results came back and my doctor is worried, what now"
    result = run_verified((GEMINI, GROQ, LOCAL_OLMO2), [{"role": "user", "content": personal}],
                          lambda text: Check(True, "ok", value=text), vault=vault,
                          gate=EgressGate(vault.redactor()), client=recorder.client())  # fmt: skip
    assert result.succeeded and result.config is LOCAL_OLMO2
    assert recorder.hosts() == ["127.0.0.1"]


def test_the_prompt_cache_and_its_checkpoints_follow_the_limits(started, tmp_path):
    """B5 (top-tier plan): Qwen3.5-2B is a hybrid model (its header's ssm keys), so a shared
    prefix is reused only from a checkpoint, and different prompts in turn keep their states only
    in the host-RAM prompt cache. Both are Limits, bounded like every other number there. Fails if
    the server is started without what the limits say."""
    from dataclasses import replace

    started.model.limits = replace(started.model.limits, cache_ram_mib=192,
                                   checkpoint_min_step=256)  # fmt: skip
    started.model.ensure()
    flags = started.launched[-1]
    assert flags[flags.index("--cache-ram") + 1] == "192"
    assert flags[flags.index("--checkpoint-min-step") + 1] == "256"


def test_the_prompt_cache_stays_inside_the_servers_committed_memory_cap() -> None:
    """A RAM cache larger than a tenth of the job object's cap is refused at construction: the
    cap kills the server, so the cache must never be what reaches it."""
    with pytest.raises(ValueError):
        Limits(cache_ram_mib=1024)


def test_the_default_prompt_cache_is_b5s_measured_choice() -> None:
    """B5 (2026-11-28, `vesper eval --prefix-reuse`, AC): a 192 MiB host-RAM prompt cache took a
    reading's first word from 2.3-3.5 s to 0.67 s and an answer's to 0.21 s; answers byte-identical
    16 of 16, readings 9 of 16 with all 7 others the same decision; checkpoints added nothing.
    Fails if the default changes without a new measurement."""
    assert LIMITS.cache_ram_mib == 192
    assert LIMITS.checkpoint_min_step is None


# ------------------------------------------------------------------ one model per machine (B3)
@pytest.fixture
def pair(started, tmp_path, monkeypatch):
    """Two vesper processes (pids 100 and 200) sharing one lease folder; the fake servers answer
    as the model they were started with."""
    from vesper.core.llmlease import Lease

    living = {100, 200}
    serving = {}  # port -> alias, what each fake server says it is
    real_start = LocalModel._start

    def start(self, family, choice):
        real_start(self, family, choice)
        serving[self._state.port] = choice.variant.model_id

    monkeypatch.setattr(LocalModel, "_start", start)
    monkeypatch.setattr(local_llm, "_served_alias", lambda port: serving.get(port))
    impostors: set[int] = set()  # ports some other program listens on
    monkeypatch.setattr(local_llm, "_served_by_llama", lambda port: port not in impostors)

    def model(pid):
        lease = Lease(tmp_path / "llm", pid=pid, alive=living.__contains__)
        return LocalModel(Limits(watch_s=0.01, idle_s=3600), folder=tmp_path,
                          gpu=lambda: started.readings.gpu, ram=lambda: started.readings.ram,
                          lease=lease)  # fmt: skip

    first, second = model(100), model(200)
    yield SimpleNamespace(first=first, second=second, living=living, serving=serving,
                          launched=started.launched, impostors=impostors)  # fmt: skip
    first.stop("test over")
    second.stop("test over")


def test_a_second_process_borrows_the_running_model_instead_of_starting_a_copy(pair):
    owned = pair.first.ensure()
    borrowed = pair.second.ensure()
    assert borrowed.base_url == owned.base_url and borrowed.model_id == owned.model_id
    assert len(pair.launched) == 1  # one llama-server on the machine
    assert borrowed.choice.device == "gpu" and borrowed.choice.step == 0
    status = pair.second.status()
    assert status["running"] and status["borrowed_from"] == 100
    with pair.second.serving() as served:
        assert served.base_url == owned.base_url


def test_the_owner_keeps_the_model_while_another_process_uses_it(pair):
    pair.first.limits = Limits(watch_s=0.01, idle_s=0.05)  # read when its watchdog starts
    pair.first.ensure()
    entered, release = threading.Event(), threading.Event()

    def busy():
        with pair.second.serving():
            entered.set()
            release.wait(2)

    worker = threading.Thread(target=busy)
    worker.start()
    assert entered.wait(2)
    time.sleep(0.3)
    assert pair.first.status()["running"]  # another process's request: never idled out
    release.set()
    worker.join(2)
    assert wait_for(lambda: not pair.first.status()["running"])
    assert "idle" in pair.first.status()["last_stop"]
    pair.second.ensure()  # the lease went with it: this process starts its own
    assert len(pair.launched) == 2 and pair.second.status()["borrowed_from"] is None


def test_a_server_that_no_longer_answers_as_the_model_is_never_borrowed(pair):
    owned = pair.first.ensure()
    pair.serving[int(owned.base_url.rsplit(":", 1)[1].split("/")[0])] = None  # gone, or not it
    pair.second.ensure()
    assert len(pair.launched) == 2 and pair.second.status()["borrowed_from"] is None


def test_a_lease_of_a_process_that_died_is_not_borrowed(pair):
    pair.first.ensure()
    pair.living.discard(100)
    pair.second.ensure()
    assert len(pair.launched) == 2 and pair.second.status()["borrowed_from"] is None


def test_another_familys_server_is_left_alone(pair):
    pair.first.ensure()
    served = pair.second.ensure(GEMMA)
    assert served.model_id == "gemma-3-1b-it-q4_k_m" and len(pair.launched) == 2
    assert pair.first.status()["running"]  # never stopped by another process
    again = pair.first.ensure(GEMMA)  # and the specialist is shared too
    assert again.base_url == served.base_url and len(pair.launched) == 2


def test_stopping_withdraws_the_lease(pair):
    pair.first.ensure()
    pair.first.stop("unloaded")
    pair.second.ensure()
    assert len(pair.launched) == 2


def test_a_borrowing_process_never_stops_the_owners_server(pair):
    pair.first.ensure()
    pair.second.ensure()
    assert pair.second.stop("vesper exited") is False
    assert pair.first.status()["running"] and pair.second.status()["borrowed_from"] is None


def test_a_port_another_program_listens_on_is_never_borrowed(pair):
    """A personal request may go to the local model: a borrower must be sure the port is vesper's
    own llama-server, never a program that answers with the same model name."""
    owned = pair.first.ensure()
    pair.impostors.add(int(owned.base_url.rsplit(":", 1)[1].split("/")[0]))
    pair.second.ensure()
    assert len(pair.launched) == 2 and pair.second.status()["borrowed_from"] is None


def test_the_listener_check_reads_the_owning_programs_path(monkeypatch, tmp_path):
    server = tmp_path / "llama-server.exe"
    monkeypatch.setattr("vesper.core.binaries.resolve_binary",
                        lambda name: tmp_path / f"{name}.exe".replace("_", "-"))  # fmt: skip
    monkeypatch.setattr(local_llm, "_listener_image", lambda port: str(server).upper())
    assert local_llm._served_by_llama(5001)  # Windows paths compare without case
    monkeypatch.setattr(local_llm, "_listener_image", lambda port: str(tmp_path / "evil.exe"))
    assert not local_llm._served_by_llama(5001)
    monkeypatch.setattr(local_llm, "_listener_image", lambda port: None)
    assert not local_llm._served_by_llama(5001)  # nobody, or unreadable: never borrowed


# ------------------------------------------------------------------ the reader's adapter (C3)


def pin_adapter(monkeypatch, tmp_path, body=b"the reader's lora", written=None):
    (tmp_path / "adapters").mkdir(exist_ok=True)
    (tmp_path / "adapters" / "reader-lora.gguf").write_bytes(written if written is not None
                                                             else body)  # fmt: skip
    pinned = local_llm.Adapter("reader", "reader-lora.gguf", hashlib.sha256(body).hexdigest(),
                               len(body))  # fmt: skip
    monkeypatch.setattr(local_llm, "ADAPTERS", (pinned,))


def test_a_pinned_adapter_is_loaded_but_applied_only_when_a_request_asks(started, monkeypatch,
                                                                         tmp_path):  # fmt: skip
    pin_adapter(monkeypatch, tmp_path)
    started.model.ensure()
    flags = started.launched[0]
    assert flags[flags.index("--lora") + 1].endswith("reader-lora.gguf")
    assert "--lora-init-without-apply" in flags  # every other request: the base model
    assert started.model.adapter_id("reader") == 0


def test_an_adapter_that_is_not_the_pinned_file_is_never_loaded(started, monkeypatch, tmp_path):
    pin_adapter(monkeypatch, tmp_path, written=b"something else entirely")
    started.model.ensure()
    assert "--lora" not in started.launched[0]
    with pytest.raises(local_llm.LocalModelUnavailable, match="reader"):
        started.model.adapter_id("reader")


def refusing_the_adapter(monkeypatch, *, always: bool = False):
    """The server exits while loading when given --lora (``always``: whatever it is given)."""
    fake = local_llm.subprocess.Popen  # the fixture's own

    def popen(arguments, **kwargs):
        process = fake(arguments, **kwargs)
        if always or "--lora" in arguments:
            process.returncode = 1
        return process

    monkeypatch.setattr(local_llm.subprocess, "Popen", popen)


def test_a_server_that_refuses_the_adapter_still_serves_the_base_model(started, monkeypatch,
                                                                         tmp_path):  # fmt: skip
    pin_adapter(monkeypatch, tmp_path)
    refusing_the_adapter(monkeypatch)
    served = started.model.ensure()
    assert served.model_id == "qwen3.5-2b-q4_k_m"
    assert "--lora" in started.launched[0] and "--lora" not in started.launched[1]
    with pytest.raises(local_llm.LocalModelUnavailable, match="refused"):
        started.model.adapter_id("reader")  # the reader is said to be unavailable, and why
    started.model.stop("again")
    started.model.ensure()  # never offered the adapter again in this process
    assert "--lora" not in started.launched[-1] and len(started.launched) == 3


def test_failing_without_the_adapter_too_is_unavailable_as_before(started, monkeypatch, tmp_path):
    pin_adapter(monkeypatch, tmp_path)
    refusing_the_adapter(monkeypatch, always=True)
    with pytest.raises(local_llm.LocalModelUnavailable, match="did not start"):
        started.model.ensure()
    assert len(started.launched) == 2  # once with the adapter, once without: never a loop


def test_without_an_adapter_the_server_starts_as_before(started):
    started.model.ensure()
    assert "--lora" not in started.launched[0]
    with pytest.raises(local_llm.LocalModelUnavailable):
        started.model.adapter_id("reader")


def test_the_only_adapter_pinned_is_the_reader_its_run_logged():
    # the size and SHA-256 the Kaggle run's own log printed (documents/local-reader.md)
    assert [(a.name, a.file, a.sha256, a.size) for a in local_llm.ADAPTERS] == [
        (
            "reader",
            "reader-lora.gguf",
            "077ee2703de365a9a5bafdd3fcf8015d0c9c781554bf7a6e62b20985d00bf3d1",
            21_837_152,
        )
    ]
