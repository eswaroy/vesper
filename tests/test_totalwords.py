"""W04, F5: the words that ask vesper to total a column of a workbook, read by rules."""

import pytest

from vesper.core.totalwords import asked


@pytest.mark.parametrize(
    ("words", "column"),
    [
        (
            "Prepare this month's Atlas cost report from C:/w/atlas.xlsx: total the amount "
            "column below the data and keep every row as it is.",
            "amount",
        ),
        (
            "Every month I need the Atlas cost total: add up the amount column of atlas.xlsx "
            "under the data and leave every row as it is.",
            "amount",
        ),
        (
            "Make the September cost report from sep.xlsx with a checked total of the amounts.",
            "amounts",
        ),  # fmt: skip
        ("sum the Net Price column in prices.xlsx", "net price"),
        ("total the column headed cost in budget.xlsx", "cost"),
        ("add a total of the hours to timesheet.xlsx", "hours"),
        ("total the column in sales.xlsx", ""),
        ("add up the numbers in sales.xlsx", ""),
        ("put a total under the data in sales.xlsx", ""),
    ],
)
def test_a_total_asked_for_names_its_column_or_none(words, column):
    found = asked(words)
    assert found is not None
    assert found.column == column


@pytest.mark.parametrize(
    "words",
    [
        "write =SUM(C2:C6) in C7 of sales.xlsx",  # a formula and a cell: xlsx.set_cell's
        "put the total in C7 of sales.xlsx",  # a cell named: the person chose it
        "how do I total a column in excel",
        "what is the total of the amount column in sales.xlsx",  # a question, answered by reading
        "convert sales.xlsx to csv",
        "show me the values in A1:C10 of budget.xlsx",
        "the total came to 400 in sales.xlsx",
        "total war is a game",
        "summarize sales.xlsx",
        "find where the total of the amount column of costs.xlsx goes",
        "the total of the amount column is wrong in sales.xlsx",
        "total of the amount column in sales.xlsx",
    ],
)
def test_words_that_do_not_ask_for_a_total_are_not_read_as_one(words):
    assert asked(words) is None
