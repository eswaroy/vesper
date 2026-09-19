"""The registry: what loads, what is refused, what each view hides, and how it reloads."""

import math

import pytest
import yaml

from capability_fixtures import composite, tool
from vesper.capabilities.index import IntentIndex, VectorCache, conflicting_triggers
from vesper.capabilities.registry import Registry, RegistryError
from vesper.capabilities.spec import CapabilitySpec, Status
from vesper.core.enums import Sensitivity

REAL_ENTRYPOINT = "vesper.memory.schema:migrate"
VOCAB = ("pdf", "word", "docx", "excel", "convert", "extract", "text", "merge", "video", "web")


class WordEmbedder:
    """Cosine equals word overlap over a tiny vocabulary, so rankings are predictable."""

    model_name = "word-overlap-v1"
    dim = len(VOCAB) + 1

    def __init__(self) -> None:
        self.calls = 0
        self.embedded: list[str] = []

    def embed(self, texts):
        self.calls += 1
        self.embedded.extend(texts)
        vectors = []
        for text in texts:
            lowered = text.lower()
            raw = [1.0 if word in lowered else 0.0 for word in VOCAB]
            raw.append(0.25)  # keeps the norm non-zero for a text with no vocabulary word
            norm = math.sqrt(sum(value * value for value in raw))
            vectors.append([value / norm for value in raw])
        return vectors


def spec(**overrides) -> CapabilitySpec:
    return CapabilitySpec.from_mapping(tool(**overrides), source="test.yaml")


def intent(description, examples, anti_examples=(), triggers=()):
    return {
        "description": description,
        "examples": list(examples),
        "anti_examples": list(anti_examples),
        "triggers": list(triggers),
    }


def write(root, relative, data):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


@pytest.fixture
def specs_root(tmp_path):
    root = tmp_path / "specs"
    (root / "tools").mkdir(parents=True)
    return root


# ------------------------------------------------------------------ loading
def test_a_valid_set_loads_and_is_sorted_by_id(specs_root):
    write(specs_root, "tools/b.yaml", tool(id="zeta.one", handler={"entrypoint": REAL_ENTRYPOINT}))
    write(specs_root, "tools/a.yaml", tool(id="alpha.two", handler={"entrypoint": REAL_ENTRYPOINT}))
    registry = Registry.load(specs_root)

    assert [spec_.id for spec_ in registry.specs] == ["alpha.two", "zeta.one"]
    assert "alpha.two" in registry
    assert registry.get("zeta.one").version == "1.2.0"
    assert len(registry) == 2


def test_an_unknown_capability_id_says_so():
    with pytest.raises(KeyError, match="no capability 'ghost.one'"):
        Registry([spec()]).get("ghost.one")


def test_every_startup_problem_is_reported_together(specs_root):
    write(
        specs_root,
        "tools/a.yaml",
        tool(handler={"entrypoint": "vesper.nope:run"}, verifier=["file_exists", "imaginary"]),
    )
    with pytest.raises(RegistryError) as raised:
        Registry.load(specs_root)
    problems = "\n".join(raised.value.problems)
    assert "cannot import" in problems
    assert "verifier names no such check: imaginary" in problems


def test_a_malformed_spec_stops_the_registry_rather_than_being_skipped(specs_root):
    # A half-loaded registry shows up as a bad route, not as an error.
    write(specs_root, "tools/ok.yaml", tool(handler={"entrypoint": REAL_ENTRYPOINT}))
    write(specs_root, "tools/bad.yaml", tool(id="broken.one", verifier=[]))
    with pytest.raises(RegistryError, match="invariant 2"):
        Registry.load(specs_root)


def test_a_composite_step_naming_nothing_is_a_startup_problem(specs_root):
    write(specs_root, "composites/scaffold.yaml", composite())
    with pytest.raises(RegistryError, match="calls unknown capability"):
        Registry.load(specs_root)


# ------------------------------------------------------------------ triggers
def test_triggers_fire_before_any_embedding():
    registry = Registry([spec()])
    assert [s.id for s in registry.triggers("convert report.pdf to word")] == ["pdf.to_docx"]
    assert registry.triggers("summarise this pdf") == ()


def test_a_deprecated_capability_never_fires_a_trigger():
    assert Registry([spec(status="DEPRECATED")]).triggers("convert a.pdf to word") == ()


def test_a_trigger_that_fires_on_another_capabilitys_example_is_refused():
    # A trigger skips every threshold, so a collision dispatches the wrong thing
    # with full confidence.
    greedy = spec(
        id="pdf.anything",
        intent=intent(
            "Do anything with a pdf",
            ["do something with a pdf", "handle my pdf", "deal with this pdf"],
            triggers=[{"regex": "pdf"}],
        ),
    )
    neighbour = spec(
        id="pdf.extract_text",
        intent=intent(
            "Extract text", ["extract the text from this pdf", "get the pdf text", "read the pdf"]
        ),
    )
    (problem,) = conflicting_triggers([greedy, neighbour])
    assert "pdf.anything: trigger 'pdf' also fires on pdf.extract_text's example" in problem


def test_narrow_triggers_do_not_collide():
    assert (
        conflicting_triggers(
            [
                spec(),
                spec(
                    id="other.one",
                    intent=intent(
                        "Summarise",
                        ["summarise this pdf", "give me a summary", "tl;dr this document"],
                    ),
                ),
            ]
        )
        == []
    )


EGRESS = "vesper.capabilities.tools.web:fetch_egress"


# ------------------------------------------------------------------ filtered views
def test_available_hides_everything_that_could_not_run_now():
    local = spec(id="doc.convert")
    networked = spec(
        id="web.fetch_clean",
        requires_network=True,
        egress=EGRESS,
        side_effects="NETWORK",
        max_sensitivity="NORMAL",
    )
    deprecated = spec(id="old.thing", status="DEPRECATED")
    needs_key = spec(
        id="model.summarise",
        requires_secrets=["gemini_api_key"],
        requires_network=True,
        egress=EGRESS,
        side_effects="NETWORK",
        max_sensitivity="NORMAL",
    )
    registry = Registry([local, networked, deprecated, needs_key])

    assert [s.id for s in registry.available()] == [
        "doc.convert",
        "model.summarise",
        "web.fetch_clean",
    ]
    assert [s.id for s in registry.available(offline=True)] == ["doc.convert"]
    assert [s.id for s in registry.available(secrets_present=[])] == [
        "doc.convert",
        "web.fetch_clean",
    ]
    assert [s.id for s in registry.available(statuses=(Status.DEPRECATED,))] == ["old.thing"]


def test_a_critical_request_cannot_even_be_considered_for_a_networked_capability():
    registry = Registry(
        [
            spec(id="doc.convert"),
            spec(
                id="web.fetch_clean",
                requires_network=True,
                egress=EGRESS,
                side_effects="NETWORK",
                max_sensitivity="NORMAL",
            ),
        ]
    )
    assert [s.id for s in registry.available(sensitivity=Sensitivity.NORMAL)] == [
        "doc.convert",
        "web.fetch_clean",
    ]
    assert [s.id for s in registry.available(sensitivity=Sensitivity.CRITICAL)] == ["doc.convert"]


def test_by_class():
    registry = Registry(
        [
            spec(id="doc.convert"),
            spec(id="fs.organise", **{"class": "ACTION"}, handler={"entrypoint": "a.b:c"}),
        ]
    )
    assert [s.id for s in registry.by_class("ACTION")] == ["fs.organise"]


# ------------------------------------------------------------------ the intent index
def build(specs, embedder=None, cache=None):
    return IntentIndex.build(specs, embedder or WordEmbedder(), cache)


def test_the_index_ranks_by_the_best_matching_example_not_the_average():
    # One example that matches well is the signal; averaging buries it.
    convert = spec(
        id="doc.convert",
        intent=intent(
            "Convert documents", ["convert pdf to word", "turn a video into text", "merge excel"]
        ),
    )
    extract = spec(
        id="pdf.extract_text",
        intent=intent("Extract text", ["extract text", "get the text out", "read the words"]),
    )
    index = build([convert, extract])
    (vector,) = WordEmbedder().embed(["convert pdf to word"])
    top, second = index.rank(vector, limit=2)

    assert top.spec.id == "doc.convert"
    assert top.matched_text == "convert pdf to word"
    assert top.score > second.score


def test_an_anti_example_only_penalises_when_it_beats_the_positives():
    base = intent("Convert documents", ["convert pdf to word", "convert docx", "convert excel"])
    with_anti = intent(
        "Convert documents",
        ["convert pdf to word", "convert docx", "convert excel"],
        anti_examples=["extract text from pdf"],
    )
    (on_topic,) = WordEmbedder().embed(["convert pdf to word"])
    (off_topic,) = WordEmbedder().embed(["extract text from pdf"])

    plain = build([spec(id="doc.convert", intent=base)])
    guarded = build([spec(id="doc.convert", intent=with_anti)])

    # A request the capability clearly owns is untouched by the anti-example.
    assert guarded.rank(on_topic)[0].score == pytest.approx(plain.rank(on_topic)[0].score)
    assert not guarded.rank(on_topic)[0].penalised

    # One that looks more like the anti-example is pushed down.
    penalised = guarded.rank(off_topic)[0]
    assert penalised.penalised
    assert penalised.score < plain.rank(off_topic)[0].score
    assert penalised.anti > penalised.positive


def test_an_anti_example_can_hand_the_request_to_the_right_capability():
    convert = spec(
        id="doc.convert",
        intent=intent(
            "Convert documents",
            ["convert pdf to word", "convert the pdf", "pdf to docx"],
            anti_examples=["extract the text from this pdf"],
        ),
    )
    extract = spec(
        id="pdf.extract_text",
        intent=intent(
            "Extract text from a pdf",
            ["extract the text from this pdf", "get the pdf text", "pdf text please"],
        ),
    )
    index = build([convert, extract])
    (vector,) = WordEmbedder().embed(["extract the text from this pdf"])
    assert index.rank(vector)[0].spec.id == "pdf.extract_text"


def test_ranking_can_be_restricted_to_an_allowed_set():
    index = build([spec(id="doc.convert"), spec(id="web.fetch_clean")])
    (vector,) = WordEmbedder().embed(["convert this pdf to word"])
    assert [m.spec.id for m in index.rank(vector, among=["web.fetch_clean"])] == ["web.fetch_clean"]


def test_ranking_is_deterministic_when_scores_tie():
    index = build([spec(id="b.one"), spec(id="a.one")])
    (vector,) = WordEmbedder().embed(["something entirely unrelated"])
    assert [m.spec.id for m in index.rank(vector)] == ["a.one", "b.one"]


def test_an_empty_registry_ranks_nothing():
    assert build([]).rank([0.0] * WordEmbedder.dim) == ()


def test_overlapping_intents_are_reported():
    # Two capabilities this close will fight for the same requests forever.
    phrasings = ["convert pdf to word", "pdf to word please", "make the pdf a word file"]
    twin_a = spec(id="doc.convert", intent=intent("Convert", phrasings))
    twin_b = spec(id="doc.transform", intent=intent("Convert", phrasings))
    (problem,) = build([twin_a, twin_b]).overlaps()
    assert "doc.convert and doc.transform overlap at cosine 1.00" in problem

    distinct = spec(
        id="video.convert",
        intent=intent("Video", ["convert a video", "re-encode the video", "video to mp4"]),
    )
    assert build([twin_a, distinct]).overlaps() == []


# ------------------------------------------------------------------ the index inside a registry
def test_the_index_is_built_lazily_so_listing_costs_nothing():
    embedder = WordEmbedder()
    registry = Registry([spec()], embedder=embedder)
    assert registry.available()  # views work
    assert embedder.calls == 0

    (vector,) = WordEmbedder().embed(["convert this pdf to word"])
    registry.match(vector)
    assert embedder.calls == 1
    registry.match(vector)
    assert embedder.calls == 1  # built once


def test_matching_without_an_embedder_says_so_clearly():
    with pytest.raises(RegistryError, match="no embedder"):
        Registry([spec()]).match([0.0] * 384)


def test_the_index_embeds_descriptions_examples_and_anti_examples_once():
    embedder = WordEmbedder()
    duplicated = spec(
        id="a.one",
        intent=intent(
            "Convert", ["convert pdf", "convert pdf too", "convert docx"], ["extract text"]
        ),
    )
    other = spec(
        id="b.one",
        intent=intent(
            "Convert",
            ["convert pdf", "another one", "a third"],  # "Convert" and "convert pdf" repeat
        ),
    )
    IntentIndex.build([duplicated, other], embedder)
    assert len(embedder.embedded) == len(set(embedder.embedded))


# ------------------------------------------------------------------ the vector cache
def test_the_cache_saves_re_embedding_on_the_next_start(tmp_path):
    specs = [spec()]
    first = WordEmbedder()
    with VectorCache(tmp_path / "vectors.sqlite") as cache:
        IntentIndex.build(specs, first, cache)
        assert first.calls == 1

        second = WordEmbedder()
        IntentIndex.build(specs, second, cache)
        assert second.calls == 0


def test_an_edited_example_is_a_cache_miss_by_construction(tmp_path):
    with VectorCache(tmp_path / "vectors.sqlite") as cache:
        IntentIndex.build([spec()], WordEmbedder(), cache)

        edited = spec(
            intent=intent(
                "Convert documents",
                ["convert this pdf to word", "a brand new phrasing", "and another"],
            )
        )
        embedder = WordEmbedder()
        IntentIndex.build([edited], embedder, cache)
        assert "a brand new phrasing" in embedder.embedded


def test_vectors_from_another_model_are_never_reused(tmp_path):
    with VectorCache(tmp_path / "vectors.sqlite") as cache:
        cache.put("model-a", {"convert this pdf to word": [0.5, 0.5]})
        assert cache.get("model-b", ["convert this pdf to word"]) == {}
        assert cache.get("model-a", ["convert this pdf to word"]) == {
            "convert this pdf to word": [0.5, 0.5]
        }


def test_cached_vectors_round_trip_exactly(tmp_path):
    with VectorCache(tmp_path / "vectors.sqlite") as cache:
        original = WordEmbedder().embed(["convert this pdf to word"])[0]
        cache.put("word-overlap-v1", {"convert this pdf to word": original})
        restored = cache.get("word-overlap-v1", ["convert this pdf to word"])
        assert restored["convert this pdf to word"] == pytest.approx(original, abs=1e-6)


def test_the_cache_handles_more_texts_than_sqlite_takes_variables(tmp_path):
    texts = [f"example number {i}" for i in range(1200)]
    with VectorCache(tmp_path / "vectors.sqlite") as cache:
        cache.put("m", dict(zip(texts, WordEmbedder().embed(texts), strict=True)))
        assert len(cache.get("m", texts)) == 1200


# ------------------------------------------------------------------ hot reload
def test_a_new_spec_file_makes_the_registry_stale(specs_root):
    write(specs_root, "tools/a.yaml", tool(handler={"entrypoint": REAL_ENTRYPOINT}))
    registry = Registry.load(specs_root)
    assert not registry.stale()

    write(
        specs_root, "tools/b.yaml", tool(id="second.one", handler={"entrypoint": REAL_ENTRYPOINT})
    )
    assert registry.stale()
    assert len(registry.reload_if_stale()) == 2


def test_an_edited_spec_makes_the_registry_stale(specs_root):
    path = write(specs_root, "tools/a.yaml", tool(handler={"entrypoint": REAL_ENTRYPOINT}))
    registry = Registry.load(specs_root)

    data = tool(version="2.0.0", handler={"entrypoint": REAL_ENTRYPOINT})
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    assert registry.stale()
    assert registry.reload().get("pdf.to_docx").version == "2.0.0"


def test_a_broken_spec_saved_mid_edit_leaves_the_running_registry_alone(specs_root):
    write(specs_root, "tools/a.yaml", tool(handler={"entrypoint": REAL_ENTRYPOINT}))
    registry = Registry.load(specs_root)

    write(specs_root, "tools/b.yaml", tool(id="half.written", verifier=[]))
    with pytest.raises(RegistryError):
        registry.reload()
    assert len(registry) == 1  # still serving
    assert registry.get("pdf.to_docx")


def test_a_registry_built_in_memory_is_never_stale():
    registry = Registry([spec()])
    assert not registry.stale()
    with pytest.raises(RegistryError, match="cannot reload"):
        registry.reload()


def test_a_same_size_edit_in_the_same_timestamp_tick_is_still_seen(specs_root):
    # Found under full-suite load: 1.2.0 -> 2.0.0 keeps the size, and the rewrite
    # landed in the same mtime tick, so an mtime+size fingerprint missed the edit.
    import os

    path = write(specs_root, "tools/a.yaml", tool(handler={"entrypoint": REAL_ENTRYPOINT}))
    before = path.stat()
    registry = Registry.load(specs_root)

    data = tool(version="2.0.0", handler={"entrypoint": REAL_ENTRYPOINT})
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))  # force the same tick
    assert path.stat().st_size == before.st_size
    assert registry.stale()
