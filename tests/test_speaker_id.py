"""The owner's voice (core/speaker_id.py, 2026-10-16, feature 3): Kaldi's filterbank against an
independent implementation, the voiceprint and its threshold, kept encrypted, the wake and
interruption checks, and the listener dropping a wake in another voice. No test loads the real
model (a fake embeds) or touches a microphone."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from test_conversation import WAIT, make
from test_voice import said, speech_
from vesper.core import speaker_id
from vesper.core.speech import SpeechModelError

FIXTURES = Path(__file__).parent / "fixtures"
KEY = "ab" * 32  # a test key: 64 hex characters, as the store's own
DEFAULT_PATH = speaker_id.path  # before conftest points it at scratch


def unit(*values):
    vector = np.zeros(256)
    vector[: len(values)] = values
    return vector / np.linalg.norm(vector)


class FakeModel:
    """Embeds by lookup: each clip is a 1-element array whose value names its vector."""

    def __init__(self, vectors):
        self.vectors = vectors
        self.calls = 0

    def embed(self, samples):
        self.calls += 1
        if len(samples) < 2:
            raise ValueError("too little speech to tell whose voice it is")
        return self.vectors[int(samples[0])]


# ------------------------------------------------------------------ Kaldi's filterbank
def test_the_filterbank_matches_kaldi_native_fbank():
    reference = json.loads((FIXTURES / "fbank_reference.json").read_text(encoding="utf-8"))
    t = np.arange(8000) / 16000.0
    signal = (0.3 * np.sin(2 * np.pi * 440 * t) + 0.1 * np.sin(2 * np.pi * 1250 * t)
              + 0.05 * np.sin(2 * np.pi * (300 + 3000 * t) * t)).astype(np.float32)  # fmt: skip
    feats = speaker_id.fbank(signal)
    assert feats.shape == (reference["frames_ready"], 80) and feats.dtype == np.float32
    for index, values in reference["frames"].items():
        assert np.max(np.abs(feats[int(index)] - np.array(values))) < 1e-3


def test_too_little_audio_has_no_frames():
    assert speaker_id.fbank(np.zeros(399, dtype=np.float32)).shape == (0, 80)
    assert speaker_id.fbank(np.zeros(400, dtype=np.float32)).shape == (1, 80)


def test_the_speaker_model_normalises_its_embedding_and_refuses_a_blip():
    class Session:
        def get_inputs(self):
            return [SimpleNamespace(name="feats")]

        def run(self, outputs, feed):
            assert feed["feats"].shape[0] == 1 and feed["feats"].shape[2] == 80
            assert abs(float(feed["feats"][0].mean(axis=0).mean())) < 1e-4  # mean-normalised
            return [np.array([[3.0, 4.0] + [0.0] * 254])]

    model = speaker_id.SpeakerModel(session=Session())
    rng = np.random.default_rng(1)
    vector = model.embed(rng.standard_normal(16000).astype(np.float32) * 0.1)
    assert vector.shape == (256,) and np.isclose(np.linalg.norm(vector), 1.0)
    with pytest.raises(ValueError, match="too little speech"):
        model.embed(np.zeros(800, dtype=np.float32))


# ------------------------------------------------------------------ the voiceprint
def test_leave_one_out_and_the_centroid():
    vectors = [unit(1, 0.1), unit(1, -0.1), unit(1, 0.0)]
    scores = speaker_id.leave_one_out(vectors)
    assert len(scores) == 3 and all(0.9 < s <= 1.0 for s in scores)
    assert np.isclose(np.linalg.norm(speaker_id.centroid(vectors)), 1.0)


@pytest.mark.parametrize(("own", "cohort", "expected"), [
    ([0.8, 0.85, 0.9], [0.1, 0.2], 0.45),  # far apart: the ceiling
    ([0.5, 0.6], [0.1], 0.30),  # middle 0.30 under own - margin 0.35
    ([0.4, 0.7], [0.0], 0.20),  # middle 0.20 under own - margin 0.25: the floor
    ([0.3, 0.5], [0.4], 0.20),  # Windows' voices as close as the owner: the floor
])  # fmt: skip
def test_the_wake_threshold_sits_leniently_under_the_owner(own, cohort, expected):
    assert speaker_id.wake_threshold(own, cohort) == pytest.approx(expected)


def test_a_voiceprint_is_made_from_the_takes_the_windows_voices_and_vespers_own():
    vectors = {
        0: unit(1, 0.05),
        1: unit(1, -0.05),
        2: unit(1, 0.0),
        3: unit(1, 0.02),
        10: unit(0, 1),
        11: unit(0.2, 1),
        20: unit(0, 0, 1),
        21: unit(0, 0.1, 1),
    }
    model = FakeModel(vectors)
    clip = lambda value: np.array([value, 0.0], dtype=np.float32)  # noqa: E731 - test shorthand
    voiceprint = speaker_id.make_voiceprint(
        [clip(0), clip(1), clip(2), clip(3)], model, cohort=[clip(10), clip(11)],
        vesper_voice=("supertonic:M1", [clip(20), clip(21)]),
    )  # fmt: skip
    assert voiceprint.takes == 4 and len(voiceprint.own_scores) == 4
    assert voiceprint.cohort_max == pytest.approx(0.201, abs=2e-3)  # unit(0.2, 1) vs the takes
    assert voiceprint.threshold == speaker_id.CEILING
    assert set(voiceprint.voices) == {"supertonic:M1"} and len(voiceprint.owner) == 256
    with pytest.raises(ValueError, match="at least three takes"):
        speaker_id.make_voiceprint([clip(0), clip(1)], model)


def sample_print(**kw):
    values = {"owner": list(unit(1, 0)), "own_scores": [0.8, 0.9], "cohort_max": 0.2,
              "threshold": 0.4, "takes": 8, "created": "2026-10-16 18:00",
              "voices": {"default": list(unit(0, 1))}}  # fmt: skip
    values.update(kw)
    return speaker_id.Voiceprint(**values)


def test_the_voiceprint_round_trips_in_plain_and_encrypted(tmp_path):
    plain = tmp_path / "plain.json"
    speaker_id.save(sample_print(), where=plain)
    assert json.loads(plain.read_text())["encrypted"] is False
    assert speaker_id.load(where=plain).threshold == 0.4

    sealed = tmp_path / "sealed.json"
    speaker_id.save(sample_print(), key=KEY, where=sealed)
    text = sealed.read_text()
    assert json.loads(text)["encrypted"] is True and "own_scores" not in text
    loaded = speaker_id.load(key=KEY, where=sealed)
    assert loaded.voices["default"][1] == pytest.approx(1.0) and loaded.wake_check
    with pytest.raises(SpeechModelError, match="encrypted"):
        speaker_id.load(where=sealed)
    with pytest.raises(Exception):  # noqa: B017 - any wrong key is refused by AES-GCM
        speaker_id.load(key="cd" * 32, where=sealed)


def test_forget_removes_the_voiceprint_and_says_whether_there_was_one(tmp_path):
    target = tmp_path / "voiceprint.json"
    assert speaker_id.forget(target) is False
    speaker_id.save(sample_print(), where=target)
    assert speaker_id.forget(target) is True and not target.exists()
    assert speaker_id.load(where=target) is None


def test_the_default_place_is_vespers_own_data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("VESPER_HOME", str(tmp_path))
    assert DEFAULT_PATH() == tmp_path / "data" / "voice" / "voiceprint.json"


# ------------------------------------------------------------------ the checks
def checker(**kw):
    vectors = {1: unit(1, 0.1), 2: unit(0.2, 1), 3: unit(0, 1, 0.05)}
    return speaker_id.OwnerCheck(FakeModel(vectors), sample_print(**kw), voice="default")


def clip(value):
    return np.array([value, 0.0], dtype=np.float32)


def test_a_wake_in_the_owners_voice_is_accepted_and_another_refused():
    check = checker()
    owner = check.wake(clip(1))
    assert owner.accepted and owner.score > 0.9
    other = check.wake(clip(2))
    assert not other.accepted and other.as_detail() == {
        "owner": round(other.score, 3), "threshold": 0.4, "accepted": False}  # fmt: skip


def test_a_wake_too_short_to_judge_is_not_refused_for_it():
    verdict = checker().wake(np.array([1.0], dtype=np.float32))
    assert verdict.accepted


def test_an_interruption_must_be_closer_to_the_owner_than_to_vespers_own_voice():
    check = checker()
    assert check.interruption(clip(1)).accepted
    own_voice = check.interruption(clip(3))
    assert not own_voice.accepted and own_voice.against > own_voice.score
    assert "vesper_voice" in own_voice.as_detail()


def test_without_vespers_own_voice_learnt_an_interruption_is_never_accepted():
    check = speaker_id.OwnerCheck(FakeModel({1: unit(1, 0)}), sample_print(),
                                  voice="supertonic:M1")  # fmt: skip
    assert not check.interruption(clip(1)).accepted


def test_load_check_says_why_there_is_no_check():
    check, why = speaker_id.load_check()
    assert check is None and "not enrolled" in why
    speaker_id.save(sample_print(wake_check=False))
    assert "off" in speaker_id.load_check()[1]
    speaker_id.save(sample_print())

    def broken():
        raise SpeechModelError("missing")

    check, why = speaker_id.load_check(model_factory=broken)
    assert check is None and "could not load" in why
    check, why = speaker_id.load_check(voice="default", model_factory=lambda: FakeModel({}))
    assert check is not None and why == "" and check.voice == "default"


def test_the_model_is_named_missing_or_wrong_and_a_wrong_download_is_removed(monkeypatch):
    from vesper.capabilities.tools import web

    assert "missing" in speaker_id.model_problems()[0]
    target = speaker_id.models_dir() / speaker_id.MODEL.relative

    def download(client, url, path, **kwargs):
        assert url == speaker_id.MODEL.url and kwargs["signed_redirects"] is not None
        path.write_bytes(b"not the model")
        return SimpleNamespace(sha256="0" * 64, git_sha1="")

    monkeypatch.setattr(web, "download", download)
    with pytest.raises(SpeechModelError, match="does not match its pin"):
        speaker_id.fetch_model(client=object())
    assert not target.exists()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"x" * 10)
    assert "not the pinned file" in speaker_id.model_problems()[0]
    assert speaker_id.fetch_model(client=object()) is False  # present: not fetched again


# ------------------------------------------------------------------ the listener
class Owner:
    """A stand-in check: accepts or refuses every wake, and counts them."""

    def __init__(self, accept):
        self.accept = accept
        self.checked = 0

    def wake(self, samples):
        self.checked += 1
        return speaker_id.Verdict(self.accept, 0.7 if self.accept else 0.1, 0.4)


def test_a_wake_word_in_another_voice_is_dropped_and_said_so():
    refused = []
    owner = Owner(False)
    chat, runner, steps, speaker, _ = make(None, ("Vesper, open notepad", 0.9),
                                           frames=said(*speech_(8)), owner=owner,
                                           on_not_owner=refused.append)  # fmt: skip
    chat.run()
    assert owner.checked == 1 and not chat.awake and steps.ran == [] and speaker.said == []
    assert refused and refused[0].score == 0.1


def test_the_owners_wake_runs_and_its_request_carries_the_check():
    owner = Owner(True)
    submitted = []
    chat, runner, steps, speaker, _ = make(None, ("Vesper, open notepad", 0.9),
                                           ("Vesper, open Notepad", 0.9),
                                           frames=said(*speech_(8)), owner=owner)  # fmt: skip
    original = runner.submit

    def submit(words, **kw):
        submitted.append(kw.get("heard"))
        return original(words, **kw)

    runner.submit = submit
    chat.run()
    assert runner.wait_idle(WAIT) and steps.ran == [(1, "open Notepad")]
    assert submitted[0]["owner"] == {"owner": 0.7, "threshold": 0.4, "accepted": True}


def test_without_a_voiceprint_nothing_is_checked():
    chat, runner, steps, speaker, _ = make(None, ("Vesper.", 0.9), frames=said(*speech_(5)))
    chat.run()
    assert chat.awake and chat.owner is None
