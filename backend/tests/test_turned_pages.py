"""Pages that are turned (/Rotate) or cropped: boxes say where things are shown, pdfium's
characters and bookmarks where they are in the PDF."""

from __future__ import annotations

import pikepdf
import pypdfium2 as pdfium
import pytest
from test_export import _writer_available, make_pdf

from pdf_accessibility_review.detect import Block, _add_bold_shares, _texts_under
from pdf_accessibility_review.export import export
from pdf_accessibility_review.from_tags import _display_transform, _own_box
from pdf_accessibility_review.heading_levels import read_styles
from pdf_accessibility_review.outlines import write_outlines

OWN = [70, 695, 260, 718]  # around the words, in the PDF's own space
PAGES = [(r, crop) for r in (0, 90, 180, 270) for crop in (None, [50, 600, 562, 742])]


@pytest.fixture(params=PAGES, ids=lambda p: f"{p[0]}{'-cropped' if p[1] else ''}")
def turned(request, tmp_path):
    """(the PDF, the box of its words as shown)"""
    rotation, crop = request.param
    make_pdf(tmp_path / "plain.pdf", [[(700, "Annual Report", 20), (640, "Other", 9)]])
    path = tmp_path / "turned.pdf"
    with pikepdf.open(tmp_path / "plain.pdf") as pdf:
        # On the page tree: both can be inherited.
        pdf.Root.Pages.Rotate = rotation
        if crop:
            pdf.Root.Pages.CropBox = pikepdf.Array(crop)
        pdf.save(path)
    doc = pdfium.PdfDocument(str(path))
    try:
        show = _display_transform(doc[0])
        (ax, ay), (bx, by) = show(*OWN[:2]), show(*OWN[2:])
        shown = [min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)]
        assert _own_box(doc[0], shown) == pytest.approx(OWN)
    finally:
        doc.close()
    return path, shown


def test_text_and_print_style_come_from_under_the_box(turned):
    path, shown = turned
    assert _texts_under(path, [(1, shown)]) == ["Annual Report"]
    assert read_styles(path, [(1, shown)])[0]["size"] == 20
    table = Block(0, "table", 1, shown, "", cells=[{"bbox": shown}, {"bbox": None}])
    _add_bold_shares(path, [table])
    assert [c["bold"] for c in table.cells] == [0.0, None]


def test_a_bookmark_points_at_the_corner_shown_top_left(turned):
    path, shown = turned
    heading = {"type": "H", "level": 1, "page": 1, "bbox": shown, "text": "Report"}
    with pikepdf.open(path) as pdf:
        write_outlines(pdf, [heading])
        with pdf.open_outline() as outline:
            _, _, left, top, _ = outline.root[0].destination
    doc = pdfium.PdfDocument(str(path))
    try:
        at = _display_transform(doc[0])(float(left), float(top))
    finally:
        doc.close()
    assert at == pytest.approx((shown[0], shown[3]))


@pytest.mark.skipif(
    not _writer_available(), reason="Java or the compiled writer missing"
)
@pytest.mark.parametrize("rotation", [90, 270])
def test_export_tags_all_that_a_turned_page_shows(tmp_path, rotation):
    # The words are near both ends of the long side; the last line is off the page.
    lines = [(760, "Annual Report", 20), (30, "Closing words", 11), (-60, "Unseen", 11)]
    make_pdf(tmp_path / "plain.pdf", [lines])
    path = tmp_path / "turned.pdf"
    with pikepdf.open(tmp_path / "plain.pdf") as pdf:
        pdf.pages[0].obj.Rotate = rotation
        pdf.save(path)
    doc = pdfium.PdfDocument(str(path))
    try:
        show = _display_transform(doc[0])
    finally:
        doc.close()
    elements = []
    for (y, text, _), kind in zip(lines, "HP", strict=False):
        (ax, ay), (bx, by) = show(70, y - 5), show(400, y + 20)
        box = [min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)]
        elements.append(
            {"type": kind, "level": 1, "page": 1, "bbox": box, "text": text}
        )
    reviewed = {
        "source": str(path),
        "title": "Turned",
        "lang": "en",
        "elements": elements,
        "artifacts": [],
        "edits": [],
    }
    result = export(reviewed, tmp_path / "out.pdf", check=True)
    assert result.writer.warnings == []
    assert result.writer.text_left_as_artifact == 0
    assert result.fidelity_problems == []
