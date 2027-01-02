"""Table proposal quality: grid repair, snapping, header inference, continuation flags."""

from pdf_accessibility_review.tables import (
    improve_table,
    infer_headers,
    propose_continuations,
    repair_grid,
    snap_to_grid,
)


def cell(r, c, text="x", bbox=None, header=None, bold=0.0, rs=1, cs=1):
    return {
        "row": r,
        "col": c,
        "row_span": rs,
        "col_span": cs,
        "bbox": bbox,
        "header": header,
        "text": text,
        "bold": bold if text else None,
    }


def grid_cells(rows, cols, x0=100, top=500, w=100, h=20, line=12, **kw):
    """Cells whose boxes cover only one text line at the top of each row band."""
    return [
        cell(
            r,
            c,
            f"r{r}c{c}",
            [x0 + c * w + 5, top - r * h - line, x0 + (c + 1) * w - 5, top - r * h],
            **kw,
        )
        for r in range(rows)
        for c in range(cols)
    ]


def codes(el):
    return [f["code"] for f in el.get("review", [])]


# ---- repair_grid ----


def test_repair_grid_shrinks_overlapping_span():
    cells = [cell(0, 0, "a", cs=2), cell(0, 1, "b"), cell(1, 0), cell(1, 1)]
    # (0,1) is taken by a's span, so b (anchor taken) merges into a.
    out, notes = repair_grid(cells, 2, 2)
    assert len(out) == 3 and out[0]["text"] == "a b" and notes


def test_repair_grid_reduces_span_when_anchor_is_free():
    # a at (0,1) spans down into (1,1); c at (1,0) spans right into (1,1) too, anchor free.
    cells = [cell(1, 0, "c", cs=2), cell(0, 1, "a", rs=2), cell(0, 0)]
    out, notes = repair_grid(cells, 2, 2)
    c = next(x for x in out if x["text"] == "c")
    assert (c["row_span"], c["col_span"]) == (1, 1) and "made 1x1" in notes[0]


def test_repair_grid_keeps_valid_spans():
    cells = [cell(0, 0, "a", rs=2), cell(0, 1), cell(1, 1)]
    out, notes = repair_grid(cells, 2, 2)
    assert notes == [] and len(out) == 3


def test_repair_grid_clips_spans_past_the_edge():
    out, notes = repair_grid([cell(0, 0, cs=3)], 1, 2)
    assert out[0]["col_span"] == 2 and notes == []


# ---- snap_to_grid ----


def test_snap_covers_wrapped_lines_and_tiles_the_table():
    cells = grid_cells(3, 2)
    table = [100, 440, 300, 500]
    assert snap_to_grid(cells, 3, 2, table)
    by = {(c["row"], c["col"]): c["bbox"] for c in cells}
    # Row 0 reaches down to the top of row 1's text, so a wrapped second line of row 0 is covered.
    assert by[(0, 0)][1] == 480 and by[(0, 0)][3] == 500
    # Columns meet in the middle of the gap; outer edges reach the table box.
    assert by[(0, 0)][2] == by[(0, 1)][0] == 200
    assert by[(2, 0)][1] == 440 and by[(0, 0)][0] == 100 and by[(0, 1)][2] == 300


def test_snap_handles_spans():
    cells = grid_cells(2, 2)
    cells[0]["row_span"] = 2  # (0,0) spans both rows
    cells = [c for c in cells if (c["row"], c["col"]) != (1, 0)]
    assert snap_to_grid(cells, 2, 2, [100, 460, 300, 500])
    span = next(c for c in cells if c["row"] == 0 and c["col"] == 0)
    assert span["bbox"][1] == 460 and span["bbox"][3] == 500


def test_snap_refuses_overlapping_rows():
    cells = grid_cells(2, 1)
    cells[1]["bbox"] = [105, 470, 195, 495]  # row 1's top is above row 0's bottom (488)
    before = [list(c["bbox"]) for c in cells]
    assert not snap_to_grid(cells, 2, 1, [100, 460, 200, 500])
    assert [c["bbox"] for c in cells] == before


def test_snap_needs_every_band():
    cells = [cell(0, 0, bbox=[0, 0, 10, 10]), cell(1, 0, bbox=None)]
    assert not snap_to_grid(cells, 2, 1, [0, 0, 10, 20])


# ---- infer_headers ----


def table(cells, rows, cols):
    return {
        "type": "Table",
        "page": 1,
        "bbox": [0, 0, 1, 1],
        "rows": rows,
        "cols": cols,
        "cells": cells,
    }


def test_key_value_layout_moves_headers_to_label_column():
    # Pensacola syllabus: bold labels in column 0; the detector marked row 0 as column headers.
    cells = []
    for r in range(4):
        cells.append(
            cell(r, 0, f"Label{r}", bold=1.0, header="column" if r == 0 else None)
        )
        cells.append(
            cell(r, 1, f"value{r}", bold=0.0, header="column" if r == 0 else None)
        )
    el = table(cells, 4, 2)
    infer_headers(el)
    headers = {(c["row"], c["col"]): c["header"] for c in el["cells"]}
    assert headers[(0, 1)] is None
    assert all(headers[(r, 0)] == "row" for r in range(1, 4))
    assert codes(el) == ["table-headers-from-style"]
    assert "key/value" in el["review"][0]["message"]


def test_bold_first_row_becomes_column_headers_when_detector_found_none():
    cells = [cell(0, c, f"H{c}", bold=1.0) for c in range(3)]
    cells += [cell(r, c, "v", bold=0.0) for r in range(1, 4) for c in range(3)]
    el = table(cells, 4, 3)
    infer_headers(el)
    assert all(c["header"] == "column" for c in el["cells"] if c["row"] == 0)
    assert all(c["header"] is None for c in el["cells"] if c["row"] > 0)


def test_symbol_only_cells_do_not_become_headers():
    # NTCC schedule: bold "WEEK 8" labels and bold "**" markers share column 0.
    cells = []
    for r, label in enumerate(["WEEK 8", "**", "**", "WEEK 9", "**"]):
        cells += [cell(r + 1, 0, label, bold=1.0), cell(r + 1, 1, "task", bold=0.0)]
    cells += [cell(0, 0, "", bold=0.0), cell(0, 1, "task", bold=0.0)]
    el = table(cells, 6, 2)
    infer_headers(el)
    headers = {
        c["text"]: c["header"] for c in el["cells"] if c["col"] == 0 and c["text"]
    }
    assert headers == {"WEEK 8": "row", "**": None, "WEEK 9": "row"}


def test_single_column_table_with_bold_title_row():
    cells = [cell(0, 0, "Outcomes", bold=1.0)] + [
        cell(r, 0, "item", bold=0.0) for r in range(1, 5)
    ]
    el = table(cells, 5, 1)
    infer_headers(el)
    assert el["cells"][0]["header"] == "column"
    assert all(c["header"] is None for c in el["cells"][1:])


def test_detector_headers_kept_when_style_agrees_or_is_absent():
    cells = [cell(0, c, f"H{c}", bold=1.0, header="column") for c in range(2)]
    cells += [cell(r, c, "v", bold=0.0) for r in range(1, 3) for c in range(2)]
    el = table(cells, 3, 2)
    infer_headers(el)
    assert "review" not in el
    # No bold anywhere: nothing to go on, keep the detector's headers.
    cells2 = [dict(c, bold=0.0) for c in cells]
    el2 = table(cells2, 3, 2)
    infer_headers(el2)
    assert (
        "review" not in el2 and sum(c["header"] == "column" for c in el2["cells"]) == 2
    )


def test_bold_body_is_not_a_header_signal():
    cells = [cell(r, c, "v", bold=1.0) for r in range(3) for c in range(2)]
    el = table(cells, 3, 2)
    infer_headers(el)
    assert not any(c["header"] for c in el["cells"])


def test_bold_total_row_is_not_a_header():
    cells = [cell(r, c, "v", bold=0.0) for r in range(3) for c in range(3)]
    cells += [cell(3, c, "Total", bold=1.0) for c in range(3)]
    el = table(cells, 4, 3)
    infer_headers(el)
    assert not any(c["header"] for c in el["cells"])


# ---- improve_table and continuations ----


def test_improve_table_flags_missing_headers():
    el = table(grid_cells(3, 2), 3, 2)
    el["bbox"] = [100, 440, 300, 500]
    improve_table(el)
    assert codes(el) == ["table-no-headers"]


def test_improve_table_flags_grid_repair():
    el = table(grid_cells(2, 2, header="column"), 2, 2)
    el["bbox"] = [100, 460, 300, 500]
    el["cells"].append(cell(0, 0, "dup", bbox=[105, 488, 195, 500]))
    improve_table(el)
    assert "table-grid-repaired" in codes(el)


def test_table_continuation_with_repeated_header_is_joined():
    a = table(grid_cells(3, 3, header="column"), 3, 3)
    a["cells"] = [
        dict(c, text=["Week", "Topic", "Due"][c["col"]]) if c["row"] == 0 else c
        for c in a["cells"]
    ]
    b = table([dict(c) for c in a["cells"]], 3, 3)
    b["page"] = 2
    b["cells"] = [
        dict(c, bbox=[x + 40 for x in c["bbox"]]) for c in b["cells"]
    ]  # moved: edges differ
    p = {"type": "P", "page": 2}
    propose_continuations([a, b, p])
    assert "the table before it, on page 1" in b["review"][0]["message"]
    assert b["continues"] is True and b["repeat_header_rows"] == 1
    assert codes(b) == ["table-continues"] and b["review"][0]["level"] == "confirm"
    assert "pagination artifact" in b["review"][0]["message"]


def test_table_continuation_with_same_edges_is_joined_without_header():
    a = table(grid_cells(2, 3, header="column"), 2, 3)
    b = data_only(table(grid_cells(2, 3), 2, 3))
    b["page"] = 2
    b["review"] = [{"code": "table-no-headers", "level": "decide", "message": "x"}]
    propose_continuations([a, b])
    assert b["continues"] is True and "repeat_header_rows" not in b
    assert codes(b) == [
        "table-continues"
    ]  # the no-headers to-do is resolved by the join


def test_table_continuation_only_flagged_when_layout_differs():
    a = table(grid_cells(2, 3, header="column"), 2, 3)
    b = data_only(table(grid_cells(2, 3, w=120), 2, 3))
    b["page"] = 2
    propose_continuations([a, b])
    assert "continues" not in b and b["review"][0]["level"] == "decide"


def test_no_continuation_across_other_elements_or_column_counts():
    a = table(grid_cells(2, 3, header="column"), 2, 3)
    b = table(grid_cells(2, 3), 2, 3)
    b["page"] = 2
    c = table(grid_cells(2, 4), 2, 4)
    c["page"] = 3
    p = {"type": "P", "page": 2}
    propose_continuations([a, p, b, c])
    assert "continues" not in b and "review" not in b
    assert "continues" not in c and "review" not in c


def data_only(el):
    """Give a continuation part its own text, so its first row isn't a repeated header."""
    el["cells"] = [dict(c, text="d" + c["text"]) for c in el["cells"]]
    return el


def lst(page, x0, n=2):
    return {
        "type": "L",
        "page": page,
        "bbox": [x0, 100, 400, 200],
        "items": [
            {"bbox": [x0, 180 - 20 * k, 400, 195 - 20 * k], "text": "item"}
            for k in range(n)
        ],
    }


def test_list_continuation():
    a, b, c = lst(1, 72), lst(2, 72), lst(3, 108)
    propose_continuations([a, b, c])
    assert b["continues"] is True and codes(b) == ["list-continues"]
    assert "continues" not in c  # different indent: a new (nested or separate) list


def test_table_continuation_tolerates_text_shifted_columns():
    # Cell boxes follow the text: centred columns move a few points between pages.
    a = table(grid_cells(2, 3, header="column"), 2, 3)
    b = data_only(table(grid_cells(2, 3, x0=108), 2, 3))
    b["page"] = 2
    propose_continuations([a, b])
    assert b["continues"] is True
