"""Docling blocks -> the reviewed-document contract: the proposal a reviewer starts from.

Elements in reading order, each with type, page, bbox (PDF points, origin bottom-left) and
type-specific fields; tables repaired and annotated (`tables.py`), multi-page parts proposed as
continuations, furniture listed in `artifacts` (`furniture.py`). Anything not in `elements` becomes
an Artifact, so nothing may be dropped silently: unknown block types are reported in `dropped`.
Schema: docs/architecture.md.
"""

from __future__ import annotations

from pathlib import Path

from pdf_accessibility_review.contents import entries
from pdf_accessibility_review.furniture import propose_artifacts
from pdf_accessibility_review.heading_levels import FLAG, set_levels
from pdf_accessibility_review.languages import (
    main_language,
    primary,
    propose_languages,
    valid_lang,
)
from pdf_accessibility_review.list_blocks import propose_in_item
from pdf_accessibility_review.lists import infer_levels, join_bare_markers
from pdf_accessibility_review.tables import improve_table, propose_continuations

TYPE_MAP = {
    "title": "H",
    "section_header": "H",
    "text": "P",
    "paragraph": "P",
    "caption": "P",
    "footnote": "P",
    # Math needs a description before it can be a Formula, and form fields are not written yet.
    # Tag their text as P so it stays readable instead of becoming an Artifact.
    "formula": "P",
    "code": "P",
    "document_index": "P",  # unless it reads as a table of contents (`contents.entries`)
    "reference": "P",
    "handwritten_text": "P",
    "checkbox_selected": "P",
    "checkbox_unselected": "P",
    "table": "Table",
    "picture": "Figure",
    "chart": "Figure",
}

# Text that is more than a paragraph: Docling's type -> the tag it is exported with
# (`semantic_tags`).
ROLE_MAP = {"caption": "Caption", "footnote": "Note", "code": "Code"}

CODE_FLAG = {
    "code": "code-guessed",
    "level": "confirm",
    "message": "This looks like program code, and is tagged as Code. If it is ordinary text, "
    "change the tag to P.",
}

# How the reviewer handles the formulas whose characters don't read as text, all at once:
# one by one, read all with the formula model (marked as not checked), or leave them out as
# decoration. Absent or null in the contract: not chosen (one by one).
FORMULA_CHOICES = ("manual", "model", "leave_out")

# A formula's text-layer characters read as math only if few are broken (U+FFFD: no Unicode).
UNREADABLE_SHARE = 0.1


def unreadable(text: str) -> bool:
    chars = [c for c in text if not c.isspace()]
    return not chars or chars.count("\ufffd") / len(chars) > UNREADABLE_SHARE


def formula_flag(text: str) -> dict:
    """PDF/UA wants math as a Formula with alt text, which a person has to write or accept. Until
    then it is a paragraph of its characters: say so, and how bad those characters are."""
    preview = text if len(text) <= 60 else text[:57] + "..."
    if unreadable(text):
        return {
            "code": "formula-unreadable",
            "level": "decide",
            "message": (
                f"Math whose characters don't read as text ({preview or 'none'}). A screen "
                "reader would read this out. Change its tag to Formula and describe it, or "
                "remove it if it is decoration."
            ),
        }
    return {
        "code": "formula-as-text",
        "level": "confirm",
        "message": (
            f"Math tagged as text: {preview}. Check it reads correctly; if not, change its tag "
            "to Formula and describe it."
        ),
    }


def union(a, b):
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def _around(items: list[dict]) -> list[float]:
    box = items[0]["bbox"]
    for it in items[1:]:
        box = union(box, it["bbox"])
    return box


def proposals_to_elements(
    blocks: list[dict], dropped: list[dict] | None = None
) -> list[dict]:
    """Docling blocks -> contract elements. List items of one Docling list become one L, each
    item at the level its indent shows."""
    elements = []
    for b in blocks:
        if b["artifact"]:
            continue
        if b["type"] == "list_item":
            last = elements[-1] if elements else None
            item = {"bbox": b["bbox"], "text": b["text"]}
            same_list = (
                last
                and last["type"] == "L"
                and last["page"] == b["page"]
                and last.get("_list_id") == b.get("list_id")
            )
            if same_list:
                last["bbox"] = union(last["bbox"], b["bbox"])
                last["items"].append(item)
            else:
                elements.append(
                    {
                        "type": "L",
                        "page": b["page"],
                        "bbox": b["bbox"],
                        "items": [item],
                        "_list_id": b.get("list_id"),
                    }
                )
            continue
        if b["type"] == "document_index" and (items := entries(b)):
            elements.append(
                {
                    "type": "L",
                    "role": "TOC",
                    "page": b["page"],
                    "bbox": union(b["bbox"], _around(items)),
                    "items": items,
                    "review": [
                        {
                            "code": "contents-guessed",
                            "level": "confirm",
                            "message": f"Read as a table of contents with {len(items)} entries. "
                            "Check that each entry is one item, at the right level.",
                        }
                    ],
                }
            )
            continue
        t = TYPE_MAP.get(b["type"])
        if t is None:
            if dropped is not None:
                dropped.append(b)
            continue
        if t == "Table" and (b.get("rows") or 0) * (b.get("cols") or 0) <= 1:
            # A 1x1 "table" has no rows or columns to relate; it is a box around text.
            t = "P"
        el = {"type": t, "page": b["page"], "bbox": b["bbox"], "text": b["text"]}
        if t == "H":
            el["level"] = b["level"] or 1
        if b.get("style"):
            el["_style"] = b["style"]
        if t == "P" and b["type"] in ROLE_MAP:
            el["role"] = ROLE_MAP[b["type"]]
        if b["type"] == "code":
            el["review"] = [dict(CODE_FLAG)]
        if b["type"] == "formula":
            el["review"] = [formula_flag(b["text"])]
        if t == "Table":
            el["rows"], el["cols"] = b.get("rows"), b.get("cols")
            el["cells"] = [
                {
                    k: c[k]
                    for k in (
                        "row",
                        "col",
                        "row_span",
                        "col_span",
                        "bbox",
                        "header",
                        "text",
                        "bold",
                    )
                    if k in c
                }
                for c in b.get("cells") or []
            ]
            improve_table(el)  # grid repair, cell boxes, header proposal, review flags
        elements.append(el)
    set_levels(elements)
    for e in elements:
        e.pop("_list_id", None)
        e.pop("_style", None)
        if e["type"] == "L" and e.get("role") != "TOC":
            e["items"] = join_bare_markers(e["items"])
            infer_levels(e["items"])  # Docling reads a nested list as one flat group
    propose_continuations(elements)
    propose_in_item(elements)  # after: a list continued on the next page is one list
    for e in elements:
        nested = sum(1 for it in e.get("items") or [] if it.get("level"))
        if e["type"] == "L" and nested and e.get("role") != "TOC":
            e.setdefault("review", []).append(
                {
                    "code": "list-nested",
                    "level": "confirm",
                    "message": f"{nested} of {len(e['items'])} items "
                    f"{'is' if nested == 1 else 'are'} indented further than an item "
                    "before and read as a list inside that item. Check the levels: indent "
                    "or outdent an item to fix one.",
                }
            )
    return elements


DEFAULT_LANG = "en-US"
# Where a document's language came from: declared by the PDF, a default nobody checked yet, read
# from its text (nobody checked that either), or set by a person (the reviewer, or
# `propose --lang`).
LANG_SOURCES = ("pdf", "default", "text", "set")


def pdf_language(pdf: Path) -> str | None:
    """The document language the PDF itself declares (/Lang in its catalog), if any and valid.

    Untagged PDFs often still carry one, set by the program that made them; it beats any default.
    """
    import pikepdf

    try:
        with pikepdf.open(pdf) as doc:
            value = doc.Root.get("/Lang")
            tag = str(value).strip() if value is not None else ""
    except (pikepdf.PdfError, OSError, ValueError):
        return None
    return tag if valid_lang(tag) else None


def choose_language(pdf: Path, default: str | None = None) -> tuple[str, str]:
    """(language, where it came from): the PDF's own, else the given default, else en-US.

    `lang_from` is "pdf" or "default"; the review UI asks the reviewer to check a default.
    """
    declared = pdf_language(pdf)
    if declared:
        return declared, "pdf"
    return default or DEFAULT_LANG, "default"


def _title(elements: list[dict]) -> str:
    headings = [e for e in elements if e["type"] == "H"]
    sure = [h for h in headings if FLAG not in h.get("review", [])]
    return next((h["text"] for h in sure or headings), "Untitled")


def propose(
    blocks: list[dict],
    source: str,
    lang: str = DEFAULT_LANG,
    lang_from: str = "default",
    recognised: list[dict] | None = None,
) -> dict:
    """The full reviewed document for unreviewed proposals (no edits yet).

    Unless a person set the language, one that most of the text is clearly not in gives way to the
    text's own: programs often write the language they were installed in. `recognised`: the lines
    read from scanned pages (`recognise`)."""
    dropped: list[dict] = []
    elements = proposals_to_elements(blocks, dropped)
    main = main_language(elements)
    if lang_from != "set" and main is not None and main != primary(lang):
        lang, lang_from = main, "text"
    propose_languages(elements, lang)
    return {
        "source": source,
        "title": _title(elements),
        "lang": lang,
        "lang_from": lang_from,
        "edits": [],
        "elements": elements,
        "artifacts": propose_artifacts(blocks),
        "dropped": [
            {"type": b["type"], "page": b["page"], "text": b.get("text", "")}
            for b in dropped
        ],
        **({"recognised": recognised} if recognised else {}),
    }
