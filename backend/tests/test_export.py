"""Export pieces: reviewer actions, finalize, the writer's report, the checks, and one end-to-end
export through the CLI (skipped when Java, the Accessure jar or the compiled writer is missing)."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pikepdf
import pytest

from pdf_accessibility_review.__main__ import main as cli
from pdf_accessibility_review.checks import (
    fidelity,
    structure_counts,
    structure_tree,
    tagged_text_by_page,
    tagged_text_ratio,
)
from pdf_accessibility_review.export import export
from pdf_accessibility_review.finalize import MergeError, finalize, read_attestation
from pdf_accessibility_review.review import attestation, promote
from pdf_accessibility_review.writer import WriterNotFound, WriterReport, classpath

FONTS = [
    Path("C:/Windows/Fonts/arial.ttf"),
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),  # Debian/Ubuntu (CI)
    Path("/usr/share/fonts/TTF/DejaVuSans.ttf"),
]


def make_pdf(path: Path, pages: list[list[tuple]]) -> None:
    """One text line per (y, text, size), or (y, text, size, x); an embedded TrueType font when one is available, so
    the only veraPDF failures are ours, not the font's."""
    from reportlab.pdfgen import canvas

    font = "Helvetica"
    ttf = next((f for f in FONTS if f.exists()), None)
    if ttf:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        pdfmetrics.registerFont(TTFont("Body", str(ttf)))
        font = "Body"
    c = canvas.Canvas(str(path), pagesize=(612, 792))
    for lines in pages:
        for y, text, size, *x in lines:
            c.setFont(font, size)
            c.drawString(x[0] if x else 72, y, text)
        c.showPage()
    c.save()


# --- reviewer actions -----------------------------------------------------------------------


def test_attestation_counts_checks_and_unresolved_items():
    cell = {"row": 0, "col": 0, "row_span": 1, "col_span": 1, "bbox": None, "text": "x"}
    reviewed = {
        "elements": [
            {"type": "P", "confirmed": True},
            {"type": "Figure", "alt": "  ", "confirmed": True},
            {"type": "Figure", "alt": "A chart"},
            {"type": "Table", "cells": [dict(cell, header=None)]},
            {"type": "Table", "cells": [dict(cell, header="column")]},
            {"type": "H", "confirmed": "yes"},  # not a real check: only true counts
            {"type": "Figure", "alt": "x^2", "review": [{"code": "formula-model-read"}]},
            {  # read by the model, then checked by the reviewer: not counted
                "type": "Figure", "alt": "y", "confirmed": True,
                "review": [{"code": "formula-model-read"}],
            },
        ],
        "formulas_left_out": 3,
        "artifacts": [{"kind": "decorative"}, {"kind": "page_footer"}],
        "characters": [{"font": "F", "code": 1, "text": "x"}, {"font": "F", "code": 2}],
    }  # fmt: skip
    assert attestation(reviewed) == {
        "elements": 8,
        "checked": 3,
        "figures_without_alt": 1,
        "tables_without_headers": 1,
        "formulas_model_unchecked": 1,
        "formulas_left_out": 3,
        "figures_decorative": 1,
        "characters_given_text": 1,
        "recognised_lines": 0,
        "recognised_unchecked": 0,
        "empty_header_cells": 0,
    }
    assert attestation({}) == {
        "elements": 0, "checked": 0, "figures_without_alt": 0, "tables_without_headers": 0,
        "formulas_model_unchecked": 0, "formulas_left_out": 0, "characters_given_text": 0,
        "empty_header_cells": 0, "figures_decorative": 0,
        "recognised_lines": 0, "recognised_unchecked": 0,
    }  # fmt: skip


def test_a_table_over_pages_is_one_table_with_the_headers_of_its_first_part():
    def part(header, text="x", **more):
        cells = [
            {"row": 0, "col": 0, "header": header, "text": text},
            {"row": 1, "col": 0, "header": None, "text": "x"},
        ]
        return {"type": "Table", "cells": cells} | more

    def counts(*elements):
        found = attestation({"elements": list(elements)})
        return found["tables_without_headers"], found["empty_header_cells"]

    later = part(None, continues=True)
    assert counts(part("column"), later, later) == (0, 0)
    assert counts(part(None), later, {"type": "P"}, part(None)) == (2, 0)
    assert counts(later, later) == (1, 0)  # its first part was removed
    # An empty corner is one open question, not one more for each page that repeats the row.
    corner = part("column", "", continues=True, repeat_header_rows=1)
    assert counts(part("column", ""), corner) == (0, 1)
    assert counts(part("column"), part("column", "", continues=True)) == (0, 1)


def test_promote_inserts_p_in_reading_order_and_removes_the_artifact():
    footer = {
        "page": 1,
        "bbox": [72, 40, 500, 52],
        "text": "Contact Services",
        "review": [],
    }
    reviewed = {
        "elements": [
            {"type": "H", "page": 1, "bbox": [72, 700, 300, 720], "text": "Title"},
            {"type": "P", "page": 1, "bbox": [72, 600, 500, 680], "text": "Body"},
            {"type": "P", "page": 2, "bbox": [72, 600, 500, 680], "text": "Next page"},
        ],
        "artifacts": [footer, {"page": 2, "bbox": [72, 40, 500, 52], "text": "x"}],
    }
    at = promote(reviewed, footer)
    assert at == 2  # after everything above it on page 1, before page 2
    assert reviewed["elements"][2] == {
        "type": "P",
        "page": 1,
        "bbox": [72, 40, 500, 52],
        "text": "Contact Services",
    }
    assert footer not in reviewed["artifacts"] and len(reviewed["artifacts"]) == 1


def test_promote_header_goes_before_the_page_content():
    header = {"page": 2, "bbox": [72, 750, 500, 762], "text": "Running head"}
    reviewed = {
        "elements": [
            {"type": "P", "page": 1, "bbox": [72, 600, 500, 680], "text": "a"},
            {"type": "P", "page": 2, "bbox": [72, 600, 500, 680], "text": "b"},
        ],
        "artifacts": [header],
    }
    assert promote(reviewed, header) == 1


def test_promote_at_the_end_of_the_document():
    footer = {"page": 2, "bbox": [72, 40, 500, 52], "text": "End note"}
    reviewed = {
        "elements": [
            {"type": "P", "page": 1, "bbox": [72, 600, 500, 680], "text": "a"}
        ],
        "artifacts": [footer],
    }
    assert promote(reviewed, footer) == 1


# --- finalize -------------------------------------------------------------------------------


def test_finalize_adds_document_entries_without_changing_the_page(tmp_path):
    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    make_pdf(src, [[(700, "Hello world", 12)]])
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.pages[0].obj.Annots = pikepdf.Array()
        fd = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.FontDescriptor, CIDSet=pdf.make_stream(b"\xff")
            )
        )
        pdf.Root.Extra = fd  # reachable, so it is saved
        pdf.save(src)

    result = finalize(src, dst, "My title", "de-DE")

    assert result.merged == [] and result.cidsets_removed == 1
    with pikepdf.open(dst) as pdf:
        assert str(pdf.Root.Lang) == "de-DE"
        assert pdf.Root.ViewerPreferences.DisplayDocTitle is True
        assert str(pdf.docinfo.Title) == "My title"
        assert pdf.pages[0].obj.Tabs == pikepdf.Name.S
        assert "/CIDSet" not in pdf.Root.Extra
        meta = pdf.open_metadata()
        assert meta["pdfuaid:part"] == "1" and meta["dc:title"] == "My title"
    assert fidelity(src, dst).problems == []


REVIEW = {
    "elements": 27,
    "checked": 25,
    "figures_without_alt": 1,
    "tables_without_headers": 0,
}


def test_finalize_writes_the_attestation_to_xmp(tmp_path):
    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    make_pdf(src, [[(700, "Hello world", 12)]])

    result = finalize(src, dst, "My title", review=REVIEW, edits=12)

    assert result.attestation_written
    att = read_attestation(
        dst
    )  # by full namespace: a fresh reader knows no "pdfreview" prefix
    assert {
        k: att[k] for k in ("Elements", "CheckedElements", "FiguresWithoutAlt")
    } == {
        "Elements": "27",
        "CheckedElements": "25",
        "FiguresWithoutAlt": "1",
    }
    assert att["TablesWithoutHeaders"] == "0" and att["Edits"] == "12"
    assert att["Tool"].startswith("PDF Accessibility Review")
    statement = att["Statement"]
    assert "checked 25 of 27 elements" in statement
    assert "1 figure had no alt text" in statement
    assert "not a conformance claim" in statement
    for word in ("compliant", "accessible"):  # automation never claims these
        assert word not in statement.lower()
    with pikepdf.open(dst) as pdf:
        assert pdf.open_metadata()["pdfuaid:part"] == "1"
    assert fidelity(src, dst).problems == []


def test_finalize_without_a_review_writes_no_attestation(tmp_path):
    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    make_pdf(src, [[(700, "Hello world", 12)]])
    result = finalize(src, dst, "My title")
    assert not result.attestation_written
    assert read_attestation(dst) is None


def _claim_pdfa(path: Path, part: str) -> None:
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        with pdf.open_metadata() as meta:
            meta.register_xml_namespace("http://www.aiim.org/pdfa/ns/id/", "pdfaid")
            meta["pdfaid:part"] = part
            meta["pdfaid:conformance"] = "B"
        pdf.save(path)


def _described(path: Path) -> list[str]:
    with pikepdf.open(path) as pdf:
        xmp = pdf.Root.Metadata.read_bytes()
    return re.findall(rb"<pdfaSchema:prefix>(\w+)</pdfaSchema:prefix>", xmp)


def test_finalize_describes_its_xmp_schemas_in_pdfa(tmp_path):
    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    make_pdf(src, [[(700, "Hello world", 12)]])
    _claim_pdfa(src, "2")

    result = finalize(src, dst, "My title", review=REVIEW, edits=3)

    assert result.attestation_written
    assert result.xmp_schemas_described == ["pdfuaid", "pdfreview"]
    assert read_attestation(dst)["Edits"] == "3"
    assert _described(dst) == [b"pdfuaid", b"pdfreview"]
    with pikepdf.open(dst) as pdf:
        meta = pdf.open_metadata()
        assert meta["pdfaid:part"] == "2" and meta["pdfuaid:part"] == "1"
        xmp = pdf.Root.Metadata.read_bytes()
    assert xmp.startswith(b"<?xpacket begin=") and xmp.rstrip().endswith(b"?>")
    for prop in (b"Tool", b"Statement", b"Edits", b"FiguresWithoutAlt"):
        assert b"<pdfaProperty:name>" + prop + b"</pdfaProperty:name>" in xmp

    # Finalizing the export again describes nothing twice.
    again = tmp_path / "again.pdf"
    assert finalize(dst, again, "My title", review=REVIEW).xmp_schemas_described == []
    assert _described(again) == [b"pdfuaid", b"pdfreview"]


def test_finalize_describes_only_pdfuaid_without_a_review(tmp_path):
    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    make_pdf(src, [[(700, "Hello world", 12)]])
    _claim_pdfa(src, "1")
    assert finalize(src, dst, "t").xmp_schemas_described == ["pdfuaid"]


def test_finalize_describes_no_schemas_without_a_pdfa_claim(tmp_path):
    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    make_pdf(src, [[(700, "Hello world", 12)]])
    assert finalize(src, dst, "t", review=REVIEW).xmp_schemas_described == []
    assert _described(dst) == []


def test_finalize_keeps_cidset_in_pdfa1(tmp_path):
    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    make_pdf(src, [[(700, "Hello", 12)]])
    with pikepdf.open(src, allow_overwriting_input=True) as pdf:
        pdf.Root.Extra = pdf.make_indirect(
            pikepdf.Dictionary(
                Type=pikepdf.Name.FontDescriptor, CIDSet=pdf.make_stream(b"\xff")
            )
        )
        with pdf.open_metadata() as meta:
            meta.register_xml_namespace("http://www.aiim.org/pdfa/ns/id/", "pdfaid")
            meta["pdfaid:part"] = "1"
        pdf.save(src)
    assert finalize(src, dst, "t").cidsets_removed == 0


def test_finalize_refuses_a_merge_it_cannot_do_and_writes_nothing(tmp_path):
    src, dst = tmp_path / "in.pdf", tmp_path / "out.pdf"
    make_pdf(src, [[(700, "Hello", 12)], [(700, "World", 12)]])
    parts = [
        {"type": "Table", "page": 1, "order": 0, "size": 1, "continues": False},
        {"type": "Table", "page": 2, "order": 1, "size": 1, "continues": True},
    ]
    Path(f"{src}.map.json").write_text(json.dumps(parts), encoding="utf-8")
    with pytest.raises(MergeError, match="no structure tree"):
        finalize(src, dst, "t")
    assert not dst.exists()


# --- writer report and checks ---------------------------------------------------------------


def test_writer_report_parsing():
    r = WriterReport(
        lines=[
            "elements: 3",
            "WARNING #2 H: no text inside bbox, skipped: x",
            "header/footer text chunks left as Artifact (pagination): 4",
            "text chunks left as Artifact: 2",
        ]
    )
    assert r.warnings == ["WARNING #2 H: no text inside bbox, skipped: x"]
    assert r.text_left_as_artifact == 2
    assert WriterReport(lines=["elements: 3"]).text_left_as_artifact is None


def test_checks_on_an_untagged_pdf(tmp_path):
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    make_pdf(a, [[(700, "Same text", 12)]])
    make_pdf(b, [[(700, "Other text", 12)]])
    assert structure_counts(a) == {} and structure_tree(a) == []
    assert tagged_text_by_page(a) == [""] and tagged_text_ratio(a) == 0.0
    assert fidelity(a, a).problems == []
    problems = fidelity(a, b).problems
    assert any("pixel diff" in p for p in problems)
    assert any("characters changed" in p for p in problems)


# --- end to end ------------------------------------------------------------------------------


def _writer_available() -> bool:
    try:
        classpath()
    except WriterNotFound:
        return False
    return shutil.which("java") is not None


@pytest.mark.skipif(not _writer_available(), reason="Java writer not built (see gate)")
def test_cli_export_end_to_end(tmp_path, capsys):
    src = tmp_path / "doc.pdf"
    make_pdf(
        src,
        [
            [
                (700, "Annual Report", 20),
                (660, "This paragraph explains the purpose of the report.", 11),
            ]
        ],
    )
    reviewed = {
        "source": str(src),
        "title": "Annual Report",
        "lang": "en-US",
        "elements": [
            {
                "type": "H",
                "level": 1,
                "page": 1,
                "bbox": [70, 695, 260, 718],
                "text": "Annual Report",
            },
            {
                "type": "P",
                "page": 1,
                "bbox": [70, 655, 400, 672],
                "text": "This paragraph explains the purpose of the report.",
            },
        ],
        "artifacts": [],
    }
    rpath, out = tmp_path / "reviewed.json", tmp_path / "out.pdf"
    rpath.write_text(json.dumps(reviewed), encoding="utf-8")

    code = cli(["export", str(rpath), "-o", str(out), "--workdir", str(tmp_path / "w")])

    printed = capsys.readouterr()
    assert code == 0, printed
    assert "review: attestation written to the PDF's XMP metadata" in printed.out
    counts = structure_counts(out)
    assert counts.get("H1") == 1 and counts.get("P") == 1
    tree = "\n".join(structure_tree(out))
    assert "H1  | Annual Report" in tree
    assert "P  | This paragraph explains the purpose of the report." in tree
    assert tagged_text_ratio(out) == 1.0
    assert fidelity(src, out).problems == []
    with pikepdf.open(out) as pdf:
        assert str(pdf.docinfo.Title) == "Annual Report"


@pytest.mark.skipif(not _writer_available(), reason="Java writer not built (see gate)")
def test_export_closes_heading_gaps_and_says_so(tmp_path):
    names = ["Report", "Method", "Sample", "Results", "Tables", "Annex", "Sources"]
    levels = [1, 3, 3, 2, 3, 1, 2]
    src, out = tmp_path / "doc.pdf", tmp_path / "out.pdf"
    # Two pages; the levels carry on from one to the next.
    spots = [(1, 700 - 40 * i) for i in range(4)] + [
        (2, 700 - 40 * i) for i in range(3)
    ]
    pages: list[list[tuple[float, str, int]]] = [[], []]
    for name, (page, y) in zip(names, spots, strict=True):
        pages[page - 1].append((y, name, 16))
    make_pdf(src, pages)
    elements = [
        {
            "type": "H",
            "level": lv,
            "page": p,
            "bbox": [70, y - 5, 300, y + 16],
            "text": t,
        }
        for t, lv, (p, y) in zip(names, levels, spots, strict=True)
    ]

    result = export({"source": str(src), "title": "Report", "elements": elements}, out)

    headings = [x.split() for x in structure_tree(out) if re.match(r"\s*H\d", x)]
    assert [(h[-1], h[0]) for h in headings] == list(
        zip(names, ["H1", "H2", "H2", "H2", "H3", "H1", "H2"], strict=True)
    )
    changed = "set to level 3, written as level 2"
    assert [w.split(" (")[0] for w in result.writer.warnings] == [
        f"WARNING #2 H: {changed}",
        f"WARNING #3 H: {changed}",
    ]


@pytest.mark.skipif(not _writer_available(), reason="Java writer not built (see gate)")
def test_cli_export_of_a_reviewed_list(tmp_path, capsys):
    """The list as the review UI leaves it: a wrapped item joined into one (its box is the union
    of the two lines) and a missed last item added from the paragraph after the list."""
    src = tmp_path / "list.pdf"
    make_pdf(
        src,
        [
            [
                (700, "Packing list", 18),
                (660, "• Bring a pen", 11),
                (644, "   and paper", 11),
                (624, "• Arrive early", 11),
                (604, "• Bring water", 11),
            ]
        ],
    )
    reviewed = {
        "source": str(src),
        "title": "Packing list",
        "lang": "en-US",
        "elements": [
            {
                "type": "H",
                "level": 1,
                "page": 1,
                "bbox": [70, 695, 260, 716],
                "text": "Packing list",
            },
            {
                "type": "L",
                "page": 1,
                "bbox": [70, 600, 300, 672],
                "items": [
                    {"bbox": [70, 640, 300, 672], "text": "• Bring a pen and paper"},
                    {"bbox": [70, 620, 300, 636], "text": "• Arrive early"},
                    {"bbox": [70, 600, 300, 616], "text": "• Bring water"},
                ],
            },
        ],
        "artifacts": [],
    }
    rpath, out = tmp_path / "reviewed.json", tmp_path / "out.pdf"
    rpath.write_text(json.dumps(reviewed), encoding="utf-8")

    code = cli(["export", str(rpath), "-o", str(out), "--workdir", str(tmp_path / "w")])

    assert code == 0, capsys.readouterr()
    counts = structure_counts(out)
    assert counts.get("L") == 1 and counts.get("LI") == 3 and counts.get("Lbl") == 3
    tree = "\n".join(structure_tree(out))
    assert "LBody  | Bring a pen and paper" in tree  # the joined item is one LI
    assert "LBody  | Bring water" in tree  # the added item
    assert tagged_text_ratio(out) == 1.0
    assert fidelity(src, out).problems == []


@pytest.mark.skipif(not _writer_available(), reason="Java writer not built (see gate)")
def test_cli_export_of_drawn_and_overlapping_boxes(tmp_path, capsys):
    """Boxes from the review UI: a paragraph the reviewer drew for a line the detector missed
    (whole points), and a box drawn over an earlier one. The UI tells the reviewer the shared
    words are tagged once, in the earlier element; this checks the writer does that."""
    src = tmp_path / "boxes.pdf"
    make_pdf(
        src,
        [
            [
                (700, "Field notes", 18),
                (660, "The first paragraph was detected.", 11),
                (630, "This line was missed by the detector.", 11),
            ]
        ],
    )
    reviewed = {
        "source": str(src),
        "title": "Field notes",
        "lang": "en-US",
        "elements": [
            {
                "type": "H",
                "level": 1,
                "page": 1,
                "bbox": [70, 695, 260, 716],
                "text": "Field notes",
            },
            {
                "type": "P",
                "page": 1,
                "bbox": [70, 655, 400, 672],
                "text": "The first paragraph was detected.",
            },
            {
                "type": "P",
                "page": 1,
                "bbox": [70, 650, 400, 676],
                "text": "The first paragraph was detected.",
            },
            {
                "type": "P",
                "page": 1,
                "bbox": [70, 626, 400, 642],
                "text": "This line was missed by the detector.",
            },
        ],
        "artifacts": [],
    }
    rpath, out = tmp_path / "reviewed.json", tmp_path / "out.pdf"
    rpath.write_text(json.dumps(reviewed), encoding="utf-8")

    code = cli(["export", str(rpath), "-o", str(out), "--workdir", str(tmp_path / "w")])

    assert code == 0, capsys.readouterr()
    tree = structure_tree(out)
    paragraphs = [line.strip() for line in tree if line.strip().startswith("P ")]
    assert paragraphs == [
        "P  | The first paragraph was detected.",
        "P  | This line was missed by the detector.",
    ]
    assert tagged_text_ratio(out) == 1.0
    assert fidelity(src, out).problems == []


def _verapdf_available() -> bool:
    from pdf_accessibility_review.verapdf import VeraPdfNotFound, find_verapdf

    try:
        find_verapdf()
    except VeraPdfNotFound:
        return False
    return True


@pytest.mark.skipif(not _writer_available(), reason="Java writer not built (see gate)")
def test_export_of_an_edited_table_grid(tmp_path):
    """A grid as the review UI leaves it after: merging a wrapped row into the row above (one
    cell box over both lines), splitting column 2 in two (an empty cell with a box, and one whose
    box fell wholly on the other side: no box). The writer must build it with nothing dropped."""
    from reportlab.pdfgen import canvas

    from pdf_accessibility_review.export import export

    src = tmp_path / "grid.pdf"
    font = "Helvetica"
    ttf = next((f for f in FONTS if f.exists()), None)
    if ttf:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        pdfmetrics.registerFont(TTFont("Body", str(ttf)))
        font = "Body"
    c = canvas.Canvas(str(src), pagesize=(612, 792))
    c.setFont(font, 16)
    c.drawString(72, 740, "Pioneers")
    c.setFont(font, 11)
    for x, y, text in [
        (72, 700, "Name"),
        (272, 700, "Born"),
        (72, 680, "Ada Lovelace,"),
        (272, 680, "1815"),
        (72, 668, "Countess"),
        (72, 650, "Alan Turing"),
        (272, 650, "1912"),
    ]:
        c.drawString(x, y, text)
    c.showPage()
    c.save()

    def cell(row, col, bbox, text, header=None):
        return {
            "row": row,
            "col": col,
            "row_span": 1,
            "col_span": 1,
            "bbox": bbox,
            "header": header,
            "text": text,
        }

    reviewed = {
        "source": str(src),
        "title": "Pioneers",
        "lang": "en-US",
        "elements": [
            {
                "type": "H",
                "level": 1,
                "page": 1,
                "bbox": [70, 735, 200, 758],
                "text": "Pioneers",
            },
            {
                "type": "Table",
                "page": 1,
                "bbox": [70, 645, 470, 712],
                "rows": 3,
                "cols": 3,
                "cells": [
                    cell(0, 0, [70, 694, 270, 712], "Name", "column"),
                    cell(0, 1, [270, 694, 370, 712], "Born", "column"),
                    cell(0, 2, [370, 694, 470, 712], "", "column"),
                    cell(1, 0, [70, 664, 270, 694], "Ada Lovelace, Countess"),
                    cell(1, 1, [270, 664, 370, 694], "1815"),
                    cell(1, 2, None, ""),
                    cell(2, 0, [70, 645, 270, 664], "Alan Turing"),
                    cell(2, 1, [270, 645, 370, 664], "1912"),
                    cell(2, 2, [370, 645, 470, 664], ""),
                ],
            },
        ],
        "artifacts": [],
    }

    check = _verapdf_available()
    result = export(reviewed, tmp_path / "out.pdf", check=check, workdir=tmp_path / "w")

    assert not any("WARNING" in line for line in result.writer.lines), (
        result.writer.lines
    )
    counts = structure_counts(result.output)
    assert counts.get("TR") == 3 and counts.get("TH") == 3 and counts.get("TD") == 6
    tree = "\n".join(structure_tree(result.output))
    assert (
        "TD  | Ada Lovelace, Countess" in tree
    )  # the merged row: one cell over both lines
    assert "TD  | 1912" in tree
    assert tagged_text_ratio(result.output) == 1.0
    assert fidelity(src, result.output).problems == []
    if check:
        assert not result.ua1_failed, result.ua1_failed


@pytest.mark.skipif(not _writer_available(), reason="Java writer not built (see gate)")
def test_export_of_math_turned_into_a_described_figure(tmp_path):
    """Math with no image, only characters, that the reviewer made a Figure with alt text: the
    characters go into the Figure (read as its alt text), not into a P of gibberish."""
    from pdf_accessibility_review.export import export

    src = tmp_path / "math.pdf"
    make_pdf(
        src,
        [[(700, "Energy", 16), (660, "The relation is:", 11), (630, "E = m c 2", 14)]],
    )
    reviewed = {
        "source": str(src),
        "title": "Energy",
        "lang": "en-US",
        "elements": [
            {
                "type": "H",
                "level": 1,
                "page": 1,
                "bbox": [70, 695, 200, 716],
                "text": "Energy",
            },
            {
                "type": "P",
                "page": 1,
                "bbox": [70, 655, 400, 672],
                "text": "The relation is:",
            },
            {
                "type": "Figure",
                "page": 1,
                "bbox": [70, 625, 200, 646],
                "alt": "E equals m c squared",
                "latex": "E = mc^{2}",  # the accepted suggestion: a record, ignored by the writer
            },
        ],
        "artifacts": [],
    }
    check = _verapdf_available()
    result = export(reviewed, tmp_path / "out.pdf", check=check, workdir=tmp_path / "w")

    assert not any("WARNING" in line for line in result.writer.lines), (
        result.writer.lines
    )
    tree = "\n".join(structure_tree(result.output))
    assert 'Figure  [Alt: "E equals m c squared"]  | E = m c 2' in tree
    assert fidelity(src, result.output).problems == []
    if check:
        assert not result.ua1_failed, result.ua1_failed


def _marked_as(pdf_path: Path) -> list[tuple[str, str]]:
    """(what, innermost marked-content tag) for every image drawn and text shown."""
    found, open_tags = [], []
    with pikepdf.open(pdf_path) as pdf:
        for page in pdf.pages:
            for operands, operator in pikepdf.parse_content_stream(page):
                op = str(operator)
                if op in ("BMC", "BDC"):
                    open_tags.append(str(operands[0]))
                elif op == "EMC":
                    open_tags.pop()
                elif op in ("Do", "Tj", "TJ"):
                    what = "image" if op == "Do" else "text"
                    found.append((what, open_tags[-1] if open_tags else "none"))
    return found


@pytest.mark.skipif(not _writer_available(), reason="Java writer not built (see gate)")
def test_a_decorative_image_and_the_text_in_it_are_skipped_and_recorded(tmp_path):
    from PIL import Image
    from reportlab.pdfgen import canvas

    pixel, src = tmp_path / "image.png", tmp_path / "doc.pdf"
    Image.new("RGB", (60, 40), (30, 90, 200)).save(pixel)
    c = canvas.Canvas(str(src), pagesize=(612, 792))
    c.drawString(72, 700, "Real text")
    c.drawImage(str(pixel), 72, 500, 120, 80)
    c.drawImage(str(pixel), 300, 500, 120, 80)
    c.drawString(310, 540, "On the image")
    c.save()
    text = {"type": "P", "page": 1, "bbox": [70, 695, 200, 712], "text": "Real text"}
    figure = {"type": "Figure", "page": 1, "bbox": [72, 500, 192, 580], "alt": "Blue"}
    box = [300, 500, 420, 580]
    reviewed = {
        "source": str(src),
        "title": "t",
        "lang": "en-US",
        "elements": [text, figure],
        "artifacts": [
            {"kind": "decorative", "page": 1, "bbox": box, "text": "On the image"}
        ],
    }

    result = export(reviewed, tmp_path / "out.pdf")

    marked = _marked_as(tmp_path / "out.pdf")
    assert sorted(marked) == [
        ("image", "/Artifact"),
        ("image", "/Figure"),
        ("text", "/Artifact"),
        ("text", "/P"),
    ]
    assert result.review["figures_decorative"] == 1
    assert "review: 1 image marked as decorative by the reviewer" in result.summary()
    record = read_attestation(tmp_path / "out.pdf")
    assert record["FiguresDecorative"] == "1"
    assert "1 image was marked as decorative by the reviewer" in record["Statement"]
    assert fidelity(src, tmp_path / "out.pdf").problems == []
