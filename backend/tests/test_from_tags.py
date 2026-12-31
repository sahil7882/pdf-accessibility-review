"""Review elements from an already-tagged PDF's own tags ("repair the existing tags")."""

from __future__ import annotations

import shutil
from pathlib import Path

import pikepdf
import pytest
from test_existing_tags import tagged_pdf

from pdf_accessibility_review.from_tags import (
    Located,
    Node,
    _Builder,
    artifacts_outside,
    elements_from_tags,
    fill_untagged,
)

N = pikepdf.Name


def _font(pdf):
    return pdf.make_indirect(
        pikepdf.Dictionary(Type=N.Font, Subtype=N.Type1, BaseFont=N.Helvetica)
    )


def _pdf(path: Path, content: bytes, build, *, mediabox=None, rotate=None) -> Path:
    """One page with `content`; `build(pdf, page, elem)` returns the Document's kids."""
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(612, 792))
    if mediabox:
        page.obj.MediaBox = pikepdf.Array(mediabox)
    if rotate:
        page.obj.Rotate = rotate
    page.obj.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(F1=_font(pdf)))
    page.obj.Contents = pdf.make_stream(content)
    root = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructTreeRoot))
    doc = pdf.make_indirect(pikepdf.Dictionary(Type=N.StructElem, S=N.Document, P=root))

    def elem(kind: str, parent, kids=None, **extra):
        d = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=N.StructElem, S=N("/" + kind), P=parent, Pg=page.obj, **extra
            )
        )
        if kids is not None:
            d.K = kids
        return d

    doc.K = pikepdf.Array(build(pdf, doc, elem))
    root.K = doc
    root.RoleMap = pikepdf.Dictionary(FE_Note=N.Note)
    pdf.Root.StructTreeRoot = root
    pdf.Root.MarkInfo = pikepdf.Dictionary(Marked=True)
    pdf.save(path)
    return path


def _line(mcid: int, y: int, text: str, tag: str = "P", x: int = 72) -> bytes:
    return f"/{tag} <</MCID {mcid}>> BDC BT /F1 11 Tf {x} {y} Td ({text}) Tj ET EMC\n".encode()


def test_headings_and_paragraphs_come_from_the_tags(tmp_path):
    r = elements_from_tags(tagged_pdf(tmp_path / "t.pdf"))
    assert [(e["type"], e.get("level"), e["text"]) for e in r.elements] == [
        ("H", 1, "Annual report"),  # RoleMap MyHeading -> H1
        ("P", None, "Tagged text here"),
    ]
    h = r.elements[0]["bbox"]
    assert h[0] == pytest.approx(72, abs=1) and h[1] < 720 < h[3]
    assert (
        len(r.untagged[1]) == 1
    )  # "Loose words": in no tag; the page number is decoration
    assert r.notes == [
        "1 tag had no content on the pages and was left out."
    ]  # the empty Figure


def test_lists_tables_and_figures(tmp_path):
    content = b"".join(
        [
            _line(0, 740, "Heading without a level", "H"),
            _line(1, 710, "First item"),
            _line(2, 695, "Nested item", x=90),
            _line(3, 680, "Second item"),
            _line(4, 640, "Name"),
            _line(5, 640, "Year", x=200),
            _line(6, 620, "Ada Lovelace and Babbage", x=72),
            b"/Figure <</MCID 7>> BDC 0 0 1 rg 300 450 100 80 re f EMC\n",
            _line(8, 400, "A note in a custom tag"),
        ]
    )

    def build(pdf, doc, elem):
        h = elem("H", doc, 0)
        lst = elem("L", doc)
        li1 = elem("LI", lst)
        nested = elem("L", li1)
        nested.K = pikepdf.Array([elem("LI", nested, 2)])
        li1.K = pikepdf.Array([elem("LBody", li1, 1), nested])
        li2 = elem("LI", lst, pikepdf.Array([elem("LBody", lst, 3)]))
        lst.K = pikepdf.Array([li1, li2])
        table = elem("Table", doc)
        tr1 = elem("TR", table)
        tr1.K = pikepdf.Array([elem("TH", tr1, 4), elem("TH", tr1, 5)])
        tr2 = elem("TR", table)
        span = pikepdf.Dictionary(O=N.Table, ColSpan=2)
        tr2.K = pikepdf.Array([elem("TD", tr2, 6, A=span)])
        table.K = pikepdf.Array([tr1, tr2])
        fig = elem("Figure", doc, 7, Alt="A blue square")
        note = elem("FE_Note", doc, 8)
        return [h, lst, table, fig, note]

    r = elements_from_tags(_pdf(tmp_path / "rich.pdf", content, build))
    kinds = [e["type"] for e in r.elements]
    assert kinds == ["H", "L", "Table", "Figure", "P"]
    h, lst, table, fig, note = r.elements
    assert h["level"] == 1 and h["review"][0]["code"] == "heading-level-unknown"
    assert [(i["text"], i.get("level", 0)) for i in lst["items"]] == [
        ("First item", 0),
        ("Nested item", 1),  # the list inside the first item keeps its depth
        ("Second item", 0),
    ]
    assert (table["rows"], table["cols"]) == (2, 2)
    cells = {(c["row"], c["col"]): c for c in table["cells"]}
    assert cells[(0, 0)]["header"] == cells[(0, 1)]["header"] == "column"
    assert cells[(1, 0)]["col_span"] == 2 and cells[(1, 0)]["header"] is None
    assert fig["alt"] == "A blue square"
    assert fig["bbox"] == pytest.approx([300, 450, 400, 530], abs=0.5)
    assert note["text"] == "A note in a custom tag"
    assert not any("list" in n for n in r.notes)
    assert (
        "Tags of other types became paragraphs: Note." not in r.notes
    )  # Note is standard
    assert any("no level" in n for n in r.notes)


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_boxes_are_in_displayed_page_space(tmp_path, rotate):
    """The box of the tagged text must cover the dark pixels pdfium renders for it, with the page
    rotated and its media box offset: the contract's space is the page as shown."""
    import pypdfium2 as pdfium

    content = b"/P <</MCID 0>> BDC BT /F1 24 Tf 180 400 Td (Rotated words) Tj ET EMC\n"
    path = _pdf(
        tmp_path / f"r{rotate}.pdf",
        content,
        lambda pdf, doc, elem: [elem("P", doc, 0)],
        mediabox=[100, 50, 600, 750],
        rotate=rotate,
    )
    (e,) = elements_from_tags(path).elements
    doc = pdfium.PdfDocument(str(path))
    image = doc[0].render(scale=1).to_pil().convert("L")
    doc.close()
    w, h = image.size
    dark = [(x, y) for x in range(w) for y in range(h) if image.getpixel((x, y)) < 128]
    xs, ys = [p[0] for p in dark], [h - p[1] for p in dark]  # y up
    ink = [min(xs), min(ys), max(xs) + 1, max(ys) + 1]
    box = e["bbox"]
    assert box[0] - 2 <= ink[0] and ink[2] <= box[2] + 2, (box, ink)
    assert box[1] - 2 <= ink[1] and ink[3] <= box[3] + 2, (box, ink)
    assert (box[2] - box[0]) * (box[3] - box[1]) < 2 * (ink[2] - ink[0]) * (
        ink[3] - ink[1]
    )


def test_text_the_tags_leave_out_is_filled_in_from_the_layout_model(tmp_path):
    tags = [
        {
            "type": "H",
            "level": 1,
            "page": 1,
            "bbox": [72, 716, 180, 733],
            "text": "Annual report",
        },
        {"type": "P", "page": 2, "bbox": [72, 600, 300, 620], "text": "Page two"},
    ]
    detected = [
        {
            "type": "H",
            "level": 1,
            "page": 1,
            "bbox": [70, 714, 182, 735],
            "text": "Annual report",
        },
        {
            "type": "P",
            "page": 1,
            "bbox": [70, 655, 140, 670],
            "text": "Loose words",
            "confirmed": True,
        },
        {
            "type": "P",
            "page": 1,
            "bbox": [70, 100, 140, 120],
            "text": "Tagged elsewhere",
        },
    ]
    untagged = {1: [[72.8, 659.9, 133.9, 667.9]]}
    out, added = fill_untagged(tags, detected, untagged)
    assert added == 1
    assert [e["text"] for e in out] == ["Annual report", "Loose words", "Page two"]
    assert out[1]["review"][-1]["code"] == "not-in-original-tags"
    assert "confirmed" not in out[1]
    artifacts = [
        {
            "kind": "page_header",
            "page": 1,
            "bbox": [72, 718, 178, 732],
            "text": "Annual report",
        },
        {"kind": "page_footer", "page": 1, "bbox": [72, 30, 100, 45], "text": "1"},
    ]
    assert [a["kind"] for a in artifacts_outside(artifacts, out)] == ["page_footer"]


def test_tags_without_content_say_so(tmp_path):
    r = elements_from_tags(tagged_pdf(tmp_path / "t.pdf", connected=False))
    assert r.elements == []
    assert r.notes[0] == "None of the tags point at content on the pages."


def _art(mcid: int, box: str = "300 450 100 80") -> bytes:
    return f"/Figure <</MCID {mcid}>> BDC 0 0 1 rg {box} re f EMC\n".encode()


def _seen(r):
    return [(e["type"], e.get("text", e.get("alt"))) for e in r.elements]


def _codes(e):
    return [f["code"] for f in e.get("review", [])]


def _article_in_a_figure(path: Path) -> Path:
    """A page laid out inside one figure tag: background, heading, text, list, captioned photo."""
    content = b"".join(
        [
            _art(0, "50 300 500 450"),
            _line(1, 720, "Campus news", "H1"),
            _line(2, 690, "The library opens on Sunday."),
            _line(3, 670, "Bring your card"),
            _art(4, "300 450 100 80"),
            _line(5, 430, "The new reading room", "Caption"),
        ]
    )

    def build(pdf, doc, elem):
        fig = elem("Figure", doc, Alt="Newsletter page")
        lst = elem("L", fig)
        lst.K = pikepdf.Array([elem("LI", lst, 3)])
        photo = elem("Figure", fig, 4, Alt="Students reading")
        kids = [0, elem("H1", fig, 1), elem("P", fig, 2), lst, photo]
        fig.K = pikepdf.Array([*kids, elem("Caption", fig, 5)])
        return [fig]

    return _pdf(path, content, build)


def test_text_tagged_inside_a_figure_becomes_elements_after_it(tmp_path):
    r = elements_from_tags(_article_in_a_figure(tmp_path / "a.pdf"))
    assert _seen(r) == [
        ("Figure", "Newsletter page"),
        ("H", "Campus news"),
        ("P", "The library opens on Sunday."),
        ("L", "Bring your card"),
        ("Figure", "Students reading"),
        ("P", "The new reading room"),
    ]
    assert r.elements[-1]["role"] == "Caption"
    assert r.elements[1]["level"] == 1
    assert _codes(r.elements[0]) == ["figure-text-follows"]
    assert r.elements[0]["bbox"] == pytest.approx([50, 300, 550, 750], abs=0.5)
    assert any("1 figure had text inside" in n for n in r.notes)


@pytest.mark.parametrize(
    ("alt", "label", "expected", "codes"),
    [
        # Labels of a described picture stay in it, and the reviewer is told.
        ("Sales by year", "2024 2025", [("Figure", "Sales by year")], ["figure-has-text"]),
        # The alt text says it already.
        ("Logo: City Library", "City  Library", [("Figure", "Logo: City Library")], []),
        # No alt text: the words are all there is to read.
        (None, "2024 2025", [("Figure", ""), ("P", "2024 2025")], ["figure-text-follows"]),
        # An article is not a label.
        ("Page", "word " * 120, [("Figure", "Page"), ("P", ("word " * 120).strip())],
         ["figure-text-follows"]),
    ],
)  # fmt: skip
def test_words_without_a_tag_of_their_own_in_a_figure(
    tmp_path, alt, label, expected, codes
):
    content = _art(0) + _line(1, 460, label, "Figure", x=20)

    def build(pdf, doc, elem):
        extra = {"Alt": alt} if alt else {}
        fig = elem("Figure", doc, **extra)
        fig.K = pikepdf.Array([0, elem("Span", fig, 1)])
        return [fig]

    r = elements_from_tags(_pdf(tmp_path / "l.pdf", content, build))
    assert _seen(r) == expected
    assert _codes(r.elements[0]) == codes


def test_a_figure_tag_that_holds_only_text(tmp_path):
    def build(pdf, doc, elem):
        fig = elem("Figure", doc, Alt="Opening hours box")
        fig.K = pikepdf.Array([elem("P", fig, 0)])
        return [fig]

    r = elements_from_tags(_pdf(tmp_path / "t.pdf", _line(0, 700, "Open daily"), build))
    assert _seen(r) == [("P", "Open daily")]
    assert "Opening hours box" in r.elements[0]["review"][0]["message"]


def test_untagged_text_over_a_figure_is_filled_in():
    figure = {"type": "Figure", "page": 1, "bbox": [0, 0, 600, 700], "alt": "Page"}
    text = {"type": "P", "page": 1, "bbox": [72, 500, 300, 512], "text": "Lost words"}
    out, added = fill_untagged([figure], [text], {1: [[72, 500, 300, 512]]})
    assert added == 1 and [e["type"] for e in out] == ["Figure", "P"]


def _writer_available() -> bool:
    from pdf_accessibility_review.writer import WriterNotFound, classpath

    try:
        classpath()
    except WriterNotFound:
        return False
    return shutil.which("java") is not None


@pytest.mark.skipif(not _writer_available(), reason="Java writer not built (see gate)")
def test_repaired_tags_export_like_a_review(tmp_path):
    from pdf_accessibility_review.checks import fidelity, structure_tree
    from pdf_accessibility_review.export import export

    src = tagged_pdf(tmp_path / "t.pdf")
    elements = elements_from_tags(src).elements
    reviewed = {
        "source": str(src),
        "title": "Annual report",
        "lang": "en-US",
        "tags_choice": "repair",
        "elements_from": "tags",
        "elements": elements,
        "artifacts": [],
    }
    out = tmp_path / "out.pdf"
    result = export(reviewed, out, workdir=tmp_path / "w")
    tree = "\n".join(structure_tree(out))
    assert "H1  | Annual report" in tree
    assert "P  | Tagged text here" in tree
    assert "MyHeading" not in tree  # the original's tree is replaced
    assert fidelity(src, out).problems == []
    assert result.review  # a reviewed export: the attestation is written


@pytest.mark.skipif(not _writer_available(), reason="Java writer not built (see gate)")
def test_text_from_inside_a_figure_is_read_in_the_export(tmp_path):
    from pdf_accessibility_review.checks import fidelity, structure_tree
    from pdf_accessibility_review.export import export

    src, out = _article_in_a_figure(tmp_path / "a.pdf"), tmp_path / "out.pdf"
    reviewed = {
        "source": str(src),
        "title": "News",
        "lang": "en-US",
        "tags_choice": "repair",
        "elements_from": "tags",
        "elements": elements_from_tags(src).elements,
        "artifacts": [],
    }
    result = export(reviewed, out, workdir=tmp_path / "w")
    tree = structure_tree(out)
    for tag, text in [
        ("H1", "Campus news"),
        ("P", "The library opens on Sunday."),
        ("Caption", "The new reading room"),
    ]:
        assert any(ln.split("|")[0].strip() == tag and text in ln for ln in tree), tree
    assert any("Bring your card" in ln for ln in tree)
    assert sum("Figure" in ln for ln in tree) == 2
    assert result.writer.text_left_as_artifact == 0
    assert fidelity(src, out).problems == []


def test_levels_of_a_list_over_two_pages_can_be_saved():
    """An item without words of its own is left out; what is nested in it must not skip a level,
    on the list's later pages either."""

    def node(kind, *parts):
        n = Node(kind, pikepdf.Dictionary())
        for x in parts:
            if isinstance(x, Node):
                n.children.append(x)
                n.content.append((-1, len(n.children) - 1))
            else:
                n.content.append(x)
        return n

    def item(*parts):
        return node("LI", node("LBody", *parts))

    deep = node("L", item(node("L", item((1, 3)))))
    where = {
        (0, 1): Located([0, 90, 9, 99], "one"),
        (1, 2): Located([0, 90, 9, 99], "two"),
        (1, 3): Located([40, 80, 90, 89], "deep"),
    }
    builder = _Builder(where)
    builder.walk(node("L", item((0, 1)), item((1, 2), deep)))
    first, second = builder.elements
    assert [i.get("level", 0) for i in first["items"]] == [0]
    assert second["continues"] is True
    assert [(i["text"], i.get("level", 0)) for i in second["items"]] == [
        ("two", 0),
        ("deep", 1),
    ]
