"""A voice note sent to a chat channel, heard on this machine (documents/telegram-channel-plan.md,
T6, TG7).

The note (OGG/Opus) is decoded and transcribed in memory by the laptop's own pinned speech-to-text;
nothing of the sound is written. Its words run at the channel's heard entry point, where every
dispatch asks and what always asks never runs. Only a button or typed words answer a question: a
"yes" can be misheard, and it can be anyone's voice.

An answer can go back the same way (T8, ``speak``): the laptop's own chosen voice, made in memory.
"""

import io
import re
import time
from dataclasses import dataclass
from typing import Any

MAX_S = 120
SAID_BITS = 32_000
MAKE_S = 15.0  # no new sentence is begun after this: the next request is waiting
MAX_SAID_S = 60  # an answer said back; the text above it has the rest
SAMPLE_RATE = 16_000
TOO_LONG = "That is over 2 minutes, the longest voice note I listen to. Nothing was run."
NOT_SOUND = "I could not read that voice note. Nothing was run."
NOTHING = "I could not hear any words in that. Nothing was run."
NO_MODEL = "I cannot hear voice notes yet: type `vesper voice setup` at the laptop."
NOT_ECHOED = "I heard you. The words are private, so I do not repeat them here."
ANSWER_FIRST = (
    "A voice note cannot answer a question. Press a button or type yes or no first, then send the "
    "note again."
)


class NotHeard(Exception):
    """Why a note was not heard, in words for the owner."""


@dataclass(frozen=True, slots=True)
class Note:
    file_id: str
    seconds: int = 0


def note_in(message: dict[str, Any]) -> Note | None:
    """The voice note of a Bot API message; never an audio file or a video."""
    found = message.get("voice")
    if not isinstance(found, dict) or not isinstance(found.get("file_id"), str):
        return None
    seconds = found.get("duration")
    return Note(found["file_id"], seconds if isinstance(seconds, int) else 0)


def decode(data: bytes) -> Any:
    """``data`` as 16 kHz mono float32 samples; only OGG/Opus, at most ``MAX_S`` whatever length
    the message gave."""
    import av
    import numpy as np

    parts, count = [], 0
    try:
        with av.open(io.BytesIO(data), format="ogg") as container:
            stream = next(iter(container.streams.audio), None)
            if stream is None or stream.codec_context.name not in ("opus", "libopus"):
                raise NotHeard(NOT_SOUND)
            resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
            for frame in container.decode(stream):
                frame.pts = None
                for made in resampler.resample(frame):
                    parts.append(made.to_ndarray().reshape(-1))
                    count += parts[-1].size
                if count > (MAX_S + 1) * SAMPLE_RATE:
                    raise NotHeard(TOO_LONG)
            parts += [made.to_ndarray().reshape(-1) for made in resampler.resample(None)]
    except (av.error.FFmpegError, ValueError) as error:
        raise NotHeard(NOT_SOUND) from error
    if not parts:
        raise NotHeard(NOT_SOUND)
    return np.concatenate(parts).astype(np.float32)


def encode(samples: Any, rate: int = SAMPLE_RATE, bits: int = 16_000) -> bytes:
    """16-bit mono ``samples`` as a voice note, OGG/Opus, in memory. 16 kbit/s is the low end of
    what a phone sends."""
    import av
    import numpy as np

    out = io.BytesIO()
    with av.open(out, "w", format="ogg") as container:
        stream = container.add_stream("libopus", rate=48_000, layout="mono")
        stream.bit_rate = bits
        sound = np.asarray(samples, dtype=np.int16).reshape(1, -1)
        frame = av.AudioFrame.from_ndarray(sound, format="s16", layout="mono")
        frame.sample_rate = rate
        for packet in (*stream.encode(frame), *stream.encode(None)):
            container.mux(packet)
    return out.getvalue()


def hear(data: bytes, transcriber: Any) -> tuple[str, dict[str, Any]]:
    """The note's words as vesper's readers take them, and numbers about the sound for the trace."""
    from vesper.core import spokenwords
    from vesper.core.voice import endpoint, strip_wake_word, tuned_silence

    samples = decode(data)
    heard = transcriber.transcribe(samples)
    detail = endpoint(samples, heard, 0, 0, tuned_silence()).as_trace_detail()
    words = spokenwords.normalise(strip_wake_word(heard.text)).strip()
    if not words:
        raise NotHeard(NOTHING)
    return words, {**detail, "voice_note": True}


def speak(text: str, engine: Any, *, within_s: float = MAKE_S) -> tuple[str, bytes] | None:
    """``text`` said by ``engine`` in whole sentences, at most ``MAX_SAID_S`` long and no more than
    ``within_s`` makes: the words said and the voice note. None when there is nothing to say, or
    the voice cannot read its script."""
    import numpy as np

    from vesper.core.conversation import SpokenStream
    from vesper.core.languages import holds_unread_script
    from vesper.core.voices import sentences, speakable

    for mark in SpokenStream.STOP_AT:
        text = text.partition(mark)[0]
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = re.sub(r"\s*\[\d+\]", "", text)
    if not text.strip() or holds_unread_script(text):
        return None
    said, sound, room = [], [], MAX_SAID_S * engine.rate
    quiet = np.zeros(int(engine.pause_s * engine.rate), dtype=np.float32)
    started = time.perf_counter()
    for sentence in sentences(speakable(text)):
        if said and time.perf_counter() - started >= within_s:
            break
        made = np.concatenate([np.asarray(engine.synthesize(sentence), dtype=np.float32), quiet])
        if len(made) > room:
            break
        room -= len(made)
        said.append(sentence)
        sound.append(made)
    if not said:
        return None
    samples = (np.clip(np.concatenate(sound), -1.0, 1.0) * 32767).astype(np.int16)
    return " ".join(said), encode(samples, engine.rate, SAID_BITS)
