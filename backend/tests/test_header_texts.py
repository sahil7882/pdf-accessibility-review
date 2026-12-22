"""Empty header cells: the reviewer's header text becomes /Alt on the TH."""

from __future__ import annotations

from pathlib import Path

import pikepdf
import pytest

from pdf_accessibility_review.finalize import finalize, read_attestation
from pdf_accessibility_review.header_texts import (
    apply_header_texts,
    empty_header_cells,
    grid_cells,
    header_texts_of,
)
from pdf_accessibility_review.review import attestation


def cell(row, col, text="", header=None, **extra):
    return {"row": row, "col": col, "row_span": 1, "col_span": 1, "bbox": None,
            "header": header, "text": text, **extra}  # fmt: skip


def test_header_texts_and_empty_header_cells():
    table = {
        "type": "Table",
        "cells": [
            cell(0, 0, "", "column", header_text="  Program "),
            cell(0, 1, "", "column"),  # empty, no header text: read as blank
            cell(0, 2, "2026", "column"),
            cell(1, 0, "", None, header_text="ignored: not a header"),
        ],
    }
    assert header_texts_of(table) == {(0, 0): "Program"}
    assert empty_header_cells(table) == 1
    assert attestation({"elements": [table]})["empty_header_cells"] == 1


def _tagged(
    rows: list[list[tuple[str, dict, bool]]], page_count: int = 1
) -> pikepdf.Pdf:
    """A PDF whose structure tree is one Table on page 1: rows of (TH|TD, attributes,
    has content)."""
    pdf = pikepdf.new()
    for _ in range(page_count):
        pdf.add_blank_page()
    page = pdf.pages[0].obj
    root = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructTreeRoot))
    table = pdf.make_indirect(pikepdf.Dictionary(S=pikepdf.Name.Table, Pg=page, P=root))
    trs = []
    for row in rows:
        tr = pdf.make_indirect(pikepdf.Dictionary(S=pikepdf.Name.TR, Pg=page, P=table))
        cells = []
        for kind, attrs, content in row:
            c = pikepdf.Dictionary(S=pikepdf.Name("/" + kind), Pg=page, P=tr)
            if attrs:
                c.A = pikepdf.Dictionary(O=pikepdf.Name.Table, **attrs)
            if content:
                c.K = 0
            cells.append(pdf.make_indirect(c))
        tr.K = pikepdf.Array(cells)
        trs.append(tr)
    table.K = pikepdf.Array(trs)
    root.K = table
    pdf.Root.StructTreeRoot = root
    return pdf


def test_grid_cells_follow_row_and_column_spans():
    pdf = _tagged(
        [
            [("TH", {"RowSpan": 2}, True), ("TH", {"ColSpan": 2}, True)],
            [("TH", {}, True), ("TH", {}, True)],  # placed after the row-spanned cell
            [("TD", {}, True), ("TD", {}, True), ("TD", {}, True)],
        ]
    )
    cells = grid_cells(pdf.Root.StructTreeRoot.K)
    assert sorted(cells) == [(0, 0), (0, 1), (1, 1), (1, 2), (2, 0), (2, 1), (2, 2)]


PART = [
    {"index": 0, "type": "Table", "page": 1, "size": 2, "cols": 2, "continues": False}
]


def test_header_text_goes_on_the_empty_th_only():
    pdf = _tagged(
        [
            [("TH", {}, False), ("TH", {}, True)],
            [("TD", {}, False), ("TD", {}, True)],
        ]
    )
    element = {
        "type": "Table",
        "cells": [
            cell(0, 0, "", "column", header_text="Program"),
            cell(0, 1, "2026", "column", header_text="has text"),
            cell(1, 0, "", "row", header_text="tagged as TD"),
        ],
    }

    result = apply_header_texts(pdf, PART, [element])

    assert result.written == 1
    assert [s.split(": ", 1)[1] for s in result.skipped] == [
        "the header cell has text of its own",
        "tagged as a data cell, not a header",
    ]
    cells = grid_cells(pdf.Root.StructTreeRoot.K)
    assert str(cells[(0, 0)].Alt) == "Program"
    assert "/Alt" not in cells[(0, 1)]


def test_a_continuation_part_skips_its_repeated_header_rows():
    pdf = _tagged([[("TH", {}, False), ("TD", {}, True)]])
    element = {
        "type": "Table",
        "continues": True,
        "repeat_header_rows": 1,  # row 0 is the repeated header, left as an artifact
        "cells": [cell(1, 0, "", "row", header_text="Pools")],
    }

    result = apply_header_texts(pdf, [dict(PART[0], size=1)], [element])

    assert result.written == 1
    assert str(grid_cells(pdf.Root.StructTreeRoot.K)[(0, 0)].Alt) == "Pools"


def test_nothing_is_written_when_the_tables_cannot_be_identified():
    pdf = _tagged([[("TH", {}, False)]])
    element = {"type": "Table", "cells": [cell(0, 0, "", "column", header_text="X")]}
    two_parts = [dict(PART[0]), dict(PART[0], index=1)]

    result = apply_header_texts(pdf, two_parts, [element, element])

    assert result.written == 0 and "could not be identified" in result.skipped[0]
    assert apply_header_texts(pdf, None, [element]).skipped[0].endswith("no table map")


def test_finalize_attests_empty_header_cells(tmp_path):
    from reportlab.pdfgen import canvas

    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    c = canvas.Canvas(str(src))
    c.drawString(72, 700, "Hello")
    c.save()
    review = {
        "elements": 3, "checked": 3, "figures_without_alt": 0,
        "tables_without_headers": 0, "empty_header_cells": 2,
    }  # fmt: skip

    finalize(src, dst, "t", review=review)

    att = read_attestation(dst)
    assert att["EmptyHeaderCells"] == "2"
    assert "2 header cell(s) were left empty" in att["Statement"]


def _writer_available() -> bool:
    from pdf_accessibility_review.writer import WriterNotFound, classpath

    try:
        classpath()
    except WriterNotFound:
        return False
    return True


@pytest.mark.skipif(not _writer_available(), reason="Java writer not built (see gate)")
def test_export_writes_the_header_text_or_a_data_cell(tmp_path):
    from reportlab.pdfgen import canvas

    from pdf_accessibility_review.export import export

    src = tmp_path / "parks.pdf"
    c = canvas.Canvas(str(src), pagesize=(612, 792))
    c.setFont("Helvetica", 11)
    for x, y, t in [(272, 700, "2025"), (372, 700, "2026"), (72, 680, "Parks"),
                    (272, 680, "12"), (372, 680, "14")]:  # fmt: skip
        c.drawString(x, y, t)
    c.showPage()
    c.save()

    def at(r, col, x0, text, header, **extra):
        y = 696 - 20 * r
        return dict(cell(r, col, text, header, **extra), bbox=[x0, y, x0 + 90, y + 16])

    def reviewed(corner: dict) -> dict:
        cells = [corner, at(0, 1, 270, "2025", "column"), at(0, 2, 370, "2026", "column"),
                 at(1, 0, 70, "Parks", "row"), at(1, 1, 270, "12", None),
                 at(1, 2, 370, "14", None)]  # fmt: skip
        return {
            "source": str(src), "title": "Parks", "lang": "en-US", "artifacts": [],
            "elements": [{"type": "Table", "page": 1, "bbox": [70, 670, 470, 715],
                          "rows": 2, "cols": 3, "cells": cells}],
        }  # fmt: skip

    named = export(
        reviewed(at(0, 0, 70, "", "column", header_text="Program")),
        tmp_path / "named.pdf",
    )
    export(reviewed(at(0, 0, 70, "", None)), tmp_path / "data.pdf")
    left = export(reviewed(at(0, 0, 70, "", "column")), tmp_path / "left.pdf")

    def corner(path: Path) -> pikepdf.Dictionary:
        with pikepdf.open(path) as pdf:
            node = pdf.Root.StructTreeRoot
            while node.S != "/Table" if "/S" in node else True:
                node = node.K if not isinstance(node.K, pikepdf.Array) else node.K[0]
            return dict(grid_cells(node)[(0, 0)].items())

    assert named.finalize.header_texts_written == 1
    assert corner(tmp_path / "named.pdf")["/S"] == "/TH"
    assert str(corner(tmp_path / "named.pdf")["/Alt"]) == "Program"
    assert corner(tmp_path / "data.pdf")["/S"] == "/TD"
    assert left.review["empty_header_cells"] == 1
    assert named.review["empty_header_cells"] == 0
