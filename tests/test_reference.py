"""The trusted sources (2026-10-24): the registry, the owner's switches, every wired source's
client against answers shaped like the real ones (synthetic text, nothing sent), reference.lookup,
the request words, and the necessity gate. Answers grounded in the sources through the request
path are in test_factual.py."""

import json
import time
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from vesper.capabilities.errors import CapabilityError, PreconditionError
from vesper.capabilities.tools import reference, web
from vesper.core import sources
from vesper.core.referencewords import Lookup, asked
from vesper.verify import verify
from vesper.verify.checks.reference import reference_results_hold
from vesper.verify.contract import CheckContext


def public(host, port):
    return ["93.184.216.34"]  # a public address; nothing is resolved for real


class Site:
    """Answers by the start of the address; records every request."""

    def __init__(self, routes: dict[str, tuple[int, str, bytes]]):
        self.routes = routes
        self.requests: list[httpx.Request] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        for prefix, (status, kind, body) in self.routes.items():
            if url.startswith(prefix):
                return httpx.Response(status, content=body, headers={"content-type": kind})
        return httpx.Response(404, content=b"{}", headers={"content-type": "application/json"})

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle), follow_redirects=False)


def as_json(data) -> tuple[int, str, bytes]:
    return 200, "application/json", json.dumps(data).encode()


def call(function, site, topic, **extra):
    with site.client() as client:
        return function(topic, client=client, resolve=public, **extra)


WIKI = as_json({"query": {"pages": [
    {"title": "Exampleville (disambiguation)", "index": 1, "extract": "Exampleville may refer to",
     "pageprops": {"disambiguation": ""}},
    {"title": "Exampleville", "index": 2, "fullurl": "https://en.wikipedia.org/wiki/Exampleville",
     "extract": "Exampleville is the capital of Testland. It lies on the River Sample."},
    {"title": "Testland", "index": 3, "fullurl": "https://en.wikipedia.org/wiki/Testland",
     "extract": "Testland is a country whose capital is Exampleville."},
]}})  # fmt: skip
CODATA = (
    200,
    "text/plain",
    (
        b"             Fundamental Physical Constants --- Complete Listing\n\n"
        b"  Quantity                                                       Value                 "
        b"Uncertainty           Unit\n"
        b"-------------------------------------------------------------------------------------------"
        b"-----------------------------\n"
        b"Newtonian constant of gravitation                           6.674 30 e-11            "
        b"0.000 15 e-11           m^3 kg^-1 s^-2\n"
        b"Planck constant                                             6.626 070 15 e-34        "
        b"(exact)                  J Hz^-1\n"
        b"proton mass                                                 1.672 621 925 95 e-27    "
        b"0.000 000 000 52 e-27   kg\n"
        b"proton mass energy equivalent                               1.503 277 618 02 e-10    "
        b"0.000 000 000 47 e-10   J\n"
        b"reduced Planck constant                                     1.054 571 817... e-34    "
        b"(exact)                  J s\n"
        b"speed of light in vacuum                                    299 792 458              "
        b"(exact)                  m s^-1\n"
    ),
)


# ------------------------------------------------------------------ the registry
def test_every_source_has_a_name_a_home_and_a_reason_and_the_wired_ones_say_where_words_go():
    ids = [source.id for source in sources.SOURCES]
    assert len(ids) == len(set(ids))
    for source in sources.SOURCES:
        assert source.name and source.why and set(source.fields) <= set(sources.FIELDS)
        assert source.home.startswith("https://") or source.id == "hyperphysics", source.id
        assert bool(source.hosts) == source.wired, source.id
        assert source.wired or source.note, source.id  # why vesper does not read it
    assert set(sources.LOOKUP_SOURCES) <= {s.id for s in sources.WIRED}
    assert set(sources.LOOKUP_SOURCES) == set(reference.CLIENTS) == set(sources.NAMES)
    covered = {field for source in sources.SOURCES for field in source.fields}
    assert covered == set(sources.FIELDS)  # every field has somewhere to look


@pytest.mark.parametrize(("words", "chosen"), [
    ("what is the speed of light", ("nist",)),
    ("what is the molecular weight of caffeine", ("pubchem",)),
    ("what is the population of japan", ("worldbank",)),
    ("what are the symptoms of malaria", ("medlineplus",)),
    ("what did kant say about duty", ("sep",)),
    ("which papers introduced the transformer", ("openalex",)),
    ("define the word serendipity", ("wiktionary",)),
    ("when did the berlin wall fall", ()),
])  # fmt: skip
def test_the_words_choose_the_sources_beyond_wikipedia(words, chosen):
    assert sources.fields_asked(words) == chosen


def test_the_owners_switches_are_kept_and_a_file_this_code_did_not_write_is_the_default():
    assert sources.read_settings() == {"grounding": True, "off": []}
    sources.write_settings({"grounding": False, "off": ["sep", "nist"]})
    assert sources.read_settings() == {"grounding": False, "off": ["nist", "sep"]}
    assert "sep" not in sources.switched_on() and "wikipedia" in sources.switched_on()
    (sources.default_dir() / "settings.json").write_text('{"off": ["evil", "nist"]}', "utf-8")
    assert sources.read_settings() == {"grounding": True, "off": ["nist"]}
    (sources.default_dir() / "settings.json").write_text("[1, 2]", "utf-8")
    assert sources.read_settings() == {"grounding": True, "off": []}


# ------------------------------------------------------------------ what leaves, and to whom
def test_only_wikimedias_clients_carry_a_contact_and_every_other_fetch_still_names_none():
    with web.open_client("application/json") as plain:
        assert "github.com" not in plain.headers["User-Agent"]
    with web.open_client("application/json", contact=reference.WIKIMEDIA_CONTACT) as wiki:
        assert reference.WIKIMEDIA_CONTACT in wiki.headers["User-Agent"]
        assert wiki.headers["User-Agent"].startswith("vesper/")


def test_words_carrying_a_personal_detail_never_leave(monkeypatch):
    site = Site({"https://en.wikipedia.org": WIKI})
    with pytest.raises(PreconditionError, match="not sent"):
        call(reference.wikipedia, site, "who is someone@example.com")
    assert site.requests == []  # refused before any address was built


def test_the_egress_shown_at_the_gate_names_each_sources_host():
    sends = reference.lookup_egress("the speed of light")
    assert {host for _, host in sends} == {"en.wikipedia.org", "physics.nist.gov"}
    assert reference.lookup_egress("x", source="pubchem") == [
        ("the words 'x'", "pubchem.ncbi.nlm.nih.gov")]  # fmt: skip


# ------------------------------------------------------------------ each source
def test_wikipedia_gives_the_openings_of_the_articles_its_search_ranks_first():
    site = Site({"https://en.wikipedia.org/w/api.php": WIKI})
    found = call(reference.wikipedia, site, "capital of testland")
    assert [e["title"] for e in found] == ["Exampleville", "Testland"]  # disambiguation skipped
    assert found[0]["url"] == "https://en.wikipedia.org/wiki/Exampleville"
    assert found[0]["text"].startswith("Exampleville is the capital") and found[0]["name"] == (
        "Wikipedia")  # fmt: skip
    query = parse_qs(urlsplit(str(site.requests[0].url)).query)
    assert query["gsrsearch"] == ["capital testland"] and query["exintro"] == ["1"]  # content words


def test_wiktionary_gives_the_english_senses_with_their_markup_taken_out():
    body = as_json({"en": [{"partOfSpeech": "Noun", "definitions": [
        {"definition": 'A <a href="/wiki/x">fortunate</a> discovery by chance.'},
        {"definition": ""}]}], "fr": [{"partOfSpeech": "Nom", "definitions": [
        {"definition": "pas ceci"}]}]})  # fmt: skip
    site = Site({"https://en.wiktionary.org/api/rest_v1/page/definition/serendipity": body})
    found = call(reference.wiktionary, site, "define the word Serendipity")
    assert found[0]["text"] == "(noun) 1. A fortunate discovery by chance."
    assert found[0]["url"] == "https://en.wiktionary.org/wiki/serendipity"
    assert call(reference.wiktionary, Site({}), "glorptastic") == []  # 404: nothing, no error


@pytest.mark.parametrize(("words", "quantity"), [
    ("the speed of light", "speed of light in vacuum"),
    ("the gravitational constant", "Newtonian constant of gravitation"),
    ("mass of the proton", "proton mass"),
    ("the planck constant", "Planck constant"),
    ("the reduced planck constant", "reduced Planck constant"),
])  # fmt: skip
def test_nist_gives_the_codata_value_the_words_name(words, quantity, tmp_path):
    site = Site({reference.NIST_TABLE: CODATA})
    found = call(reference.nist, site, words, cache_dir=tmp_path)
    assert found[0]["title"] == quantity and "CODATA recommended value" in found[0]["text"]


def test_nists_table_is_read_once_and_kept(tmp_path):
    site = Site({reference.NIST_TABLE: CODATA})
    exact = call(reference.nist, site, "speed of light", cache_dir=tmp_path)[0]["text"]
    assert exact.startswith("speed of light in vacuum: 299 792 458 m s^-1 (exact)")
    call(reference.nist, site, "planck constant", cache_dir=tmp_path)
    assert len(site.requests) == 1
    assert call(reference.nist, site, "the colour of the sky", cache_dir=tmp_path) == []


def test_pubchem_gives_the_formula_weight_and_a_curated_description():
    properties = as_json(
        {
            "PropertyTable": {
                "Properties": [
                    {
                        "CID": 1234,
                        "Title": "Examplol",
                        "MolecularFormula": "C2H6O",
                        "MolecularWeight": "46.07",
                        "IUPACName": "ethanol",
                        "SMILES": "CCO",
                        "XLogP": -0.1,
                    }
                ]
            }
        }
    )
    description = as_json({"InformationList": {"Information": [
        {"CID": 1234, "Title": "Examplol"},
        {"CID": 1234, "Description": "Examplol is a <i>primary</i> alcohol.",
         "DescriptionSourceName": "ChEBI"}]}})  # fmt: skip
    site = Site({f"{reference.PUBCHEM}/name/examplol/property/": properties,
                 f"{reference.PUBCHEM}/cid/1234/description/": description})  # fmt: skip
    found = call(reference.pubchem, site, "what is the molecular weight of examplol")
    text = found[0]["text"]
    assert "molecular formula C2H6O" in text and "molecular weight 46.07 g/mol" in text
    assert "Examplol is a primary alcohol. (description from ChEBI)" in text
    assert found[0]["url"] == "https://pubchem.ncbi.nlm.nih.gov/compound/1234"
    assert call(reference.pubchem, Site({}), "molar mass of nothingium") == []


SEP_CONTENTS = (
    200,
    "text/html",
    (
        b'<ul><li><a href="entries/stoicism/"><strong>Stoicism</strong></a></li>'
        b'<li><a href="entries/kant/"><strong>Kant, Immanuel</strong></a></li>'
        b'<li><a href="entries/kant-moral/">Kant\'s moral philosophy</a></li>'
        b'<li><a href="entries/frame-problem/">frame problem</a></li></ul>'
    ),
)
SEP_ENTRY = (
    200,
    "text/html",
    (
        b'<html><h1>Stoicism</h1><div id="preamble"><p>Stoicism was one of the <em>schools</em> '
        b'of the Hellenistic period.</p></div><div id="main-text">Not this.</div></html>'
    ),
)


def test_the_sep_is_matched_on_its_contents_and_one_entrys_opening_is_read(tmp_path, monkeypatch):
    monkeypatch.setattr(reference, "SEP_PAUSE_S", 0.0)
    site = Site({f"{reference.SEP_HOME}/contents.html": SEP_CONTENTS,
                 f"{reference.SEP_HOME}/entries/stoicism/": SEP_ENTRY})  # fmt: skip
    found = call(reference.sep, site, "what is stoicism", cache_dir=tmp_path)
    assert found[0]["title"] == "Stoicism" and found[0]["url"].endswith("/entries/stoicism/")
    assert found[0]["text"] == "Stoicism was one of the schools of the Hellenistic period."
    assert all("search" not in str(r.url) for r in site.requests)  # its robots rules: no search


def test_the_sep_finds_nothing_rather_than_a_near_title(tmp_path):
    entries = reference._sep_entries(SEP_CONTENTS[2].decode())
    assert reference._sep_match("what is the trolley problem", entries) is None
    assert reference._sep_match("kant's categorical imperative", entries)[0].startswith("kant")


def test_a_host_that_asks_for_a_pause_is_not_asked_past_the_deadline():
    reference._pace("pace.example", 30.0, None)
    with pytest.raises(CapabilityError, match="between requests"):
        reference._pace("pace.example", 30.0, time.monotonic() + 1)


def test_openalex_reads_titles_years_citations_and_abstracts_without_the_frame_words():
    works = as_json({"results": [{"display_name": "Folding <i>proteins</i>", "id":
        "https://openalex.org/W1", "doi": "https://doi.org/10.1/x", "publication_year": 2001,
        "cited_by_count": 42, "abstract_inverted_index": {"Proteins": [0], "fold": [1],
                                                          "fast.": [2]}}]})  # fmt: skip
    site = Site({reference.OPENALEX: works})
    found = call(reference.openalex, site, "papers on protein folding")
    assert found[0]["text"] == "Folding proteins (2001; cited by 42). Proteins fold fast."
    assert found[0]["url"] == "https://doi.org/10.1/x"
    assert parse_qs(urlsplit(str(site.requests[0].url)).query)["search"] == ["protein folding"]


MEDLINE = (
    200,
    "text/xml",
    (
        b'<?xml version="1.0"?><nlmSearchResult><list><document url="https://medlineplus.gov/x.html">'
        b'<content name="title">&lt;span class="qt0"&gt;Examplitis&lt;/span&gt;</content>'
        b'<content name="FullSummary">&lt;p&gt;Examplitis is a made-up condition.'
        b"&lt;/p&gt;</content>"
        b"</document></list></nlmSearchResult>"
    ),
)


def test_medlineplus_reads_the_topics_title_and_summary():
    site = Site({reference.MEDLINEPLUS: MEDLINE})
    found = call(reference.medlineplus, site, "what are the symptoms of examplitis")
    assert found == [{"source": "medlineplus", "name": "MedlinePlus", "title": "Examplitis",
                      "url": "https://medlineplus.gov/x.html",
                      "text": "Examplitis is a made-up condition."}]  # fmt: skip


def test_medlineplus_never_expands_an_entity_the_answer_declares():
    hostile = (
        200,
        "text/xml",
        (
            b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x "EXPANDED">]><nlmSearchResult><list>'
            b'<document url="https://medlineplus.gov/y.html"><content name="title">T &x;</content>'
            b'<content name="FullSummary">S &x;</content></document></list></nlmSearchResult>'
        ),
    )
    found = call(reference.medlineplus, Site({reference.MEDLINEPLUS: hostile}), "examplitis")
    assert "EXPANDED" not in json.dumps(found)


COUNTRIES = as_json([{"page": 1}, [
    {"id": "JPN", "name": "Japan", "region": {"value": "East Asia & Pacific"}},
    {"id": "KOR", "name": "Korea, Rep.", "region": {"value": "East Asia & Pacific"}},
    {"id": "EAS", "name": "East Asia & Pacific", "region": {"value": "Aggregates"}},
]])  # fmt: skip


def test_the_world_bank_gives_the_latest_value_for_the_country_and_statistic_named(tmp_path):
    value = as_json([{"page": 1}, [{"indicator": {"value": "Population, total"},
                                    "country": {"id": "JP", "value": "Japan"},
                                    "date": "2025", "value": 123456789}]])  # fmt: skip
    site = Site({f"{reference.WORLDBANK}/country?": COUNTRIES,
                 f"{reference.WORLDBANK}/country/JPN/indicator/SP.POP.TOTL": value})  # fmt: skip
    found = call(reference.worldbank, site, "what is the population of japan",
                 cache_dir=tmp_path)  # fmt: skip
    assert (
        found[0]["text"] == "Japan, Population, total: 123,456,789 in 2025 (World Bank, most "
        "recent value)."
    )
    assert found[0]["url"].startswith("https://data.worldbank.org/indicator/SP.POP.TOTL")


def test_an_everyday_country_name_and_never_a_region(tmp_path):
    names = reference._country_names(json.loads(COUNTRIES[2])[1])
    assert reference._country("gdp per capita of south korea", names) == ("south korea", "KOR")
    assert reference._country("population of east asia & pacific", names) is None


# ------------------------------------------------------------------ all at once
def test_the_sources_are_asked_at_once_and_a_slow_one_is_left_behind():
    def quick(topic, **_):
        return [{"source": "wikipedia", "name": "Wikipedia", "title": "T", "url": "u", "text": "x"}]

    def slow(topic, **_):
        time.sleep(2)
        return []

    def broken(topic, **_):
        raise CapabilityError("pubchem.ncbi.nlm.nih.gov answered 503 Service Unavailable")

    started = time.perf_counter()
    found, report = reference.gather("x", ["wikipedia", "nist", "pubchem"], within_s=0.5,
                                     clients={"wikipedia": quick, "nist": slow,
                                              "pubchem": broken})  # fmt: skip
    assert time.perf_counter() - started < 1.5
    assert [e["source"] for e in found] == ["wikipedia"]
    assert report["nist"] == {"error": "too slow"} and report["pubchem"]["error"] == "answered 503"
    assert report["wikipedia"]["excerpts"] == 1


# ------------------------------------------------------------------ reference.lookup
def test_the_lookup_lists_what_the_sources_say_and_its_check_holds(monkeypatch):
    def wiki(topic, **_):
        return [{"source": "wikipedia", "name": "Wikipedia", "title": "Exampleville",
                 "url": "https://en.wikipedia.org/wiki/Exampleville",
                 "text": "Exampleville is the capital of Testland."}]  # fmt: skip

    monkeypatch.setitem(reference.CLIENTS, "wikipedia", wiki)
    result = reference.lookup("capital of testland")
    assert result["sources"] == ["wikipedia"] and result["count"] == 1
    assert result["said"].startswith("Wikipedia, Exampleville: Exampleville is the capital")
    params = {"query": "capital of testland", "source": ""}
    assert reference_results_hold(result, params, CheckContext(spec=None)).passed
    bad = json.loads(json.dumps(result))
    bad["results"][0]["url"] = "https://evil.example/x"
    assert not reference_results_hold(bad, params, CheckContext(spec=None)).passed


def test_a_source_switched_off_is_never_asked(monkeypatch):
    sources.write_settings({"grounding": True, "off": ["nist"]})
    with pytest.raises(PreconditionError, match="switched off"):
        reference.lookup("speed of light", "nist")
    monkeypatch.setitem(reference.CLIENTS, "wikipedia", lambda topic, **_: [])
    assert reference.lookup("the speed of light")["sources"] == ["wikipedia"]  # nist left out


def test_nothing_found_is_said_and_a_source_not_reached_is_named(monkeypatch):
    monkeypatch.setitem(reference.CLIENTS, "wikipedia", lambda topic, **_: [])

    def down(topic, **_):
        raise CapabilityError("physics.nist.gov answered 503 Service Unavailable")

    monkeypatch.setitem(reference.CLIENTS, "nist", down)
    result = reference.lookup("the speed of light")
    assert result["count"] == 0 and "Nothing in Wikipedia" in result["said"]
    assert "Not reached: NIST CODATA fundamental physical constants (answered 503)" in (
        result["said"])  # fmt: skip


def test_the_spec_runs_through_the_executor_with_its_checks(monkeypatch, tmp_path):
    from test_request_path import RealisticEmbedder
    from vesper.capabilities.registry import Registry
    from vesper.core.executor import Executor

    monkeypatch.setitem(reference.CLIENTS, "wikipedia", lambda topic, **_: [{
        "source": "wikipedia", "name": "Wikipedia", "title": "Photosynthesis",
        "url": "https://en.wikipedia.org/wiki/Photosynthesis", "text": "A process."}])  # fmt: skip
    spec = Registry.load(embedder=RealisticEmbedder()).get("reference.lookup")
    execution = Executor(runs_root=tmp_path).execute(spec, {"query": "photosynthesis",
                                                            "source": "wikipedia"})  # fmt: skip
    assert execution.succeeded, execution.reason
    assert verify(spec, execution.result, {"query": "photosynthesis", "source": "wikipedia"}).passed


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(("words", "found"), [
    ("what does wikipedia say about the treaty of westphalia",
     Lookup("the treaty of westphalia", "wikipedia")),
    ("look up photosynthesis on wikipedia", Lookup("photosynthesis", "wikipedia")),
    ("search pubchem for caffeine", Lookup("caffeine", "pubchem")),
    ("the population of japan according to the world bank",
     Lookup("the population of japan", "worldbank")),
    ("check nist for the speed of light", Lookup("the speed of light", "nist")),
    ("define the word serendipity", Lookup("serendipity", "wiktionary")),
    ("what does the word ephemeral mean", Lookup("ephemeral", "wiktionary")),
    ("look up stoicism in the stanford encyclopedia of philosophy", Lookup("stoicism", "sep")),
    ("look up quantum tunnelling in an encyclopedia", Lookup("quantum tunnelling", "")),
    ("can you look up diabetes on medlineplus", Lookup("diabetes", "medlineplus")),
    ("show me the wikipedia article on alan turing", Lookup("alan turing", "wikipedia")),
])  # fmt: skip
def test_a_lookup_is_read_from_the_words(words, found):
    assert asked(words) == found


@pytest.mark.parametrize("words", [
    "who wrote the critique of pure reason",  # a plain question: the model route grounds it
    "open wikipedia", "search wikipedia for cats in my browser",  # the browser's
    "search the web for flights to paris",  # web.search's
    "look up my notes on wikipedia",  # the owner's own things are never looked up in public
    "define overfitting",  # not "the word": the model route, grounded
    "download the wikipedia article on rome",
])  # fmt: skip
def test_what_is_not_a_lookup_is_never_one(words):
    assert asked(words) is None
