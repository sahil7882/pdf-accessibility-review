"""Scanned pages: which ones are read, the invisible text layer, and the way to the export."""

from __future__ import annotations

import io

import pikepdf
import pypdfium2 as pdfium
import pytest
from test_export import _verapdf_available, _writer_available, make_pdf

from pdf_accessibility_review.from_tags import _display_transform
from pdf_accessibility_review.proposals import propose
from pdf_accessibility_review.recognise import (
    lines_problem,
    pages_without_text,
    recognise,
    retext,
    used,
)
from pdf_accessibility_review.review import attestation
from pdf_accessibility_review.text_layer import add_text_layer

TEXT = [
    (720, "Annual report", 20),
    (680, "This paragraph explains the purpose of the report.", 12),
    (300, "The committee met in June and agreed on a plan.", 12),
]


def scan(path, pages=(TEXT,), keep_text=()):
    """`make_pdf`, with every page but those in `keep_text` turned into a picture of itself."""
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    born = path.with_suffix(".born.pdf")
    make_pdf(born, list(pages))
    doc = pdfium.PdfDocument(str(born))
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    for page in doc:
        jpeg = io.BytesIO()
        page.render(scale=200 / 72).to_pil().convert("RGB").save(
            jpeg, "JPEG", quality=80
        )
        c.drawImage(ImageReader(jpeg), 0, 0, 612, 792)
        c.showPage()
    c.save()
    if keep_text:
        with (
            pikepdf.open(path, allow_overwriting_input=True) as a,
            pikepdf.open(born) as b,
        ):
            for i in keep_text:
                a.pages[i] = b.pages[i]
            a.save(path)
    return path


def shown_lines(pdf, number=1):
    """[(text, box)] of each line of text on a page, in displayed page space."""
    doc = pdfium.PdfDocument(str(pdf))
    page = doc[number - 1]
    to = _display_transform(page)
    tp = page.get_textpage()
    chars = [
        (tp.get_text_range(i, 1), tp.get_charbox(i))
        for i in range(tp.count_chars())
        if tp.get_text_range(i, 1).strip()
    ]
    out = []
    for c, (left, bottom, right, top) in chars:
        (x0, y0), (x1, y1) = to(left, bottom), to(right, top)
        out.append((c, min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
    return out


def test_only_pages_without_text_are_read(tmp_path):
    path = scan(tmp_path / "s.pdf", [TEXT, TEXT, []], keep_text=[1])
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.add_blank_page()
        pdf.save(path)
    # 1 is a picture, 2 has text, 3 a picture of nothing, 4 is blank.
    assert pages_without_text(path) == [1, 3]


def test_a_page_is_read_with_the_place_of_each_line(tmp_path):
    path = scan(tmp_path / "s.pdf")
    seen = []
    lines = recognise(path, [1], progress=lambda *n: seen.append(n))
    assert [x["text"] for x in lines] == [t for _, t, _ in TEXT]
    assert seen == [(1, 1)]
    for line, (y, _, size) in zip(lines, TEXT, strict=True):
        x0, y0, _, y1 = line["bbox"]
        assert line["page"] == 1 and line["score"] > 0.8
        assert x0 == pytest.approx(72, abs=4)
        assert y0 < y < y1 and y1 - y0 < 2 * size


def test_marks_that_are_hardly_text_are_kept_but_left_out(tmp_path):
    path = scan(tmp_path / "s.pdf")
    box = [(200, 200), (400, 200), (400, 240), (200, 240)]
    lines = recognise(
        path, [1], read=lambda _: [(box, "yes", 0.9), (box, "~x", 0.2), (box, " ", 0.9)]
    )
    assert [x["text"] for x in lines] == ["yes", "~x"]
    assert lines[0]["bbox"] == [72.0, 705.6, 144.0, 720.0]
    assert [x["text"] for x in used(lines)] == ["yes"]
    assert add_text_layer(path, tmp_path / "out.pdf", lines) == 1


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
def test_text_lies_over_its_place_on_turned_and_cropped_pages(tmp_path, rotate):
    path = scan(tmp_path / "s.pdf")
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        page = pdf.pages[0]
        page.obj.CropBox = pikepdf.Array([20, 30, 580, 760])
        if rotate:
            page.obj.Rotate = rotate
        pdf.save(path)
    line = {"page": 1, "bbox": [100, 200, 300, 214], "text": "Größe 図"}
    out = tmp_path / "out.pdf"
    add_text_layer(path, out, [line])
    chars = shown_lines(out)
    assert "".join(c for c, *_ in chars) == "Größe図"
    assert min(c[1] for c in chars) == pytest.approx(100, abs=3)
    assert max(c[3] for c in chars) == pytest.approx(300, abs=6)
    assert all(198 < c[2] < c[4] < 216 for c in chars)
    a, b = (pdfium.PdfDocument(str(p))[0].render(scale=1).to_pil() for p in (path, out))
    assert a.tobytes() == b.tobytes()


def test_a_saved_list_of_lines_is_checked():
    line = {"page": 1, "bbox": [0, 0, 9, 9], "text": "x"}
    assert lines_problem([line, line | {"checked": True}], 1) is None
    for bad in (
        "x",
        ["x"],
        [line | {"page": 2}],
        [line | {"bbox": [9, 0, 0, 9]}],
        [line | {"text": None}],
        [line | {"checked": 1}],
    ):
        assert lines_problem(bad, 1)


def test_what_nobody_compared_is_counted():
    line = {"page": 1, "bbox": [0, 0, 9, 9], "text": "x"}
    lines = [line, line | {"checked": True}, line | {"left_out": True}]
    counts = attestation({"elements": [], "recognised": lines})
    assert counts["recognised_lines"] == 2 and counts["recognised_unchecked"] == 1


def reviewed_scan(path):
    lines = recognise(path, [1])
    blocks = [
        {
            "type": "title" if i == 0 else "text", "page": 1, "bbox": x["bbox"],
            "text": x["text"], "artifact": False, "level": 1,
        }
        for i, x in enumerate(lines)
    ]  # fmt: skip
    reviewed = propose(blocks, str(path), recognised=lines)
    photo = {
        "type": "Figure",
        "page": 1,
        "bbox": [100, 400, 300, 600],
        "alt": "A photo",
    }
    reviewed["elements"].insert(2, photo)
    return reviewed


@pytest.mark.skipif(not _writer_available(), reason="Java writer not built (see gate)")
def test_a_scan_is_exported_with_its_text_tagged(tmp_path):
    from pdf_accessibility_review.checks import structure_tree
    from pdf_accessibility_review.export import export

    path = scan(tmp_path / "s.pdf")
    before = path.read_bytes()
    reviewed = reviewed_scan(path)
    reviewed["recognised"][1]["text"] = "This paragraph was corrected."
    check = _verapdf_available()
    result = export(reviewed, tmp_path / "out.pdf", check=check)
    assert path.read_bytes() == before
    assert structure_tree(result.output) == [
        "Document",
        "  H1  | Annual report",
        "  P  | This paragraph was corrected.",
        '  Figure  [Alt: "A photo"]  | \ufffc',
        "  P  | The committee met in June and agreed on a plan.",
    ]
    assert not result.writer.warnings
    text = "\n".join(result.summary())
    assert "3 lines of recognised text added to scanned pages, 3 not checked" in text
    if check:
        assert result.ua1_failed == {} and result.fidelity_problems == []


def test_existing_tags_that_are_kept_get_no_text_and_say_so(tmp_path):
    from pdf_accessibility_review.export import export

    reviewed = reviewed_scan(scan(tmp_path / "s.pdf")) | {"tags_choice": "keep"}
    result = export(reviewed, tmp_path / "out.pdf")
    assert any("recognised text is not added" in x for x in result.writer.lines)
    assert pages_without_text(tmp_path / "out.pdf") == [1]


def test_the_app_reads_a_scan_before_detecting(tmp_path, monkeypatch):
    from test_server import fake_detect

    from pdf_accessibility_review.server import worker
    from pdf_accessibility_review.server.store import Store

    monkeypatch.setattr(
        worker, "_original_checks", lambda pdf: ({"available": False}, None)
    )
    store = Store(tmp_path / "data")
    doc = store.create("s.pdf", scan(tmp_path / "s.pdf").read_bytes())
    stages, given = [], []
    update = store.update
    monkeypatch.setattr(
        store,
        "update",
        lambda i, **f: (
            stages.append(f["status"]) if "status" in f else None,
            update(i, **f),
        ),
    )

    def detect(pdf):
        given.append(pdf)
        return fake_detect(pdf)

    worker.process(store, doc.id, detect)
    assert stages == [
        "detecting",
        "recognising",
        "detecting",
        "proposing",
        "fonts",
        "ready",
    ]
    assert given == [store.pages(doc.id)] and given[0] != store.original(doc.id)
    assert pages_without_text(given[0]) == [] and pages_without_text(
        store.original(doc.id)
    )
    reviewed = store.read_json(doc.id, "reviewed.json")
    assert reviewed["source"] == str(store.original(doc.id).resolve())
    assert len(reviewed["recognised"]) == 3

    # A refresh keeps the text as a person left it, also in the elements.
    line = reviewed["recognised"][0]
    line["bbox"] = [72, 700, 200, 714]  # where the stand-in detector finds the title
    line |= {"checked": True, "read": line["text"], "text": "Yearly report"}
    blocks = store.read_json(doc.id, "blocks.json")
    again, _ = worker.make_proposals(store, doc.id, blocks, keep=reviewed)
    assert again["recognised"][0]["checked"] is True
    assert again["elements"][0]["text"] == "Yearly report"


def test_a_second_reading_is_kept_where_it_differs(tmp_path):
    path = scan(tmp_path / "s.pdf")
    box = [(0, 0), (9, 0), (9, 9), (0, 9)]
    lines = recognise(
        path,
        [1],
        read=lambda _: [
            (box, "metin June", 0.99, "met in June"),
            (box, "the  same", 0.99, "the same"),
            (box, "~x", 0.2, "x"),
        ],
    )
    assert [x.get("other") for x in lines] == ["met in June", None, None]


def test_corrections_reach_the_elements_detected_with_the_first_reading():
    def line(y, text, **more):
        return {"page": 1, "bbox": [100, y, 300, y + 12], "text": text, **more}

    def cell(x, text):
        return {"bbox": [x, 300, x + 100, 320], "text": text}

    elements = [
        {"type": "P", "page": 1, "bbox": [90, 480, 310, 530], "text": "He metin June. A-B plan."},
        {"type": "L", "page": 1, "bbox": [90, 390, 310, 420],
         "items": [{"bbox": [90, 395, 310, 415], "text": "1. itern"}]},
        {"type": "Table", "page": 1, "bbox": [100, 300, 300, 320],
         "cells": [cell(100, "Essays"), cell(200, "2O%")]},
    ]  # fmt: skip
    retext(
        elements,
        [
            line(510, "He met in June.", read="He metin June."),
            line(490, "A B plan.", read="AB plan."),  # joined otherwise
            line(400, "1. item", read="1. itern"),
            line(305, "Essays 20%", read="Essays 2O%"),  # over two cells
        ],
    )
    assert elements[0]["text"] == "He met in June. A B plan."
    assert elements[1]["items"][0]["text"] == "1. item"
    assert [c["text"] for c in elements[2]["cells"]] == ["Essays", "2O%"]
