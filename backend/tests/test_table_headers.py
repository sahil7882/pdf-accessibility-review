"""Headers and IDs for complex tables: which header cells each cell gets, which tables count as
complex, the IDTree, and a table through the writer."""

import pikepdf
import pytest

from pdf_accessibility_review.header_texts import grid_cells
from pdf_accessibility_review.table_headers import link_headers

N = pikepdf.Name


def _table(pdf, rows):
    """A Document holding one Table. `rows`: per row a list of cells (kind, text, scope, rowspan,
    colspan), kind "TH" or "TD"; each cell's text is kept as /T for the checks."""
    root = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructTreeRoot))
    doc = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.Document, P=root))
    root.K = doc
    table = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.Table, P=doc))
    doc.K = pikepdf.Array([table])
    trs = []
    for row in rows:
        tr = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.TR, P=table))
        cells = []
        for kind, text, scope, rs, cs in row:
            a = pikepdf.Dictionary(O=N.Table)
            if scope:
                a.Scope = N("/" + scope)
            if rs > 1:
                a.RowSpan = rs
            if cs > 1:
                a.ColSpan = cs
            cell = pikepdf.Dictionary(Type=N.StructElem, S=N("/" + kind), P=tr, T=text)
            if len(a) > 1:
                cell.A = a
            cells.append(pdf.make_indirect(cell))
        tr.K = pikepdf.Array(cells)
        trs.append(tr)
    table.K = pikepdf.Array(trs)
    pdf.Root.StructTreeRoot = root
    return root, table


def th(text, scope=None, rs=1, cs=1):
    return ("TH", text, scope, rs, cs)


def td(text):
    return ("TD", text, None, 1, 1)


def headers(pdf, table):
    """Each cell's text -> the texts of the header cells its Headers attribute names."""
    root = pdf.Root.StructTreeRoot
    ids = (
        {str(k): v for k, v in pikepdf.NameTree(root.IDTree).items()}
        if "/IDTree" in root
        else {}
    )
    out = {}
    for cell in grid_cells(table).values():
        a = cell.get("/A")
        named = []
        for d in a if isinstance(a, pikepdf.Array) else [a]:
            if isinstance(d, pikepdf.Dictionary) and "/Headers" in d:
                named = [str(ids[str(h)].T) for h in d.Headers]
        if named:
            out[str(cell.T)] = named
    return out


BUDGET = [
    [th("Program", "Both", rs=2), th("Budget", "Column", cs=2)],
    [th("2026", "Column"), th("2027", "Column")],
    [th("Parks", "Row"), td("1.2"), td("1.3")],
    [th("Trees", "Row"), td("0.3"), td("0.4")],
]


def test_a_value_under_a_spanning_header_gets_both_header_rows_and_its_row_header():
    pdf = pikepdf.new()
    root, table = _table(pdf, BUDGET)
    result = link_headers(pdf)
    assert result.linked == ["table 1: 8 cells linked to their 6 header cells"]
    assert headers(pdf, table) == {
        "2026": ["Budget"],
        "2027": ["Budget"],
        "Parks": ["Program"],
        "Trees": ["Program"],
        "1.2": ["Budget", "2026", "Parks"],
        "1.3": ["Budget", "2027", "Parks"],
        "0.3": ["Budget", "2026", "Trees"],
        "0.4": ["Budget", "2027", "Trees"],
    }  # the corner heads both ways and gets nothing
    assert len(dict(pikepdf.NameTree(root.IDTree).items())) == 6 == result.ids
    scopes = [str(c.A.Scope) for c in grid_cells(table).values() if c.S == "/TH"]
    assert scopes[:2] == ["/Both", "/Column"]  # Scope stays as written


def test_a_simple_table_is_left_to_its_scopes():
    pdf = pikepdf.new()
    root, table = _table(pdf, [
        [th("Name", "Column"), th("Year", "Column")],
        [td("Ada"), td("1843")],
        [td("Alan"), td("1936")],
    ])  # fmt: skip
    assert link_headers(pdf).linked == []
    assert "/IDTree" not in root and headers(pdf, table) == {}


def test_a_header_column_beside_one_header_row_is_simple():
    pdf = pikepdf.new()
    _table(pdf, [
        [th("", "Both"), th("2026", "Column")],
        [th("Parks", "Row"), td("1.2")],
    ])  # fmt: skip
    assert link_headers(pdf).linked == []


def test_two_header_rows_without_spans_are_complex():
    pdf = pikepdf.new()
    _, table = _table(pdf, [
        [th("Spring", "Column"), th("Spring", "Column")],
        [th("Min", "Column"), th("Max", "Column")],
        [td("3"), td("9")],
    ])  # fmt: skip
    link_headers(pdf)
    assert headers(pdf, table)["9"] == ["Spring", "Max"]


def test_a_header_row_in_the_middle_heads_the_rows_below_it():
    pdf = pikepdf.new()
    _, table = _table(pdf, [
        [th("Unit 1", "Column", cs=2)],
        [td("a"), td("b")],
        [th("Unit 2", "Column", cs=2)],
        [td("c"), td("d")],
    ])  # fmt: skip
    link_headers(pdf)
    got = headers(pdf, table)
    assert got["b"] == ["Unit 1"] and got["d"] == ["Unit 2"]  # the nearest run only


def test_ids_already_in_the_document_are_kept_and_never_reused():
    pdf = pikepdf.new()
    root, table = _table(pdf, BUDGET)
    taken = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.P))
    tree = pikepdf.NameTree.new(pdf)
    tree["th1"] = taken
    root.IDTree = tree.obj
    budget = next(c for c in grid_cells(table).values() if str(c.T) == "Budget")
    budget.ID = pikepdf.String("budget-head")
    link_headers(pdf)
    names = dict(pikepdf.NameTree(root.IDTree).items())
    assert names["th1"].objgen == taken.objgen
    assert names["budget-head"].objgen == budget.objgen
    assert headers(pdf, table)["1.2"] == ["Budget", "2026", "Parks"]


def _writer_available() -> bool:
    from pdf_accessibility_review.writer import WriterNotFound, classpath

    try:
        classpath()
    except WriterNotFound:
        return False
    return True


def test_a_complex_table_through_the_writer(tmp_path):
    from reportlab.pdfgen import canvas

    from pdf_accessibility_review.checks import fidelity, structure_tree
    from pdf_accessibility_review.export import export

    if not _writer_available():
        pytest.skip("Java writer not built (see gate)")
    src = tmp_path / "budget.pdf"
    c = canvas.Canvas(str(src), pagesize=(612, 792))
    c.setFont("Helvetica", 11)
    text = {(0, 0): "Program", (0, 1): "Budget", (1, 1): "2026", (1, 2): "2027",
            (2, 0): "Parks", (2, 1): "1.2", (2, 2): "1.3"}  # fmt: skip
    for (r, col), t in text.items():
        c.drawString(80 + 120 * col, 700 - 20 * r, t)
    c.showPage()
    c.save()

    def cell(r, col, t, header=None, rs=1, cs=1):
        return {"row": r, "col": col, "row_span": rs, "col_span": cs, "header": header,
                "text": t, "bbox": [75 + 120 * col, 696 - 20 * (r + rs - 1),
                                    75 + 120 * (col + cs), 712 - 20 * r]}  # fmt: skip

    table = {"type": "Table", "page": 1, "bbox": [75, 656, 435, 712], "rows": 3, "cols": 3,
             "cells": [cell(0, 0, "Program", "column", rs=2), cell(0, 1, "Budget", "column", cs=2),
                       cell(1, 1, "2026", "column"), cell(1, 2, "2027", "column"),
                       cell(2, 0, "Parks", "row"), cell(2, 1, "1.2"), cell(2, 2, "1.3")]}  # fmt: skip
    reviewed = {"source": str(src), "title": "Budget", "lang": "en-US", "artifacts": [],
                "elements": [table]}  # fmt: skip

    result = export(reviewed, tmp_path / "out.pdf")

    assert result.finalize.headers_linked == [
        "table 1 (page 1): 5 cells linked to their 5 header cells"
    ]
    tree = "\n".join(structure_tree(tmp_path / "out.pdf"))
    assert "TD [Headers: Budget, 2026, Parks]  | 1.2" in tree
    assert "TD [Headers: Budget, 2027, Parks]  | 1.3" in tree
    assert fidelity(src, tmp_path / "out.pdf").problems == []


def test_an_absurd_span_takes_no_time(tmp_path):
    """A damaged file can claim a cell over two billion columns and rows."""
    from pdf_accessibility_review.from_tags import _span as span_of_tags

    with pikepdf.new() as pdf:
        huge = 2_000_000_000
        _, table = _table(
            pdf,
            [
                [th("All", "Column", huge, huge)],
                [th("A", "Column"), th("B", "Column")],
                [td("1"), td("2")],
            ],
        )
        cells = grid_cells(table)  # without a limit this never ends
        link_headers(pdf)
        assert len(cells) == 5
        wide = cells[(0, 0)]
        assert span_of_tags(wide, "/ColSpan") == span_of_tags(wide, "/RowSpan") == 1000
