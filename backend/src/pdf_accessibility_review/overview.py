"""Where a set of documents stands, on one page: an HTML table with a row per document.

For someone who works through many files: which are waiting for review, how much of each review is
done, what is open, and what the machine checks of the exports found. Like the report of a single
document (`report.py`) it is a record, not a verdict, and a page without scripts that loads nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from html import escape

from pdf_accessibility_review.report import _STYLE, _list, _when
from pdf_accessibility_review.review import attestation
from pdf_accessibility_review.wording import count

STATEMENT = (
    "This is a record of the work so far. It is not a statement that any document conforms to "
    "PDF/UA, WCAG or any law."
)

STAGES = {
    "queued": "Waiting to be processed",
    "recognising": "Being processed",
    "detecting": "Being processed",
    "proposing": "Being processed",
    "fonts": "Being processed",
    "ready": "Ready to review",
    "failed": "Failed",
}

# Flags for something another count already names.
_COUNTED = {"table-no-headers", "figure-no-alt", "table-empty-header"}


@dataclass
class Row:
    name: str
    status: str
    pages: int | None = None
    error: str | None = None
    export_status: str = "none"
    export_result: dict = field(default_factory=dict)
    changed: float | None = None  # Unix time
    reviewed: dict | None = None


def progress(reviewed: dict) -> dict[str, int]:
    """How much of a review is done."""
    elements = reviewed.get("elements") or []
    return {
        "elements": len(elements),
        "checked": sum(1 for e in elements if e.get("confirmed") is True),
    }


def _open(row: Row) -> list[str]:
    r = row.reviewed or {}
    lines = []
    if "tags_choice" in r and r["tags_choice"] is None:
        lines.append("what to do with the existing tags")
    if r.get("tags_choice") != "keep":
        counts = attestation(r)
        flagged = sum(
            1
            for e in r.get("elements") or []
            if e.get("confirmed") is not True
            and any(
                f.get("level") == "decide" and f.get("code") not in _COUNTED
                for f in e.get("review") or []
            )
        )
        for n, one, many in (
            (counts["figures_without_alt"], "picture without alternative text", "pictures without alternative text"),
            (counts["tables_without_headers"], "table without header cells", "tables without header cells"),
            (counts["empty_header_cells"], "empty header cell", "empty header cells"),
            (flagged, "other decision", "other decisions"),
            (
                counts["recognised_unchecked"],
                "line of recognised text nobody checked",
                "lines of recognised text nobody checked",
            ),
        ):  # fmt: skip
            if n:
                lines.append(count(n, one, many))
    if r.get("lang_from") in ("default", "text"):
        lines.append("the language is not confirmed")
    return lines


def _cells(row: Row) -> tuple[str, str, str, str]:
    """Status, what the reviewer checked, what is open, machine checks."""
    status = STAGES.get(row.status, row.status)
    if row.status == "failed" and row.error:
        status += f'<span class="about">{escape(row.error)}</span>'
    if row.status != "ready" or row.reviewed is None:
        return status, "–", "–", "–"
    machine = "Not exported"
    if row.export_status == "exporting":
        status, machine = "Being exported", "–"
    elif row.export_status == "export_failed":
        status = "Export failed"
        if why := row.export_result.get("error"):
            status += f'<span class="about">{escape(why)}</span>'
        machine = "–"
    elif row.export_status == "exported":
        status = "Exported"
        failed = row.export_result.get("ua1_failed") or {}
        problems = row.export_result.get("fidelity_problems") or []
        found = []
        if failed:
            found.append(
                f"{count(len(failed), 'rule')} failed: {escape(', '.join(sorted(failed)))}"
            )
        if problems:
            found.append("the pages differ from the original")
        passed = row.export_result.get("machine_checks_passed")
        machine = "Passed" if passed else "Problems found"
        if found:
            machine += f'<span class="about">{"; ".join(found)}</span>'
    if row.reviewed.get("tags_choice") == "keep":
        checked = "Existing tags kept"
    else:
        done = progress(row.reviewed)
        checked = f"{done['checked']} of {done['elements']}"
    left = _list([escape(x) for x in _open(row)]) or "Nothing recorded"
    return status, checked, left, machine


def build_overview(rows: list[Row], made: float, tool: str) -> str:
    exported = [
        r for r in rows if r.status == "ready" and r.export_status == "exported"
    ]
    passed = sum(bool(r.export_result.get("machine_checks_passed")) for r in exported)
    failed = sum(r.status == "failed" for r in rows)
    ready = sum(r.status == "ready" for r in rows) - len(exported)
    waiting = len(rows) - len(exported) - failed - ready
    summary = [f"<strong>{count(len(rows), 'document')}</strong>."]
    if exported:
        summary.append(
            f"{len(exported)} exported, machine checks passed for {passed} of them."
        )
    if ready:
        summary.append(f"{ready} waiting for review or export.")
    if waiting:
        summary.append(f"{waiting} still being processed.")
    if failed:
        summary.append(f"{failed} could not be processed.")
    body = []
    for r in rows:
        status, checked, left, machine = _cells(r)
        changed = _when(r.changed) if r.changed else "–"
        body.append(
            f'<tr><th scope="row">{escape(r.name)}</th><td>{r.pages or "–"}</td>'
            f"<td>{status}</td><td>{checked}</td><td>{left}</td><td>{machine}</td>"
            f"<td>{changed}</td></tr>"
        )
    heads = (
        "Document", "Pages", "Status", "Tags checked by the reviewer", "Still open",
        "Machine checks (PDF/UA-1)", "Last change",
    )  # fmt: skip
    head = "".join(f'<th scope="col">{h}</th>' for h in heads)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Accessibility overview: {count(len(rows), "document")}</title>
<style>{_STYLE}
body{{max-width:76rem}}td ul{{margin:0;padding-left:1.1rem}}th,td{{overflow-wrap:anywhere}}
thead th,td:nth-child(2){{overflow-wrap:normal}}
.wide{{overflow-x:auto}}.wide table{{min-width:56rem}}
@page{{size:landscape}}@media print{{.wide table{{min-width:0}}}}
</style>
</head>
<body>
<main>
<h1>Accessibility overview</h1>
<p class="doc">{_when(made)}, made with {escape(tool)}</p>
{_list(summary)}
<p class="note">{STATEMENT}</p>
<div class="wide" role="region" aria-label="Documents" tabindex="0">
<table><caption>Machine checks cover only what software can test. Whether the reading order, the
texts of pictures and the headings make sense is for the reviewer to say.</caption>
<thead><tr>{head}</tr></thead>
<tbody>{"".join(body)}</tbody></table>
</div>
</main>
</body>
</html>
"""
