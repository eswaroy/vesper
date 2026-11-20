"""The library's measured self-knowledge (signature capability S9).

For each book and paper, a tested score of how well vesper can answer from it, chapter by
chapter: "Linear Algebra > Chapter 7: 4 of 20 test questions answered; its equations did not
parse." You learn what it does not know before you rely on it.

**No model writes or marks a question.** Questions are made by rule from the stored text itself,
so each answer is known:

- a definition ("A matrix is defined as ...", "... is called orthogonal when ...", or a term the
  parser saw defined) becomes "What is a matrix?";
- a numbered result ("Theorem 2.1 states ...") becomes "What does Theorem 2.1 say?";
- a blank hides one rare word of a plain sentence: "Fill in the blank: ...".

The answer to each is the sentence it came from. A question is run through the library's own
path, the same find and the same shown passages an answer is built on
(``knowledge_answer.Library.find``, ``knowledge_answer.shown_passages``), and it passes only when
the passages shown hold that sentence. These questions are easier than yours, since their words
are the book's own: a low score is a sure sign of trouble, a high one is not proof.

**Text health**, by rule over each chapter's stored text: words a bad parse breaks (run
together, cut by a lost ligature, garbled characters) and formulas that did not parse. A
chapter is flagged for a low score, for broken text, for formulas that did not parse, or when
too few questions could be made from a chapter of some length.

Questions and scores live in the library's own store (``kb_tests``, ``kb_test_scores``), made
when a source is added and kept with it: removing the source, or forgetting the request that
added it, removes them by trigger. The night shift runs them (``nighttasks.library_selftest``);
``vesper knowledge selftest`` runs or shows them; the page shows them.
"""

import random
import re
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

PER_CHAPTER = 20
RULED = 12  # definitions and results first, at most this many; blanks fill the rest
LOW_SCORE = 0.5
MIN_QUESTIONS = 5  # fewer made than this: the score says little
MIN_WORDS_TESTED = 300  # a chapter this long should give at least MIN_QUESTIONS
BROKEN_BAR = 0.08  # clean documents: at most 5.4% over 654 chapters (S9 record)
MIN_WORDS_JUDGED = 50
MIN_EQUATIONS = 3
UNPARSED_SHARE = 1 / 3
SEPARATOR = " > "

_WORDS = r"[A-Za-z][\w'-]*(?:\s+[A-Za-z][\w'-]*){0,3}?"
_ARTICLE = r"(?P<art>(?:a|an|the)\s+)?"
_ENDS = r"(?=\s*(?:[.,;:]|$)|\s+(?:when|if|whenever|because|where|and|that|which|whose)\b)"
_DEFINED = (
    re.compile(
        rf"^{_ARTICLE}(?P<t>{_WORDS})\s+(?:is|are)\s+(?:defined\s+(?:as|to\s+be)|"
        rf"referred\s+to\s+as)\b",
        re.I,
    ),  # fmt: skip
    re.compile(rf"^{_ARTICLE}(?P<t>{_WORDS})\s+refers\s+to\b", re.I),
    re.compile(
        rf"\b(?:is|are)\s+(?:called|known\s+as|termed)\s+{_ARTICLE}(?P<t>{_WORDS}){_ENDS}", re.I
    ),  # fmt: skip
    re.compile(
        rf"\bwe\s+(?:call|define)\s+{_ARTICLE}(?P<t>{_WORDS})\s+(?:as|to\s+be|if|when)\b", re.I
    ),  # fmt: skip
)
_RESULT = re.compile(
    r"^(?P<label>Theorem|Lemma|Proposition|Corollary|Definition|Equation|Algorithm)\s+"
    r"(?P<n>\d+(?:\.\d+)*)\b"
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")
_PRONOUNS = {"it", "this", "that", "these", "those", "they", "which", "there", "here", "he",
             "she", "we", "one", "what", "who", "such", "its", "their"}  # fmt: skip
_COMMON = {"between", "because", "without", "through", "however", "therefore", "whether",
           "another", "example", "although", "particular", "together", "something", "everything",
           "anything", "nothing", "whenever", "wherever", "whatever", "usually", "important",
           "following", "different", "including", "describe", "describes", "several", "exactly",
           "entirely", "possible", "probably", "already", "actually", "becomes"}  # fmt: skip
_SHORT = {"a", "i", "am", "an", "as", "at", "be", "by", "do", "go", "he", "if", "in", "is", "it",
          "me", "my", "no", "of", "oh", "ok", "on", "or", "so", "to", "up", "us", "we", "ad",
          "ah", "ax", "ex", "hi", "id", "lo", "ma", "mu", "nu", "pi", "xi", "ye", "eg", "ie",
          "vs", "re", "x", "y", "z", "n", "k", "m", "t", "s", "e", "f", "g", "h", "p", "q",
          "r", "u", "v", "w", "c", "d", "b", "j", "l", "o"}  # fmt: skip
_MATH = re.compile(
    r"\$\$.*?\$\$|\$[^$\n]*\$|\\begin\{(?:equation|align|gather)\*?\}.*?"
    r"\\end\{(?:equation|align|gather)\*?\}",
    re.DOTALL,
)
_CODE = re.compile(r"`[^`\n]*`")
_DAMAGED_CHAR = re.compile("[\ufffd\ue000-\uf8ff]")


@dataclass(frozen=True, slots=True)
class Question:
    kind: str  # definition | result | blank
    text: str
    answer: str  # the sentence it came from: the passages shown must hold it
    blank: str = ""  # the hidden word, for a blank


@dataclass(slots=True)
class Score:
    source_id: int
    title: str
    chapter: str
    made: int = 0
    answered: int = 0
    flags: list[str] = field(default_factory=list)
    words: int = 0
    broken_rate: float = 0.0
    equations: int = 0
    unparsed: int = 0
    at: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {"source_id": self.source_id, "title": self.title, "chapter": self.chapter,
                "made": self.made, "answered": self.answered, "flags": list(self.flags),
                "words": self.words, "broken_rate": self.broken_rate,
                "equations": self.equations, "unparsed": self.unparsed, "at": self.at,
                "said": said(self)}  # fmt: skip


# ------------------------------------------------------------------ where a passage sits
def chapter_of(header: str, title: str) -> str:
    """The first heading below the work's title, else the title itself."""
    parts = [p.strip() for p in header.split(SEPARATOR) if p.strip()]
    below = parts[1:]
    if below and below[0] == title:
        below = below[1:]
    return below[0] if below else title


def _sentences(text: str) -> list[str]:
    flat = " ".join(text.split())
    return [s.strip() for s in _SENTENCE.split(flat) if s.strip()]


def _plain(text: str) -> str:
    return " ".join(text.lower().split())


# ------------------------------------------------------------------ making questions
def _term(found: re.Match[str]) -> str | None:
    term = " ".join(found.group("t").split())
    first = term.split()[0].lower()
    if first in _PRONOUNS or not 2 <= len(term) <= 50:
        return None
    article = (found.group("art") or "").strip().lower()
    return f"{article} {term}".strip() if article else term


def _definitions(sentence: str) -> list[Question]:
    if len(sentence.split()) < 6:
        return []
    asked = []
    for pattern in _DEFINED:
        found = pattern.search(sentence)
        if found:
            term = _term(found)
            if term:
                # "a matrix" is a thing; a bare "orthogonal" is often a property
                question = f"What is {term}?" if found.group("art") else f"What does {term} mean?"
                asked.append(Question("definition", question, sentence))
                break
    return asked


def _result(sentence: str) -> list[Question]:
    found = _RESULT.match(sentence)
    if not found or len(sentence.split()) < 6:
        return []
    label = f"{found.group('label')} {found.group('n')}"
    return [Question("result", f"What does {label} say?", sentence)]


def _blank(sentence: str, counts: Counter) -> list[Question]:
    words = sentence.split()
    if not 8 <= len(words) <= 35 or re.search(r"[$\\\d]", sentence):
        return []
    candidates = []
    for word in words:
        bare = word.strip(".,;:!?()\"'")
        if re.fullmatch(r"[A-Za-z]{7,}", bare) and bare.lower() not in _COMMON:
            candidates.append(bare)
    if not candidates:
        return []
    hidden = min(candidates, key=lambda w: (counts[w.lower()], -len(w), w.lower()))
    text = re.sub(rf"\b{re.escape(hidden)}\b", "_____", sentence, count=1)
    return [Question("blank", f"Fill in the blank: {text}", sentence, hidden)]


def questions_from(
    text: str, *, defined: Iterable[str] = (), counts: Counter | None = None
) -> list[Question]:
    """Every question the rules can make from ``text``, each with its answer."""
    counts = counts if counts is not None else Counter(re.findall(r"[a-z]+", text.lower()))
    made: list[Question] = []
    for sentence in _sentences(text):
        ruled = _definitions(sentence) + _result(sentence)
        made += ruled or _blank(sentence, counts)
    asked = {q.text.lower() for q in made}
    for term in defined:  # a term the parser saw defined (a definition environment's name)
        question = f"What is {term}?"
        if question.lower() in asked or term.lower() in _PRONOUNS:
            continue
        for sentence in _sentences(text):
            if term.lower() in sentence.lower() and len(sentence.split()) >= 6:
                made.append(Question("definition", question, sentence))
                asked.add(question.lower())
                break
    return made


def _chapters(store: Any, source_id: int) -> dict[str, list[Any]]:
    source = store.source(source_id)
    grouped: dict[str, list[Any]] = {}
    for row in store.chunks_of(source_id):
        grouped.setdefault(chapter_of(row["header"], source.title), []).append(row)
    return grouped


def make(store: Any, source_id: int, *, remake: bool = False) -> int:
    """A source's questions, chosen the same way every time; returns how many are kept."""
    conn = store.conn
    if not remake:
        have = conn.execute(
            "SELECT COUNT(*) FROM kb_tests WHERE source_id = ?", (source_id,)
        ).fetchone()[0]
        if have:
            return int(have)
    rows = []
    for chapter, chunks in _chapters(store, source_id).items():
        prose = [c for c in chunks if c["type"] != "code"]
        counts = Counter(re.findall(r"[a-z]+", " ".join(c["text"] for c in prose).lower()))
        ruled, blanks = [], []
        for chunk in prose:
            defined = [
                r["term"] for r in conn.execute(
                    "SELECT term FROM kb_terms WHERE chunk_no = ? AND kind = 'defined'",
                    (chunk["chunk_no"],),
                ).fetchall()
            ]  # fmt: skip
            for question in questions_from(chunk["text"], defined=defined, counts=counts):
                (blanks if question.kind == "blank" else ruled).append((chunk, question))
        pick = random.Random(f"{source_id}:{chapter}")  # noqa: S311 - a sample, not security
        ruled = pick.sample(ruled, min(RULED, len(ruled)))
        blanks = pick.sample(blanks, min(PER_CHAPTER - len(ruled), len(blanks)))
        for chunk, question in sorted(ruled + blanks, key=lambda pair: pair[0]["chunk_no"]):
            rows.append((source_id, chunk["chunk_no"], chapter, question.kind, question.text,
                         question.answer, question.blank))  # fmt: skip
    with conn:
        conn.execute("DELETE FROM kb_tests WHERE source_id = ?", (source_id,))
        conn.executemany(
            "INSERT INTO kb_tests(source_id, chunk_no, chapter, kind, question, answer, blank) "
            "VALUES (?,?,?,?,?,?,?)",
            rows,
        )
    return len(rows)


# ------------------------------------------------------------------ text health
def _judged(text: str) -> list[str]:
    plain = _CODE.sub(" ", _MATH.sub(" ", text))
    out = []
    for token in plain.split():
        bare = token.strip(".,;:!?()[]{}\"'")
        if _DAMAGED_CHAR.search(bare) or re.fullmatch(r"[^\W\d_]+", bare):
            out.append(bare)
    return out


def health(texts: Sequence[str]) -> dict[str, Any]:
    """Words a bad parse breaks, and formulas that did not parse, over a chapter's text."""
    words = [w for text in texts for w in _judged(text)]
    known = Counter(w.lower() for w in words)

    def is_word(part: str) -> bool:
        return known[part] >= 2 or (len(part) <= 2 and part in _SHORT)

    broken = 0  # letters in broken words: a sentence run together weighs as much as it is long
    for word in words:
        low = word.lower()
        garbled = bool(_DAMAGED_CHAR.search(word)) or len(word) > 20
        fragment = len(word) <= 2 and low not in _SHORT  # a lost ligature leaves "de ned"
        run_together = (
            known[low] == 1
            and len(low) >= 5
            and any(is_word(low[:i]) and is_word(low[i:]) for i in range(2, len(low) - 1))
        )
        broken += len(word) if garbled or fragment or run_together else 0
    formulas = [m for text in texts for m in _MATH.findall(text)]
    unparsed = sum(1 for f in formulas if not _parses(f))
    letters = sum(len(w) for w in words)
    return {"words": len(words), "broken": broken,
            "broken_rate": round(broken / letters, 4) if letters else 0.0,
            "equations": len(formulas), "unparsed": unparsed}  # fmt: skip


def _parses(formula: str) -> bool:
    from vesper.memory.knowledge import parsers

    if _DAMAGED_CHAR.search(formula) or formula.count("{") != formula.count("}"):
        return False
    return bool(parsers.math_tokens(formula.strip("$")))


def flags_of(score: Score) -> list[str]:
    flags = []
    if score.words >= MIN_WORDS_JUDGED and score.broken_rate > BROKEN_BAR:
        flags.append(f"its text looks damaged ({score.broken_rate:.0%} of words broken)")
    if score.equations >= MIN_EQUATIONS and score.unparsed / score.equations >= UNPARSED_SHARE:
        flags.append(f"its equations did not parse ({score.unparsed} of {score.equations})")
    if score.made >= MIN_QUESTIONS and score.answered / score.made < LOW_SCORE:
        flags.append(f"only {score.answered} of {score.made} test questions answered")
    if score.made < MIN_QUESTIONS and score.words >= MIN_WORDS_TESTED:
        flags.append(f"only {score.made} test questions could be made from it")
    return flags


def said(score: Score) -> str:
    """One line, as the plan has it: the score, then what else is wrong."""
    others = [f for f in score.flags if "test questions" not in f]
    where = f"{score.title} > {score.chapter}"
    if score.made:
        line = f"{where}: {score.answered} of {score.made} test questions answered"
    else:
        line = f"{where}: no test questions could be made from it"
    return line + "".join(f"; {f}" for f in others) + "."


# ------------------------------------------------------------------ running
def passes(answer: str, shown: Sequence[Any]) -> bool:
    """The rule that marks: the passages shown hold the sentence the question came from."""
    return _plain(answer) in _plain(" ".join(p.text for p in shown))


def run(
    library: Any, *, sources: Sequence[int] | None = None, stop: Callable[[], str | None] = None,
) -> dict[str, Any]:  # fmt: skip
    """Every ready source's questions through the library's own path; scores per chapter.

    ``stop`` is asked before each chapter (the night shift gives way); a stopped run keeps what it
    finished and the next run carries on from the chapters scored longest ago."""
    from vesper.core import knowledge_answer as ka

    store = library.store
    conn = store.conn
    ready = [s for s in store.sources("ready") if sources is None or s.id in sources]
    done = {"sources": 0, "chapters": 0, "made": 0, "answered": 0, "flagged": 0, "stopped": ""}
    order = {
        (r["source_id"], r["chapter"]): r["at"]
        for r in conn.execute("SELECT source_id, chapter, at FROM kb_test_scores").fetchall()
    }
    work = []
    for source in ready:
        make(store, source.id)
        for chapter, chunks in _chapters(store, source.id).items():
            work.append((order.get((source.id, chapter), 0.0), source, chapter, chunks))
    seen_sources = set()
    for _, source, chapter, chunks in sorted(work, key=lambda w: (w[0], w[1].id, w[2])):
        why = stop() if stop else None
        if why:
            done["stopped"] = why
            break
        tests = conn.execute(
            "SELECT id, question, answer FROM kb_tests WHERE source_id = ? AND chapter = ?",
            (source.id, chapter),
        ).fetchall()
        answered = 0
        now = time.time()
        for test in tests:
            found = library.find(test["question"])
            ok = passes(test["answer"], ka.shown_passages(test["question"], found))
            answered += ok
            conn.execute("UPDATE kb_tests SET passed = ?, tried_at = ? WHERE id = ?",
                         (int(ok), now, test["id"]))  # fmt: skip
        found = health([c["text"] for c in chunks if c["type"] != "code"])
        score = Score(source.id, source.title, chapter, len(tests), answered,
                      words=found["words"], broken_rate=found["broken_rate"],
                      equations=found["equations"], unparsed=found["unparsed"], at=now)  # fmt: skip
        score.flags = flags_of(score)
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO kb_test_scores(source_id, chapter, at, made, answered, "
                "words, broken_rate, equations, unparsed) VALUES (?,?,?,?,?,?,?,?,?)",
                (source.id, chapter, now, score.made, answered, score.words, score.broken_rate,
                 score.equations, score.unparsed),
            )  # fmt: skip
        seen_sources.add(source.id)
        done["chapters"] += 1
        done["made"] += score.made
        done["answered"] += answered
        done["flagged"] += bool(score.flags)
    done["sources"] = len(seen_sources)
    return done


def trace_record(done: dict[str, Any], *, entry_point: str = "cli") -> Any:
    """One content-free row per typed run: how many sources, chapters, questions, flags."""
    from vesper.core.enums import Outcome, ResolutionPath, SideEffectLevel
    from vesper.memory.traces import TraceRecord

    return TraceRecord(
        entry_point=entry_point, raw_text="knowledge selftest",
        resolution_path=ResolutionPath.NONE, propensity=1.0, executed="knowledge.selftest",
        side_effect_level=SideEffectLevel.FILESYSTEM_READ,
        params_json={k: done[k] for k in ("sources", "chapters", "made", "answered", "flagged")},
        outcome=Outcome.EXECUTED, latency_ms_total=0,
        decision_detail={"route_reason": "the owner's own command (memory/knowledge/selftest)"},
    )  # fmt: skip


# ------------------------------------------------------------------ reading it back
def scores(store: Any) -> list[Score]:
    """The latest score of every chapter, in the library's order."""
    titles = {s.id: s.title for s in store.sources()}
    found = []
    for row in store.conn.execute(
        "SELECT * FROM kb_test_scores ORDER BY source_id, rowid"
    ).fetchall():
        score = Score(row["source_id"], titles.get(row["source_id"], "?"), row["chapter"],
                      row["made"], row["answered"], words=row["words"],
                      broken_rate=row["broken_rate"], equations=row["equations"],
                      unparsed=row["unparsed"], at=row["at"])  # fmt: skip
        score.flags = flags_of(score)
        found.append(score)
    return found


def caveats(store: Any, passages: Sequence[Any]) -> list[str]:
    """For an answer: each flagged chapter its passages came from, with its score."""
    flagged = {(s.source_id, s.chapter): s for s in scores(store) if s.flags}
    if not flagged:
        return []
    titles = {s.id: s.title for s in store.sources()}
    notes, seen = [], set()
    for passage in passages:
        key = (passage.source_id, chapter_of(passage.header, titles.get(passage.source_id, "")))
        score = flagged.get(key)
        if score is None or key in seen:
            continue
        seen.add(key)
        notes.append(
            f'"{score.title} > {score.chapter}" scored {score.answered} of {score.made} on '
            f"vesper's own tests ({'; '.join(score.flags)}): check what it says there."
        )
    return notes[:2]
