"""Golden entries that are a spec's own words (the Phase 6 audit, golden set v27).

An entry that is word for word some spec's intent example or anti-example scores by memory, not
by generalisation. 66 of the 224 entries at version 27 were; they stay (removing them would
break every comparison with earlier versions), `vesper eval` reports the rest apart, and this
list can only shrink: a new entry, or a new example, that copies the other is caught here.
"""

from pathlib import Path

from vesper.capabilities.registry import Registry
from vesper.eval import load_golden
from vesper.eval.golden import GoldenEntry, GoldenSet
from vesper.eval.runner import copied_from_specs

REPO = Path(__file__).resolve().parents[1]

_COPIED_TEXT = """
    bundle-01 bundle-02 bundle-04 cal-01 cal-02 cix-01 cix-02 conv-01 diff-01 diff-03 dlg-01
    dlg-02 dlp-01 dlp-02 dlp-03 dlp-04 hfg-01 mdocx-01 mdocx-02 mkf-01 neg-09 neg-14 neg-16
    neg-17 neg-18 neg-22 neg-25 neg-26 neg-42 neg-53 neg-54 neg-55 neg-58 neg-59 neg-60 neg-62
    neg-73 neg-74 neg-76 opn-01 opn-02 opn-04 opn-05 pdft-01 pdft-05 pow-01 pow-02 pow-03 pp-01
    pp-02 pp-03 pp-04 uia-01 uia-03 uia-04 uia-05 uia-06 wrd-01 wrd-02 wrd-03 wtx-01 wtx-02
    xls-01 xls-03 xls-05 xls-06
"""
COPIED_AT_VERSION_27 = frozenset(_COPIED_TEXT.split())


def test_no_new_entry_copies_a_spec_and_no_new_example_copies_an_entry():
    copied = copied_from_specs(load_golden(), Registry.load(project_home=REPO))
    assert copied <= COPIED_AT_VERSION_27, sorted(copied - COPIED_AT_VERSION_27)


def test_a_copy_is_found_through_case_and_spacing():
    class Spec:
        class intent:  # noqa: N801 - a stand-in with the attribute names the real spec has
            examples = ("Convert report.pdf to Word",)
            anti_examples = ("what is a pdf",)

    class Specs:
        specs = (Spec,)

    golden = GoldenSet(
        entries=(
            GoldenEntry(id="a", request="convert  REPORT.pdf to word", verdict="no_capability"),
            GoldenEntry(id="b", request="What is a PDF", verdict="no_capability"),
            GoldenEntry(id="c", request="turn report.pdf into word", verdict="no_capability"),
        ),
        source=Path("g.yaml"),
    )
    assert copied_from_specs(golden, Specs()) == {"a", "b"}
    assert copied_from_specs(golden, None) == frozenset()
