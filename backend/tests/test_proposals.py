"""Docling blocks -> contract elements: mapping, list grouping, nothing dropped silently."""

from pdfua_remediator.proposals import TYPE_MAP, proposals_to_elements, propose


def block(kind, page=1, y=700, text="Some text", artifact=False, **extra):
    b = {
        "type": kind,
        "page": page,
        "bbox": [72, y, 540, y + 12],
        "text": text,
        "artifact": artifact,
        "level": None,
    }
    b.update(extra)
    return b


def item(page, y, list_id, text="• item"):
    return block("list_item", page, y, text, list_id=list_id)


def test_basic_types_and_reading_order():
    els = proposals_to_elements(
        [
            block("title", y=740, text="Report", level=None),
            block("section_header", y=720, text="Intro", level=2),
            block("text", y=700),
            block("picture", y=500, text=""),
        ]
    )
    assert [e["type"] for e in els] == ["H", "H", "P", "Figure"]
    assert els[0]["level"] == 1  # no level from Docling -> 1, never None
    assert els[1]["level"] == 2


def test_furniture_is_not_an_element_but_is_listed():
    blocks = [block("text"), block("page_footer", y=30, text="Page 1", artifact=True)]
    doc = propose(blocks, "x.pdf")
    assert [e["type"] for e in doc["elements"]] == ["P"]
    assert [a["text"] for a in doc["artifacts"]] == ["Page 1"]


def test_list_items_group_by_list_and_page():
    els = proposals_to_elements(
        [
            item(1, 700, "a"),
            item(1, 680, "a"),
            item(1, 600, "b"),  # another list on the same page
            # same id on the next page: a separate part (continuation is decided later)
            item(2, 700, "b"),
        ]
    )
    assert [(e["type"], e["page"], len(e["items"])) for e in els] == [
        ("L", 1, 2),
        ("L", 1, 1),
        ("L", 2, 1),
    ]
    first = els[0]
    assert first["bbox"] == [72, 680, 540, 712]  # union of its items
    # the internal grouping key never reaches the contract
    assert all("_list_id" not in e for e in els)


def test_list_interrupted_by_paragraph_starts_a_new_list():
    els = proposals_to_elements(
        [item(1, 700, "a"), block("text", y=650), item(1, 600, "a")]
    )
    assert [e["type"] for e in els] == ["L", "P", "L"]


def test_one_by_one_table_becomes_paragraph():
    # A 1x1 "table" is a box around text; as a table the engine would drop its text.
    els = proposals_to_elements([block("table", rows=1, cols=1, cells=[])])
    assert els[0]["type"] == "P"


def test_table_keeps_contract_cell_fields_only():
    cells = [
        {
            "row": r,
            "col": c,
            "row_span": 1,
            "col_span": 1,
            "header": None,
            "text": f"{r}{c}",
            "bbox": [72 + 100 * c, 600 - 20 * r, 172 + 100 * c, 620 - 20 * r],
            "docling_extra": 1,
        }
        for r in range(2)
        for c in range(2)
    ]
    els = proposals_to_elements([block("table", rows=2, cols=2, cells=cells)])
    t = els[0]
    assert (t["type"], t["rows"], t["cols"], len(t["cells"])) == ("Table", 2, 2, 4)
    assert all("docling_extra" not in c for c in t["cells"])


def test_unknown_type_is_reported_not_silently_dropped():
    doc = propose([block("text"), block("mystery_widget", page=2)], "x.pdf")
    assert [e["type"] for e in doc["elements"]] == ["P"]
    assert doc["dropped"] == [
        {"type": "mystery_widget", "page": 2, "text": "Some text"}
    ]


def test_text_like_labels_stay_readable():
    # Out-of-MVP kinds (formula, code, TOC, checkbox...) are tagged as P so their text is read.
    for kind in (
        "formula",
        "code",
        "document_index",
        "checkbox_selected",
        "footnote",
        "caption",
    ):
        assert TYPE_MAP[kind] == "P"


def test_title_is_first_heading():
    doc = propose(
        [block("text", y=760), block("section_header", y=740, text="Budget 2027")],
        "x.pdf",
    )
    assert doc["title"] == "Budget 2027"
    assert propose([block("text")], "x.pdf")["title"] == "Untitled"


def test_formulas_are_flagged_by_how_their_text_reads():
    readable, broken = proposals_to_elements(
        [
            block("formula", y=700, text="||ρ − σ||tr = max tr[P(ρ − σ)]"),
            block("formula", y=600, text="� aJ T 4� (1.1)"),
        ]
    )
    assert readable["type"] == broken["type"] == "P"
    assert [f["code"] for f in readable["review"]] == ["formula-as-text"]
    assert readable["review"][0]["level"] == "confirm"
    assert [(f["code"], f["level"]) for f in broken["review"]] == [
        ("formula-unreadable", "decide")
    ]
    assert "make it a figure" in broken["review"][0]["message"].lower()


def test_a_formula_with_no_text_at_all_is_a_decision():
    (el,) = proposals_to_elements([block("formula", text="")])
    assert el["review"][0]["code"] == "formula-unreadable"
