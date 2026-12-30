"""Tables of contents: the detector's one box -> one entry per title, each at its depth.

In the reviewed document a table of contents is an L with the role TOC, whose items are its
entries: the review screen edits it like any list, page parts are joined and nested like any list,
and at export `semantic_tags` turns L into TOC and LI into TOCI.

Docling finds where the contents are, but on a full page its grid mixes up the lines. So the lines
are read from the PDF's own text layer (`read_lines`, stored with the block at detection), and
`entries` makes entries of them. Docling gives the index at the back of a book the same type. Page
numbers only grow down a table of contents, and jump about in an index: that tells them apart,
and an index stays a paragraph.
"""

from __future__ import annotations

import ctypes
import itertools
import re
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw

from pdf_accessibility_review.from_tags import _display_transform
from pdf_accessibility_review.lists import (
    INDENT_TOL,
    MAX_LEVEL,
    ROMAN,
    infer_levels,
    ladder_of,
    level_of,
    matching_level,
    normalized,
)
from pdf_accessibility_review.pdfium_guard import one_at_a_time

_BOLD = re.compile(r"bold|black|heavy", re.IGNORECASE)
_PAGE = re.compile(r"(?:^|[\s.\u2026\u00b7_-])(\d{1,4}|[ivxlc]{1,7})$", re.IGNORECASE)
_LEADERS = re.compile(r"(?:\s*[.\u2026\u00b7_]){4,}\s*")
# A line that ends like this goes on: "Planning &", "The end of".
_GOES_ON = re.compile(
    r"(?:[&,/-]|\b(?:and|or|of|the|a|an|for|to|in|on|with|by))$", re.IGNORECASE
)
# "4", "4.2.1", "A.1", "Chapter 4": the number of parts is the depth.
_SECTION = re.compile(
    r"(?:(?:chapter|part|section|appendix)\s+)?((?:\d{1,3}|[A-Z])(?:\.\d{1,3})*)[.:]?\s",
    re.IGNORECASE,
)
MIN_ENTRIES = 3
# A title that goes on to the next line reaches at least this far across the block; one without a
# page number ("Part One") ends well before.
WRAPS_AT = 0.55


@one_at_a_time
def read_lines(pdf: Path, boxes: list[tuple[int, list[float]]]) -> list[list[dict]]:
    """For each (page, bbox), the lines of text whose middle is in it, from the top:
    {"text", "bbox", "bold"}, in displayed page space."""
    if not boxes:
        return []
    doc = pdfium.PdfDocument(str(pdf))
    try:
        pages: dict[int, list] = {}
        for page, _ in boxes:
            if page not in pages:
                pages[page] = _chars(doc[page - 1])
        return [_lines(pages[page], bbox) for page, bbox in boxes]
    finally:
        doc.close()


def _chars(page) -> list[tuple[str, float, float, float, float, bool, int]]:
    """Every visible character: (char, left, right, baseline, font size, bold, place in the text,
    where a space counts as a place)."""
    textpage = page.get_textpage()  # keep it: `raw` is freed with it
    raw = textpage.raw
    show = _display_transform(page)
    left, right, bottom, top, x, y = (ctypes.c_double() for _ in range(6))
    name, flags = ctypes.create_string_buffer(256), ctypes.c_int()
    out = []
    for i in range(pdfium_raw.FPDFText_CountChars(raw)):
        c = chr(pdfium_raw.FPDFText_GetUnicode(raw, i))
        if c.isspace() or not c.isprintable():
            continue
        pdfium_raw.FPDFText_GetCharBox(raw, i, left, right, bottom, top)
        pdfium_raw.FPDFText_GetCharOrigin(raw, i, x, y)
        pdfium_raw.FPDFText_GetFontInfo(raw, i, name, 256, ctypes.byref(flags))
        x0, _ = show(left.value, bottom.value)
        x1, _ = show(right.value, top.value)
        bold = bool(_BOLD.search(name.value.decode("latin-1")))
        size = pdfium_raw.FPDFText_GetFontSize(raw, i)
        height = max(size, abs(top.value - bottom.value), 1.0)
        base = show(x.value, y.value)[1]
        out.append((c, min(x0, x1), max(x0, x1), base, height, bold, i))
    return out


def _lines(chars: list, bbox: list[float]) -> list[dict]:
    x0, y0, x1, y1 = bbox
    inside = [
        c
        for c in chars
        if x0 - 2 <= (c[1] + c[2]) / 2 <= x1 + 2 and y0 <= c[3] + c[4] * 0.3 <= y1
    ]
    inside.sort(key=lambda c: -c[3])
    rows: list[list] = []
    for c in inside:
        if rows and rows[-1][0][3] - c[3] <= 0.4 * max(c[4], rows[-1][0][4]):
            rows[-1].append(c)
        else:
            rows.append([c])
    out = []
    for row in _with_small_marks(rows):
        base = row[0][3]
        row.sort(key=lambda c: c[1])
        text = row[0][0]
        for a, b in itertools.pairwise(row):
            # The text layer says where words end; between pieces it keeps apart, the distance.
            apart = (
                b[6] != a[6] + 1 if 0 < b[6] - a[6] < 4 else b[1] - a[2] > 0.2 * b[4]
            )
            text += (" " if apart else "") + b[0]
        words = [c for c in row if c[0].isalnum()] or row
        size = max(c[4] for c in words)
        out.append(
            {
                "text": text,
                "bbox": [
                    round(v, 2)
                    for v in (
                        row[0][1],
                        base - 0.2 * size,
                        max(c[2] for c in row),
                        base + 0.75 * size,
                    )
                ],
                "bold": 2 * sum(c[5] for c in words) > len(words),
            }
        )
    return out


def _with_small_marks(rows: list[list]) -> list[list]:
    """Put a raised or lowered mark (the 2 of "x\u00b2") back into the line it belongs to."""
    out: list[list] = []
    for i, row in enumerate(rows):
        near = [r for r in (out[-1:] + rows[i + 1 : i + 2]) if len(r) > len(row)]
        home = min(near, key=lambda r: abs(r[0][3] - row[0][3]), default=None)
        if (
            home is not None
            and len(row) <= 4
            and abs(home[0][3] - row[0][3]) < 0.6 * home[0][4]
        ):
            home.extend(row)
        else:
            out.append(row)
    return out


def page_number(text: str) -> str | None:
    """The page number a line of a table of contents ends with, if any."""
    m = _PAGE.search(text)
    if m and (m.group(1).isdigit() or ROMAN.match(m.group(1).lower())):
        return m.group(1)
    return None


def _growing(numbers: list[str]) -> bool:
    pages = [int(n) for n in numbers if n.isdigit()]
    pairs = list(itertools.pairwise(pages))
    return sum(a <= b for a, b in pairs) >= 0.9 * len(pairs)


def _join(lines: list[dict]) -> dict:
    boxes = [r["bbox"] for r in lines]
    return {
        "text": " ".join(r["text"] for r in lines),
        "bbox": [
            boxes[0][0],  # where it starts: a line it wraps to is often further in
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        ],
        "bold": lines[0]["bold"],
    }


def entries(block: dict) -> list[dict] | None:
    """The entries of a contents block as list items ({"bbox", "text", "level"}), or None when its
    lines don't read as a table of contents.

    A line that ends with a page number ends an entry. Lines before it that reach far across, set
    like it, or that plainly go on, are the start of its title. Lines in plain type under a bold entry say more about that
    entry. Any other line without a number is an entry of its own ("Part One")."""
    lines = block.get("lines") or []
    numbers = [n for r in lines if (n := page_number(r["text"]))]
    if (
        len(numbers) < MIN_ENTRIES
        or not _growing(numbers)
        # two entries side by side: these lines are not entries
        or any(len(_LEADERS.findall(r["text"])) > 1 for r in lines)
    ):
        return None
    left, _, right, _ = block["bbox"]
    found: list[list[dict]] = []
    waiting: list[dict] = []

    def settle(rows: list[dict]) -> None:
        for r in rows:
            if found and found[-1][0]["bold"] and not r["bold"]:
                found[-1].append(r)
            else:
                found.append([r])

    def goes_on(r: dict, after: dict) -> bool:
        return r["bold"] == after["bold"] and (
            r["bbox"][2] > left + WRAPS_AT * (right - left)
            or bool(_GOES_ON.search(r["text"]))
            or after["text"][0].islower()
        )

    for r in lines:
        if not page_number(r["text"]):
            waiting.append(r)
            continue
        at = len(waiting)
        while at and goes_on(waiting[at - 1], [*waiting, r][at]):
            at -= 1
        settle(waiting[:at])
        found.append([*waiting[at:], r])
        waiting = []
    settle(waiting)
    items = [
        {"bbox": e["bbox"], "text": _LEADERS.sub(" ", e["text"]).strip()}
        for e in map(_join, found)
    ]
    # Until here a box starts where its first line does; the writer needs the whole of every line.
    if not _levels_by_number(items):
        infer_levels(items)
    _set_levels(items, normalized([level_of(it) for it in items]))
    for item, rows in zip(items, found, strict=True):
        item["bbox"][0] = min(r["bbox"][0] for r in rows)
    return items


def _set_levels(items: list[dict], levels: list[int]) -> None:
    for it, level in zip(items, levels, strict=True):
        it.pop("level", None)
        if level:
            it["level"] = level


def _levels_by_number(items: list[dict]) -> bool:
    """Set the levels from the section numbers, when most entries have one. Safer than the
    indents: margins differ between left and right pages. An entry without a number is at the
    level of one that starts where it does."""
    depth = [
        min(m.group(1).count("."), MAX_LEVEL)
        if (m := _SECTION.match(it["text"]))
        else None
        for it in items
    ]
    if sum(d is not None for d in depth) < 0.7 * len(items) or not any(depth):
        return False
    at = [
        (it["bbox"][0], d) for it, d in zip(items, depth, strict=True) if d is not None
    ]
    for it, d in zip(items, depth, strict=True):
        if d is None:
            x = it["bbox"][0]
            d = next((k for lx, k in at if abs(lx - x) <= INDENT_TOL), 0)
        it["level"] = d
    return True


def continue_levels(before: list[dict], items: list[dict]) -> None:
    """Set the levels of entries that go on from those `before` them, on the page before."""
    if not _levels_by_number(items):
        level = matching_level(before, items[0]["bbox"][0])
        infer_levels(items, None if level is None else ladder_of(before)[: level + 1])
    last = level_of(before[-1])
    levels = []
    for it in items:
        last = min(level_of(it), last + 1)
        levels.append(last)
    _set_levels(items, levels)
