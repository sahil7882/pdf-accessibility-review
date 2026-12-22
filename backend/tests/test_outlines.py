"""Bookmarks (the outline) built from the reviewed headings at export."""

from __future__ import annotations

import json

import pikepdf
import pytest
from test_export import _writer_available, make_pdf

from pdf_accessibility_review.__main__ import main as cli
from pdf_accessibility_review.checks import fidelity
from pdf_accessibility_review.outlines import (
    SHOW_FROM_PAGES,
    count_outline,
    write_outlines,
)


def blank(pages: int) -> pikepdf.Pdf:
    pdf = pikepdf.new()
    for _ in range(pages):
        pdf.add_blank_page(page_size=(612, 792))
    return pdf


def heading(text: str, level: int, page: int = 1, top: float = 700) -> dict:
    return {
        "type": "H",
        "level": level,
        "page": page,
        "bbox": [72, top - 20, 300, top],
        "text": text,
    }


def tree(pdf: pikepdf.Pdf) -> list[tuple[str, list]]:
    def walk(items):
        return [(i.title, walk(i.children)) for i in items]

    with pdf.open_outline() as outline:
        return walk(outline.root)


def test_headings_nest_by_level_in_reading_order():
    pdf = blank(3)
    elements = [
        heading("Introduction", 1),
        {"type": "P", "page": 1, "bbox": [72, 600, 500, 650], "text": "Body"},
        heading("Background", 2, top=500),
        heading("Scope", 3, page=2),
        heading("Method", 2, page=2, top=400),
        heading("Results", 1, page=3),
    ]
    result = write_outlines(pdf, elements)
    assert tree(pdf) == [
        ("Introduction", [("Background", [("Scope", [])]), ("Method", [])]),
        ("Results", []),
    ]
    assert result.written == 5
    assert result.lines == ["5 bookmark(s) built from the headings (3 level(s))"]


def test_a_bookmark_points_at_its_heading():
    pdf = blank(2)
    write_outlines(pdf, [heading("Chapter", 1, page=2, top=650)])
    with pdf.open_outline() as outline:
        dest = outline.root[0].destination
    assert dest[0] == pdf.pages[1].obj
    assert dest[1] == pikepdf.Name.XYZ
    assert float(dest[2]) == 72 and float(dest[3]) == 650


def test_top_level_open_deeper_levels_folded():
    pdf = blank(1)
    write_outlines(
        pdf,
        [heading("A", 1), heading("A.1", 2), heading("A.1.a", 3), heading("A.1.b", 3)],
    )
    with pdf.open_outline() as outline:
        top = outline.root[0]
        assert not top.is_closed  # its children show
        assert top.children[0].is_closed  # A.1's children don't


def test_a_skipped_level_nests_under_the_nearest_higher_heading():
    pdf = blank(1)
    write_outlines(pdf, [heading("Part", 1), heading("Detail", 3), heading("Next", 2)])
    assert tree(pdf) == [("Part", [("Detail", []), ("Next", [])])]


def test_headings_without_text_are_left_out_and_reported():
    pdf = blank(1)
    result = write_outlines(pdf, [heading("Kept", 1), heading("  \n ", 2)])
    assert tree(pdf) == [("Kept", [])]
    assert "1 heading(s) without text left out of the bookmarks" in result.lines


def test_a_title_is_one_line_and_not_endless():
    pdf = blank(1)
    write_outlines(pdf, [heading("Line one\n  line   two", 1), heading("x" * 500, 1)])
    titles = [t for t, _ in tree(pdf)]
    assert titles[0] == "Line one line two"
    assert len(titles[1]) == 200 and titles[1].endswith("…")


def test_the_original_s_bookmarks_are_kept_unless_replaced():
    pdf = blank(2)
    with pdf.open_outline() as outline:
        outline.root.append(pikepdf.OutlineItem("Original bookmark", 0))
    kept = write_outlines(pdf, [heading("From the headings", 1)])
    assert tree(pdf) == [("Original bookmark", [])]
    assert kept.kept == 1 and kept.written == 0
    assert kept.lines == ["kept the original's 1 bookmark(s)"]

    replaced = write_outlines(pdf, [heading("From the headings", 1)], "headings")
    assert tree(pdf) == [("From the headings", [])]
    assert replaced.lines == [
        "1 bookmark(s) built from the headings (1 level(s)), replacing the original's 1"
    ]


def test_long_documents_open_with_the_bookmarks_shown():
    short, long = blank(SHOW_FROM_PAGES - 1), blank(SHOW_FROM_PAGES)
    assert not write_outlines(short, [heading("H", 1)]).shown
    assert "/PageMode" not in short.Root
    result = write_outlines(long, [heading("H", 1)])
    assert result.shown and long.Root.PageMode == pikepdf.Name.UseOutlines
    assert "the document opens with its bookmarks shown" in result.lines


def test_an_original_s_own_page_mode_is_kept():
    pdf = blank(SHOW_FROM_PAGES)
    pdf.Root.PageMode = pikepdf.Name.UseThumbs
    assert not write_outlines(pdf, [heading("H", 1)]).shown
    assert pdf.Root.PageMode == pikepdf.Name.UseThumbs


def test_no_headings_writes_no_outline_and_says_so_for_long_documents():
    short, long = blank(2), blank(SHOW_FROM_PAGES)
    assert write_outlines(short, []).lines == []
    assert "/Outlines" not in short.Root
    lines = write_outlines(long, [{"type": "P", "page": 1, "bbox": [0, 0, 1, 1]}]).lines
    assert lines and lines[0].startswith("no bookmarks: no headings")


def test_a_heading_on_a_page_the_pdf_lacks_is_left_out():
    pdf = blank(1)
    write_outlines(pdf, [heading("Here", 1), heading("Gone", 1, page=5)])
    assert tree(pdf) == [("Here", [])]


def test_bookmarks_link_to_the_tagged_headings_when_they_line_up():
    pdf = blank(1)
    doc = pdf.make_indirect(pikepdf.Dictionary(S=pikepdf.Name.Document))
    h1 = pdf.make_indirect(pikepdf.Dictionary(S=pikepdf.Name.H1, P=doc))
    h2 = pdf.make_indirect(pikepdf.Dictionary(S=pikepdf.Name.H2, P=doc))
    doc.K = pikepdf.Array([h1, h2])
    pdf.Root.StructTreeRoot = pdf.make_indirect(
        pikepdf.Dictionary(Type=pikepdf.Name.StructTreeRoot, K=doc)
    )
    write_outlines(pdf, [heading("One", 1), heading("Two", 2)])
    with pdf.open_outline() as outline:
        assert outline.root[0].obj.SE == h1
        assert outline.root[0].children[0].obj.SE == h2

    # One tagged heading short: no link rather than a wrong one.
    other = blank(1)
    other.Root.StructTreeRoot = other.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name.StructTreeRoot,
            K=other.make_indirect(pikepdf.Dictionary(S=pikepdf.Name.H1)),
        )
    )
    write_outlines(other, [heading("One", 1), heading("Two", 2)])
    with other.open_outline() as outline:
        assert "/SE" not in outline.root[0].obj


def test_count_outline_counts_every_level():
    pdf = blank(1)
    assert count_outline(pdf) == 0
    write_outlines(pdf, [heading("A", 1), heading("B", 2), heading("C", 3)])
    assert count_outline(pdf) == 3


@pytest.mark.skipif(not _writer_available(), reason="Java writer not built (see gate)")
def test_export_builds_bookmarks_and_changes_nothing_on_the_page(tmp_path, capsys):
    src = tmp_path / "doc.pdf"
    make_pdf(
        src,
        [
            [(700, "Annual Report", 20), (660, "Why this report exists.", 11)],
            [(700, "Finances", 16), (660, "Money came in and went out.", 11)],
        ],
    )
    reviewed = {
        "source": str(src),
        "title": "Annual Report",
        "lang": "en-US",
        "elements": [
            heading("Annual Report", 1, top=718),
            {
                "type": "P",
                "page": 1,
                "bbox": [70, 655, 400, 672],
                "text": "Why this report exists.",
            },
            heading("Finances", 2, page=2, top=716),
            {
                "type": "P",
                "page": 2,
                "bbox": [70, 655, 400, 672],
                "text": "Money came in and went out.",
            },
        ],
        "artifacts": [],
    }
    rpath, out = tmp_path / "reviewed.json", tmp_path / "out.pdf"
    rpath.write_text(json.dumps(reviewed), encoding="utf-8")

    code = cli(["export", str(rpath), "-o", str(out), "--workdir", str(tmp_path / "w")])

    printed = capsys.readouterr()
    assert code == 0, printed
    assert (
        "bookmarks: 2 bookmark(s) built from the headings (2 level(s))" in printed.out
    )
    with pikepdf.open(out) as pdf:
        assert tree(pdf) == [("Annual Report", [("Finances", [])])]
        with pdf.open_outline() as outline:
            assert outline.root[0].obj.SE.S == pikepdf.Name.H1
    assert fidelity(src, out).problems == []
