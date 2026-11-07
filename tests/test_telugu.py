"""W12: Telugu spoken words read by rules. No model: every expectation is written out here."""

import pytest

from vesper.core import languages, telugu
from vesper.memory.reminders import read_due


@pytest.mark.parametrize(
    ("said", "kind", "english"),
    [
        ("అవును", "yes", "yes"),
        ("సరే", "yes", "yes"),
        ("వద్దు", "no", "no"),
        ("వద్దీ", "no", "no"),  # one letter off, heard live: towards no is safe
        ("కాదు", "no", "no"),
        ("లేదండి", "no", "no"),
        ("ఆపు", "control", "cancel"),
        ("ఆగు", "control", "wait"),
        ("కొనసాగించు", "control", "continue"),
        ("నిద్రపో", "control", "go to sleep"),
        ("ధన్యవాదాలు", "control", "thanks"),
        ("రెండు", "choice", "two"),
        ("ఎక్సెల్ తెరువు", "request", "open excel"),
        ("నా రిమైండర్లు చూపించు", "request", "show my reminders"),
        ("నా మెయిల్ చదువు", "request", "read my mail"),
        ("రేపటి సమావేశం రద్దు చేయి", "request", "cancel tomorrow's meeting"),
        ("బ్లూటూత్ ఆన్ చేయి", "request", "turn on bluetooth"),
        ("వాల్యూమ్ పెంచు", "request", "turn up the volume"),
        ("సమయం ఎంత", "request", "what time is it"),
        ("రేపు ఉదయం తొమ్మిది గంటలకు నాకు గుర్తు చేయి", "request", "remind me tomorrow at 9am"),
        ("రేపు సాయంత్రం ఆరింటికి బ్యాంక్కి కాల్ గుర్తు చేయి", "request", "remind me tomorrow at 6pm to bank call"),
        ("రేపు కాదు ఎల్లుండి", "correction", "no, the day after tomorrow"),
        ("రేపు తొమ్మిది గంటలకు మార్చు", "correction", "make that tomorrow at 9"),
        ("ఎల్లుండి ఉదయం తొమ్మిదిన్నరకు మార్చు", "correction", "make that the day after tomorrow at 9:30am"),
        ("వద్దు ఇంకో టాబ్", "correction", "no, the other tab"),
        ("మరొకటి", "correction", "no, the other one"),
    ],
)
def test_what_the_rules_read(said, kind, english):
    found = telugu.read(said)
    assert found is not None and (found.kind, found.english) == (kind, english)


@pytest.mark.parametrize(
    "said",
    [
        "బాబు",  # a mis-hearing of ఆపు: matches nothing
        "భారతదేశ రాజధాని ఏది",  # an open question: the local model's
        "ఈ రోజు వాతావరణం ఎలా ఉంది",
        "",
    ],
)
def test_what_they_cannot_read_is_none(said):
    assert telugu.read(said) is None


def test_a_yes_is_never_fuzzy():
    """A mis-hearing may fail towards no, never towards yes."""
    for near_yes in ("అవున", "సరా", "ఓకా", "అవునూ"):
        found = telugu.read(near_yes)
        assert found is None or found.kind != "yes"


def test_a_no_anywhere_in_a_short_answer_wins():
    assert telugu.read("అవును వద్దు").kind == "no"
    assert telugu.read("సరే కాదు").kind == "no"


def test_an_unknown_word_is_written_out_and_marked_unsure():
    found = telugu.read("రవి ఫైల్ తెరువు")
    assert found.english == "open ravi file" and not found.sure


def test_romanise_is_readable():
    assert telugu.romanise("రవి") == "ravi"
    assert telugu.romanise("కిరణ్") == "kiran"


@pytest.mark.parametrize(
    ("said", "hour", "minute"),
    [
        ("రేపు ఉదయం తొమ్మిది గంటలకు", 9, 0),
        ("రేపు సాయంత్రం ఆరింటికి", 18, 0),
        ("రేపు రాత్రి పదిన్నరకు", 22, 30),
        ("రేపు ఉదయం తొమ్మిదింటికి", 9, 0),
    ],
)
def test_a_telugu_time_reads_through_the_english_time_reader(said, hour, minute):
    english = telugu.read(said + " మార్చు").english
    due = read_due(english).due
    assert due is not None and due.has_time and (due.at.hour, due.at.minute) == (hour, minute)


def test_a_bare_hour_stays_a_question_never_a_guess():
    english = telugu.read("రేపు తొమ్మిది గంటలకు మార్చు").english
    assert read_due(english).due is None or not read_due(english).due.has_time


@pytest.mark.parametrize(
    ("text", "unread"),
    [
        ("open excel", False),
        ("రేపు మీటింగ్", True),
        ("भारत की राजधानी", True),  # any Indian script: the English rules cannot read it
        ("open రవి's report please now and also the others", False),  # a name inside English
        ("", False),
    ],
)
def test_unread_script(text, unread):
    assert languages.unread_script(text) is unread


def test_telugu_is_off_until_the_owner_switches_it_on(tmp_path, monkeypatch):
    assert languages.selected() == ()
    assert languages.set_selected("te", True) == ("te",)
    assert languages.selected() == ("te",)
    assert languages.set_selected("te", False) == ()
    with pytest.raises(ValueError, match="not a language"):
        languages.set_selected("xx", True)


@pytest.mark.parametrize(
    ("said", "english"),
    [
        ("నా reminders చూపించు", "show my reminders"),
        ("excel తెరువు", "open excel"),
        ("నా GitHub చూపించు", "show my GitHub"),
    ],
)
def test_code_switching_reads_the_same(said, english):
    found = telugu.read(said)
    assert found is not None and found.english == english and found.sure
