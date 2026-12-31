"""Bookmarks (the PDF's outline) from the reviewed headings.

Screen reader and keyboard users move through a long document by its bookmarks, and WCAG 2.4.5
asks for more than one way to find a page. A heading becomes a bookmark nested by its level, in
reading order, pointing at the heading's top-left corner and, when the tagged headings line up
with the reviewed ones, at its structure element too.

An original that already has bookmarks keeps them unless the reviewer chose to replace them
(`bookmarks: "headings"` in the reviewed document). Long documents open with the bookmarks
shown (`PageMode /UseOutlines`), from the same page count at which Acrobat's accessibility check
expects bookmarks. Bookmarks are not drawn on the page: pixels and text don't change.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pikepdf

from pdf_accessibility_review.text_layer import from_displayed
from pdf_accessibility_review.wording import count

BOOKMARK_CHOICES = ("keep", "headings")
SHOW_FROM_PAGES = 21  # Acrobat's accessibility check wants bookmarks from 21 pages
MAX_TITLE = (
    200  # characters: a bookmark is a line in a panel, not the heading's full text
)
_HEADING = re.compile(r"^/H[1-6]?$")


@dataclass
class OutlineResult:
    written: int = 0  # bookmarks built from headings
    kept: int = 0  # the original's bookmarks, kept
    shown: bool = False  # the document opens with the bookmarks panel
    lines: list[str] = field(default_factory=list)


def count_outline(pdf: pikepdf.Pdf) -> int:
    """How many bookmarks a PDF has, at every level."""
    if "/Outlines" not in pdf.Root:
        return 0
    with pdf.open_outline() as outline:
        return sum(1 for _ in _walk(outline.root))


def _walk(items):
    for item in items:
        yield item
        yield from _walk(item.children)


def _title(text: str) -> str:
    title = " ".join(text.split())
    return title if len(title) <= MAX_TITLE else title[: MAX_TITLE - 1].rstrip() + "…"


def _tagged_headings(pdf: pikepdf.Pdf) -> list[pikepdf.Dictionary]:
    """The heading structure elements (H, H1-H6) in tree order, which is reading order."""
    found: list[pikepdf.Dictionary] = []
    tree = pdf.Root.get("/StructTreeRoot")
    if tree is None:
        return found

    def visit(node) -> None:
        if isinstance(node, pikepdf.Array):
            for kid in node:
                visit(kid)
        elif isinstance(node, pikepdf.Dictionary) and "/S" in node:
            if _HEADING.match(str(node.S)):
                found.append(node)
            if "/K" in node:
                visit(node.K)

    if "/K" in tree:
        visit(tree.K)
    return found


def write_outlines(
    pdf: pikepdf.Pdf, elements: list[dict], choice: str | None = None
) -> OutlineResult:
    """Build bookmarks from the H elements of `elements` (reviewed, reading order), unless the
    PDF already has bookmarks and `choice` is not "headings"."""
    result = OutlineResult()
    existing = count_outline(pdf)
    if existing and choice != "headings":
        result.kept = existing
        result.lines.append(f"kept the original's {count(existing, 'bookmark')}")
        return result
    headings = [e for e in elements if e.get("type") == "H"]
    usable = [e for e in headings if " ".join((e.get("text") or "").split())]
    pages = len(pdf.pages)
    usable = [e for e in usable if 1 <= int(e.get("page", 0)) <= pages]
    if len(usable) < len(headings):
        result.lines.append(
            f"{count(len(headings) - len(usable), 'heading')} without text left out of the bookmarks"
        )
    tagged = _tagged_headings(pdf)
    # Link a bookmark to its heading only when the tree and the review agree one to one.
    linked = tagged if len(tagged) == len(usable) else None

    with pdf.open_outline() as outline:
        outline.root.clear()
        stack: list[tuple[int, pikepdf.OutlineItem]] = []
        for n, e in enumerate(usable):
            level = max(1, min(6, int(e.get("level") or 1)))
            x0, _, _, top = e["bbox"]
            a, b, c, d, left, up = from_displayed(pdf.pages[int(e["page"]) - 1])
            item = pikepdf.OutlineItem(
                _title(e["text"]),
                int(e["page"]) - 1,
                pikepdf.PageLocation.XYZ,
                left=a * x0 + c * top + left,
                top=b * x0 + d * top + up,
                structure_element=linked[n] if linked else None,
            )
            while stack and stack[-1][0] >= level:
                stack.pop()
            if stack:
                parent = stack[-1][1]
                parent.children.append(item)
                parent.is_closed = (
                    len(stack) > 1
                )  # top level open, deeper levels folded
            else:
                outline.root.append(item)
            stack.append((level, item))
    result.written = len(usable)
    if usable:
        depth = len({max(1, min(6, int(e.get("level") or 1))) for e in usable})
        replaced = f", replacing the original's {existing}" if existing else ""
        result.lines.append(
            f"{count(len(usable), 'bookmark')} built from the headings "
            f"({count(depth, 'level')}){replaced}"
        )
        if pages >= SHOW_FROM_PAGES and pdf.Root.get("/PageMode") in (
            None,
            pikepdf.Name.UseNone,
        ):
            pdf.Root.PageMode = pikepdf.Name.UseOutlines
            result.shown = True
            result.lines.append("the document opens with its bookmarks shown")
    elif "/Outlines" in pdf.Root:
        del pdf.Root["/Outlines"]  # an empty outline helps nobody
    if not usable and pages >= SHOW_FROM_PAGES:
        result.lines.append(
            f"no bookmarks: no headings, in a document of {pages} pages; long documents "
            "need headings (and bookmarks) to be navigable"
        )
    return result
