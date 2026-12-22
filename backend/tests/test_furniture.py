"""Furniture proposals: grouping repeated headers/footers and flagging ones that carry content."""

from pdf_accessibility_review.furniture import (
    group_key,
    is_substantive,
    propose_artifacts,
)

NOTICE = (
    "In compliance with the Americans with Disabilities Act, individuals needing "
    "special accommodations should contact the district office at least three days ahead."
)


def block(page, text, kind="page_footer", artifact=True, y=30):
    return {
        "type": kind,
        "page": page,
        "bbox": [72, y, 540, y + 12],
        "text": text,
        "artifact": artifact,
    }


def test_page_numbers_group_together():
    assert group_key("Page 3 of 9") == group_key("Page  12 of 9") == "page # of #"


def test_substantive():
    assert is_substantive(NOTICE)
    assert not is_substantive("Page 3 of 9")
    assert not is_substantive("Board of Education Minutes - March 2026")


def test_repeated_notice_is_flagged_once_and_page_numbers_not_at_all():
    blocks = [block(p, NOTICE) for p in (1, 2, 3)]
    blocks += [block(p, f"Page {p}", y=15) for p in (1, 2, 3)]
    blocks += [block(1, "Body text", kind="text", artifact=False)]
    arts = propose_artifacts(blocks)
    assert len(arts) == 6  # body text is not furniture
    flagged = [a for a in arts if a.get("review")]
    assert (
        len(flagged) == 1 and flagged[0]["page"] == 1 and flagged[0]["text"] == NOTICE
    )
    assert flagged[0]["pages"] == [1, 2, 3]
    assert "on 3 pages" in flagged[0]["review"][0]["message"]
    numbers = [a for a in arts if a["text"].startswith("Page")]
    assert all("review" not in a for a in numbers) and numbers[0]["pages"] == [1, 2, 3]


def test_artifacts_are_in_page_then_top_down_order():
    arts = propose_artifacts(
        [
            block(2, "b", y=700),
            block(1, "x", y=20),
            block(1, "a", y=760, kind="page_header"),
        ]
    )
    assert [(a["page"], a["text"]) for a in arts] == [(1, "a"), (1, "x"), (2, "b")]


def test_split_footer_joins_its_group_and_is_flagged_once():
    line1 = (
        "In compliance with the Americans with Disabilities Act, individuals needing"
    )
    line2 = "special accommodations should contact the district office at least three days ahead."
    blocks = [
        block(1, NOTICE),
        block(2, NOTICE),
        block(3, line1, y=42),
        block(3, line2, y=30),
        block(1, "7", y=10),  # a bare page number must not swallow or hide the notice
    ]
    out = propose_artifacts(blocks)
    notice = [a for a in out if a["group"] == group_key(NOTICE)]
    assert len(notice) == 4
    assert all(a["pages"] == [1, 2, 3] for a in notice)
    assert [a["page"] for a in out if a.get("review")] == [1]
