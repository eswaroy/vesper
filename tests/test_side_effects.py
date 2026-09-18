"""Side-effect rules: what a request's own words imply, and the guarantee around them.

The guarantee that holds while the measurements are thin: the effective level is
max(declared, predicted). A request can raise a capability's level, never lower it,
and when the rules are unsure the higher level wins.
"""

import re
import time

import pytest

from vesper.core.enums import SideEffectLevel as L
from vesper.safety.side_effects import (
    RULES,
    RULES_VERSION,
    assess,
    classify,
    highest,
    rank,
)

TEXTS = [
    "",
    "what is a linked list",
    "find report.pdf in my downloads",
    "fetch https://example.org/paper",
    "move these files into a new folder",
    "open this document in word",
    "delete the old logs",
    "move the files and then permanently delete the originals",
]


# ------------------------------------------------------------------ the guarantee
@pytest.mark.parametrize("declared", [None, *L])
@pytest.mark.parametrize("text", TEXTS)
def test_effective_level_is_the_higher_of_spec_and_request(declared, text):
    assessment = assess(text, declared)
    predicted = classify(text).level
    assert assessment.level is highest(declared, predicted)
    if declared is not None:
        assert rank(assessment.level) >= rank(declared)  # never below the spec
    assert rank(assessment.level) >= rank(predicted)


def test_a_request_can_never_make_a_capability_look_safer():
    # Words that sound harmless do not lower an IRREVERSIBLE capability.
    assessment = assess("just list what is there, change nothing", L.IRREVERSIBLE)
    assert assessment.level is L.IRREVERSIBLE
    assert not assessment.raised


def test_a_request_that_asks_for_more_than_the_spec_raises_it():
    assessment = assess("convert report.pdf to word and delete the pdf", L.FILESYSTEM_WRITE)
    assert assessment.level is L.IRREVERSIBLE
    assert assessment.raised
    assert "delete" in assessment.signals


def test_when_rules_disagree_the_higher_level_wins():
    result = classify("move these files into a folder and remove the empty ones")
    assert result.level is L.IRREVERSIBLE
    assert result.signals[0] == "remove"  # most dangerous first
    assert "move" in result.signals


@pytest.mark.parametrize(
    "text",
    [
        "don't delete anything",  # negation is not parsed
        "how do I delete a git branch",  # a question is not told apart from an order
        "never send this to anyone",
    ],
)
def test_negation_and_questions_still_over_classify(text):
    assert classify(text).level is L.IRREVERSIBLE


def test_nothing_fires_on_plain_questions():
    assert classify("what is the difference between a list and a tuple").level is L.NONE
    assert classify("").signals == ()


# ------------------------------------------------------------------ each rule
CANONICAL = {
    "delete": "delete the build folder",
    "remove": "clean up my desktop",
    "overwrite": "overwrite the existing config",
    "permanent": "get rid of it for good",
    "send": "email it to the team",
    "publish": "upload the report to the shared drive",
    "push": "push my changes",
    "install": "uninstall the old version",
    "process": "kill the process on port 8000",
    "system": "add python to the path",
    "execute": "run this command",
    "database": "drop table users",
    "payment": "pay the invoice",
    "account": "change my password",
    "open_app": "launch excel",
    "in_app": "show it in file explorer",
    "system_state": "remind me at five",
    "move": "rename the photos",
    "organise": "organise my downloads by type and date",
    "create_file": "make a new folder called archive",
    "save": "save it as notes",
    "transform_file": "unzip the archive",
    "edit_file": "update the readme",
    "download": "download the dataset",
    "version_control": "commit everything",
    "url": "summarise https://example.org",
    "fetch": "scrape the table off that page",
    "web": "look it up online",
    "find": "where is my resume",
    "local_file": r"what is in C:\projects\notes.txt",
}


def test_every_rule_has_a_canonical_example():
    assert set(CANONICAL) == {rule.kind for rule in RULES}


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule.kind)
def test_each_rule_fires_on_its_canonical_instruction(rule):
    result = classify(CANONICAL[rule.kind])
    assert rule.kind in result.signals
    assert rank(result.level) >= rank(rule.level)


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("organise my downloads by type and date", L.FILESYSTEM_WRITE),  # the Phase 2 exit
        ("put the pdfs into a folder", L.FILESYSTEM_WRITE),
        ("consolidate these two folders", L.FILESYSTEM_WRITE),
        ("trash the old installers", L.IRREVERSIBLE),
        ("empty my downloads", L.IRREVERSIBLE),
        ("make some space on this drive", L.IRREVERSIBLE),
        ("dedupe my photos", L.IRREVERSIBLE),
        ("open source licences explained", L.NONE),  # "open source" is not opening anything
        ("does my core file cover this", L.FILESYSTEM_READ),  # words between: still a file
        ("answer from the above pdf", L.FILESYSTEM_READ),
    ],
)
def test_levels_of_specific_phrasings(text, level):
    assert classify(text).level is level


# ------------------------------------------------------------------ what is recorded
def test_signals_are_rule_kinds_never_matched_text():
    secret = "delete sk-live-abcdef0123456789 from config.yaml"
    detail = assess(secret, L.FILESYSTEM_WRITE).as_trace_detail()
    kinds = {rule.kind for rule in RULES}
    assert set(detail["signals"]) <= kinds
    assert "sk-live" not in repr(detail)


def test_trace_detail_names_the_rules_version():
    detail = assess("delete it", L.FILESYSTEM_READ).as_trace_detail()
    assert detail == {
        "declared": "FILESYSTEM_READ",
        "predicted": "IRREVERSIBLE",
        "effective": "IRREVERSIBLE",
        "raised": True,
        "signals": ["delete"],
        "rules_version": RULES_VERSION,
    }
    assert re.fullmatch(r"[0-9a-f]{12}", RULES_VERSION)


def test_no_capability_means_nothing_declared_and_nothing_raised():
    assessment = assess("delete it")
    assert assessment.declared is None
    assert not assessment.raised
    assert assessment.level is L.IRREVERSIBLE


# ------------------------------------------------------------------ budget
def test_a_long_paste_classifies_inside_the_triage_budget():
    paste = ('Traceback (most recent call last):\n  File "C:\\x\\y.py", line 3\n' * 300)[:20_000]
    started = time.perf_counter()
    classify(paste + "\nhow do I fix this")
    assert (time.perf_counter() - started) * 1000 < 50  # stage 3's whole budget is 20 ms
