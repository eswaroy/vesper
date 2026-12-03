"""Words that ask for an answer computed from a data file (top-tier D2), read by rule.

"Analyse sales.csv and plot monthly totals", "is there a correlation between price and rating in
reviews.tsv", "which 5 products sold the most in sales.csv". The words name a data file
(``datawords``' own file reader: CSV, TSV, JSON Lines, JSON, Parquet) and ask for something
computed: a chart, a total by month, a trend, a correlation, the top N. Words inside a path or a
file name are the path's. What a file holds (its rows, columns, duplicates, personal data) stays
``data.inspect``'s, and so does a bare "analyse sales.csv"; one aggregation W09 computes exactly
("the average of the amount column in orders.csv") stays ``xlsx.analyze``'s; converting,
splitting and the rest stay their own.
"""

import re

from vesper.core import datawords

_COMPUTED = re.compile(
    r"\b(?:plot|chart|graph|visuali[sz]e|histogram|bar\s+chart|line\s+chart|scatter)\b"
    r"|\b(?:average|mean|median|sum|totals?|count\s+(?:of|by|per)|percentiles?|std|variance"
    r"|max(?:imum)?|min(?:imum)?|growth|trend|correlat\w*|distribution|regression|forecast)\b"
    r"|\b(?:per|by|each|every)\s+(?:day|week|month|quarter|year|region|country|category|product"
    r"|customer|user|team|hour)\b|\b(?:daily|weekly|monthly|quarterly|yearly|annual)\b"
    r"|\b(?:top|bottom)\s+\d{1,3}\b|\bwhich\s+\d{1,3}\b|\b(?:most|least|highest|lowest)\b"
    r"|\bgroup(?:ed)?\s+by\b|\bcompare\s+(?:the\s+)?columns?\b|\bpivot\b",
    re.IGNORECASE,
)
_NOT_ANALYSIS = re.compile(r"\b(?:convert|split|merge|join|shuffle|delete|remove|rename|move|"
                           r"copy|upload|download|send|email)\b", re.IGNORECASE)  # fmt: skip
# A path or a file name: its words are its own ("monthly-cost-reports\costs.csv" asks nothing).
_PATHLIKE = re.compile(r"\S*[\\/]\S*|\S+\.[A-Za-z0-9]{1,8}\b")


def _words(text: str) -> str:
    return _PATHLIKE.sub(" ", text)


def analysis_asked(text: str) -> str | None:
    """The words, when they ask for something computed from a named data file; else None (a
    parameter source and an ``intent.needs`` source)."""
    words = _words(text)
    if datawords.dataset_file(text) is None or _NOT_ANALYSIS.search(words):
        return None
    if datawords.convert_to(text) or _COMPUTED.search(words) is None:
        return None
    if _figures(text):  # W09's grammar computes or checks it exactly, with no model
        return None
    return " ".join(text.split())


def _figures(text: str) -> bool:
    """W09's documents-and-figures grammar takes the words (one aggregation, a sum, a report's
    totals against a table): an exact answer beats code a model wrote (invariant 3)."""
    from vesper.core import docwords

    return docwords.parse(text) is not None
