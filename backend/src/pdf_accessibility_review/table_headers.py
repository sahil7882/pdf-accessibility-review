"""Link the cells of complex tables to their header cells (Headers and IDs).

A screen reader announces a cell with its headers. In a simple table the TH cells' Scope (set by
the tagging engine from their position) says enough: one header row, one header column. In a
complex table it doesn't: a value under two header rows ("Budget" spanning "2026" and "2027")
belongs to both, and a header that spans columns heads only those columns. There PDF says it
explicitly: each header cell gets an ID (listed in the structure tree's IDTree) and each cell a
Headers attribute naming the header cells that apply to it, in reading order.

Which headers apply is found in the table's grid as tagged, after the page parts of a table are
merged, so a table read from an existing tag tree or joined across pages is handled the same way:

- column headers: going up from the cell in each of its columns, past data cells, the nearest
  run of header cells that head columns (Scope Column or Both);
- row headers: going left from the cell in each of its rows, the same with Scope Row or Both;
- a column header gets the column headers above it, a row header the column headers above it
  and the row headers to its left; a header heading both ways (a corner) gets none.

A table counts as complex, and is linked, when a header cell spans more than one row or column,
or a cell has more than one column header or more than one row header. Scope stays as written.
Nothing on the page changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pikepdf

from pdf_accessibility_review.continuations import _is_elem, _kids, _walk
from pdf_accessibility_review.header_texts import _span, grid_cells


@dataclass
class LinkResult:
    linked: list[str] = field(default_factory=list)  # one line per linked table
    ids: int = 0  # header cells given an ID


def _scope(cell: pikepdf.Dictionary) -> str | None:
    attrs = cell.get("/A")
    for a in attrs if isinstance(attrs, pikepdf.Array) else [attrs]:
        if isinstance(a, pikepdf.Dictionary) and "/Scope" in a:
            return str(a.Scope)[1:]
    return None


def _heads(cell: pikepdf.Dictionary, axis: str) -> bool:
    """Whether a TH heads columns (axis 'Column') or rows ('Row'). No Scope: both."""
    scope = _scope(cell)
    return scope in (None, "Both", axis)


@dataclass
class _Cell:
    elem: pikepdf.Dictionary
    row: int
    col: int
    rows: int
    cols: int

    @property
    def header(self) -> bool:
        return self.elem.S == pikepdf.Name.TH


def _cells(
    table: pikepdf.Dictionary,
) -> tuple[list[_Cell], dict[tuple[int, int], _Cell]]:
    cells, slot = [], {}
    grid = grid_cells(table)
    rows = max((r for r, _ in grid), default=-1) + 1
    for (r, c), elem in grid.items():
        cell = _Cell(elem, r, c, _span(elem, "/RowSpan"), _span(elem, "/ColSpan"))
        cells.append(cell)
        for dr in range(min(cell.rows, rows - r)):
            for dc in range(cell.cols):
                slot[(r + dr, c + dc)] = cell
    return cells, slot


def _run(start: _Cell, steps, slot, axis: str) -> list[_Cell]:
    """The nearest run of header cells heading `axis`, walking from `start` along `steps` (the
    slot positions in walking order), past data cells and the cell itself."""
    found: list[_Cell] = []
    for pos in steps:
        other = slot.get(pos)
        if other is None or other is start:
            if found:
                break
            continue
        if other.header and _heads(other.elem, axis):
            if other not in found:
                found.append(other)
        elif found:
            break  # a data cell, or a header the other way, ends the run
    return found


def _column_headers(cell: _Cell, slot) -> list[_Cell]:
    out: list[_Cell] = []
    for col in range(cell.col, cell.col + cell.cols):
        steps = [(r, col) for r in range(cell.row - 1, -1, -1)]
        for h in reversed(_run(cell, steps, slot, "Column")):  # top-down
            if h not in out:
                out.append(h)
    return out


def _row_headers(cell: _Cell, slot) -> list[_Cell]:
    out: list[_Cell] = []
    for row in range(cell.row, cell.row + cell.rows):
        steps = [(row, c) for c in range(cell.col - 1, -1, -1)]
        for h in reversed(_run(cell, steps, slot, "Row")):  # left to right
            if h not in out:
                out.append(h)
    return out


def headers_of(table: pikepdf.Dictionary) -> tuple[dict[int, list[_Cell]], bool]:
    """Each cell's header cells (by index in the cell list), and whether the table is complex."""
    cells, slot = _cells(table)
    out: dict[int, list[_Cell]] = {}
    complex_ = any(c.header and (c.rows > 1 or c.cols > 1) for c in cells)
    for i, c in enumerate(cells):
        if c.header:
            row_scope = _heads(c.elem, "Row")
            col_scope = _heads(c.elem, "Column")
            if row_scope and col_scope:
                continue  # a corner heads both ways: nothing heads it
            cols = _column_headers(c, slot)
            rows = _row_headers(c, slot) if row_scope else []
        else:
            cols, rows = _column_headers(c, slot), _row_headers(c, slot)
            complex_ = complex_ or len(cols) > 1 or len(rows) > 1
        if cols or rows:
            out[i] = cols + rows
    return {i: hs for i, hs in out.items()}, complex_


def _set_headers(cell: pikepdf.Dictionary, ids: list[pikepdf.String]) -> None:
    attrs = cell.get("/A")
    for a in attrs if isinstance(attrs, pikepdf.Array) else [attrs]:
        if isinstance(a, pikepdf.Dictionary) and a.get("/O") == pikepdf.Name.Table:
            a.Headers = pikepdf.Array(ids)
            return
    table_attrs = pikepdf.Dictionary(O=pikepdf.Name.Table, Headers=pikepdf.Array(ids))
    if attrs is None:
        cell.A = table_attrs
    elif isinstance(attrs, pikepdf.Array):
        attrs.append(table_attrs)
    else:
        cell.A = pikepdf.Array([attrs, table_attrs])


def link_headers(pdf: pikepdf.Pdf) -> LinkResult:
    """Give the cells of every complex table a Headers attribute and their header cells IDs.
    Mutates pdf."""
    result = LinkResult()
    root = pdf.Root.get("/StructTreeRoot")
    if root is None:
        return result
    elems: list = []
    _walk(root, elems)
    tables = [e for e in elems if e.get("/S") == pikepdf.Name.Table]
    if not tables:
        return result
    ids = Ids(pdf, root)
    for n, table in enumerate(tables, start=1):
        heads, complex_ = headers_of(table)
        if not complex_ or not heads:
            continue
        cells, _ = _cells(table)
        id_of: dict[tuple[int, int], pikepdf.String] = {}
        linked = 0
        for i, hs in heads.items():
            names = []
            for h in hs:
                key = (h.row, h.col)
                if key not in id_of:
                    id_of[key] = ids.of(h.elem)
                names.append(id_of[key])
            _set_headers(cells[i].elem, names)
            linked += 1
        page = _page_number(pdf, table)
        where = f"table {n}" + (f" (page {page})" if page else "")
        result.linked.append(
            f"{where}: {linked} cells linked to their {len(id_of)} header cells"
        )
    result.ids = ids.made
    return result


class Ids:
    """IDs for elements, kept in the structure tree's IDTree (made on first use)."""

    def __init__(self, pdf: pikepdf.Pdf, root: pikepdf.Dictionary, prefix: str = "th"):
        self.pdf, self.root, self.prefix = pdf, root, prefix
        self.tree: pikepdf.NameTree | None = None
        self.taken: set[str] = set()
        self.next = 1
        self.made = 0

    def _open(self) -> pikepdf.NameTree:
        if self.tree is None:
            if "/IDTree" in self.root:
                self.tree = pikepdf.NameTree(self.root.IDTree)
                self.taken = {str(k) for k in self.tree}
            else:
                self.tree = pikepdf.NameTree.new(self.pdf)
                self.root.IDTree = self.tree.obj
        return self.tree

    def of(self, elem: pikepdf.Dictionary) -> pikepdf.String:
        tree = self._open()
        existing = elem.get("/ID")
        if existing is not None:
            name = bytes(existing).decode("latin-1")
            if name not in self.taken:  # an ID the IDTree doesn't list yet
                tree[name] = elem
                self.taken.add(name)
            return pikepdf.String(bytes(existing))
        while f"{self.prefix}{self.next}" in self.taken:
            self.next += 1
        name = f"{self.prefix}{self.next}"
        self.taken.add(name)
        elem.ID = pikepdf.String(name)
        tree[name] = elem
        self.made += 1
        return pikepdf.String(name)


def _page_number(pdf: pikepdf.Pdf, table: pikepdf.Dictionary) -> int | None:
    pages = {p.obj.objgen: i + 1 for i, p in enumerate(pdf.pages)}
    stack = [table]
    while stack:
        e = stack.pop(0)
        pg = e.get("/Pg")
        if pg is not None and pg.objgen in pages:
            return pages[pg.objgen]
        stack.extend(k for k in _kids(e) if _is_elem(k))
    return None
