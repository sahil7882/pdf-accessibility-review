"""Layout detection: PDF in, proposed blocks out.

Runs Docling (heron layout model) on a born-digital PDF, keeping the PDF's own
text layer (no OCR), and returns one block per detected element with:

- its type (Docling label, e.g. section_header, text, table, picture)
- the heading level (when heading-hierarchy inference is on)
- its page and bounding box in PDF user space (points, origin bottom-left)
- its text
- its reading-order index (Docling's order of the items)
- whether it is page furniture (header/footer), proposed as an Artifact
- for list items: the list they belong to and their marker
- for tables: rows, cols and the cells (grid position, spans, header kind, bbox, text, and
  `bold`: the share of the cell's characters set in a bold font, a header hint Docling ignores)

This is the "proposal" the reviewer will later correct in the UI.
"""

from __future__ import annotations

import contextlib
import ctypes
import functools
import re
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw
from docling.datamodel.accelerator_options import AcceleratorDevice
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import (
    BoundingBox,
    ContentLayer,
    CoordOrigin,
    DocItem,
    ListGroup,
    ListItem,
    TableItem,
)

from pdf_accessibility_review.contents import read_lines
from pdf_accessibility_review.form_fields import drop_shown_values, refuse_xfa_only
from pdf_accessibility_review.from_tags import _own_box
from pdf_accessibility_review.heading_levels import STYLED, read_styles
from pdf_accessibility_review.hub import cache_first, offline
from pdf_accessibility_review.pdfium_guard import one_at_a_time


def _outer_list(item: ListItem, doc) -> str | None:
    """The outermost list group the item is in: a list nested in a list item is part of the
    outer list (its items' indents give their levels)."""
    ref = item.parent
    try:
        node = ref.resolve(doc) if ref else None
        while node is not None and node.parent is not None:
            up = node.parent.resolve(doc)
            if isinstance(up, ListItem) and up.parent is not None:
                ref, node = up.parent, up.parent.resolve(doc)
            elif isinstance(up, ListGroup):
                ref, node = node.parent, up
            else:
                break
    except (AttributeError, IndexError, ValueError):
        pass
    return ref.cref if ref else None


@dataclass
class Block:
    order: int
    type: str
    page: int
    bbox: list[float]  # [x0, y0, x1, y1] in PDF points, origin bottom-left
    text: str
    level: int | None = None
    # page furniture (headers, footers, page numbers): proposed as Artifact
    artifact: bool = False
    # list items: the list they belong to (Docling group ref) and their marker ("1.", "•")
    list_id: str | None = None
    marker: str | None = None
    # tables: grid size and cells
    rows: int | None = None
    cols: int | None = None
    cells: list[dict] | None = None
    # tables of contents: the lines of the page under the bbox ({"text", "bbox", "bold"})
    lines: list[dict] | None = None
    # headings and paragraphs: how they are printed (`heading_levels.read_styles`)
    style: dict | None = None
    # Docling gave no text; `text` was read from the PDF's text layer under the bbox.
    text_from_pdf: bool = False


@dataclass
class DetectionResult:
    source: str
    pages: list[dict]  # [{"page": 1, "width": ..., "height": ...}]
    blocks: list[Block] = field(default_factory=list)
    seconds: float = 0.0

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "pages": self.pages,
            "seconds": round(self.seconds, 2),
            "blocks": [asdict(b) for b in self.blocks],
        }


@functools.lru_cache(maxsize=4)
def _converter(heading_levels: bool) -> DocumentConverter:
    """Cached: a long-lived process (the server's model worker) loads the models once."""
    opts = PdfPipelineOptions()
    # Never replace real text. Scanned pages get theirs before detection (`recognise`).
    opts.do_ocr = False
    opts.do_table_structure = True
    # Docling would pick a graphics chip when there is one, and on a Mac that can propose a
    # different, wrong structure. Every computer must get what the quality gate checked.
    opts.accelerator_options.device = AcceleratorDevice.CPU
    opts.heading_hierarchy_options.enabled = heading_levels
    converter = DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)}
    )

    def load(local_only: bool) -> None:
        # Loads the layout and table models now, from the cache without asking the Hub; online
        # only to download them the first time (see hub.py).
        with offline() if local_only else contextlib.nullcontext():
            converter.initialize_pipeline(InputFormat.PDF)

    cache_first(load, "Docling layout and table models")
    return converter


def _bottom_left(bb: BoundingBox, page_height: float) -> list[float]:
    if bb.coord_origin != CoordOrigin.BOTTOMLEFT:
        bb = bb.to_bottom_left_origin(page_height)
    return [round(v, 2) for v in (bb.l, bb.b, bb.r, bb.t)]


def _table_cells(item: TableItem, page_height: float) -> list[dict]:
    """One dict per *distinct* cell (Docling repeats spanned cells in its grid)."""
    seen, cells = set(), []
    for c in item.data.table_cells:
        key = (c.start_row_offset_idx, c.start_col_offset_idx)
        if key in seen:
            continue
        seen.add(key)
        header = "column" if c.column_header else "row" if c.row_header else None
        cells.append(
            {
                "row": c.start_row_offset_idx,
                "col": c.start_col_offset_idx,
                "row_span": c.end_row_offset_idx - c.start_row_offset_idx,
                "col_span": c.end_col_offset_idx - c.start_col_offset_idx,
                "bbox": _bottom_left(c.bbox, page_height) if c.bbox else None,
                "header": header,
                "text": c.text,
            }
        )
    cells.sort(key=lambda c: (c["row"], c["col"]))
    return cells


_BOLD_NAME = re.compile(
    r"bold|black|heavy|semibold|demibold|extrabold|ultrabold", re.IGNORECASE
)


def _page_chars(textpage) -> list[tuple[float, float, bool]]:
    """(x, y) centre and boldness of every non-space character, in PDF user space."""
    raw = textpage.raw
    out = []
    name = ctypes.create_string_buffer(256)
    flags = ctypes.c_int()
    left, right, bottom, top = (ctypes.c_double() for _ in range(4))
    bold_by_name: dict[bytes, bool] = {}
    for i in range(pdfium_raw.FPDFText_CountChars(raw)):
        if chr(pdfium_raw.FPDFText_GetUnicode(raw, i)).isspace():
            continue
        if not pdfium_raw.FPDFText_GetCharBox(raw, i, left, right, bottom, top):
            continue
        pdfium_raw.FPDFText_GetFontInfo(raw, i, name, 256, ctypes.byref(flags))
        key = name.value
        if key not in bold_by_name:
            bold_by_name[key] = bool(_BOLD_NAME.search(key.decode("latin-1")))
        bold = bold_by_name[key] or pdfium_raw.FPDFText_GetFontWeight(raw, i) >= 600
        out.append(
            ((left.value + right.value) / 2, (bottom.value + top.value) / 2, bold)
        )
    return out


@one_at_a_time
def _add_bold_shares(pdf: Path, blocks: list[Block]) -> None:
    """Set each table cell's `bold`: share of its characters in a bold font (None if no text)."""
    pages = {b.page for b in blocks if b.cells}
    if not pages:
        return
    doc = pdfium.PdfDocument(str(pdf))
    tol = 2.0
    try:
        pdf_pages = {no: doc[no - 1] for no in pages}
        chars = {no: _page_chars(p.get_textpage()) for no, p in pdf_pages.items()}
        for b in blocks:
            for c in b.cells or []:
                if not c.get("bbox"):
                    c["bold"] = None
                    continue
                box = _own_box(pdf_pages[b.page], c["bbox"])
                inside = [
                    bold
                    for x, y, bold in chars[b.page]
                    if box[0] - tol <= x <= box[2] + tol
                    and box[1] - tol <= y <= box[3] + tol
                ]
                c["bold"] = round(sum(inside) / len(inside), 2) if inside else None
    finally:
        doc.close()


# Blocks Docling returns without text although the page has text under them: formulas (unless
# its formula model runs) and tables of contents. The writer tags whatever is in the box, so the
# reviewer must see the same: fill `text` from the PDF's text layer.
FILL_TEXT_TYPES = {
    "formula",
    "document_index",
    "code",
    "text",
    "paragraph",
    "caption",
    "footnote",
    "section_header",
    "title",
    "list_item",
    "reference",
}


def clean_text(raw: str) -> str:
    """Text-layer characters as a reader gets them: control, private-use and unassigned
    characters (fonts without a proper Unicode map) shown as U+FFFD, invisible format characters
    (soft hyphen, zero-width joiner) dropped, whitespace collapsed."""
    out = []
    for ch in raw:
        category = unicodedata.category(ch)
        if ch in "\r\n\t ":
            out.append(" ")
        elif category == "Cf":
            continue
        elif category in ("Cc", "Co", "Cn", "Cs"):
            out.append("\ufffd")
        else:
            out.append(ch)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _fill_missing_text(pdf: Path, blocks: list[Block]) -> None:
    empty = [b for b in blocks if b.type in FILL_TEXT_TYPES and not b.text.strip()]
    for b, text in zip(
        empty, _texts_under(pdf, [(b.page, b.bbox) for b in empty]), strict=True
    ):
        b.text = text
        b.text_from_pdf = True


def missing_text(blocks: list[dict]) -> list[dict]:
    """Stored blocks (blocks.json) that need their text read from the page: what detection now
    does, and documents processed before that still lack."""
    return [
        b
        for b in blocks
        if b.get("type") in FILL_TEXT_TYPES
        and not (b.get("text") or "").strip()
        and not b.get("text_from_pdf")
    ]


def fill_missing_text(pdf: Path, blocks: list[dict]) -> int:
    """`missing_text` for stored blocks, in place, and the lines of tables of contents. Returns how
    many texts were filled."""
    empty = missing_text(blocks)
    for b, text in zip(
        empty, _texts_under(pdf, [(b["page"], b["bbox"]) for b in empty]), strict=True
    ):
        b["text"] = text
        b["text_from_pdf"] = True
    contents = [
        b
        for b in blocks
        if b.get("type") == "document_index" and b.get("lines") is None
    ]
    found = read_lines(pdf, [(b["page"], b["bbox"]) for b in contents])
    for b, lines in zip(contents, found, strict=True):
        b["lines"] = lines
    return len(empty)


@one_at_a_time
def _texts_under(pdf: Path, boxes: list[tuple[int, list[float]]]) -> list[str]:
    """The text layer under each (page, bbox), cleaned like Docling's text."""
    if not boxes:
        return []
    doc = pdfium.PdfDocument(str(pdf))
    try:
        pages: dict[int, tuple] = {}
        out = []
        for page, bbox in boxes:
            if page not in pages:
                pages[page] = doc[page - 1], doc[page - 1].get_textpage()
            pdf_page, textpage = pages[page]
            raw = textpage.get_text_bounded(*_own_box(pdf_page, bbox))
            out.append(clean_text(raw))
        return out
    finally:
        doc.close()


def _part_texts(text: str, spans: list[tuple[int, int]]) -> list[str]:
    """The text of each part of an item that goes over a page or column; `spans` are their places
    in `text`. All of it for each part when the places don't cover the text one after the other."""
    edges = [0, *(edge for span in spans for edge in span), len(text)]
    if len(spans) < 2 or edges != sorted(edges) or spans[-1][1] != len(text):
        return [text] * len(spans)
    return [text[start:end].strip() for start, end in spans]


def detect(pdf: str | Path, *, heading_levels: bool = True) -> DetectionResult:
    pdf = Path(pdf)
    refuse_xfa_only(pdf)
    t0 = time.perf_counter()
    doc = _converter(heading_levels).convert(pdf).document
    seconds = time.perf_counter() - t0

    pages = [
        {"page": no, "width": p.size.width, "height": p.size.height}
        for no, p in sorted(doc.pages.items())
    ]
    heights = {p["page"]: p["height"] for p in pages}

    result = DetectionResult(source=str(pdf), pages=pages, seconds=seconds)
    order = 0
    for item, _depth in doc.iterate_items(
        with_groups=False, included_content_layers=set(ContentLayer)
    ):
        if not isinstance(item, DocItem) or not item.prov:
            continue
        texts = _part_texts(
            getattr(item, "text", "") or "", [tuple(p.charspan) for p in item.prov]
        )
        for prov, text in zip(
            item.prov, texts, strict=True
        ):  # an item can span several pages
            height = heights[prov.page_no]
            extra: dict = {}
            if isinstance(item, ListItem):
                extra["list_id"] = _outer_list(item, doc)
                extra["marker"] = item.marker or None
            if isinstance(item, TableItem) and len(item.prov) == 1:
                extra["rows"] = item.data.num_rows
                extra["cols"] = item.data.num_cols
                extra["cells"] = _table_cells(item, height)
            result.blocks.append(
                Block(
                    order=order,
                    type=str(
                        item.label.value if hasattr(item.label, "value") else item.label
                    ),
                    page=prov.page_no,
                    bbox=_bottom_left(prov.bbox, height),
                    text=text,
                    level=getattr(item, "level", None),
                    artifact=item.content_layer != ContentLayer.BODY,
                    **extra,
                )
            )
            order += 1
    result.blocks = drop_shown_values(pdf, result.blocks)
    _add_bold_shares(pdf, result.blocks)
    _fill_missing_text(pdf, result.blocks)
    contents = [b for b in result.blocks if b.type == "document_index"]
    found = read_lines(pdf, [(b.page, b.bbox) for b in contents])
    for b, lines in zip(contents, found, strict=True):
        b.lines = lines
    printed = [b for b in result.blocks if b.type in STYLED and not b.artifact]
    styles = read_styles(pdf, [(b.page, b.bbox) for b in printed])
    for b, style in zip(printed, styles, strict=True):
        b.style = style
    return result
