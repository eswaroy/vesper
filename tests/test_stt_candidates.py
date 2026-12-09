"""E4: speech-to-text candidates measured against faster-whisper base.en (top-tier E4).

Measurement only (eval/stt_candidates.py): each candidate's files are pinned by hash and fetched
only by `vesper voice setup --stt NAME`; `vesper voice bench --stt NAME` runs the routing bench
through it. Nothing a front door loads changes.
"""

import pytest

from vesper.core import speech
from vesper.eval import stt_candidates as stt


def test_each_candidate_is_pinned_at_its_own_commit():
    assert set(stt.CANDIDATES) == {"whisper-small", "whisper-small-cpu", "moonshine"}
    for name, candidate in stt.CANDIDATES.items():
        assert candidate.files, name
        for pin in candidate.files:
            assert pin.relative.startswith("stt/") and candidate.commit in pin.relative
            assert pin.url.startswith(f"https://huggingface.co/{candidate.repo}/resolve/"
                                      f"{candidate.commit}/")  # fmt: skip
            assert len(pin.digest) in (40, 64)


def test_the_weights_are_the_ones_listed_at_the_pinned_commit():
    weights = {pin.relative.rsplit("/", 1)[-1]: pin for c in stt.CANDIDATES.values()
               for pin in c.files if pin.size > 10_000_000}  # fmt: skip
    assert weights["model.bin"].size == 483_545_366
    assert weights["model.bin"].digest.startswith("62b2a45b05ee59ac")
    assert weights["model.safetensors"].size == 560_571_228
    assert weights["model.safetensors"].digest.startswith("003635df57b9a477")


def test_the_two_whisper_ways_share_one_download():
    assert stt.CANDIDATES["whisper-small"].files == stt.CANDIDATES["whisper-small-cpu"].files


def test_a_missing_candidate_names_the_command_that_fetches_it(monkeypatch, tmp_path):
    # A scratch model folder: the real one may hold the candidate (fetched for E4's runs).
    monkeypatch.setattr(speech, "models_dir", lambda: tmp_path)
    problems = stt.problems("moonshine")
    assert problems and all("vesper voice setup --stt moonshine" in p for p in problems)
    with pytest.raises(speech.SpeechModelError):
        stt.load("moonshine")


def test_an_unknown_candidate_is_refused():
    with pytest.raises(KeyError):
        stt.problems("whisper-large")


def test_setup_fetches_only_the_candidate_named(monkeypatch):
    asked = []
    monkeypatch.setattr(speech, "setup_models", lambda *a, pins=None: asked.append(pins) or [])
    stt.setup("moonshine")
    assert asked == [stt.CANDIDATES["moonshine"].files]


class FakeSegment:
    text, no_speech_prob, avg_logprob = " open excel", 0.0, -0.1


class FakeInfo:
    duration = 1.5


class FakeWhisper:
    def __init__(self):
        self.asked = {}

    def transcribe(self, audio, **kwargs):
        self.asked = kwargs
        return [FakeSegment()], FakeInfo()


def test_the_larger_whisper_hears_as_the_shipped_transcriber_does():
    model = FakeWhisper()
    heard = stt.WhisperCandidate(model=model).transcribe([0.0] * 16_000)
    assert heard.text == "open excel" and heard.duration_s == 1.5
    assert model.asked["beam_size"] == 5 and model.asked["language"] == "en"
    assert model.asked["initial_prompt"] == speech.VOCABULARY
    stt.WhisperCandidate(model=model).transcribe([0.0] * 16_000, prompt=False)
    assert model.asked["initial_prompt"] is None


def test_the_gpu_finds_cublas_beside_the_pinned_llama_server(monkeypatch, tmp_path):
    server = tmp_path / "llama.cpp" / "llama-server.exe"
    monkeypatch.setattr(stt, "resolve_binary", lambda name: server)
    assert stt.cuda_libraries() == server.parent


def test_moonshine_reads_at_most_its_own_token_rate():
    # the model card: about 6.5 tokens a second of speech; a bound stops a looping decode
    assert stt.token_budget(2.0) == 13 + stt.TOKEN_SLACK
    assert stt.token_budget(0.0) == stt.TOKEN_SLACK


def test_moonshine_confidence_is_the_mean_token_probability():
    heard = stt.heard("  Open Excel. ", [0.9, 0.7], 1.0, 12.5)
    assert heard.text == "Open Excel." and heard.confidence == 0.8
    assert stt.heard("", [], 0.5, 3.0).confidence == 0.0


def test_moonshine_drops_whispers_stock_phrases_heard_unsure():
    assert stt.heard("Thank you.", [0.3], 1.0, 1.0).text == ""


def test_voice_setup_stt_fetches_that_candidate_alone(monkeypatch, capsys):
    from vesper.cli import voice as voice_cli

    asked = []
    monkeypatch.setattr(stt, "setup", lambda name: asked.append(name) or [])
    assert voice_cli._setup(stt_name="moonshine") == 0
    assert asked == ["moonshine"]
    assert "moonshine-ai/moonshine-streaming-small" in capsys.readouterr().out


def test_voice_bench_stt_runs_the_routing_bench_through_the_candidate(monkeypatch):
    from vesper.cli import voice as voice_cli

    ran = []
    monkeypatch.setattr(voice_cli, "_bench",
                        lambda limit, stt=None, voices="default", notes=False:
                        ran.append((limit, stt, voices)) or 0)  # fmt: skip
    parser = voice_cli.argparse.ArgumentParser()
    voice_cli.register(parser.add_subparsers())
    args = parser.parse_args(["voice", "bench", "--stt", "whisper-small", "--limit", "5"])
    assert args.handler(args) == 0
    args = parser.parse_args(["voice", "bench", "--stt", "moonshine", "--voices", "indian"])
    assert args.handler(args) == 0
    assert ran == [(5, "whisper-small", "default"), (None, "moonshine", "indian")]


def test_the_bench_can_speak_in_windows_indian_english_voices():
    """E4: the owner speaks Indian English; System.Speech has no such voice, so the bench reaches
    Windows' own (OneCore) Ravi and Heera and resamples them to the 16 kHz the hearing takes."""
    import numpy as np

    from vesper.eval import voice_bench

    assert voice_bench.VOICE_SETS["indian"] == ("windows:ravi", "windows:heera")
    made = []

    class Engine:
        rate = 32000

        def __init__(self, name):
            made.append(name)

        def synthesize(self, text):
            return np.full(32000, 0.5, dtype=np.float32)  # one second at 32 kHz

        def close(self):
            made.append("closed")

    clips = voice_bench.synthesize(["open notepad", "start experiment 3"], "windows:ravi",
                                   engine=Engine)  # fmt: skip
    assert made == ["ravi", "closed"]
    assert [clip.dtype for clip in clips] == [np.int16, np.int16]
    assert [len(clip) for clip in clips] == [16000, 16000]
    assert abs(int(clips[0][8000]) - 16384) < 200


def test_the_bench_names_every_voice_by_its_own_name():
    from vesper.eval import voice_bench

    assert voice_bench.label("Microsoft David Desktop") == "David"
    assert voice_bench.label("windows:heera") == "Heera"
