"""Text the detector reads from the PDF when Docling gives a block none (formulas, contents)."""

from __future__ import annotations

from test_export import make_pdf

from pdf_accessibility_review import detect as detect_mod
from pdf_accessibility_review.detect import (
    Block,
    _fill_missing_text,
    _part_texts,
    clean_text,
    detect,
)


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


def test_a_paragraph_over_two_pages_has_each_part_of_its_text_once(
    tmp_path, monkeypatch
):
    from types import SimpleNamespace

    from docling_core.types.doc import (
        BoundingBox,
        CoordOrigin,
        DoclingDocument,
        ProvenanceItem,
        Size,
    )

    def place(page, top, start, end):
        box = BoundingBox(
            l=70, r=500, b=top - 20, t=top, coord_origin=CoordOrigin.BOTTOMLEFT
        )
        return ProvenanceItem(page_no=page, bbox=box, charspan=(start, end))

    text = "The meeting began at noon and ended at six."
    cut = text.index("and")
    doc = DoclingDocument(name="minutes")
    for page in (1, 2):
        doc.add_page(page_no=page, size=Size(width=612, height=792))
    item = doc.add_text(label="text", text=text, prov=place(1, 60, 0, cut - 1))
    item.prov.append(place(2, 740, cut, len(text)))
    doc.add_text(label="text", text="Next.", prov=place(2, 700, 0, 5))
    converter = SimpleNamespace(convert=lambda pdf: SimpleNamespace(document=doc))
    monkeypatch.setattr(detect_mod, "_converter", lambda heading_levels: converter)
    pdf = tmp_path / "minutes.pdf"
    make_pdf(pdf, [[(45, "x", 11)], [(725, "x", 11)]])

    blocks = detect(pdf).blocks
    assert [(b.page, b.text) for b in blocks] == [
        (1, "The meeting began at noon"),
        (2, "and ended at six."),
        (2, "Next."),
    ]


def test_places_that_do_not_fit_the_text_leave_it_whole():
    assert _part_texts("one two", [(0, 3), (4, 7)]) == ["one", "two"]
    assert _part_texts("one two", [(0, 7), (0, 7)]) == ["one two"] * 2
    assert _part_texts("one two", [(0, 3), (4, 6)]) == ["one two"] * 2
    assert _part_texts("one", [(0, 9)]) == ["one"]
    assert _part_texts("", []) == []
