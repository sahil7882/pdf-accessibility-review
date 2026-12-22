"""Give characters with no Unicode meaning the text a reviewer chose, in the font's ToUnicode map.

PDF/UA-1 (7.21.7) wants every character drawn to map to Unicode, and veraPDF checks exactly that
map: an ActualText span does not satisfy it. So the reviewer's text goes where readers and the
check both look, the font's ToUnicode CMap:

- a font with a map gets a new `bfchar` block appended before `endcmap`; a later entry for the
  same code wins (pdfium and veraPDF both read it that way), so a wrong mapping is replaced too
- a font without one gets a new map with only the reviewer's entries; for every other code,
  readers keep using the font's encoding, as before

Only the font dictionary changes: the drawing does not use ToUnicode, so pixels stay the same.
The extracted text changes on purpose, for those characters only. A map shared by several fonts
is copied, so fonts the reviewer did not touch keep theirs.

Each entry in the reviewed document: {"font": name as in the font report, "code": int,
"text": str}.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

import pikepdf

from pdf_accessibility_review.fonts import code_width, font_dicts

MAX_TEXT = (
    32  # characters of text for one character code (ligatures, symbols: a few at most)
)
_FORBIDDEN = {"\u0000", "﻿", "￾"}  # 7.21.7-2


def text_problem(text: object) -> str | None:
    """Why a reviewer's text can't be written into a ToUnicode map, or None."""
    if not isinstance(text, str) or not text:
        return "the text is empty"
    if len(text) > MAX_TEXT:
        return f"the text is longer than {MAX_TEXT} characters"
    if any(ch in _FORBIDDEN for ch in text):
        return "the text contains a character PDF/UA forbids in a Unicode map"
    if re.search(r"[\ud800-\udfff]", text):
        return "the text contains an unpaired surrogate"
    return None


@dataclass
class UnicodeResult:
    mapped: int = 0  # (font, code) entries written
    skipped: list[str] = field(
        default_factory=list
    )  # one line per entry not written, and why


_NEW_CMAP = """/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def
/CMapName /Adobe-Identity-UCS def
/CMapType 2 def
1 begincodespacerange
<{lo}> <{hi}>
endcodespacerange
endcmap
CMapName currentdict /CMap defineresource pop
end
end
"""


def _bfchar(entries: list[tuple[int, str]], width: int) -> bytes:
    lines = []
    for start in range(0, len(entries), 100):  # at most 100 entries per block
        block = entries[start : start + 100]
        lines.append(f"{len(block)} beginbfchar")
        for code, text in block:
            lines.append(
                f"<{code:0{2 * width}X}> <{text.encode('utf-16-be').hex().upper()}>"
            )
        lines.append("endbfchar")
    return ("\n".join(lines) + "\n").encode("ascii")


def add_unicode(pdf: pikepdf.Pdf, characters: list[dict] | None) -> UnicodeResult:
    """Write the reviewer's text for each (font, code) into that font's ToUnicode map."""
    result = UnicodeResult()
    if not characters:
        return result
    fonts = font_dicts(pdf, as_verapdf=True)
    wanted: dict[str, dict[int, str]] = defaultdict(dict)
    for c in characters:
        font, code, text = c.get("font"), c.get("code"), c.get("text")
        problem = text_problem(text)
        if problem:
            result.skipped.append(f"{font} code {code}: {problem}")
        elif font not in fonts:
            result.skipped.append(f"{font} code {code}: the font is not in the file")
        elif font == "null" and len(fonts[font]) > 1:
            result.skipped.append(
                f"{font} code {code}: several fonts have no name, so its font is unclear"
            )
        else:
            wanted[font][int(code)] = text
    for name, codes in wanted.items():
        found = fonts[name]
        width = code_width(found[0])
        if width is None or any(code_width(f) != width for f in found):
            result.skipped += [
                f"{name} code {code}: its font uses a character encoding this tool does "
                "not change"
                for code in codes
            ]
            continue
        entries = sorted((c, t) for c, t in codes.items() if c < 256**width)
        result.skipped += [
            f"{name} code {c}: the code does not fit its font"
            for c in codes
            if c >= 256**width
        ]
        if not entries:
            continue
        block = _bfchar(entries, width)
        written = False
        for f in found:
            old = f.get("/ToUnicode")
            if isinstance(old, pikepdf.Stream):
                data = old.read_bytes()
                end = data.rfind(b"endcmap")
                if end < 0:
                    continue  # not a CMap we can extend; reported below if no font took it
                f.ToUnicode = pdf.make_stream(data[:end] + block + data[end:])
            else:
                lo, hi = "00" * width, "FF" * width
                cmap = _NEW_CMAP.format(lo=lo, hi=hi).encode("ascii")
                end = cmap.rfind(b"endcmap")
                f.ToUnicode = pdf.make_stream(cmap[:end] + block + cmap[end:])
            written = True
        if written:
            result.mapped += len(entries)
        else:
            result.skipped += [
                f"{name} code {c}: its existing Unicode map could not be extended"
                for c, _ in entries
            ]
    return result
