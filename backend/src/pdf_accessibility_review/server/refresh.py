"""Bring an old document's proposals up to date without detecting the layout again.

Stored documents keep the proposals made when they were processed. When the proposal steps
improve (for example: formulas Docling returns without text now get the page's text and a
formula flag), `check` says whether this document would change and `refresh` rebuilds its
proposals from the stored layout result (blocks.json) and the page's text layer: seconds, not the
minutes detection takes. A refresh replaces the review, so the caller must say so when the
reviewer has already made edits.
"""

from __future__ import annotations

from collections import Counter

from pdf_accessibility_review import logs
from pdf_accessibility_review.detect import fill_missing_text, missing_text
from pdf_accessibility_review.from_tags import RULES, elements_from_tags
from pdf_accessibility_review.heading_levels import HEADINGS, fill_styles, unstyled
from pdf_accessibility_review.server.store import Store
from pdf_accessibility_review.server.worker import make_proposals

log = logs.get("server")

_NAMES = {"formula": "formula", "document_index": "table-of-contents block"}


def check(store: Store, doc_id: str) -> dict:
    """{outdated, reasons, edits}: what a refresh would fix, and how many saved edit lines it
    would replace."""
    blocks = store.read_json(doc_id, "blocks.json") or {"blocks": []}
    reviewed = store.read_json(doc_id, "reviewed.json") or {}
    reasons = []
    empty = Counter(b["type"] for b in missing_text(blocks["blocks"]))
    if empty:
        parts = [
            f"{n} {_NAMES.get(kind, kind.replace('_', ' ') + ' block')}{'' if n == 1 else 's'}"
            for kind, n in empty.most_common()
        ]
        reasons.append(
            f"{', '.join(parts)} without text: a refresh reads the page's text under them "
            "and flags them for review"
        )
    if _figure_text_missing(store, doc_id, reviewed):
        reasons.append(
            "text inside figures of the original's tags was left out: a refresh adds it for review"
        )
    if _levels_from_layout(blocks["blocks"], reviewed):
        reasons.append(
            "heading levels come from the layout model: a refresh sets them by how the headings "
            "are printed, and marks list items that were taken for headings"
        )
    return {
        "outdated": bool(reasons),
        "reasons": reasons,
        "edits": len(reviewed.get("edits") or []),
    }


def _levels_from_layout(blocks: list[dict], reviewed: dict) -> bool:
    """Whether the review has several headings whose print style was never read. One made from the
    original's tags has their levels, and a file that is kept as it is has no use for any."""
    if reviewed.get("elements_from") == "tags" or reviewed.get("tags_choice") == "keep":
        return False
    return sum(b["type"] in HEADINGS for b in unstyled(blocks)) > 1


def _figure_text_missing(store: Store, doc_id: str, reviewed: dict) -> bool:
    """Whether the review made from the original's tags lost text inside figures (rules before 2).

    Only where that review is used or can still be chosen. The tags are read once: a proposal that
    lost nothing is marked as made by the current rules."""
    if reviewed.get("elements_from") != "tags" and (
        "tags_choice" not in reviewed or reviewed["tags_choice"] is not None
    ):
        return False
    proposal = store.read_json(doc_id, "proposal_tags.json")
    if not proposal or proposal.get("rules", 1) >= RULES:
        return False
    if any(e["type"] == "Figure" for e in proposal["elements"]):
        try:
            if elements_from_tags(store.original(doc_id)).figure_text:
                return True
        except Exception:  # an odd structure tree: there is nothing to offer
            log.exception("%s: could not read the existing tags", doc_id)
            return False
    store.write_json(doc_id, "proposal_tags.json", {**proposal, "rules": RULES})
    return False


def refresh(store: Store, doc_id: str, default_lang: str | None = None) -> dict:
    """Rebuild the proposals and the review. Keeps the review's title and language."""
    blocks = store.read_json(doc_id, "blocks.json")
    if blocks is None:
        raise FileNotFoundError("no stored layout result")
    old = store.read_json(doc_id, "reviewed.json") or {}
    filled = fill_missing_text(store.pages(doc_id), blocks["blocks"])
    fill_styles(store.pages(doc_id), blocks["blocks"])
    store.write_json(doc_id, "blocks.json", blocks)
    reviewed, _ = make_proposals(store, doc_id, blocks, default_lang, keep=old)
    # As when a review is saved: an earlier export was made from another review.
    store.update(doc_id, export_status="none", export_result=None)
    log.info(
        "%s: proposals refreshed, %d blocks given page text, %d elements (replaced %d edits)",
        doc_id,
        filled,
        len(reviewed["elements"]),
        len(old.get("edits") or []),
    )
    return {**check(store, doc_id), "filled": filled}
