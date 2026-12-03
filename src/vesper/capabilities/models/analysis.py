"""model.write_analysis: Python that answers the owner's words about a data file (top-tier D2).

Row: small generative (code from a description), checked by rule and never trusted: the code runs
only in the Docker sandbox (``code.run_analysis``) after the owner has seen it.

**No model reads the owner's data.** It gets the words, the file's format and its columns as
``data.inspect`` describes them (a name, a kind, how many are filled and distinct: never a value).
The composite keeps a private file's description on this machine's model (a private source's step
runs on the local rung only). The answer must be one Python block that reads ``INPUT``, imports only
the analysis libraries (``analysis_code_is_safe``, repairable) and saves any chart it draws.
"""

import re
from collections.abc import Mapping
from typing import Any

PROMPT_VERSION = "analysis-1"
_BLOCK = re.compile(r"```(?:python|py)?\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
_READERS = {
    "csv": "pd.read_csv(INPUT)",
    "tsv": "pd.read_csv(INPUT, sep='\\t')",
    "jsonl": "pd.read_json(INPUT, lines=True)",
    "json": "pd.read_json(INPUT)",
}
_SYSTEM = """You write one short Python script that answers a question about a data file.
The file's path is in the variable INPUT; read it with {reader}.
You are given the file's columns: a name, a kind and counts. You never see its values.
Use only pandas, numpy, matplotlib and Python's standard library (math, statistics, json, csv,
datetime, collections, itertools, re). There is no network and no other file.
Print the numbers that answer the question, each with a short label. When a chart helps, draw it
with matplotlib and save it with plt.savefig("<a short name>.png"); never call plt.show().
If a column the question needs is not listed, print what is missing instead of guessing.
Reply with the script only, in one ```python block."""


class WriteAnalysis:
    max_tokens = 1200

    def messages(self, params: Mapping[str, Any]) -> list[dict[str, str]]:
        fmt = str(params.get("format") or "csv").lower()
        reader = _READERS.get(fmt, _READERS["csv"])
        columns = "\n".join(f"- {line}" for line in params.get("columns") or [])
        # Stable instructions first and the person's words last, for the providers' caches.
        return [
            {"role": "system", "content": _SYSTEM.format(reader=reader)},
            {"role": "user", "content": f"Format: {fmt}\nColumns:\n{columns}\n\n"
                                        f"Question: {params.get('asked') or ''}"},
        ]  # fmt: skip

    def parse(self, text: str, params: Mapping[str, Any]) -> dict[str, Any]:
        found = _BLOCK.search(text)
        if found is None:
            raise ValueError("the answer holds no ```python block")
        code = found.group(1).strip()
        if not code:
            raise ValueError("the answer's code block is empty")
        return {"code": code}


write_analysis = WriteAnalysis()


def write_egress(asked: str = "", **_: object) -> list[tuple[str, str]]:
    """What leaves, and where: the words, the format and the column descriptions (never a value),
    to the ladder's hosts when the file is NORMAL; a private file's stay on this machine."""
    from vesper.core.model_registry import remote_hosts

    return [("your words, the file's format and its column names and kinds (never a value)",
             ", ".join(remote_hosts()))]  # fmt: skip
