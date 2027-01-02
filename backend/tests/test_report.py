"""The accessibility report: what it says, what it leaves open, and that it stays safe HTML."""

from __future__ import annotations

import re
from html.parser import HTMLParser

from pdf_accessibility_review.report import (
    CHECKS,
    ReportData,
    build_report,
    checks_view,
)

FONT_RULE = "7.21.4.1-1"


def data(**changes) -> ReportData:
    reviewed = {
        "title": "Course guide", "lang": "en-US", "lang_from": "set",
        "edits": ["a", "b"],
        "elements": [
            {"type": "H", "level": 1}, {"type": "H", "level": 2}, {"type": "H", "level": 2},
            {"type": "P"},
            {"type": "L", "items": [{}, {}, {}]},
            {"type": "Figure", "alt": "A chart"}, {"type": "Figure", "alt": ""},
        ],
    }  # fmt: skip
    result = {
        "machine_checks_passed": True, "ua1_failed": {}, "fidelity_problems": [],
        "links": ["1 link(s) described by the reviewer", "2 link(s) described by their own words"],
        "bookmarks": ["3 bookmark(s) built from the headings (2 level(s))"],
        "review": {"elements": 7, "checked": 5, "figures_without_alt": 1},
    }  # fmt: skip
    given = {
        "name": "guide.pdf", "pages": 3, "exported_at": 1766470000.0, "sha256": "ab" * 32,
        "tool": "PDF Accessibility Review 1", "reviewed": reviewed, "result": result,
        "checks": checks_view(None, "v1"),
    }  # fmt: skip
    return ReportData(**(given | changes))


def text(page: str) -> str:
    page = re.sub(r"<style>.*?</style>", "", page, flags=re.DOTALL)
    return " ".join(re.sub(r"<[^>]+>", " ", page).split())


def test_the_report_says_what_was_done_and_what_is_open():
    said = text(build_report(data()))
    for line in (
        "Machine checks (veraPDF, PDF/UA-1): passed",
        "Tags checked by the reviewer: 5 of 7 elements",
        "The PDF had no tags. Tags were added.",
        "3 headings (1 at level 1, 2 at level 2)",
        "1 list with 3 items",
        "2 pictures, 1 with alternative text",
        "The reviewer made 2 changes.",
        "Links: 1 link described by the reviewer.",
        "Bookmarks: 3 bookmarks built from the headings (2 levels).",
        "2 elements were not marked as checked by the reviewer.",
        "1 picture has no alternative text.",
        "Not checked by a person: Reading order, Headings,",
    ):
        assert line in said, line
    assert "(s)" not in said


def test_tables_and_lists_over_pages_are_counted_once():
    d = data()
    later = {"continues": True}
    d.reviewed["elements"] = [
        {"type": "Table"}, {"type": "Table"} | later, {"type": "Table"} | later,
        {"type": "L", "items": [{}, {}]}, {"type": "L", "items": [{}]} | later,
        {"type": "L", "role": "TOC", "items": [{}]},
        {"type": "L", "role": "TOC", "items": [{}]} | later,
    ]  # fmt: skip
    said = text(build_report(d))
    assert "1 list with 3 items" in said
    assert "1 table of contents with 2 entries" in said
    assert "1 table." in said and "3 tables" not in said


def test_it_never_claims_conformance():
    said = text(build_report(data())).lower()
    assert "not a statement that the document conforms" in said
    assert "compliant" not in said and "is accessible" not in said


def test_checks_by_a_person():
    done = {
        "reviewer": "Ada",
        "checks": {
            "contrast": {
                "result": "problem",
                "note": "Grey",
                "at": 1766470000.0,
                "version": "v1",
            },
            "color": {"result": "ok", "note": "", "at": 1766470000.0, "version": "v0"},
        },
    }
    said = text(build_report(data(checks=checks_view(done, "v1"))))
    assert f"Checks by a person: 2 of {len(CHECKS)} recorded" in said
    assert "Reviewer Ada" in said and "Problems found Grey" in said
    assert "Problems found by a person: Contrast." in said
    assert "Checked before the last changes: Use of color." in said


def test_failed_rules_and_font_problems():
    failed = {FONT_RULE: "Fonts shall be embedded", "7.1-3": "Content shall be tagged"}
    result = {"machine_checks_passed": False, "ua1_failed": failed, "review": {}}
    said = text(build_report(data(result=result, font_rules=(FONT_RULE,))))
    assert (
        "veraPDF, PDF/UA-1): problems found" in said and "found 2 failed rules" in said
    )
    assert said.count("comes from the fonts in the original file") == 1


def test_kept_tags_have_no_review_of_elements():
    d = data()
    d.reviewed["tags_choice"] = "keep"
    d.result["review"] = None
    said = text(build_report(d))
    assert "The tags the PDF already had were kept" in said
    assert "elements" not in said and "3 headings" not in said


def test_text_from_the_document_cannot_become_markup():
    evil = "<script>alert(1)</script><img src=x>"
    d = data(name=evil)
    d.reviewed["title"] = evil
    d.result["writer_warnings"] = [evil]
    d.result["ua1_failed"] = {evil: evil}
    done = {"result": "ok", "note": evil, "at": 1766470000.0, "version": "v1"}
    d.checks = checks_view({"reviewer": evil, "checks": {"links": done}}, "v1")
    tags = set()

    class Tags(HTMLParser):
        def handle_starttag(self, tag, attrs):
            tags.add(tag)

    Tags().feed(build_report(d))
    assert not tags & {"script", "img"}
