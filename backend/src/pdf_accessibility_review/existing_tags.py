"""What an already-tagged PDF brings: how much of it is tagged, what, and by which program.

Most PDFs found on the web are already tagged (Word, Acrobat, Google Docs, InDesign export tags),
with very uneven quality. Before reviewing, the person chooses: tag it again from scratch, repair
the existing tags, or keep them and only finalize. This report is what they decide from.

- **Coverage:** the share of the page text that sits in marked content the structure tree points
  to ("tagged"), in Artifacts (decoration, deliberately skipped), or in neither ("untagged": a
  screen reader may skip or misplace it). Counted in characters, per page, with pdfium's
  marked-content marks; content inside form XObjects is counted with its enclosing marks.
- **Structure:** element counts by standard type (custom types resolved through the RoleMap),
  figures without alt text, headings, tables, lists.
- **Source:** the producing programs from the document info and XMP. They name what made the
  file, which is usually, but not always, what tagged it.

Usage: python -m pdf_accessibility_review tags IN.pdf [--json]
"""

from __future__ import annotations

import ctypes
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pikepdf

from pdf_accessibility_review.pdfium_guard import one_at_a_time
from pdf_accessibility_review.wording import count

# What the reviewer chose for an already-tagged original: tag it again from the reviewed
# elements (proposed by the layout model, "retag", or taken from its own tags, "repair"), or keep
# its own structure and only finalize ("keep"). None (in the contract) = not decided.
TAGS_CHOICES = ("retag", "repair", "keep")
# Where the reviewed elements came from: the layout model, or the original's own tags.
ELEMENT_SOURCES = ("detected", "tags")

# Standard structure types worth counting separately; anything else is summed under its own name.
HEADINGS = {"H", "H1", "H2", "H3", "H4", "H5", "H6"}
MAX_ELEMENTS = 500_000  # a guard against cyclic or absurd trees


@dataclass
class Coverage:
    tagged: int = 0  # characters in marked content the structure tree references
    artifact: int = 0  # characters marked as Artifact
    untagged: int = 0  # characters in neither (or marked content no element references)

    @property
    def total(self) -> int:
        return self.tagged + self.artifact + self.untagged

    def percent(self, part: int) -> float:
        return round(100 * part / self.total, 1) if self.total else 0.0


@dataclass
class ExistingTags:
    tagged: bool  # has a structure tree with at least one element
    marked: bool  # /MarkInfo /Marked true
    claims_pdfua: str | None  # pdfuaid:part in XMP, e.g. "1"
    creator: str | None  # the authoring program (Info /Creator or xmp:CreatorTool)
    producer: str | None  # the PDF writer (Info /Producer or pdf:Producer)
    pages: int
    coverage: Coverage = field(default_factory=Coverage)
    elements: int = 0
    types: dict[str, int] = field(default_factory=dict)  # standard type -> count
    headings: int = 0
    figures: int = 0
    figures_without_alt: int = 0
    tables: int = 0
    lists: int = 0
    custom_types: list[str] = field(default_factory=list)  # role-mapped names, sorted
    truncated: bool = False  # stopped counting at MAX_ELEMENTS
    # veraPDF PDF/UA-1 on the original, {rule: description}; filled by the caller (the worker
    # already runs veraPDF for the font report), None when not checked.
    ua1_failed: dict[str, str] | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        c = self.coverage
        d["coverage"] = {
            **asdict(c),
            "tagged_percent": c.percent(c.tagged),
            "artifact_percent": c.percent(c.artifact),
            "untagged_percent": c.percent(c.untagged),
        }
        return d

    def to_text(self) -> str:
        if not self.tagged:
            return "Not tagged: no structure tree."
        c = self.coverage
        lines = [
            (
                f"Tagged: {c.percent(c.tagged)}% of the text is in tags, "
                f"{c.percent(c.artifact)}% marked as decoration, "
                f"{c.percent(c.untagged)}% in neither."
            ),
            f"Made with: {self.creator or 'unknown'}; PDF by: {self.producer or 'unknown'}.",
            (
                f"Structure: {self.elements} elements, {self.headings} headings, "
                f"{self.tables} tables, {self.lists} lists, {self.figures} figures "
                f"({self.figures_without_alt} without alt text)."
            ),
        ]
        if c.total and not c.tagged:
            lines.append("The tags are not connected to any text on the pages.")
        if self.claims_pdfua:
            lines.append(f"Claims PDF/UA-{self.claims_pdfua}.")
        if self.custom_types:
            lines.append("Custom types: " + ", ".join(self.custom_types))
        if self.ua1_failed is not None:
            lines.append(
                "veraPDF PDF/UA-1 on the original: "
                + (
                    "machine checks passed"
                    if not self.ua1_failed
                    else f"{count(len(self.ua1_failed), 'rule')} failed"
                )
            )
        return "\n".join(lines)


def existing_tags(pdf_path: Path) -> ExistingTags:
    with pikepdf.open(pdf_path) as pdf:
        root = pdf.Root
        mark_info = root.get("/MarkInfo")
        marked = bool(mark_info is not None and mark_info.get("/Marked", False))
        info = pdf.docinfo
        with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
            creator = _text(info.get("/Creator")) or _text(meta.get("xmp:CreatorTool"))
            producer = _text(info.get("/Producer")) or _text(meta.get("pdf:Producer"))
            claims = _text(meta.get("pdfuaid:part"))
        report = ExistingTags(
            tagged=False,
            marked=marked,
            claims_pdfua=claims,
            creator=creator,
            producer=producer,
            pages=len(pdf.pages),
        )
        tree = root.get("/StructTreeRoot")
        if isinstance(tree, pikepdf.Dictionary):
            _count_structure(tree, report)
        report.tagged = report.elements > 0
    if report.tagged:
        report.coverage = _coverage(pdf_path)
    return report


def _text(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _count_structure(tree: pikepdf.Dictionary, report: ExistingTags) -> None:
    role_map = tree.get("/RoleMap")
    roles: dict[str, str] = {}
    if isinstance(role_map, pikepdf.Dictionary):
        roles = {
            str(k)[1:]: str(v)[1:]
            for k, v in role_map.items()
            if isinstance(v, pikepdf.Name)
        }
    types: Counter[str] = Counter()
    custom: set[str] = set()
    seen: set[tuple[int, int]] = set()
    stack = [tree.get("/K")]
    while stack:
        node = stack.pop()
        if node is None:
            continue
        if isinstance(node, pikepdf.Array):
            stack.extend(reversed(list(node)))
            continue
        if not isinstance(node, pikepdf.Dictionary) or "/S" not in node:
            continue  # marked-content or object references: leaves
        if node.is_indirect:
            if node.objgen in seen:
                continue
            seen.add(node.objgen)
        if report.elements >= MAX_ELEMENTS:
            report.truncated = True
            break
        raw = str(node.S)[1:]
        kind = _standard(raw, roles)
        if kind != raw:
            custom.add(raw)
        report.elements += 1
        types[kind] += 1
        if kind == "Figure":
            report.figures += 1
            if not _text(node.get("/Alt")) and not _text(node.get("/ActualText")):
                report.figures_without_alt += 1
        stack.append(node.get("/K"))
    report.types = dict(types.most_common())
    report.headings = sum(types[h] for h in HEADINGS)
    report.tables = types["Table"]
    report.lists = types["L"]
    report.custom_types = sorted(custom)


def _standard(name: str, roles: dict[str, str]) -> str:
    """Follow the RoleMap to a standard type (a few hops at most; stop on cycles)."""
    seen = {name}
    while name in roles and roles[name] not in seen:
        name = roles[name]
        seen.add(name)
    return name


@one_at_a_time
def _coverage(pdf_path: Path) -> Coverage:
    import pypdfium2 as pdfium
    from pypdfium2 import raw

    cov = Coverage()
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        for page in doc:
            referenced = _referenced_mcids(page, raw)
            textpage = page.get_textpage()
            for i in range(raw.FPDFPage_CountObjects(page.raw)):
                _count_object(
                    raw.FPDFPage_GetObject(page.raw, i),
                    textpage,
                    referenced,
                    None,
                    cov,
                    raw,
                )
            textpage.close()
            page.close()
    finally:
        doc.close()
    return cov


def _referenced_mcids(page, raw) -> set[int]:
    """MCIDs on this page that some structure element points to (pdfium's page structure tree)."""
    found: set[int] = set()
    tree = raw.FPDF_StructTree_GetForPage(page.raw)
    if not tree:
        return found
    try:
        stack = [
            raw.FPDF_StructTree_GetChildAtIndex(tree, i)
            for i in range(raw.FPDF_StructTree_CountChildren(tree))
        ]
        while stack:
            el = stack.pop()
            if not el:
                continue
            for i in range(raw.FPDF_StructElement_GetMarkedContentIdCount(el)):
                mcid = raw.FPDF_StructElement_GetMarkedContentIdAtIndex(el, i)
                if mcid >= 0:
                    found.add(mcid)
            for i in range(raw.FPDF_StructElement_CountChildren(el)):
                stack.append(raw.FPDF_StructElement_GetChildAtIndex(el, i))
    finally:
        raw.FPDF_StructTree_Close(tree)
    return found


def _count_object(
    obj, textpage, referenced: set[int], inherited, cov: Coverage, raw
) -> None:
    state = _mark_state(obj, referenced, raw) or inherited
    kind = raw.FPDFPageObj_GetType(obj)
    if kind == raw.FPDF_PAGEOBJ_FORM:
        for i in range(raw.FPDFFormObj_CountObjects(obj)):
            _count_object(
                raw.FPDFFormObj_GetObject(obj, i), textpage, referenced, state, cov, raw
            )
        return
    if kind != raw.FPDF_PAGEOBJ_TEXT:
        return
    n = raw.FPDFTextObj_GetText(
        obj, textpage.raw, None, 0
    )  # bytes incl. the terminator
    chars = sum(1 for ch in _obj_text(obj, textpage, n, raw) if not ch.isspace())
    if state == "artifact":
        cov.artifact += chars
    elif state == "tagged":
        cov.tagged += chars
    else:
        cov.untagged += chars


def _obj_text(obj, textpage, n: int, raw) -> str:
    if n <= 2:
        return ""
    buf = ctypes.create_string_buffer(n)
    raw.FPDFTextObj_GetText(
        obj, textpage.raw, ctypes.cast(buf, ctypes.POINTER(ctypes.c_ushort)), n
    )
    return buf.raw[: n - 2].decode("utf-16-le", errors="replace")


def _mark_state(obj, referenced: set[int], raw) -> str | None:
    """'artifact', 'tagged', 'untagged' (marked content no element uses) or None (no marks)."""
    state = None
    for i in range(raw.FPDFPageObj_CountMarks(obj)):
        mark = raw.FPDFPageObj_GetMark(obj, i)
        name = _mark_name(mark, raw)
        if name == "Artifact":
            return "artifact"
        value = ctypes.c_int()
        if raw.FPDFPageObjMark_GetParamIntValue(mark, b"MCID", ctypes.byref(value)):
            state = "tagged" if value.value in referenced else "untagged"
    return state


def _mark_name(mark, raw) -> str:
    size = ctypes.c_ulong()
    if (
        not raw.FPDFPageObjMark_GetName(mark, None, 0, ctypes.byref(size))
        or size.value <= 2
    ):
        return ""
    buf = ctypes.create_string_buffer(size.value)
    wide = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ushort))
    raw.FPDFPageObjMark_GetName(mark, wide, size.value, ctypes.byref(size))
    return buf.raw[: size.value - 2].decode("utf-16-le", errors="replace")
