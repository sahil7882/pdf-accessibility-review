"""Docling blocks -> the reviewed-document contract (D3): the proposal a reviewer starts from.

Elements in reading order, each with type, page, bbox (PDF points, origin bottom-left) and
type-specific fields; tables repaired and annotated (`tables.py`), multi-page parts proposed as
continuations, furniture listed in `artifacts` (`furniture.py`). Anything not in `elements` becomes
an Artifact, so nothing may be dropped silently: unknown block types are reported in `dropped`.
Schema: docs/architecture.md.
"""

from __future__ import annotations

from pdfua_remediator.furniture import propose_artifacts
from pdfua_remediator.tables import improve_table, propose_continuations

TYPE_MAP = {
    "title": "H",
    "section_header": "H",
    "text": "P",
    "paragraph": "P",
    "caption": "P",
    "footnote": "P",
    # The writer has no Formula, Code, TOC or form-field elements yet (math and forms are out of
    # the MVP). Tag their text as P so it stays readable instead of silently becoming an Artifact.
    "formula": "P",
    "code": "P",
    "document_index": "P",
    "reference": "P",
    "handwritten_text": "P",
    "checkbox_selected": "P",
    "checkbox_unselected": "P",
    "table": "Table",
    "picture": "Figure",
    "chart": "Figure",
}


def union(a, b):
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def proposals_to_elements(
    blocks: list[dict], dropped: list[dict] | None = None
) -> list[dict]:
    """Docling blocks -> contract elements. List items of one Docling list become one L."""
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
    for e in elements:
        e.pop("_list_id", None)
    propose_continuations(elements)
    return elements


def propose(blocks: list[dict], source: str, lang: str = "en-US") -> dict:
    """The full reviewed document for unreviewed proposals (no edits yet)."""
    dropped: list[dict] = []
    elements = proposals_to_elements(blocks, dropped)
    return {
        "source": source,
        "title": next((e["text"] for e in elements if e["type"] == "H"), "Untitled"),
        "lang": lang,
        "edits": [],
        "elements": elements,
        "artifacts": propose_artifacts(blocks),
        "dropped": [
            {"type": b["type"], "page": b["page"], "text": b.get("text", "")}
            for b in dropped
        ],
    }
