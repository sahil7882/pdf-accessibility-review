"""Heading levels from how the headings are printed, and which "headings" may not be any.

The layout model finds headings well, but calls nearly all of them level 1. A reader sees the levels:
headings printed alike belong together, and larger, capital or bold ones rank higher; section numbers
("3.2") say the level themselves. `read_styles` reads the print style under each block,
`set_levels` ranks the headings by it.

Some list items and sentences are proposed as headings too. They keep a heading tag and get the flag
`heading-doubtful`: only a person takes a heading away.
"""

from __future__ import annotations

import ctypes
import re
from collections import Counter
from pathlib import Path
from typing import NamedTuple

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw

from pdf_accessibility_review.from_tags import _own_box
from pdf_accessibility_review.pdfium_guard import one_at_a_time

HEADINGS = {"title", "section_header"}
STYLED = HEADINGS | {"text", "paragraph"}  # the text shows what body text looks like
MAX_LEVEL = 6
FLAG = {
    "code": "heading-doubtful",
    "level": "confirm",
    "message": "This may be a list item or a sentence, not a heading. If so, change its tag to P.",
}

_CHARS = 120  # the style of a block shows in its first characters
_BODY_CHARS = 100  # about a line of text, to know what body text looks like
_BOLD = re.compile(rb"bold|black|heavy|demi", re.IGNORECASE)
_ITALIC = re.compile(rb"ital|obliq", re.IGNORECASE)
_SAME_SIZE = 0.5  # points
_SAME_SIZE_READ = 0.12  # share: the size of text read from a picture is an estimate
_INVISIBLE = 3  # the rendering mode of text laid over a scan
_NUMBER = re.compile(r"(\d+(?:\.\d+)*)\.?\s+\S|([A-Z](?:\.\d+)+)\.?\s|([A-Z])\.\s")
_LABEL = re.compile(r"([^\W\d_]+) (\d+[a-z]?)\b")  # "Chapter 2", "Goal 1b"


# --- reading the style -----------------------------------------------------------------------


def unstyled(blocks: list[dict]) -> list[dict]:
    """Stored blocks (blocks.json) made before styles were read."""
    return [
        b
        for b in blocks
        if b["type"] in STYLED and not b.get("artifact") and "style" not in b
    ]


def fill_styles(pdf: Path, blocks: list[dict]) -> int:
    """Read the style of stored blocks that lack it, in place. Returns how many."""
    missing = unstyled(blocks)
    styles = read_styles(pdf, [(b["page"], b["bbox"]) for b in missing])
    for b, style in zip(missing, styles, strict=True):
        b["style"] = style
    return len(missing)


@one_at_a_time
def read_styles(pdf: Path, boxes: list[tuple[int, list[float]]]) -> list[dict | None]:
    """How the text under each (page, bbox) is printed, by most of its first characters:
    {"size": points, "bold", "italic", "colour": [r, g, b] in eighths, "read": the text is an
    invisible layer over a picture}. None without text."""
    if not boxes:
        return []
    by_page: dict[int, list[int]] = {}
    for i, (page, _) in enumerate(boxes):
        by_page.setdefault(page, []).append(i)
    out: list[dict | None] = [None] * len(boxes)
    doc = pdfium.PdfDocument(str(pdf))
    try:
        for page, here in by_page.items():
            pdf_page = doc[page - 1]
            textpage = pdf_page.get_textpage()
            chars = _centres(textpage.raw)
            for i in here:
                x0, y0, x1, y1 = _own_box(pdf_page, boxes[i][1])
                inside = [
                    k
                    for k, x, y in chars
                    if x0 - 1 <= x <= x1 + 1 and y0 - 1 <= y <= y1 + 1
                ]
                found = Counter(_char_style(textpage.raw, k) for k in inside[:_CHARS])
                if found:
                    size, bold, italic, colour, read = found.most_common(1)[0][0]
                    out[i] = {
                        "size": size,
                        "bold": bold,
                        "italic": italic,
                        "colour": list(colour),
                        "read": read,
                    }
    finally:
        doc.close()
    return out


def _centres(raw) -> list[tuple[int, float, float]]:
    """(index, x, y) of every character that is not a space."""
    left, right, bottom, top = (ctypes.c_double() for _ in range(4))
    out = []
    for k in range(pdfium_raw.FPDFText_CountChars(raw)):
        if chr(pdfium_raw.FPDFText_GetUnicode(raw, k)).isspace():
            continue
        if pdfium_raw.FPDFText_GetCharBox(raw, k, left, right, bottom, top):
            x, y = (left.value + right.value) / 2, (bottom.value + top.value) / 2
            out.append((k, x, y))
    return out


def _char_style(raw, k: int) -> tuple[float, bool, bool, tuple[int, ...], bool]:
    name, flags = ctypes.create_string_buffer(256), ctypes.c_int()
    pdfium_raw.FPDFText_GetFontInfo(raw, k, name, 256, ctypes.byref(flags))
    matrix = pdfium_raw.FS_MATRIX()
    pdfium_raw.FPDFText_GetMatrix(raw, k, matrix)
    # Many programs set a font of size 1 and scale it; turned text has its scale in b.
    scale = max(abs(matrix.a), abs(matrix.b)) or 1
    size = pdfium_raw.FPDFText_GetFontSize(raw, k) * scale
    r, g, b, a = (ctypes.c_uint() for _ in range(4))
    pdfium_raw.FPDFText_GetFillColor(raw, k, r, g, b, a)
    return (
        round(size * 2) / 2,
        bool(_BOLD.search(name.value))
        or pdfium_raw.FPDFText_GetFontWeight(raw, k) >= 600,
        bool(_ITALIC.search(name.value)),
        (r.value // 32, g.value // 32, b.value // 32),
        pdfium_raw.FPDFTextObj_GetTextRenderMode(
            pdfium_raw.FPDFText_GetTextObject(raw, k)
        )
        == _INVISIBLE,
    )


# --- the levels ------------------------------------------------------------------------------


class _Style(NamedTuple):
    size: float
    bold: bool
    italic: bool
    colour: tuple[int, ...]
    capitals: bool
    read: bool

    def as_large_as(self, other: _Style) -> bool:
        """Whether the sizes count as the same, `other` being the smaller one."""
        near = _SAME_SIZE_READ * self.size if self.read and other.read else _SAME_SIZE
        return self.size - other.size <= near


def set_levels(elements: list[dict]) -> None:
    """Set the `level` of the headings in `elements` (reading order; `_style`: what `read_styles`
    found) and flag the doubtful ones. Without styles, or when no heading looks like one, the
    levels stay."""
    headings = [i for i, e in enumerate(elements) if e["type"] == "H"]
    styles: dict[int, _Style] = {}
    body: Counter[_Style] = Counter()
    for i, e in enumerate(elements):
        if e["type"] not in "HP" or not (s := e.get("_style")):
            continue
        text = e["text"]
        capitals = len(text) > 3 and text.isupper()
        colour = tuple(s["colour"])
        styles[i] = _Style(
            s["size"], s["bold"], s["italic"], colour, capitals, s["read"]
        )
        if e["type"] == "P":
            body[styles[i]] += len(text)
    if not any(i in styles for i in headings):
        return
    texts = {i: " ".join(elements[i]["text"].split()) for i in headings}
    usual, length = body.most_common(1)[0] if body else (None, 0)
    if length < _BODY_CHARS:
        usual = None  # slides, for example
    doubtful = _doubtful(headings, texts, styles, usual)
    sure = [i for i in headings if i not in doubtful]
    if not sure:
        return
    levels = _without_gaps(sure, _ranked(sure, texts, styles))
    above = 1
    for i in headings:
        if i in doubtful:
            elements[i]["level"] = min(above + 1, MAX_LEVEL)
            elements[i].setdefault("review", []).append(dict(FLAG))
        else:
            elements[i]["level"] = above = levels[i]


def _doubtful(
    headings: list[int],
    texts: dict[int, str],
    styles: dict[int, _Style],
    body: _Style | None,
) -> set[int]:
    def like_body(i: int) -> bool:
        s = styles.get(i)
        return (
            s is not None
            and body is not None
            and s.as_large_as(body)
            and s.bold <= body.bold
            and s.colour == body.colour
            and not s.capitals
        )

    labels = _labels(texts)
    out = set()
    for i in headings:
        text = texts[i]
        words, sentence = len(text.split()), text.endswith(".")
        parts = _parts(text)
        if i in labels or (
            parts and (not like_body(i) or (parts > 1 and not sentence))
        ):
            continue
        large = i in styles and body is not None and styles[i].size > body.size * 1.3
        if (
            (words > 14 and not large)
            or (like_body(i) and (sentence or words > 8))
            or (sentence and words > 6)
        ):
            out.add(i)
    # Three or more in a row that look like body text, with nothing in between, are a list.
    run: list[int] = []
    for i in [*headings, None]:
        goes_on = run and i == run[-1] + 1 and styles.get(i) == styles.get(run[-1])
        if run and not goes_on:
            if len(run) >= 3 and like_body(run[0]):
                out.update(k for k in run if k not in labels)
            run = []
        if i is not None:
            run.append(i)
    return out


def _labels(texts: dict[int, str]) -> set[int]:
    """Headings that start with a word and a number, when three or more do with the same word and
    their own numbers: "Service 1 ...", "Service 2 ..."."""
    found: dict[str, dict[int, str]] = {}
    for i, text in texts.items():
        if m := _LABEL.match(text):
            found.setdefault(m[1].lower(), {})[i] = m[2]
    return {i for group in found.values() if len({*group.values()}) >= 3 for i in group}


def _parts(text: str) -> int:
    """How many parts the section number at the start has: 2 for "3.2 Results", 0 without one."""
    m = _NUMBER.match(text)
    return len(next(g for g in m.groups() if g).split(".")) if m else 0


def _ranked(
    headings: list[int], texts: dict[int, str], styles: dict[int, _Style]
) -> dict[int, int]:
    """A level for each heading: by its section number where the document numbers its sections, else
    by its style. The first heading is the title when nothing ranks above it."""

    nothing = _Style(0, False, True, (), False, False)

    def look(i: int) -> _Style:  # what counts: not the colour
        return styles.get(i, nothing)._replace(colour=())

    def height(s: _Style) -> tuple:
        return (s.size, s.capitals, s.bold, not s.italic)

    parts = {i: _parts(texts[i]) for i in headings}
    used = [n for n in parts.values() if n]
    numbered = len(used) >= 4 and max(used) > 1
    by_style = [i for i in headings if not (numbered and parts[i])]
    rank: dict[_Style, int] = {}
    last = None
    for this in sorted({look(i) for i in by_style}, key=height, reverse=True):
        if last is None:
            rank[this] = 0
        else:
            alike = last.as_large_as(this) and height(this)[1:] == height(last)[1:]
            rank[this] = rank[last] + (not alike)
        last = this
    title = headings[0]
    # Alone in the highest style: the styles below start at level 2, as sections of the title.
    only = [i for i in by_style if rank[look(i)] == 0] == [title]
    # Between numbered headings, one without a number goes with those it is printed like, or
    # below them all when it is printed smaller than any.
    lowest = {}
    for i in headings:
        if numbered and parts[i]:
            level = parts[i] + 1
            lowest[level] = min(lowest.get(level, look(i)), look(i), key=height)

    def beside_numbers(i: int) -> int:
        for level, style in sorted(lowest.items()):
            if height(look(i)) >= height(style) or style.as_large_as(look(i)):
                return level
        return max(lowest) + 1

    out = {}
    for i in headings:
        if i == title and i in by_style:
            out[i] = 1
        elif i not in by_style:
            out[i] = parts[i] + 1
        elif numbered:
            out[i] = beside_numbers(i)
        else:
            out[i] = max(2, rank[look(i)] + (1 if only else 2))
    return out


def _without_gaps(headings: list[int], levels: dict[int, int]) -> dict[int, int]:
    """Each heading one level below the nearest one before it that ranks higher."""
    above: list[int] = []
    out = {}
    for i in headings:
        while above and above[-1] >= levels[i]:
            above.pop()
        above.append(levels[i])
        out[i] = min(len(above), MAX_LEVEL)
    return out
