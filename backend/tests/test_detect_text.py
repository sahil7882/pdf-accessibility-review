"""Text the detector reads from the PDF when Docling gives a block none (formulas, contents)."""

from __future__ import annotations

from test_export import make_pdf

from pdf_accessibility_review.detect import Block, _fill_missing_text, clean_text


def test_clean_text_marks_unmapped_characters_and_drops_invisible_ones():
    assert clean_text("a\x0b b\r\n\x13c") == "a� b �c"
    assert clean_text("co­operate‍") == "cooperate"  # soft hyphen, zero-width joiner
    assert clean_text("x  y") == "x � y"  # private use: a font without Unicode
    assert clean_text("  E = mc²  ") == "E = mc²"


def test_blocks_without_text_get_the_text_under_their_box(tmp_path):
    pdf = tmp_path / "doc.pdf"
    make_pdf(pdf, [[(700, "Contents 1 Introduction 2", 11), (660, "E = m c 2", 11)]])
    toc = Block(
        order=0, type="document_index", page=1, bbox=[70, 695, 400, 712], text=""
    )
    math = Block(order=1, type="formula", page=1, bbox=[70, 655, 400, 672], text="")
    para = Block(
        order=2, type="text", page=1, bbox=[70, 655, 400, 672], text="kept as is"
    )
    pic = Block(order=3, type="picture", page=1, bbox=[70, 655, 400, 712], text="")

    _fill_missing_text(pdf, [toc, math, para, pic])

    assert (toc.text, toc.text_from_pdf) == ("Contents 1 Introduction 2", True)
    assert math.text == "E = m c 2"
    assert (para.text, para.text_from_pdf) == ("kept as is", False)
    assert (pic.text, pic.text_from_pdf) == (
        "",
        False,
    )  # pictures are described, not read
