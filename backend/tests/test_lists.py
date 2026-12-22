"""Nested lists: item levels from indents, their checks, the numbering a list's labels show, and
the sub-lists finalize builds in the structure tree."""

import pikepdf
import pytest

from pdf_accessibility_review.lists import (
    infer_levels,
    level_problem,
    list_numbering,
    nest_lists,
    normalized,
)
from pdf_accessibility_review.tables import propose_continuations


def items(*xs):
    return [{"bbox": [x, 0, 400, 10], "text": "t"} for x in xs]


def levels(its):
    return [it.get("level", 0) for it in its]


def test_levels_follow_the_indent_ladder():
    its = items(90, 114, 114, 90, 90, 114, 138, 90)
    infer_levels(its)
    assert levels(its) == [0, 1, 1, 0, 0, 1, 2, 0]
    assert "level" not in its[0]  # level 0 is the default and not written


def test_indents_close_together_are_one_level():
    its = items(72, 73.5, 108, 106.5, 72.4)
    infer_levels(its)
    assert levels(its) == [0, 0, 1, 1, 0]


def test_an_indent_between_two_levels_takes_the_one_to_its_left():
    its = items(72, 100, 130, 110)
    infer_levels(its)
    assert levels(its) == [0, 1, 2, 1]


def test_items_a_few_points_apart_are_one_list():
    # A one-line item's box can start after its label while a wrapped one starts at it.
    its = items(36, 44, 36, 41, 36)
    infer_levels(its)
    assert levels(its) == [0, 0, 0, 0, 0]


def test_a_list_that_goes_on_in_the_next_column_keeps_its_levels():
    def at(x, top):
        return {"bbox": [x, top - 10, x + 200, top], "text": "t"}

    its = [
        at(36, 700),
        at(60, 680),
        at(36, 660),
        at(317, 700),
        at(341, 680),
        at(317, 660),
    ]
    infer_levels(its)
    assert levels(its) == [0, 1, 0, 0, 1, 0]


def test_an_item_left_of_the_outer_list_starts_the_outer_list():
    its = items(90, 110, 60, 90)
    infer_levels(its)
    assert levels(its) == [
        0,
        1,
        0,
        1,
    ]  # the outer list is measured from the item further left


def test_level_checks():
    assert level_problem(items(1, 2)) is None
    lv = [{"level": v} for v in (0, 1, 2, 1, 0)]
    assert level_problem(lv) is None
    assert "first item" in level_problem([{"level": 1}])
    assert level_problem([{"level": 1}], continues=True) is None
    assert "more than one level" in level_problem([{}, {"level": 2}])
    assert "whole number" in level_problem([{"level": -1}])
    assert "whole number" in level_problem([{"level": 8}])
    assert "whole number" in level_problem([{"level": True}])
    assert normalized([1, 3, 0, 2]) == [0, 1, 0, 1]


@pytest.mark.parametrize(
    "labels, numbering",
    [
        (["1.", "2.", "10."], "Decimal"),
        (["a.", "b."], "LowerAlpha"),
        (["(A)", "(B)"], "UpperAlpha"),
        (["i.", "ii.", "iii.", "iv."], "LowerRoman"),
        (["i."], "LowerRoman"),
        (["c.", "d."], "LowerAlpha"),  # roman-looking letters in alphabet order
        (["I)", "II)"], "UpperRoman"),
        (["•", "•"], "Disc"),
        (["◦"], "Circle"),
        (["-", "-"], None),
        (["1.", "a."], None),
        ([], None),
        (["", ""], None),
    ],
)
def test_numbering_from_labels(labels, numbering):
    assert list_numbering(labels) == numbering


def test_a_list_continues_on_the_next_page_at_the_level_it_left_off():
    a = {"type": "L", "page": 1, "bbox": [0, 0, 1, 1], "items": items(72, 96, 96)}
    b = {"type": "L", "page": 2, "bbox": [0, 0, 1, 1], "items": items(96, 72, 96)}
    infer_levels(a["items"])
    infer_levels(b["items"])  # alone, its first item looks like an outer one
    propose_continuations([a, b])
    assert b["continues"] is True
    assert levels(b["items"]) == [1, 0, 1]


# --- the structure tree -----------------------------------------------------------------------


def _flat_list(pdf, n):
    """A Document with one flat L of n items, each LI > Lbl + LBody with MCIDs."""

    def elem(s, parent, k=None):
        d = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructElem,
                                                 S=pikepdf.Name("/" + s), P=parent))  # fmt: skip
        if k is not None:
            d.K = k
        return d

    root = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.StructTreeRoot))
    doc = elem("Document", root)
    root.K = doc
    lst = elem("L", doc)
    lst.A = pikepdf.Dictionary(
        O=pikepdf.Name.List, ListNumbering=pikepdf.Name.LowerAlpha
    )
    lis = []
    for i in range(n):
        li = elem("LI", lst)
        li.K = pikepdf.Array([elem("Lbl", li, 2 * i), elem("LBody", li, 2 * i + 1)])
        lis.append(li)
    lst.K = pikepdf.Array(lis)
    doc.K = pikepdf.Array([lst])
    pdf.Root.StructTreeRoot = root
    return lst, lis


def _shape(e):
    """(S, numbering, [kids' shapes]) for structure elements; leaves' MCIDs as ints."""
    a = e.get("/A")
    num = (
        str(a.ListNumbering)[1:]
        if isinstance(a, pikepdf.Dictionary) and "/ListNumbering" in a
        else None
    )
    kids = e.K if isinstance(e.K, pikepdf.Array) else [e.K]
    out = []
    for k in kids:
        if isinstance(k, pikepdf.Dictionary) and "/S" in k:
            assert (
                k.P.objgen == e.objgen
            )  # every moved element points at its new parent
            out.append(_shape(k))
        else:
            out.append(int(k))
    return (str(e.S)[1:], num, out) if num else (str(e.S)[1:], out)


def test_deeper_items_move_into_a_list_in_the_item_before_them():
    pdf = pikepdf.new()
    lst, _ = _flat_list(pdf, 4)
    part = {"index": 0, "type": "L", "page": 1, "size": 4, "continues": False,
            "levels": [0, 1, 1, 0], "labels": ["1.", "a.", "b.", "2."]}  # fmt: skip
    result = nest_lists(pdf, {0: lst}, [part])
    assert result.nested == ["#0 L: 2 of 4 items in a nested list"]
    li = lambda i: ("LI", [("Lbl", [2 * i]), ("LBody", [2 * i + 1])])
    assert _shape(lst) == ("L", "Decimal", [
        ("LI", [("Lbl", [0]), ("LBody", [1, ("L", "LowerAlpha", [li(1), li(2)])])]),
        li(3),
    ])  # fmt: skip


def test_parts_merged_across_pages_nest_as_one_list():
    pdf = pikepdf.new()
    lst, _ = _flat_list(
        pdf, 3
    )  # the merge already moved page 2's items into the first part
    parts = [
        {"index": 0, "type": "L", "page": 1, "size": 2, "continues": False,
         "levels": [0, 1], "labels": ["•", "◦"]},
        {"index": 1, "type": "L", "page": 2, "size": 1, "continues": True,
         "levels": [1], "labels": ["◦"]},
    ]  # fmt: skip
    nest_lists(pdf, {0: lst}, parts)
    sub = lst.K[0].K[1].K[1]
    assert sub.S == "/L" and len(sub.K) == 2 and str(sub.A.ListNumbering) == "/Circle"
    assert str(lst.A.ListNumbering) == "/Disc"


def test_a_list_whose_items_do_not_match_is_left_flat():
    pdf = pikepdf.new()
    lst, _ = _flat_list(pdf, 3)
    part = {"index": 0, "type": "L", "page": 1, "size": 2, "continues": False,
            "levels": [0, 1], "labels": ["", ""]}  # fmt: skip
    result = nest_lists(pdf, {0: lst}, [part])
    assert result.nested == [] and "left flat" in result.skipped[0]
    assert len(lst.K) == 3 and str(lst.A.ListNumbering) == "/LowerAlpha"


def test_flat_lists_are_left_alone():
    pdf = pikepdf.new()
    lst, _ = _flat_list(pdf, 2)
    part = {"index": 0, "type": "L", "page": 1, "size": 2, "continues": False,
            "levels": [0, 0], "labels": ["a.", "b."]}  # fmt: skip
    assert nest_lists(pdf, {0: lst}, [part]).nested == []
    assert len(lst.K) == 2


def _writer_available() -> bool:
    from pdf_accessibility_review.writer import WriterNotFound, classpath

    try:
        classpath()
    except WriterNotFound:
        return False
    return True


def test_a_nested_list_across_two_pages_through_the_writer(tmp_path):
    from reportlab.pdfgen import canvas

    from pdf_accessibility_review.checks import fidelity, structure_tree
    from pdf_accessibility_review.export import export

    if not _writer_available():
        pytest.skip("Java writer not built (see gate)")
    src = tmp_path / "list.pdf"
    c = canvas.Canvas(str(src), pagesize=(612, 792))
    c.setFont("Helvetica", 11)
    pages = [
        [(0, "1.", "Essays", 700), (1, "a.", "A short analysis", 682)],
        [(1, "b.", "A research essay", 700), (2, "i.", "With sources", 682),
         (0, "2.", "An exam", 664)],
    ]  # fmt: skip
    elements = []
    for p, lines in enumerate(pages, start=1):
        its = []
        for level, label, text, y in lines:
            x = 90 + 24 * level
            c.drawString(x, y, label)
            c.drawString(x + 18, y, text)
            it = {"bbox": [x - 1, y - 3, x + 140, y + 10], "text": text}
            if level:
                it["level"] = level
            its.append(it)
        el = {"type": "L", "page": p, "bbox": [89, 660, 300, 712], "items": its}
        if p == 2:
            el["continues"] = True
        elements.append(el)
        c.showPage()
    c.save()
    reviewed = {"source": str(src), "title": "Work", "lang": "en-US", "artifacts": [],
                "elements": elements}  # fmt: skip

    result = export(reviewed, tmp_path / "out.pdf")

    assert result.finalize.lists_nested == [
        "#0 L: 3 of 5 items in nested lists, 3 levels deep"
    ]
    assert result.finalize.lists_nested_skipped == []
    tree = [line.strip() for line in structure_tree(tmp_path / "out.pdf")]
    assert tree == [
        "Document", "L",
        "LI", "Lbl  | 1.", "LBody  | Essays",
        "L", "LI", "Lbl  | a.", "LBody  | A short analysis",
        "LI", "Lbl  | b.", "LBody  | A research essay",
        "L", "LI", "Lbl  | i.", "LBody  | With sources",
        "LI", "Lbl  | 2.", "LBody  | An exam",
    ]  # fmt: skip
    with pikepdf.open(tmp_path / "out.pdf") as pdf:
        doc = pdf.Root.StructTreeRoot.K
        doc = doc[0] if isinstance(doc, pikepdf.Array) else doc
        outer = doc.K[0] if isinstance(doc.K, pikepdf.Array) else doc.K
        assert str(outer.A.ListNumbering) == "/Decimal"
        sub = outer.K[0].K[1].K[1]
        assert str(sub.A.ListNumbering) == "/LowerAlpha"
        assert str(sub.K[1].K[1].K[1].A.ListNumbering) == "/LowerRoman"
    assert fidelity(src, tmp_path / "out.pdf").problems == []


def test_a_detected_list_gets_levels_from_its_indents_and_a_flag_to_check_them():
    from pdf_accessibility_review.proposals import proposals_to_elements

    def block(o, x, text):
        return {"order": o, "type": "list_item", "page": 1, "text": text,
                "bbox": [x, 700 - 20 * o, 300, 710 - 20 * o], "artifact": False,
                "list_id": "#/groups/0", "level": None}  # fmt: skip

    (lst,) = proposals_to_elements(
        [block(0, 90, "one"), block(1, 114, "sub"), block(2, 90, "two")]
    )
    assert levels(lst["items"]) == [0, 1, 0]
    assert [f["code"] for f in lst["review"]] == ["list-nested"]
    assert lst["review"][0]["message"].startswith("1 of 3 items is indented")


def test_an_item_that_is_only_its_bullet_joins_the_item_after_it():
    from pdf_accessibility_review.lists import join_bare_markers

    its = [
        {"bbox": [72, 500, 76, 510], "text": "·"},
        {"bbox": [97, 498, 400, 510], "text": "For IT support: call"},
        {"bbox": [72, 480, 400, 490], "text": "For web help: call"},
        {"bbox": [72, 460, 80, 470], "text": "2."},
    ]
    out = join_bare_markers(its)
    assert [it["text"] for it in out] == [
        "· For IT support: call",
        "For web help: call",
        "2.",
    ]
    assert out[0]["bbox"] == [72, 498, 400, 510]
    infer_levels(out)
    assert levels(out) == [0, 0, 0]  # no longer read as nested
    assert (
        join_bare_markers([{"bbox": [0, 0, 1, 1], "text": "only text"}])[0]["text"]
        == "only text"
    )
