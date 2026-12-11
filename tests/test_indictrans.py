"""IndicTrans2's text preparation, ported (top-tier E5, documents/telugu-reading.md).

Each expected value is worked out by hand from the upstream source the port follows
(IndicTransToolkit's ``IndicProcessor`` and the Indic NLP Library's normaliser, tokeniser,
detokeniser and transliterator, all MIT); no upstream code is run here or anywhere in vesper."""

import pytest

from vesper.core import indictrans as it


def test_telugu_letters_move_to_devanagari_by_their_place_in_the_block():
    # Telugu's short e sign (U+0C46) lands on Devanagari's own short e sign (U+0946)
    assert it.to_devanagari("తెలుగు") == "तॆलुगु"
    assert it.from_devanagari("तॆलुगु") == "తెలుగు"


def test_what_is_not_in_the_script_block_stays_as_it_is():
    assert it.to_devanagari("abc 123 ?") == "abc 123 ?"
    # the dandas are shared by every Indic script and never moved
    assert it.from_devanagari("।") == "।"


def test_the_telugu_normaliser_drops_joiners_and_composes_the_two_part_vowel():
    assert it.normalize_telugu("క‍మ‌ల") == "కమల"
    assert it.normalize_telugu("కై") == "కై"
    assert it.normalize_telugu("దుః") == "దుః"
    assert it.normalize_telugu("దు:") == "దుః"  # a colon after a Telugu letter is its visarga
    assert it.normalize_telugu("a b") == "a b"


def test_indic_tokens_split_punctuation_and_keep_numbers_whole():
    assert it.tokenize_indic("రేపు, ఉదయం.") == ["రేపు", ",", "ఉదయం", "."]
    assert it.tokenize_indic("10/12/2026 న") == ["10/12/2026", "న"]


def test_indic_detokeniser_attaches_punctuation():
    assert it.detokenize_indic("రేపు , ఉదయం .") == "రేపు, ఉదయం."
    assert it.detokenize_indic('అతను " సరే " అన్నాడు') == 'అతను "సరే" అన్నాడు'


def test_telugu_is_prepared_as_tagged_devanagari():
    prepared = it.prepare("రేపు ఉదయం.", it.TELUGU, it.ENGLISH)
    assert prepared.text == "tel_Telu eng_Latn रेपु उदयं ."
    assert prepared.placeholders == {}


def test_an_address_and_a_long_number_become_placeholders_and_come_back():
    prepared = it.prepare("me@example.com కి 9876543210 పంపు", it.TELUGU, it.ENGLISH)
    # the tokeniser spaces the mark out, as upstream; its spellings all map back
    assert "@" not in prepared.text and "< ID1 >" in prepared.text
    assert prepared.placeholders["< ID1 >"] == "me@example.com"
    finished = it.finish("Send <ID1> to <ID2>", it.ENGLISH, prepared.placeholders)
    assert "me@example.com" in finished


def test_english_output_is_detokenised():
    # a full stop after a word that already ends in one is not doubled
    assert it.finish("Remind me at 9 a.m. .", it.ENGLISH, {}) == "Remind me at 9 am"
    assert it.finish("What 's the time ?", it.ENGLISH, {}) == "What's the time?"
    assert it.finish("Open ( the ) file , please .", it.ENGLISH, {}) == "Open (the) file, please."
    assert it.finish('He said " yes " .', it.ENGLISH, {}) == 'He said "yes".'


def test_english_is_prepared_with_its_punctuation_split():
    prepared = it.prepare("What's the time, please?", it.ENGLISH, it.TELUGU)
    assert prepared.text == "eng_Latn tel_Telu What 's the time , please ?"


def test_a_sentence_final_full_stop_is_split_but_not_an_abbreviation():
    assert it.tokenize_english("Call me at 9 a.m.") == ["Call", "me", "at", "9", "a.m."]
    assert it.tokenize_english("Call Dr. Rao now.") == ["Call", "Dr.", "Rao", "now", "."]


def test_telugu_output_comes_back_in_telugu_script():
    assert it.finish("रेपु उदयं .", it.TELUGU, {}) == "రేపు ఉదయం."


@pytest.mark.parametrize(
    ("hypothesis", "reference", "low", "high"),
    [
        ("రేపు ఉదయం", "రేపు ఉదయం", 99.9, 100.0),
        ("", "రేపు ఉదయం", 0.0, 0.0),
        ("abcdef", "uvwxyz", 0.0, 0.0),
        ("remind me tomorrow", "remind me tomorrow morning", 50.0, 99.0),
    ],
)
def test_chrf_scores_character_overlap(hypothesis, reference, low, high):
    assert low <= it.chrf(hypothesis, reference) <= high


def test_every_pin_is_under_its_own_folder_with_a_full_hash():
    for name, bundle in it.BUNDLES.items():
        assert name in (it.READ_TELUGU, it.WRITE_TELUGU)
        names = {pin.relative.rsplit("/", 1)[1] for pin in bundle.files}
        assert {"encoder_model.onnx", "decoder_model.onnx", "decoder_with_past_model.onnx",
                "tokenizer_src.json", "tokenizer_tgt.json", "tokenizer_meta.json",
                "generation_config.json"} <= names  # fmt: skip
        for pin in bundle.files:
            assert pin.relative.startswith(bundle.folder + "/")
            assert not pin.relative.endswith((".py", ".bin", ".pt", ".pkl", ".png"))
            assert len(pin.digest) in (40, 64) and pin.size > 0
            assert pin.url and bundle.commit in pin.url


def test_voice_setup_translate_fetches_both_directions_alone(monkeypatch, capsys):
    from vesper.cli import voice as voice_cli

    asked = []
    monkeypatch.setattr(it, "setup", lambda: asked.append("both") or [])
    assert voice_cli._setup(translate=True) == 0
    assert asked == ["both"]
    out = capsys.readouterr().out
    assert "indictrans2-indic-en-dist-200M-ONNX-int8" in out and "measurement" in out


def test_the_translator_refuses_files_that_do_not_match_their_pins(tmp_path, monkeypatch):
    from vesper.core import speech

    monkeypatch.setattr(speech, "models_dir", lambda: tmp_path)
    monkeypatch.setattr(it, "models_dir", lambda: tmp_path)
    with pytest.raises(it.SpeechModelError, match="voice setup --translate"):
        it.Translator(it.READ_TELUGU)
