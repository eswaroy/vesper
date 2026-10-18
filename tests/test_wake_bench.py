"""The wake bench's plumbing (eval/wake_bench.py, 2026-10-16), with every device and model faked:
SAPI is never called here, and no audio is kept."""

import numpy as np

from test_voice import FakeTranscriber, FakeWake
from vesper.core.voice import FRAME_SAMPLES
from vesper.eval import wake_bench


def tone(seconds=0.8, level=3000):
    t = np.arange(int(seconds * 16000))
    return (np.sin(t * 2 * np.pi * 220 / 16000) * level * 1.414).astype(np.int16)


def test_a_clip_becomes_80_ms_blocks_in_a_quiet_room():
    blocks = wake_bench.frames(tone(), None, np.random.default_rng(1))
    assert all(len(block) == FRAME_SAMPLES for block in blocks)
    expected = (wake_bench.LEAD_S + 0.8 + wake_bench.TAIL_S) * 16000 // FRAME_SAMPLES
    assert len(blocks) == int(expected)
    first = np.asarray(blocks[0], dtype=np.float32)
    assert float(np.sqrt(np.mean(first * first))) < 60  # the room before the speech


def test_a_quiet_level_is_scaled_to_it():
    blocks = wake_bench.frames(tone(level=3000), 200.0, np.random.default_rng(1))
    loudest = max(float(np.sqrt(np.mean(np.asarray(b, np.float32) ** 2))) for b in blocks)
    assert 150 < loudest < 260


def test_one_clip_heard_through_the_real_asleep_loop():
    clip = wake_bench.frames(tone(), None, np.random.default_rng(1))
    woke, request, calls = wake_bench.hear(clip, FakeWake(), FakeTranscriber(("Vesper.", 0.9)),
                                           threshold=0.4, silence=60.0)  # fmt: skip
    assert woke and request == "" and calls == 1
    woke, request, calls = wake_bench.hear(clip, FakeWake(), FakeTranscriber(("Whisper.", 0.8)),
                                           threshold=0.4, silence=60.0)  # fmt: skip
    assert not woke and calls == 1


class HearsVesper:
    """Hears the wake word in everything: every clip wakes vesper, near-misses included."""

    def transcribe(self, audio, *, prompt=True):
        from vesper.core.speech import Heard

        return Heard("Vesper.", 0.9, len(audio) / 16000, 1.0)


def test_the_bench_counts_wakes_and_false_wakes_and_renders_them():
    result = wake_bench.bench(
        HearsVesper(), FakeWake(), threshold=0.4, silence=60.0, voices=("a voice",),
        synthesize=lambda texts, voice, rate: [tone() for _ in texts],
    )  # fmt: skip
    clips = len(wake_bench.RATES) * len(wake_bench.LEVELS)
    assert all(len(runs) == clips and all(runs) for runs in result.wakes.values())
    assert all(all(runs) for runs in result.false.values())  # this transcriber hears it always
    shown = wake_bench.render(result)
    near = len(wake_bench.NEAR_MISSES) * clips
    assert f"near-misses that woke it         {near}/{near}" in shown
    assert "wake phrases that woke vesper" in shown


def test_the_fan_room_is_a_steady_noise_above_the_speech_level_heard_first_for_a_while():
    loud = wake_bench.fan_rms(60.0)
    assert loud == wake_bench.FAN_MIN_RMS and wake_bench.fan_rms(350.0) == 700.0
    blocks = wake_bench.frames(tone(), None, np.random.default_rng(1), fan=loud)
    expected = (wake_bench.FAN_LEAD_S + 0.8 + wake_bench.TAIL_S) * 16000 // FRAME_SAMPLES
    assert len(blocks) == int(expected)
    lead = [float(np.sqrt(np.mean(np.asarray(b, np.float32) ** 2))) for b in blocks[:60]]
    assert all(0.6 * loud < level < 1.6 * loud for level in lead)  # steady, at about its level


def test_the_bench_hears_every_phrase_again_under_the_fan():
    result = wake_bench.bench(
        HearsVesper(), FakeWake(), threshold=0.4, silence=60.0, voices=("a voice",),
        synthesize=lambda texts, voice, rate: [tone() for _ in texts],
    )  # fmt: skip
    assert result.fan is not None and result.fan.room.startswith("a steady fan at RMS 150")
    assert all(len(runs) == len(wake_bench.RATES) for runs in result.fan.wakes.values())
    shown = wake_bench.render(result)
    assert "a quiet room" in shown and "a steady fan at RMS 150" in shown
    assert wake_bench.bench(
        HearsVesper(), FakeWake(), threshold=0.4, silence=60.0, voices=("a voice",), fan=False,
        synthesize=lambda texts, voice, rate: [tone() for _ in texts],
    ).fan is None  # fmt: skip
