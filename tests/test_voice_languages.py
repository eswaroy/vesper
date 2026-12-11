"""W12: Telugu through the pipeline, with stand-ins for every model and voice (no audio device)."""

from types import SimpleNamespace

import pytest

from vesper.core import languages, speech, voices
from vesper.core.enums import Route, Sensitivity
from vesper.core.resolver import Verdict
from vesper.core.router import UNREAD_REASON, decide_route
from vesper.core.voice import unfinished
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import UNREAD_SCRIPT, EgressBlockedError, EgressGate


# ------------------------------------------------------------------ the gate
@pytest.mark.parametrize(
    "text", ["నాకు ఆరోగ్యం బాగా లేదు", "मेरा बैंक खाता", "summarise this\nనాకు ఆరోగ్యం బాగా లేదు"]
)
def test_words_the_rules_cannot_read_never_leave(text):
    gate = EgressGate(Redactor())
    result = gate.classify(text)
    assert result.level is Sensitivity.HIGH and UNREAD_SCRIPT in result.kinds
    with pytest.raises(EgressBlockedError):
        gate.check(text, destination="a hosted model", ceiling=Sensitivity.NORMAL)


@pytest.mark.parametrize(
    "text", ["open excel", "what is the café's menu", "send it to రవి today please"]
)
def test_english_with_a_name_in_it_is_read_as_before(text):
    assert EgressGate(Redactor()).classify(text).level is Sensitivity.NORMAL


# ------------------------------------------------------------------ the resolver and the router
def test_nothing_is_dispatched_from_unread_script():
    from vesper.capabilities.registry import Registry
    from vesper.core.resolver import Resolver

    resolver = Resolver(Registry.load())
    # A vector that would match anything strongly must not matter: the words decide first.
    found = resolver.resolve("ఎక్సెల్ తెరువు", None)
    assert found.verdict is Verdict.NO_CAPABILITY and not found.candidates


def test_unread_words_never_reach_the_wish_list():
    from vesper.safety.side_effects import classify

    resolution = SimpleNamespace(verdict=Verdict.NO_CAPABILITY)
    decision = decide_route(resolution, classify("భారతదేశ రాజధాని ఏది"), "భారతదేశ రాజధాని ఏది")
    assert decision.route is Route.MODEL and decision.reason == UNREAD_REASON


def test_words_cut_on_a_telugu_conjunction_wait_for_the_rest():
    assert unfinished("నా మెయిల్ గురించి")
    assert not unfinished("నా మెయిల్ చదువు")


# ------------------------------------------------------------------ the transcriber
class _Segment:
    def __init__(self, text, logprob=-0.1):
        self.text, self.avg_logprob, self.no_speech_prob = text, logprob, 0.0


class _Model:
    """Stands in for one WhisperModel: its detected share of English, and what it hears."""

    def __init__(self, p_english=0.99, text=""):
        self.p_english, self.text, self.asked = p_english, text, []

    def detect_language(self, audio):
        return "en", self.p_english, [("en", self.p_english), ("te", 1 - self.p_english)]

    def transcribe(self, audio, **options):
        self.asked.append(options)
        return iter([_Segment(self.text)]), SimpleNamespace(duration=1.0)


class _English:
    def __init__(self, text="open excel"):
        self.text, self.calls = text, []

    def transcribe(self, audio, *, prompt=True):
        self.calls.append(prompt)
        return speech.Heard(self.text, 0.9, 1.0, 5.0)


def _transcriber(p_english, native="", english="open excel"):
    return speech.LanguageTranscriber(
        _English(english), detector=_Model(p_english), telugu=_Model(text=native)
    )


def test_english_stays_english():
    heard = _transcriber(0.95, "ఎక్సెల్ తెరువు").transcribe([0.0])
    assert (heard.text, heard.language) == ("open excel", "en")


def test_telugu_read_by_the_rules_is_the_english_they_mean():
    heard = _transcriber(0.01, "ఎక్సెల్ తెరువు").transcribe([0.0])
    assert (heard.text, heard.language, heard.native, heard.read) == (
        "open excel", "te", "ఎక్సెల్ తెరువు", "request")  # fmt: skip


def test_a_word_written_out_marks_the_reading():
    heard = _transcriber(0.01, "రవి ఫైల్ తెరువు").transcribe([0.0])
    assert (heard.text, heard.read) == ("open ravi file", "request?")


def test_telugu_the_rules_cannot_read_stays_in_telugu():
    heard = _transcriber(0.01, "భారతదేశ రాజధాని ఏది").transcribe([0.0])
    assert (heard.text, heard.language, heard.read) == ("భారతదేశ రాజధాని ఏది", "te", "")


def test_the_wake_word_check_is_always_english_alone():
    transcriber = _transcriber(0.01, "ఎక్సెల్ తెరువు")
    heard = transcriber.transcribe([0.0], prompt=False)
    assert heard.language == "en" and transcriber.english.calls == [False]
    assert not transcriber._telugu.asked


def test_the_telugu_model_never_translates():
    transcriber = _transcriber(0.01, "ఎక్సెల్ తెరువు")
    transcriber.transcribe([0.0])
    assert transcriber._telugu.asked[0]["task"] == "transcribe"
    assert transcriber._telugu.asked[0]["language"] == "te"


def test_not_telugu_script_after_all_keeps_the_english_hearing():
    heard = _transcriber(0.01, "abc").transcribe([0.0])
    assert (heard.text, heard.language) == ("open excel", "en")


def test_the_wake_word_said_in_a_telugu_sentence():
    heard = _transcriber(0.01, "వెస్పర్ ఎక్సెల్ తెరువు").transcribe([0.0])
    assert heard.text == "vesper open excel"


def test_english_only_until_the_owner_switches_telugu_on(monkeypatch):
    monkeypatch.setattr(speech, "Transcriber", _English)
    assert isinstance(speech.open_transcriber(), _English)
    languages.set_selected("te", True)
    monkeypatch.setattr(speech, "LanguageTranscriber", lambda english: ("both", english))
    assert speech.open_transcriber()[0] == "both"


def test_telugu_that_cannot_load_is_said_and_english_goes_on(monkeypatch):
    monkeypatch.setattr(speech, "Transcriber", _English)
    languages.set_selected("te", True)

    def refuses(english):
        raise speech.SpeechModelError("a file is missing")

    monkeypatch.setattr(speech, "LanguageTranscriber", refuses)
    said = []
    assert isinstance(speech.open_transcriber(say=said.append), _English)
    assert "English only" in said[0]


# ------------------------------------------------------------------ the translator (E5)
class _Translator:
    def __init__(self, english="what is the capital of india"):
        self.english, self.asked = english, []

    def translate(self, text):
        self.asked.append(text)
        return SimpleNamespace(text=self.english)


def test_what_the_rules_cannot_read_is_translated_when_admitted():
    translator = _Translator()
    transcriber = speech.LanguageTranscriber(
        _English(), detector=_Model(0.01), telugu=_Model(text="భారతదేశ రాజధాని ఏది"),
        translator=translator,
    )  # fmt: skip
    heard = transcriber.transcribe([0.0])
    assert (heard.text, heard.language, heard.read) == (
        "what is the capital of india", "te", "translated")  # fmt: skip
    assert translator.asked == ["భారతదేశ రాజధాని ఏది"]


def test_what_the_rules_read_never_goes_to_the_translator():
    translator = _Translator()
    transcriber = speech.LanguageTranscriber(
        _English(), detector=_Model(0.01), telugu=_Model(text="ఎక్సెల్ తెరువు"),
        translator=translator,
    )  # fmt: skip
    assert transcriber.transcribe([0.0]).read == "request" and not translator.asked


def test_the_wake_word_is_kept_and_never_translated():
    translator = _Translator("what is the capital of india")
    transcriber = speech.LanguageTranscriber(
        _English(), detector=_Model(0.01), telugu=_Model(text="వెస్పర్ భారతదేశ రాజధాని ఏది"),
        translator=translator,
    )  # fmt: skip
    assert transcriber.transcribe([0.0]).text == "vesper what is the capital of india"
    assert translator.asked == ["భారతదేశ రాజధాని ఏది"]


def test_a_translator_only_once_the_owner_admitted_it(monkeypatch):
    from vesper.core import indictrans, telugutranslate

    monkeypatch.setattr(speech, "Transcriber", _English)
    languages.set_selected("te", True)
    built = []
    monkeypatch.setattr(speech, "LanguageTranscriber",
                        lambda english, translator=None: built.append(translator))  # fmt: skip
    monkeypatch.setattr(indictrans, "Translator", lambda direction: ("translator", direction))
    speech.open_transcriber()
    telugutranslate.switch(True)
    speech.open_transcriber()
    assert built == [None, ("translator", indictrans.READ_TELUGU)]


def test_a_translator_that_cannot_load_is_said_and_telugu_goes_on(monkeypatch):
    from vesper.core import indictrans, telugutranslate

    monkeypatch.setattr(speech, "Transcriber", _English)
    languages.set_selected("te", True)
    telugutranslate.switch(True)
    built = []
    monkeypatch.setattr(speech, "LanguageTranscriber",
                        lambda english, translator=None: built.append(translator))  # fmt: skip

    def refuses(direction):
        raise speech.SpeechModelError("a file is missing")

    monkeypatch.setattr(indictrans, "Translator", refuses)
    said = []
    speech.open_transcriber(say=said.append)
    assert built == [None] and "rules only" in said[0]


# ------------------------------------------------------------------ the voice
class _Voice:
    def __init__(self):
        self.lines, self.stopped = [], 0

    def say(self, line):
        self.lines.append(line)

    def stop(self):
        self.stopped += 1

    def close(self):
        pass


def test_each_script_in_its_own_voice():
    english, telugu = _Voice(), _Voice()
    speaker = voices.ScriptSpeaker(english, telugu=lambda: telugu)
    speaker.say("విన్నది: open excel. సరేనా?")
    assert telugu.lines == ["విన్నది:", "సరేనా?"] and english.lines == ["open excel."]


def test_english_alone_never_loads_the_telugu_voice():
    def never():
        raise AssertionError("the Telugu voice was loaded for English words")

    english = _Voice()
    voices.ScriptSpeaker(english, telugu=never).say("Done: open excel at 9.")
    assert english.lines == ["Done: open excel at 9."]


def test_a_stop_ends_every_run_still_to_come():
    english, telugu = _Voice(), _Voice()
    speaker = voices.ScriptSpeaker(english, telugu=lambda: telugu)

    def stops_on_first(line):
        english.lines.append(line)
        speaker.stop()

    english.say = stops_on_first
    speaker.say("first ఇది రెండవది last")
    assert english.lines == ["first"] and telugu.lines == []


def test_a_telugu_voice_that_cannot_load_says_nothing_and_says_why():
    def refuses():
        raise OSError("no such file")

    english = _Voice()
    speaker = voices.ScriptSpeaker(english, telugu=refuses)
    speaker.say("సరే")
    assert english.lines == [] and "Telugu voice" in speaker.why


def test_every_telugu_voice_is_pinned():
    family, name = voices.parse(voices.TELUGU_VOICE)
    assert name in family.voices


def test_the_speaker_stays_as_it_was_until_telugu_is_on(monkeypatch):
    plain = voices.open_speaker(today=_Voice)
    assert isinstance(plain, _Voice)
    languages.set_selected("te", True)
    assert isinstance(voices.open_speaker(today=_Voice), voices.ScriptSpeaker)


def test_telugu_survives_what_is_said_and_how_it_is_cut():
    from vesper.core.speech import clean_for_speech

    line = "భారతదేశ రాజధాని న్యూఢిల్లీ. అది పెద్ద నగరం."
    assert clean_for_speech(line) == line
    assert " ".join(voices.sentences(voices.speakable(line))) == line
    said = []
    from vesper.core.conversation import SpokenStream

    stream = SpokenStream(said.append)
    stream.feed(line)
    stream.finish()
    assert said == ["భారతదేశ రాజధాని న్యూఢిల్లీ.", "అది పెద్ద నగరం."]


# ------------------------------------------------------------------ the owner's names
def test_names_reach_a_request_and_never_the_wake_check(monkeypatch):
    asked = []

    class Model:
        def transcribe(self, audio, **options):
            asked.append(options)
            return iter([]), SimpleNamespace(duration=0.0)

    hearing = speech.Transcriber.__new__(speech.Transcriber)
    hearing._model, hearing.names = Model(), "Ravi Teja, Atlas"
    hearing.transcribe([0.0])
    hearing.transcribe([0.0], prompt=False)
    assert asked[0]["hotwords"] == "Ravi Teja, Atlas"
    assert asked[1]["hotwords"] is None and asked[1]["initial_prompt"] is None


def test_the_front_door_hands_over_the_names(monkeypatch):
    monkeypatch.setattr(speech, "Transcriber", _English)
    monkeypatch.setattr(speech, "personal_words", lambda: "Ravi Teja")
    assert speech.open_transcriber().names == "Ravi Teja"


def test_what_could_not_be_read_is_said_plainly():
    assert "say it in English" in languages.unread_reply()
    assert "తెలుగు" not in languages.unread_reply()
    languages.set_selected("te", True)
    assert "తెలుగు" in languages.unread_reply() and "say it in English" in languages.unread_reply()


# ------------------------------------------------------------------ the local rung's messages
def test_the_local_model_gets_one_system_message_first():
    """Qwen's chat template refuses a second: found live, HTTP 500 on a spoken local answer."""
    from vesper.core.cascade import _one_system_message

    merged = _one_system_message([
        {"role": "system", "content": "persona"}, {"role": "system", "content": "be brief"},
        {"role": "user", "content": "earlier"}, {"role": "assistant", "content": "said"},
        {"role": "system", "content": "a note"}, {"role": "user", "content": "now"},
    ])  # fmt: skip
    assert merged[0] == {"role": "system", "content": "persona\n\nbe brief\n\na note"}
    assert [m["role"] for m in merged] == ["system", "user", "assistant", "user"]
    one = [{"role": "system", "content": "persona"}, {"role": "user", "content": "now"}]
    assert _one_system_message(one) == one
