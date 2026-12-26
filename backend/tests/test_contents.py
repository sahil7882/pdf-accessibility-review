"""Tables of contents: from the detector's box to entries, and to TOC tags in the export."""

from __future__ import annotations

import pikepdf
import pytest
from test_export import _verapdf_available, _writer_available, make_pdf

from pdf_accessibility_review.checks import fidelity, structure_tree
from pdf_accessibility_review.contents import entries, page_number, read_lines
from pdf_accessibility_review.from_tags import elements_from_tags
from pdf_accessibility_review.proposals import propose


def block(*lines, page=1, top=700):
    """A contents block of (text, x[, right edge[, bold]]) lines, 14 points apart."""
    out = []
    for i, (text, x, *more) in enumerate(lines):
        y = top - 14 * i
        right = more[0] if more else 500
        bold = bool(more[1:] and more[1])
        out.append({"text": text, "bbox": [x, y - 2, right, y + 8], "bold": bold})
    return {
        "type": "document_index",
        "page": page,
        "bbox": [70, top - 14 * len(lines), 500, top + 10],
        "text": " ".join(r["text"] for r in out),
        "level": None,
        "artifact": False,
        "lines": out,
    }


def read(b):
    return [(it.get("level", 0), it["text"]) for it in entries(b)]


def test_page_number():
    assert page_number("Introduction ..... 12") == "12"
    assert page_number("Preface xii") == "xii"
    assert page_number("Preface.....xii") == "xii"
    assert page_number("Introduction") is None
    assert page_number("Civil") is None


def test_levels_come_from_the_section_numbers_or_the_indents():
    numbered = block(
        ("Preface ........ v", 72),
        ("1 Origins ...... 1", 72),
        ("1.1 Light . . . . . . 2", 73),  # hardly further in
        ("1.1.1 Waves 2", 74),
        ("2 Tools 9", 72),
    )
    assert read(numbered) == [
        (0, "Preface v"),
        (0, "1 Origins 1"),
        (1, "1.1 Light 2"),
        (2, "1.1.1 Waves 2"),
        (0, "2 Tools 9"),
    ]
    indented = block(("Light 1", 72), ("Waves 2", 90), ("Rays 3", 90), ("Sound 4", 72))
    assert [level for level, _ in read(indented)] == [0, 1, 1, 0]


def test_lines_without_a_page_number():
    b = block(
        ("Part One", 72, 130),
        ("A title that goes on and on until the end of", 72, 480),
        ("the line 3", 72),
        ("Planning &", 72, 140),
        ("Maintenance 5", 72),
        ("Part Two", 72, 130),
        ("Last 9", 72),
    )
    assert [text for _, text in read(b)] == [
        "Part One",
        "A title that goes on and on until the end of the line 3",
        "Planning & Maintenance 5",
        "Part Two",
        "Last 9",
    ]
    more = block(
        ("PARKS 3", 72, 500, True),
        ("Trees, benches and playgrounds in all of the city's parks,", 72, 480),
        ("and pools", 72, 130),
        ("GOLF 7", 72, 500, True),
        ("STAFF 8", 72, 500, True),
    )
    assert [text for _, text in read(more)][1:] == ["GOLF 7", "STAFF 8"]
    assert read(more)[0][1].endswith("parks, and pools")


def test_an_index_is_not_a_table_of_contents():
    index = [("Atom, 5, 80", 72), ("Axial vector, 26", 72), ("Balmer, 35", 72)]
    index += [("Bohr model, 12", 72), ("Boson, 90", 72), ("Bra, 3", 72)]
    assert entries(block(*index)) is None
    assert entries(block(("One 1", 72), ("Two 2", 72))) is None
    assert entries({"bbox": [0, 0, 1, 1], "lines": None}) is None
    two_columns = [(f"A{i} ....... {i} B{i} ....... {i + 9}", 72) for i in range(5)]
    assert entries(block(*two_columns)) is None


def test_contents_on_two_pages_are_proposed_as_one():
    # The second page starts inside chapter 1, and its margin is further left.
    a = block(("1 Light 1", 72), ("1.1 Waves 2", 90), ("1.1.1 Speed 3", 110))
    b = block(("1.1.2 Colour 4", 80), ("1.2 Rays 5", 60), ("2 Sound 6", 42), page=2)
    first, second = propose([a, b], "x.pdf")["elements"]
    assert (first["type"], first["role"]) == ("L", "TOC")
    assert first["review"][0]["code"] == "contents-guessed"
    assert second["continues"] is True
    assert [it.get("level", 0) for it in second["items"]] == [2, 1, 0]
    # A list after it is not part of it.
    item = {**block(), "type": "list_item", "page": 3, "bbox": [72, 700, 300, 710]}
    lst = propose([a, b, item], "x.pdf")["elements"][2]
    assert "role" not in lst and "continues" not in lst


PAGE_ONE = [
    (740, "Contents", 16),
    (700, "1 Light ............ 1", 11),
    (680, "1.1 Waves and x ..... 2", 11, 90),
    (660, "1.1.1 Speed ........ 2", 11, 108),
    (640, "2 Sound ............ 3", 11),
]
PAGE_TWO = [
    (740, "3 Heat ............. 4", 11),
    (720, "3.1 Gas ............ 5", 11, 90),
    (700, "4 Work ............. 6", 11),
]


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "doc.pdf"
    make_pdf(path, [PAGE_ONE, PAGE_TWO])
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        link = pikepdf.Dictionary(
            Type=pikepdf.Name.Annot,
            Subtype=pikepdf.Name.Link,
            Rect=[70, 695, 300, 712],
            Border=[0, 0, 0],
            Dest=[pdf.pages[1].obj, pikepdf.Name.Fit],
        )
        pdf.pages[0].Annots = pdf.make_indirect(pikepdf.Array([link]))
        pdf.save(path)
    return path


def test_lines_are_read_from_the_page(source):
    first, second = read_lines(
        source, [(1, [70, 630, 300, 712]), (2, [70, 690, 300, 755])]
    )
    assert [r["text"].split(" .")[0] for r in first] == [
        "1 Light",
        "1.1 Waves and x",
        "1.1.1 Speed",
        "2 Sound",
    ]
    assert len(second) == 3
    assert first[1]["bbox"][0] == pytest.approx(90, abs=2)
    assert not first[0]["bold"]


def _reviewed(source):
    found = read_lines(source, [(1, [70, 630, 300, 712]), (2, [70, 690, 300, 755])])
    blocks = [
        {**block(), "bbox": box, "lines": lines, "page": page, "text": "x"}
        for page, box, lines in zip(
            (1, 2), ([70, 630, 300, 712], [70, 690, 300, 755]), found, strict=True
        )
    ]
    doc = propose(blocks, str(source))
    title = {"type": "H", "level": 1, "page": 1, "bbox": [70, 735, 300, 757]}
    doc["elements"].insert(0, {**title, "text": "Contents"})
    return doc


needs_writer = pytest.mark.skipif(
    not _writer_available(), reason="Java writer not built (see gate)"
)


@needs_writer
def test_contents_are_exported_as_toc_and_read_back(source, tmp_path):
    from pdf_accessibility_review.export import export

    doc = _reviewed(source)
    check = _verapdf_available()
    result = export(doc, tmp_path / "out.pdf", check=check, workdir=tmp_path / "w")
    assert not result.writer.warnings, result.writer.lines
    assert fidelity(source, result.output).problems == []
    if check:
        assert not result.ua1_failed, result.ua1_failed
    tree = [x.split("  | ")[0] for x in structure_tree(result.output)]
    assert [x for x in tree if "Lbl" not in x] == [
        "Document",
        "  H1",
        "  TOC",
        "    TOCI",
        "      Reference",
        "      TOC",
        "        TOCI",
        "          Reference",
        "          TOC",
        "            TOCI",
        "              Reference",
        "    TOCI",
        "      Reference",
        "    TOCI",
        "      Reference",
        "      TOC",
        "        TOCI",
        "          Reference",
        "    TOCI",
        "      Reference",
    ]
    assert result.finalize.semantic_tags == [
        "#2: table of contents with 7 entries tagged as TOC"
    ]
    with pikepdf.open(result.output) as pdf:
        kinds = [
            str(o.get("/S")) for o in pdf.objects if isinstance(o, pikepdf.Dictionary)
        ]
        assert "/LBody" not in kinds and "/LI" not in kinds
        assert "/Link" in kinds

    back = elements_from_tags(result.output)
    assert not any("other types" in n for n in back.notes)
    contents = [e for e in back.elements if e.get("role") == "TOC"]
    assert [[it.get("level", 0) for it in e["items"]] for e in contents] == [
        [0, 1, 2, 0],
        [0, 1, 0],
    ]
    assert contents[1]["continues"] is True


@needs_writer
def test_contents_with_a_table_in_an_entry_stay_a_list(source, tmp_path):
    from pdf_accessibility_review.export import export

    doc = _reviewed(source)
    cells = [
        {
            "row": r,
            "col": 0,
            "row_span": 1,
            "col_span": 1,
            "header": None if r else "column",
            "bbox": [70, y - 5, 300, y + 12],
            "text": text,
        }
        for r, (y, text, *_) in enumerate(PAGE_TWO)
    ]
    doc["elements"][2] = {
        "type": "Table",
        "in_item": True,
        "page": 2,
        "bbox": [70, 694, 300, 753],
        "rows": 3,
        "cols": 1,
        "cells": cells,
    }
    result = export(doc, tmp_path / "out.pdf", workdir=tmp_path / "w")
    assert result.finalize.semantic_tags_skipped == [
        "#2 TOC: left a list: an entry holds a Table, which a table of contents cannot"
    ]
    assert not any("TOC" in x for x in structure_tree(result.output))
