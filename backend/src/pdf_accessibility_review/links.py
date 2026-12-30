"""Links: what a screen reader says for each one, and what export writes.

The tag writer puts a link's address (or just "Annotation", for a link inside the document) both
in the annotation's description (/Contents) and as alternative text on its Link tag, where it
replaces the words on the page. Here every link is described by the words it covers instead:

- the reviewer's description, when there is one: in /Contents and as the tag's /Alt, so it is
  read instead of the words on the page;
- else the original's own description, unless it only repeats the address or is a program's ID;
- else the visible words. The tag then needs no /Alt: its text is read as it stands;
- else (a linked picture, or text that cannot be read) the address or page it leads to, kept as
  /Alt too, because the tag has no words of its own.

A link that wraps to the next line is two annotations; both get the whole description. Adding or
removing links would change the page, so web addresses that are plain text are only listed.
"""

from __future__ import annotations

import ctypes
import re
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_raw

from pdf_accessibility_review.from_tags import _display_transform
from pdf_accessibility_review.pdfium_guard import one_at_a_time
from pdf_accessibility_review.wording import count, nr

MAX_LINK_TEXT = 500

# Words that say nothing about where a link leads when read on their own.
_GENERIC = {
    "click", "click here", "click this", "click this link", "click on this link", "here",
    "this", "this link", "link", "links", "read more", "more", "more info", "more information",
    "learn more", "find out more", "see more", "view", "view more", "details", "go", "download",
    "open", "website", "web site", "page", "this page", "visit", "info", "continue",
}  # fmt: skip
_ADDRESS = re.compile(r"^\W*(?:https?://|ftp://|www\.)\S+$", re.IGNORECASE)
_MACHINE_ID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.IGNORECASE)
_PLAIN = re.compile(
    r"(?:https?://|www\.)[^\s<>\"]+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.IGNORECASE
)


@dataclass
class Link:
    page: int  # 1-based
    index: int  # of the (first) annotation in the page's /Annots
    parts: list[int]  # every annotation index: a wrapped link has more than one
    rects: list[list[float]]  # user space, one per part
    bboxes: list[list[float]]  # displayed page space (the contract's), one per part
    text: str  # the visible words, "" when there are none
    original: str  # the original's own description
    kind: str  # web | email | page | other
    target: str  # the address, "Page 9", a file name, ...
    key: str = ""  # the raw destination: parts of one wrapped link share it

    @property
    def readable(self) -> bool:
        return any(c.isalnum() for c in self.text)

    @property
    def description(self) -> str:
        """What export writes when the reviewer gave nothing."""
        own = self.original
        if (
            own
            and own != "Annotation"
            and not (self.readable and self._says_nothing(own))
        ):
            return own
        if self.readable:
            return self.text
        return f"Go to {self.target.lower()}" if self.kind == "page" else self.target

    def _says_nothing(self, text: str) -> bool:
        def bare(s: str) -> str:
            return s.strip().lower().removeprefix("mailto:").rstrip("/")

        return bare(text) == bare(self.target) or bool(
            _ADDRESS.match(text.strip()) or _MACHINE_ID.search(text)
        )

    @property
    def flag(self) -> str | None:
        """Why the description deserves a look: no-text | generic | address | differs, or None."""
        said = self.description
        if not self.readable and said != self.original:
            return "no-text"
        if re.sub(r"[^\w\s]", "", said).strip().lower() in _GENERIC:
            return "generic"
        if _ADDRESS.match(said):
            return "address"
        # The original's description replaces other words that are on the page.
        return "differs" if self.text.lower() not in said.lower() else None

    def as_json(self) -> dict:
        return {
            "page": self.page,
            "index": self.index,
            "bboxes": self.bboxes,
            "text": self.text,
            "description": self.description,
            "kind": self.kind,
            "target": self.target,
            "flag": self.flag,
        }


@dataclass
class LinkReport:
    links: list[Link] = field(default_factory=list)
    # Web and email addresses in the text that are not links: {"page", "text"}.
    plain: list[dict] = field(default_factory=list)


def _page_chars(textpage) -> list[tuple[str, float, float]]:
    """Every character with its centre, in user space."""
    raw = textpage.raw
    left, right, bottom, top = (ctypes.c_double() for _ in range(4))
    chars = []
    for i in range(pdfium_raw.FPDFText_CountChars(raw)):
        c = chr(pdfium_raw.FPDFText_GetUnicode(raw, i))
        pdfium_raw.FPDFText_GetCharBox(raw, i, left, right, bottom, top)
        chars.append(
            (c, (left.value + right.value) / 2, (bottom.value + top.value) / 2)
        )
    return chars


def _clean(text: str) -> str:
    text = text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    # pdfium marks a hyphen at a line end with U+0002 or U+FFFE.
    text = "".join(c if c.isprintable() and c != "\ufffd" else " " for c in text)
    return " ".join(text.split()).strip(" ,;")


def _inside(x: float, y: float, r: list[float]) -> bool:
    return r[0] <= x <= r[2] and r[1] <= y <= r[3]


def _words(chars: list[tuple[str, float, float]], rect: list[float]) -> str:
    picked = [i for i, (_, x, y) in enumerate(chars) if _inside(x, y, rect)]
    out, last = [], None
    for i in picked:
        # Spaces and line ends have odd boxes: take what stands between two picked characters.
        if last is not None and i > last + 1:
            between = "".join(c for c, _, _ in chars[last + 1 : i])
            out.append(" " if between.isspace() or len(between) > 3 else "")
        out.append(chars[i][0])
        last = i
    return _clean("".join(out))


def _rect(annot) -> list[float] | None:
    try:
        x0, y0, x1, y1 = (float(v) for v in annot.Rect)
    except (AttributeError, TypeError, ValueError):
        return None
    return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]


def _is_link(annot) -> bool:
    return (
        isinstance(annot, pikepdf.Dictionary)
        and annot.get("/Subtype") == pikepdf.Name.Link
    )


def _named_destinations(pdf: pikepdf.Pdf) -> dict[str, object]:
    found: dict[str, object] = {}
    old = pdf.Root.get("/Dests")
    if isinstance(old, pikepdf.Dictionary):
        found.update({k.lstrip("/"): v for k, v in old.items()})
    names = pdf.Root.get("/Names")
    tree = names.get("/Dests") if isinstance(names, pikepdf.Dictionary) else None
    if tree is not None:
        try:
            found.update(dict(pikepdf.NameTree(tree).items()))
        except (pikepdf.PdfError, ValueError, TypeError):
            pass  # a damaged name tree: those links say where they lead only as "this document"
    return found


def _target(annot, pages: dict, named: dict) -> tuple[str, str]:
    action = annot.get("/A")
    dest = annot.get("/Dest")
    if isinstance(action, pikepdf.Dictionary):
        kind = str(action.get("/S"))
        if kind == "/URI":
            uri = str(action.get("/URI", "")).strip()
            if uri.lower().startswith("mailto:"):
                return "email", uri[7:].split("?")[0]
            return "web", uri or "an empty address"
        if kind == "/GoTo":
            dest = action.get("/D")
        else:
            file = action.get("/F")
            if isinstance(file, pikepdf.Dictionary):
                file = file.get("/UF", file.get("/F"))
            return "other", str(file) if file is not None else "an action in the PDF"
    if isinstance(dest, pikepdf.String | pikepdf.Name):
        dest = named.get(str(dest).lstrip("/"))
    if isinstance(dest, pikepdf.Dictionary):
        dest = dest.get("/D")
    if isinstance(dest, pikepdf.Array) and len(dest):
        first = dest[0]
        no = (
            pages.get(first.objgen)
            if isinstance(first, pikepdf.Dictionary)
            else int(first) + 1
            if isinstance(first, int)
            else None
        )
        if no:
            return "page", f"Page {no}"
    return "other", "a place in this document"


def _key(annot) -> str:
    where = annot.get("/A", annot.get("/Dest"))
    if isinstance(where, pikepdf.Dictionary):
        return "|".join(
            f"{k}={_key_value(where.get(k))}" for k in ("/S", "/URI", "/D", "/F")
        )
    return _key_value(where)


def _key_value(value) -> str:
    # `unparse` writes a page as its object number, not its contents.
    return value.unparse().hex() if isinstance(value, pikepdf.Object) else repr(value)


def _continues(before: list[float], after: list[float]) -> bool:
    """Whether `after` carries on the link in `before`: next to it on the line, or at the start of
    the next line, further left than where the link began."""
    height = max(1.0, before[3] - before[1])
    if abs(before[1] - after[1]) < height * 0.3:
        return -1 <= after[0] - before[2] < height * 0.5
    gap = before[1] - after[3]
    return -height * 0.5 < gap < height * 0.8 and after[0] < before[0] - 1


@one_at_a_time
def read_links(path: Path) -> LinkReport:
    """The links of a PDF in page order, and the addresses in its text that are not links."""
    report = LinkReport()
    doc = pdfium.PdfDocument(str(path))
    try:
        with pikepdf.open(path) as pdf:
            pages = {p.obj.objgen: n for n, p in enumerate(pdf.pages, 1)}
            named = _named_destinations(pdf)
            for no, page in enumerate(pdf.pages, 1):
                _read_page(report, doc[no - 1], page, no, pages, named)
    finally:
        doc.close()
    return report


def _read_page(report, pdfium_page, page, no: int, pages: dict, named: dict) -> None:
    annots = [
        (i, a, r)
        for i, a in enumerate(page.obj.get("/Annots") or [])
        if _is_link(a) and (r := _rect(a))
    ]
    textpage = pdfium_page.get_textpage()
    plain = bool(_PLAIN.search(textpage.get_text_range()))
    if not annots and not plain:
        return
    chars = _page_chars(textpage)
    display = _display_transform(pdfium_page)
    last: Link | None = None
    for i, annot, rect in annots:
        (ax, ay), (bx, by) = display(rect[0], rect[1]), display(rect[2], rect[3])
        bbox = [min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)]
        words = _words(chars, rect)
        kind, target = _target(annot, pages, named)
        key = _key(annot)
        own = " ".join(str(annot.get("/Contents", "")).split())
        if (
            last
            and (last.key, last.original) == (key, own)
            and last.text
            and words
            and _continues(last.rects[-1], rect)
        ):
            last.parts.append(i)
            last.rects.append(rect)
            last.bboxes.append(bbox)
            # An address broken over two lines has no space in it.
            joint = "" if _ADDRESS.match(last.text) else " "
            last.text = f"{last.text}{joint}{words}"
            continue
        last = Link(no, i, [i], [rect], [bbox], words, own, kind, target, key)
        report.links.append(last)
    if plain:
        text = "".join(c for c, _, _ in chars)
        rects = [r for _, _, r in annots]
        for m in _PLAIN.finditer(text):
            _, x, y = chars[m.start()]
            if not any(_inside(x, y, r) for r in rects):
                report.plain.append(
                    {"page": no, "text": _clean(m.group()).rstrip(".:)]'")}
                )


@dataclass
class LinkResult:
    lines: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _link_tags(pdf: pikepdf.Pdf) -> dict[tuple, tuple]:
    """Annotation -> (its Link element, whether that element also holds page content)."""
    root = pdf.Root.get("/StructTreeRoot")
    found: dict[tuple, tuple] = {}
    stack = [root.get("/K")] if root is not None else []
    seen: set[tuple] = set()
    while stack:
        node = stack.pop()
        if isinstance(node, pikepdf.Array):
            stack.extend(node)
            continue
        if not isinstance(node, pikepdf.Dictionary):
            continue
        if node.is_indirect:
            if node.objgen in seen:
                continue
            seen.add(node.objgen)
        kids = node.get("/K")
        if kids is None:
            continue
        if node.get("/S") == pikepdf.Name.Link:
            each = list(kids) if isinstance(kids, pikepdf.Array) else [kids]

            def is_objr(k) -> bool:
                return (
                    isinstance(k, pikepdf.Dictionary)
                    and k.get("/Type") == pikepdf.Name.OBJR
                )

            content = any(not is_objr(k) for k in each)
            for k in each:
                if is_objr(k) and "/Obj" in k:
                    found[k.Obj.objgen] = (node, content)
        stack.append(kids)
    return found


def write_links(
    pdf: pikepdf.Pdf, report: LinkReport, chosen: list[dict] | None
) -> LinkResult:
    """Describe every link of the tagged `pdf`. `report` is `read_links` of the original;
    `chosen` the reviewer's descriptions, [{"page", "index", "text"}]."""
    result = LinkResult()
    given = {(c["page"], c["index"]): " ".join(c["text"].split()) for c in chosen or []}
    tags = _link_tags(pdf)
    counts = {"reviewer": 0, "words": 0, "own": 0, "none": 0}
    for link in report.links:
        reviewed = given.pop((link.page, link.index), "")
        said = reviewed or link.description
        annots = pdf.pages[link.page - 1].obj.get("/Annots") or []
        targets = [annots[i] if i < len(annots) else None for i in link.parts]
        if any(
            a is None or not _is_link(a) or not _same(_rect(a), r)
            for a, r in zip(targets, link.rects, strict=True)
        ):
            result.skipped.append(
                f'page {link.page}: the link "{link.text or link.target}" was not found '
                "in the tagged file; its description was not written"
            )
            continue
        own_words = link.readable and said == link.text
        for annot in targets:
            annot.Contents = pikepdf.String(said)
            tag, content = tags.get(annot.objgen, (None, False))
            if tag is None:
                continue
            if own_words and content:
                if "/Alt" in tag:
                    del tag["/Alt"]
            else:
                tag.Alt = pikepdf.String(said)
        counts[
            "reviewer"
            if reviewed
            else "words"
            if own_words
            else "none"
            if not link.readable and said != link.original
            else "own"
        ] += 1
    for (page, _), text in given.items():
        result.skipped.append(
            f'page {page}: no link for the description "{text}"; it was not written'
        )
    for key, line in (
        ("reviewer", "{} described by the reviewer"),
        ("words", "{} described by their own words on the page"),
        ("own", "{} kept the original's description"),
        (
            "none",
            "{} without readable words, described only by where they lead",
        ),
    ):
        if counts[key]:
            result.lines.append(line.format(count(counts[key], "link")))
    return result


def _same(a: list[float] | None, b: list[float]) -> bool:
    return a is not None and all(abs(x - y) < 0.5 for x, y in zip(a, b, strict=True))


def links_problem(links: object, pages: int) -> str | None:
    """Why a reviewed document's `links` is not valid, or None."""
    if not isinstance(links, list):
        return "'links' must be a list"
    seen = set()
    for i, c in enumerate(links):
        if not isinstance(c, dict):
            return f"link {nr(i)} is not an object"
        page, index, text = c.get("page"), c.get("index"), c.get("text")
        if type(page) is not int or not 1 <= page <= pages:
            return f"link {nr(i)}: page {page!r} is not in 1..{pages}"
        if type(index) is not int or index < 0:
            return f"link {nr(i)}: index must be 0 or more"
        if not isinstance(text, str) or not text.strip() or len(text) > MAX_LINK_TEXT:
            return f"link {nr(i)}: text must be 1 to {MAX_LINK_TEXT} characters"
        if (page, index) in seen:
            return f"link {nr(i)}: page {page}, index {index} is given twice"
        seen.add((page, index))
    return None
