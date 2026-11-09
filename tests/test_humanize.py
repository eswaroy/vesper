"""P8: the humanizer's locks and rules. No real model, no real file of the owner's."""

import dataclasses
from types import SimpleNamespace

import pytest
import yaml

from vesper.core import humanizewords
from vesper.core.humanize import checks, pipeline, spans, tells, voice
from vesper.eval import humanize as slice_eval


@pytest.mark.parametrize("kind", ["tex", "python", "text"])
def test_every_fixture_keeps_its_protected_spans_and_catches_its_breaks(kind):
    for case in yaml.safe_load(slice_eval.FIXTURES.read_text(encoding="utf-8"))[kind]:
        made = pipeline.humanize(case["source"], "python" if kind == "python" else kind)
        for protected in case.get("protected", ()):
            assert protected in made.text, (case["id"], protected)
        if "code_must_equal" in case:
            assert case["code_must_equal"] in made.text
        for phrase in case.get("meaning", ()):
            assert phrase in made.text, (case["id"], phrase)
        for broken in case["breaks"]:
            bad = made.text.replace(broken["change"], broken["to"], 1)
            assert bad != made.text, (case["id"], broken)
            assert broken["caught_by"] in checks.document_problems(case["source"], bad, kind)


def test_a_mechanical_fix_is_made_by_rule_and_keeps_the_sentence_capitalised():
    made = pipeline.humanize("It is important to note that the model trains quickly.\n", "text")
    assert made.text.startswith("The model trains quickly.")
    assert made.edits[0].by == "rule" and "note-that" in made.edits[0].tells


def test_a_weak_word_alone_is_not_a_tell():
    assert tells.lint("The method is robust to noise in the labels.") == []


def test_two_weak_words_in_one_sentence_are():
    found = tells.lint("A robust method is crucial for noisy labels.")
    assert {hit.tell.id for hit in found} == {"robust", "crucial"}


def test_your_own_words_override_the_list():
    voice = {"uses": ["robust", "crucial"], "em_dash_per_1000": 0}
    assert tells.lint("A robust method is crucial for noisy labels.", voice=voice) == []


def test_em_dashes_are_left_for_someone_who_writes_them():
    text = "It works — mostly — and comprehensive tests agree."
    assert not [
        h for h in tells.lint(text, voice={"em_dash_per_1000": 4}) if h.tell.group == "dash"
    ]


def test_lint_reports_lines_and_changes_nothing():
    source = "A plain line.\n\nDelve into the data and it serves as a guide.\n"
    rows = pipeline.lint_document(source, "text")
    assert {row["line"] for row in rows} == {3}


def test_only_flagged_sentences_go_to_a_model():
    seen = []

    def rewrite(messages):
        seen.append(messages[1]["content"])
        return "1: This shows the importance of regularisation."

    source = "The data came from two sites. This underscores the importance of regularisation.\n"
    made = pipeline.humanize(source, "text", rewrite=rewrite)
    assert "two sites" not in seen[0] and "underscores" in seen[0]
    assert "underscores" not in made.text and made.edits[-1].by == "model"


def test_a_model_that_drops_a_placeholder_is_refused():
    source = "The value of 14% underscores the importance of pricing.\n"
    made = pipeline.humanize(source, "text", rewrite=lambda m: "1: Pricing matters a lot.")
    assert made.text == source and made.rejected == 1


def test_a_model_that_adds_a_fact_is_refused():
    source = "This underscores the importance of pricing for retail shops.\n"
    reply = "1: Pricing matters to retail shops, and a government report from Oslo found the same."
    made = pipeline.humanize(source, "text", rewrite=lambda m: reply)
    assert made.text == source


def test_with_no_local_model_the_rules_still_run_and_it_says_so():
    made = pipeline.humanize("Delve into it. This underscores the importance of pay.\n", "text",
                             rewrite=lambda m: None)  # fmt: skip
    assert "look at" in made.text.lower() and "not available" in made.notes[0]


def test_python_code_is_never_edited():
    source = 'def f(x):\n    """Delve into x."""\n    # It serves as a guide.\n    return x\n'
    made = pipeline.humanize(source, "python")
    assert "return x" in made.text and "Look at x" in made.text and "is a guide" in made.text
    assert checks.document_problems(source, made.text, "python") == []


def test_a_document_that_fails_the_last_check_is_left_alone(monkeypatch):
    monkeypatch.setattr(checks, "document_problems", lambda *a: ["number"])
    source = "Delve into the data.\n"
    made = pipeline.humanize(source, "text")
    assert made.text == source and made.edits == [] and "final check" in made.notes[0]


def test_a_placeholder_inside_a_span_comes_back_whole():
    masked = spans.protect("See $x = 1$ and \\cite{a}.", "tex")
    assert spans.restore(masked.text, masked.spans) == "See $x = 1$ and \\cite{a}."


@pytest.mark.parametrize("words, wanted", [
    ("check essay.md for AI tells", "humanize.lint"),
    ("scan report.txt for signs of AI", "humanize.lint"),
    ("look through this draft for AI writing", "humanize.lint"),
    ("humanize essay.md", "humanize.apply"),
    ("humanize this", "humanize.apply"),
    ("make report.txt sound like me", "humanize.apply"),
])  # fmt: skip
def test_the_words_that_ask(words, wanted):
    assert humanizewords.capability(words) == wanted


@pytest.mark.parametrize("words", [
    "humanize the robot in my game",
    "check essay.md for spelling mistakes",
    "make the report sound more formal",
    "what is humanism",
])  # fmt: skip
def test_words_that_do_not_ask_are_left_alone(words):
    assert humanizewords.capability(words) is None


TEXT = "It is important to note that the rate rose by 4%. Delve into the numbers.\n"


class Journal:
    """Records what the action writes, without touching a real journal."""

    def __init__(self):
        self.written = {}

    def overwrite(self, trace_id, path, write):
        import io

        out = io.BytesIO()
        write(out)
        self.written[path] = out.getvalue()
        path.write_bytes(out.getvalue())
        return SimpleNamespace(id=1, after_sha256="x")

    def create_file(self, trace_id, path, write=None, **kw):
        path.write_bytes(b"{}")
        return SimpleNamespace(id=2, after_sha256="x")


def test_the_plan_shows_the_exact_edit_and_no_model_means_rules_only(tmp_path):
    from vesper.capabilities.actions import humanize as action

    file = tmp_path / "a.md"
    file.write_text(TEXT, encoding="utf-8")
    plan = action.apply_humanize.plan(document=str(file))
    assert [c.operation for c in plan.changes] == ["edit", "create"]
    assert b"4%" in plan.changes[0].content and b"important to note" not in plan.changes[0].content
    assert plan.changes[1].target.name == "a.md.humanize-audit.json"
    assert file.read_text(encoding="utf-8") == TEXT  # the plan changes nothing


def test_only_the_rung_on_this_machine_is_offered_the_document(tmp_path):
    from vesper.capabilities.actions import humanize as action
    from vesper.core.enums import Tier

    seen = []

    @dataclasses.dataclass
    class Models:
        ladder: list

        def complete(self, messages, check, max_tokens=None):
            seen.append(list(self.ladder))
            return SimpleNamespace(result=None)

    local, hosted = SimpleNamespace(tier=Tier.LOCAL), SimpleNamespace(tier=Tier.HOSTED)
    file = tmp_path / "a.md"
    file.write_text("This underscores the importance of pay.\n", encoding="utf-8")
    action.apply_humanize.plan(document=str(file), models=Models([hosted, local]))
    assert seen == [[local]]
    seen.clear()
    action.apply_humanize.plan(document=str(file), models=Models([hosted]))
    assert seen == []


@pytest.mark.parametrize("name, content", [("a.docx", b"x"), ("b.pdf", b"x")])
def test_a_format_it_cannot_lock_is_refused(tmp_path, name, content):
    from vesper.capabilities.actions import humanize as action
    from vesper.capabilities.actions.filesystem import PlanError

    file = tmp_path / name
    file.write_bytes(content)
    with pytest.raises(PlanError):
        action.apply_humanize.plan(document=str(file))


def test_a_voice_keeps_numbers_and_common_words_only():
    found = voice.profile(["Rahul's plan isn't bad. Rahul's plan works. Rahul's plan works well."])
    assert found["sentence_words"] == 4 and found["contractions"] is True
    assert not any(" " in word for word in found["uses"])
    voice.save(found)
    assert voice.load()["sentence_words"] == 4
    assert "Rahul's plan works" not in voice.path().read_text(encoding="utf-8")


def test_lint_says_it_is_no_detector(tmp_path):
    from vesper.capabilities.tools import humanize as tool

    file = tmp_path / "a.tex"
    file.write_text("Delve into the data.\n", encoding="utf-8")
    said = tool.lint(str(file))["said"]
    assert "no claim about detectors" in said and "journal or a conference" in said
