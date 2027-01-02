"""The accessibility report of an export: one HTML file for whoever receives the PDF.

It says what was done to the document, what the machine checks found, what the reviewer checked and
what is still open. Software can't judge contrast, the use of color or how the file sounds in a
screen reader, so the reviewer records those checks (`CHECKS`), each with a result and a note.

The report is a record, never a verdict: it does not say that the document conforms. The page has no
scripts and loads nothing, so it can be mailed, archived, and printed to PDF.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from html import escape

from pdf_accessibility_review.recognise import used
from pdf_accessibility_review.review import whole
from pdf_accessibility_review.wording import count

MAX_NOTE = 2000
MAX_REVIEWER = 200

# (key, title, what to look for). Order: as a reviewer meets them.
CHECKS: tuple[tuple[str, str, str], ...] = (
    (
        "reading_order",
        "Reading order",
        "The text is read in an order that makes sense.",
    ),
    (
        "headings",
        "Headings",
        "Headings name the sections, and their levels show the outline.",
    ),
    (
        "alt_text",
        "Alternative text",
        "Each picture's text says what the picture tells the reader.",
    ),
    ("tables", "Tables", "Header cells are the right ones for their rows and columns."),
    ("links", "Links", "Each link says where it leads."),
    (
        "contrast",
        "Contrast",
        "Text stands out from its background: 4.5 to 1, or 3 to 1 for large text.",
    ),
    ("color", "Use of color", "Nothing is told by color alone."),
    (
        "screen_reader",
        "Screen reader",
        "The exported PDF was listened to with a screen reader.",
    ),
)
CHECK_KEYS = {key for key, _, _ in CHECKS}
RESULTS = {
    "ok": "No problems found",
    "problem": "Problems found",
    "na": "Does not apply",
}

STATEMENT = (
    "This report is a record of what was done and checked. It is not a statement that the document "
    "conforms to PDF/UA, WCAG or any law."
)


def check_problem(body: object) -> str | None:
    """Why a recorded check ({"result", "note"}) is not valid, or None."""
    if not isinstance(body, dict):
        return "a check must be an object with a result"
    if body.get("result") not in (None, *RESULTS):
        return f"result must be one of {', '.join(RESULTS)}, or null"
    note = body.get("note", "")
    if not isinstance(note, str) or len(note) > MAX_NOTE:
        return f"note must be text of at most {MAX_NOTE} characters"
    return None


def checks_view(stored: dict | None, version: str | None) -> dict:
    """Every check with what was recorded for it. `version` names the review as it is now: a check
    made on an earlier one is `outdated`."""
    stored = stored or {}
    done = stored.get("checks") or {}
    checks = []
    for key, title, about in CHECKS:
        c = done.get(key) or {}
        checks.append(
            {
                "key": key,
                "title": title,
                "about": about,
                "result": c.get("result"),
                "note": c.get("note", ""),
                "at": c.get("at"),
                "outdated": bool(c) and c.get("version") != version,
            }
        )
    return {"reviewer": stored.get("reviewer", ""), "checks": checks}


@dataclass
class ReportData:
    name: str  # the uploaded file's name
    pages: int
    exported_at: float  # Unix time
    sha256: str  # of the exported PDF
    tool: str
    reviewed: dict
    result: dict  # the export result, as the API gives it
    checks: dict  # `checks_view`
    font_rules: tuple[str, ...] = ()  # failures caused by the original's fonts


def _plural(line: str) -> str:
    """ "2 bookmark(s)" -> "2 bookmarks", for exports kept from before the wording was fixed."""
    line = re.sub(r"\b1 ([^\d;,.]*?)\(s\)", r"1 \1", line)
    return line.replace("(s)", "s")


def _when(seconds: float) -> str:
    return datetime.fromtimestamp(seconds).astimezone().strftime("%Y-%m-%d %H:%M")


def _list(lines: list[str], kind: str = "") -> str:
    if not lines:
        return ""
    items = "".join(f"<li>{line}</li>" for line in lines)
    return f"<ul{f' class={kind!r}' if kind else ''}>{items}</ul>"


def _structure(elements: list[dict]) -> list[str]:
    kinds = Counter(e.get("role") or e.get("type") for e in whole(elements))
    lines = []
    if kinds["H"]:
        levels = Counter(int(e.get("level") or 1) for e in elements if e["type"] == "H")
        each = ", ".join(f"{n} at level {level}" for level, n in sorted(levels.items()))
        lines.append(f"{count(kinds['H'], 'heading')} ({each})")
    if kinds["P"]:
        lines.append(count(kinds["P"], "paragraph"))
    for role, one in (
        ("BlockQuote", "quoted paragraph"),
        ("Code", "block of code"),
        ("Caption", "caption"),
        ("Note", "note"),
    ):
        if kinds[role]:
            many = "blocks of code" if role == "Code" else None
            lines.append(count(kinds[role], one, many))
    if kinds["L"]:
        items = sum(
            len(e.get("items") or [])
            for e in elements
            if e["type"] == "L" and not e.get("role")
        )
        lines.append(f"{count(kinds['L'], 'list')} with {count(items, 'item')}")
    if kinds["TOC"]:
        items = sum(len(e["items"]) for e in elements if e.get("role") == "TOC")
        many = "tables of contents"
        lines.append(
            f"{count(kinds['TOC'], 'table of contents', many)} with "
            f"{count(items, 'entry', 'entries')}"
        )
    if kinds["Table"]:
        lines.append(count(kinds["Table"], "table"))
    for kind, one in (("Figure", "picture"), ("Formula", "formula")):
        if kinds[kind]:
            described = sum(
                bool((e.get("alt") or "").strip())
                for e in elements
                if (e.get("role") or e["type"]) == kind
            )
            lines.append(
                f"{count(kinds[kind], one)}, {described} with alternative text"
            )
    return lines


def _done(d: ReportData, keep: bool) -> list[str]:
    r, lines = d.result, []
    if keep:
        lines.append("The tags the PDF already had were kept as they were.")
    else:
        choice = d.reviewed.get("tags_choice")
        lines_read = used(d.reviewed.get("recognised"))
        if lines_read:
            pages = len({x["page"] for x in lines_read})
            lines.append(
                f"{count(pages, 'page')} had no text, only a picture of it. Software read "
                f"{count(len(lines_read), 'line')} of text, which was added invisibly so that "
                "screen readers can read it."
            )
        if choice == "repair":
            lines.append(
                "The PDF was already tagged. Its tags were the starting point, and were corrected."
            )
        elif "tags_choice" in d.reviewed:  # only there for a tagged original
            lines.append("The PDF was already tagged. Its tags were replaced.")
        else:
            lines.append("The PDF had no tags. Tags were added.")
        lines += [
            f"Tagged: {escape(x)}."
            for x in _structure(d.reviewed.get("elements") or [])
        ]
        edits = len(d.reviewed.get("edits") or [])
        if edits:
            lines.append(f"The reviewer made {count(edits, 'change')}.")
    lines += [f"Links: {escape(_plural(x))}." for x in r.get("links") or []]
    lines += [f"Form: {escape(_plural(x))}." for x in r.get("fields") or []]
    lines += [f"Bookmarks: {escape(_plural(x))}." for x in r.get("bookmarks") or []]
    for key, one, many in (
        (
            "merged",
            "table or list that runs over several pages was joined",
            "tables or lists that run over several pages were joined",
        ),
        (
            "headers_linked",
            "complex table had its cells linked to their header cells",
            "complex tables had their cells linked to their header cells",
        ),
    ):
        if n := len(r.get(key) or []):
            lines.append(f"{count(n, one, many)}.")
    if n := (r.get("review") or {}).get("figures_decorative"):
        lines.append(
            f"{count(n, 'picture')} marked as decorative, so screen readers skip "
            f"{'it' if n == 1 else 'them'}."
        )
    if n := r.get("characters_mapped"):
        lines.append(f"{count(n, 'character')} without a readable meaning given one.")
    lines += [f"Language: {escape(_plural(x))}." for x in r.get("languages") or []]
    lines.append(
        f"Title set to “{escape(d.reviewed.get('title') or '')}”, language to "
        f"{escape(d.reviewed.get('lang') or '')}."
    )
    return lines


def _open(d: ReportData, keep: bool) -> list[str]:
    """What the reader of the report should know is not done."""
    review, lines = d.result.get("review") or {}, []
    if not keep:
        left = review.get("elements", 0) - review.get("checked", 0)
        if left:
            lines.append(
                f"{count(left, 'element was', 'elements were')} not marked as checked by the "
                "reviewer."
            )
    for key, one, many in (
        (
            "figures_without_alt",
            "picture has no alternative text",
            "pictures have no alternative text",
        ),
        (
            "tables_without_headers",
            "table has no header cells",
            "tables have no header cells",
        ),
        (
            "empty_header_cells",
            "header cell is empty and read as blank",
            "header cells are empty and read as blank",
        ),
        (
            "formulas_model_unchecked",
            "formula has a text written by a model that nobody checked",
            "formulas have a text written by a model that nobody checked",
        ),
        (
            "recognised_unchecked",
            "line of a scanned page was read by software and nobody compared it",
            "lines of scanned pages were read by software and nobody compared them",
        ),
        (
            "formulas_left_out",
            "unreadable formula is skipped by screen readers",
            "unreadable formulas are skipped by screen readers",
        ),
    ):
        if n := review.get(key):
            lines.append(f"{count(n, one, many)}.")
    if d.reviewed.get("lang_from") == "default":
        lines.append("The language is a default that nobody confirmed.")
    if d.reviewed.get("lang_from") == "text":
        lines.append("The language was read from the text and nobody confirmed it.")
    if n := d.result.get("fields_unchecked"):
        lines.append(
            f"{count(n, 'form field has', 'form fields have')} a suggested name that nobody "
            "checked."
        )
    lines += [
        f"Form: {escape(x.removeprefix('WARNING '))}."
        for x in (d.result.get("fields_skipped") or [])[:50]
    ]
    lines += [
        f"Language not written: {escape(x)}."
        for x in (d.result.get("languages_skipped") or [])[:50]
    ]
    for warning in (d.result.get("writer_warnings") or [])[:50]:
        lines.append(f"The tag writer reported: {escape(warning)}")
    checks = d.checks["checks"]
    if missing := [c["title"] for c in checks if not c["result"]]:
        lines.append(f"Not checked by a person: {escape(', '.join(missing))}.")
    if found := [c["title"] for c in checks if c["result"] == "problem"]:
        lines.append(f"Problems found by a person: {escape(', '.join(found))}.")
    if old := [c["title"] for c in checks if c["result"] and c["outdated"]]:
        lines.append(f"Checked before the last changes: {escape(', '.join(old))}.")
    return lines


def _machine(d: ReportData) -> str:
    failed = d.result.get("ua1_failed") or {}
    problems = d.result.get("fidelity_problems") or []
    if failed:
        rows = []
        for rule, text in failed.items():
            why = (
                " This comes from the fonts in the original file. Tags can't fix it; exporting "
                "the source document again with its fonts embedded can."
                if rule in d.font_rules
                else ""
            )
            rows.append(f"<strong>{escape(rule)}</strong>: {escape(text)}.{why}")
        out = f"<p>veraPDF found {count(len(failed), 'failed rule')} of PDF/UA-1:</p>"
        out += _list(rows)
    else:
        out = "<p>veraPDF found no failed rule of PDF/UA-1.</p>"
    if problems:
        out += "<p>The page content differs from the original:</p>"
        out += _list([escape(p) for p in problems])
    else:
        out += (
            "<p>Every page looks the same as in the original, and its text "
            + (
                "has the same characters"
                if d.result.get("fidelity_notes")  # spacing or order differs
                else "is the same"
            )
            + (
                ", apart from the characters the reviewer gave a meaning"
                if d.result.get("characters_mapped")
                else ""
            )
            + ".</p>"
        )
    return out + (
        "<p>Machine checks cover only what software can test. They can't tell whether the reading "
        "order, the alternative text or the headings make sense.</p>"
    )


_STYLE = """
body{font:1rem/1.55 system-ui,-apple-system,"Segoe UI",sans-serif;color:#16161a;background:#fff;
max-width:46rem;margin:2.5rem auto;padding:0 1.25rem}
h1{font-size:1.9rem;line-height:1.2;margin:0 0 .3rem}
h2{font-size:1.25rem;margin:2.2rem 0 .5rem;border-bottom:1px solid #c9c4ba;padding-bottom:.25rem}
.doc{font-size:1.1rem;margin:0 0 1.2rem;color:#3d3832}
dl{display:grid;grid-template-columns:max-content 1fr;gap:.25rem 1.25rem;margin:0}
dt{font-weight:600}dd{margin:0;overflow-wrap:anywhere}
li{margin:.25rem 0;overflow-wrap:anywhere}
.note{border-left:4px solid #6b5b3e;padding:.4rem 0 .4rem .9rem;margin:1.2rem 0}
table{border-collapse:collapse;width:100%}
caption{text-align:left;margin-bottom:.5rem}
th,td{border:1px solid #8a8378;padding:.45rem .6rem;text-align:left;vertical-align:top}
thead th{background:#f1ece2}
tbody th{font-weight:600}
.about{display:block;font-weight:400;font-size:.9rem;color:#3d3832}
@media print{.checks{break-before:page}body{margin:0;max-width:none;font-size:10.5pt}tr,li{break-inside:avoid}
h2{break-after:avoid}thead{display:table-header-group}}
"""


def _checks_table(checks: list[dict]) -> str:
    rows = []
    for c in checks:
        result = RESULTS.get(c["result"], "Not checked")
        when = _when(c["at"]) if c["result"] and c["at"] else "–"
        if c["result"] and c["outdated"]:
            when += "<br>Before the last changes"
        note = escape(c["note"]).replace("\n", "<br>") if c["result"] else ""
        rows.append(
            f'<tr><th scope="row">{escape(c["title"])}<span class="about">'
            f"{escape(c['about'])}</span></th><td>{result}</td><td>{note or '–'}</td>"
            f"<td>{when}</td></tr>"
        )
    return (
        "<table><caption>What a person has to judge, and what the reviewer recorded.</caption>"
        '<thead><tr><th scope="col">Check</th><th scope="col">Result</th>'
        '<th scope="col">Note</th><th scope="col">When</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table>"
    )


def build_report(d: ReportData) -> str:
    keep = d.reviewed.get("tags_choice") == "keep"
    title = d.reviewed.get("title") or d.name
    review = d.result.get("review") or {}
    checks = d.checks["checks"]
    done = sum(1 for c in checks if c["result"])
    passed = d.result.get("machine_checks_passed")
    summary = [
        "Machine checks (veraPDF, PDF/UA-1): "
        + (
            "<strong>passed</strong>." if passed else "<strong>problems found</strong>."
        ),
        f"Checks by a person: <strong>{done} of {len(checks)}</strong> recorded.",
    ]
    if not keep:
        summary.insert(
            1,
            f"Tags checked by the reviewer: <strong>{review.get('checked', 0)} of "
            f"{review.get('elements', 0)}</strong> elements.",
        )
    facts = [
        ("File", d.name),
        ("Pages", str(d.pages)),
        ("Exported", _when(d.exported_at)),
        ("Reviewer", d.checks["reviewer"] or "Not given"),
        ("Made with", d.tool),
        ("SHA-256 of the exported PDF", d.sha256),
    ]
    details = "".join(f"<dt>{escape(k)}</dt><dd>{escape(v)}</dd>" for k, v in facts)
    left = _open(d, keep)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Accessibility report: {escape(title)}</title>
<style>{_STYLE}</style>
</head>
<body>
<main>
<h1>Accessibility report</h1>
<p class="doc">{escape(title)}</p>
{_list(summary)}
<p class="note">{STATEMENT}</p>
<h2>Document</h2>
<dl>{details}</dl>
<h2>What was done</h2>
{_list(_done(d, keep))}
<h2>Machine checks</h2>
{_machine(d)}
<h2 class="checks">Checks by a person</h2>
{_checks_table(checks)}
<h2>Still open</h2>
{_list(left) or "<p>Nothing was recorded as open.</p>"}
</main>
</body>
</html>
"""
