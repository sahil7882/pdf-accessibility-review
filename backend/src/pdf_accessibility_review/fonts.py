"""Font report: font problems that tagging cannot fix, in plain words, before the review starts.

PDF/UA-1's font rules (ISO 14289-1 clause 7.21) are about the font data in the file, not the
structure tree, so no amount of tagging fixes them, and embedding substitute fonts would change
how the page looks. What we can do is find them up front, say what each means for a reader
and what the author can do, and never imply that the export will pass when it won't.

The source of truth is veraPDF run on the *original* file, filtered to clause 7.21: its checks are
per glyph and per use (e.g. a font that has a ToUnicode map but lacks entries for 11 of its glyphs,
or a font used only in a form field's appearance), which a re-implementation would miss. The
contexts it returns name the font, page and kind of content; pikepdf adds what the font is.

Usage: python -m pdf_accessibility_review fonts INPUT.pdf [--json]
"""

from __future__ import annotations

import base64
import io
import re
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pikepdf

from pdf_accessibility_review import logs
from pdf_accessibility_review.pdfium_guard import one_at_a_time
from pdf_accessibility_review.verapdf import RuleResult, validate
from pdf_accessibility_review.wording import count

log = logs.get("fonts")

STANDARD_14 = {
    "Times-Roman",
    "Times-Bold",
    "Times-Italic",
    "Times-BoldItalic",
    "Helvetica",
    "Helvetica-Bold",
    "Helvetica-Oblique",
    "Helvetica-BoldOblique",
    "Courier",
    "Courier-Bold",
    "Courier-Oblique",
    "Courier-BoldOblique",
    "Symbol",
    "ZapfDingbats",
}

# Problem kinds, from most to least harmful for a reader.
UNICODE = "unicode"  # 7.21.7: characters with no Unicode meaning
NOT_EMBEDDED = "not_embedded"  # 7.21.4.1-1
FONT_DATA = "font_data"  # other 7.21 rules: inconsistent or incomplete font data
AUTO_FIXED = "auto_fixed"  # fixed by our finalize step at export

# Rules the finalize step fixes without changing the page (see finalize.py).
AUTO_FIXED_RULES = {"7.21.4.2-2": "the incomplete CIDSet is removed at export"}

SEVERITY = {
    UNICODE: "blocks reading",
    NOT_EMBEDDED: "fails PDF/UA",
    FONT_DATA: "fails PDF/UA",
    AUTO_FIXED: "fixed at export",
}

TITLE = {
    UNICODE: "Characters a screen reader cannot read",
    NOT_EMBEDDED: "Font not embedded in the file",
    FONT_DATA: "Damaged or inconsistent font data",
    AUTO_FIXED: "Font data fixed automatically at export",
}

EXPLAIN = {
    UNICODE: (
        "Some characters drawn with these fonts have no Unicode meaning in the file. A screen "
        "reader will skip them or read them wrongly, and copy, search and reflow fail on them "
        "too. Tags cannot repair this."
    ),
    NOT_EMBEDDED: (
        "The font is not stored in the file, so each viewer substitutes its own. PDF/UA requires "
        "every visible font to be embedded. The text itself can still be read aloud."
    ),
    FONT_DATA: (
        "The font is embedded, but its data is incomplete or contradicts itself. Viewers usually "
        "cope, but PDF/UA validation fails."
    ),
    AUTO_FIXED: (
        "An optional part of the font data is incomplete. The export removes it; the page does "
        "not change."
    ),
}

ACTION = {
    UNICODE: (
        "Best: re-export the PDF from the source document with current software (fonts that "
        "come with a full Unicode map). Otherwise, give each character the text it stands "
        "for: the export adds it to the font's Unicode map, so screen readers, copy and "
        "search get that text and this PDF/UA rule passes. The page does not change."
    ),
    NOT_EMBEDDED: (
        "Re-export from the source with font embedding on (Word: File > Options > Save > Embed "
        "fonts in the file, or Save As PDF with 'PDF/A compliant'; LaTeX: embed the base-14 "
        "fonts). This tool does not embed substitute fonts, because that would change how the "
        "page looks."
    ),
    FONT_DATA: "Re-export from the source document; the producing software wrote faulty font data.",
    AUTO_FIXED: "Nothing to do.",
}

_PAGE = re.compile(r"/pages\[(\d+)\]")
_FONT = re.compile(r"/font\[\d+\]\(([^)]*)\)")
_GLYPH = re.compile(r"/usedGlyphs\[\d+\]\((\S+) \S+ (\d+)")


def kind_of(rule: str) -> str:
    if rule in AUTO_FIXED_RULES:
        return AUTO_FIXED
    if rule.startswith("7.21.7-"):
        return UNICODE
    if rule == "7.21.4.1-1":
        return NOT_EMBEDDED
    return FONT_DATA


@dataclass
class Location:
    font: str
    page: int | None  # 1-based
    form_field: (
        bool  # inside an annotation/form-field appearance rather than page content
    )
    glyph_code: int | None


def parse_context(context: str) -> Location:
    """Read font, page and kind of content from a veraPDF check context."""
    page = _PAGE.search(context)
    fonts = _FONT.findall(context)
    glyph = _GLYPH.search(context)
    if fonts:
        font = fonts[
            0
        ]  # the font used by the operator (a Type0's descendant is the same face)
    elif glyph:
        font = glyph.group(1)
    else:
        font = "(unknown font)"
    return Location(
        font=font,
        page=int(page.group(1)) + 1 if page else None,
        form_field="/annots[" in context,
        glyph_code=int(glyph.group(2)) if glyph else None,
    )


@dataclass
class FontInfo:
    name: str
    subtype: str  # Type1, TrueType, Type0/CIDFontType2, Type3, ...
    embedded: bool
    subset: bool
    has_to_unicode: bool
    standard_14: bool

    def describe(self) -> str:
        bits = [self.subtype]
        if self.standard_14:
            bits.append(
                "one of the 14 standard PDF fonts that older tools did not embed"
            )
        bits.append(
            ("subset " if self.subset else "") + "embedded"
            if self.embedded
            else "not embedded"
        )
        return ", ".join(bits)


@dataclass
class FontProblem:
    kind: str
    severity: str
    title: str
    fonts: list[str]  # font names as in the file (subset prefix included)
    font_info: dict[str, str]  # font name -> what it is
    rules: list[str]
    details: dict[str, str]  # rule -> veraPDF's technical description
    pages: list[int]
    where: str  # "page content", "form fields", or both
    occurrences: (
        int  # failed checks veraPDF listed (a lower bound if the report is truncated)
    )
    glyphs: int  # distinct (font, glyph code) pairs affected; UNICODE only
    explanation: str
    action: str


@dataclass
class Character:
    """One character (a font's character code) with no Unicode meaning, drawn in page content.
    A reviewer can give it the text it stands for; see `unicode_map`."""

    font: str  # font name as in the file
    code: int  # the character code in that font
    pages: list[int]  # 1-based
    uses: int  # failed checks veraPDF listed for it (a lower bound if truncated)
    image: str | None = None  # data:image/png URL of the glyph drawn on its own
    blank: bool = (
        False  # it was drawn, and nothing is visible (no image alone: not drawn)
    )
    fixable: bool = (
        True  # False when its font's character codes can't be addressed safely
    )
    reason: str | None = None  # why not, in plain words


@dataclass
class FontReport:
    pdf: str
    problems: list[FontProblem] = field(default_factory=list)
    fonts: list[FontInfo] = field(default_factory=list)
    characters: list[Character] = field(default_factory=list)
    vera_rules: dict[str, int] = field(
        default_factory=dict
    )  # 7.21 rule -> failed checks
    truncated: bool = False  # veraPDF listed fewer contexts than it counted

    @property
    def blocking(self) -> list[FontProblem]:
        """Problems the export cannot fix: the result will not pass PDF/UA-1."""
        return [p for p in self.problems if p.kind != AUTO_FIXED]

    @property
    def expected_rules(self) -> set[str]:
        """Font rules veraPDF will still fail on the exported file."""
        return {r for r in self.vera_rules if r not in AUTO_FIXED_RULES}

    def to_dict(self) -> dict:
        d = asdict(self)
        d["expected_rules"] = sorted(self.expected_rules)
        return d

    def to_text(self) -> str:
        if not self.problems:
            return "Fonts: no problems found (veraPDF PDF/UA-1 font rules)."
        n = len(self.blocking)
        head = (
            f"Fonts: {count(n, 'problem')} that tagging cannot fix. The exported file will not "
            "pass PDF/UA-1 until the source is re-exported."
            if n
            else "Fonts: only problems that the export fixes automatically."
        )
        lines = [head]
        for p in self.problems:
            pages = ", ".join(map(str, p.pages)) if p.pages else "unknown"
            affected = (
                count(p.glyphs, "character")
                if p.kind == UNICODE
                else count(p.occurrences, "use")
            )
            lines += ["", f"[{p.severity}] {p.title}"]
            faces: dict[str, list[str]] = defaultdict(
                list
            )  # one line per face, not per subset
            for f in p.fonts:
                faces[_base_name(f)].append(f)
            for face, names in faces.items():
                subsets = f" ({len(names)} subsets)" if len(names) > 1 else ""
                lines.append(f"  - {face}{subsets}: {p.font_info[names[0]]}")
            lines += [
                f"  Where: pages {pages}, {p.where}; {affected}.",
                f"  {p.explanation}",
                f"  What to do: {p.action}",
                "  Detail: "
                + "; ".join(
                    f"{r} {_first_sentence(d)[:160]}" for r, d in p.details.items()
                ),
            ]
        if self.truncated:
            lines.append(
                "\n(veraPDF listed only part of the failures; counts are lower bounds.)"
            )
        return "\n".join(lines)


def _first_sentence(text: str) -> str:
    return text.split(". ")[0].rstrip(".")


def _base_name(name: str) -> str:
    return name.split("+", 1)[1] if re.match(r"^[A-Z]{6}\+", name) else name


def font_dicts(
    pdf: pikepdf.Pdf, as_verapdf: bool = False
) -> dict[str, list[pikepdf.Dictionary]]:
    """Font name -> every font dictionary with that name, reachable from pages, form XObjects and
    annotation appearances. Two dictionaries can share a name (the same face loaded twice).

    With `as_verapdf`, also listed under the names veraPDF gives them in its check contexts: a
    Type0 font under its descendant font's name, and a font without a name under "null"."""
    out: dict[str, list[pikepdf.Dictionary]] = defaultdict(list)
    seen: set[tuple[int, int]] = set()

    def put(name: str, f: pikepdf.Dictionary) -> None:
        if not any(
            f.is_indirect and g.is_indirect and f.objgen == g.objgen for g in out[name]
        ):
            out[name].append(f)

    def add(f: pikepdf.Dictionary) -> None:
        if "/BaseFont" not in f:
            put("(unnamed)", f)
            if as_verapdf:
                put("null", f)
            return
        put(str(f.BaseFont)[1:], f)
        if as_verapdf and f.get("/Subtype") == "/Type0":
            for d in f.get("/DescendantFonts") or []:
                if isinstance(d, pikepdf.Dictionary) and "/BaseFont" in d:
                    put(str(d.BaseFont)[1:], f)

    def walk_resources(res) -> None:
        if not isinstance(res, pikepdf.Dictionary):
            return
        for f in (res.get("/Font") or {}).values():
            if isinstance(f, pikepdf.Dictionary):
                add(f)
        for x in (res.get("/XObject") or {}).values():
            if not isinstance(x, pikepdf.Stream) or x.get("/Subtype") != "/Form":
                continue
            key = x.objgen
            if key != (0, 0) and key in seen:
                continue
            seen.add(key)
            walk_resources(x.get("/Resources"))

    def walk_appearance(ap) -> None:
        if isinstance(ap, pikepdf.Stream):
            if ap.objgen == (0, 0) or ap.objgen not in seen:
                seen.add(ap.objgen)
                walk_resources(ap.get("/Resources"))
        elif isinstance(ap, pikepdf.Dictionary):  # appearance states
            for v in ap.values():
                walk_appearance(v)

    for page in pdf.pages:
        walk_resources(page.obj.get("/Resources"))
        for annot in page.obj.get("/Annots") or []:
            ap = annot.get("/AP") if isinstance(annot, pikepdf.Dictionary) else None
            if ap is not None:
                for v in ap.values():
                    walk_appearance(v)
    return dict(out)


def code_width(font: pikepdf.Dictionary) -> int | None:
    """Bytes per character code: 1 for simple fonts, 2 for Type0 fonts with an Identity
    encoding, None for other Type0 encodings (codes of varying width that this tool does not
    address)."""
    if font.get("/Subtype") != "/Type0":
        return 1
    if font.get("/Encoding") in ("/Identity-H", "/Identity-V"):
        return 2
    return None


def inventory(pdf_path: Path) -> list[FontInfo]:
    """Every font dictionary reachable from pages, form XObjects and annotation appearances."""

    def font_info(f: pikepdf.Dictionary) -> FontInfo:
        name = str(f.get("/BaseFont", "/(unnamed)"))[1:]
        subtype = str(f.get("/Subtype", "/?"))[1:]
        desc_font = f
        if subtype == "Type0" and "/DescendantFonts" in f:
            desc_font = f.DescendantFonts[0]
            subtype += "/" + str(desc_font.get("/Subtype", "/?"))[1:]
        fd = desc_font.get("/FontDescriptor")
        embedded = subtype == "Type3" or (
            fd is not None
            and any(k in fd for k in ("/FontFile", "/FontFile2", "/FontFile3"))
        )
        return FontInfo(
            name=name,
            subtype=subtype,
            embedded=embedded,
            subset=bool(re.match(r"^[A-Z]{6}\+", name)),
            has_to_unicode="/ToUnicode" in f,
            standard_14=_base_name(name) in STANDARD_14,
        )

    with pikepdf.open(pdf_path) as pdf:
        infos = [font_info(fs[0]) for fs in font_dicts(pdf).values()]
    return sorted(infos, key=lambda f: f.name)


def build_report(
    pdf_path: Path, rule_results: list[RuleResult], fonts: list[FontInfo]
) -> FontReport:
    """Group veraPDF's 7.21 failures by problem kind; one problem lists every font it affects."""
    by_name = {f.name: f for f in fonts}
    report = FontReport(pdf=str(pdf_path), fonts=fonts)
    groups: dict[str, dict] = defaultdict(
        lambda: {
            "fonts": set(),
            "details": {},
            "pages": set(),
            "field": False,
            "content": False,
            "n": 0,
            "glyphs": set(),
        }
    )
    chars: dict[tuple[str, int], Character] = {}
    for r in rule_results:
        if not r.clause.startswith("7.21"):
            continue
        report.vera_rules[r.rule] = r.failed_checks
        report.truncated |= len(r.contexts) < r.failed_checks
        g = groups[kind_of(r.rule)]
        g["details"][r.rule] = r.description
        for loc in [parse_context(c) for c in r.contexts]:
            g["fonts"].add(loc.font)
            if loc.page:
                g["pages"].add(loc.page)
            g["field" if loc.form_field else "content"] = True
            g["n"] += 1
            if loc.glyph_code is not None:
                g["glyphs"].add((loc.font, loc.glyph_code))
                if kind_of(r.rule) == UNICODE and not loc.form_field:
                    # Form-field drawings are read by the field's name and value instead.
                    c = chars.setdefault(
                        (loc.font, loc.glyph_code),
                        Character(font=loc.font, code=loc.glyph_code, pages=[], uses=0),
                    )
                    c.uses += 1
                    if loc.page and loc.page not in c.pages:
                        c.pages.append(loc.page)
        if not r.contexts:
            g["fonts"].add("(unknown font)")
    report.characters = sorted(chars.values(), key=lambda c: (c.font, c.code))
    for c in report.characters:
        c.pages.sort()
    for kind in (UNICODE, NOT_EMBEDDED, FONT_DATA, AUTO_FIXED):
        if kind not in groups:
            continue
        g = groups[kind]
        severity, explanation, action = SEVERITY[kind], EXPLAIN[kind], ACTION[kind]
        if kind == UNICODE and not g["content"]:
            # Only inside form-field appearances (e.g. a checkbox tick): screen readers read
            # fields by their name and value, not their drawing, so reading isn't blocked.
            severity = SEVERITY[NOT_EMBEDDED]
            explanation = (
                "Some characters in the drawing of a form field (e.g. a checkbox tick) have no "
                "Unicode meaning. Screen readers read fields by their name and value, so reading "
                "is not affected, but PDF/UA validation fails."
            )
            action = (
                "Nothing is needed for reading. To pass PDF/UA, re-export the form from its "
                "source with current software."
            )
        if kind == AUTO_FIXED:
            fixes = "; ".join(AUTO_FIXED_RULES[r] for r in sorted(g["details"]))
            explanation += f" ({fixes})"
        names = sorted(g["fonts"], key=lambda f: (_base_name(f), f))
        report.problems.append(
            FontProblem(
                kind=kind,
                severity=severity,
                title=TITLE[kind],
                fonts=names,
                font_info={
                    f: by_name[f].describe() if f in by_name else "details unavailable"
                    for f in names
                },
                rules=sorted(g["details"]),
                details=dict(sorted(g["details"].items())),
                pages=sorted(g["pages"]),
                where=" and ".join(
                    w
                    for w, on in (
                        ("page content", g["content"]),
                        ("form fields", g["field"]),
                    )
                    if on
                )
                or "unknown",
                occurrences=g["n"],
                glyphs=len(g["glyphs"]),
                explanation=explanation,
                action=action,
            )
        )
    return report


MAX_IMAGES = 500  # glyph pictures per report; the rest are listed without one


def describe_characters(pdf_path: Path, characters: list[Character]) -> None:
    """Draw each character on its own (so the reviewer sees what it is) and mark the ones whose
    font can't be addressed safely."""
    import pypdfium2 as pdfium

    with pikepdf.open(pdf_path) as pdf:
        fonts = font_dicts(pdf, as_verapdf=True)
        for i, c in enumerate(characters):
            found = fonts.get(c.font)
            if not found:
                c.fixable, c.reason = False, "its font was not found in the file"
                continue
            if c.font == "null" and len(found) > 1:
                c.fixable = False
                c.reason = (
                    "several fonts in the file have no name, so its font is unclear"
                )
                continue
            width = code_width(found[0])
            if width is None or any(code_width(f) != width for f in found):
                c.fixable = False
                c.reason = (
                    "its font uses a character encoding this tool does not change"
                )
                continue
            if c.code >= 256**width:
                c.fixable, c.reason = False, "its character code does not fit its font"
                continue
            if i < MAX_IMAGES:
                try:
                    c.image = glyph_image(pdfium, found[0], c.code, width)
                except Exception:  # an odd font: the reviewer can look at the page
                    log.exception("character %d could not be drawn", c.code)
                else:
                    c.blank = c.image is None


def draw_missing(pdf_path: Path, report: dict) -> bool:
    """Describe the characters of a stored report made before the app did, in place. Returns
    whether there were any."""
    characters = report.get("characters") or []
    if all("blank" in c for c in characters):
        return False
    described = [Character(**c) for c in characters]
    describe_characters(pdf_path, described)
    report["characters"] = [asdict(c) for c in described]
    return True


@one_at_a_time
def glyph_image(pdfium, font: pikepdf.Dictionary, code: int, width: int) -> str | None:
    """The glyph drawn alone, large, black on white, as a PNG data URL (None if it draws
    nothing)."""
    from PIL import ImageChops, ImageOps

    one = pikepdf.new()
    one.add_blank_page(page_size=(160, 120))
    page = one.pages[0]
    page.Resources = pikepdf.Dictionary(
        Font=pikepdf.Dictionary(F1=one.copy_foreign(font))
    )
    page.Contents = one.make_stream(
        b"BT /F1 72 Tf 40 30 Td <" + f"{code:0{2 * width}X}".encode() + b"> Tj ET"
    )
    buf = io.BytesIO()
    one.save(buf)
    doc = pdfium.PdfDocument(buf.getvalue())
    try:
        image = doc[0].render(scale=1).to_pil().convert("L")
    finally:
        doc.close()
    box = ImageChops.invert(image).getbbox()
    if box is None:
        return None
    crop = ImageOps.expand(image.crop(box), border=6, fill=255)
    out = io.BytesIO()
    crop.save(out, format="PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def font_report(pdf_path: Path) -> FontReport:
    """Run veraPDF on the (original) file and build the font report."""
    report = build_report(pdf_path, validate(pdf_path), inventory(pdf_path))
    describe_characters(pdf_path, report.characters)
    return report
