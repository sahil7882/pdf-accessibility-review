"""Reviewer actions on a reviewed document (the contract) that need more than editing one
element's fields. The review UI calls these; spikes/make_reviewed.py uses them to simulate it.
"""

from __future__ import annotations

from pdf_accessibility_review.header_texts import empty_header_cells
from pdf_accessibility_review.recognise import used


def promote(reviewed: dict, artifact: dict) -> int:
    """This furniture is content: it becomes a P at its place in reading order (before the first
    element on a later page, or lower on the same page) and leaves `artifacts`. Its repeats on
    other pages stay Artifacts, so it is read once. Returns the new element's index."""
    elements, artifacts = reviewed["elements"], reviewed["artifacts"]
    top = artifact["bbox"][3]
    at = len(elements)
    for i, e in enumerate(elements):
        if e["page"] > artifact["page"] or (
            e["page"] == artifact["page"] and e["bbox"][3] < top
        ):
            at = i
            break
    elements.insert(
        at,
        {
            "type": "P",
            "page": artifact["page"],
            "bbox": list(artifact["bbox"]),
            "text": artifact["text"],
        },
    )
    artifacts.remove(artifact)
    return at


# Review flag on a formula whose LaTeX and alt text the formula model wrote in a bulk pass.
MODEL_READ = "formula-model-read"
# `kind` of an artifact that is an image the reviewer marked as decorative.
DECORATIVE = "decorative"


def whole(elements: list[dict]) -> list[dict]:
    """The elements without the later parts of tables and lists that run over pages or columns:
    each of those is one element in the exported PDF, with the header cells of its first part."""
    seen: set[str] = set()
    out = []
    for e in elements:
        kind = e.get("type")
        if not (e.get("continues") is True and kind in seen):
            out.append(e)
        seen.add(kind)
    return out


def attestation(reviewed: dict) -> dict[str, int]:
    """What the reviewer attested at export: how many elements they checked, and what
    went out unresolved that a person should know about. Counts only; the UI shows the details.
    """
    elements = reviewed.get("elements") or []
    lines = used(reviewed.get("recognised"))
    return {
        "elements": len(elements),
        "checked": sum(1 for e in elements if e.get("confirmed") is True),
        "figures_without_alt": sum(
            1
            for e in elements
            if e.get("type") == "Figure" and not (e.get("alt") or "").strip()
        ),
        "tables_without_headers": sum(
            1
            for e in whole(elements)
            if e.get("type") == "Table"
            and not any(c.get("header") for c in e.get("cells") or [])
        ),
        # The reviewer's bulk choices for unreadable formulas: read by the model and applied
        # without a person checking each (until they check the element), or left out.
        "formulas_model_unchecked": sum(
            1
            for e in elements
            if e.get("confirmed") is not True
            and any(f.get("code") == MODEL_READ for f in e.get("review") or [])
        ),
        "formulas_left_out": int(reviewed.get("formulas_left_out") or 0),
        # Images the reviewer judged to convey nothing (skipped by screen readers).
        "figures_decorative": sum(
            1
            for a in reviewed.get("artifacts") or []
            if isinstance(a, dict) and a.get("kind") == DECORATIVE
        ),
        # Text of scanned pages, read by a model, and how much of it nobody compared.
        "recognised_lines": len(lines),
        "recognised_unchecked": sum(1 for x in lines if x.get("checked") is not True),
        # Characters with no Unicode meaning the reviewer gave a text (written into the fonts'
        # Unicode maps at export): a person's reading, recorded as such.
        "characters_given_text": sum(
            1 for c in reviewed.get("characters") or [] if (c.get("text") or "")
        ),
        # Header cells with nothing in them and no header text: announced as blank.
        "empty_header_cells": sum(
            empty_header_cells(e) for e in elements if e.get("type") == "Table"
        ),
    }
