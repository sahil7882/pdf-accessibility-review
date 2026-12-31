"""Review elements from an already-tagged PDF's own structure tree ("repair the existing tags").

The structure tree says what each piece of content is (heading, paragraph, list, table, figure)
and in which order; the page content says where it is. Each structure element's marked content
(MCIDs, per page) is located with pdfium and turned into a contract element whose box covers it,
in displayed page space. The result is reviewed like a detected proposal and exported the same
way: the writer tags the untouched original again from these boxes.

What cannot be carried over is reported, never dropped silently: tags without content on the
pages, headings without a level, lists nested deeper than the contract's levels (read as one
item). Lists nested in list items keep their depth as item levels.
Text inside a figure tag is not read when the figure has alt text, so text the original tagged
there becomes elements of its own after the figure.
Text that the original's tags leave out entirely is filled in from the layout model's proposal
by `fill_untagged`, each marked for the reviewer to decide.
"""

from __future__ import annotations

import ctypes
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

from pdf_accessibility_review.existing_tags import (
    MAX_ELEMENTS,
    _mark_name,
    _obj_text,
    _standard,
    _text,
)
from pdf_accessibility_review.languages import primary, same_language, valid_lang
from pdf_accessibility_review.lists import MAX_LEVEL, level_of, normalized
from pdf_accessibility_review.pdfium_guard import one_at_a_time
from pdf_accessibility_review.semantic_tags import TEXT_ROLES

BBox = list[float]

# Types that only group other elements; their children are walked.
GROUPING = {
    "Document", "DocumentFragment", "Part", "Art", "Sect", "Div", "NonStruct", "Private",
    "TOC", "TOCI", "Aside", "Index", "THead", "TBody", "TFoot",
}  # fmt: skip
LISTS = {"L": "LI", "TOC": "TOCI"}  # and what their items are
HEADING_LEVELS = {"H": None, **{f"H{n}": n for n in range(1, 7)}}
FIGURES = {"Figure", "Formula"}
# Children that become their own elements, wherever they appear.
OWN_ELEMENTS = {"Figure", "Formula", "Table", "L", *HEADING_LEVELS}
# Inside a figure, tags that only mark words up; anything else there is text in its own right.
INLINE = {"Span", "Em", "Strong", "Sub", "Lbl", "Link", "Reference", "Annot", *GROUPING}
# Untagged words in a figure that has alt text are labels up to this many characters.
MAX_LABELS = 500
# Raised when the elements read from the same tags change, so that stored proposals made by older
# rules can be told apart (`server/refresh.py`).
RULES = 2


@dataclass
class Node:
    kind: str  # standard type (RoleMap resolved)
    obj: pikepdf.Dictionary
    lang: str | None = None  # its own /Lang
    children: list[Node] = field(default_factory=list)
    content: list[tuple[int, int]] = field(
        default_factory=list
    )  # (page index, MCID), own only


@dataclass
class Located:
    """Where an MCID's content is on its page: box in displayed space, and its text."""

    bbox: BBox
    text: str
    art: BBox | None = None  # its images and drawings only
    words: BBox | None = None  # its text only
    lang: str | None = (
        None  # the language its marked content states (Word writes it there)
    )


@dataclass
class TagsProposal:
    elements: list[dict]
    untagged: dict[
        int, list[BBox]
    ]  # 1-based page -> boxes of text in no tag (not decoration)
    notes: list[str]
    figure_text: int = 0  # characters found inside figure tags


def elements_from_tags(pdf_path: Path) -> TagsProposal:
    with pikepdf.open(pdf_path) as pdf:
        tree = pdf.Root.get("/StructTreeRoot")
        if not isinstance(tree, pikepdf.Dictionary):
            return TagsProposal([], {}, ["The PDF has no structure tree."])
        pages = {p.obj.objgen: i for i, p in enumerate(pdf.pages)}
        roots = _build(tree, pages)
        doc_lang = _lang(pdf.Root.get("/Lang"))
    # The tree's own references, not the ParentTree (often missing or wrong in such files).
    referenced: dict[int, set[int]] = defaultdict(set)
    for root in roots:
        for page, mcid in _mcids(root):
            referenced[page].add(mcid)
    located, untagged = _locate(pdf_path, referenced)
    builder = _Builder(located, doc_lang)
    for node in roots:
        builder.walk(node)
    for e in builder.elements:
        if e["lang"] is None:
            del e["lang"]
    notes = builder.notes()
    if not builder.elements:
        notes.insert(0, "None of the tags point at content on the pages.")
    return TagsProposal(builder.elements, untagged, notes, builder.figure_text)


# --- the structure tree ----------------------------------------------------------------------


def _build(tree: pikepdf.Dictionary, pages: dict) -> list[Node]:
    role_map = tree.get("/RoleMap")
    roles = (
        {
            str(k)[1:]: str(v)[1:]
            for k, v in role_map.items()
            if isinstance(v, pikepdf.Name)
        }
        if isinstance(role_map, pikepdf.Dictionary)
        else {}
    )
    seen: set[tuple[int, int]] = set()
    count = 0

    def page_of(d, inherited):
        pg = d.get("/Pg")
        if isinstance(pg, pikepdf.Dictionary) and pg.objgen in pages:
            return pages[pg.objgen]
        return inherited

    def node(d: pikepdf.Dictionary, page) -> Node | None:
        nonlocal count
        if d.is_indirect:
            if d.objgen in seen:
                return None
            seen.add(d.objgen)
        count += 1
        if count > MAX_ELEMENTS:
            return None
        n = Node(_standard(str(d.S)[1:], roles), d, _lang(d.get("/Lang")))
        page = page_of(d, page)
        kids = d.get("/K")
        for k in list(kids) if isinstance(kids, pikepdf.Array) else [kids]:
            if k is None:
                continue
            if isinstance(k, int):
                if page is not None:
                    n.content.append((page, int(k)))
            elif isinstance(k, pikepdf.Dictionary):
                if "/S" in k:
                    child = node(k, page)
                    if child:
                        n.children.append(child)
                        n.content.append((-1, len(n.children) - 1))  # keeps order
                elif k.get("/Type") == pikepdf.Name.MCR and "/MCID" in k:
                    p = page_of(k, page)
                    if p is not None:
                        n.content.append((p, int(k.MCID)))
                # OBJR (annotations) carry no page content of their own
        return n

    roots = []
    top = tree.get("/K")
    for k in list(top) if isinstance(top, pikepdf.Array) else [top]:
        if isinstance(k, pikepdf.Dictionary) and "/S" in k:
            n = node(k, None)
            if n:
                roots.append(n)
    return roots


def _mcids(n: Node, skip: set[str] = frozenset()) -> list[tuple[int, int]]:
    """Content in reading order, descending into children except those of a `skip` type."""
    out = []
    for page, ref in n.content:
        if page >= 0:
            out.append((page, ref))
        else:
            child = n.children[ref]
            if child.kind not in skip:
                out.extend(_mcids(child, skip))
    return out


def _segments(n: Node):
    """An item's content in reading order, with the lists nested anywhere in it as one
    ("list", node) segment each and everything else as ("content", (page, mcid))."""
    for page, ref in n.content:
        if page >= 0:
            yield "content", (page, ref)
            continue
        child = n.children[ref]
        if child.kind in LISTS:
            yield "list", child
        else:
            yield from _segments(child)


def _is_contents(n: Node) -> bool:
    """A TOC made of entries only, with nothing in them that needs an element of its own. Any other
    is read as what it holds."""
    return (
        bool(n.children)
        and all(c.kind == "TOCI" for c in n.children)
        and not _descendants(n, {"Table", "Figure", "Formula", "L", *HEADING_LEVELS})
    )


def _descendants(n: Node, kinds: set[str]) -> list[Node]:
    """The nearest descendants of the given kinds, in order."""
    out = []
    for c in n.children:
        if c.kind in kinds:
            out.append(c)
        else:
            out.extend(_descendants(c, kinds))
    return out


class _Builder:
    def __init__(
        self, located: dict[tuple[int, int], Located], doc_lang: str | None = None
    ):
        self.located = located
        self.doc_lang = doc_lang
        self.lang: str | None = None  # stated by the tags around the current one
        self.phrases = 0  # passages in another language than the rest of their element
        self.elements: list[dict] = []
        self.empty = 0  # tags with no content found on the pages
        self.blank = 0  # paragraph or heading tags whose content has no text
        self.split = 0  # paragraphs and headings that continue on the next page
        self.no_level = 0
        self.too_deep = 0
        self.figures_with_text = 0  # figures whose text became elements of its own
        self.figure_text = 0  # characters inside figures
        self.inside_figure = False
        self.unknown: Counter[str] = Counter()

    def notes(self) -> list[str]:
        out = []
        if self.empty:
            out.append(
                f"{self.empty} tag{'s' if self.empty != 1 else ''} had no content on the pages "
                "and {} left out.".format("were" if self.empty != 1 else "was")
            )
        if self.blank:
            out.append(
                f"{self.blank} paragraph or heading tag{'s' if self.blank != 1 else ''} held no "
                "text (empty lines or drawings) and {} left out.".format(
                    "were" if self.blank != 1 else "was"
                )
            )
        if self.no_level:
            out.append(
                f"{self.no_level} heading{'s' if self.no_level != 1 else ''} had no level "
                "(H) and became level 1: check the level."
            )
        if self.split:
            out.append(
                f"{self.split} paragraph{'s' if self.split != 1 else ''} or heading"
                f"{'s' if self.split != 1 else ''} continue on the next page and are one "
                "element per page."
            )
        if self.too_deep:
            out.append(
                f"{self.too_deep} list{'s' if self.too_deep != 1 else ''} nested more than "
                f"{MAX_LEVEL + 1} levels deep {'are' if self.too_deep != 1 else 'is'} read as "
                "one item."
            )
        if self.figures_with_text:
            many = self.figures_with_text != 1
            out.append(
                f"{self.figures_with_text} figure{'s' if many else ''} had text inside, which "
                "became elements of its own: check them."
            )
        if self.phrases:
            many = self.phrases != 1
            out.append(
                f"{self.phrases} passage{'s' if many else ''} inside a paragraph, list or table "
                f"{'are' if many else 'is'} marked as another language than the rest of it. A "
                "language can only be kept for a whole element, so "
                f"{'these marks are' if many else 'this mark is'} left out."
            )
        if self.unknown:
            names = ", ".join(sorted(self.unknown))
            out.append(f"Tags of other types became paragraphs: {names}.")
        return out

    # boxes and text for content
    def _by_page(self, content) -> dict[int, list[Located]]:
        pages: dict[int, list[Located]] = defaultdict(list)
        for page, mcid in content:
            hit = self.located.get((page, mcid))
            if hit:
                pages[page].append(hit)
        return pages

    def walk(self, n: Node) -> None:
        """Add what `n` holds, in the language it is marked with."""
        outer, start = self.lang, len(self.elements)
        self.lang = self._other(n.lang) if n.lang else outer
        self._add(n)
        # A figure's language is that of its alternative text, which only its tag can state.
        if n.kind in FIGURES or (
            n.kind in GROUPING and not (n.kind == "TOC" and _is_contents(n))
        ):
            lang = self.lang
        else:
            lang = self._language(n)
        for e in self.elements[start:]:  # what is inside may have had its own already
            e.setdefault("lang", lang)
        self.lang = outer

    def _other(self, lang: str) -> str | None:
        """`lang`, or None when it is the document's."""
        return None if self.doc_lang and same_language(lang, self.doc_lang) else lang

    def _language(self, n: Node) -> str | None:
        """The language of everything in `n`, or where that differs, the one stated for `n`."""
        runs: list[
            str | None
        ] = []  # of the text in it, in order; equal neighbours once
        # Text that is not part of this element.
        apart = {"Caption", "Artifact"}
        if n.kind not in {"Table", *LISTS}:
            apart |= OWN_ELEMENTS

        def visit(node: Node, stated: str | None) -> None:
            for page, ref in node.content:
                if page < 0:
                    child = node.children[ref]
                    if child.kind not in apart:
                        visit(child, self._other(child.lang) if child.lang else stated)
                    continue
                hit = self.located.get((page, ref))
                if hit is None or not any(c.isalpha() for c in hit.text):
                    continue
                lang = stated
                usual = stated or self.doc_lang
                if hit.lang and not (usual and primary(hit.lang) == primary(usual)):
                    lang = hit.lang
                if not runs or runs[-1] != lang:
                    runs.append(lang)

        visit(n, self.lang)
        if len(set(runs)) == 1:
            return runs[0]
        self.phrases += sum(1 for lang in runs if lang != self.lang)
        return self.lang

    def _add(self, n: Node) -> None:
        kind = n.kind
        if kind == "TOC" and _is_contents(n):
            self._list(n)
        elif kind in GROUPING:
            self._group(n)
        elif kind in HEADING_LEVELS:
            level = HEADING_LEVELS[kind]
            if level is None:
                self.no_level += 1
            self._block(n, "H", level=level or 1, review=None if level else _NO_LEVEL)
        elif kind in FIGURES:
            self._figure(n)
        elif kind == "L":
            self._list(n)
        elif kind == "Table":
            self._table(n)
        elif kind in ("Artifact",):
            return
        else:
            if kind not in _PARAGRAPHS:
                self.unknown[kind] += 1
            self._paragraph(n)

    def _paragraph(self, n: Node) -> None:
        """A paragraph, or the caption, note, quote or code the tag says it is."""
        role = n.kind if n.kind in TEXT_ROLES else None
        own = any(page >= 0 for page, _ in n.content)
        if (
            role == "BlockQuote" and not own
        ):  # it only groups the paragraphs of the quote
            for c in n.children:
                if c.kind == "P":
                    self._block(c, "P", role=role)
                else:
                    self.walk(c)
            return
        if n.kind == "P" and not own and [c.kind for c in n.children] == ["Code"]:
            role = "Code"
        self._block(n, "P", role=role)

    def _group(self, n: Node) -> None:
        # Content directly in a grouping element (rare) reads as a paragraph before its children.
        own = [(p, m) for p, m in n.content if p >= 0]
        if own:
            self._emit_text("P", self._by_page(own), n)
        for c in n.children:
            self.walk(c)

    def _block(self, n: Node, kind: str, **extra) -> None:
        pages = self._by_page(_mcids(n, OWN_ELEMENTS))
        if pages:
            self._emit_text(kind, pages, n, **extra)
        elif not _descendants(n, OWN_ELEMENTS):
            self.empty += 1
        for c in _descendants(n, OWN_ELEMENTS):  # a figure or table inside a paragraph
            self.walk(c)

    def _emit_text(
        self, kind: str, pages: dict[int, list[Located]], n: Node, **extra
    ) -> None:
        pages = {
            p: hits for p, hits in pages.items() if any(h.text.strip() for h in hits)
        }
        if not pages:
            self.blank += 1  # the writer would skip it: nothing to read
            return
        if len(pages) > 1:
            self.split += 1
        for page in sorted(pages):
            hits = pages[page]
            e = {
                "type": kind,
                "page": page + 1,
                "bbox": _text_box(hits)
                if self.inside_figure
                else _union(h.bbox for h in hits),
            }
            e["text"] = _join(h.text for h in hits)
            for k, v in extra.items():
                if v is not None:
                    e[k] = v
            self.elements.append(e)

    def _figure(self, n: Node) -> None:
        pages = self._by_page(_mcids(n))
        if not pages:
            self.empty += 1
            return
        alt = _alt(n)
        text = self._words(_mcids(n))
        loose = self._words(_loose(n))
        self.figure_text += len(text)
        if n.kind != "Formula" and (
            self._holds_elements(n)
            or (
                loose and not _says(alt, loose) and (not alt or len(loose) > MAX_LABELS)
            )
        ):
            self._open_figure(n, alt)
            return
        review = [_labels(text)] if text and alt and not _says(alt, text) else None
        for page in sorted(pages):
            self._add_figure(page, (h.bbox for h in pages[page]), alt, review, n.kind)

    def _add_figure(
        self, page: int, boxes, alt: str, review: list | None, kind: str = "Figure"
    ) -> None:
        e = {"type": "Figure", "page": page + 1, "bbox": _union(boxes), "alt": alt}
        if kind == "Formula":
            e["role"] = kind
        if review:
            e["review"] = review
        self.elements.append(e)

    def _words(self, content) -> str:
        return _join(self.located[c].text for c in content if c in self.located)

    def _holds_elements(self, n: Node) -> bool:
        """Whether text in the figure has a tag of its own (a paragraph, a caption, a list), or a
        figure in it has its own alt text."""
        for c in n.children:
            if c.kind == "Artifact":
                continue
            if (
                c.kind in FIGURES
                and _alt(c)
                and any(m in self.located for m in _mcids(c))
            ):
                return True
            if c.kind not in INLINE | FIGURES and self._words(_mcids(c)):
                return True
            if self._holds_elements(c):
                return True
        return False

    def _open_figure(self, n: Node, alt: str) -> None:
        """The figure's images and drawings as the figure, then the text inside it as elements.
        The writer gives text to text elements first, so their boxes may lie on the figure."""
        art = {
            page: [h.art for h in hits if h.art]
            for page, hits in self._by_page(_mcids(n, FIGURES | {"Table"})).items()
        }
        start = len(self.elements)
        for page in sorted(p for p, boxes in art.items() if boxes):
            self._add_figure(page, art[page], alt, None)
        figures = self.elements[start:]
        first = len(self.elements)
        outer, self.inside_figure = self.inside_figure, True
        self._inside(n)
        self.inside_figure = outer
        inside = self.elements[first:]
        if not any(e["type"] != "Figure" for e in inside):
            return
        self.figures_with_text += 1
        if figures:
            figures[0]["review"] = [_TEXT_FOLLOWS]
        elif alt:  # nothing but text: say what the tag's description was
            inside[0]["review"] = [*inside[0].get("review", []), _was_figure(alt)]

    def _inside(self, n: Node) -> None:
        run: list[tuple[int, int]] = []

        def flush() -> None:
            if self._words(run):
                self._emit_text("P", self._by_page(run), n)
            run.clear()

        for page, ref in n.content:
            if page >= 0:
                run.append((page, ref))
                continue
            child = n.children[ref]
            if child.kind in INLINE:
                if self._holds_elements(child) or _descendants(child, FIGURES):
                    flush()
                    self._inside(child)
                else:
                    run.extend(_mcids(child))
            elif child.kind in FIGURES or self._words(_mcids(child)):
                flush()
                self.walk(child)
            elif _descendants(child, FIGURES):  # a paragraph that only holds a figure
                flush()
                self._inside(child)
        flush()

    def _list_items(self, n: Node, level: int, parts: dict[int, list[dict]]) -> None:
        """The items of list `n` and of the lists nested in them, each at its depth."""

        def add(content: list[tuple[int, int]], lv: int) -> None:
            for page, hits in self._by_page(content).items():
                item = {
                    "bbox": _union(h.bbox for h in hits),
                    "text": _join(h.text for h in hits),
                }
                if lv:
                    item["level"] = lv
                parts[page].append(item)

        items = [c for c in n.children if c.kind == LISTS[n.kind]] or n.children
        for item in items:
            # The item's own content up to a nested list, then that list one level deeper;
            # content after it (rare) becomes an item of its own, so its box can't cover the
            # nested items.
            run: list[tuple[int, int]] = []
            for kind, x in _segments(item):
                if kind == "content":
                    run.append(x)
                    continue
                add(run, level)
                run = []
                if level < MAX_LEVEL:
                    self._list_items(x, level + 1, parts)
                else:  # deeper than the contract keeps: read as part of the item
                    self.too_deep += 1
                    add(_mcids(x), level)
            add(run, level)
        own = self._by_page([(p, m) for p, m in n.content if p >= 0])
        for page, hits in own.items():  # content directly in L: one item each
            parts[page].extend(
                {"bbox": h.bbox, "text": h.text} | ({"level": level} if level else {})
                for h in hits
            )

    def _list(self, n: Node) -> None:
        parts: dict[int, list[dict]] = defaultdict(list)
        self._list_items(n, 0, parts)
        if not parts:
            self.empty += 1
            return
        # Items without words are left out: those nested in one move up, over all its pages.
        items = [it for page in sorted(parts) for it in parts[page]]
        levels = normalized([level_of(it) for it in items])
        for it, lv in zip(items, levels, strict=True):
            it.pop("level", None)
            if lv:
                it["level"] = lv
        for i, page in enumerate(sorted(parts)):
            items_here = parts[page]
            e = {
                "type": "L",
                "page": page + 1,
                "bbox": _union(it["bbox"] for it in items_here),
                "items": items_here,
                "text": " ".join(it["text"] for it in items_here),
            }
            if n.kind == "TOC":
                e["role"] = "TOC"
            if i:
                e["continues"] = True
            self.elements.append(e)

    def _table(self, n: Node) -> None:
        rows = [r for r in _descendants(n, {"TR"})]
        if not rows:
            self._block(n, "P")  # a "table" without rows: keep its text readable
            return
        # Its caption comes first or last in the table: an element before or after it.
        first = next(i for i, c in enumerate(n.children) if c.kind != "Caption")
        for c in n.children[:first]:
            self.walk(c)
        self._grid(n, rows)
        for c in n.children[first:]:
            if c.kind == "Caption":
                self.walk(c)

    def _grid(self, n: Node, rows: list[Node]) -> None:
        grid: list[
            list[tuple[Node, int, int, int]]
        ] = []  # per row: (cell, col, rowspan, colspan)
        taken: set[tuple[int, int]] = set()
        for r, row in enumerate(rows):
            cells = [c for c in row.children if c.kind in ("TH", "TD")]
            col = 0
            placed = []
            for cell in cells:
                while (r, col) in taken:
                    col += 1
                rs, cs = _span(cell.obj, "/RowSpan"), _span(cell.obj, "/ColSpan")
                for dr in range(rs):
                    for dc in range(cs):
                        taken.add((r + dr, col + dc))
                placed.append((cell, col, rs, cs))
                col += cs
            grid.append(placed)
        cols = max((c + cs for row in grid for _, c, _, cs in row), default=1)
        # One part per page: the rows that have content there.
        parts: dict[int, list[tuple[int, list[dict]]]] = defaultdict(list)
        for r, placed in enumerate(grid):
            per_page: dict[int, list[dict]] = defaultdict(list)
            all_th = all(cell.kind == "TH" for cell, *_ in placed)
            for cell, c, rs, cs in placed:
                header = _header(cell, c, all_th)
                pages = self._by_page(_mcids(cell))
                for page in pages or {}:
                    hits = pages[page]
                    per_page[page].append(
                        {
                            "row": r, "col": c, "row_span": rs, "col_span": cs,
                            "bbox": _union(h.bbox for h in hits),
                            "header": header, "text": _join(h.text for h in hits),
                        }
                    )  # fmt: skip
                if not pages:
                    per_page[None].append(  # type: ignore[index]
                        {"row": r, "col": c, "row_span": rs, "col_span": cs, "bbox": None,
                         "header": header, "text": ""}
                    )  # fmt: skip
            empty = per_page.pop(None, [])  # type: ignore[call-overload]
            if not per_page:
                continue
            first = min(per_page)
            per_page[first].extend(empty)  # empty cells stay with the row's first page
            for page, cells in per_page.items():
                parts[page].append((r, cells))
        if not parts:
            self.empty += 1
            return
        for i, page in enumerate(sorted(parts)):
            rows_here = parts[page]
            renumber = {r: k for k, (r, _) in enumerate(rows_here)}
            cells = []
            for r, row_cells in rows_here:
                for cell in row_cells:
                    span = min(cell["row_span"], len(rows_here) - renumber[r])
                    cells.append({**cell, "row": renumber[r], "row_span": max(span, 1)})
            boxes = [c["bbox"] for c in cells if c["bbox"]]
            e = {
                "type": "Table",
                "page": page + 1,
                "bbox": _union(boxes),
                "rows": len(rows_here),
                "cols": cols,
                "cells": cells,
                "text": " ".join(c["text"] for c in cells if c["text"])[:500],
            }
            if i:
                e["continues"] = True
            self.elements.append(e)


_PARAGRAPHS = {
    "P", "Span", "Link", "Quote", "Note", "Reference", "Code", "Lbl", "LBody", "BlockQuote",
    "Caption", "TOCI", "BibEntry", "Title", "Annot", "Form", "Em", "Strong", "Sub",
}  # fmt: skip
_NO_LEVEL = [
    {
        "code": "heading-level-unknown",
        "level": "confirm",
        "message": "The original tags this as a heading without a level (H); it is level 1 "
        "until you change it.",
    }
]


_TEXT_FOLLOWS = {
    "code": "figure-text-follows",
    "level": "confirm",
    "message": "The original has text inside this figure's tag, which screen readers skip when the "
    "figure has alternative text. That text now follows the figure as its own elements. Remove "
    "any that are only labels of the picture: they become part of the figure again.",
}


def _was_figure(alt: str) -> dict:
    return {
        "code": "was-figure",
        "level": "confirm",
        "message": "The original tags this text as a figure, but there is no image in it. Its "
        f"alternative text was: “{_short(alt)}”",
    }


def _labels(text: str) -> dict:
    return {
        "code": "figure-has-text",
        "level": "confirm",
        "message": f"Screen readers skip the text inside this figure: “{_short(text)}” Check that "
        "the alternative text says what matters in it.",
    }


def _short(text: str) -> str:
    return text if len(text) <= 200 else text[:200].rstrip() + "…"


def _lang(value: object) -> str | None:
    tag = str(value).strip() if isinstance(value, pikepdf.String) else ""
    return tag if valid_lang(tag) else None


def _alt(n: Node) -> str:
    return _text(n.obj.get("/Alt")) or _text(n.obj.get("/ActualText")) or ""


def _says(alt: str, text: str) -> bool:
    """Whether the alt text already contains the text."""
    return "".join(text.split()).casefold() in "".join(alt.split()).casefold()


def _loose(n: Node) -> list[tuple[int, int]]:
    """The figure's content that has no tag of its own, apart from inline ones."""
    out = []
    for page, ref in n.content:
        if page >= 0:
            out.append((page, ref))
        elif n.children[ref].kind in INLINE | FIGURES:
            out.extend(_loose(n.children[ref]))
    return out


def _span(cell: pikepdf.Dictionary, key: str) -> int:
    attrs = cell.get("/A")
    for a in list(attrs) if isinstance(attrs, pikepdf.Array) else [attrs]:
        if isinstance(a, pikepdf.Dictionary) and key in a:
            try:
                return max(1, int(a[key]))
            except (TypeError, ValueError):
                return 1
    return 1


def _header(cell: Node, col: int, all_th: bool) -> str | None:
    if cell.kind != "TH":
        return None
    attrs = cell.obj.get("/A")
    for a in list(attrs) if isinstance(attrs, pikepdf.Array) else [attrs]:
        if isinstance(a, pikepdf.Dictionary) and "/Scope" in a:
            return "row" if str(a.Scope) == "/Row" else "column"
    if all_th or col > 0:
        return "column"
    return "row"


def _union(boxes) -> BBox:
    boxes = list(boxes)
    return [
        round(min(b[0] for b in boxes), 2),
        round(min(b[1] for b in boxes), 2),
        round(max(b[2] for b in boxes), 2),
        round(max(b[3] for b in boxes), 2),
    ]


def _text_box(hits: list[Located]) -> BBox:
    """The box of the words, without an image or background marked with them: a paragraph's box
    must not cover its neighbours' text."""
    return _union(h.words or h.bbox for h in hits if h.text.strip())


def _join(texts) -> str:
    return " ".join(" ".join(t.split()) for t in texts if t.strip())


# --- the page content -------------------------------------------------------------------------


@one_at_a_time
def _locate(
    pdf_path: Path, referenced_by_page: dict[int, set[int]]
) -> tuple[dict[tuple[int, int], Located], dict[int, list[BBox]]]:
    """Every referenced MCID's box and text, per page, and the boxes of text in no tag."""
    import pypdfium2 as pdfium
    from pypdfium2 import raw

    located: dict[tuple[int, int], Located] = {}
    untagged: dict[int, list[BBox]] = {}
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        for index, page in enumerate(doc):
            to_display = _display_transform(page)
            referenced = referenced_by_page.get(index, set())
            textpage = page.get_textpage()
            found: dict[int, list] = defaultdict(list)
            loose: list[BBox] = []
            owners: dict[int, int] = {}  # text object address -> MCID
            langs: dict[int, str] = {}  # MCID -> the language its marked content states
            for i in range(raw.FPDFPage_CountObjects(page.raw)):
                _visit(
                    raw.FPDFPage_GetObject(page.raw, i), _IDENTITY, None, textpage,
                    referenced, found, loose, to_display, raw, owners, langs,
                )  # fmt: skip
            texts = _texts(textpage, owners, raw)
            for mcid, parts in found.items():
                text = texts.get(mcid) or _join(t for _, t, _ in parts)
                art = [b for b, _, is_text in parts if not is_text]
                words = [b for b, t, _ in parts if t.strip()]
                located[(index, mcid)] = Located(
                    _union(b for b, _, _ in parts),
                    text,
                    _union(art) if art else None,
                    _union(words) if words else None,
                    langs.get(mcid),
                )
            if loose:
                untagged[index + 1] = loose
            textpage.close()
            page.close()
    finally:
        doc.close()
    return located, untagged


_IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _compose(m, n):
    """m then n (PDF row-vector convention: p' = p·m·n)."""
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a * a2 + b * c2, a * b2 + b * d2,
        c * a2 + d * c2, c * b2 + d * d2,
        e * a2 + f * c2 + e2, e * b2 + f * d2 + f2,
    )  # fmt: skip


def _texts(textpage, owners: dict[int, int], raw) -> dict[int, str]:
    """Each MCID's text from pdfium's text page, which decides where words break (some
    programs draw one glyph per object, so joining objects would guess)."""
    out: dict[int, list[str]] = defaultdict(list)
    last, gap = None, False
    for i in range(raw.FPDFText_CountChars(textpage.raw)):
        ch = chr(raw.FPDFText_GetUnicode(textpage.raw, i))
        obj = raw.FPDFText_GetTextObject(textpage.raw, i)
        mcid = owners.get(ctypes.cast(obj, ctypes.c_void_p).value or 0) if obj else None
        if ch.isspace() or ch == "\x00" or mcid is None:
            gap = True
            continue
        if out[mcid] and (gap or last != mcid):
            out[mcid].append(" ")
        out[mcid].append(ch)
        last, gap = mcid, False
    return {m: "".join(c) for m, c in out.items()}


def _visit(
    obj, ctm, inherited, textpage, referenced, found, loose, to_display, raw, owners,
    langs,
):  # fmt: skip
    """`inherited` is the MCID (int), "artifact", "orphan" (marked content no tag uses) or None."""
    own = _mark(obj, raw)
    state = inherited if own is None else own  # MCID 0 is a real MCID
    kind = raw.FPDFPageObj_GetType(obj)
    if kind == raw.FPDF_PAGEOBJ_FORM:
        m = raw.FS_MATRIX()
        inner = ctm
        if raw.FPDFPageObj_GetMatrix(obj, ctypes.byref(m)):
            inner = _compose((m.a, m.b, m.c, m.d, m.e, m.f), ctm)
        for i in range(raw.FPDFFormObj_CountObjects(obj)):
            _visit(
                raw.FPDFFormObj_GetObject(obj, i), inner, state, textpage, referenced,
                found, loose, to_display, raw, owners, langs,
            )  # fmt: skip
        return
    if state == "artifact":
        return
    box = _bounds(obj, ctm, to_display, raw)
    if box is None:
        return
    is_text = kind == raw.FPDF_PAGEOBJ_TEXT
    text = ""
    if is_text:
        n = raw.FPDFTextObj_GetText(obj, textpage.raw, None, 0)
        text = _obj_text(obj, textpage, n, raw)
    if isinstance(state, int) and state in referenced:
        found[state].append((box, text, is_text))
        if is_text:
            owners[ctypes.cast(obj, ctypes.c_void_p).value or 0] = state
            if state not in langs and (lang := _mark_lang(obj, raw)):
                langs[state] = lang
    elif is_text and text.strip():
        loose.append(box)


def _mark(obj, raw):
    state = None
    for i in range(raw.FPDFPageObj_CountMarks(obj)):
        mark = raw.FPDFPageObj_GetMark(obj, i)
        if _mark_name(mark, raw) == "Artifact":
            return "artifact"
        value = ctypes.c_int()
        if raw.FPDFPageObjMark_GetParamIntValue(mark, b"MCID", ctypes.byref(value)):
            state = value.value  # the innermost MCID wins
    return state


_WCHARS = ctypes.POINTER(ctypes.c_ushort)


def _mark_lang(obj, raw) -> str | None:
    """The innermost /Lang in the marked content around an object."""
    found = None
    for i in range(raw.FPDFPageObj_CountMarks(obj)):
        mark = raw.FPDFPageObj_GetMark(obj, i)
        size = ctypes.c_ulong()
        text = ctypes.create_string_buffer(128)  # UTF-16
        if (
            raw.FPDFPageObjMark_GetParamStringValue(
                mark, b"Lang", ctypes.cast(text, _WCHARS), 128, ctypes.byref(size)
            )
            and size.value <= 128
        ):
            tag = text.raw[: size.value].decode("utf-16-le", "ignore").rstrip("\0")
            found = tag if valid_lang(tag) else found
    return found


def _bounds(obj, ctm, to_display, raw) -> BBox | None:
    left, bottom, right, top = (ctypes.c_float() for _ in range(4))
    if not raw.FPDFPageObj_GetBounds(
        obj,
        ctypes.byref(left),
        ctypes.byref(bottom),
        ctypes.byref(right),
        ctypes.byref(top),
    ):
        return None
    corners = [
        (left.value, bottom.value), (left.value, top.value),
        (right.value, bottom.value), (right.value, top.value),
    ]  # fmt: skip
    a, b, c, d, e, f = ctm
    points = [to_display(x * a + y * c + e, x * b + y * d + f) for x, y in corners]
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return [min(xs), min(ys), max(xs), max(ys)]


def _display_transform(page):
    """User space -> displayed page space: crop box origin removed, /Rotate applied, y up."""
    # What is shown: `get_cropbox` misses a box inherited from the page tree.
    left, bottom, right, top = page.get_bbox()
    w, h = right - left, top - bottom
    rotation = page.get_rotation() % 360

    def to_display(x: float, y: float) -> tuple[float, float]:
        x, y = x - left, y - bottom
        if rotation == 90:
            return y, w - x
        if rotation == 180:
            return w - x, h - y
        if rotation == 270:
            return h - y, x
        return x, y

    return to_display


def _own_box(page, bbox: BBox) -> BBox:
    """The way back from `_display_transform`: a displayed box in the page's user space, where
    pdfium's characters are."""
    left, bottom, right, top = page.get_bbox()
    x0, y0, x1, y1 = bbox
    rotation = page.get_rotation() % 360
    if rotation == 90:
        return [right - y1, bottom + x0, right - y0, bottom + x1]
    if rotation == 180:
        return [right - x1, top - y1, right - x0, top - y0]
    if rotation == 270:
        return [left + y0, top - x1, left + y1, top - x0]
    return [left + x0, bottom + y0, left + x1, bottom + y1]


# --- filling the gaps from the layout model ---------------------------------------------------

_LEFT_OUT = {
    "code": "not-in-original-tags",
    "level": "decide",
    "message": "The original's tags leave this text out, so a screen reader skips it. Keep it "
    "(check its type and place in the reading order), or delete it to leave it as decoration.",
}


def fill_untagged(
    elements: list[dict], detected: list[dict], untagged: dict[int, list[BBox]]
) -> tuple[list[dict], int]:
    """Add the layout model's elements that cover text in no tag, each flagged to decide.

    A detected element is added when it covers the middle of some untagged text and does not
    mostly overlap an element from the tags. It goes on its page, before the first element that
    starts lower down (reading order is top to bottom until the reviewer says otherwise)."""
    out = list(elements)
    added = 0
    for d in detected:
        loose = untagged.get(d["page"], [])
        if not any(_contains(d["bbox"], _middle(b)) for b in loose):
            continue
        if any(
            e["page"] == d["page"]
            and _overlap(d["bbox"], e["bbox"]) > 0.5
            and (
                e["type"] != "Figure" or d["type"] == "Figure"
            )  # a figure is not read as text
            for e in out
        ):
            continue
        e = {**d, "review": [*d.get("review", []), _LEFT_OUT]}
        e.pop("confirmed", None)
        out.insert(_position(out, e), e)
        added += 1
    return out, added


def _middle(b: BBox) -> tuple[float, float]:
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def _contains(b: BBox, p: tuple[float, float]) -> bool:
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def _overlap(a: BBox, b: BBox) -> float:
    """Share of a's area inside b."""
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    area = (a[2] - a[0]) * (a[3] - a[1])
    return w * h / area if w > 0 and h > 0 and area > 0 else 0.0


def _position(elements: list[dict], e: dict) -> int:
    for i, other in enumerate(elements):
        if other["page"] > e["page"]:
            return i
        if other["page"] == e["page"] and other["bbox"][3] < e["bbox"][3] - 1:
            return i
    return len(elements)


def artifacts_outside(artifacts: list[dict], elements: list[dict]) -> list[dict]:
    """The detected headers and footers that no element from the tags covers."""
    return [
        a
        for a in artifacts
        if not any(
            e["page"] == a["page"] and _overlap(a["bbox"], e["bbox"]) > 0.5
            for e in elements
        )
    ]
