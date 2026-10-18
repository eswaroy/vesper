"""Summarising the page open in the browser on this machine's model only (2026-10-18, the owner's
decision 6(b)): browser.summarize, model.summarize_page, the words it is read from
(core/browserwords.page_summary), the estimate the page is cut by, and the grounding rules.

Nothing reaches a hosted model or a real browser: the page comes from a fake desktop (through
``desktop.backend``), the local model is a fake server on 127.0.0.1 answered by the recorder, and
every request is recorded, so a test can say that no hosted provider was ever asked."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from fakes import GEMINI_HOST, GROQ_HOST, Recorder, ok, vault_with_keys
from test_request_path import RealisticEmbedder
from vesper.capabilities.actions import desktop
from vesper.capabilities.actions.desktop import Window
from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.models import pagesummary as ps
from vesper.capabilities.registry import Registry
from vesper.core import browserwords, local_llm
from vesper.core.cascade import TraceBreaker
from vesper.core.composite import CompositeRunner, CompositeStatus
from vesper.core.executor import Executor
from vesper.core.governor import Governor
from vesper.core.model_registry import ladder
from vesper.core.model_runtime import ModelRuntime
from vesper.safety.sensitivity import EgressGate
from vesper.verify.checks.pagesummary import page_summary_holds

LOCAL_HOST = "127.0.0.1"
CHROME = Window(301, "Coastal rail line reopens - Harbour Daily - Google Chrome", "chrome.exe", 31)
PAGE = (
    "Harbour Daily  Home  News  Sport\n"
    "Coastal rail line reopens after storm repairs\n"
    "The coastal rail line between Port Wren and Sallow Bay reopened on Monday, eleven weeks after "
    "a February storm washed away 400 metres of track. Repairs cost 18 million pounds. Trains run "
    "every 30 minutes at first. Local businesses said takings fell by a third while it was shut."
)
ANSWER = (
    "SUMMARY: The coastal rail line between Port Wren and Sallow Bay reopened eleven weeks after a "
    "storm. Repairs cost 18 million pounds.\n"
    "POINTS:\n"
    "- The line reopened on Monday.\n"
    "- A February storm washed away 400 metres of track.\n"
    "- Trains run every 30 minutes at first."
)


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize("words", [
    "summarize the page in my browser", "summarise this article", "tl;dr this tab",
    "sum up the site I'm on", "give me the gist of the page I have open in edge",
    "what's the web page I'm reading about", "what are the key takeaways from this article",
    "recap the article for me in two sentences", "give me a short summary of this webpage please",
])  # fmt: skip
def test_a_summary_of_the_page_open_in_the_browser_is_asked_for(words):
    assert browserwords.page_summary(words)


@pytest.mark.parametrize("words", [
    "summarize page 3 of my report", "summarize the page", "what is this page about",
    "summarize this pdf", "summarize my newsletters", "summarize this blog post for me",
    "read the page in my browser", "what is a web page", "summarize https://example.org/notes",
    "summarize the page at https://example.org/notes",
    "summarise this article:\n\nThe night train is back in Europe.",
    "how do I summarize a web page in python",
])  # fmt: skip
def test_anything_else_is_never_the_page_in_the_browser(words):
    assert browserwords.page_summary(words) is None


def test_the_spec_keeps_addresses_and_files_away_and_is_offered_only_when_asked():
    spec = Registry.load(embedder=RealisticEmbedder()).get("browser.summarize")
    assert spec.intent.needs == ("asked",) or list(spec.intent.needs) == ["asked"]
    rules = [rule.regex for rule in spec.intent.anti_triggers]
    import re

    for words in ("summarize https://example.org/x", "tl;dr this pdf", "summarise my emails"):
        assert any(re.search(rule, words) for rule in rules), words


# ------------------------------------------------------------------ the estimate
def test_a_common_word_is_one_token_and_a_space_before_it_costs_nothing():
    assert ps.tokens_at_most("the") == 1
    assert ps.tokens_at_most("the train") == 2
    assert ps.tokens_at_most("international") == 1 + round((13 - 5) * 0.4 + 0.4)  # 4.2 -> 5


def test_digits_cost_one_each_and_an_odd_run_of_letters_one_a_letter():
    assert ps.tokens_at_most("2026") == 4
    assert ps.tokens_at_most("xkcd") == 4  # no vowel: not a word, a token a letter


def test_an_unmeasured_script_counts_its_bytes_the_most_a_character_can_cost():
    assert ps.tokens_at_most("ሰ") == 3  # Ethiopic: 3 bytes in UTF-8, not measured
    assert ps.tokens_at_most("\U0001f600") == 4  # an emoji: 4 bytes
    assert ps.tokens_at_most("త") == 1  # Telugu: measured, 0.75 a character, rounded up


def test_the_page_is_cut_between_words_within_the_budget_and_kept_whole_when_it_fits():
    text = "word " * 2000
    part = ps.page_part(text, 300)
    assert ps.tokens_at_most(part) <= 300 and part.endswith("word") and len(part) < len(text)
    assert ps.page_part("a short page", 300) == "a short page"
    cjk = "夜" * 2000  # no spaces: cut between characters
    assert ps.tokens_at_most(ps.page_part(cjk, 300)) <= 300


def test_the_head_drops_the_address_query_and_collapses_the_title():
    head = ps.head({"title": "  Rail\n news  ", "address": "https://x.example/a/b?session=9#top"})
    assert head == "Title: Rail news\nAddress: https://x.example/a/b"


def test_the_page_leaves_a_tenth_of_the_context_free_after_the_answer_and_the_frame():
    long_head = ps.head({"title": "T" * 500, "address": "https://x.example/" + "a" * 500})
    budget = ps.page_budget(long_head)
    assert 0 < budget <= (local_llm.LIMITS.ctx - ps.MAX_TOKENS) * (1 - ps.RESERVE)


# ------------------------------------------------------------------ reading the answer
def test_the_summary_and_points_are_read_and_kept_when_grounded():
    found = ps.read_summary(ANSWER, PAGE)
    assert len(found["sentences"]) == 2 and len(found["points"]) == 3 and found["dropped"] == 0


def test_an_answer_without_headings_is_read_as_sentences():
    found = ps.read_summary("The coastal rail line reopened. Repairs cost 18 million pounds.", PAGE)
    assert len(found["sentences"]) == 2 and found["points"] == []


@pytest.mark.parametrize("line", [
    "- The mayor, Tom Briar, opened the line.",  # a name the page does not hold
    "- Repairs cost 25 million pounds.",  # a number it does not hold
    "- Takings fell by 30% while it was shut.",  # "a third" made a share; 30 is on the page
])  # fmt: skip
def test_a_made_up_name_number_or_share_is_dropped_and_counted(line):
    found = ps.read_summary(f"SUMMARY: The coastal rail line reopened.\nPOINTS:\n{line}", PAGE)
    assert found["points"] == [] and found["dropped"] == 1


def test_a_number_the_page_writes_as_a_word_counts():
    assert ps.grounded("It reopened after 11 weeks.", PAGE)  # "eleven weeks" on the page


def test_nothing_grounded_left_is_an_unusable_answer():
    with pytest.raises(ValueError, match="nothing in the answer is in the page"):
        ps.read_summary("SUMMARY: Mayor Tom Briar opened 12 new lines.", PAGE)
    with pytest.raises(ValueError):
        ps.read_summary("   ", PAGE)


def test_at_most_three_sentences_and_five_points_are_kept():
    sentences = " ".join(["The coastal rail line reopened."] * 5)
    points = "\n".join(["- Trains run every 30 minutes."] * 8)
    found = ps.read_summary(f"SUMMARY: {sentences}\nPOINTS:\n{points}", PAGE)
    assert len(found["sentences"]) == ps.MAX_SENTENCES and len(found["points"]) == ps.MAX_POINTS


# ------------------------------------------------------------------ the handler and its check
def test_the_prompt_holds_the_title_the_bare_address_and_the_page():
    messages = ps.summarize_page.messages({"text": PAGE, "title": "Rail",
                                           "address": "https://h.example/n?utm=x"})  # fmt: skip
    assert messages[0]["role"] == "system" and "language the page is written in" in messages[0][
        "content"]  # fmt: skip
    user = messages[1]["content"]
    assert user.startswith("Title: Rail\nAddress: https://h.example/n\n\nPage text:\n")
    assert "utm" not in user and PAGE in user
    with pytest.raises(PreconditionError, match="no text"):
        ps.summarize_page.messages({"text": "   "})


def test_a_page_longer_than_is_read_says_how_much_was_covered():
    long = PAGE + "\n" + "Comments: the trains are full every evening. " * 3000
    params = {"text": long, "title": "Rail", "address": ""}
    result = ps.summarize_page.parse(ANSWER, params)
    assert "(This covers the first" in result["said"] and "% of the page" in result["said"]
    assert result["chars_read"] == len(ps.part_of(params)) < result["chars_total"]
    assert result["chars_total"] == len(long.strip())
    whole = ps.summarize_page.parse(ANSWER, {"text": PAGE, "title": "Rail"})
    assert "This covers" not in whole["said"]
    cut = ps.summarize_page.parse(ANSWER, {"text": PAGE, "title": "Rail", "cut": True})
    assert "(This covers the start of the page" in cut["said"]


def test_the_check_rederives_the_part_read_and_every_line():
    params = {"text": PAGE, "title": "Rail", "address": ""}
    result = ps.summarize_page.parse(ANSWER, params)
    assert page_summary_holds(result, params, None).passed
    made_up = {**result, "points": [*result["points"], "Mayor Tom Briar cut the ribbon."]}
    failed = page_summary_holds(made_up, params, None)
    assert not failed.passed and failed.repairable
    assert not page_summary_holds({**result, "chars_read": 3}, params, None).passed


# ------------------------------------------------------------------ the composite, end to end
class PageDesktop:
    def __init__(self, text=PAGE, address="https://harbourdaily.example/news/rail?ref=home"):
        self.text, self.address = text, address

    def foreground(self):
        return CHROME

    def windows(self):
        return [CHROME]

    def page_text(self, window, limit):
        return self.text[:limit], self.address


class LocalModel:
    """The local model's server on 127.0.0.1, as local_llm.shared() hands it out."""

    def __init__(self):
        self.served = []

    @contextmanager
    def serving(self, model=None):
        self.served.append(model)
        yield SimpleNamespace(base_url=f"http://{LOCAL_HOST}:8399/v1", model_id="qwen",
                              choice=SimpleNamespace(label="Qwen3.5-2B on the GPU"))  # fmt: skip

    @staticmethod
    def status():
        return {}


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def composite(registry, store, tmp_path, recorder):
    vault = vault_with_keys()
    models = ModelRuntime(
        ladder(), vault, EgressGate(vault.redactor()), recorder.client(),
        Governor(store.spend_since), TraceBreaker(store.recent_provider_attempts),
    )  # fmt: skip
    executor = Executor(runs_root=tmp_path / "runs", models=models)
    return CompositeRunner(executor, registry, tasks_root=tmp_path / "tasks")


def test_the_page_is_summarised_by_the_local_model_and_no_hosted_one(
    registry, store, tmp_path, monkeypatch
):
    monkeypatch.setattr(desktop, "backend", PageDesktop())
    local = LocalModel()
    monkeypatch.setattr(local_llm, "shared", lambda: local)
    recorder = Recorder({LOCAL_HOST: ok(ANSWER), GEMINI_HOST: ok("never"),
                         GROQ_HOST: ok("never")})  # fmt: skip
    run = composite(registry, store, tmp_path, recorder).run(
        registry.get("browser.summarize"), {"asked": "summarize the page in my browser"}
    )
    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    assert set(recorder.hosts()) == {LOCAL_HOST} and local.served  # never Gemini or Groq
    assert run.result["said"].startswith("The coastal rail line") and len(run.result["points"]) == 3
    sent = json.loads(recorder.requests[0].content)["messages"][-1]["content"]
    assert "Address: https://harbourdaily.example/news/rail\n" in sent and "ref=home" not in sent
    assert "takings fell by a third" in sent


def test_a_page_holding_a_card_number_is_summarised_with_it_masked_on_this_machine(
    registry, store, tmp_path, monkeypatch
):
    card = PageDesktop(text=PAGE + " Pay with 4111 1111 1111 1111.")
    monkeypatch.setattr(desktop, "backend", card)
    local = LocalModel()
    monkeypatch.setattr(local_llm, "shared", lambda: local)
    recorder = Recorder({LOCAL_HOST: ok(ANSWER)})
    run = composite(registry, store, tmp_path, recorder).run(
        registry.get("browser.summarize"), {"asked": "tl;dr this tab"}
    )
    assert run.status is CompositeStatus.SUCCEEDED, run.reason
    sent = json.loads(recorder.requests[0].content)["messages"][-1]["content"]
    assert "4111" not in sent and set(recorder.hosts()) == {LOCAL_HOST}


def test_without_the_local_model_nothing_is_summarised_and_nothing_goes_elsewhere(
    registry, store, tmp_path, monkeypatch
):
    monkeypatch.setattr(desktop, "backend", PageDesktop())
    recorder = Recorder({LOCAL_HOST: ok(ANSWER), GEMINI_HOST: ok("x"), GROQ_HOST: ok("x")})
    run = composite(registry, store, tmp_path, recorder).run(
        registry.get("browser.summarize"), {"asked": "summarize the page in my browser"}
    )  # conftest refuses the real local model in every test
    assert run.status is not CompositeStatus.SUCCEEDED
    assert recorder.requests == []  # never a hosted rung instead


def test_a_ladder_with_no_local_rung_refuses(registry, store, tmp_path):
    from vesper.core.provider_config import Tier

    recorder = Recorder({GEMINI_HOST: ok(ANSWER), GROQ_HOST: ok(ANSWER)})
    vault = vault_with_keys()
    hosted = [p for p in ladder() if p.tier is not Tier.LOCAL]
    models = ModelRuntime(hosted, vault, EgressGate(vault.redactor()), recorder.client(),
                          Governor(store.spend_since))  # fmt: skip
    execution = Executor(runs_root=tmp_path / "runs", models=models).execute(
        registry.get("model.summarize_page"), {"text": PAGE}
    )
    assert execution.status.value == "refused" and "this machine" in execution.reason
    assert recorder.requests == []
