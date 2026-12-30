"""Checks on an exported PDF that veraPDF cannot do.

- fidelity: the page must not change: same pixels, same characters.
- tagged text: what a screen reader can reach (text inside marked content), per page.
- structure: element counts and the tree with the text under each element (a veraPDF pass says
  nothing about whether the right text is under the right tag).
"""

from __future__ import annotations

import ctypes
import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf
import pypdfium2 as pdfium
from pypdfium2 import raw

from pdf_accessibility_review.form_fields import field_states
from pdf_accessibility_review.pdfium_guard import one_at_a_time
from pdf_accessibility_review.wording import count

# Elements whose subtree is read as one piece of text in `structure_tree`.
_LEAF_LIKE = {
    "P",
    "LBody",
    "Lbl",
    "Reference",
    "Figure",
    "TH",
    "TD",
    "Caption",
    "Note",
    "Code",
    "Formula",
}


@dataclass
class Fidelity:
    """`problems` break the "never change the page" promise: a page-count change, any pixel
    difference, or a change in the characters on the page (compared as a multiset, whitespace
    ignored). `notes` are extraction-only differences (whitespace, or the same characters in
    another order): tagging changes how extractors group text, so these are expected."""

    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


@one_at_a_time
def fidelity(
    original: Path, tagged: Path, scale: float = 2, text_reference: Path | None = None
) -> Fidelity:
    """Compare pixels with `original`, and text with `text_reference` (default: the original):
    the original given the reviewer's character texts, when there are any."""
    from PIL import ImageChops

    result = Fidelity()
    a, b = pdfium.PdfDocument(str(original)), pdfium.PdfDocument(str(tagged))
    fields = field_states(original)
    if fields:  # else pdfium leaves out what the fields of a form show
        # For an XFA form pdfium's logger recommends another build. The normal form is what counts.
        log = logging.getLogger("pypdfium2")
        level = log.level
        log.setLevel(logging.ERROR)
        try:
            a.init_forms()
            b.init_forms()
        finally:
            log.setLevel(level)
    t = pdfium.PdfDocument(str(text_reference)) if text_reference else a
    try:
        if len(a) != len(b):
            result.problems.append(f"page count {len(a)} -> {len(b)}")
            return result
        after = field_states(tagged) if fields else {}
        changed = sorted(
            k for k in fields.keys() | after.keys() if fields.get(k) != after.get(k)
        )
        if changed:
            result.problems.append(
                f"{count(len(changed), 'form field')} changed: {', '.join(changed[:5])}"
            )
        for i in range(len(a)):
            ia = a[i].render(scale=scale).to_pil().convert("RGB")
            ib = b[i].render(scale=scale).to_pil().convert("RGB")
            max_px = max(hi for _, hi in ImageChops.difference(ia, ib).getextrema())
            if max_px:
                result.problems.append(f"page {i + 1}: pixel diff {max_px}")
            ta = t[i].get_textpage().get_text_range()
            tb = b[i].get_textpage().get_text_range()
            if ta == tb:
                continue
            ca = Counter(ch for ch in ta if not ch.isspace())
            cb = Counter(ch for ch in tb if not ch.isspace())
            if ca != cb:
                lost, added = ca - cb, cb - ca
                result.problems.append(
                    f"page {i + 1}: characters changed (lost {sum(lost.values())}, "
                    f"added {sum(added.values())})"
                )
            elif "".join(ta.split()) == "".join(tb.split()):
                result.notes.append(f"page {i + 1}: extracted whitespace differs")
            else:
                result.notes.append(
                    f"page {i + 1}: same characters, extracted in another order"
                )
    finally:
        a.close()
        b.close()
        if t is not a:
            t.close()
    return result


def _text_objects(doc: pdfium.PdfDocument):
    """(page index, MCID or -1, text) for every text object."""
    for i in range(len(doc)):
        page = doc[i]
        tp = page.get_textpage()
        for obj in page.get_objects(max_depth=8):
            if obj.type != raw.FPDF_PAGEOBJ_TEXT:
                continue
            n = raw.FPDFTextObj_GetText(obj.raw, tp.raw, None, 0)
            buf = (ctypes.c_ushort * (n // 2 + 1))()
            raw.FPDFTextObj_GetText(obj.raw, tp.raw, buf, n)
            text = bytes(buf)[:n].decode("utf-16-le", errors="replace").rstrip("\x00")
            yield i, raw.FPDFPageObj_GetMarkedContentID(obj.raw), text


@one_at_a_time
def tagged_text_by_page(pdf_path: Path) -> list[str]:
    """Per page, the text inside marked content (what the structure tree can reach), spaces
    collapsed. Artifacts carry no MCID, so they are left out."""
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        parts: list[list[str]] = [[] for _ in range(len(doc))]
        for i, mcid, text in _text_objects(doc):
            if mcid >= 0:
                parts[i].append(text)
    finally:
        doc.close()
    return [" ".join(" ".join(p).split()) for p in parts]


@one_at_a_time
def tagged_text_ratio(pdf_path: Path) -> float:
    """Share of the document's text characters that are inside marked content."""
    doc = pdfium.PdfDocument(str(pdf_path))
    tagged = total = 0
    try:
        for _, mcid, text in _text_objects(doc):
            n = len(text.strip())
            total += n
            if mcid >= 0:
                tagged += n
    finally:
        doc.close()
    return round(tagged / total, 3) if total else 1.0


def _kids(node: pikepdf.Object) -> list:
    k = node.get("/K")
    if k is None:
        return []
    return list(k) if isinstance(k, pikepdf.Array) else [k]


def structure_counts(pdf_path: Path) -> dict[str, int]:
    """How many structure elements of each type (H1, P, TH, ...) the PDF has; {} if untagged."""
    counts: Counter = Counter()
    with pikepdf.open(pdf_path) as pdf:
        root = pdf.Root.get("/StructTreeRoot")
        if root is None:
            return {}
        stack, seen = list(_kids(root)), set()
        while stack:
            node = stack.pop()
            if not isinstance(node, pikepdf.Dictionary) or "/S" not in node:
                continue
            if node.is_indirect:
                if node.objgen in seen:
                    continue
                seen.add(node.objgen)
            counts[str(node.S)[1:]] += 1
            stack.extend(_kids(node))
    return dict(counts)


# What an item's LBody can hold besides its own text: a nested list, a paragraph, a table, a form field.
_IN_ITEM = {"/L", "/P", "/Table", "/Caption", "/Note", "/BlockQuote", "/Form"}


def _field_said(tag: pikepdf.Dictionary) -> str:
    """What the field in a Form tag is called."""
    for kid in _kids(tag):
        field = kid.get("/Obj") if isinstance(kid, pikepdf.Dictionary) else None
        for _ in range(50):
            if not isinstance(field, pikepdf.Dictionary):
                break
            if "/TU" in field:
                return f"  | {field.TU}"
            field = field.get("/Parent")
    return "" if "/Alt" in tag else "  | (no name)"


@one_at_a_time
def structure_tree(pdf_path: Path, width: int = 70) -> list[str]:
    """The structure tree, one line per element, with alt text, table scope and the text under
    leaf-like elements (headings, P, Lbl, LBody, Figure, TH, TD): what a screen reader announces,
    in order."""
    texts: dict[tuple[int, int], str] = defaultdict(str)
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        for i, mcid, text in _text_objects(doc):
            if mcid >= 0:
                texts[(i, mcid)] += text
    finally:
        doc.close()

    lines: list[str] = []
    with pikepdf.open(pdf_path) as pdf:
        page_index = {p.objgen: i for i, p in enumerate(pdf.pages)}

        def page_of(node: pikepdf.Object, page: int) -> int:
            pg = node.get("/Pg")
            return page_index.get(pg.objgen, page) if pg is not None else page

        def text_of(node: pikepdf.Object, page: int, lists: bool = True) -> str:
            # lists=False: leave out what an item holds besides its text (nested lists,
            # paragraphs, tables), which is shown on its own lines
            page = page_of(node, page)
            s = ""
            for kid in _kids(node):
                if isinstance(kid, int):
                    s += texts.get((page, int(kid)), "")
                elif isinstance(kid, pikepdf.Dictionary):
                    if "/MCID" in kid:
                        s += texts.get((page_of(kid, page), int(kid.MCID)), "")
                    elif "/S" in kid and (lists or str(kid.S) not in _IN_ITEM):
                        s += text_of(kid, page, lists)
            return s

        def walk(node: pikepdf.Object, depth: int, page: int) -> None:
            name = str(node.get("/S", ""))[1:]
            page = page_of(node, page)
            line = "  " * depth + name
            if "/Alt" in node:
                line += f'  [Alt: "{node.Alt}"]'
            a = node.get("/A")
            for attrs in a if isinstance(a, pikepdf.Array) else [a]:
                if isinstance(attrs, pikepdf.Dictionary) and "/Scope" in attrs:
                    line += f" [Scope {attrs.Scope}]"
                if isinstance(attrs, pikepdf.Dictionary) and "/Headers" in attrs:
                    named = [ids.get(str(h)) for h in attrs.Headers]
                    heads = [
                        " ".join(text_of(h, page).split()) or "(blank)"
                        if h is not None
                        else "(missing)"
                        for h in named
                    ]
                    line += f" [Headers: {', '.join(heads)}]"
            heading = name[:1] == "H" and name[1:].isdigit()
            holds_code = any(
                isinstance(k, pikepdf.Dictionary) and k.get("/S") == pikepdf.Name.Code
                for k in _kids(node)
            )
            if name == "Form":
                line += _field_said(node)
            leaf = heading or (name in _LEAF_LIKE and not (name == "P" and holds_code))
            if leaf:
                t = " ".join(text_of(node, page, name != "LBody").split())
                line += f"  | {t[:width]}" if t else ""
            lines.append(line)
            if leaf and name not in ("TH", "TD", "LBody"):
                for kid in _kids(node):  # its text is on its line, a field is not text
                    if (
                        isinstance(kid, pikepdf.Dictionary)
                        and kid.get("/S") == pikepdf.Name.Form
                    ):
                        walk(kid, depth + 1, page)
                return
            for kid in _kids(node):
                if (
                    isinstance(kid, pikepdf.Dictionary)
                    and "/S" in kid
                    and (name != "LBody" or str(kid.S) in _IN_ITEM)
                ):
                    walk(kid, depth + 1, page)

        root = pdf.Root.get("/StructTreeRoot")
        ids = (
            {str(k): v for k, v in pikepdf.NameTree(root.IDTree).items()}
            if root is not None and "/IDTree" in root
            else {}
        )
        if root is not None:
            for kid in _kids(root):
                if isinstance(kid, pikepdf.Dictionary) and "/S" in kid:
                    walk(kid, 0, 0)
    return lines
