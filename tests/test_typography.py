"""The gate reads typographic characters as what they stand for (2026-12-08,
safety/typography.py): a number copied from a PDF or a web page, words typed on a phone.

Every value is made up (the test card, a synthetic Aadhaar number). The characters are written by
code point so that no editor can quietly turn one into its ASCII twin.
"""

import pytest

from vesper.core.enums import Sensitivity
from vesper.safety import personal
from vesper.safety.redaction import Redactor
from vesper.safety.sensitivity import EgressGate
from vesper.safety.typography import plain

CARD = ("4111", "1111", "1111", "1111")
AADHAAR = ("2345", "6789", "0124")
SEPARATORS = [0x2010, 0x2011, 0x2012, 0x2013, 0x2212, 0x00A0, 0x2007, 0x2009, 0x202F, 0x3000]


def classify(text):
    return EgressGate(Redactor()).classify(text)


@pytest.mark.parametrize("code", SEPARATORS, ids=hex)
@pytest.mark.parametrize(("kind", "parts"), [("payment_card", CARD), ("aadhaar", AADHAAR)])
def test_a_number_copied_with_typographic_separators_is_found_and_masked(code, kind, parts):
    number = chr(code).join(parts)
    text = f"use {number} please"
    result = classify(text)
    assert result.level is Sensitivity.CRITICAL and kind in result.kinds
    assert result.mask_critical(text) == f"use [PII:{kind}] please"


@pytest.mark.parametrize("code", [0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, 0x00AD], ids=hex)
def test_characters_nobody_sees_do_not_hide_a_number(code):
    hidden = chr(code)
    number = hidden.join("4111111111111111")
    text = f"{hidden}use {number}{hidden} please"
    result = classify(text)
    assert "payment_card" in result.kinds
    assert result.mask_critical(text) == f"{hidden}use [PII:payment_card]{hidden} please"


@pytest.mark.parametrize("zero", [0xFF10, 0x0966, 0x0C66, 0x0660], ids=hex)
def test_other_digits_are_digits(zero):
    number = "".join(chr(zero + int(d)) for d in "4111111111111111")
    assert "payment_card" in classify(f"use {number} please").kinds


def test_a_full_width_address_is_an_address():
    assert "email" in classify("write to someone" + chr(0xFF20) + "example.org").kinds


@pytest.mark.parametrize("code", [0x2019, 0x2018, 0x02BC, 0xFF07], ids=hex)
@pytest.mark.parametrize("text", ["I'm pregnant", "I've been diagnosed with lupus",
                                  "I can't afford my rent"])  # fmt: skip
def test_a_phone_keyboards_apostrophe_is_an_apostrophe(code, text):
    typed = text.replace("'", chr(code))
    assert personal.find(typed) == personal.find(text) != []
    assert classify(typed).level is Sensitivity.HIGH


def test_a_stored_secret_with_such_a_character_is_still_found():
    secret = "corr" + chr(0x2019) + "ect horse battery"
    result = EgressGate(Redactor({"made_up": secret})).classify(f"it is {secret} ok")
    assert result.level is Sensitivity.CRITICAL


def test_plain_text_is_handed_back_as_it_is():
    text = "nothing to fold here"
    assert plain(text) == (text, None)
    assert classify("the meeting moved to 3" + chr(0x2013) + "4 pm").level is Sensitivity.NORMAL
