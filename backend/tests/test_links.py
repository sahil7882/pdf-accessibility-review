"""Links: the words they cover, what needs a look, and the descriptions written at export."""

from __future__ import annotations

import pikepdf
import pytest
from test_export import FONTS, _writer_available

from pdf_accessibility_review.export import export
from pdf_accessibility_review.links import links_problem, read_links, write_links

needs_writer = pytest.mark.skipif(
    not _writer_available(), reason="Java writer not built (see gate)"
)
GUIDE = "https://example.org/guide"


@pytest.fixture
def linked(tmp_path):
    """Two pages: links on words, on "click here", on a bare address, wrapped over two lines, on
    a drawing with no words, and to page 2; and an address that is not a link."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    font = "Helvetica"
    if ttf := next((f for f in FONTS if f.exists()), None):
        pdfmetrics.registerFont(TTFont("Links", str(ttf)))
        font = "Links"
    path = tmp_path / "links.pdf"
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    c.setFont(font, 12)

    def line(y, before, words, url=None, page=None):
        c.drawString(72, y, before + words)
        x = 72 + c.stringWidth(before, font, 12)
        rect = (x, y - 3, x + c.stringWidth(words, font, 12), y + 10)
        if url:
            c.linkURL(url, rect)
        elif page:
            c.linkRect("", page, rect, Border="[0 0 0]")

    line(700, "Read the ", "tagging guide", GUIDE)
    line(660, "For the form, ", "click here", "https://example.org/form")
    line(620, "", "https://example.org/", "https://example.org/")
    line(580, "Ask the office. See the ", "opening hours of", "https://example.org/h")
    line(565, "", "the library", "https://example.org/h")
    c.rect(72, 480, 40, 40, fill=1)
    c.linkURL("https://example.org/logo", (72, 480, 112, 520))
    line(440, "Go on to ", "the results", page="results")
    line(400, "Write to help@example.org for a paper copy.", "")
    c.showPage()
    c.setFont(font, 12)
    c.bookmarkPage("results")
    c.drawString(72, 700, "The results are on this page.")
    c.save()
    return path


def by_description(report):
    return {x.description: x for x in report.links}


def test_links_are_read_with_their_words_and_target(linked):
    report = read_links(linked)
    assert [(x.description, x.kind, x.target, x.flag) for x in report.links] == [
        ("tagging guide", "web", GUIDE, None),
        ("click here", "web", "https://example.org/form", "generic"),
        ("https://example.org/", "web", "https://example.org/", "address"),
        ("opening hours of the library", "web", "https://example.org/h", None),
        ("https://example.org/logo", "web", "https://example.org/logo", "no-text"),
        ("the results", "page", "Page 2", None),
    ]
    assert len(report.links[3].bboxes) == 2
    assert report.plain == [{"page": 1, "text": "help@example.org"}]


def test_neighbouring_links_to_different_places_stay_apart(linked):
    with pikepdf.open(linked, allow_overwriting_input=True) as pdf:
        pdf.pages[0].Annots[4].A.URI = pikepdf.String("https://example.org/other")
        pdf.save(linked)
    found = by_description(read_links(linked))
    assert "opening hours of" in found and "the library" in found


def test_the_originals_description_is_kept_unless_it_is_the_address(linked):
    with pikepdf.open(linked, allow_overwriting_input=True) as pdf:
        annots = pdf.pages[0].Annots
        annots[0].Contents = pikepdf.String("Handbook, chapter 3")
        annots[1].Contents = pikepdf.String("https://example.org/form")
        annots[2].Contents = pikepdf.String("Example home page")
        annots[3].Contents = annots[4].Contents = pikepdf.String(
            "Item123e4567-e89b-12d3-a456-426614174000"
        )
        pdf.save(linked)
    links = read_links(linked).links
    assert (links[0].description, links[0].flag) == ("Handbook, chapter 3", "differs")
    assert links[1].description == "click here"
    assert links[2].description == "Example home page"
    assert links[3].description == "opening hours of the library"


def test_links_on_a_rotated_cropped_page_have_displayed_boxes(linked):
    with pikepdf.open(linked, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        page.CropBox = pikepdf.Array([20, 30, 612, 792])
        page.Rotate = 90
        pdf.save(linked)
    link = read_links(linked).links[0]
    assert link.text == "tagging guide"
    x0, y0, x1, y1 = link.rects[0]
    assert link.bboxes[0] == pytest.approx([y0 - 30, 612 - x1, y1 - 30, 612 - x0])


def test_a_description_for_a_link_that_is_not_there_is_reported(linked):
    report = read_links(linked)
    with pikepdf.open(linked) as pdf:
        result = write_links(pdf, report, [{"page": 2, "index": 7, "text": "Gone"}])
    assert result.skipped == [
        'page 2: no link for the description "Gone"; it was not written'
    ]


@pytest.mark.parametrize(
    "links",
    [
        "x",
        [1],
        [{"page": 3, "index": 0, "text": "a"}],
        [{"page": 1, "index": -1, "text": "a"}],
        [{"page": 1, "index": 0, "text": " "}],
        [{"page": 1, "index": 0, "text": "a" * 501}],
        [{"page": 1, "index": 0, "text": "a"}, {"page": 1, "index": 0, "text": "b"}],
    ],
)
def test_bad_link_descriptions_are_refused(links):
    assert links_problem(links, 2)


def test_good_link_descriptions_are_accepted():
    assert links_problem([{"page": 1, "index": 0, "text": "The form"}], 2) is None


@needs_writer
def test_export_describes_links_by_their_words(linked, tmp_path):
    def p(page, y0, y1, x1=500):
        return {"type": "P", "page": page, "bbox": [70, y0, x1, y1], "text": "x"}

    logo = {"type": "Figure", "page": 1, "bbox": [72, 480, 112, 520], "alt": "Logo"}
    elements = [p(1, 695, 712), p(1, 655, 672), p(1, 615, 632), p(1, 560, 592), logo]
    elements += [p(1, 435, 452), p(1, 395, 412), p(2, 695, 712)]
    doc = {
        "source": str(linked), "title": "Links", "lang": "en-US", "edits": [], "dropped": [],
        "elements": elements, "artifacts": [],
        "links": [{"page": 1, "index": 1, "text": "Application form"}],
    }  # fmt: skip
    result = export(doc, tmp_path / "out.pdf")
    assert result.finalize.links_skipped == []
    assert result.finalize.links == [
        "1 link(s) described by the reviewer",
        "4 link(s) described by their own words on the page",
        "1 link(s) without readable words, described only by where they lead",
    ]
    with pikepdf.open(result.output) as pdf:
        said = [str(a.Contents) for a in pdf.pages[0].Annots]
        alts = sorted(
            str(o.Alt)
            for o in pdf.objects
            if isinstance(o, pikepdf.Dictionary)
            and o.get("/S") == "/Link"
            and "/Alt" in o
        )
    wrapped = "opening hours of the library"
    assert said == [
        "tagging guide", "Application form", "https://example.org/", wrapped, wrapped,
        "https://example.org/logo", "the results",
    ]  # fmt: skip
    # Only where the words on the page should not be read, or there are none.
    assert alts == ["Application form", "https://example.org/logo"]
