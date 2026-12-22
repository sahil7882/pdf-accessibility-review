"""Page furniture (running headers, footers, page numbers): proposed as Artifacts, shown to the reviewer.

Docling marks headers and footers as furniture. Leaving them out of the structure tree is right
for page numbers and running titles (pagination artifacts), but some furniture carries
information found nowhere else, e.g. an ADA accommodation notice in a board-minutes footer (seen
on the corpus). A screen reader skips Artifacts, so that notice would be lost.

So the proposal lists furniture in the contract's top-level `artifacts` (instead of silently
dropping it), grouped by repeated text, and flags groups that look like real content. The
reviewer decides; promoting one is moving it into `elements` (normally its first occurrence,
so the notice is read once, not on every page). The writer needs nothing: whatever is not in
`elements` is an Artifact.
"""

from __future__ import annotations

import re

MIN_WORDS = 8  # fewer words: a running title, date or page number, not a notice

_DIGITS = re.compile(r"\d+")
_SPACE = re.compile(r"\s+")


def group_key(text: str) -> str:
    """Text with numbers and spacing normalised: 'Page 3 of 9' and 'Page 4 of 9' are one group."""
    return _SPACE.sub(" ", _DIGITS.sub("#", text)).strip().lower()


def is_substantive(text: str) -> bool:
    words = [w for w in _SPACE.split(text) if any(ch.isalpha() for ch in w)]
    return len(words) >= MIN_WORDS


def propose_artifacts(blocks: list[dict]) -> list[dict]:
    """Contract `artifacts` from Docling's furniture blocks, with review flags on likely content."""
    furniture = [b for b in blocks if b.get("artifact")]
    groups: dict[str, list[dict]] = {}
    for b in furniture:
        groups.setdefault(group_key(b.get("text") or ""), []).append(b)
    # Docling sometimes splits one footer into lines on some pages: a fragment whose text is part
    # of a longer group's text belongs to that group (one notice, flagged once).
    for key in sorted(groups, key=len):
        whole = next(
            (
                k
                for k in sorted(groups, key=len, reverse=True)
                if k != key and len(key.split()) >= 3 and key in k
            ),
            None,
        )
        if whole is not None:
            groups[whole] += groups.pop(key)
    for members in groups.values():
        members.sort(key=lambda b: (b["page"], -b["bbox"][3]))
    out = []
    for key, members in groups.items():
        pages = sorted({b["page"] for b in members})
        flagged = False
        for b in members:
            a = {
                "kind": b[
                    "type"
                ],  # page_header, page_footer, or another furniture label
                "page": b["page"],
                "bbox": b["bbox"],
                "text": b.get("text") or "",
                "group": key,
                "pages": pages,  # every page this text repeats on
            }
            if not flagged and is_substantive(a["text"]):
                flagged = True
                where = (
                    f"on {len(pages)} pages"
                    if len(pages) > 1
                    else f"on page {pages[0]}"
                )
                a["review"] = [
                    {
                        "code": "furniture-has-content",
                        "level": "decide",
                        "message": (
                            f"This {b['type'].replace('_', ' ')} {where} is marked as page "
                            "decoration, so screen readers will skip it, but it reads like "
                            "real content. If the information is not elsewhere in the "
                            "document, make this first occurrence content."
                        ),
                    }
                ]
            out.append(a)
    out.sort(key=lambda a: (a["page"], -a["bbox"][3]))
    return out
