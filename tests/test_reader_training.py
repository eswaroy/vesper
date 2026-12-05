"""The local reader's training set (top-tier C3): what may be learnt, and from what.

The owner's answers (2026-12-04): the golden set's entries and requests written by rule from the
specs' own examples, never the owner's own requests; Groq's gpt-oss-120b the only teacher; the
fresh slice never trained on. Scratch data and fakes only: no model, no network.
"""

import ast
import json
from types import SimpleNamespace

import pytest

from test_request_path import RealisticEmbedder
from vesper.capabilities.registry import Registry
from vesper.core import interpreter
from vesper.core.enums import ResolutionPath
from vesper.core.resolver import Resolution, Verdict
from vesper.eval.golden import GoldenEntry, GoldenSet
from vesper.training import kaggle_reader, reader


@pytest.fixture(scope="module")
def registry():
    return Registry.load(embedder=RealisticEmbedder())


def nothing():
    return Resolution(Verdict.NO_CAPABILITY, ResolutionPath.NONE, "nothing scored enough")


# ------------------------------------------------------------------ the prompt is the interpreter's


def test_the_prompt_is_exactly_what_the_interpreter_sends(registry):
    sent = []

    class Runtime:
        def complete(self, messages, check, **kwargs):
            sent.append(messages)
            raise RuntimeError("stop here")

    specs = [registry.get("arxiv.search"), registry.get("web.search")]
    interpreter.interpret("papers on diffusion please", nothing(), registry, Runtime(),
                          app="Excel", specs=specs)  # fmt: skip
    assert sent == [interpreter.messages_for("papers on diffusion please", specs, app="Excel")]


def test_the_short_list_is_the_best_offered_capabilities_in_order(registry):
    vector = RealisticEmbedder().embed(["find research papers about protein folding"])[0]
    short = interpreter.shortlist(registry, nothing(), vector, k=5)
    assert len(short) == 5 and short[0].id == "arxiv.search"
    offered = {spec.id for spec in interpreter.offered(registry, nothing())}
    assert {spec.id for spec in short} <= offered
    held = Resolution(Verdict.NO_CAPABILITY, ResolutionPath.NONE, "x",
                      held_back_by_needs=("arxiv.search",))  # fmt: skip
    assert "arxiv.search" not in {s.id for s in interpreter.shortlist(registry, held, vector, k=5)}


# ------------------------------------------------------------------ requests written by rule


def test_variants_are_written_by_rule_and_stay_the_same_request():
    found = reader.variants("Open the Downloads folder.")
    assert found and all("open the downloads folder" in v.lower() for v in found)
    assert found == reader.variants("Open the Downloads folder.")  # the same every time
    asked = reader.variants("what is my battery at?")
    assert asked and not any(v.lower().startswith(("can you what", "please what")) for v in asked)


def test_the_split_is_fixed_by_the_words_alone():
    texts = [f"request number {n}" for n in range(2000)]
    dev = [t for t in texts if reader.is_dev(t)]
    assert dev == [t for t in texts if reader.is_dev(t)]
    assert 0.06 < len(dev) / len(texts) < 0.14
    assert reader.is_dev("Open Excel") == reader.is_dev("  open   excel ")


# ------------------------------------------------------------------ building the set


def golden(*entries):
    return GoldenSet(tuple(entries), source=None)  # type: ignore[arg-type]


def entry(identifier, request, verdict, capability=None, route=None, context=None):
    return GoldenEntry(identifier, request, verdict, capability=capability, route=route,
                       context=context)  # fmt: skip


class Short:
    """The short list as the builder sees it: fixed ids per request, else a default."""

    def __init__(self, default, **by_text):
        self.default, self.by_text = tuple(default), by_text

    def __call__(self, text):
        return tuple(self.by_text.get(text, self.default))


def build(registry, items, *, specs=(), teacher=None, fresh=()):
    return reader.build(registry, golden(*items), short=Short(["arxiv.search", "web.search",
                        "app.open"]), teacher=teacher or {}, fresh=fresh, specs=specs)  # fmt: skip


def test_golden_entries_are_labelled_by_their_own_decision(registry):
    built = build(registry, [
        entry("a", "find papers about protein folding", "dispatch", "arxiv.search"),
        entry("b", "explain what a monad is", "no_capability", route="model"),
    ])  # fmt: skip
    targets = {e.request: e.target for e in built.examples}
    assert targets["find papers about protein folding"] == {
        "kind": "capability",
        "capability": "arxiv.search",
    }
    assert targets["explain what a monad is"] == {"kind": "answer"}
    assert all(e.source == "golden" for e in built.examples)


def test_a_capability_not_on_the_short_list_cannot_be_learnt_and_is_dropped(registry):
    built = build(registry, [entry("a", "convert x.docx to pdf", "dispatch", "doc.convert")])
    assert built.examples == [] and built.dropped["not on the short list"] == 1


def test_a_wish_needs_a_reply_the_teacher_agreed_with(registry):
    said = "wish for the post"
    agreeing = {reader.key(said): {"kind": "wish", "reply": "vesper cannot post to mastodon yet"}}
    built = build(registry, [entry("w", said, "no_capability", route="wish")], teacher=agreeing)
    assert built.examples[0].target == {
        "kind": "wish",
        "reply": "vesper cannot post to mastodon yet",
    }
    unread = build(registry, [entry("w", said, "no_capability", route="wish")])
    assert unread.examples == [] and unread.dropped["no teacher reading yet"] == 1
    other = {reader.key(said): {"kind": "capability", "capability": "web.search"}}
    disagreed = build(registry, [entry("w", said, "no_capability", route="wish")], teacher=other)
    assert disagreed.examples == [] and disagreed.dropped["teacher disagreed"] == 1


def test_a_greeting_routed_to_a_model_keeps_the_teachers_chat_reply(registry):
    said = "hello there friend"
    chat = {reader.key(said): {"kind": "chat", "reply": "Hello. What can I do?"}}
    built = build(registry, [entry("g", said, "no_capability", route="model")], teacher=chat)
    assert built.examples[0].target == {"kind": "chat", "reply": "Hello. What can I do?"}


def test_follow_ups_and_clarify_entries_are_not_readings(registry):
    built = build(registry, [
        entry("f", "make it shorter", "no_capability", route="model",
              context={"answer_in_focus": 1}),
        entry("c", "open it", "clarify", route="clarify"),
    ])  # fmt: skip
    assert built.examples == [] and built.dropped["not a reading"] == 2


def test_the_fresh_slice_is_never_training_data(registry):
    built = build(registry, [entry("a", "Find papers about Protein Folding", "dispatch",
                                   "arxiv.search")],
                  fresh=["find papers about protein folding"])  # fmt: skip
    assert built.examples == [] and built.dropped["in the fresh slice"] == 1


def test_words_above_normal_never_leave_for_kaggle(registry):
    built = build(registry, [entry("a", "pay with my card 4111 1111 1111 1111 tonight",
                                   "no_capability", route="wish")])  # fmt: skip
    assert built.examples == [] and built.dropped["above NORMAL"] == 1


def test_specs_examples_and_their_variants_are_labelled_by_construction(registry):
    spec = SimpleNamespace(id="arxiv.search", intent=SimpleNamespace(
        examples=("find papers about graph neural networks",), anti_examples=(),
        step_only=False))  # fmt: skip
    built = build(registry, [], specs=[spec])
    found = [e for e in built.examples if e.source == "spec"]
    assert len(found) >= 2  # the example and at least one variant
    assert all(e.target == {"kind": "capability", "capability": "arxiv.search"} for e in found)


def test_an_anti_example_is_kept_only_as_the_teacher_read_it_and_never_as_its_own_spec(registry):
    said = "what is arxiv"
    spec = SimpleNamespace(id="arxiv.search", intent=SimpleNamespace(
        examples=(), anti_examples=(said,), step_only=False))  # fmt: skip
    kept = build(registry, [], specs=[spec], teacher={reader.key(said): {"kind": "answer"}})
    assert [e.target for e in kept.examples] == [{"kind": "answer"}]
    own = {reader.key(said): {"kind": "capability", "capability": "arxiv.search"}}
    refused = build(registry, [], specs=[spec], teacher=own)
    assert refused.examples == [] and refused.dropped["teacher chose the excluded spec"] == 1


def test_the_same_words_are_learnt_once_golden_first(registry):
    spec = SimpleNamespace(
        id="web.search",
        intent=SimpleNamespace(
            examples=("find papers about protein folding",), anti_examples=(), step_only=False
        ),
    )
    built = build(registry, [entry("a", "find papers about protein folding", "dispatch",
                                   "arxiv.search")], specs=[spec])  # fmt: skip
    same = [e for e in built.examples if e.key == reader.key("find papers about protein folding")]
    assert len(same) == 1 and same[0].source == "golden"


def test_what_needs_the_teacher_is_listed_golden_first(registry):
    spec = SimpleNamespace(id="arxiv.search", intent=SimpleNamespace(
        examples=(), anti_examples=("what is arxiv",), step_only=False))  # fmt: skip
    wanted = reader.needs_teacher(golden(entry("w", "order a pizza", "no_capability",
                                               route="wish")), specs=[spec])  # fmt: skip
    assert wanted == ["order a pizza", "what is arxiv"]


# ------------------------------------------------------------------ what goes to Kaggle


def test_the_payload_rebuilds_the_exact_prompt_on_kaggle(registry):
    built = build(registry, [entry("a", "find papers about protein folding", "dispatch",
                                   "arxiv.search")])  # fmt: skip
    payload = reader.payload(built, registry)
    json.dumps(payload)  # plain JSON: the egress gate reads every word of it
    (example,) = built.examples
    specs = [registry.get(i) for i in example.offered]
    rebuilt = kaggle_reader.messages(payload, payload["train"][0])
    assert rebuilt == interpreter.messages_for(example.request, specs)
    assert kaggle_reader.target_text(payload["train"][0]) == json.dumps(example.target)


def test_the_script_is_the_template_with_the_payload_and_nothing_else(registry):
    built = build(registry, [entry("a", "find papers about protein folding", "dispatch",
                                   "arxiv.search")])  # fmt: skip
    payload = reader.payload(built, registry)
    script = reader.script(payload)
    template = reader.template_text()
    assert reader.PAYLOAD_MARK in template and reader.PAYLOAD_MARK not in script
    head, _, tail = template.partition(reader.PAYLOAD_MARK)
    assert script.startswith(head) and script.endswith(tail)
    literal = script[len(head) : len(script) - len(tail)]
    assert json.loads(ast.literal_eval(literal)) == payload
    assert "protein folding" in script  # the words as written: the egress gate reads them


# ------------------------------------------------------------------ the short list as at inference


def test_the_short_list_is_what_the_interpreter_would_be_offered(registry):
    from vesper.core.resolver import Resolver

    embedder = RealisticEmbedder()
    short = reader.short_from(registry, embedder, k=6)
    text = "find research papers about protein folding"
    vector = embedder.embed([text])[0]
    resolution = Resolver(registry).resolve(text, vector)
    wanted = tuple(s.id for s in interpreter.shortlist(registry, resolution, vector, k=6))
    assert short(text) == wanted and len(wanted) == 6
    assert short(text) is short(text)  # read once per words


def test_anti_examples_are_asked_in_hash_order_so_a_partial_pass_is_a_fair_sample():
    said = [f"anti example number {n}" for n in range(30)]
    spec = SimpleNamespace(id="arxiv.search", intent=SimpleNamespace(
        examples=(), anti_examples=tuple(said), step_only=False))  # fmt: skip
    wanted = reader.needs_teacher(golden(), specs=[spec])
    assert wanted == sorted(said, key=reader.key)


def test_a_variant_falls_in_the_split_of_the_words_it_came_from(registry):
    spec = SimpleNamespace(id="arxiv.search", intent=SimpleNamespace(
        examples=tuple(f"find papers about topic number {n}" for n in range(40)),
        anti_examples=(), step_only=False))  # fmt: skip
    built = build(registry, [], specs=[spec])
    for example in built.examples:
        assert example.dev == reader.is_dev(example.root)
    assert any(e.dev for e in built.examples) and any(not e.dev for e in built.examples)
    roots = {}
    for example in built.examples:
        roots.setdefault(example.root, set()).add(example.dev)
    assert all(len(splits) == 1 for splits in roots.values())


def test_golden_answers_and_wishes_get_variants_with_the_same_label(registry):
    said = "order me a large pizza"
    agreeing = {reader.key(said): {"kind": "wish", "reply": "vesper cannot order food yet."}}
    built = build(registry, [entry("w", said, "no_capability", route="wish"),
                             entry("a", "explain what a monad is", "no_capability",
                                   route="model")], teacher=agreeing)  # fmt: skip
    wishes = [e for e in built.examples if e.target["kind"] == "wish"]
    answers = [e for e in built.examples if e.target["kind"] == "answer"]
    assert len(wishes) == 1 + reader.VARIANTS_PER_EXAMPLE
    assert len(answers) == 1 + reader.VARIANTS_PER_EXAMPLE
    assert {e.root for e in wishes} == {said}


def test_the_screen_is_never_learnt_with_no_application_in_front(registry):
    said = "click the blue button"
    spec = SimpleNamespace(id="arxiv.search", intent=SimpleNamespace(
        examples=(), anti_examples=(said,), step_only=False))  # fmt: skip
    built = build(registry, [], specs=[spec], teacher={reader.key(said): {"kind": "screen"}})
    assert built.examples == [] and built.dropped["the screen, with nothing in front"] == 1
