"""Words that ask for an answer computed from a data file (top-tier D2), read by rule."""

import pytest

from vesper.core import analysiswords as aw
from vesper.core import datawords


@pytest.mark.parametrize("words", [
    r"analyse D:\data\sales.csv and plot monthly totals",
    "plot the monthly revenue in sales.csv",
    "make a chart of signups per week from users.jsonl",
    "which 5 products sold the most in sales.csv",
    "is there a correlation between price and rating in reviews.tsv",
    "show the trend of daily active users in metrics.json",
    "plot the median latency by region in latency.csv",
])  # fmt: skip
def test_a_computed_answer_from_a_data_file_is_asked_for(words):
    assert aw.analysis_asked(words)


@pytest.mark.parametrize("words", [
    "analyse sales.csv",  # the file's shape: data.inspect's
    "how many rows are in sales.csv",
    "inspect leads.csv for personal data",
    "convert sales.csv to parquet",
    "split sales.csv 80/20",
    "plot a sine wave",  # no file
    "what is the average height of a giraffe",
    "summarize report.pdf",
    # words inside a path are the path's, never the request's (lpt-03, lpt-04: golden v98)
    r"inspect D:\work\finance\monthly-cost-reports\raw\atlas-costs-2026-09.csv",
    r"profile D:\data\top-10-trend\pairs.jsonl",
    "inspect weekly_totals.csv",
])  # fmt: skip
def test_other_requests_are_not(words):
    assert aw.analysis_asked(words) is None


@pytest.mark.parametrize("words", [
    "what is the average order value in orders.csv",
    "what is the median latency by region in latency.csv",
    "check the totals in quarterly.docx against ledger.csv",
])  # fmt: skip
def test_what_w09_computes_exactly_stays_w09s(words):
    from vesper.core import docwords

    assert docwords.parse(words) is not None
    assert aw.analysis_asked(words) is None  # exact, no model: invariant 3


def test_inspect_steps_aside_for_a_computed_answer():
    assert datawords.inspect_asked("analyse sales.csv") is not None
    assert datawords.inspect_asked("analyse sales.csv and plot monthly totals") is None
