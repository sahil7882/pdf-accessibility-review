"""Characters with no Unicode meaning (the reviewer gives their text) and the original's
replacement texts (ActualText) kept through re-tagging."""

from __future__ import annotations

from pathlib import Path

import pikepdf
import pypdfium2 as pdfium
import pytest

from pdf_accessibility_review import fonts as fonts_mod
from pdf_accessibility_review.actualtext import restore_actual_text
from pdf_accessibility_review.checks import fidelity
from pdf_accessibility_review.finalize import finalize, read_attestation
from pdf_accessibility_review.fonts import (
    build_report,
    code_width,
    describe_characters,
    draw_missing,
    font_dicts,
)
from pdf_accessibility_review.review import attestation
from pdf_accessibility_review.unicode_map import add_unicode, text_problem
from pdf_accessibility_review.verapdf import RuleResult

CMAP = b"""/CIDInit /ProcSet findresource begin 12 dict begin begincmap
/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def
/CMapName /Adobe-Identity-UCS def /CMapType 2 def
1 begincodespacerange <00> <FF> endcodespacerange
%s
endcmap CMapName currentdict /CMap defineresource pop end end"""


def type3_font(pdf: pikepdf.Pdf, name: str | None = None) -> pikepdf.Dictionary:
    """A Type3 font drawing a square (code 65) and a triangle (66) under glyph names with no
    Unicode meaning (/g1, /g2): what veraPDF reports as 7.21.7-1."""
    square = pdf.make_stream(b"1000 0 0 0 750 750 d1 0 0 750 750 re f")
    triangle = pdf.make_stream(b"1000 0 0 0 750 750 d1 0 0 m 750 0 l 375 750 l f")
    font = pikepdf.Dictionary(
        Type=pikepdf.Name.Font,
        Subtype=pikepdf.Name.Type3,
        FontBBox=[0, 0, 750, 750],
        FontMatrix=[0.001, 0, 0, 0.001, 0, 0],
        CharProcs=pikepdf.Dictionary(g1=square, g2=triangle),
        Encoding=pikepdf.Dictionary(
            Type=pikepdf.Name.Encoding,
            Differences=[65, pikepdf.Name("/g1"), pikepdf.Name("/g2")],
        ),
        FirstChar=65,
        LastChar=66,
        Widths=[1000, 1000],
        Resources=pikepdf.Dictionary(),
    )
    if name:
        font.BaseFont = pikepdf.Name("/" + name)
    return pdf.make_indirect(font)


def make_symbols(path: Path, *, to_unicode: bytes | None = None) -> None:
    pdf = pikepdf.new()
    font = type3_font(pdf, "Symbols")
    if to_unicode is not None:
        font.ToUnicode = pdf.make_stream(to_unicode)
    pdf.add_blank_page(page_size=(300, 200))
    page = pdf.pages[0]
    page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
    page.Contents = pdf.make_stream(b"BT /F1 24 Tf 40 100 Td (AB) Tj ET")
    pdf.save(path)


def text_of(path: Path) -> str:
    doc = pdfium.PdfDocument(str(path))
    try:
        return doc[0].get_textpage().get_text_range()
    finally:
        doc.close()


SQUARE, TRIANGLE = "■", "▲"
TEXTS = [
    {"font": "Symbols", "code": 65, "text": SQUARE},
    {"font": "Symbols", "code": 66, "text": TRIANGLE},
]


def apply(src: Path, dst: Path, characters: list[dict]):
    with pikepdf.open(src) as pdf:
        result = add_unicode(pdf, characters)
        pdf.save(dst)
    return result


# --- the reviewer's text in the font's Unicode map -------------------------------------------


def test_text_problem():
    assert text_problem("fi") is None
    assert text_problem("") and text_problem(None) and text_problem(3)
    assert text_problem("x" * 33)
    for bad in ("\u0000", "﻿", "￾"):  # forbidden in a Unicode map (7.21.7-2)
        assert text_problem("a" + bad)


def test_a_font_without_a_unicode_map_gets_one(tmp_path):
    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    make_symbols(src)
    assert (
        text_of(src) == "AB"
    )  # read from the character codes: wrong, and what readers get

    result = apply(src, dst, TEXTS)

    assert result.mapped == 2 and result.skipped == []
    assert text_of(dst) == SQUARE + TRIANGLE
    assert fidelity(src, dst, text_reference=dst).problems == []  # same pixels


def test_an_existing_map_is_extended_and_a_wrong_entry_replaced(tmp_path):
    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    make_symbols(src, to_unicode=CMAP % b"1 beginbfchar <41> <0000> endbfchar")

    result = apply(src, dst, TEXTS)

    assert result.mapped == 2
    assert text_of(dst) == SQUARE + TRIANGLE


def test_a_shared_map_is_copied_so_other_fonts_keep_theirs(tmp_path):
    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    pdf = pikepdf.new()
    shared = pdf.make_stream(CMAP % b"1 beginbfchar <41> <0041> endbfchar")
    a, b = type3_font(pdf, "Symbols"), type3_font(pdf, "Other")
    a.ToUnicode = b.ToUnicode = shared
    pdf.add_blank_page(page_size=(300, 200))
    pdf.pages[0].Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=a, F2=b))
    pdf.pages[0].Contents = pdf.make_stream(
        b"BT /F1 24 Tf 40 100 Td (B) Tj /F2 24 Tf 60 0 Td (B) Tj ET"
    )
    pdf.save(src)

    apply(src, dst, [TEXTS[1]])

    with pikepdf.open(dst) as out:
        fonts = font_dicts(out)
        assert b"<42>" in fonts["Symbols"][0].ToUnicode.read_bytes()
        assert b"<42>" not in fonts["Other"][0].ToUnicode.read_bytes()


def test_entries_that_cannot_be_written_are_reported(tmp_path):
    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    make_symbols(src)

    result = apply(
        src,
        dst,
        [
            {"font": "Missing", "code": 65, "text": "x"},
            {"font": "Symbols", "code": 300, "text": "x"},  # does not fit a 1-byte font
            {"font": "Symbols", "code": 65, "text": ""},
        ],
    )

    assert result.mapped == 0 and len(result.skipped) == 3
    assert text_of(dst) == "AB"


def test_code_width():
    assert code_width(pikepdf.Dictionary(Subtype=pikepdf.Name.TrueType)) == 1
    type0 = pikepdf.Dictionary(Subtype=pikepdf.Name.Type0)
    assert code_width(type0) is None
    type0.Encoding = pikepdf.Name("/Identity-H")
    assert code_width(type0) == 2


# --- the font report lists each character ----------------------------------------------------


def _glyph_context(font: str, code: int, page: int = 0, field: bool = False) -> str:
    where = "annots[0](5 0 obj PDWidgetAnnot)/appearance[0]/" if field else ""
    return (
        f"root/document[0]/pages[{page}](3 0 obj PDPage)/{where}contentStream[0](4 0 obj "
        f"PDSemanticContentStream)/operators[3]/usedGlyphs[0]({font} {font} {code} 0  0 true)"
    )


def test_report_lists_characters_in_page_content_only():
    rule = RuleResult(
        rule="7.21.7-1",
        clause="7.21.7",
        description="no Unicode",
        failed_checks=4,
        contexts=[
            _glyph_context("Symbols", 66, page=1),
            _glyph_context("Symbols", 65),
            _glyph_context("Symbols", 65, page=2),
            _glyph_context("ZapfDingbats", 52, field=True),  # a checkbox's drawing
        ],
    )
    report = build_report(Path("x.pdf"), [rule], [])
    got = [(c.font, c.code, c.pages, c.uses) for c in report.characters]
    assert got == [("Symbols", 65, [1, 3], 2), ("Symbols", 66, [2], 1)]


def test_characters_are_drawn_for_the_reviewer(tmp_path):
    src = tmp_path / "in.pdf"
    make_symbols(src)
    rule = RuleResult(
        "7.21.7-1",
        "7.21.7",
        "",
        2,
        [_glyph_context("Symbols", 65), _glyph_context("x", 1)],
    )
    report = build_report(src, [rule], [])

    describe_characters(src, report.characters)

    square, unknown = sorted(report.characters, key=lambda c: c.font != "Symbols")
    assert square.fixable and square.image.startswith("data:image/png;base64,")
    assert not unknown.fixable and "not found" in unknown.reason


def test_unnamed_fonts_are_matched_the_way_verapdf_names_them(tmp_path):
    pdf = pikepdf.new()
    pdf.add_blank_page()
    pdf.pages[0].Resources = pikepdf.Dictionary(
        Font=pikepdf.Dictionary(F1=type3_font(pdf), F2=type3_font(pdf))
    )
    path = tmp_path / "two.pdf"
    pdf.save(path)
    report = build_report(
        path,
        [RuleResult("7.21.7-1", "7.21.7", "", 1, [_glyph_context("null", 65)])],
        [],
    )

    describe_characters(path, report.characters)

    assert not report.characters[0].fixable  # two unnamed fonts: which one is unclear


def _symbols_report(src: Path, *codes: int):
    contexts = [_glyph_context("Symbols", code) for code in codes]
    return RuleResult("7.21.7-1", "7.21.7", "no Unicode", len(codes), contexts)


def test_the_app_draws_the_characters_of_an_upload(tmp_path, monkeypatch):
    """The report the app stores, not only the one of the `fonts` command."""
    from pdf_accessibility_review import verapdf
    from pdf_accessibility_review.server.worker import _original_checks

    src = tmp_path / "in.pdf"
    make_symbols(src)
    rule = _symbols_report(src, 65, 90)  # the font has no glyph for 90
    monkeypatch.setattr(verapdf, "validate", lambda pdf: [rule])
    report, _ = _original_checks(src)
    square, nothing = report["characters"]
    assert square["image"].startswith("data:image/png") and not square["blank"]
    assert nothing["image"] is None and nothing["blank"]


def test_a_character_that_cannot_be_drawn_is_not_called_blank(tmp_path, monkeypatch):
    def fail(*args):
        raise ValueError("odd font")

    src = tmp_path / "in.pdf"
    make_symbols(src)
    monkeypatch.setattr(fonts_mod, "glyph_image", fail)
    report = build_report(src, [_symbols_report(src, 65)], [])
    describe_characters(src, report.characters)
    c = report.characters[0]
    assert (c.image, c.blank, c.fixable) == (None, False, True)


def test_a_report_stored_without_pictures_gets_them_once(tmp_path):
    src = tmp_path / "in.pdf"
    make_symbols(src)
    old = build_report(src, [_symbols_report(src, 65)], []).to_dict()
    for c in old["characters"]:
        del c["blank"]  # as versions before stored it
    assert draw_missing(src, old)
    assert old["characters"][0]["image"].startswith("data:image/png")
    assert not draw_missing(src, old)
    assert not draw_missing(src, {"available": False, "reason": "no veraPDF"})


# --- attestation -----------------------------------------------------------------------------


def test_finalize_writes_the_characters_and_attests_them(tmp_path):
    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    make_symbols(src)
    reviewed = {"elements": [], "characters": [*TEXTS, {"font": "Symbols", "code": 67}]}
    review = attestation(reviewed)
    assert review["characters_given_text"] == 2

    result = finalize(src, dst, "Symbols", review=review, characters=TEXTS)

    assert result.characters_mapped == 2
    assert text_of(dst) == SQUARE + TRIANGLE
    att = read_attestation(dst)
    assert att["CharactersGivenText"] == "2"
    assert "2 characters with no Unicode meaning were given a text" in att["Statement"]


# --- the original's replacement texts --------------------------------------------------------

ORIGINAL = (
    b"BT /F1 12 Tf 40 100 Td (non) Tj /Span <</ActualText (-)>> BDC (\\255) Tj EMC "
    b"(breaking) Tj ET"
)


def make_with_actualtext(path: Path, content: bytes) -> None:
    pdf = pikepdf.new()
    pdf.add_blank_page(page_size=(300, 200))
    font = pikepdf.Dictionary(
        Type=pikepdf.Name.Font,
        Subtype=pikepdf.Name.Type1,
        BaseFont=pikepdf.Name.Helvetica,
        Encoding=pikepdf.Name.WinAnsiEncoding,
    )
    pdf.pages[0].Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=font))
    pdf.pages[0].Contents = pdf.make_stream(content)
    pdf.save(path)


def restore(original: Path, tagged_content: bytes, tmp_path: Path):
    tagged, out = tmp_path / "tagged.pdf", tmp_path / "out.pdf"
    make_with_actualtext(tagged, tagged_content)
    with pikepdf.open(tagged) as pdf:
        result = restore_actual_text(original, pdf)
        pdf.save(out)
    return result, out


def test_replacement_text_is_put_back_inside_the_new_tags(tmp_path):
    original = tmp_path / "original.pdf"
    make_with_actualtext(original, ORIGINAL)
    # As the writer leaves it: the span gone, the line tagged as one paragraph.
    tagged = b"/P <</MCID 0>> BDC BT /F1 12 Tf 40 100 Td (non) Tj (\\255) Tj (breaking) Tj ET EMC"

    result, out = restore(original, tagged, tmp_path)

    assert result.restored == 1 and result.skipped == []
    assert text_of(out).replace("\r\n", "") == text_of(original).replace("\r\n", "")
    assert "-" in text_of(out)
    assert fidelity(original, out).problems == []
    with pikepdf.open(out) as pdf:
        ops = [str(i.operator) for i in pikepdf.parse_content_stream(pdf.pages[0])]
    assert ops.count("BDC") == 2 and ops.count("EMC") == 2


def test_a_span_that_would_cross_the_new_tags_is_skipped(tmp_path):
    original = tmp_path / "original.pdf"
    make_with_actualtext(
        original,
        b"BT /F1 12 Tf 40 100 Td /Span <</ActualText (ab)>> BDC (a) Tj (b) Tj EMC ET",
    )
    tagged = (
        b"BT /F1 12 Tf 40 100 Td /P <</MCID 0>> BDC (a) Tj EMC "
        b"/P <</MCID 1>> BDC (b) Tj EMC ET"
    )

    result, _ = restore(original, tagged, tmp_path)

    assert result.restored == 0 and "cross the new tags" in result.skipped[0]


def test_nothing_is_put_back_when_the_text_operators_differ(tmp_path):
    original = tmp_path / "original.pdf"
    make_with_actualtext(original, ORIGINAL)

    result, _ = restore(original, b"BT /F1 12 Tf 40 100 Td (other) Tj ET", tmp_path)

    assert result.restored == 0 and "draws its text differently" in result.skipped[0]


# --- end to end: writer, finalize, veraPDF ---------------------------------------------------


def _tools_available() -> bool:
    from pdf_accessibility_review.verapdf import VeraPdfNotFound, find_verapdf
    from pdf_accessibility_review.writer import WriterNotFound, classpath

    try:
        classpath()
        find_verapdf()
    except (WriterNotFound, VeraPdfNotFound):
        return False
    return True


@pytest.mark.skipif(not _tools_available(), reason="writer or veraPDF not available")
def test_export_with_character_texts_passes_the_unicode_rule(tmp_path):
    from pdf_accessibility_review.export import export

    src = tmp_path / "symbols.pdf"
    make_symbols(src)
    reviewed = {
        "source": str(src),
        "title": "Symbols",
        "lang": "en-US",
        "elements": [
            {
                "type": "P",
                "page": 1,
                "bbox": [30, 90, 110, 130],
                "text": "",
                "confirmed": True,
            }
        ],
        "artifacts": [],
    }

    plain = export(reviewed, tmp_path / "plain.pdf", check=True)
    given = export(dict(reviewed, characters=TEXTS), tmp_path / "given.pdf", check=True)

    assert "7.21.7-1" in plain.ua1_failed
    assert "7.21.7-1" not in given.ua1_failed
    assert given.fidelity_problems == []
    assert given.finalize.characters_mapped == 2
    assert text_of(tmp_path / "given.pdf") == SQUARE + TRIANGLE
    assert any("given the reviewer's text" in line for line in given.summary())
