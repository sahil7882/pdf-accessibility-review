"""Turn Docling's proposed blocks into a "reviewed document" and apply reviewer edits.

The reviewed document is the project's contract between the review UI and the tag
writer (see docs/architecture.md): elements in reading
order, each with type, page, bbox (PDF points, origin bottom-left) and type-specific
fields. Anything not listed becomes an Artifact.

Edit sets simulate what a reviewer does in the UI, so writer tests can check that each
edit shows up in the tagged PDF:
  none      accept the proposals as they are (used by the quality gate)
  syllabus  heading levels, merge two paragraphs, chart before table, alt text,
            table header row
  budget    heading levels, and correct a borderless table's grid that Docling
            mis-shaped (5x3 with a row-spanned and a column-spanned header)
  schedule  promote the footer flagged as content (an accessibility-services notice) to a P,
            once, where it first appears

Usage (from backend/):
  uv run python ../spikes/make_reviewed.py BLOCKS.json SOURCE.pdf OUT.json [--edits SET]
"""

import argparse
import json
import sys
from pathlib import Path

from pdf_accessibility_review.proposals import propose, union
from pdf_accessibility_review.review import promote


def find(elements, text_start):
    for i, e in enumerate(elements):
        if e.get("text", "").startswith(text_start):
            return i
    raise KeyError(text_start)


def fix_heading_levels(elements, title_start, edits):
    """The document title is H1, Docling's level 1 -> H2, deeper -> H3."""
    title = find(elements, title_start)
    for i, e in enumerate(elements):
        if e["type"] != "H":
            continue
        new = 1 if i == title else {1: 2, 2: 3}.get(e["level"], 3)
        if new != e["level"]:
            edits.append(f"level H{e['level']} -> H{new}: {e['text']}")
            e["level"] = new


def edits_syllabus(reviewed):
    elements = reviewed["elements"]
    edits = []
    fix_heading_levels(elements, "History 210", edits)

    a = find(elements, "Students are expected")
    b = a + 1
    assert elements[b]["type"] == "P" and elements[b]["page"] == elements[a]["page"]
    elements[a]["bbox"] = union(elements[a]["bbox"], elements[b]["bbox"])
    elements[a]["text"] += " " + elements[b]["text"]
    del elements[b]
    edits.append("merged 2 paragraphs under 'Course Overview' into 1 P")

    fig = next(i for i, e in enumerate(elements) if e["type"] == "Figure")
    elements[fig]["alt"] = (
        "Bar chart of grade weighting: Essays 20%, Midterm 25%, Final 30%, Participation 25%."
    )
    edits.append("alt text on the grade-weighting chart")
    tbl = next(i for i, e in enumerate(elements) if e["type"] == "Table")
    elements.insert(tbl, elements.pop(fig))
    edits.append("reordered: chart now before the grading table")

    for e in elements:
        if e["type"] == "Table":
            for c in e["cells"]:
                c["header"] = "column" if c["row"] == 0 else c["header"]
    edits.append("table: first row is the header row")
    return edits


def edits_budget(reviewed):
    elements = reviewed["elements"]
    edits = []
    fix_heading_levels(elements, "Parks Department", edits)

    # Docling read the borderless table as 4x3, merging the two header rows and missing
    # both spans. The reviewer redraws the grid: 5 rows x 3 cols. Grid lines are the
    # table's column and row boundaries (in the UI the reviewer drags them).
    t = next(e for e in elements if e["type"] == "Table")
    x0, y0, x1, y1 = t["bbox"]
    xs = [x0, x0 + 158.4, x0 + 252.0, x1]  # column widths 2.2in, 1.3in, 1.3in
    rh = (y1 - y0) / 5
    ys = [y1 - i * rh for i in range(6)]  # top -> bottom

    def cell(r, c, text, header=None, rs=1, cs=1):
        return {
            "row": r,
            "col": c,
            "row_span": rs,
            "col_span": cs,
            "bbox": [
                round(xs[c], 2),
                round(ys[r + rs], 2),
                round(xs[c + cs], 2),
                round(ys[r], 2),
            ],
            "header": header,
            "text": text,
        }

    t["rows"], t["cols"] = 5, 3
    t.pop("review", None)  # the reviewer resolved the proposal's to-dos for this table
    t["cells"] = [
        cell(0, 0, "Program", "column", rs=2),
        cell(0, 1, "Budget", "column", cs=2),
        cell(1, 1, "2026", "column"),
        cell(1, 2, "2027", "column"),
    ]
    for r, (name, a, b) in enumerate(
        [
            ("Maintenance", "1,200,000", "1,350,000"),
            ("Recreation", "850,000", "910,000"),
            ("Urban forestry", "300,000", "480,000"),
        ],
        start=2,
    ):
        t["cells"] += [cell(r, 0, name, "row"), cell(r, 1, a), cell(r, 2, b)]
    edits.append(
        "table grid corrected: 4x3 -> 5x3, 'Program' spans 2 rows, 'Budget' spans 2 columns, "
        "row headers in column 1"
    )
    return edits


def edits_schedule(reviewed):
    flagged = [a for a in reviewed["artifacts"] if a.get("review")]
    assert len(flagged) == 1, flagged
    at = promote(reviewed, flagged[0])
    return [
        f"footer promoted to content (P #{at}, page {flagged[0]['page']}): {flagged[0]['text'][:50]}"
    ]


EDIT_SETS = {
    "none": lambda reviewed: [],
    "schedule": edits_schedule,
    "syllabus": edits_syllabus,
    "budget": edits_budget,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("blocks")
    ap.add_argument("source_pdf")
    ap.add_argument("out")
    ap.add_argument("--edits", choices=sorted(EDIT_SETS), default="none")
    args = ap.parse_args()

    with open(args.blocks, encoding="utf-8") as f:
        found = json.load(f)
    blocks = found["blocks"]
    reviewed = propose(
        blocks,
        str(Path(args.source_pdf).resolve()),
        recognised=found.get("recognised"),
    )
    elements, artifacts = reviewed["elements"], reviewed["artifacts"]
    for b in reviewed["dropped"]:
        print(
            f"  unmapped block type {b['type']!r} on page {b['page']}, dropped",
            file=sys.stderr,
        )
    edits = EDIT_SETS[args.edits](reviewed)
    reviewed["edits"] = edits
    reviewed["title"] = next(
        (e["text"] for e in elements if e["type"] == "H"), "Untitled"
    )
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(reviewed, f, indent=2, ensure_ascii=False)
    print(
        f"{len(elements)} elements, {len(artifacts)} artifacts, {len(edits)} edits -> {args.out}"
    )
    for e in edits:
        print("  -", e)


if __name__ == "__main__":
    main()
