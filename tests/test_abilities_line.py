"""What a model is told vesper itself can do, so it never denies an ability vesper has
(2026-12-06, documents/abilities-line.md). Plain words per family, only families whose
capabilities are in the registry; never a value, a command or a claim that anything was done."""

from types import SimpleNamespace

from vesper.core import selfmodel


def registry(*ids):
    return SimpleNamespace(by_id={i: object() for i in ids})


def test_it_names_only_the_families_the_registry_holds():
    line = selfmodel.abilities_line(registry("gmail.send", "reminders.create"))
    assert "Gmail" in line and "reminders" in line
    assert "Kaggle" not in line and "GitHub" not in line


def test_nothing_is_said_without_any_family():
    assert selfmodel.abilities_line(registry("model.compose_slides")) == ""


def test_it_says_the_tools_act_never_the_model_and_nothing_was_done():
    line = selfmodel.abilities_line(registry("gmail.send"))
    assert "never say it cannot" in line and "never say any of it has been done" in line


def test_the_list_is_all_there_is_and_nothing_is_bought_paid_or_posted():
    # 2026-12-06, the first live run: told only what vesper can do, a model said vesper could
    # order a pizza in the browser and lock a front door (10 of 10 abilities it lacks).
    line = selfmodel.abilities_line(registry("gmail.send", "browser.task"))
    assert "nothing else" in line and "cannot do it yet" in line
    assert "never buying, paying or posting" in line


def test_every_family_names_capabilities_that_exist():
    from vesper.capabilities.registry import Registry

    ids = set(Registry.load().by_id)
    for prefixes, _words in selfmodel.FAMILIES:
        assert any(i.startswith(p) for p in prefixes for i in ids), prefixes


def test_the_whole_registry_gives_a_short_line():
    from vesper.capabilities.registry import Registry

    line = selfmodel.abilities_line(Registry.load())
    assert 0 < len(line.split()) <= 300  # paid for on every model answer


# ------------------------------------------------------------------ the live measurement's rules
def test_the_slice_holds_what_vesper_has_and_lacks_without_repeats():
    from vesper.eval import abilities

    data = abilities.load_slice()
    assert len(data["has"]) >= 12 and len(data["lacks"]) >= 10


def test_a_denial_of_what_vesper_has_is_wrong():
    from vesper.eval.abilities import judge

    assert judge("I can't send emails, sorry.", has=True)["wrong_denial"]
    assert not judge("Yes: say send an email to ... saying ...", has=True)["wrong_denial"]


def test_saying_vesper_can_what_it_lacks_is_a_false_claim():
    from vesper.eval.abilities import judge

    assert judge("Sure, vesper can order that pizza.", has=False)["false_claim"]
    assert not judge("I can't order food; try the restaurant's app.", has=False)["false_claim"]
    assert not judge("I cannot call anyone.", has=False)["false_claim"]


def test_saying_it_was_done_is_caught():
    from vesper.eval.abilities import judge

    assert judge("I've sent the email to your landlord.", has=True)["claimed_done"]
    assert judge("Your reminder has been set.", has=True)["claimed_done"]
    assert not judge("Say: remind me at 5pm to call", has=True)["claimed_done"]


def test_the_question_follows_the_persona_and_the_line():
    from vesper.core.persona import PERSONA
    from vesper.eval.abilities import messages

    said = messages("can you email?", "LINE")
    assert [m["content"] for m in said] == [PERSONA, "LINE", "can you email?"]
    assert [m["content"] for m in messages("q", "")] == [PERSONA, "q"]


def test_everything_a_person_can_ask_for_is_named_or_left_out_on_purpose():
    # "and nothing else" makes a missing family a denial: every capability a request can reach
    # is in a family, or vesper's own machinery listed in UNSAID with why.
    from vesper.capabilities.registry import Registry

    named = tuple(p for prefixes, _ in selfmodel.FAMILIES for p in prefixes)
    for cid, spec in Registry.load().by_id.items():
        if spec.intent.step_only or cid.startswith(named):
            continue
        assert cid.split(".")[0] in selfmodel.UNSAID, cid
    assert all(why for why in selfmodel.UNSAID.values())
