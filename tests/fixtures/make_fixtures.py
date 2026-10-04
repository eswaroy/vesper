"""Regenerate the committed document fixtures. Run from the repository root:

    .venv/Scripts/python.exe tests/fixtures/make_fixtures.py

The fixtures are small, synthetic and deterministic in content. They are committed
because smoke tests must run without building anything first; this script exists so
anyone can see exactly what is in them and rebuild them.
"""

from pathlib import Path

HERE = Path(__file__).parent


def report_docx() -> None:
    import docx

    document = docx.Document()
    document.add_heading("Quarterly report", level=1)
    document.add_paragraph("Revenue grew in every region. The table below lists the totals.")
    table = document.add_table(rows=3, cols=3)
    for row, values in enumerate(
        [("Region", "Q1", "Q2"), ("North", "120", "140"), ("South", "95", "110")]
    ):
        for column, value in enumerate(values):
            table.cell(row, column).text = value
    document.add_paragraph("Prepared for the planning meeting.")
    document.save(HERE / "report.docx")


def three_page_pdf() -> None:
    """Three pages, a ruled table on page 1, and a fillable form field on page 2."""
    import pymupdf

    document = pymupdf.open()
    for number in range(1, 4):
        page = document.new_page(width=595, height=842)
        page.insert_text((72, 72), f"Page {number} of the sample report", fontsize=14)
        page.insert_text((72, 100), "This text layer is what pdf.extract_text reads.", fontsize=11)
        if number == 1:
            left, top, width, height = 72, 140, 150, 24
            rows = [("Region", "Q1", "Q2"), ("North", "120", "140"), ("South", "95", "110")]
            for r, row in enumerate(rows):
                for c, value in enumerate(row):
                    rect = pymupdf.Rect(
                        left + c * width,
                        top + r * height,
                        left + (c + 1) * width,
                        top + (r + 1) * height,
                    )
                    page.draw_rect(rect, color=(0, 0, 0), width=0.8)
                    page.insert_text((rect.x0 + 6, rect.y0 + 16), value, fontsize=10)
        if number == 2:
            widget = pymupdf.Widget()
            widget.field_name = "registration_number"
            widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            widget.field_value = "N12345"
            widget.rect = pymupdf.Rect(72, 140, 300, 164)
            page.add_widget(widget)
    document.save(HERE / "three_page.pdf", garbage=4, deflate=True)
    document.close()


def scanned_pdf() -> None:
    """One page with a drawing and no text layer: what a scan looks like to a text reader."""
    import pymupdf

    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    page.draw_rect(pymupdf.Rect(72, 72, 400, 300), color=(0, 0, 0), fill=(0.8, 0.8, 0.8))
    document.save(HERE / "scanned.pdf", garbage=4, deflate=True)
    document.close()


def notes_md() -> None:
    (HERE / "notes.md").write_text(
        "# Study notes\n\n"
        "Gradient boosting builds trees one after another.\n\n"
        "| Term | Meaning |\n|---|---|\n| Learning rate | Step size |\n| Depth | Tree size |\n",
        encoding="utf-8",
    )


def sheet_csv() -> None:
    (HERE / "sheet.csv").write_text("region,q1,q2\nNorth,120,140\nSouth,95,110\n", encoding="utf-8")


def budget_xlsx() -> None:
    """One sheet, a header row, two costs and a formula: the Excel smoke tests' workbook
    (Phase 6: xlsx.read reads it, xlsx.set_cell edits a scratch copy of it)."""
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Budget"
    for row in (("Item", "Cost"), ("Rent", 1200), ("Food", 300), ("Total", "=SUM(B2:B3)")):
        sheet.append(row)
    workbook.save(HERE / "budget.xlsx")


if __name__ == "__main__":
    report_docx()
    three_page_pdf()
    scanned_pdf()
    notes_md()
    sheet_csv()
    budget_xlsx()
    for path in sorted(HERE.iterdir()):
        if path.suffix != ".py":
            print(f"{path.name}: {path.stat().st_size} bytes")
