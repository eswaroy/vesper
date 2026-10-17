"""``data.inspect``: what a dataset file holds, read on this machine (2026-10-17, feature 8 of the
engineer features; documents/engineer-features.md section 8). Also the readers and writers the
dataset ACTIONs share (``capabilities/actions/datasets.py``).

**Formats**: CSV and TSV (the first row names the columns), JSON Lines (``.jsonl``, ``.ndjson``:
one object a line), JSON (an array of objects, or an object holding one such array), and Parquet
when ``pyarrow`` is installed (the optional group ``data``; without it Parquet is refused and the
command that adds it said).

**What it says**: rows and columns (each column's types, how many rows fill it, distinct values,
the length of its text), exact duplicate rows, lines that are not a row, the tokens (with a model's
own ``tokenizer.json`` found on this machine when the words name one, else about four characters a
token, said as an estimate), and personal data **by kind and count, never a value** (the egress
gate's own rules over each row's text: emails, phone numbers, cards, keys, personal matters).
Nothing leaves the machine and no model reads the rows.
"""

import csv
import hashlib
import json
import math
import random
import re
import statistics
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vesper.capabilities.errors import PreconditionError
from vesper.core.datawords import ASKS_PERSONAL

FORMATS = {".csv": "csv", ".tsv": "tsv", ".jsonl": "jsonl", ".ndjson": "jsonl", ".json": "json",
           ".parquet": "parquet"}  # fmt: skip
EXTENSIONS = {"csv": ".csv", "tsv": ".tsv", "jsonl": ".jsonl", "json": ".json",
              "parquet": ".parquet"}  # fmt: skip
MAX_BYTES = 1024**3  # read at most 1 GB
MAX_JSON_BYTES = 200 * 1024**2  # a whole-JSON file is parsed at once: at most 200 MB
# Personal data is looked for in a sample spread over the whole file (seeded: the same file gives
# the same answer), every row when there are fewer, and in more when the words ask about it. The
# gate's rules cost about 0.5 ms a row on battery (measured: the first 20,000 rows of a 50,300-row
# file took 10 s of a 13 s inspection, and never saw the rest of the file).
SCAN_ROWS = 2_000
SCAN_ROWS_ASKED = 50_000
SCAN_SEED = 1017
DUPLICATE_ROWS = 2_000_000  # duplicates are counted over the first rows
TOKEN_ROWS = 200_000  # tokens are counted row by row in the first rows, the rest by the average
DISTINCT_CAP = 10_000
CHARS_PER_TOKEN = 4.0
NOT_GENERATIVE = ("embed", "rerank", "pii", "docling", "minicheck", "whisper", "wakeword", "tts",
                  "kokoro", "parakeet", "bge", "gliner")  # fmt: skip
PARQUET_HINT = ("Parquet needs pyarrow: add it to vesper's own environment with "
                ".venv/Scripts/python.exe -m pip install -e .[data]")  # fmt: skip


# ------------------------------------------------------------------ reading rows
def format_of(path: Path) -> str:
    fmt = FORMATS.get(path.suffix.lower())
    if fmt is None:
        known = ", ".join(sorted(FORMATS))
        raise PreconditionError(f"{path.name} is not a dataset file vesper reads ({known})")
    return fmt


def _checked(path_text: str) -> tuple[Path, str]:
    path = Path(path_text)
    if not path.is_absolute() or not path.is_file():
        raise PreconditionError(f"{path_text} is not a file written out in full")
    fmt = format_of(path)
    size = path.stat().st_size
    if size > MAX_BYTES:
        raise PreconditionError(
            f"{path.name} is {size / 1024**3:.1f} GB; vesper reads at most 1 GB"
        )
    if fmt == "json" and size > MAX_JSON_BYTES:
        raise PreconditionError(f"{path.name} is one JSON document of {size / 1024**2:.0f} MB; "
                                "at most 200 MB is read at once (JSON Lines has no limit "
                                "but 1 GB)")  # fmt: skip
    return path, fmt


@dataclass(slots=True)
class Reading:
    """What reading a file met besides its rows."""

    bad_lines: int = 0  # JSON Lines that are not an object
    blank_lines: int = 0
    columns: list[str] = field(default_factory=list)  # CSV/TSV header order


def read_rows(path: Path, fmt: str, reading: Reading | None = None) -> Iterator[dict[str, Any]]:
    """Every row of the file as a dict, in order. Bad lines are counted, never raised."""
    reading = reading if reading is not None else Reading()
    if fmt in ("csv", "tsv"):
        csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t" if fmt == "tsv" else ",")
            reading.columns = list(reader.fieldnames or [])
            for row in reader:
                yield {str(k): ("" if v is None else v) for k, v in row.items() if k is not None}
    elif fmt == "jsonl":
        with path.open(encoding="utf-8-sig") as handle:
            for line in handle:
                if not line.strip():
                    reading.blank_lines += 1
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    reading.bad_lines += 1
                    continue
                if isinstance(row, dict):
                    yield row
                else:
                    reading.bad_lines += 1
    elif fmt == "json":
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError:
            raise PreconditionError(f"{path.name} is not JSON") from None
        rows = _rows_in(data)
        if rows is None:
            raise PreconditionError(f"{path.name} holds no array of objects")
        for row in rows:
            if isinstance(row, dict):
                yield row
            else:
                reading.bad_lines += 1
    else:
        yield from _parquet_rows(path)


def _rows_in(data: Any) -> list[Any] | None:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for value in data.values():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return value
    return None


def _parquet_rows(path: Path) -> Iterator[dict[str, Any]]:
    try:
        import pyarrow.parquet as pq  # noqa: PLC0415 - optional, only for Parquet
    except ImportError:
        raise PreconditionError(PARQUET_HINT) from None
    for batch in pq.ParquetFile(path).iter_batches(batch_size=10_000):
        yield from batch.to_pylist()


def row_key(row: dict[str, Any]) -> bytes:
    """A row's identity, whatever its key order: what duplicates and splits are decided by."""
    text = json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.blake2b(text.encode("utf-8"), digest_size=16).digest()


def strings(value: Any, depth: int = 0) -> Iterator[str]:
    """Every piece of text in a value, nested lists and objects included (a chat's messages)."""
    if isinstance(value, str):
        if value:
            yield value
    elif depth < 6 and isinstance(value, dict):
        for item in value.values():
            yield from strings(item, depth + 1)
    elif depth < 6 and isinstance(value, list):
        for item in value:
            yield from strings(item, depth + 1)


# ------------------------------------------------------------------ tokenizers on this machine
def tokenizer_roots() -> list[Path]:
    """Where model folders with a ``tokenizer.json`` are looked for (tests replace this)."""
    from vesper.core.paths import home, tools_dir

    return [home() / "models", tools_dir() / "models", tools_dir() / "models" / "hf"]


def local_tokenizers() -> dict[str, Path]:
    """Every model folder on this machine holding a tokenizer.json: {folder name: its path}."""
    found: dict[str, Path] = {}
    for root in tokenizer_roots():
        if not root.is_dir():
            continue
        for folder in sorted(root.iterdir()):
            if not folder.is_dir():
                continue
            direct = folder / "tokenizer.json"
            if direct.is_file():
                found.setdefault(folder.name, direct)
                continue
            for nested in sorted(folder.glob("*/tokenizer.json")):  # hf/<owner>__<name>/<commit>
                found.setdefault(folder.name, nested)
                break
    return found


def find_tokenizer(words: str) -> tuple[str, Path] | None:
    """The local tokenizer the words name ("qwen3.5", "gemma"): every word in the folder's name;
    a generative model's preferred over an embedder's. None when none matches."""
    wanted = [w for w in re.split(r"[\s_]+", words.lower().strip()) if w]
    if not wanted:
        return None
    matches = [(name, path) for name, path in local_tokenizers().items()
               if all(w in name.lower() for w in wanted)]  # fmt: skip
    matches.sort(key=lambda item: (any(n in item[0].lower() for n in NOT_GENERATIVE), item[0]))
    return matches[0] if matches else None


def _load_tokenizer(path: Path) -> Any:
    from tokenizers import Tokenizer

    return Tokenizer.from_file(str(path))


# ------------------------------------------------------------------ inspecting
@dataclass(slots=True)
class _Column:
    types: Counter = field(default_factory=Counter)
    filled: int = 0
    empty: int = 0
    distinct: set = field(default_factory=set)
    capped: bool = False
    chars: int = 0
    longest: int = 0

    def add(self, value: Any) -> None:
        kind = _kind(value)
        self.types[kind] += 1
        if value is None or value == "":
            self.empty += 1
            return
        self.filled += 1
        if not self.capped:
            marker = value if isinstance(value, (str, int, float, bool)) else json.dumps(
                value, sort_keys=True, default=str)  # fmt: skip
            self.distinct.add(marker)
            if len(self.distinct) >= DISTINCT_CAP:
                self.capped = True
        if isinstance(value, str):
            self.chars += len(value)
            self.longest = max(self.longest, len(value))

    def said(self, name: str, rows: int) -> str:
        kinds = "/".join(k for k, _ in self.types.most_common() if k != "empty") or "empty"
        distinct = f"{DISTINCT_CAP:,}+" if self.capped else f"{len(self.distinct):,}"
        text = f"{name}: {kinds}, {self.filled:,} of {rows:,} filled, {distinct} distinct"
        if self.types.get("text"):
            text += f", text up to {self.longest:,} characters"
        return text


def _kind(value: Any) -> str:
    if value is None or value == "":
        return "empty"
    if isinstance(value, bool):
        return "true/false"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "text"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def inspect(path: str = "", asked: str = "", tokenizer: str = "") -> dict[str, Any]:
    """What the dataset at ``path`` holds (see the module's docstring)."""
    from vesper.safety.redaction import Redactor
    from vesper.safety.sensitivity import EgressGate

    where, fmt = _checked(path)
    reading = Reading()
    columns: dict[str, _Column] = {}
    rows = duplicates = empty = 0
    seen: set[bytes] = set()
    gate = EgressGate(Redactor())
    personal: Counter = Counter()
    personal_rows = with_text = 0
    limit = SCAN_ROWS_ASKED if ASKS_PERSONAL.search(asked or "") else SCAN_ROWS  # core/datawords
    sample: list[str] = []
    draw = random.Random(SCAN_SEED)  # noqa: S311 - which rows are sampled, never a secret
    texts: list[str] = []
    counts: list[int] = []
    counter, counted_with = _token_counter(tokenizer)
    chars_counted = chars_rest = 0
    for row in read_rows(where, fmt, reading):
        rows += 1
        if not any(v not in (None, "") for v in row.values()):
            empty += 1
        for name, value in row.items():
            column = columns.get(label := str(name))
            if column is None:  # never setdefault: it would build a column for every value
                column = columns[label] = _Column()
            column.add(value)
        if rows <= DUPLICATE_ROWS:
            key = row_key(row)
            if key in seen:
                duplicates += 1
            else:
                seen.add(key)
        text = "\n".join(strings(row))
        if text:  # a uniform sample of the rows with text (Algorithm R, seeded)
            with_text += 1
            if len(sample) < limit:
                sample.append(text)
            else:
                slot = draw.randrange(with_text)
                if slot < limit:
                    sample[slot] = text
        if rows <= TOKEN_ROWS:
            texts.append(text)
            chars_counted += len(text)
            if len(texts) >= 1000:
                counts.extend(counter(texts))
                texts.clear()
        else:
            chars_rest += len(text)
    if texts:
        counts.extend(counter(texts))
    for text in sample:
        kinds = gate.classify(text).kinds
        if kinds:
            personal_rows += 1
            personal.update(set(kinds))
    for name in reading.columns:  # a CSV column that is empty in every row still exists
        columns.setdefault(name, _Column())
    tokens = _token_summary(counts, chars_counted, chars_rest, counted_with)
    listed = [column.said(name, rows) for name, column in columns.items()]
    kinds_said = [f"{kind} in {count:,} row{'s' if count != 1 else ''}"
                  for kind, count in personal.most_common()]  # fmt: skip
    said = (f"{where.name}: {rows:,} row{'s' if rows != 1 else ''}, {len(columns)} column"
            f"{'s' if len(columns) != 1 else ''}")  # fmt: skip
    if duplicates:
        said += f"; {duplicates:,} exact duplicate{'s' if duplicates != 1 else ''}"
    if reading.bad_lines:
        said += f"; {reading.bad_lines:,} line{'s' if reading.bad_lines != 1 else ''} not a row"
    if rows:
        said += f"; {tokens['said']}"
    scanned = len(sample)
    looked = (f"{scanned:,} rows" if scanned == with_text
              else f"{scanned:,} rows sampled across the file")  # fmt: skip
    if personal_rows:
        said += (f"; personal data in {personal_rows:,} of {looked} "
                 f"({', '.join(f'{k} {n}' for k, n in personal.most_common(4))})")  # fmt: skip
    elif scanned:
        said += f"; no personal data found in {'the ' if scanned < with_text else ''}{looked}"
    return {"path": str(where), "format": fmt, "rows": rows, "columns": listed,
            "duplicates": duplicates, "duplicates_checked": min(rows, DUPLICATE_ROWS),
            "empty_rows": empty, "bad_lines": reading.bad_lines, "tokens": tokens,
            "personal": kinds_said, "personal_rows": personal_rows, "scanned_rows": scanned,
            "said": said + "."}  # fmt: skip


def _token_counter(words: str) -> tuple[Any, str]:
    """(count(texts) -> token counts, how they were counted)."""
    if words:
        found = find_tokenizer(words)
        if found is not None:
            name, path = found
            try:
                tokenizer = _load_tokenizer(path)
            except Exception:  # noqa: BLE001 - an unreadable tokenizer: the estimate, said so
                return _estimate, (
                    f"about {CHARS_PER_TOKEN:.0f} characters a token ({name}'s tokenizer "
                    "could not be read)"
                )
            return (lambda texts: [len(e.ids) for e in tokenizer.encode_batch(texts)],
                    f"with {name}'s tokenizer")  # fmt: skip
        return (
            _estimate,
            f"about {CHARS_PER_TOKEN:.0f} characters a token (no tokenizer for "
            f"{words} on this machine)",
        )
    return _estimate, f"about {CHARS_PER_TOKEN:.0f} characters a token"


def _estimate(texts: list[str]) -> list[int]:
    return [math.ceil(len(text) / CHARS_PER_TOKEN) for text in texts]


def _token_summary(counts: list[int], chars_counted: int, chars_rest: int,
                   how: str) -> dict[str, Any]:  # fmt: skip
    """Rows past TOKEN_ROWS are not tokenized: their text is counted at the counted rows' own
    tokens per character, and the total said as "about"."""
    if not counts:
        return {"total": 0, "how": how, "said": "no text to count"}
    ordered = sorted(counts)
    counted = sum(counts)
    rest = 0
    if chars_rest:
        rest = round(chars_rest * counted / chars_counted) if chars_counted else round(
            chars_rest / CHARS_PER_TOKEN)  # fmt: skip
    total = counted + rest
    p95 = ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))]
    over = {limit: sum(1 for c in counts if c > limit) for limit in (2048, 4096, 8192)}
    exact = how.startswith("with ") and not rest
    said = (f"{'' if exact else 'about '}{_short(total)} tokens ({how}), p95 {p95:,} a row"
            + (f", {over[2048]:,} over 2,048" if over[2048] else ""))  # fmt: skip
    return {"total": total, "mean": round(statistics.fmean(counts), 1),
            "p50": ordered[len(ordered) // 2], "p95": p95, "max": ordered[-1],
            "over_2048": over[2048], "over_4096": over[4096], "over_8192": over[8192],
            "rows_counted": len(counts), "how": how, "said": said}  # fmt: skip


def _short(number: int) -> str:
    if number >= 1_000_000:
        return f"{number / 1_000_000:.1f}M"
    if number >= 10_000:
        return f"{number / 1_000:.0f}K"
    return f"{number:,}"
