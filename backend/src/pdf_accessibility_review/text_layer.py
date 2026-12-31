"""Put recognised text on scanned pages as an invisible layer, so that it can be tagged.

Each line is written over its place in the picture in rendering mode 3 (neither filled nor
stroked), after the page's own content, which is not touched. The page looks the same; programs
find words where the picture shows them. From there on the PDF is like any other: the layout model
reads the words, and the writer tags them and leaves the picture as an Artifact.

The font is made here. Nothing of it is drawn, so every character is a plain box: as wide as in
common fonts, so that words lie about where they are in the picture, and as high as a letter,
because programs leave out text without a height. Each has its Unicode meaning.
"""

from __future__ import annotations

import struct
import unicodedata
from pathlib import Path

import pikepdf

from pdf_accessibility_review.recognise import used

FONT = "PDFReviewText"
ASCENT, DESCENT = 800, -200
HEIGHT = 700  # of the boxes, from the baseline
_NARROW = set("iljtfrI.,:;'|!()[]/\\-\u2019\u2018`")
_WIDE = set("mwMW@%\u2014")


def _width(c: str) -> int:
    """About how wide a character is in common fonts, in thousandths of the font size."""
    if unicodedata.east_asian_width(c) in "WF":
        return 1000
    if c == " " or c in _NARROW:
        return 300
    if c in _WIDE:
        return 860
    return 680 if c.isupper() else 540


def _clean(text: str) -> str:
    """Without characters PDF/UA forbids in a Unicode map, or that mean nothing."""
    return "".join(
        c
        for c in unicodedata.normalize("NFC", text)
        if c == " " or unicodedata.category(c)[0] not in "CZ"
    )


def add_text_layer(
    src: Path,
    dst: Path,
    lines: list[dict],
    figures: list[tuple[int, list[float]]] | None = None,
) -> int:
    """Write `dst`: `src` with `lines` ({"page", "bbox", "text"}) on it. Returns how many.

    `figures` are (page, box) of pictures in a scan. A tag has to hold something on the page, and a
    part of the page's one image can't be tagged by itself, so each gets an invisible object replacement character."""
    lines = [x | {"text": _clean(x["text"]).strip()} for x in used(lines)]
    lines = [x for x in lines if x["text"]]
    pages = {x["page"] for x in lines}
    marks = [
        {"page": p, "bbox": _middle(box), "text": "\ufffc"}
        for p, box in figures or []
        if p in pages
        and not any(x["page"] == p and _centre_in(x["bbox"], box) for x in lines)
    ]
    ids = {
        c: i
        for i, c in enumerate(sorted({c for x in lines + marks for c in x["text"]}), 1)
    }
    by_page: dict[int, list[dict]] = {}
    for x in lines + marks:
        by_page.setdefault(x["page"], []).append(x)
    with pikepdf.open(src) as pdf:
        if by_page:
            font = _font(pdf, ids)
            for number, here in by_page.items():
                page = pdf.pages[number - 1]
                name = page.add_resource(font, pikepdf.Name.Font, prefix="PDFReview")
                shown = " ".join(_show(x, ids) for x in here)
                turn = " ".join(f"{v:.4f}" for v in from_displayed(page))
                content = f"\nQ q {turn} cm BT 3 Tr {name} 1 Tf {shown} ET Q\n"
                page.contents_add(pdf.make_stream(b"q\n"), prepend=True)
                page.contents_add(pdf.make_stream(content.encode("ascii")))
        pdf.save(dst)
    return len(lines)


def _middle(box: list[float]) -> list[float]:
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return [x - 2, y - 5, x + 2, y + 5]


def _centre_in(inner: list[float], outer: list[float]) -> bool:
    x, y = (inner[0] + inner[2]) / 2, (inner[1] + inner[3]) / 2
    return outer[0] <= x <= outer[2] and outer[1] <= y <= outer[3]


def _show(line: dict, ids: dict[str, int]) -> str:
    x0, y0, x1, y1 = line["bbox"]
    text = line["text"]
    long, high = max(x1 - x0, 0.1), max(y1 - y0, 0.1)
    # Text that runs down the page: the recogniser read it turned.
    turned = high > 1.5 * long and len(text) > 1
    if turned:
        long, high = high, long
    size = high * 1000 / (ASCENT - DESCENT)
    stretch = 100 * long / (sum(map(_width, text)) * size / 1000)
    up = -DESCENT * size / 1000  # from the bottom of the box to the baseline
    if turned:
        matrix = f"0 {-size:.3f} {size:.3f} 0 {x0 + up:.3f} {y1:.3f}"
    else:
        matrix = f"{size:.3f} 0 0 {size:.3f} {x0:.3f} {y0 + up:.3f}"
    codes = "".join(f"{ids[c]:04X}" for c in text)
    return f"{stretch:.2f} Tz {matrix} Tm <{codes}> Tj"


def from_displayed(page: pikepdf.Page) -> tuple[float, ...]:
    """The matrix from displayed page space (/Rotate applied, origin at the visible page's
    bottom-left corner) to the page's own."""
    media, crop = ([float(v) for v in b] for b in (page.mediabox, page.cropbox))
    left, bottom = max(media[0], crop[0]), max(media[1], crop[1])
    right, top = min(media[2], crop[2]), min(media[3], crop[3])
    turn = page.obj.get("/Rotate")
    node = page.obj
    while turn is None and "/Parent" in node:  # inherited
        node = node.Parent
        turn = node.get("/Rotate")
    return {
        0: (1, 0, 0, 1, left, bottom),
        90: (0, 1, -1, 0, right, bottom),
        180: (-1, 0, 0, -1, right, top),
        270: (0, -1, 1, 0, left, top),
    }[int(turn or 0) % 360]


# --- the font --------------------------------------------------------------------------------


def _font(pdf: pikepdf.Pdf, ids: dict[str, int]) -> pikepdf.Object:
    N, D = pikepdf.Name, pikepdf.Dictionary
    widths = [_width(c) for c in ids]
    descriptor = D(
        Type=N.FontDescriptor,
        FontName=N(f"/{FONT}"),
        Flags=4,
        FontBBox=[0, DESCENT, 1000, ASCENT],
        ItalicAngle=0,
        Ascent=ASCENT,
        Descent=DESCENT,
        CapHeight=HEIGHT,
        StemV=80,
        FontFile2=pdf.make_stream(_truetype([500, *widths])),
    )
    cid_font = D(
        Type=N.Font,
        Subtype=N.CIDFontType2,
        BaseFont=N(f"/{FONT}"),
        CIDSystemInfo=D(
            Registry=pikepdf.String("Adobe"),
            Ordering=pikepdf.String("Identity"),
            Supplement=0,
        ),
        CIDToGIDMap=N.Identity,
        DW=500,
        W=pikepdf.Array([1, pikepdf.Array(widths)]),
        FontDescriptor=pdf.make_indirect(descriptor),
    )
    return pdf.make_indirect(
        D(
            Type=N.Font,
            Subtype=N.Type0,
            BaseFont=N(f"/{FONT}"),
            Encoding=N("/Identity-H"),
            DescendantFonts=pikepdf.Array([pdf.make_indirect(cid_font)]),
            ToUnicode=pdf.make_stream(_unicode_map(ids)),
        )
    )


def _unicode_map(ids: dict[str, int]) -> bytes:
    entries = [
        f"<{i:04X}> <{c.encode('utf-16-be').hex().upper()}>" for c, i in ids.items()
    ]
    blocks = [entries[i : i + 100] for i in range(0, len(entries), 100)]
    body = "\n".join(
        f"{len(b)} beginbfchar\n" + "\n".join(b) + "\nendbfchar" for b in blocks
    )
    return (
        "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
        "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"
        f"{body}\nendcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"
    ).encode("ascii")


def _box(width: int) -> bytes:
    """A TrueType glyph: one outline with four corners, given as steps from corner to corner."""
    return struct.pack(
        ">hhhhhHH4B4h4hxx",
        1, 0, 0, width, HEIGHT,
        3, 0, 1, 1, 1, 1,
        0, 0, width, 0,
        0, HEIGHT, 0, -HEIGHT,
    )  # fmt: skip


def _truetype(widths: list[int]) -> bytes:
    """A TrueType font with a box for each width."""
    n = len(widths)
    boxes = [_box(w) for w in widths]
    tables = {
        b"glyf": b"".join(boxes),
        b"head": struct.pack(
            ">IIIIHHQQhhhhHHhhh",
            0x00010000, 0x00010000, 0, 0x5F0F3CF5, 0, 1000, 0, 0,
            0, 0, 1000, HEIGHT, 0, 8, 2, 1, 0,
        ),
        b"hhea": struct.pack(
            ">IhhhHhhhhhhhhhhhH",
            0x00010000, ASCENT, DESCENT, 0, max(widths), *[0] * 11, n,
        ),
        b"hmtx": b"".join(struct.pack(">Hh", w, 0) for w in widths),
        b"loca": struct.pack(f">{n + 1}I", *(len(boxes[0]) * i for i in range(n + 1))),
        b"maxp": struct.pack(">IH13H", 0x00010000, n, 4, 1, *[0] * 11),
    }  # fmt: skip

    def checksum(data: bytes) -> int:
        data += bytes(-len(data) % 4)
        return sum(struct.unpack(f">{len(data) // 4}I", data)) & 0xFFFFFFFF

    power = 1
    while power * 2 <= len(tables):
        power *= 2
    head = struct.pack(
        ">IHHHH",
        0x00010000,
        len(tables),
        power * 16,
        power.bit_length() - 1,
        (len(tables) - power) * 16,
    )
    at = len(head) + 16 * len(tables)
    directory, body = b"", b""
    for tag, data in sorted(tables.items()):
        directory += tag + struct.pack(
            ">III", checksum(data), at + len(body), len(data)
        )
        body += data + bytes(-len(data) % 4)
    return head + directory + body
