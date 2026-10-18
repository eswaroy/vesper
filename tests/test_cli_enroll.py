"""``vesper voice enroll`` and ``vesper voice owner`` (2026-10-16, feature 3), with every device
faked: the microphone, Whisper, the speaker model. Only a take that opens with the wake word
counts; nothing of the takes is kept but the voiceprint."""

import numpy as np

from test_voice import FakeTranscriber
from vesper.cli import voice as voice_cli
from vesper.core import speaker_id, speech, voice


def voiceprint(**kw):
    values = {"owner": [1.0] + [0.0] * 255, "own_scores": [0.8, 0.9], "cohort_max": 0.2,
              "threshold": 0.4, "takes": 8, "created": "2026-10-16 18:00"}  # fmt: skip
    values.update(kw)
    return speaker_id.Voiceprint(**values)


def test_a_take_counts_only_when_it_is_the_wake_word():
    heard = FakeTranscriber(("Hey Vesper.", 0.9), ("the weather is nice", 0.9))
    assert voice_cli._take_problem(None, heard) == "nothing was heard"
    assert "0.2 s" in voice_cli._take_problem(np.zeros(3200, dtype=np.float32), heard)
    assert "5.0 s" in voice_cli._take_problem(np.zeros(80000, dtype=np.float32), heard)
    assert voice_cli._take_problem(np.zeros(16000, dtype=np.float32), heard) == ""
    assert "the weather is nice" in voice_cli._take_problem(np.zeros(16000, dtype=np.float32),
                                                            heard)  # fmt: skip
    assert heard.prompts == [False, False]  # heard without vesper's vocabulary, as wakes are


def test_forget_removes_the_voiceprint(capsys):
    assert voice_cli._enroll(forget=True) == 0
    assert "no voiceprint" in capsys.readouterr().out
    speaker_id.save(voiceprint())
    assert voice_cli._enroll(forget=True) == 0
    assert "removed" in capsys.readouterr().out and speaker_id.load() is None


def test_the_owner_check_is_switched_off_and_on_and_the_voiceprint_kept(capsys):
    assert voice_cli._owner_switch("off") == voice_cli.EXIT_FAILED  # not enrolled
    speaker_id.save(voiceprint())
    assert voice_cli._owner_switch(None) == 0 and "is on" in capsys.readouterr().out
    assert voice_cli._owner_switch("off") == 0 and not speaker_id.load().wake_check
    assert voice_cli._owner_switch("on") == 0 and speaker_id.load().wake_check


def test_check_reports_the_owner_check(capsys):
    voice_cli._check_owner()
    assert "not enrolled" in capsys.readouterr().out
    speaker_id.save(voiceprint())
    voice_cli._check_owner()
    out = capsys.readouterr().out
    assert "Owner check: on; 8 takes" in out and "threshold 0.40" in out


def test_enrolling_takes_eight_good_takes_skips_the_rest_and_keeps_only_numbers(
        monkeypatch, capsys):  # fmt: skip
    takes = iter([
        None,  # nothing said
        np.zeros(16000, dtype=np.float32),  # heard as something else
        *[np.full(16000, 0.01 * (i + 1), dtype=np.float32) for i in range(8)],
    ])  # fmt: skip
    heard = FakeTranscriber(("hello there", 0.9), *[("Hey Vesper.", 0.9)] * 8)

    class Microphone:
        closed = False

        def __iter__(self):
            return iter(())

        def drain(self):
            pass

        def close(self):
            Microphone.closed = True

    class Model:
        def __init__(self, threads=2):
            pass

        def embed(self, samples):
            vector = np.zeros(256)
            vector[0], vector[1] = 1.0, float(samples[0])
            return vector / np.linalg.norm(vector)

    monkeypatch.setattr(voice_cli, "_models_ready", lambda: True)
    monkeypatch.setattr(voice_cli, "Microphone", Microphone)
    monkeypatch.setattr(voice_cli, "_cohort_clips", lambda: [np.full(16000, 5.0)])
    monkeypatch.setattr(voice_cli, "_own_voice_clips",
                        lambda: ("default", [np.full(16000, -5.0)]))  # fmt: skip
    monkeypatch.setattr(speaker_id, "model_problems", lambda: [])
    monkeypatch.setattr(speaker_id, "SpeakerModel", Model)
    monkeypatch.setattr(speech, "Transcriber", lambda: heard)
    monkeypatch.setattr(voice, "utterance", lambda frames, **kw: next(takes))
    assert voice_cli._enroll(forget=False) == 0
    out = capsys.readouterr().out
    assert "nothing was heard; once more" in out and '"hello there"' in out
    assert out.count("got it.") == 8 and Microphone.closed
    saved = speaker_id.load()
    assert saved.takes == 8 and set(saved.voices) == {"default"} and saved.wake_check
    assert speaker_id.FLOOR <= saved.threshold <= speaker_id.CEILING
    stored = speaker_id.path().read_text(encoding="utf-8")
    assert "samples" not in stored and len(stored) < 20_000  # numbers only, no audio


def test_a_take_heard_as_vesper_only_with_the_vocabulary_counts_and_its_spelling_is_learnt():
    """2026-10-18: an Indian-English "vesper" is "Whisper." without vesper's vocabulary and
    "Vesper." with it; such a take used to be refused, so the owner could hardly enrol."""
    learnt = []
    heard = FakeTranscriber(("Whisper.", 0.8), ("Vesper.", 0.9), ("Okay.", 0.8))
    assert voice_cli._take_problem(np.zeros(16000, dtype=np.float32), heard, learnt) == ""
    assert learnt == ["whisper"] and heard.prompts == [False, True]
    problem = voice_cli._take_problem(np.zeros(16000, dtype=np.float32), heard, learnt)
    assert "Okay." in problem and learnt == ["whisper"]  # "okay" is never learnt or asked about
    assert heard.prompts == [False, True, False]
