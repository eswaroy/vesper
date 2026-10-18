"""The wake word in a room louder than the tuned speech level (2026-10-18; the owner: "hey vesper"
never woke the page).

The tuned level (`vesper voice tune`) is measured once, in a quiet moment; the owner's is 60, the
lowest it sets. A steady sound above it (a fan, the laptop's own under load) made the asleep loop
hear one endless phrase, and only its first two seconds were ever checked for the wake word. The
room's own level (``voice.NoiseFloor``) now decides where speech starts when it is louder. And a
wake that did not happen is told, in numbers only.

Every device is a fake: frames are lists, the wake-word scorer and Whisper are scripted.
"""

import numpy as np
import pytest

from test_conversation import make
from test_voice import LOUD, WAKE, frame, said, speech_
from vesper.core import speaker_id, voice
from vesper.core.speech import Heard

FAN = 600  # a steady room sound above the tuned level the tests run with (SILENCE_RMS, 350)


def fan(n):
    return [frame(FAN) for _ in range(n)]


class Hears:
    """Whisper's stand-in that hears only what the audio holds: ``words`` when speech opens it
    (a loud block in its first half second, after the 320 ms lead kept before a phrase), and
    nothing in a fan's noise."""

    def __init__(self, words="Vesper."):
        self.words = words
        self.prompts: list[bool] = []

    def transcribe(self, audio, *, prompt=True):
        self.prompts.append(prompt)
        start = np.abs(np.asarray(audio[:8000], dtype=np.float32)) * 32768
        text = self.words if start.max(initial=0.0) >= LOUD * 0.9 else ""
        return Heard(text, 0.9, len(audio) / 16_000, 1.0)


# ------------------------------------------------------------------ the room's level
def test_the_room_is_its_quietest_block_once_a_whole_window_is_heard():
    floor = voice.NoiseFloor()
    window = voice.NOISE_WINDOW_MS // 80
    for _ in range(window - 1):
        floor.observe(400.0)
    assert floor.level == 0.0 and floor.speech_from(60) == 60  # not a whole window yet
    floor.observe(380.0)
    assert floor.level == 380.0
    assert floor.speech_from(60) == voice.NOISE_RATIO * 380.0


def test_one_pause_in_the_window_keeps_the_room_level_however_long_someone_talks():
    floor = voice.NoiseFloor()
    for _ in range(4):
        for _ in range(voice.NOISE_WINDOW_MS // 80 - 1):
            floor.observe(3000.0)  # talking on and on...
        floor.observe(150.0)  # ...with one breath in each five seconds
    assert floor.level == 150.0


def test_a_quiet_room_never_lowers_where_speech_starts_below_the_tuned_level():
    floor = voice.NoiseFloor()
    for _ in range(voice.NOISE_WINDOW_MS // 80):
        floor.observe(10.0)
    assert floor.speech_from(60) == 60


def test_an_utterance_ends_at_its_pause_in_a_room_louder_than_the_tuned_level():
    floor = voice.NoiseFloor()
    for _ in range(voice.NOISE_WINDOW_MS // 80):
        floor.observe(float(FAN))  # five seconds of the fan, heard before anything was said
    audio = voice.utterance(iter([*speech_(10), *fan(40)]), silence_rms=350, floor=floor)
    assert len(audio) == (10 + 13) * voice.FRAME_SAMPLES  # the speech, and the quiet that ended it
    # The tuned level alone took the fan for speech: the utterance ran to its cap.
    audio = voice.utterance(iter([*speech_(10), *fan(300)]), silence_rms=350)
    assert len(audio) >= voice.MAX_UTTERANCE_MS * 16


def test_the_trace_records_the_room_and_where_speech_started_in_numbers():
    floor = voice.NoiseFloor()
    for _ in range(voice.NOISE_WINDOW_MS // 80):
        floor.observe(float(FAN))
    audio = np.zeros(16_000, dtype=np.float32)
    detail = voice.endpoint(audio, Heard("x", 0.9, 1.0, 1.0), 0, 0, 350, floor).as_trace_detail()
    assert detail["room_rms"] == FAN and detail["speech_from"] == round(voice.NOISE_RATIO * FAN)
    assert voice.endpoint(audio, Heard("x", 0.9, 1.0, 1.0), 0, 0, 350).as_trace_detail()[
        "room_rms"] == 0  # fmt: skip


# ------------------------------------------------------------------ asleep, with a fan on
def test_vesper_said_in_a_steady_noise_louder_than_the_tuned_level_wakes_it():
    frames = [*fan(70), *speech_(5), *fan(30)]  # the fan for 5.6 s, "vesper", the fan again
    chat, runner, steps, speaker, _ = make(None, frames=frames)
    chat.transcriber = Hears("Vesper.")
    chat.run()
    assert chat.awake and speaker.said == ["Yes?"]


def test_a_steady_noise_alone_wakes_nothing_and_is_soon_not_heard_at_all():
    chat, runner, steps, speaker, _ = make(None, frames=fan(400))  # 32 s of the fan
    chat.transcriber = Hears("Vesper.")
    chat.run()
    assert not chat.awake and speaker.said == []
    assert len(chat.transcriber.prompts) <= 1  # only before the room was learnt


# ------------------------------------------------------------------ a wake that did not happen
def test_a_wake_like_sound_without_vesper_is_told_with_its_score_never_the_words():
    missed = []
    frames = said(frame(LOUD, marker=WAKE), *speech_(5))
    chat, runner, steps, speaker, _ = make(None, ("Hey there.", 0.9), frames=frames,
                                           on_wake_miss=missed.append)  # fmt: skip
    chat.run()
    assert not chat.awake and missed == [0.9]


def test_talk_the_model_did_not_take_for_the_wake_word_is_never_told():
    missed = []
    chat, runner, steps, speaker, _ = make(None, ("the weather is nice today", 0.9),
                                           frames=said(*speech_(8)),
                                           on_wake_miss=missed.append)  # fmt: skip
    chat.run()
    assert not chat.awake and missed == []


class Refuses:
    """The owner check's stand-in: every voice is someone else's."""

    def wake(self, samples):
        return speaker_id.Verdict(False, 0.18, 0.3)


def test_vesper_in_another_voice_is_told_as_the_voice_not_as_a_miss():
    refused, missed = [], []
    frames = said(frame(LOUD, marker=WAKE), *speech_(5))
    chat, runner, steps, speaker, _ = make(None, ("Hey Vesper.", 0.9), frames=frames,
                                           owner=Refuses(), on_not_owner=refused.append,
                                           on_wake_miss=missed.append)  # fmt: skip
    chat.run()
    assert not chat.awake and [v.score for v in refused] == [0.18] and missed == []


# ------------------------------------------------------------------ the owner's own accent
@pytest.mark.parametrize(("heard", "rest"), [
    ("Whisper.", ""), ("He whisper", ""), ("Okay, whisper", ""),
    ("Whisper, open notepad", "open notepad"), ("the weather is nice", None),
])  # fmt: skip
def test_how_whisper_hears_an_indian_english_vesper_counts_only_when_asked_to(heard, rest):
    """2026-10-18: Windows' Indian-English voices' "Vesper" came back "Whisper." every time
    without vesper's vocabulary; "Whisper" is also the near-miss the check refuses."""
    assert voice.after_wake_word(heard, also=voice.ACCENT_SPELLINGS) == rest
    assert voice.after_wake_word(heard) is None  # without the owner's voice behind it: never


class Owner:
    """The owner check's stand-in: the owner's voice (``yours``) or someone else's."""

    def __init__(self, yours=True, spellings=voice.ACCENT_SPELLINGS):
        self.yours, self.spellings = yours, spellings

    def wake(self, samples):
        return speaker_id.Verdict(self.yours, 0.6 if self.yours else 0.1, 0.3)


def test_vesper_heard_as_whisper_wakes_it_in_the_owners_voice():
    chat, runner, steps, speaker, _ = make(None, ("Whisper.", 0.9), frames=said(*speech_(5)),
                                           owner=Owner())  # fmt: skip
    chat.run()
    assert chat.awake and speaker.said == ["Yes?"]


def test_whisper_in_another_voice_or_with_no_owner_enrolled_wakes_nothing():
    refused = []
    chat, runner, steps, speaker, _ = make(None, ("Whisper.", 0.9), frames=said(*speech_(5)),
                                           owner=Owner(yours=False),
                                           on_not_owner=refused.append)  # fmt: skip
    chat.run()
    assert not chat.awake and len(refused) == 1
    chat, runner, steps, speaker, _ = make(None, ("Whisper.", 0.9), frames=said(*speech_(5)))
    chat.run()
    assert not chat.awake and speaker.said == []  # no voiceprint: the near-miss rule stands


def test_the_owner_check_knows_the_accents_spellings_and_what_enrolment_heard():
    owner = speaker_id.OwnerCheck(None, speaker_id.Voiceprint(
        [1.0], [0.9], 0.2, 0.4, 8, "now", spellings=["wesper", "whisper"]))  # fmt: skip
    assert owner.spellings == ("whisper", "whispers", "wesper")


def test_the_spellings_are_kept_with_the_voiceprint_and_old_ones_load_without():
    printed = speaker_id.Voiceprint([1.0], [0.9], 0.2, 0.4, 8, "now", spellings=["whisper"])
    assert speaker_id.Voiceprint.from_dict(printed.as_dict()).spellings == ["whisper"]
    old = printed.as_dict()
    del old["spellings"]
    assert speaker_id.Voiceprint.from_dict(old).spellings == []


@pytest.mark.parametrize(("heard", "learnt"), [
    ("Whisper.", "whisper"), ("Hey, whisper", "whisper"), ("He whisper", "whisper"),
    ("Okay.", None), ("What?", None), ("the weather is nice", None), ("", None),
])  # fmt: skip
def test_enrolment_learns_only_a_word_in_the_wake_words_place_that_could_be_it(heard, learnt):
    assert voice.wake_spelling(heard) == learnt
