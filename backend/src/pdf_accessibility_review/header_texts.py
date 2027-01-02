"""Give empty header cells the header a reviewer chose, as alternate text (/Alt) on the TH.

A header cell with nothing in it (often the top-left corner above a column of row headers) is
still a TH: a screen reader announces it as a blank header, or says nothing, for every cell it
heads. The reviewer can make it a data cell instead (`header: null`, which the writer tags as
TD), or say what it stands for (`header_text` on the cell, e.g. "Program"). The tagging engine
writes alt text only for figures, so the TH gets its /Alt here, after tagging and before the
parts of multi-page tables are merged: then each built part is still its own Table, found the
same way as for the merge (`continuations.pair_parts`).

In a part, the TH is found by its grid position: TRs in order, cells placed left to right past
slots that row spans from rows above still fill (RowSpan/ColSpan attributes). A continuation
part's repeated header rows are left as pagination artifacts, so its rows start after them.
Only a TH with no content of its own gets /Alt; anything else is skipped and reported.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pikepdf

from pdf_accessibility_review.continuations import (
    ROW_GROUPS,
    ROWS,
    _is_elem,
    _kids,
    pair_parts,
)
from pdf_accessibility_review.wording import count, nr

MAX_HEADER_TEXT = 200
_CELLS = {"/TH", "/TD"}


def header_texts_of(element: dict) -> dict[tuple[int, int], str]:
    """(row, col) -> header text, for the header cells of a reviewed Table that have one."""
    return {
        (c["row"], c["col"]): c["header_text"].strip()
        for c in element.get("cells") or []
        if c.get("header")
        and isinstance(c.get("header_text"), str)
        and c["header_text"].strip()
    }


def empty_header_cells(element: dict) -> int:
    """Header cells of a reviewed Table with no text and no header text: read as blank. Not those in
    header rows repeated on a later page, which the export leaves out."""
    repeated = element.get("repeat_header_rows") or 0 if element.get("continues") else 0
    return sum(
        1
        for c in element.get("cells") or []
        if c.get("header")
        and c.get("row", 0) >= repeated
        and not (c.get("text") or "").strip()
        and not (c.get("header_text") or "").strip()
    )


@dataclass
class HeaderTextResult:
    written: int = 0
    skipped: list[str] = field(default_factory=list)


# Rows or columns one cell can span, as in HTML: a damaged file can say millions, and every place a cell
# covers is looked at.
MAX_SPAN = 1000


def _span(cell: pikepdf.Dictionary, key: str) -> int:
    attrs = cell.get("/A")
    for a in attrs if isinstance(attrs, pikepdf.Array) else [attrs]:
        if isinstance(a, pikepdf.Dictionary) and key in a:
            try:
                return min(max(1, int(a[key])), MAX_SPAN)
            except (TypeError, ValueError):
                return 1
    return 1


def grid_cells(table: pikepdf.Dictionary) -> dict[tuple[int, int], pikepdf.Dictionary]:
    """(row, col) of each cell's top-left slot -> its TH/TD structure element."""
    rows = []
    for kid in _kids(table):
        if _is_elem(kid) and kid.S in ROWS:
            rows.append(kid)
        elif _is_elem(kid) and kid.S in ROW_GROUPS:
            rows += [k for k in _kids(kid) if _is_elem(k) and k.S in ROWS]
    filled: set[tuple[int, int]] = set()
    out: dict[tuple[int, int], pikepdf.Dictionary] = {}
    for r, tr in enumerate(rows):
        col = 0
        for cell in _kids(tr):
            if not (_is_elem(cell) and cell.S in _CELLS):
                continue
            while (r, col) in filled:
                col += 1
            out[(r, col)] = cell
            rs, cs = _span(cell, "/RowSpan"), _span(cell, "/ColSpan")
            for dr in range(min(rs, len(rows) - r)):
                for dc in range(cs):
                    filled.add((r + dr, col + dc))
            col += cs
    return out


def apply_header_texts(
    pdf: pikepdf.Pdf, parts: list[dict] | None, elements: list[dict] | None
) -> HeaderTextResult:
    """Set /Alt on the empty TH cells the reviewer gave a header text. Mutates pdf."""
    result = HeaderTextResult()
    wanted = {
        i: texts
        for i, e in enumerate(elements or [])
        if e.get("type") == "Table" and (texts := header_texts_of(e))
    }
    if not wanted:
        return result
    total = sum(len(t) for t in wanted.values())
    if not parts:
        result.skipped.append(
            f"{count(total, 'header text')} not written: the writer left no table map"
        )
        return result
    struct_of, problems = pair_parts(pdf, [p for p in parts if p["type"] == "Table"])
    if problems:
        result.skipped.append(
            f"{count(total, 'header text')} not written: the tables could not be identified "
            f"({'; '.join(problems)})"
        )
        return result
    for index, texts in wanted.items():
        table = struct_of.get(index)
        if table is None:
            result.skipped.append(
                f"{nr(index)} Table: not built, so its header texts are not written"
            )
            continue
        element = elements[index]
        offset = (
            (element.get("repeat_header_rows") or 0) if element.get("continues") else 0
        )
        cells = grid_cells(table)
        for (row, col), text in sorted(texts.items()):
            where = f"{nr(index)} Table row {row + 1}, column {col + 1}"
            cell = cells.get((row - offset, col)) if row >= offset else None
            if cell is None:
                result.skipped.append(f"{where}: cell not found in the tagged table")
            elif cell.S != "/TH":
                result.skipped.append(f"{where}: tagged as a data cell, not a header")
            elif _kids(cell):
                result.skipped.append(f"{where}: the header cell has text of its own")
            else:
                cell.Alt = pikepdf.String(text)
                result.written += 1
    return result
