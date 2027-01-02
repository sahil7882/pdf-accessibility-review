"""Table proposal quality: repair Docling's table grids and propose headers before review.

Works on contract elements: a Table has `rows`, `cols`, `bbox` and `cells` with `row`,
`col`, `row_span`, `col_span`, `bbox` (PDF points, origin bottom-left), `header` ("column",
"row" or None), `text`, and from detection `bold` (share of the cell's characters in a bold
font, or None if it has no text).

Everything here is a *proposal*: whatever we change or guess is recorded in the element's
`review` list ({code, level, message}) so the reviewer sees it. level "confirm" means we made
a guess to check; "decide" means we could not decide and the reviewer must.

On a corpus of real-world documents Docling's tables showed: overlapping
cells, cell boxes covering only the first line of wrapped text, no headers on 30% of tables,
and headers on the wrong axis for key/value layouts (a bold label column marked up as a header
row). The functions below address exactly those.
"""

from __future__ import annotations

from pdf_accessibility_review.contents import continue_levels
from pdf_accessibility_review.lists import (
    infer_levels,
    ladder_of,
    level_of,
    matching_level,
)

BOLD = 0.6  # a cell counts as bold if at least this share of its characters is bold
BODY_BOLD_MAX = (
    0.2  # bold is only a header signal if at most this share of body cells is bold
)


def _flag(el: dict, code: str, level: str, message: str) -> None:
    el.setdefault("review", []).append(
        {"code": code, "level": level, "message": message}
    )


def _span(c: dict) -> tuple[int, int]:
    return c.get("row_span", 1) or 1, c.get("col_span", 1) or 1


def _union(a: list[float] | None, b: list[float] | None) -> list[float] | None:
    if not a or not b:
        return a or b
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


# ---- grid -----------------------------------------------------------------------------------


def repair_grid(
    cells: list[dict], rows: int, cols: int
) -> tuple[list[dict], list[str]]:
    """Make cells tile the grid without overlaps (veraPDF 7.2-42; overlapping cells lose text).

    In reading order (row, col), a cell whose span hits an occupied slot shrinks to its anchor
    slot; if the anchor is occupied too, its text and box join the cell there. The writer
    applies the same rule as a safety net (ReviewedTagWriter.buildTable).
    """
    owner: dict[tuple[int, int], dict] = {}
    kept: list[dict] = []
    notes: list[str] = []
    for c in sorted(cells, key=lambda c: (c["row"], c["col"])):
        c = dict(c)
        rs, cs = _span(c)
        r0, c0 = c["row"], c["col"]
        if r0 < 0 or c0 < 0 or r0 >= rows or c0 >= cols:
            notes.append(f"cell ({r0},{c0}) outside the {rows}x{cols} grid, dropped")
            continue
        rs, cs = min(rs, rows - r0), min(cs, cols - c0)
        slots = [(r, k) for r in range(r0, r0 + rs) for k in range(c0, c0 + cs)]
        if any(s in owner for s in slots):
            if (r0, c0) in owner:
                o = owner[(r0, c0)]
                o["text"] = " ".join(t for t in (o.get("text"), c.get("text")) if t)
                o["bbox"] = _union(o.get("bbox"), c.get("bbox"))
                notes.append(f"cell ({r0},{c0}) lay on another cell; merged into it")
                continue
            notes.append(
                f"cell ({r0},{c0}) span {rs}x{cs} overlapped another cell; made 1x1"
            )
            rs = cs = 1
            slots = [(r0, c0)]
        c["row_span"], c["col_span"] = rs, cs
        for s in slots:
            owner[s] = c
        kept.append(c)
    return kept, notes


def snap_to_grid(
    cells: list[dict], rows: int, cols: int, table_bbox: list[float]
) -> bool:
    """Grow cell boxes to their row and column bands so the cells tile the table box.

    Docling's cell boxes often cover only the first line of a wrapped cell, leaving the rest
    "in the table but in no cell". Bands come from single-span cells: a row reaches down to
    the top of the next row's text (uncovered text below a row continues that row; text flows
    down); columns split their gaps at the midpoint. Returns False and changes nothing if the
    bands are not well ordered (then Docling's geometry is too unreliable to extend).
    """
    tx0, ty0, tx1, ty1 = table_bbox
    top = [None] * rows
    bottom = [None] * rows
    left = [None] * cols
    right = [None] * cols
    for c in cells:
        b = c.get("bbox")
        if not b:
            continue
        rs, cs = _span(c)
        if rs == 1:
            r = c["row"]
            top[r] = b[3] if top[r] is None else max(top[r], b[3])
            bottom[r] = b[1] if bottom[r] is None else min(bottom[r], b[1])
        if cs == 1:
            k = c["col"]
            left[k] = b[0] if left[k] is None else min(left[k], b[0])
            right[k] = b[2] if right[k] is None else max(right[k], b[2])
    if None in top or None in left:
        return False
    tol = 2.0  # rows or columns overlapping by more than this: geometry unreliable, leave it
    if any(top[r + 1] > bottom[r] + tol for r in range(rows - 1)) or any(
        right[k - 1] > left[k] + tol for k in range(1, cols)
    ):
        return False
    # Row r occupies [row_lo[r], row_hi[r]] (y grows upwards; row 0 is the top row).
    row_hi = [max(ty1, top[0])] + [top[r] for r in range(1, rows)]
    row_lo = [top[r + 1] for r in range(rows - 1)] + [min(ty0, bottom[-1])]
    col_lo = [min(tx0, left[0])] + [
        (right[k - 1] + left[k]) / 2 for k in range(1, cols)
    ]
    col_hi = col_lo[1:] + [max(tx1, right[-1])]
    if any(row_hi[r] <= row_lo[r] for r in range(rows)) or any(
        col_hi[k] <= col_lo[k] for k in range(cols)
    ):
        return False
    changed = False
    for c in cells:
        rs, cs = _span(c)
        r, k = c["row"], c["col"]
        new = [col_lo[k], row_lo[r + rs - 1], col_hi[k + cs - 1], row_hi[r]]
        new = [round(v, 2) for v in new]
        if new != c.get("bbox"):
            c["bbox"] = new
            changed = True
    return changed


# ---- headers --------------------------------------------------------------------------------


def _is_bold(c: dict) -> bool:
    return (c.get("bold") or 0) >= BOLD


def _has_text(c: dict) -> bool:
    return bool((c.get("text") or "").strip())


def _is_label(c: dict) -> bool:
    return any(ch.isalnum() for ch in c.get("text") or "")


def infer_headers(el: dict) -> None:
    """Propose header cells from bold styling when Docling's headers are missing or contradict it.

    Bold is a header signal only if the body is mostly not bold. Then a bold first row becomes
    column headers and a bold first column (below row 0) becomes row headers. Docling's headers
    are kept unless they are on an axis the styling contradicts: a header row whose cells are not
    bold next to a bold label column is a key/value layout, so the label column is the header.
    """
    cells, cols = el["cells"], el["cols"]
    if el["rows"] < 2 or not any(c.get("bold") is not None for c in cells):
        return
    row0 = [c for c in cells if c["row"] == 0 and _has_text(c)]
    col0 = [c for c in cells if c["col"] == 0 and c["row"] > 0 and _has_text(c)]
    body = [c for c in cells if c["row"] > 0 and c["col"] > 0 and _has_text(c)]
    if cols == 1:
        body, col0 = col0, []
    if not body or sum(map(_is_bold, body)) / len(body) > BODY_BOLD_MAX:
        return
    style_row0 = bool(row0) and all(map(_is_bold, row0))
    style_col0 = len(col0) >= 2 and all(map(_is_bold, col0))
    if not (style_row0 or style_col0):
        return

    docling = {c.get("header") for c in cells} - {None}
    docling_row0 = [c for c in cells if c["row"] == 0 and c.get("header") == "column"]
    contradicts = (
        style_col0
        and not style_row0
        and docling_row0
        and not any(map(_is_bold, row0[1:]))
    )
    if docling and not contradicts:
        return

    for c in cells:
        c["header"] = None
    for c in cells:
        if not _is_label(
            c
        ):  # e.g. a bold "**" marker: styled like a label, but not one
            continue
        if style_row0 and c["row"] == 0:
            c["header"] = "column"
        elif style_col0 and c["col"] == 0:
            c["header"] = "row"
    axes = " and ".join(
        a for a, on in (("first row", style_row0), ("first column", style_col0)) if on
    )
    if contradicts:
        message = (
            f"Headers changed: the detector marked the first row as column headers, but the "
            f"bold {axes} reads as labels (a key/value layout), so it is proposed as row "
            f"headers. Please confirm."
        )
    else:
        message = f"Headers proposed from bold text in the {axes}. Please confirm."
    _flag(el, "table-headers-from-style", "confirm", message)


# ---- whole table and across tables ------------------------------------------------------------


def improve_table(el: dict) -> dict:
    """Repair the grid, snap cell boxes, propose headers and add review flags. Mutates and returns el."""
    rows, cols = el.get("rows") or 0, el.get("cols") or 0
    if not el.get("cells") or rows < 1 or cols < 1:
        return el
    el["cells"], notes = repair_grid(el["cells"], rows, cols)
    if notes:
        _flag(
            el,
            "table-grid-repaired",
            "confirm",
            "The detected grid had overlapping cells and was simplified: "
            + "; ".join(notes),
        )
    snap_to_grid(el["cells"], rows, cols, el["bbox"])
    infer_headers(el)
    if not any(c.get("header") for c in el["cells"]):
        _flag(
            el,
            "table-no-headers",
            "decide",
            "No header cells. Mark the header row or column, or confirm that this is a layout "
            "table (then it should not be tagged as a table).",
        )
    return el


def _col_bands(el: dict) -> list[list[float]] | None:
    """Horizontal extent [x0, x1] of every column, from single-span cells; None if one has none."""
    bands: list[list[float] | None] = [None] * el["cols"]
    for c in el.get("cells", []):
        if (c.get("col_span") or 1) == 1 and c.get("bbox"):
            k, x0, x1 = c["col"], c["bbox"][0], c["bbox"][2]
            bands[k] = (
                [x0, x1]
                if bands[k] is None
                else [min(bands[k][0], x0), max(bands[k][1], x1)]
            )
    return None if None in bands else bands


def _same_columns(a: list[list[float]], b: list[list[float]]) -> bool:
    """Each column's centre lies inside the same column's band in the other table.

    Cell boxes follow the text, not the ruling lines, so centred or ragged text moves column
    edges by 5-15 pt between pages (seen on the corpus); band overlap is stable.
    """

    def centre(band: list[float]) -> float:
        return (band[0] + band[1]) / 2

    return all(
        x[0] <= centre(y) <= x[1] and y[0] <= centre(x) <= y[1]
        for x, y in zip(a, b, strict=True)
    )


def _row_texts(el: dict, row: int) -> list[str]:
    cells = sorted(
        (c for c in el.get("cells", []) if c["row"] == row), key=lambda c: c["col"]
    )
    return [" ".join((c.get("text") or "").split()) for c in cells]


def _drop_flag(el: dict, code: str) -> None:
    el["review"] = [f for f in el.get("review", []) if f["code"] != code]
    if not el["review"]:
        del el["review"]


def propose_continuations(elements: list[dict]) -> None:
    """Propose joining a table or list that a page break split in two.

    A candidate is a Table (or L) that directly follows one of its kind on the previous page.
    With strong evidence the join is proposed (`continues: true`, reviewer confirms): for tables,
    the same column layout (bands overlap) or the same header row repeated (then `repeat_header_rows: 1`, and that
    row becomes a pagination artifact); for lists, the same indent. Otherwise the reviewer is only
    asked to decide. Docling gives each page's part of a list its own group, so its list ids can't
    tell us this.
    """
    for i in range(1, len(elements)):
        cur, prev = elements[i], elements[i - 1]
        if (cur.get("type"), cur.get("role")) != (
            prev.get("type"),
            prev.get("role"),
        ) or cur["page"] != prev["page"] + 1:
            continue
        if cur["type"] == "Table" and cur.get("cols") == prev.get("cols"):
            a, b = _col_bands(prev), _col_bands(cur)
            same_edges = bool(a and b) and _same_columns(a, b)
            prev_header = _row_texts(prev, 0)
            repeated = (
                any(c.get("header") == "column" for c in prev["cells"] if c["row"] == 0)
                and cur.get("rows", 0) > 1
                and any(prev_header)
                and _row_texts(cur, 0) == prev_header
            )
            # Not by its number: that changes with every element moved or removed.
            where = f"the table before it, on page {prev['page']}"
            if same_edges or repeated:
                cur["continues"] = True
                if repeated:
                    cur["repeat_header_rows"] = 1
                _drop_flag(cur, "table-no-headers")  # its headers are the first part's
                why = "same column layout" if same_edges else "same number of columns"
                if repeated:
                    why += "; its repeated header row will be left as a pagination artifact"
                _flag(
                    cur,
                    "table-continues",
                    "confirm",
                    f"Joined to {where}: {why}. Undo if they are separate tables.",
                )
            else:
                _flag(
                    cur,
                    "table-continues",
                    "decide",
                    f"This table may continue {where}, but its columns are laid out differently. "
                    "Join them, or confirm that they are separate tables.",
                )
        elif cur.get("role") == "TOC":
            cur["continues"] = True
            continue_levels(prev["items"], cur["items"])
            _flag(
                cur,
                "list-continues",
                "confirm",
                f"Joined to the table of contents on page {prev['page']}. Undo if this is another "
                "one.",
            )
        elif (
            cur["type"] == "L"
            and cur.get("items")
            and prev.get("items")
            # the same indent as one of the list's levels: the list goes on, at that level
            and matching_level(prev["items"], cur["items"][0]["bbox"][0]) is not None
        ):
            cur["continues"] = True
            ladder = ladder_of(prev["items"])
            last = level_of(prev["items"][-1])
            infer_levels(cur["items"], ladder[: last + 1])
            _flag(
                cur,
                "list-continues",
                "confirm",
                f"Joined to the list before it, on page {prev['page']} (same indent). "
                "Undo if this is a new list.",
            )
