"""W16: practice made by rules and checked exactly (core/practice.py). No model, no network.

Each test names what it guards: a generated question whose stated answer is wrong, a checker
that credits a wrong answer, feedback that says something false, a level or track mismatch."""

from fractions import Fraction

import pytest

from vesper.core import practice


# ------------------------------------------------------------------ tracks and levels
@pytest.mark.parametrize(
    ("topic", "track"),
    [
        ("linear algebra", "math"),
        ("probability for machine learning", "math"),
        ("calculus", "math"),
        ("python", "code"),
        ("data structures and algorithms", "code"),
        ("dsa", "code"),
        ("telugu", "language"),
        ("transformers", "concepts"),
        ("llm fine-tuning", "concepts"),
        ("machine learning", "concepts"),
    ],
)
def test_the_track_is_read_from_the_topic_by_rule(topic, track):
    assert practice.track_of(topic) == track


def test_every_track_has_a_ladder_of_skills_at_every_level():
    for track in practice.TRACKS:
        for level in practice.LEVELS:
            assert practice.skills(track, level), (track, level)


# ------------------------------------------------------------------ math: exact by construction
@pytest.mark.parametrize("level", practice.LEVELS)
def test_every_math_skill_makes_a_question_whose_answer_is_right(level):
    """Each generated item is checked against its own stated answer, and against an answer
    recomputed by an independent path (``practice.recompute``): a generator that states a
    wrong answer fails here, not in front of the owner."""
    for skill in practice.skills("math", level):
        for seed in range(25):
            item = practice.make_item("math", level, skill, seed=seed)
            assert item.track == "math" and item.level == level and item.skill == skill
            assert item.prompt and item.solution
            assert practice.recompute(item) == item.answer["value"], (skill, seed)
            verdict = practice.check(item, practice.shown_answer(item))
            assert verdict.verdict == "correct", (skill, seed, verdict.feedback)


def test_the_same_seed_makes_the_same_question_and_another_seed_another():
    one = practice.make_item("math", "beginner", "dot product", seed=3)
    again = practice.make_item("math", "beginner", "dot product", seed=3)
    other = practice.make_item("math", "beginner", "dot product", seed=4)
    assert one.prompt == again.prompt and one.prompt != other.prompt


@pytest.mark.parametrize("written", ["3/4", "0.75", " 0.750 ", "6/8", "(1+2)/4"])
def test_an_exact_number_is_credited_however_it_is_written(written):
    item = practice.number_item(Fraction(3, 4))
    assert practice.check(item, written).verdict == "correct"


@pytest.mark.parametrize("written", ["0.7", "3/5", "-3/4", "75"])
def test_a_near_or_wrong_number_is_never_credited(written):
    item = practice.number_item(Fraction(3, 4))
    verdict = practice.check(item, written)
    assert verdict.verdict == "incorrect"
    assert "3/4" in verdict.feedback  # the right answer is said


def test_an_unreadable_answer_is_unchecked_never_wrong():
    item = practice.number_item(Fraction(3, 4))
    verdict = practice.check(item, "three quarters, I think")
    assert verdict.verdict == "unchecked" and "number" in verdict.feedback


def test_a_known_mistake_is_named_in_the_feedback():
    """The power rule's usual slip (the exponent not brought down) is recognised and said."""
    for seed in range(40):
        item = practice.make_item("math", "beginner", "power rule", seed=seed)
        mistakes = item.answer.get("mistakes") or []
        if mistakes:
            break
    wrong = mistakes[0]
    verdict = practice.check(item, wrong["value"])
    assert verdict.verdict == "incorrect"
    assert wrong["why"] in verdict.feedback


def test_a_vector_is_compared_entry_by_entry_and_order_matters():
    item = practice.make_item("math", "beginner", "vector addition", seed=1)
    entries = item.answer["value"]
    assert practice.check(item, "[" + ", ".join(entries) + "]").verdict == "correct"
    assert practice.check(item, ", ".join(entries)).verdict == "correct"
    if entries[0] != entries[-1]:
        reversed_entries = ", ".join(reversed(entries))
        assert practice.check(item, reversed_entries).verdict == "incorrect"


def test_eigenvalues_are_a_set_so_order_does_not_matter():
    item = practice.make_item("math", "advanced", "eigenvalues", seed=2)
    values = item.answer["value"]
    assert practice.check(item, ", ".join(reversed(values))).verdict == "correct"


def test_a_rounded_answer_is_credited_only_within_its_stated_places():
    item = practice.make_item("math", "advanced", "softmax", seed=0)
    assert item.answer["places"] == 3 and "3 decimal places" in item.prompt
    exact = Fraction(item.answer["value"])
    near = f"{float(exact):.3f}"
    far = f"{float(exact) + 0.01:.3f}"
    assert practice.check(item, near).verdict == "correct"
    assert practice.check(item, far).verdict == "incorrect"


# ------------------------------------------------------------------ code: the bank and its checks
def test_every_code_exercise_in_the_bank_is_solved_by_its_own_reference_solution():
    """The bank's reference solutions pass the bank's own tests (run here, in-process: they are
    reviewed code in the repository, never the owner's answer)."""
    for exercise in practice.code_bank():
        namespace: dict = {}
        exec(compile(exercise["solution"], exercise["key"], "exec"), namespace)  # noqa: S102 - the bank's own reviewed solutions
        function = namespace[exercise["function"]]
        for case in exercise["tests"]:
            got = function(*practice.copied(case["args"]))
            assert practice.same(got, case["expected"], exercise.get("unordered", False)), (
                exercise["key"],
                case,
            )


def test_the_code_bank_covers_every_level_and_its_skills():
    bank = practice.code_bank()
    for level in practice.LEVELS:
        assert {e["skill"] for e in bank if e["level"] == level} >= set(
            practice.skills("code", level)
        )


def test_code_that_does_not_parse_is_said_without_running_it():
    item = practice.make_item("code", "beginner", "lists", seed=0)
    verdict = practice.check(item, "def broken(:\n    return 1", run=_never_run)
    assert verdict.verdict == "incorrect" and "line 1" in verdict.feedback


def test_code_without_the_asked_function_is_said_without_running_it():
    item = practice.make_item("code", "beginner", "lists", seed=0)
    verdict = practice.check(item, "def something_else(x):\n    return x", run=_never_run)
    assert verdict.verdict == "incorrect"
    assert item.answer["function"] in verdict.feedback


def test_the_first_failing_test_is_reported_with_its_input_expected_and_got():
    item = practice.make_item("code", "beginner", "lists", seed=0)
    exercise = practice.exercise(item.answer["key"])
    first = exercise["tests"][0]

    def run(request):
        return {
            "cases": [{"ok": False, "got": "wrong", "error": ""}]
            + [{"ok": True, "got": c["expected"], "error": ""} for c in exercise["tests"][1:]]
        }

    verdict = practice.check(item, exercise["solution"], run=run)
    assert verdict.verdict == "incorrect"
    assert repr(first["expected"]) in verdict.feedback and "'wrong'" in verdict.feedback
    assert str(first["args"][0])[:20] in verdict.feedback


def test_all_tests_passing_is_correct_and_says_how_many():
    item = practice.make_item("code", "beginner", "lists", seed=0)
    exercise = practice.exercise(item.answer["key"])

    def run(request):
        return {
            "cases": [{"ok": True, "got": c["expected"], "error": ""} for c in exercise["tests"]]
        }

    verdict = practice.check(item, exercise["solution"], run=run)
    assert verdict.verdict == "correct"
    assert f"{len(exercise['tests'])} of {len(exercise['tests'])}" in verdict.feedback


def test_no_sandbox_means_unchecked_and_what_to_do_never_a_verdict():
    item = practice.make_item("code", "beginner", "lists", seed=0)
    exercise = practice.exercise(item.answer["key"])

    def run(request):
        raise practice.CannotRun("Docker Desktop is not running")

    verdict = practice.check(item, exercise["solution"], run=run)
    assert verdict.verdict == "unchecked" and "Docker Desktop" in verdict.feedback


def _never_run(request):
    raise AssertionError("code that cannot be checked by reading must not be run")


# ------------------------------------------------------------------ language
def test_a_telugu_word_is_credited_in_its_script_or_a_listed_romanisation():
    item = _word_item(direction="to_language")
    assert practice.check(item, item.answer["accept"][0]).verdict == "correct"
    for roman in item.answer.get("roman") or []:
        assert practice.check(item, roman.upper()).verdict == "correct"


def test_a_different_telugu_word_is_wrong_and_the_right_one_is_shown():
    item = _word_item(direction="to_language")
    verdict = practice.check(item, "కాదు" if "కాదు" not in item.answer["accept"] else "అవును")
    assert verdict.verdict == "incorrect" and item.answer["accept"][0] in verdict.feedback


def test_the_meaning_of_a_word_is_credited_with_a_listed_gloss():
    item = _word_item(direction="to_english")
    assert practice.check(item, "the " + item.answer["accept"][0]).verdict == "correct"


def _word_item(direction):
    for seed in range(60):
        item = practice.make_item("language", "beginner", "everyday words", seed=seed)
        if item.answer["direction"] == direction:
            return item
    raise AssertionError(f"no {direction} item in 60 seeds")


# ------------------------------------------------------------------ concepts: the rubric
def test_every_concept_in_the_bank_cites_a_public_source_and_has_points():
    for entry in practice.concept_bank():
        assert entry["source"] and entry["points"] and 1 <= entry["need"] <= len(entry["points"])


def test_the_model_answer_meets_its_own_rubric():
    for entry in practice.concept_bank():
        item = practice.concept_item(entry)
        assert practice.check(item, entry["model_answer"]).verdict == "correct", entry["key"]


def test_restating_the_question_earns_nothing():
    for entry in practice.concept_bank():
        item = practice.concept_item(entry)
        assert practice.check(item, item.prompt).verdict == "incorrect", entry["key"]


def test_an_answer_that_negates_a_point_does_not_cover_it():
    item = practice.rubric_item(["dropout randomly removes units during training"])
    assert (
        practice.check(item, "dropout randomly removes units during training").verdict == "correct"
    )
    assert (
        practice.check(item, "dropout does not remove units during training").verdict != "correct"
    )


def test_a_question_from_the_owners_material_cites_it_and_its_definition_is_the_rubric():
    excerpt = {
        "id": 7,
        "title": "notes.md > Attention",
        "text": "Self-attention is a mechanism that relates every position of a "
        "sequence to every other position to compute a representation.",
    }
    item = practice.material_item(excerpt, "concepts", "beginner")
    assert item is not None and item.origin == "material"
    assert item.citations == [{"excerpt": 7, "title": "notes.md > Attention"}]
    assert "self-attention" in item.prompt.lower()
    good = (
        "it relates every position in a sequence to every other position to compute a "
        "representation"
    )
    assert practice.check(item, good).verdict == "correct"


def test_an_excerpt_with_no_definition_makes_no_question():
    excerpt = {"id": 1, "title": "x", "text": "We ran the experiments on four GPUs last week."}
    assert practice.material_item(excerpt, "concepts", "beginner") is None


def test_a_number_with_thousands_commas_is_one_number():
    item = practice.number_item(Fraction(1200))
    assert practice.check(item, "1,200").verdict == "correct"


def test_a_sentence_making_one_point_never_counts_for_a_second_that_shares_its_words():
    """Found by the rubric slice (v1, the one false credit): two points sharing most words. A
    point counts only when the answer says one of its own words, ones no other point has."""
    item = practice.rubric_item(
        [
            "it keeps a moving average of past gradients like momentum",
            "it keeps a moving average of squared gradients to scale each step",
        ],
        need=2,
        prompt="How does the Adam optimizer choose each parameter's step?",
    )
    one = "It uses a moving average of the gradients, a bit like momentum."
    both = one + " It also averages the squared gradients to scale each step."
    assert practice.check(item, one).verdict == "partial"
    assert practice.check(item, both).verdict == "correct"


def test_half_of_a_two_part_point_does_not_make_it():
    """Found by the rubric slice v2 (its one false credit): "low when right and high when
    wrong" is two claims; saying one is not the point."""
    item = practice.rubric_item(
        [
            "the loss is low when the model is confident and right and high when it is confident "
            "and wrong"
        ],
        need=1,
        prompt="What does the loss say?",
    )
    assert (
        practice.check(item, "It is low when the model is confident and right.").verdict
        != "correct"
    )
    assert (
        practice.check(
            item, "Low when the model is confident and right, high when it is confident and wrong."
        ).verdict
        == "correct"
    )


def test_a_negation_in_another_clause_still_unsays_the_point():
    """Found by the rubric slice v2: "... and never splits them" says the opposite of "rare
    words are split into subword pieces", though its clause holds one of the point's words."""
    entry = next(e for e in practice.concept_bank() if e["key"] == "bpe")
    said = "It replaces rare words with an unknown token and never splits them."
    assert practice.check(practice.concept_item(entry), said).verdict == "incorrect"
