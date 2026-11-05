"""W09: document and data work, checked against its source. Every file here is synthetic,
made in a temporary folder; every expected number is worked out by hand in the test."""

from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from vesper.capabilities.errors import PreconditionError
from vesper.capabilities.tools import calculate, doccheck, sheets
from vesper.core import calcwords, docread, docwords, tables


@pytest.fixture
def run_folder(tmp_path, monkeypatch):
    folder = tmp_path / "run"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return folder


def _xlsx(path: Path, rows: list[list], title: str = "Sheet1") -> Path:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = title
    for row in rows:
        sheet.append(row)
    book.save(path)
    return path


def _docx(path: Path, parts: list) -> Path:
    import docx

    document = docx.Document()
    for part in parts:
        if isinstance(part, tuple) and part[0] == "h":
            document.add_heading(part[1], level=1)
        elif isinstance(part, list):
            table = document.add_table(rows=len(part), cols=len(part[0]))
            for r, row in enumerate(part):
                for c, value in enumerate(row):
                    table.cell(r, c).text = str(value)
        else:
            document.add_paragraph(part)
    document.save(path)
    return path


# ------------------------------------------------------------------ the words
@pytest.mark.parametrize(
    ("text", "operation", "expected"),
    [
        ("what is (1200 + 350) * 1.18", "expression", "1829"),
        ("12 times 7 plus 3", "expression", "87"),
        ("what's 17.5% of 2,400", "percent_of", "420"),
        ("convert 5 miles to km", "convert", "8.04672"),
        ("how many cm is 3 inches", "convert", "7.62"),
        ("round 2.675 to 2 decimal places", "round", "2.68"),
        ("round 2.665 to 2 decimal places half up", "round", "2.67"),
    ],
)
def test_a_calculation_in_words_is_computed_exactly(text, operation, expected):
    asked = calcwords.asked(text)
    assert asked is not None and asked.operation == operation
    result = calculate.evaluate(**asked.params())
    assert result["result"] == expected


@pytest.mark.parametrize(
    "text",
    [
        "what is 12 apples plus 3",  # words the rules do not know between the numbers
        "how do I calculate 15% of a price",
        "calculate the total in sales.xlsx",
        "what is 2 + 2 in python",
        "meet at 3:30 tomorrow",
        "what is 42",
        "convert 5 dollars to euros",  # currency needs a rate: never a guess
    ],
)
def test_what_is_not_a_calculation_is_left_alone(text):
    asked = calcwords.asked(text)
    if asked is not None:  # read, but refused when computed
        with pytest.raises(PreconditionError):
            calculate.evaluate(**asked.params())


@pytest.mark.parametrize(
    ("text", "capability", "values"),
    [
        (
            "what is the total of amount in sales.xlsx",
            "xlsx.analyze",
            {"operation": "sum", "column": "amount"},
        ),
        (
            "average price by region in sales.csv",
            "xlsx.analyze",
            {"operation": "average", "column": "price", "by": "region"},
        ),
        (
            "how many distinct customers are in orders.xlsx",
            "xlsx.analyze",
            {"operation": "distinct", "column": "customers"},
        ),
        (
            "what is the highest salary in staff.xlsx",
            "xlsx.analyze",
            {"operation": "max", "column": "salary"},
        ),
        (
            "median of the duration column in runs.csv",
            "xlsx.analyze",
            {"operation": "median", "column": "duration"},
        ),
        (
            "what is the total amount by region on the Sales sheet of sales.xlsx",
            "xlsx.analyze",
            {"column": "amount", "by": "region", "sheet": "Sales"},
        ),
        ("what changed between january.xlsx and february.xlsx", "xlsx.reconcile", {"key": ""}),
        ("reconcile ledger.csv with bank.csv by invoice", "xlsx.reconcile", {"key": "invoice"}),
        ("compare plan-v1.docx and plan-v2.docx", "doc.compare", {"asked": "compare"}),
        ("do plan.docx and budget.md contradict each other", "doc.compare", {}),
        ("check the numbers in report.docx against sales.xlsx", "doc.check_report", {}),
        ("do the totals in report.md add up", "doc.check_report", {}),
        ("convert 5 miles to km", "calc.evaluate", {"operation": "convert"}),
    ],
)
def test_the_grammar_names_one_capability_and_its_values(text, capability, values):
    found = docwords.parse(text)
    assert found is not None and found[0] == capability
    assert {k: found[1][k] for k in values} == values


@pytest.mark.parametrize(
    "text",
    [
        "how many rows does sales.csv have",  # data.inspect's question
        "total the amount column in budget.xlsx",  # xlsx.add_total: a total to add
        "add a total under the amount column of budget.xlsx",
        "diff a.txt and b.txt",  # text.diff_and_merge
        "convert report.docx to pdf",
        "how do I sum a column in budget.xlsx",
        "open sales.xlsx",
        "read the cells in budget.xlsx",
        "inspect D:\\data\\train.csv",
        "merge report.docx and notes.docx",
        "what is the total in sales.xlsx",  # which column is the question, never a guess
        "compare these two versions of the script",
        "update the totals in report.docx to match sales.xlsx",  # a change, not a check
        "what is a pivot table",
    ],
)
def test_the_grammar_leaves_others_requests_alone(text):
    assert docwords.parse(text) is None


# ------------------------------------------------------------------ the table reader
def test_every_cell_kind_is_said(tmp_path):
    path = tmp_path / "kinds.xlsx"
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.append(["Item", "Amount"])
    sheet.append(["a", 10])
    sheet.append(["b", "20"])  # a number stored as text
    sheet.append(["c", "#DIV/0!"])
    sheet.append(["d", "=B2*2"])  # written by a program, never calculated
    sheet.append(["e", None])
    sheet.append(["f", "n/a"])
    book.save(path)
    table = tables.read_table(str(path))
    kinds = [cells[1].kind for _, cells in table.rows]
    assert kinds == ["number", "text_number", "error", "uncalculated", "empty", "text"]
    assert [n for n, _ in table.rows] == [2, 3, 4, 5, 6, 7]


def test_rows_below_a_blank_row_are_counted_not_read(tmp_path):
    path = _xlsx(tmp_path / "gap.xlsx", [["A"], [1], [2], [None], [3], [4]])
    table = tables.read_table(str(path))
    assert len(table.rows) == 2 and table.unread_rows == 2


@pytest.mark.parametrize("suffix", [".xlsm", ".xlsb", ".xls", ".xltm"])
def test_macro_and_binary_workbooks_are_refused(tmp_path, suffix):
    path = tmp_path / f"book{suffix}"
    path.write_bytes(b"not read")
    with pytest.raises(tables.TableError, match="macro-enabled"):
        tables.read_table(str(path))


def test_a_csv_column_settles_its_own_decimal_mark(tmp_path):
    path = tmp_path / "eu.csv"
    path.write_text("Item;Price\na;1.234,50\nb;2,25\nc;10\n", encoding="utf-8")
    table = tables.read_table(str(path))
    assert [cells[1].value for _, cells in table.rows] == [
        Decimal("1234.50"),
        Decimal("2.25"),
        Decimal("10"),
    ]


def test_a_csv_column_that_cannot_settle_its_mark_is_a_problem(tmp_path):
    path = tmp_path / "unclear.csv"
    path.write_text('Item,Price\na,"1,234"\nb,"2,500"\n', encoding="utf-8")
    table = tables.read_table(str(path))
    assert table.notes and "Price" in table.notes[0]
    assert all(cells[1].kind == "text_number" for _, cells in table.rows)


def test_a_report_workbook_never_holds_a_formula(tmp_path):
    path = tmp_path / "out.xlsx"
    tables.write_workbook(path, {"S": [['=HYPERLINK("http://x")', "+1+1", "-2", 5]]})
    sheet = openpyxl.load_workbook(path).active
    values = [c.value for c in sheet[1]]
    assert values[0].startswith("'=") and values[1].startswith("'+")
    assert values[2] in (-2, "-2") and values[3] == 5
    assert all(c.data_type != "f" for c in sheet[1])


# ------------------------------------------------------------------ xlsx.analyze
def test_sum_by_group_matches_the_hand_worked_answer(tmp_path, run_folder):
    path = _xlsx(
        tmp_path / "sales.xlsx",
        [
            ["Region", "Amount"],
            ["North", 100.5],
            ["South", 200],
            ["North", 50.25],
            ["South", 1],
        ],
    )
    before = tables.sha256(path)
    result = sheets.analyze(str(path), "sum", "amount", "region")
    assert result["results"][1:] == [["North", "", "150.75", 2], ["South", "", "201", 2]]
    assert result["complete"] is True
    assert result["source"] == {
        "path": str(path),
        "sheet": "Sheet1",
        "sha256": before,
        "unchanged": True,
    }
    assert Path(result["report"]).parent == run_folder and tables.sha256(path) == before


def test_left_out_rows_make_the_answer_partial_and_are_named(tmp_path, run_folder):
    path = _xlsx(
        tmp_path / "messy.xlsx",
        [
            ["Item", "Amount"],
            ["a", 10],
            ["b", "20"],
            ["c", "#REF!"],
            ["d", None],
            ["e", 5],
            [None, None],
            ["f", 1000],
        ],
    )
    result = sheets.analyze(str(path), "sum", "amount")
    assert result["results"][1][2] == "15"
    assert result["complete"] is False
    assert {e["row"]: e["reason"] for e in result["excluded"]} == {
        3: "a number stored as text",
        4: "formula error #REF!",
        5: "empty",
    }
    problems = " ".join(result["problems"])
    assert "below a blank row" in problems and "stored as text" in problems
    assert "Partial" in result["said"]


def test_mixed_units_are_never_added_across(tmp_path, run_folder):
    path = _xlsx(
        tmp_path / "units.xlsx",
        [
            ["Item", "Amount", "Currency"],
            ["a", 10, "USD"],
            ["b", 20, "EUR"],
            ["c", 5, "USD"],
        ],
    )
    result = sheets.analyze(str(path), "sum", "amount")
    assert sorted(r[1:3] for r in result["results"][1:]) == [["EUR", "20"], ["USD", "15"]]
    assert any("mix units" in p for p in result["problems"])


def test_average_median_min_max_count_distinct(tmp_path, run_folder):
    path = _xlsx(tmp_path / "n.xlsx", [["Who", "V"], ["x", 1], ["y", 2], ["x", 4], ["z", 10]])
    got = {
        op: sheets.analyze(str(path), op, "v")["results"][1][2]
        for op in ("average", "median", "min", "max", "count")
    }
    assert got == {"average": "4.25", "median": "3", "min": "1", "max": "10", "count": "4"}
    assert sheets.analyze(str(path), "distinct", "who")["results"][1][2] == "3"


def test_how_many_x_per_group_counts_rows_when_no_column_is_x(tmp_path, run_folder):
    path = _xlsx(tmp_path / "o.xlsx", [["Region", "Amount"], ["N", 1], ["S", 2], ["N", 3]])
    result = sheets.analyze(str(path), "count", "orders", "region")
    assert result["results"][1:] == [["N", "", "2", 2], ["S", "", "1", 1]]


def test_a_column_that_is_not_there_is_a_question(tmp_path, run_folder):
    path = _xlsx(tmp_path / "q.xlsx", [["Amount (USD)", "Amount (EUR)"], [1, 2]])
    with pytest.raises(PreconditionError, match="say which"):
        sheets.analyze(str(path), "sum", "amount")
    with pytest.raises(PreconditionError, match="no column headed"):
        sheets.analyze(str(path), "sum", "price")


# ------------------------------------------------------------------ xlsx.reconcile
def test_two_versions_reconciled_row_by_row(tmp_path, run_folder):
    january = _xlsx(
        tmp_path / "january.xlsx",
        [
            ["Invoice", "Customer", "Amount"],
            [1001, "Acme", 100],
            [1002, "Bolt", 250],
            [1003, "Core", 75],
        ],
    )
    february = tmp_path / "february.csv"
    february.write_text(
        "Invoice,Customer,Amount,Status\n1001,Acme,100,paid\n1002,Bolt,300,due\n1004,Dart,40,due\n",
        encoding="utf-8",
    )
    result = sheets.reconcile(str(january), str(february))
    assert result["key"] == "Invoice" and result["matched"] == 2
    assert result["only_left"] == ["1003"] and result["only_right"] == ["1004"]
    assert result["changes"] == [["1002", "Amount", 250, 300, 3, 3]]
    assert result["columns_added"] == ["Status"] and result["columns_removed"] == []
    assert ["Amount", "425", "440", "15"] in result["totals"]
    assert all(s["unchanged"] for s in result["sources"])


def test_duplicate_keys_are_named_not_matched(tmp_path, run_folder):
    a = _xlsx(tmp_path / "a.xlsx", [["Id", "V"], ["x", 1], ["x", 2], ["y", 3]])
    b = _xlsx(tmp_path / "b.xlsx", [["Id", "V"], ["x", 1], ["y", 3]])
    result = sheets.reconcile(str(a), str(b), key="id")
    assert result["matched"] == 1 and result["complete"] is False
    assert "appear more than once" in result["problems"][0]


def test_no_obvious_key_is_a_question(tmp_path, run_folder):
    a = _xlsx(tmp_path / "a.xlsx", [["Name", "V"], ["x", 1], ["x", 1], ["y", 2]])
    b = _xlsx(tmp_path / "b.xlsx", [["Name", "V"], ["x", 1], ["y", 2], ["y", 2]])
    with pytest.raises(PreconditionError, match="which column identifies a row"):
        sheets.reconcile(str(a), str(b))


# ------------------------------------------------------------------ documents
def test_a_word_document_is_read_by_its_headings_and_tables(tmp_path):
    path = _docx(
        tmp_path / "r.docx",
        [
            "Opening words.",
            ("h", "Revenue"),
            "Revenue was 4,500.",
            [["A", "B"], ["1", "2"]],
            ("h", "Costs"),
            "Costs were 1,200.",
        ],
    )
    document = docread.read_document(str(path))
    assert [s.title for s in document.sections] == ["(opening)", "Revenue", "Costs"]
    assert document.sections[1].tables == [[["A", "B"], ["1", "2"]]]


def test_a_macro_document_is_refused(tmp_path):
    path = tmp_path / "x.docm"
    path.write_bytes(b"x")
    with pytest.raises(docread.DocumentError, match="macro-enabled"):
        docread.read_document(str(path))


def test_labelled_figures_are_read_with_their_rounding():
    found = {
        s.label: s
        for s in docread.statements(
            "Total revenue was $1.2 million. Headcount: 42. Our margin is 12.5%. "
            "Growth was 45 percent."
        )
    }
    assert found["revenue"].value == Decimal("1200000") and found["revenue"].total
    assert found["revenue"].tolerance == Decimal("50000")
    assert found["headcount"].value == 42 and found["headcount"].shown == "42"
    assert found["margin"].value == Decimal("0.125") and found["margin"].percent
    assert found["growth"].value == Decimal("0.45")


def test_two_documents_compared_with_citations(tmp_path):
    first = tmp_path / "plan-v1.md"
    first.write_text(
        "# Budget\nRevenue was 4.2 million. Staff: 12.\n\n# Risks\nSupply is late.\n\n"
        "# Timeline\nLaunch in May.\n",
        encoding="utf-8",
    )
    second = tmp_path / "plan-v2.md"
    second.write_text(
        "# Budget\nRevenue was 3.9 million. Staff: 12.\n\n# Risks\nSupply is late. "
        "Hiring is slow.\n\n# Owners\nTBD\n",
        encoding="utf-8",
    )
    result = doccheck.compare(str(first), str(second))
    kinds = {(f[0], f[1]) for f in result["findings"][1:]}
    assert ("changed", "§ Risks") in kinds and ("only in plan-v1.md", "§ Timeline") in kinds
    assert ("only in plan-v2.md", "§ Owners") in kinds
    assert result["contradictions"] == [
        ["revenue", "4.2 million", "§ Budget", "3.9 million", "§ Budget"]
    ]
    assert result["placeholders"] == [["plan-v2.md", "§ Owners", "TBD"]]
    assert all(s["unchanged"] for s in result["sources"]) and not result["identical"]


def test_figures_within_their_written_rounding_do_not_contradict(tmp_path):
    first = tmp_path / "a.md"
    first.write_text("# S\nRevenue was 4.2 million.\n", encoding="utf-8")
    second = tmp_path / "b.md"
    second.write_text("# S\nRevenue was 4,215,000.\n", encoding="utf-8")
    assert doccheck.compare(str(first), str(second))["contradictions"] == []


def test_a_report_whose_totals_add_up_and_one_that_does_not(tmp_path):
    good = _docx(
        tmp_path / "good.docx",
        [
            ("h", "Sales"),
            "Total revenue was 600.",
            [
                ["Region", "Revenue", "Share"],
                ["North", "400", "66.7%"],
                ["South", "200", "33.3%"],
                ["Total", "600", "100%"],
            ],
        ],
    )
    result = doccheck.check_report(str(good))
    assert result["disagree"] == 0 and result["checked"] == 3  # the total, the shares, the text
    bad = _docx(
        tmp_path / "bad.docx",
        [
            ("h", "Sales"),
            "Total revenue was 650.",
            [
                ["Region", "Revenue", "Share"],
                ["North", "400", "60%"],
                ["South", "200", "30%"],
                ["Total", "610", "90%"],
            ],
        ],
    )
    result = doccheck.check_report(str(bad))
    wrong = {(f[0], f[3]) for f in result["findings"][1:] if f[4] == "disagrees"}
    assert ("total row", "600") in wrong and ("shares add to 100%", "90%") in wrong
    assert ("text against the table's total", "610") in wrong


def test_a_report_checked_against_its_source_data(tmp_path):
    data = tmp_path / "sales.csv"
    data.write_text("Invoice,Revenue\n1,100\n2,250.5\n3,49.5\n", encoding="utf-8")
    report = tmp_path / "report.md"
    report.write_text(
        "# Summary\nTotal revenue was 400. Average revenue was 140. Records: 3.\n",
        encoding="utf-8",
    )
    result = doccheck.check_report(str(data), str(report))  # named the other way round
    by = {f[0]: (f[3], f[4]) for f in result["findings"][1:]}
    assert by["total against sales.csv"] == ("400", "agrees")
    assert by["average against sales.csv"] == ("133.333333333333", "disagrees")
    assert by["row count against the source"] == ("3", "agrees")
    assert all(s["unchanged"] for s in result["sources"])


def test_pictures_and_unmatched_figures_are_said_not_checked(tmp_path):
    report = tmp_path / "r.md"
    report.write_text("# A\nHeadcount: 42.\n\n![chart](chart.png)\n", encoding="utf-8")
    result = doccheck.check_report(str(report))
    assert result["checked"] == 0 and result["complete"] is False
    assert any("picture" in n for n in result["not_checked"])
    assert any("Headcount" in n for n in result["not_checked"])


def test_a_csv_cell_starting_with_equals_is_data_never_a_formula(tmp_path):
    path = tmp_path / "names.csv"
    path.write_text('Name\n"=1+1"\nplain\n', encoding="utf-8")
    table = tables.read_table(str(path))
    assert [cells[0].kind for _, cells in table.rows] == ["text", "text"]


@pytest.mark.parametrize(
    "text",
    [
        "find where the total of the amount column of costs.xlsx goes",  # xlsx.locate_total's
        "what is the total amount in sales.xlsx where region is north",  # a filter: not read
        "what is the total amount in sales.xlsx excluding refunds",
    ],
)
def test_a_place_or_a_filter_is_never_read_as_a_whole_column(text):
    assert docwords.parse(text) is None


def test_number_keys_match_whatever_their_storage(tmp_path, run_folder):
    a = _xlsx(tmp_path / "a.xlsx", [["Invoice", "V"], [1001.0, 5], [1002, 6]])
    b = tmp_path / "b.csv"
    b.write_text("Invoice,V\n1001,5\n1002,7\n", encoding="utf-8")
    result = sheets.reconcile(str(a), str(b))
    assert result["matched"] == 2 and result["changes"] == [["1002", "V", 6, 7, 3, 3]]
