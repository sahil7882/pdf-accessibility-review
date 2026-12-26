"""Captions, notes, quotes, code and formulas exported as what they are."""

from __future__ import annotations

import pikepdf
import pytest
from test_export import _verapdf_available, _writer_available, make_pdf

from pdf_accessibility_review.checks import fidelity, structure_tree
from pdf_accessibility_review.from_tags import elements_from_tags
from pdf_accessibility_review.proposals import propose
from pdf_accessibility_review.semantic_tags import role_problem, table_of_caption


def p(y, text, role=None, page=1, **more):
    e = {"type": "P", "page": page, "bbox": [70, y - 5, 500, y + 12], "text": text}
    return e | ({"role": role} if role else {}) | more


def table(y, rows, page=1, **more):
    """Rows of two cells, 20 points each, down from y (first row: headers)."""
    cells = [
        {
            "row": r,
            "col": c,
            "row_span": 1,
            "col_span": 1,
            "bbox": [70 + 150 * c, y - 20 * r - 5, 220 + 150 * c, y - 20 * r + 12],
            "header": "column" if r == 0 and not more.get("continues") else None,
            "text": text,
        }
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
    ]
    return {
        "type": "Table",
        "page": page,
        "bbox": [70, y - 20 * len(rows) + 14, 370, y + 13],
        "rows": len(rows),
        "cols": 2,
        "cells": cells,
        **more,
    }


def lines_of(elements):
    """What to print on each page so that every element has its text under it."""
    pages: dict[int, list] = {}
    for e in elements:
        at = pages.setdefault(e["page"], [])
        if e["type"] == "Table":
            at += [
                (c["bbox"][1] + 5, c["text"], 11, c["bbox"][0] + 2) for c in e["cells"]
            ]
        else:
            at.append((e["bbox"][1] + 5, e.get("text") or "x = y", 11, 72))
    return [pages[k] for k in sorted(pages)]


def exported(tmp_path, elements):
    from pdf_accessibility_review.export import export

    src = tmp_path / "doc.pdf"
    make_pdf(src, lines_of(elements))
    reviewed = {
        "source": str(src),
        "title": "Doc",
        "lang": "en-US",
        "elements": elements,
        "artifacts": [],
    }
    check = _verapdf_available()
    result = export(reviewed, tmp_path / "out.pdf", check=check, workdir=tmp_path / "w")
    assert not result.writer.warnings, result.writer.lines
    assert fidelity(src, result.output).problems == []
    if check:
        assert not result.ua1_failed, result.ua1_failed
    return result


def everything():
    return [
        {**p(740, "Report"), "type": "H", "level": 1},
        p(720, "Plain text."),
        p(700, "Table 1: Budget.", "Caption"),
        table(680, [["Item", "Cost"], ["Pens", "12"]]),
        p(620, "To be or not to be,", "BlockQuote"),
        p(600, "that is the question.", "BlockQuote"),
        p(580, "It goes on."),
        p(560, "print(1)", "Code"),
        {
            "type": "Figure",
            "role": "Formula",
            "page": 1,
            "bbox": [70, 535, 200, 552],
            "alt": "x equals y",
        },
        {"type": "Figure", "page": 1, "bbox": [70, 515, 200, 532], "alt": "A plot"},
        p(500, "Figure 1: A plot.", "Caption"),
        p(100, "1 First note.", "Note"),
        p(80, "2 Second note.", "Note"),
    ]


def outline(result):
    """The structure tree without what the cells hold."""
    return [
        x
        for x in structure_tree(result.output)
        if not x.startswith("      ") and "TH" not in x and "TD" not in x
    ]


needs_writer = pytest.mark.skipif(
    not _writer_available(), reason="Java writer not built (see gate)"
)


@needs_writer
def test_every_role_gets_its_tag(tmp_path):
    result = exported(tmp_path, everything())
    assert outline(result) == [
        "Document",
        "  H1  | Report",
        "  P  | Plain text.",
        "  Table",
        "    Caption  | Table 1: Budget.",
        "    TR",
        "    TR",
        "  BlockQuote",
        "    P  | To be or not to be,",
        "    P  | that is the question.",
        "  P  | It goes on.",
        "  P",
        "    Code  | print(1)",
        '  Formula  [Alt: "x equals y"]  | x = y',
        '  Figure  [Alt: "A plot"]  | x = y',
        "  Caption  | Figure 1: A plot.",
        "  Note  | 1 First note.",
        "  Note  | 2 Second note.",
    ]
    assert result.finalize.semantic_tags == [
        "2 captions tagged as Caption, 1 of them inside the table",
        "2 notes tagged as Note",
        "2 quoted paragraphs tagged as BlockQuote",
        "1 block of code tagged as Code",
        "1 formula tagged as Formula",
    ]
    assert result.finalize.semantic_tags_skipped == []
    with pikepdf.open(result.output) as pdf:
        ids = pikepdf.NameTree(pdf.Root.StructTreeRoot.IDTree)
        assert [str(k) for k in ids] == ["note1", "note2"]


@needs_writer
def test_the_tags_are_read_back_as_they_were_reviewed(tmp_path):
    before = everything()
    result = exported(tmp_path, before)
    after = elements_from_tags(result.output)
    assert [(e["type"], e.get("role")) for e in after.elements] == [
        (e["type"], e.get("role")) for e in before
    ]
    assert after.notes == []


@needs_writer
def test_captions_of_a_table_over_two_pages(tmp_path):
    rows = [["Item", "Cost"], ["Pens", "12"]]
    more = [["Ink", "30"], ["Paper", "8"]]
    elements = [
        {**p(740, "Report"), "type": "H", "level": 1},
        table(700, rows),
        table(740, more, page=2, continues=True),
        p(690, "Table 1: Budget.", "Caption", page=2),
        p(670, "Table 1 is in thousands.", "Caption", page=2),
    ]
    # The last thing in the whole table; a second caption stays after it.
    assert outline(exported(tmp_path, elements)) == [
        "Document",
        "  H1  | Report",
        "  Table",
        "    TR",
        "    TR",
        "    TR",
        "    TR",
        "    Caption  | Table 1: Budget.",
        "  Caption  | Table 1 is in thousands.",
    ]


@needs_writer
def test_a_note_and_a_quote_inside_a_list_item(tmp_path):
    items = [{"bbox": [70, 695, 500, 712], "text": "1. First"}]
    lst = {"type": "L", "page": 1, "bbox": [70, 695, 500, 712], "items": items}
    elements = [
        {**p(740, "Report"), "type": "H", "level": 1},
        {**lst, "text": "1. First"},
        p(680, "Quoted.", "BlockQuote", in_item=True),
        p(660, "Noted.", "Note", in_item=True),
    ]
    tree = structure_tree(exported(tmp_path, elements).output)
    body = next(i for i, x in enumerate(tree) if "LBody" in x)
    assert [x.strip() for x in tree[body:]] == [
        "LBody  | First",
        "BlockQuote",
        "P  | Quoted.",
        "Note  | Noted.",
    ]


def test_which_table_a_caption_belongs_to():
    t, f = table(600, [["a", "b"]]), {"type": "Figure", "page": 1}
    above, below = (
        {**f, "bbox": [70, 660, 300, 800]},
        {**f, "bbox": [70, 400, 300, 560]},
    )
    near_table, near_figure = p(620, "Costs"), p(640, "Costs")
    assert table_of_caption([t, p(575, "Costs")], 1) == 0
    assert table_of_caption([near_table, t], 0) == 1
    # Between a figure and a table: the nearer one.
    assert table_of_caption([above, near_table, t], 1) == 2
    assert table_of_caption([above, near_figure, t], 1) is None
    # Its own words say it is a figure's.
    assert table_of_caption([t, p(575, "Fig. 2: Costs"), below], 1) is None
    assert table_of_caption([p(620, "Costs"), p(610, "Text"), t], 0) is None
    assert table_of_caption([p(620, "Costs", page=2), t], 0) is None
    # Between two page parts of one table there is no place for it.
    assert table_of_caption([t, p(575, "Costs"), {**t, "continues": True}], 1) is None


def test_role_problem():
    assert role_problem({"type": "P"}) is None
    assert role_problem({"type": "P", "role": "Note"}) is None
    assert role_problem({"type": "Figure", "role": "Formula"}) is None
    assert "'Formula'" in role_problem({"type": "P", "role": "Formula"})
    assert "'Caption'" in role_problem({"type": "H", "role": "Caption"})
    assert role_problem({"type": "P", "role": ["Note"]})


def test_proposals_carry_the_roles_the_layout_model_found():
    def block(kind, y):
        return {
            "type": kind,
            "page": 1,
            "bbox": [70, y, 300, y + 12],
            "text": kind,
            "level": None,
            "artifact": False,
        }

    kinds = ["text", "caption", "footnote", "code", "formula"]
    blocks = [block(k, 700 - 30 * i) for i, k in enumerate(kinds)]
    elements = propose(blocks, "x.pdf")["elements"]
    assert [(e["type"], e.get("role")) for e in elements] == [
        ("P", None),
        ("P", "Caption"),
        ("P", "Note"),
        ("P", "Code"),
        ("P", None),
    ]
    assert elements[3]["review"][0]["code"] == "code-guessed"
