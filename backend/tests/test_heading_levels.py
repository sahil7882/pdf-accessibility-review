"""Heading levels from the print style, and which headings are flagged as doubtful."""

import json
from pathlib import Path

import pikepdf

from pdf_accessibility_review.heading_levels import (
    fill_styles,
    read_styles,
    set_levels,
    unstyled,
)
from pdf_accessibility_review.proposals import propose

BODY = {
    "size": 11.0,
    "bold": False,
    "italic": False,
    "colour": [0, 0, 0],
    "read": False,
}


def style(size=11.0, bold=False, **more):
    return BODY | {"size": size, "bold": bold} | more


def h(text, look=None):
    return {"type": "H", "level": 1, "text": text, "_style": look}


def p(text="Ordinary text that fills the page. " * 5, look=BODY):
    return {"type": "P", "text": text, "_style": look}


def levels(*elements):
    """The level of each heading, None for a doubtful one."""
    set_levels(list(elements))
    return [
        None if e.get("review") else e["level"] for e in elements if e["type"] == "H"
    ]


def test_headings_printed_alike_share_a_level_and_larger_ones_rank_higher():
    section, part = style(14, bold=True), style(bold=True)
    assert levels(
        h("Title", style(20)),
        h("One", section),
        p(),
        h("Part", part),
        p(),
        h("Two", section),
        p(),
    ) == [1, 2, 3, 2]
    # The title looks like the sections: it is still the title.
    assert levels(h("Title", section), p(), h("One", section), p()) == [1, 2]


def test_section_numbers_beat_the_style():
    look = style(12, bold=True)
    names = ["A Title", "Abstract", "1 First", "1.1 Part", "2 Second", "2.1 Part"]
    found = levels(*(e for n in names for e in (h(n, look), p())))
    assert found == [1, 2, 2, 3, 2, 3]


def test_a_heading_without_a_number_goes_with_the_numbered_ones_it_looks_like():
    section, part = style(18, bold=True), style(14, bold=True)
    elements = [
        h("Minutes", style(24)),
        h("A. Opening", section),
        h("A.1. Welcome", part),
        h("Recorded", style(9)),
        p(),
        h("A.2. Roll call", part),
        h("Thanks", part),
        h("B. Business", section),
        h("Annex", section),
        p(),
    ]
    assert levels(*elements) == [1, 2, 3, 4, 3, 3, 2, 2]


def test_a_document_with_hardly_any_text_does_not_show_what_body_text_looks_like():
    white = style(23, bold=True)
    title = "The budget of the parks department for the coming year"
    assert levels(h(title, white), p("April", white), h("Costs", style(13))) == [1, 2]


def test_list_items_and_sentences_are_flagged_but_stay_headings():
    section = style(14, bold=True)
    elements = [
        h("Title", section),
        h("Bring a pen", BODY),
        h("Bring paper", BODY),
        h("Bring a ruler", BODY),
        p(),
        h("Late work is not accepted.", BODY),
        h("Grading", section),
        p(),
    ]
    assert levels(*elements) == [1, None, None, None, None, 2]
    flagged = elements[1]
    assert flagged["type"] == "H" and flagged["level"] == 2
    assert [f["code"] for f in flagged["review"]] == ["heading-doubtful"]


def test_numbered_labels_in_body_text_are_not_doubted():
    title = h("Title", style(20))
    long = "Keep every playground clean, safe and open to all visitors"
    goals = [h(f"Goal {n} {long}", BODY) for n in ("1a", "1b", "2a")]
    assert levels(title, *goals, p()) == [1, 2, 2, 2]
    # The same words without numbers of their own are.
    assert levels(h("Title", style(20)), *(h(long, BODY) for _ in "abc"), p()) == [
        1,
        None,
        None,
        None,
    ]


def test_sizes_read_from_a_picture_are_estimates():
    sizes = (19.5, 21.5, 14, 19)
    for read, expected in ((True, [1, 2, 3, 2]), (False, [1, 2, 3, 3])):
        looks = [style(s, read=read) for s in sizes]
        assert levels(*(e for s in looks for e in (h("Words", s), p()))) == expected


def test_without_styles_the_levels_of_the_layout_model_stay():
    elements = [h("Title"), h("One") | {"level": 3}, p(look=None)]
    assert levels(*elements) == [1, 3]


def test_styles_are_read_from_the_page(tmp_path):
    pdf = pikepdf.new()
    page = pdf.add_blank_page(page_size=(400, 400))
    fonts = {
        f"/F{i}": pikepdf.Dictionary(
            Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=name
        )
        for i, name in enumerate(
            (pikepdf.Name.Helvetica, pikepdf.Name("/Helvetica-BoldOblique"))
        )
    }
    page.Resources = pikepdf.Dictionary(Font=pikepdf.Dictionary(fonts))
    page.Contents = pdf.make_stream(
        b"BT /F1 1 Tf 18 0 0 18 50 300 Tm 1 0 0 rg (Heading) Tj ET "
        b"BT /F0 11 Tf 50 200 Td 0 g (Body) Tj ET BT 3 Tr /F0 9 Tf 50 100 Td (Read) Tj ET"
    )
    path = tmp_path / "a.pdf"
    pdf.save(path)
    boxes = [(1, [40, y, 390, y + 25]) for y in (295, 195, 95, 10)]
    heading, body, read, nothing = read_styles(path, boxes)
    assert heading == style(18, True, italic=True, colour=[7, 0, 0])
    assert body == BODY
    assert read == style(9, read=True)
    assert nothing is None

    # Blocks stored by an earlier version get theirs, once.
    base = {"page": 1, "artifact": False, "level": None}
    blocks = [
        base | {"type": "section_header", "bbox": boxes[0][1], "text": "Heading"},
        base | {"type": "section_header", "bbox": boxes[3][1], "text": "None"},
        base | {"type": "picture", "bbox": boxes[1][1], "text": ""},
    ]
    assert fill_styles(path, blocks) == 2
    assert blocks[0]["style"] == heading and unstyled(blocks) == []
    assert all("_style" not in e for e in propose(blocks, "a.pdf")["elements"])


def test_a_doubtful_heading_is_not_the_title():
    base = {"page": 1, "bbox": [0, 0, 9, 9], "artifact": False, "level": 1}
    blocks = [
        base | {"type": "section_header", "text": t, "style": s}
        for t, s in (("Please read this first.", BODY), ("Rules", style(20)))
    ] + [base | {"type": "text", "text": "Words " * 40, "style": BODY}]
    doc = propose(blocks, "a.pdf")
    assert doc["title"] == "Rules"


# --- real documents --------------------------------------------------------------------------


def _labelled():
    """17 public documents, their headings labelled by hand with the levels that would be right (0:
    not a heading). Only print styles and the shape of the headings are stored: letters are
    masked, and so are digits outside section numbers and labels."""
    data = json.loads(
        (Path(__file__).parent / "data" / "heading_levels.json").read_text("utf-8")
    )
    for doc in data["documents"]:
        elements = []
        for row in doc["elements"]:
            if row == 0:  # a list, table or figure
                elements.append({"type": "L"})
                continue
            look = None if row[0] is None else data["styles"][row[0]]
            if isinstance(row[1], str):
                elements.append(h(row[1], look))
            else:
                elements.append(p(("X" if row[2] else "x") * row[1], look))
        yield doc, elements


def test_levels_of_real_documents_do_not_get_worse():
    right = {"tuned": 0, "unseen": 0}
    found = wrong = 0
    for doc, elements in _labelled():
        got = [lv or 0 for lv in levels(*elements)]
        want = doc["levels"]
        shifts = (0, 1) if doc["or_one_deeper"] else (0,)
        right[doc["group"]] += max(
            sum(
                g in [lv and lv + by for lv in ok]
                for g, ok in zip(got, want, strict=False)
            )
            for by in shifts
        )
        found += sum(g == 0 and ok == [0] for g, ok in zip(got, want, strict=False))
        wrong += sum(g == 0 and 0 not in ok for g, ok in zip(got, want, strict=False))
    # Of 247 and 137 headings. Raise these when the rules get better.
    assert right["tuned"] >= 198 and right["unseen"] >= 105, right
    assert found >= 30  # of the 46 that are no headings
    assert wrong == 0  # real headings under suspicion
