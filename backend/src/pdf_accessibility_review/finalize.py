"""Finalize a tagged PDF: merge multi-page parts, then add the document-level PDF/UA-1 entries
that Accessure's free tier leaves out.

- empty header cells the reviewer gave a header text get it as /Alt on their TH; see
  `header_texts`
- tables and lists broken across pages become one structure element each, when the writer
  left a continuation map (OUT.pdf.map.json); see `continuations`
- paragraphs and tables the reviewer put in a list item move into that item; see `list_blocks`
- list items the reviewer put at a deeper level move into a list inside the item before them;
  see `lists`
- paragraphs and figures with a role get its tag: Caption (inside its Table), Note, BlockQuote,
  Code, Formula; and lists that are tables of contents become TOC; see `semantic_tags`
- the cells of complex tables are linked to their header cells (Headers and IDs); see
  `table_headers`
- /Lang on the catalog
- /ViewerPreferences /DisplayDocTitle true
- document title in Info and XMP dc:title
- XMP pdfuaid:part = 1 (the PDF/UA identification)
- links are described by their visible words, or the reviewer's description, instead of their
  address; see `links`
- /Tabs /S on pages with annotations (7.18.3-1)
- remove /CIDSet from font descriptors (7.21.4.2-2; optional in PDF/UA, often incomplete)
- put back the original's replacement texts (ActualText) that re-tagging dropped; see
  `actualtext`
- write the text a reviewer gave characters with no Unicode meaning into their fonts' ToUnicode
  maps; see `unicode_map` (the one change to extracted text, made on purpose)
- the reviewer's attestation in XMP (`pdfreview:`): counts of what a person checked, and what
  went out unresolved, with a statement that it is a record of review, not a conformance claim.
  In files that claim PDF/A, `pdfuaid` and `pdfreview` also get the extension schema
  descriptions PDF/A requires for properties outside its own schemas; see `xmp_extension`.

None of these change rendered pixels, and only the reviewer's character texts change extracted
text.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

from pdf_accessibility_review.actualtext import restore_actual_text
from pdf_accessibility_review.continuations import merge_continuations, pair_parts
from pdf_accessibility_review.form_fields import (
    FormReport,
    find_hosts,
    write_fields,
)
from pdf_accessibility_review.header_texts import apply_header_texts
from pdf_accessibility_review.language_tags import apply_languages, find_languages
from pdf_accessibility_review.links import read_links, write_links
from pdf_accessibility_review.list_blocks import attach_blocks, find_targets
from pdf_accessibility_review.lists import nest_lists
from pdf_accessibility_review.outlines import write_outlines
from pdf_accessibility_review.semantic_tags import apply_roles, find_roles
from pdf_accessibility_review.table_headers import link_headers
from pdf_accessibility_review.unicode_map import add_unicode
from pdf_accessibility_review.wording import count
from pdf_accessibility_review.xmp_extension import PDFUAID, describe, review_schema

PDFUAID_NS = "http://www.aiim.org/pdfua/ns/id/"
REVIEW_NS = "https://github.com/sahil7882/pdf-accessibility-review/ns/review/1.0/"
REVIEW_FIELDS = {  # attestation key -> XMP property
    "elements": "Elements",
    "checked": "CheckedElements",
    "figures_without_alt": "FiguresWithoutAlt",
    "tables_without_headers": "TablesWithoutHeaders",
    "formulas_model_unchecked": "FormulasReadByModelUnchecked",
    "formulas_left_out": "FormulasLeftOut",
    "figures_decorative": "FiguresDecorative",
    "characters_given_text": "CharactersGivenText",
    "empty_header_cells": "EmptyHeaderCells",
    "recognised_lines": "RecognisedLines",
    "recognised_unchecked": "RecognisedLinesUnchecked",
}


def tool_name() -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return f"PDF Accessibility Review {version('pdf-accessibility-review')}"
    except PackageNotFoundError:
        return "PDF Accessibility Review"


def read_attestation(pdf_path: Path) -> dict[str, str] | None:
    """The attestation in a PDF's XMP, keyed by property name (Elements, CheckedElements, ...,
    Statement), or None. Read by full namespace, so it works without registering the prefix."""
    with pikepdf.open(pdf_path) as pdf:
        meta = pdf.open_metadata()
        found = {}
        for prop in [*REVIEW_FIELDS.values(), "Tool", "Edits", "Statement"]:
            try:
                found[prop] = str(meta[f"{{{REVIEW_NS}}}{prop}"])
            except KeyError:
                continue
    return found or None


def attestation_statement(review: dict) -> str:
    """One sentence a person can read in any metadata viewer. Counts only: never "compliant" or
    "accessible"."""
    checked = f"{review['checked']} of {review['elements']} elements"
    parts = [f"Tag structure reviewed in {tool_name()}: the reviewer checked {checked}"]
    if review.get("figures_without_alt"):
        parts.append(
            f"{count(review['figures_without_alt'], 'figure')} had no alt text"
        )
    if review.get("tables_without_headers"):
        parts.append(
            f"{count(review['tables_without_headers'], 'table')} had no header cells"
        )
    if review.get("empty_header_cells"):
        parts.append(
            f"{count(review['empty_header_cells'], 'header cell was', 'header cells were')} left empty, with no header text"
        )
    if review.get("formulas_model_unchecked"):
        parts.append(
            f"{count(review['formulas_model_unchecked'], 'formula')} had alt text read by a model "
            "that no person checked"
        )
    if review.get("formulas_left_out"):
        parts.append(
            f"{count(review['formulas_left_out'], 'unreadable formula was', 'unreadable formulas were')} left out as decoration"
        )
    if review.get("figures_decorative"):
        parts.append(
            f"{count(review['figures_decorative'], 'image was', 'images were')} marked as decorative by the reviewer"
        )
    if review.get("recognised_lines"):
        parts.append(
            f"the text of scanned pages was read by a model: {review['recognised_unchecked']} of "
            f"{count(review['recognised_lines'], 'line')} not checked by a person"
        )
    if review.get("characters_given_text"):
        n = review["characters_given_text"]
        parts.append(
            f"{count(n, 'character')} with no Unicode meaning {'was' if n == 1 else 'were'} "
            "given a text by the reviewer"
        )
    return (
        "; ".join(parts)
        + ". A record of human review, not a conformance claim; machine checks are separate."
    )


class MergeError(RuntimeError):
    """The parts of a multi-page table or list could not be identified with certainty. Nothing
    is merged and nothing is written: that is a bug to look at, not something to ship."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass
class FinalizeResult:
    merged: list[str] = field(default_factory=list)  # one line per merged table/list
    cidsets_removed: int = 0
    # Whether the attestation was written into the XMP (not when there was none to write).
    attestation_written: bool = False
    # Paragraphs and tables put into the list item before them, one line each; and those left.
    blocks_in_items: list[str] = field(default_factory=list)
    blocks_in_items_skipped: list[str] = field(default_factory=list)
    # In a file that claims PDF/A: the XMP schemas given an extension schema description.
    xmp_schemas_described: list[str] = field(default_factory=list)
    # The original's ActualText spans put back after re-tagging, and the ones that couldn't be.
    actualtext_restored: int = 0
    actualtext_skipped: list[str] = field(default_factory=list)
    # The reviewer's texts for characters with no Unicode meaning: written, and not written.
    characters_mapped: int = 0
    characters_skipped: list[str] = field(default_factory=list)
    # Header texts the reviewer gave empty header cells: written as /Alt, and not written.
    header_texts_written: int = 0
    header_texts_skipped: list[str] = field(default_factory=list)
    # Lists given sub-lists (one line each), and lists left flat with the reason.
    lists_nested: list[str] = field(default_factory=list)
    lists_nested_skipped: list[str] = field(default_factory=list)
    # Captions, notes, quotes, code and formulas given their tag (one line per kind), and those not.
    semantic_tags: list[str] = field(default_factory=list)
    semantic_tags_skipped: list[str] = field(default_factory=list)
    # Complex tables whose cells were linked to their header cells (one line each).
    headers_linked: list[str] = field(default_factory=list)
    # Bookmarks (the outline): built from the headings, or the original's kept; report lines.
    bookmarks: list[str] = field(default_factory=list)
    # Elements marked as in another language than the document, a line per language; and those not.
    languages: list[str] = field(default_factory=list)
    languages_skipped: list[str] = field(default_factory=list)
    # How the links are described (report lines), and descriptions that could not be written.
    links: list[str] = field(default_factory=list)
    links_skipped: list[str] = field(default_factory=list)
    # How the fields of a form are named and placed (report lines), and what could not be done.
    fields: list[str] = field(default_factory=list)
    fields_skipped: list[str] = field(default_factory=list)
    fields_unchecked: int = 0  # names nobody has checked


def finalize(
    src: Path,
    dst: Path,
    title: str,
    lang: str = "en-US",
    continuation_map: list[dict] | None = None,
    review: dict | None = None,
    edits: int | None = None,
    original: Path | None = None,
    characters: list[dict] | None = None,
    elements: list[dict] | None = None,
    bookmarks: str | None = None,
    links: list[dict] | None = None,
    form: FormReport | None = None,
    fields: list[dict] | None = None,
) -> FinalizeResult:
    """Write `dst` from the tagged `src`. `continuation_map` defaults to the writer's
    `src.map.json` when that file exists. `original` is the untouched file the writer tagged
    (its ActualText spans are put back); `characters` the reviewer's texts for characters with
    no Unicode meaning; `elements` the reviewed elements (for the header texts of empty header
    cells, and the bookmarks built from the headings); `bookmarks` "headings" replaces an
    original's bookmarks with those, "keep" (or None) keeps them; without `elements` the tags are
    somebody else's, and only the names of form fields are written to them; `links` the reviewer's
    descriptions of links (written, with defaults for the others, when `original` is given); `form` the original's form
    (`read_fields`) and `fields` the reviewer's names for its fields. Raises MergeError (writing nothing) if the merge can't be done safely."""
    result = FinalizeResult()
    map_path = Path(f"{src}.map.json")
    if continuation_map is None and map_path.exists():
        continuation_map = json.loads(map_path.read_text(encoding="utf-8"))
    with pikepdf.open(src) as pdf:
        # Before the merge: each built table part is still its own Table.
        headers = apply_header_texts(
            pdf, continuation_map, elements
        )  # Table parts only
        result.header_texts_written = headers.written
        result.header_texts_skipped = headers.skipped
        # Also before the merge: each built list part is still its own L.
        blocks = find_targets(pdf, continuation_map or [])
        roles = find_roles(pdf, continuation_map or [], elements or [])
        languages = find_languages(pdf, continuation_map or [], elements or [], lang)
        hosts = None
        if form is not None and elements is not None:
            hosts = find_hosts(pdf, continuation_map or [], elements, form)
        # The Table and L parts (the map also names the paragraphs put in list items).
        parts = [p for p in continuation_map or [] if p["type"] in ("Table", "L")]
        list_parts = [p for p in parts if p["type"] == "L"]
        nesting = any(any(p.get("levels") or []) for p in list_parts)
        lists_of, list_problems = pair_parts(pdf, list_parts) if nesting else ({}, [])
        if continuation_map is not None:
            merge = merge_continuations(pdf, parts)
            if merge.problems:
                raise MergeError(merge.problems)
            result.merged = list(merge.merged)
        # After the merge, before nesting: a sub-list in the same item follows the block.
        attached = attach_blocks(blocks)
        result.blocks_in_items, result.blocks_in_items_skipped = (
            attached.attached,
            attached.skipped,
        )
        if list_problems:
            result.lists_nested_skipped.append(
                "nested lists left flat: the lists could not be identified "
                f"({'; '.join(list_problems)})"
            )
        elif nesting:
            nested = nest_lists(pdf, lists_of, list_parts)
            result.lists_nested = nested.nested
            result.lists_nested_skipped = nested.skipped
        # Last of the moves: until here a caption or quote is found as the /P it was built as.
        tagged = apply_roles(pdf, roles)
        result.semantic_tags, result.semantic_tags_skipped = (
            tagged.lines,
            tagged.skipped,
        )
        moved = [block for _, block, _, _ in blocks.moves]
        moved += [t.elem for t in roles.found if t.table is not None]
        spoken = apply_languages(languages, moved, lang)
        result.languages, result.languages_skipped = spoken.lines, spoken.skipped
        if form is not None:
            named = write_fields(pdf, form, fields, hosts)
            result.fields, result.fields_skipped = named.lines, named.skipped
            result.fields_unchecked = named.unchecked
        # After the merge: a table joined across pages is linked as one grid. Tags that are kept
        # stay as their author made them.
        if elements is not None:
            result.headers_linked = link_headers(pdf).linked

        if original is not None:
            restored = restore_actual_text(original, pdf)
            result.actualtext_restored = restored.restored
            result.actualtext_skipped = restored.skipped
            described = write_links(pdf, read_links(original), links)
            result.links, result.links_skipped = described.lines, described.skipped
        mapped = add_unicode(pdf, characters)
        result.characters_mapped, result.characters_skipped = (
            mapped.mapped,
            mapped.skipped,
        )

        if elements is not None:
            result.bookmarks = write_outlines(pdf, elements, bookmarks).lines

        root = pdf.Root
        root.Lang = pikepdf.String(lang)
        if "/StructTreeRoot" in root:  # 7.1-11: a tagged file says so
            mark_info = root.get("/MarkInfo", pikepdf.Dictionary())
            mark_info.Marked = True
            root.MarkInfo = mark_info
        vp = root.get("/ViewerPreferences", pikepdf.Dictionary())
        vp.DisplayDocTitle = True
        root.ViewerPreferences = vp
        pdf.docinfo["/Title"] = title

        for page in pdf.pages:
            # 7.18.3-1: pages with annotations must declare structure tab order.
            if "/Annots" in page.obj:
                page.obj.Tabs = pikepdf.Name.S
        # 7.21.4.2-2: a CIDSet must list every glyph in the subset. PDF/UA does not require one,
        # and removing it changes no rendering, so drop it rather than risk an incomplete one.
        # PDF/A-1 does require it, so leave it alone in files that claim PDF/A-1.
        with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
            claims_pdfa1 = meta.get("pdfaid:part") == "1"
        for obj in [] if claims_pdfa1 else pdf.objects:
            if (
                isinstance(obj, pikepdf.Dictionary)
                and obj.get("/Type") == pikepdf.Name.FontDescriptor
                and "/CIDSet" in obj
            ):
                del obj["/CIDSet"]
                result.cidsets_removed += 1

        with pdf.open_metadata(set_pikepdf_as_editor=False) as meta:
            meta.register_xml_namespace(PDFUAID_NS, "pdfuaid")
            meta["dc:title"] = title
            meta["pdfuaid:part"] = "1"
            claims_pdfa = bool(meta.get("pdfaid:part"))
            written = []
            if review:
                meta.register_xml_namespace(REVIEW_NS, "pdfreview")
                meta["pdfreview:Tool"] = tool_name()
                written.append("Tool")
                for key, prop in REVIEW_FIELDS.items():
                    meta[f"pdfreview:{prop}"] = str(int(review.get(key, 0)))
                    written.append(prop)
                if edits is not None:
                    meta["pdfreview:Edits"] = str(edits)
                    written.append("Edits")
                meta["pdfreview:Statement"] = attestation_statement(review)
                written.append("Statement")
                result.attestation_written = True
        if claims_pdfa:
            # PDF/A allows other XMP properties only with a description of their schema.
            schemas = [PDFUAID] + (
                [review_schema(REVIEW_NS, written)] if written else []
            )
            result.xmp_schemas_described = describe(pdf, schemas)
        pdf.save(dst)
    return result
