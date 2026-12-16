"""Reviewer actions on a reviewed document (the contract, D3) that need more than editing one
element's fields. The review UI calls these; spikes/make_reviewed.py uses them to simulate it.
"""

from __future__ import annotations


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


def attestation(reviewed: dict) -> dict[str, int]:
    """What the reviewer attested at export (D5, D12): how many elements they checked, and what
    went out unresolved that a person should know about. Counts only; the UI shows the details.
    """
    elements = reviewed.get("elements") or []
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
            for e in elements
            if e.get("type") == "Table"
            and not any(c.get("header") for c in e.get("cells") or [])
        ),
    }
