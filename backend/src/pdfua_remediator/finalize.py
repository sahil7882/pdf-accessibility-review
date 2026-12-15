"""Finalize a tagged PDF: merge multi-page parts, then add the document-level PDF/UA-1 entries
that Accessure's free tier leaves out.

- tables and lists broken across pages become one structure element each (D11), when the writer
  left a continuation map (OUT.pdf.map.json); see `continuations`
- /Lang on the catalog
- /ViewerPreferences /DisplayDocTitle true
- document title in Info and XMP dc:title
- XMP pdfuaid:part = 1 (the PDF/UA identification)
- /Tabs /S on pages with annotations (7.18.3-1)
- remove /CIDSet from font descriptors (7.21.4.2-2; optional in PDF/UA, often incomplete)

None of these change rendered pixels or extracted text.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import pikepdf

from pdfua_remediator.continuations import merge_continuations

PDFUAID_NS = "http://www.aiim.org/pdfua/ns/id/"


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


def finalize(
    src: Path,
    dst: Path,
    title: str,
    lang: str = "en-US",
    continuation_map: list[dict] | None = None,
) -> FinalizeResult:
    """Write `dst` from the tagged `src`. `continuation_map` defaults to the writer's
    `src.map.json` when that file exists. Raises MergeError (writing nothing) if the merge
    can't be done safely."""
    result = FinalizeResult()
    map_path = Path(f"{src}.map.json")
    if continuation_map is None and map_path.exists():
        continuation_map = json.loads(map_path.read_text(encoding="utf-8"))
    with pikepdf.open(src) as pdf:
        if continuation_map is not None:
            merge = merge_continuations(pdf, continuation_map)
            if merge.problems:
                raise MergeError(merge.problems)
            result.merged = list(merge.merged)

        root = pdf.Root
        root.Lang = pikepdf.String(lang)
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
        pdf.save(dst)
    return result
