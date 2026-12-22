"""Font report: parsing veraPDF contexts, grouping, severity, and end-to-end on the gate samples."""

from pathlib import Path

import pytest

from pdf_accessibility_review.fonts import (
    AUTO_FIXED,
    FONT_DATA,
    NOT_EMBEDDED,
    UNICODE,
    FontInfo,
    build_report,
    font_report,
    inventory,
    kind_of,
    parse_context,
)
from pdf_accessibility_review.verapdf import RuleResult, VeraPdfNotFound, find_verapdf

SAMPLES = Path(__file__).resolve().parents[2] / "spikes" / "samples"

# Real contexts from veraPDF 1.30.4 on corpus files (object numbers shortened).
CTX_FONT = (
    "root/document[0]/pages[2](140 0 obj PDPage)/contentStream[0](270 0 obj "
    "PDSemanticContentStream)/operators[1116]/font[0](Times-Roman)"
)
CTX_DESCENDANT = (
    "root/document[0]/pages[2](140 0 obj PDPage)/contentStream[0](270 0 obj "
    "PDSemanticContentStream)/operators[1114]/font[0](VBLCXQ+RedHatText-Bold)"
    "/DescendantFonts[0](VBLCXQ+RedHatText-Bold)"
)
CTX_GLYPH = (
    "root/document[0]/pages[0](4 0 obj PDPage)/contentStream[0](13 0 obj "
    "PDSemanticContentStream)/operators[270]/usedGlyphs[35](AAAAAG+Calibri "
    "AAAAAG+Calibri 50 0  0 true)"
)
CTX_FIELD_GLYPH = (
    "root/document[0]/pages[0](74 0 obj PDPage)/annots[2](56 0 obj PDWidgetAnnot)"
    "/appearance[0]/contentStream[0](92 0 obj PDContentStream)/operators[8]"
    "/usedGlyphs[0](ZapfDingbats ZapfDingbats 52 0  0 false)"
)


def rule(rule_id: str, contexts: list[str], failed: int | None = None) -> RuleResult:
    clause = rule_id.rsplit("-", 1)[0]
    return RuleResult(
        rule_id,
        clause,
        f"description of {rule_id}. More.",
        len(contexts) if failed is None else failed,
        contexts,
    )


def test_parse_context_font_page_and_content_kind():
    loc = parse_context(CTX_FONT)
    assert (loc.font, loc.page, loc.form_field, loc.glyph_code) == (
        "Times-Roman",
        3,
        False,
        None,
    )
    assert parse_context(CTX_DESCENDANT).font == "VBLCXQ+RedHatText-Bold"


def test_parse_context_glyphs_and_form_fields():
    loc = parse_context(CTX_GLYPH)
    assert (loc.font, loc.page, loc.glyph_code) == ("AAAAAG+Calibri", 1, 50)
    field = parse_context(CTX_FIELD_GLYPH)
    assert field.form_field and field.font == "ZapfDingbats"


def test_kind_of():
    assert kind_of("7.21.7-1") == UNICODE
    assert kind_of("7.21.4.1-1") == NOT_EMBEDDED
    assert kind_of("7.21.3.2-1") == FONT_DATA
    assert kind_of("7.21.4.2-2") == AUTO_FIXED  # CIDSet: removed by finalize


def test_report_groups_by_kind_and_ignores_other_clauses():
    report = build_report(
        Path("x.pdf"),
        [
            rule(
                "7.21.3.2-1",
                [CTX_DESCENDANT, CTX_DESCENDANT.replace("VBLCXQ", "AAAAAA")],
            ),
            rule("7.21.4.1-1", [CTX_FONT]),
            rule("7.1-3", ["root/document[0]"]),  # not a font rule
        ],
        [],
    )
    assert [p.kind for p in report.problems] == [NOT_EMBEDDED, FONT_DATA]
    assert report.problems[1].fonts == [
        "AAAAAA+RedHatText-Bold",
        "VBLCXQ+RedHatText-Bold",
    ]
    assert report.expected_rules == {"7.21.3.2-1", "7.21.4.1-1"}
    text = report.to_text()
    assert "RedHatText-Bold (2 subsets)" in text
    assert "2 problem(s)" in text


def test_auto_fixed_rules_are_not_expected_after_export():
    report = build_report(Path("x.pdf"), [rule("7.21.4.2-2", [CTX_DESCENDANT])], [])
    assert report.expected_rules == set()
    assert report.blocking == []
    assert "fixes automatically" in report.to_text()


def test_unicode_severity_depends_on_where():
    in_content = build_report(Path("x.pdf"), [rule("7.21.7-1", [CTX_GLYPH])], [])
    only_fields = build_report(Path("x.pdf"), [rule("7.21.7-1", [CTX_FIELD_GLYPH])], [])
    assert in_content.problems[0].severity == "blocks reading"
    assert only_fields.problems[0].severity == "fails PDF/UA"
    assert only_fields.problems[0].where == "form fields"


def test_truncated_and_glyph_counts():
    report = build_report(
        Path("x.pdf"),
        [
            rule(
                "7.21.7-1",
                [CTX_GLYPH, CTX_GLYPH, CTX_GLYPH.replace(" 50 ", " 51 ")],
                failed=40,
            )
        ],
        [],
    )
    assert report.truncated
    assert report.problems[0].glyphs == 2  # distinct (font, code) pairs
    assert report.problems[0].occurrences == 3


def test_font_info_is_used_in_the_report():
    info = FontInfo("Helvetica", "Type1", False, False, False, True)
    report = build_report(
        Path("x.pdf"),
        [rule("7.21.4.1-1", [CTX_FONT.replace("Times-Roman", "Helvetica")])],
        [info],
    )
    assert "not embedded" in report.problems[0].font_info["Helvetica"]
    assert "14 standard PDF fonts" in report.problems[0].font_info["Helvetica"]


def test_inventory_on_samples():
    unembedded = {f.name: f for f in inventory(SAMPLES / "syllabus_untagged.pdf")}
    assert unembedded["Helvetica"].standard_14
    assert not unembedded["Helvetica"].embedded
    embedded = {
        f.name: f for f in inventory(SAMPLES / "syllabus_embedded_untagged.pdf")
    }
    assert all(f.embedded for name, f in embedded.items() if "Arial" in name)
    # ReportLab also lists Helvetica in the resources without drawing with it. The inventory
    # sees it; veraPDF (the end-to-end test) rightly doesn't report it. That is why problems
    # come from veraPDF and the inventory only describes fonts.
    assert not embedded["Helvetica"].embedded


def _has_verapdf() -> bool:
    try:
        return find_verapdf().exists()
    except VeraPdfNotFound:
        return False


@pytest.mark.skipif(not _has_verapdf(), reason="veraPDF not installed")
def test_font_report_end_to_end():
    report = font_report(SAMPLES / "syllabus_untagged.pdf")
    assert report.expected_rules == {"7.21.4.1-1"}
    assert {f for p in report.problems for f in p.fonts} >= {"Helvetica"}
    assert font_report(SAMPLES / "syllabus_embedded_untagged.pdf").problems == []
