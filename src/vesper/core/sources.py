"""The trusted sources: where vesper looks a fact up, field by field (2026-10-24; the owner's
request to link vesper to the most accurate websites in every field; documents/trusted-sources.md).

**Wired** sources are read by vesper itself through their open APIs (``capabilities/tools/
reference.py``), every address through ``web.get`` (the egress gate at NORMAL on every hop, public
hosts only, capped bodies, no cookies), within their published terms (robots rules, rate limits).
What leaves is the topic words of a question the gate rates NORMAL, to the source's hosts: never
a personal question, never offline, never the owner's files or conversations. **Catalogued**
sources are the best of their field for a person to visit, with why vesper does not read them
itself (no open API, robots rules, a paywall, a key).

Two uses: ``reference.lookup`` (a TOOL: "what does Wikipedia say about X", "define the word X",
"look up the Planck constant in NIST"), and **answers grounded in sources** (``core/factual.py``):
a factual question on the model route is answered from what the sources say, with numbered
citations, before any model answers it alone.

The owner's switches live in ``data/sources/settings.json`` (``vesper sources``): grounding on or
off, and any wired source off. Tests never read it (conftest).
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Which sources a factual question goes to is decided by rules over its words (no model):
# fields named by these patterns, Wikipedia always.
FIELDS = (
    "general", "history", "geography", "science", "physics", "chemistry", "biology", "medicine",
    "mathematics", "philosophy", "ai", "computing", "language", "economics", "research", "books",
    "astronomy", "earth",
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Source:
    id: str
    name: str
    home: str  # the site a person visits
    fields: tuple[str, ...]
    why: str  # why it is trusted, in one sentence
    hosts: tuple[str, ...] = ()  # where vesper sends the words (wired sources only)
    wired: bool = False  # read by vesper itself
    note: str = ""  # terms and limits; for a catalogued source, why it is not read

    def as_row(self, off: frozenset[str] = frozenset()) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "home": self.home, "fields": list(self.fields),
            "why": self.why, "wired": self.wired, "on": self.wired and self.id not in off,
            "hosts": list(self.hosts), "note": self.note,
        }  # fmt: skip


WIRED = (
    Source(
        "wikipedia", "Wikipedia", "https://en.wikipedia.org",
        ("general", "history", "geography", "science", "physics", "chemistry", "biology",
         "medicine", "mathematics", "philosophy", "ai", "computing", "books", "astronomy",
         "earth", "economics"),
        "The largest encyclopedia, written to a neutral point of view with every claim tied to a "
        "cited source; its articles' openings are reviewed by many editors.",
        hosts=("en.wikipedia.org",), wired=True,
        note="Wikimedia's API; its policy requires a contact address in the User-Agent, so "
             "vesper sends the project's address to Wikimedia's hosts only.",
    ),
    Source(
        "wiktionary", "Wiktionary", "https://en.wiktionary.org", ("language",),
        "A dictionary of every word in every language, with senses, parts of speech and usage.",
        hosts=("en.wiktionary.org",), wired=True,
        note="Wikimedia's API (the same contact as Wikipedia).",
    ),
    Source(
        "nist", "NIST CODATA fundamental physical constants",
        "https://physics.nist.gov/cuu/Constants/", ("physics", "chemistry", "astronomy"),
        "The internationally recommended values of the physical constants, with their "
        "uncertainty and units, from the US National Institute of Standards and Technology.",
        hosts=("physics.nist.gov",), wired=True,
        note="One public table (allascii.txt), read whole and kept for 30 days.",
    ),
    Source(
        "pubchem", "PubChem", "https://pubchem.ncbi.nlm.nih.gov", ("chemistry", "biology",
                                                                   "medicine"),
        "The US National Institutes of Health's open chemistry database: formulas, molecular "
        "weights, IUPAC names and descriptions from curated sources.",
        hosts=("pubchem.ncbi.nlm.nih.gov",), wired=True,
        note="PUG REST, no key; NCBI asks for at most five requests a second.",
    ),
    Source(
        "sep", "Stanford Encyclopedia of Philosophy", "https://plato.stanford.edu",
        ("philosophy",),
        "Peer-reviewed entries written and kept current by specialists: the reference "
        "philosophers themselves use.",
        hosts=("plato.stanford.edu",), wired=True,
        note="Its robots rules allow entries and the table of contents but not its search, and "
             "ask for 5 s between requests: vesper matches the contents (kept for 30 days) and "
             "reads one entry's opening.",
    ),
    Source(
        "openalex", "OpenAlex", "https://openalex.org", ("research", "ai", "science", "medicine"),
        "An open index of over 250 million scholarly works across every field: titles, years, "
        "venues, citation counts and abstracts.",
        hosts=("api.openalex.org",), wired=True,
        note="Without a key it shares a small free daily budget per network address.",
    ),
    Source(
        "medlineplus", "MedlinePlus", "https://medlineplus.gov", ("medicine", "biology"),
        "Health topics written for the public by the US National Library of Medicine and "
        "reviewed against the medical literature.",
        hosts=("wsearch.nlm.nih.gov",), wired=True,
        note="Its search service, no key. General health questions only: a question about the "
             "owner's own health is HIGH and never leaves.",
    ),
    Source(
        "worldbank", "World Bank Open Data", "https://data.worldbank.org",
        ("economics", "geography"),
        "Official country statistics (population, GDP, life expectancy, inflation, "
        "unemployment) compiled from national and international agencies.",
        hosts=("api.worldbank.org",), wired=True,
        note="Its indicators API, no key; the most recent year with a value.",
    ),
    Source(
        "arxiv", "arXiv", "https://arxiv.org", ("ai", "physics", "mathematics", "computing"),
        "The preprint server where most AI, physics and mathematics research appears first.",
        hosts=("export.arxiv.org",), wired=True,
        note="Read by arxiv.search and paper.fetch (their own capabilities), not by lookups.",
    ),
)  # fmt: skip

# The best sites of their field that vesper does not read itself, and why.
CATALOGUE = (
    Source("britannica", "Encyclopaedia Britannica", "https://www.britannica.com",
           ("general", "history", "geography"),
           "Signed articles by experts, edited for over 250 years.",
           note="No open API; much is behind a subscription."),
    Source("iep", "Internet Encyclopedia of Philosophy", "https://iep.utm.edu", ("philosophy",),
           "Peer-reviewed philosophy entries, often more introductory than the SEP's.",
           note="No API; the SEP covers the same ground for vesper."),
    Source("philpapers", "PhilPapers", "https://philpapers.org", ("philosophy", "research"),
           "The index of philosophy research: papers, books and surveys.",
           note="No open search API."),
    Source("oeis", "On-Line Encyclopedia of Integer Sequences", "https://oeis.org",
           ("mathematics",), "Every known integer sequence, with formulas and references.",
           note="Its robots rules do not allow programs to search it."),
    Source("mathworld", "Wolfram MathWorld", "https://mathworld.wolfram.com", ("mathematics",),
           "Mathematics definitions and results with references.", note="No API."),
    Source("nlab", "nLab", "https://ncatlab.org", ("mathematics", "physics"),
           "Research-level mathematics, physics and philosophy, category theory first.",
           note="A wiki for specialists; no API."),
    Source("pdg", "Particle Data Group", "https://pdg.lbl.gov", ("physics",),
           "The reviewed reference for particle properties and measurements.",
           note="Tables and PDFs, no lookup API."),
    Source("nist-webbook", "NIST Chemistry WebBook", "https://webbook.nist.gov",
           ("chemistry", "physics"),
           "Thermochemical and spectroscopic data: boiling points, enthalpies, spectra.",
           note="No API; the place to check a boiling or melting point."),
    Source("iupac-goldbook", "IUPAC Gold Book", "https://goldbook.iupac.org", ("chemistry",),
           "The official definitions of chemical terms.", note="Not read by vesper yet."),
    Source("hyperphysics", "HyperPhysics", "http://hyperphysics.phy-astr.gsu.edu",
           ("physics", "astronomy"), "Concise, linked explanations of physics concepts.",
           note="No API, and served over plain http."),
    Source("nasa", "NASA Science", "https://science.nasa.gov", ("astronomy", "earth"),
           "The space agency's own pages on planets, missions and the universe.",
           note="Its open APIs need a key; planetary fact sheets at nssdc.gsfc.nasa.gov."),
    Source("jpl-ssd", "JPL Solar System Dynamics", "https://ssd.jpl.nasa.gov", ("astronomy",),
           "Orbits and physical data for planets, moons, asteroids and comets.",
           note="Has an open API; not read by vesper yet."),
    Source("usgs", "US Geological Survey", "https://www.usgs.gov", ("earth", "geography"),
           "Earthquakes, volcanoes, water and maps from the US earth-science agency.",
           note="Not read by vesper yet."),
    Source("pubmed", "PubMed", "https://pubmed.ncbi.nlm.nih.gov", ("medicine", "biology",
                                                                    "research"),
           "Over 36 million citations of biomedical literature.",
           note="OpenAlex covers its papers for vesper."),
    Source("who", "World Health Organization", "https://www.who.int", ("medicine",),
           "Global health guidance and statistics (the Global Health Observatory).",
           note="Not read by vesper yet."),
    Source("cdc", "US Centers for Disease Control and Prevention", "https://www.cdc.gov",
           ("medicine",), "Public-health facts and guidance.", note="Not read by vesper yet."),
    Source("cochrane", "Cochrane Library", "https://www.cochranelibrary.com", ("medicine",),
           "Systematic reviews of what treatments do: the strongest medical evidence.",
           note="Full reviews need a subscription in many countries."),
    Source("uniprot", "UniProt", "https://www.uniprot.org", ("biology",),
           "The reference database of protein sequences and functions.",
           note="Has an open API; not read by vesper yet."),
    Source("rcsb-pdb", "RCSB Protein Data Bank", "https://www.rcsb.org", ("biology",),
           "Every experimentally determined protein structure.",
           note="Not read by vesper yet."),
    Source("ourworldindata", "Our World in Data", "https://ourworldindata.org",
           ("economics", "medicine", "earth"),
           "Research and data on the world's largest problems, sources cited on every chart.",
           note="Charts and CSV downloads; not read by vesper yet."),
    Source("un-data", "UNdata", "https://data.un.org", ("economics", "geography"),
           "The United Nations' statistical databases.", note="Not read by vesper yet."),
    Source("imf", "IMF Data", "https://www.imf.org/en/Data", ("economics",),
           "Macroeconomic and financial statistics from the International Monetary Fund.",
           note="Not read by vesper yet."),
    Source("loc", "Library of Congress", "https://www.loc.gov", ("history", "books"),
           "Primary sources, manuscripts, maps and books.", note="Not read by vesper yet."),
    Source("archives-gov", "US National Archives", "https://www.archives.gov", ("history",),
           "Founding documents and government records.", note="Not read by vesper yet."),
    Source("perseus", "Perseus Digital Library", "https://www.perseus.tufts.edu",
           ("history", "philosophy", "books"),
           "Greek and Latin classics in the original and in translation.", note="No API."),
    Source("gutenberg", "Project Gutenberg", "https://www.gutenberg.org", ("books",),
           "Over 70,000 free public-domain books.", note="Not read by vesper yet."),
    Source("openlibrary", "Open Library", "https://openlibrary.org", ("books",),
           "A catalogue of books and editions from the Internet Archive.",
           note="Has an open API; not read by vesper yet."),
    Source("hf-papers", "Hugging Face Papers", "https://huggingface.co/papers", ("ai",),
           "The AI papers the research community is reading, daily.",
           note="Read by research.digest (its own capability)."),
    Source("semantic-scholar", "Semantic Scholar", "https://www.semanticscholar.org",
           ("research", "ai"), "AI-assisted search of scientific literature from Ai2.",
           note="Its API answers 429 to programs without a key; OpenAlex is used instead."),
    Source("mdn", "MDN Web Docs", "https://developer.mozilla.org", ("computing",),
           "The reference for HTML, CSS, JavaScript and the web platform.",
           note="Not read by vesper yet."),
    Source("python-docs", "Python documentation", "https://docs.python.org", ("computing",),
           "The language and standard library, from the Python Software Foundation.",
           note="Not read by vesper yet."),
    Source("khan", "Khan Academy", "https://www.khanacademy.org",
           ("mathematics", "science", "history"),
           "Free lessons from arithmetic to university science, checked by teachers.",
           note="No API; for learning, not lookups."),
    Source("mit-ocw", "MIT OpenCourseWare", "https://ocw.mit.edu",
           ("mathematics", "physics", "computing", "ai"),
           "The materials of over 2,500 MIT courses.", note="No API; for learning."),
    Source("merriam-webster", "Merriam-Webster", "https://www.merriam-webster.com",
           ("language",), "America's dictionary of record.", note="Its API needs a key."),
)  # fmt: skip

SOURCES = WIRED + CATALOGUE
BY_ID = {source.id: source for source in SOURCES}
# Read by core/factual.py and reference.lookup (arXiv has its own capabilities).
LOOKUP_SOURCES = ("wikipedia", "wiktionary", "nist", "pubchem", "sep", "openalex", "medlineplus",
                  "worldbank")  # fmt: skip

# Names a request may use for a wired source ("what does wikipedia say", "look it up in nist").
NAMES = {
    "wikipedia": r"wikipedia|wiki",
    "wiktionary": r"wiktionary|(?:the\s+)?dictionary",
    "nist": r"nist|codata",
    "pubchem": r"pub\s?chem",
    "sep": r"(?:the\s+)?stanford\s+encyclopedia(?:\s+of\s+philosophy)?|plato\.stanford\.edu",
    "openalex": r"open\s?alex",
    "medlineplus": r"medline\s?plus",
    "worldbank": r"(?:the\s+)?world\s?bank",
}

# ------------------------------------------------------------------ which sources a question asks
CONSTANT = re.compile(
    r"\b(?:speed\s+of\s+light|planck(?:'s)?\s+constant|reduced\s+planck|gravitational\s+constant"
    r"|newton(?:ian|'s)?\s+(?:gravitational\s+)?constant|boltzmann(?:'s)?\s+constant"
    r"|avogadro(?:'s)?\s+(?:constant|number)|elementary\s+charge|(?:charge|mass)\s+of\s+(?:an?|the)"
    r"\s+(?:electron|proton|neutron)|(?:electron|proton|neutron|muon)\s+mass|electron\s+charge"
    r"|fine[-\s]structure\s+constant|rydberg\s+constant|(?:molar\s+|ideal\s+)?gas\s+constant"
    r"|faraday\s+constant|vacuum\s+(?:electric\s+)?permittivity|permittivity\s+of\s+free\s+space"
    r"|vacuum\s+(?:magnetic\s+)?permeability|permeability\s+of\s+free\s+space"
    r"|stefan[-\s]boltzmann|bohr\s+(?:radius|magneton)|atomic\s+mass\s+(?:unit|constant)"
    r"|standard\s+(?:acceleration\s+of\s+)?gravity|hartree\s+energy|josephson\s+constant"
    r"|von\s+klitzing|wien\s+(?:displacement|wavelength)|electron\s+volt|compton\s+wavelength"
    r"|magnetic\s+flux\s+quantum|conductance\s+quantum|electron\s+g\s+factor)\b",
    re.IGNORECASE,
)
CHEMISTRY = re.compile(
    r"\b(?:molecular\s+(?:weight|formula|mass)|molar\s+mass|chemical\s+formula|iupac\s+name"
    r"|smiles|exact\s+mass|xlogp|chemical\s+structure|compound)\b",
    re.IGNORECASE,
)
MEDICINE = re.compile(
    r"\b(?:diseases?|disorders?|syndromes?|symptoms?|infections?|viruses|virus|bacteri\w+"
    r"|vaccines?|treatments?|diagnos\w+|cancers?|diabetes|asthma|hypertension|arthritis"
    r"|dementia|alzheimer\w*|parkinson\w*|migraines?|influenza|flu|covid(?:-19)?|malaria"
    r"|tuberculosis|hepatitis|an(?:a)?emia|allerg\w+|stroke|epilepsy|autism|adhd|measles"
    r"|cholesterol|insulin|antibiotics?|side\s+effects?)\b",
    re.IGNORECASE,
)
PHILOSOPHY = re.compile(
    r"\b(?:philosoph\w*|ethics|epistemolog\w*|metaphysic\w*|ontolog\w*|phenomenolog\w*"
    r"|existentialis\w*|utilitarian\w*|stoic\w*|deontolog\w*|nihilis\w*|empiricis\w*"
    r"|rationalis\w*|categorical\s+imperative|free\s+will|virtue\s+ethics|social\s+contract"
    r"|kant\w*|plato\w*|aristotle\w*|socrat\w*|nietzsche\w*|hume|descartes|spinoza|hegel\w*"
    r"|wittgenstein\w*|kierkegaard\w*|sartre\w*|heidegger\w*|locke|leibniz|confucius|laozi"
    r"|epicur\w*|seneca|marcus\s+aurelius|rawls|hobbes|rousseau|mill's)\b",
    re.IGNORECASE,
)
COUNTRY_FACT = re.compile(
    r"\b(?:population|gdp(?:\s+per\s+capita)?|gross\s+domestic\s+product|life\s+expectancy"
    r"|inflation(?:\s+rate)?|unemployment(?:\s+rate)?|literacy\s+rate)\b",
    re.IGNORECASE,
)
SCHOLARLY = re.compile(
    r"\b(?:papers?|stud(?:y|ies)|journals?|published|citations?|cited|peer[-\s]reviewed"
    r"|literature\s+on|research\s+(?:on|into|about))\b",
    re.IGNORECASE,
)
DEFINITION = re.compile(
    r"^\s*(?:define\s+(?:the\s+word\s+)?|(?:the\s+)?definition\s+of\s+(?:the\s+word\s+)?"
    r"|what\s+does\s+the\s+word\s+|(?:the\s+)?meaning\s+of\s+the\s+word\s+)",
    re.IGNORECASE,
)


def fields_asked(text: str) -> tuple[str, ...]:
    """The wired sources a question's words ask for beyond Wikipedia, in order of how
    particular they are. Rules only; Wikipedia is always asked as well (by the caller)."""
    chosen: list[str] = []
    if DEFINITION.search(text):
        chosen.append("wiktionary")
    if CONSTANT.search(text):
        chosen.append("nist")
    if CHEMISTRY.search(text):
        chosen.append("pubchem")
    if COUNTRY_FACT.search(text):
        chosen.append("worldbank")
    if MEDICINE.search(text):
        chosen.append("medlineplus")
    if PHILOSOPHY.search(text):
        chosen.append("sep")
    if SCHOLARLY.search(text):
        chosen.append("openalex")
    return tuple(chosen)


# ------------------------------------------------------------------ the owner's switches
DEFAULT_SETTINGS = {"grounding": True, "off": []}


def default_dir() -> Path:
    from vesper.memory.traces import default_db_path

    return default_db_path().parent / "sources"


def read_settings(folder: Path | None = None) -> dict[str, Any]:
    """Grounding on or off, and which wired sources are off. A file this code did not write (or
    cannot read) is the default: grounding on, every wired source on."""
    path = (folder or default_dir()) / "settings.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dict(DEFAULT_SETTINGS)
    if not isinstance(data, dict):
        return dict(DEFAULT_SETTINGS)
    off = [item for item in data.get("off", []) if item in LOOKUP_SOURCES]
    return {"grounding": data.get("grounding") is not False, "off": sorted(set(off))}


def write_settings(settings: dict[str, Any], folder: Path | None = None) -> None:
    folder = folder or default_dir()
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / "settings.json.tmp"
    temporary.write_text(json.dumps(settings, indent=1) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(folder / "settings.json")


def switched_on(folder: Path | None = None) -> tuple[str, ...]:
    """The wired lookup sources the owner has not switched off."""
    off = set(read_settings(folder)["off"])
    return tuple(source for source in LOOKUP_SOURCES if source not in off)


__all__ = [
    "BY_ID", "CATALOGUE", "FIELDS", "LOOKUP_SOURCES", "NAMES", "SOURCES", "Source", "WIRED",
    "fields_asked", "read_settings", "switched_on", "write_settings",
]  # fmt: skip
