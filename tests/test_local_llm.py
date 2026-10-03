"""The local model rung (2026-10-03): which quantisation, where, and when it must stop.

Nothing here starts llama-server or reads the GPU: the GPU and RAM readings are fakes, and the
server is a fake process. The real limits were measured live (core/local_llm.py's table).
"""

import hashlib
import json
import threading
import time
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from vesper.core import cascade, local_llm
from vesper.core.cascade import Check, run_cascade, run_verified
from vesper.core.enums import Tier
from vesper.core.local_llm import Choice, Gpu, Limits, LocalModel, choose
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
    """A LocalModel whose files are fakes pinned to themselves, and whose server is a fake."""
    variants = []
    for real in local_llm.VARIANTS:
        body = real.name.encode() * 64
        (tmp_path / real.file).write_bytes(body)
        variants.append(local_llm.Variant(real.name, real.file, hashlib.sha256(body).hexdigest(),
                                          len(body), real.gpu_mib, real.host_gpu_mb,
                                          real.host_cpu_mb))  # fmt: skip
    monkeypatch.setattr(local_llm, "VARIANTS", tuple(variants))
    launched: list[list[str]] = []

    def popen(arguments, **kwargs):
        launched.append(arguments)
        return FakeProcess()

    monkeypatch.setattr(local_llm.subprocess, "Popen", popen)
    monkeypatch.setattr(local_llm, "_contain", lambda pid, mb: None)
    monkeypatch.setattr(local_llm, "_healthy", lambda port: True)
    monkeypatch.setattr("vesper.core.binaries.resolve_binary",
                        lambda name: tmp_path / "llama-server.exe")  # fmt: skip
    readings = SimpleNamespace(gpu=Gpu(CARD, 0, 50), ram=PLENTY)
    model = LocalModel(Limits(watch_s=0.01, idle_s=3600), folder=tmp_path,
                       gpu=lambda: readings.gpu, ram=lambda: readings.ram)  # fmt: skip
    yield SimpleNamespace(model=model, launched=launched, readings=readings)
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
    for pair in (["--host", "127.0.0.1"], ["--cache-ram", "0"], ["-c", "4096"], ["-np", "1"],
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
    (tmp_path / local_llm.VARIANTS[0].file).write_bytes(b"x" * local_llm.VARIANTS[0].size)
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
        self.available, self.calls = available, 0

    def serving(self):
        import contextlib

        @contextlib.contextmanager
        def held():
            if not self.available:
                raise local_llm.LocalModelUnavailable("the local model cannot run safely now")
            self.calls += 1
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
        def complete(self, messages, check, max_tokens=None):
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
