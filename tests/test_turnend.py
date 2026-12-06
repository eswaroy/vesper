"""The end of a spoken turn read from the sound (top-tier E2): Smart Turn v3.2, pinned."""

import numpy as np
import pytest

from vesper.core import speech, turnend


def test_the_model_is_pinned_at_its_commit_with_its_hash():
    (pin,) = speech.TURN_FILES
    assert pin.relative == turnend.MODEL
    assert pin.size == 8_679_182
    assert pin.digest == "2bb026316b14a660486a75b1733cd3fbab8c2fd0314dc9af7be49f8cca967e4f"
    assert pin.url == (
        "https://huggingface.co/pipecat-ai/smart-turn-v3/resolve/"
        "f766f81d3cfdf7737ac64aad813d91bbfd56bf93/smart-turn-v3.2-cpu.onnx"
    )
    assert not pin.git_blob
    assert pin not in speech.PINNED  # never required to listen: the fixed rules stand without it


def test_features_are_whispers_log_mel_of_the_last_eight_seconds():
    rng = np.random.default_rng(0)
    long = rng.normal(0, 3000, 16_000 * 10).astype(np.int16)
    found = turnend.features(long)
    assert found.shape == (1, 80, 800) and found.dtype == np.float32
    # only the last 8 s count
    assert np.allclose(found, turnend.features(long[-16_000 * 8 :]))
    # a short turn is padded at its start, so its sound sits at the end of the window
    short = turnend.features(long[:16_000])
    assert short.shape == (1, 80, 800)
    assert np.ptp(short[0, :, -50:]) > np.ptp(short[0, :, :50])


def test_features_match_the_reference_extractor():
    transformers = pytest.importorskip("transformers")  # in .venv, never imported by vesper
    rng = np.random.default_rng(1)
    audio = (rng.normal(0, 0.1, 16_000 * 3)).astype(np.float32)
    reference = transformers.WhisperFeatureExtractor(chunk_length=8)
    padded = np.pad(audio, (16_000 * 8 - len(audio), 0))
    expected = reference(padded, sampling_rate=16_000, return_tensors="np",
                         padding="max_length", max_length=16_000 * 8, truncation=True,
                         do_normalize=True).input_features.astype(np.float32)  # fmt: skip
    assert np.abs(turnend.features(audio) - expected).max() < 1e-3


class FakeSession:
    def __init__(self, value):
        self.value = value
        self.fed = []

    def run(self, outputs, feeds):
        self.fed.append(feeds)
        return [np.array([[self.value]], dtype=np.float32)]


def test_the_detector_says_the_chance_the_turn_is_finished():
    session = FakeSession(0.83)
    detector = turnend.TurnDetector(session=session)
    assert detector.finished(np.zeros(8000, dtype=np.float32)) == pytest.approx(0.83)
    (feeds,) = session.fed
    assert set(feeds) == {"input_features"} and feeds["input_features"].shape == (1, 80, 800)


def test_a_missing_or_wrong_file_is_never_loaded(tmp_path, monkeypatch):
    monkeypatch.setattr(speech, "models_dir", lambda: tmp_path)
    assert turnend.load() is None
    (tmp_path / "turn").mkdir()
    (tmp_path / turnend.MODEL).write_bytes(b"not the model")
    assert turnend.load() is None
    assert turnend.problems()  # said, with how to fix it


def test_voice_setup_fetches_the_turn_model_beside_speech_to_text(monkeypatch, capsys):
    from vesper.cli import voice as voice_cli

    asked = []
    monkeypatch.setattr(speech, "setup_models",
                        lambda *a, pins=None: asked.append(pins) or [])  # fmt: skip
    assert voice_cli._setup() == 0
    assert asked[:2] == [None, speech.TURN_FILES]
    assert "Smart Turn" in capsys.readouterr().out


def test_the_pause_bench_with_the_turn_model_says_how_to_get_it_when_missing(monkeypatch, capsys):
    from vesper.cli import voice as voice_cli

    monkeypatch.setattr(turnend, "load", lambda **kw: None)
    assert voice_cli._bench_pauses(5, turn=True) == voice_cli.EXIT_FAILED
    assert "vesper voice setup" in capsys.readouterr().out


def test_the_pause_bench_runs_the_turn_settings_with_the_loaded_model(monkeypatch, capsys):
    from vesper.cli import voice as voice_cli
    from vesper.core import speech as speech_module
    from vesper.eval import endpoint_bench, golden

    detector = turnend.TurnDetector(session=FakeSession(0.9))
    monkeypatch.setattr(turnend, "load", lambda **kw: detector)
    monkeypatch.setattr(speech_module, "Transcriber", lambda: object())
    monkeypatch.setattr(golden, "load_golden", lambda: [])
    asked = []

    def bench(golden_set, transcriber, **kw):
        asked.append(kw)
        return []

    monkeypatch.setattr(endpoint_bench, "bench", bench)
    assert voice_cli._bench_pauses(5, turn=True) == 0
    assert {kw["settings"] for kw in asked} == {endpoint_bench.TURN_SETTINGS}
    assert all(kw["turn"] == detector.finished for kw in asked)
    assert not any(kw["inside"] for kw in asked)
    asked.clear()
    assert voice_cli._bench_pauses(5, turn=True, inside=True) == 0
    assert asked and all(kw["inside"] for kw in asked)
