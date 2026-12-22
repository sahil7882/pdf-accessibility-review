"""Paragraphs and tables in a list item: proposals, validation, and the move after tagging."""

from __future__ import annotations

import json
from pathlib import Path

import pikepdf
import pytest

from pdf_accessibility_review.list_blocks import (
    in_item_problem,
    list_before,
    propose_in_item,
)


def L(page, items, x0=72):
    its = [{"bbox": list(b), "text": t} for t, b in items]
    top = max(b[3] for _, b in items)
    bottom = min(b[1] for _, b in items)
    return {"type": "L", "page": page, "bbox": [x0, bottom, 300, top], "items": its}


def P(page, bbox, text="Some text"):
    return {"type": "P", "page": page, "bbox": list(bbox), "text": text}


def codes(e):
    return [f["code"] for f in e.get("review", [])]


# --- proposals -------------------------------------------------------------------------------


def test_a_paragraph_indented_under_the_last_item_is_proposed_in_it():
    els = [L(1, [("1. Step one", (72, 700, 300, 712))]), P(1, (90, 670, 400, 694))]
    propose_in_item(els)
    assert els[1]["in_item"] is True
    assert codes(els[1]) == ["list-item-block"]
    assert "item 1 of the list above" in els[1]["review"][0]["message"]


def test_a_second_paragraph_lined_up_with_the_first_joins_the_same_item():
    els = [
        L(1, [("1. Step one", (72, 700, 300, 712))]),
        P(1, (90, 676, 400, 694)),
        P(1, (91, 650, 400, 670)),
    ]
    propose_in_item(els)
    assert els[1].get("in_item") and els[2].get("in_item")


def test_a_line_indented_under_the_block_before_it_joins_the_same_item():
    # A vote line under a motion, under an agenda item; the list goes on after it.
    els = [
        L(1, [("D.1. Travel request", (72, 667, 535, 678))]),
        P(1, (108, 507, 538, 661), "I move that we approve the request."),
        P(1, (134, 488, 271, 498), "Megan Van Wagenen: Aye"),
        L(1, [("D.2. School name", (72, 450, 389, 461))]),
    ]
    propose_in_item(els)
    assert els[1].get("in_item") and els[2].get("in_item")
    assert els[3]["continues"] is True


@pytest.mark.parametrize(
    "bbox, why",
    [
        ((80, 480, 300, 500), "left of the item's text: not under the item"),
        ((300, 480, 500, 500), "far right of the block before it: another column"),
        ((134, 300, 300, 320), "too far below the block before it"),
    ],
)
def test_a_line_after_a_block_not_under_the_item_is_left_alone(bbox, why):
    els = [
        L(1, [("D.1. Travel request", (72, 667, 535, 678))]),
        P(1, (108, 507, 538, 661)),
        P(1, bbox),
    ]
    propose_in_item(els)
    assert els[1].get("in_item") and "in_item" not in els[2], why


@pytest.mark.parametrize(
    "bbox, why",
    [
        ((72, 670, 400, 694), "at the list's own left edge: text after the list"),
        ((300, 700, 400, 712), "beside the item, not below it"),
        ((90, 600, 400, 640), "too far below"),
        ((200, 670, 400, 694), "far right of the item: another column"),
    ],
)
def test_text_not_under_the_item_is_left_alone(bbox, why):
    els = [L(1, [("1. Step one", (72, 700, 300, 712))]), P(1, bbox)]
    propose_in_item(els)
    assert "in_item" not in els[1], why


def test_text_at_the_last_items_own_indent_is_not_in_it():
    # The next item, missed by the detector: at the same left edge as the item above it.
    els = [L(1, [("K-A broker", (72, 700, 300, 712)), ("L-A trust", (317, 680, 500, 692))]),
           P(1, (317, 660, 500, 676))]  # fmt: skip
    propose_in_item(els)
    assert "in_item" not in els[1]


def test_a_paragraph_on_another_page_is_left_alone():
    els = [L(1, [("1. Step one", (72, 100, 300, 112))]), P(2, (90, 700, 400, 720))]
    propose_in_item(els)
    assert "in_item" not in els[1]


def test_the_list_after_the_item_text_goes_on_as_one_list():
    els = [
        L(1, [("1. Step one", (72, 700, 300, 712))]),
        P(1, (90, 676, 400, 694)),
        L(
            1,
            [("2. Step two", (72, 650, 300, 662)), ("a. Detail", (96, 632, 300, 644))],
        ),
    ]
    propose_in_item(els)
    assert els[1]["in_item"] and els[2]["continues"] is True
    assert codes(els[2]) == ["list-continues"]
    assert [it.get("level", 0) for it in els[2]["items"]] == [0, 1]


def test_a_list_at_another_indent_after_the_item_text_stays_separate():
    els = [
        L(1, [("1. Step one", (72, 700, 300, 712))]),
        P(1, (90, 676, 400, 694)),
        L(1, [("- Other", (150, 650, 300, 662))], x0=150),
    ]
    propose_in_item(els)
    assert els[1]["in_item"] and "continues" not in els[2]


# --- validation ------------------------------------------------------------------------------


def test_in_item_checks():
    lst = L(1, [("1. Step", (72, 700, 300, 712))])
    assert in_item_problem([lst, {**P(1, (90, 0, 1, 1)), "in_item": True}], 1) is None
    assert in_item_problem([lst, {**P(1, (90, 0, 1, 1)), "in_item": "yes"}], 1)
    heading = {
        "type": "H",
        "page": 1,
        "bbox": [0, 0, 1, 1],
        "level": 2,
        "in_item": True,
    }
    assert "only a P or Table" in in_item_problem([lst, heading], 1)
    # No list before it is not malformed: the writer leaves it in place and says so.
    assert in_item_problem([{**P(1, (90, 0, 1, 1)), "in_item": True}], 0) is None


def test_list_before_passes_other_blocks_in_the_item():
    lst = L(1, [("1. Step", (72, 700, 300, 712))])
    b1 = {**P(1, (90, 0, 1, 1)), "in_item": True}
    b2 = {"type": "Table", "page": 1, "bbox": [90, 0, 1, 1], "in_item": True}
    plain = P(1, (90, 0, 1, 1))
    assert list_before([lst, b1, b2], 2) == 0
    assert list_before([lst, plain, b2], 2) is None


# --- through the writer ----------------------------------------------------------------------


def _writer_available() -> bool:
    from pdf_accessibility_review.writer import WriterNotFound, classpath

    try:
        classpath()
    except WriterNotFound:
        return False
    return True


def _cell(r, c, text, x, y, header=None):
    return {"row": r, "col": c, "row_span": 1, "col_span": 1, "bbox": [x, y, x + 84, y + 16],
            "header": header, "text": text}  # fmt: skip


def _document(src: Path) -> list[dict]:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(src), pagesize=(612, 792))
    c.setFont("Helvetica", 11)
    lines = [(90, 740, "Intro paragraph here."), (90, 700, "1."), (108, 700, "First step"),
             (108, 682, "More about the first step."), (114, 664, "a."), (132, 664, "A detail"),
             (90, 646, "2."), (108, 646, "Second step"),
             (108, 612, "Name"), (200, 612, "Value"), (108, 594, "a"), (200, 594, "1"),
             (90, 560, "After the list.")]  # fmt: skip
    for x, y, t in lines:
        c.drawString(x, y, t)
    c.save()
    return [
        P(1, (89, 736, 300, 752), "Intro paragraph here."),
        L(1, [("First step", (89, 697, 300, 711))], x0=89),
        {**P(1, (107, 678, 400, 694), "More about the first step."), "in_item": True},
        {**L(1, [("A detail", (113, 661, 300, 675)), ("Second step", (89, 643, 300, 657))], x0=89),
         "continues": True},
        {"type": "Table", "page": 1, "bbox": [105, 588, 290, 630], "rows": 2, "cols": 2,
         "in_item": True,
         "cells": [_cell(0, 0, "Name", 106, 608, "column"), _cell(0, 1, "Value", 198, 608, "column"),
                   _cell(1, 0, "a", 106, 590), _cell(1, 1, "1", 198, 590)]},
        P(1, (89, 556, 300, 572), "After the list."),
    ]  # fmt: skip


def test_blocks_move_into_their_items_through_the_writer(tmp_path):
    from pdf_accessibility_review.checks import fidelity, structure_tree
    from pdf_accessibility_review.export import export

    if not _writer_available():
        pytest.skip("Java writer not built (see gate)")
    src = tmp_path / "steps.pdf"
    elements = _document(src)
    elements[3]["items"][0]["level"] = 1  # "a. A detail" is inside item 1
    reviewed = {"source": str(src), "title": "Steps", "lang": "en-US", "artifacts": [],
                "elements": elements}  # fmt: skip

    result = export(reviewed, tmp_path / "out.pdf")

    assert result.finalize.blocks_in_items == [
        "#2 P (page 1): put into item 1 of the list before it (#1)",
        "#4 Table (page 1): put into item 3 of the list before it (#3)",
    ]
    assert result.finalize.blocks_in_items_skipped == []
    tree = [line.strip() for line in structure_tree(tmp_path / "out.pdf")]
    # The paragraph comes after its item's text and before the list nested in the same item.
    assert tree[:11] == [
        "Document", "P  | Intro paragraph here.", "L",
        "LI", "Lbl  | 1.", "LBody  | First step",
        "P  | More about the first step.",
        "L", "LI", "Lbl  | a.", "LBody  | A detail",
    ]  # fmt: skip
    assert tree[11:15] == ["LI", "Lbl  | 2.", "LBody  | Second step", "Table"]
    assert tree[-1] == "P  | After the list."
    assert fidelity(src, tmp_path / "out.pdf").problems == []


def test_a_block_with_no_list_before_it_stays_and_the_writer_says_so(tmp_path):
    from pdf_accessibility_review.export import export

    if not _writer_available():
        pytest.skip("Java writer not built (see gate)")
    src = tmp_path / "steps.pdf"
    elements = _document(src)
    elements[0]["in_item"] = True  # the intro: nothing before it
    reviewed = {"source": str(src), "title": "Steps", "lang": "en-US", "artifacts": [],
                "elements": elements}  # fmt: skip

    result = export(reviewed, tmp_path / "out.pdf")

    assert any(
        "#0 P: in a list item, but no list comes before it" in w
        for w in result.writer.warnings
    )
    assert len(result.finalize.blocks_in_items) == 2


def test_a_paragraph_that_cannot_be_identified_stays_where_it_is(tmp_path):
    from pdf_accessibility_review.finalize import finalize
    from pdf_accessibility_review.writer import run_writer

    if not _writer_available():
        pytest.skip("Java writer not built (see gate)")
    src = tmp_path / "steps.pdf"
    reviewed = {"source": str(src), "title": "Steps", "lang": "en-US", "artifacts": [],
                "elements": _document(src)}  # fmt: skip
    path = tmp_path / "reviewed.json"
    path.write_text(json.dumps(reviewed), encoding="utf-8")
    tagged = tmp_path / "tagged.pdf"
    run_writer(path, tagged)
    parts = json.loads(Path(f"{tagged}.map.json").read_text(encoding="utf-8"))
    for p in parts:
        if p["type"] == "P":
            p["of"] += 1  # as if the tree had lost a paragraph

    result = finalize(tagged, tmp_path / "out.pdf", "Steps", continuation_map=parts)

    assert result.blocks_in_items == [
        "#4 Table (page 1): put into item 3 of the list before it (#3)"
    ]
    assert result.blocks_in_items_skipped == [
        (
            "#2 P (page 1): left after the list: writer built 4 paragraphs on the page, "
            "structure tree has 3"
        )
    ]
    with pikepdf.open(tmp_path / "out.pdf") as pdf:
        doc = pdf.Root.StructTreeRoot.K
        doc = doc[0] if isinstance(doc, pikepdf.Array) else doc
        assert [str(k.S) for k in doc.K] == ["/P", "/L", "/P", "/P"]
