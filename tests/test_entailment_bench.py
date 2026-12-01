"""B1's measurement (eval/entailment_bench.py) and the second check in core/knowledge_answer.py.

Synthetic passages and sentences only; no model, no library.
"""

from types import SimpleNamespace

from vesper.core import knowledge_answer as ka
from vesper.eval import entailment_bench as bench


def _passage(text, header="Book > Section"):
    return SimpleNamespace(text=text, header=header, chunk_no=1, page=None)


SHOWN = [
    _passage("Gradient descent moves the parameters against the gradient of the loss."),
    _passage("A learning rate that is too large makes gradient descent diverge."),
]


def test_each_cited_sentence_becomes_a_record_with_its_premise_and_the_rules_verdict():
    output = ("Gradient descent moves parameters against the gradient of the loss [1]. "
              "A large learning rate can make it diverge [2]. "
              "It was invented on the moon in 1850 [1]. Short [1].")  # fmt: skip
    records = bench.sentence_records("dev", "q7", output, SHOWN)
    assert [r["rule"] for r in records] == [True, True, False]  # "Short" has under 3 words
    first = records[0]
    assert first["claim"] == "Gradient descent moves parameters against the gradient of the loss."
    assert first["premise"] == SHOWN[0].text
    assert first["key"] == bench.sentence_key("dev", "q7", first["claim"])
    assert records[1]["premise"] == SHOWN[1].text


def _question(kind, sentences, *, gated=False, abstained=False):
    return {"slice": "fresh", "id": "q", "type": kind, "gated": gated, "abstained": abstained,
            "sentences": sentences}  # fmt: skip


def _sentence(key, rule=True):
    return {"key": key, "claim": key, "premise": "p", "rule": rule}


def test_a_question_is_answered_only_when_a_third_of_its_sentences_are_kept():
    keep_all = lambda s: True  # noqa: E731 - a policy that adds nothing to the rule
    question = _question("definition", [_sentence("a"), _sentence("b", rule=False),
                                         _sentence("c", rule=False)])  # fmt: skip
    assert bench.shown(question, keep_all) == ["a"]  # 1 of 3 kept: just enough
    question["sentences"].append(_sentence("d", rule=False))
    assert bench.shown(question, keep_all) == []  # 1 of 4: the passages stand alone
    assert bench.shown(_question("none", [_sentence("a")], gated=True), keep_all) == []
    assert bench.shown(_question("none", [_sentence("a")], abstained=True), keep_all) == []


def test_precision_and_unanswerables_are_counted_as_the_gate_states_them():
    questions = [
        _question("definition", [_sentence("good1"), _sentence("bad1")]),
        _question("definition", [_sentence("good2")]),
        _question("none", [_sentence("good3")]),
        _question("none", [_sentence("bad2", rule=False)]),
    ]
    labels = {"good1": True, "bad1": False, "good2": True, "good3": True, "bad2": False}
    scores = {"good1": 0.9, "bad1": 0.2, "good2": 0.8, "good3": 0.3, "bad2": 0.95}
    rule = bench.measure(questions, labels, scores, threshold=None)
    assert rule["shown"] == 4 and rule["held"] == 3 and rule["precision"] == 0.75
    assert rule["none_explained"] == 1 and rule["none"] == 2
    nli = bench.measure(questions, labels, scores, threshold=0.5)
    assert nli["shown"] == 2 and nli["precision"] == 1.0
    assert nli["none_explained"] == 0
    assert nli["unlabelled"] == 0


def test_a_shown_sentence_without_a_label_is_counted_and_never_taken_as_held():
    questions = [_question("definition", [_sentence("x")])]
    found = bench.measure(questions, {}, {"x": 0.9}, threshold=None)
    assert found["unlabelled"] == 1 and found["held"] == 0


def test_the_threshold_is_the_lowest_that_reaches_the_target_on_dev():
    questions = [_question("definition", [_sentence(k)]) for k in ("a", "b", "c", "d")]
    labels = {"a": True, "b": True, "c": True, "d": False}
    scores = {"a": 0.9, "b": 0.8, "c": 0.6, "d": 0.4}
    assert bench.choose_threshold(questions, labels, scores, target=0.95) == 0.45
    worse = {"a": 0.9, "b": 0.8, "c": 0.3, "d": 0.6}
    assert bench.choose_threshold(questions, labels, worse, target=0.95) == 0.65


def test_the_second_check_drops_what_the_passage_does_not_entail():
    output = ("Gradient descent moves parameters against the gradient of the loss [1]. "
              "A large learning rate can make gradient descent diverge [2].")  # fmt: skip
    rule_only = ka.verify(output, SHOWN)
    assert len(rule_only.kept) == 2
    seen = []

    def entails(premise, claim):
        seen.append((premise, claim))
        return 0.9 if "diverge" in claim else 0.1

    checked = ka.verify(output, SHOWN, entails=entails, threshold=0.5)
    assert checked.kept == [rule_only.kept[1]]
    assert checked.dropped == 1 and "the passage does not entail it" in checked.reasons
    assert seen[0] == (SHOWN[0].text, "Gradient descent moves parameters against the gradient "
                                      "of the loss.")  # fmt: skip
