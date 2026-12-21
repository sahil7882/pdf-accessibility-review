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

from pdfua_remediator import logs
from pdfua_remediator.detect import fill_missing_text, missing_text
from pdfua_remediator.server.store import Store
from pdfua_remediator.server.worker import make_proposals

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
    return {
        "outdated": bool(reasons),
        "reasons": reasons,
        "edits": len(reviewed.get("edits") or []),
    }


def refresh(store: Store, doc_id: str, default_lang: str | None = None) -> dict:
    """Rebuild the proposals and the review. Keeps the review's title and language."""
    blocks = store.read_json(doc_id, "blocks.json")
    if blocks is None:
        raise FileNotFoundError("no stored layout result")
    old = store.read_json(doc_id, "reviewed.json") or {}
    filled = fill_missing_text(store.original(doc_id), blocks["blocks"])
    store.write_json(doc_id, "blocks.json", blocks)
    reviewed, _ = make_proposals(store, doc_id, blocks, default_lang, keep=old)
    log.info(
        "%s: proposals refreshed, %d blocks given page text, %d elements (replaced %d edits)",
        doc_id,
        filled,
        len(reviewed["elements"]),
        len(old.get("edits") or []),
    )
    return {**check(store, doc_id), "filled": filled}
