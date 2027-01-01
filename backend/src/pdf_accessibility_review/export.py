"""Export: reviewed document -> tagged, finalized PDF.

writer (tagAsIs on the untouched original) -> finalize (merge multi-page parts, document-level
PDF/UA-1 entries). For an already-tagged original whose reviewer chose to keep its tags
(`tags_choice: "keep"`), the writer is skipped: the original's own structure goes out as it is,
with only the document-level entries set. "retag" and "repair" export like any review: they
differ only in where the reviewed elements came from. Optionally checks the result: veraPDF PDF/UA-1 and fidelity against the
original. A veraPDF pass is necessary, not sufficient: it does not make the document
"compliant"; reading order, alt text and headers are the reviewer's attestation.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from pdf_accessibility_review.finalize import FinalizeResult, finalize
from pdf_accessibility_review.form_fields import (
    hosts_of,
    read_fields,
    refuse_xfa_only,
)
from pdf_accessibility_review.recognise import used
from pdf_accessibility_review.review import attestation
from pdf_accessibility_review.text_layer import add_text_layer
from pdf_accessibility_review.wording import count
from pdf_accessibility_review.writer import WriterReport, run_writer


@dataclass
class ExportResult:
    output: Path
    writer: WriterReport
    finalize: FinalizeResult
    # Filled when checked: failed PDF/UA-1 rules {rule: description}, and fidelity.
    ua1_failed: dict[str, str] | None = None
    fidelity_problems: list[str] = field(default_factory=list)
    fidelity_notes: list[str] = field(default_factory=list)
    # The reviewer's attestation at export (review.attestation): counts, not a verdict.
    review: dict[str, int] = field(default_factory=dict)

    def summary(self) -> list[str]:
        # The writer's own "wrote" line names an intermediate file, not the export.
        lines = [x for x in self.writer.lines if not x.startswith("wrote ")]
        lines += [f"merged: {m}" for m in self.finalize.merged]
        if self.review:
            r = self.review
            lines.append(
                f"review: reviewer checked {r['checked']} of {r['elements']} elements"
            )
            if r["figures_without_alt"]:
                lines.append(
                    f"review: {count(r['figures_without_alt'], 'figure')} without alt text"
                )
            if r["tables_without_headers"]:
                lines.append(
                    f"review: {count(r['tables_without_headers'], 'table')} without header cells"
                )
            if r.get("empty_header_cells"):
                lines.append(
                    f"review: {count(r['empty_header_cells'], 'empty header cell')} without header text"
                )
            if r.get("formulas_model_unchecked"):
                lines.append(
                    f"review: {count(r['formulas_model_unchecked'], 'formula')} with alt text read "
                    "by a model, not checked by a person"
                )
            if n := r.get("recognised_lines"):
                lines.append(
                    f"review: {count(n, 'line')} of recognised text added to scanned pages, "
                    f"{r['recognised_unchecked']} not checked by a person"
                )
            if r.get("formulas_left_out"):
                lines.append(
                    f"review: {count(r['formulas_left_out'], 'unreadable formula')} left out as "
                    "decoration"
                )
            if r.get("figures_decorative"):
                lines.append(
                    f"review: {count(r['figures_decorative'], 'image')} marked as decorative by the "
                    "reviewer"
                )
        fin = self.finalize
        if fin.actualtext_restored:
            lines.append(
                f"kept {count(fin.actualtext_restored, 'replacement text')} (ActualText) of the "
                "original"
            )
        lines += [f"replacement text: {x}" for x in fin.actualtext_skipped]
        if fin.characters_mapped:
            lines.append(
                f"characters: {count(fin.characters_mapped, 'character')} given the reviewer's text "
                "in their font's Unicode map"
            )
        lines += [f"characters: not written: {x}" for x in fin.characters_skipped]
        if fin.header_texts_written:
            lines.append(
                f"tables: {count(fin.header_texts_written, 'empty header cell')} given the "
                "reviewer's header text"
            )
        lines += [
            f"tables: header text not written: {x}" for x in fin.header_texts_skipped
        ]
        lines += [f"lists: {x}" for x in fin.blocks_in_items]
        lines += [f"lists: {x}" for x in fin.blocks_in_items_skipped]
        lines += [f"lists: {x}" for x in fin.lists_nested]
        lines += [f"tables: {x}" for x in fin.headers_linked]
        lines += [f"tags: {x}" for x in fin.semantic_tags]
        lines += [f"tags: {x}" for x in fin.semantic_tags_skipped]
        lines += [f"languages: {x}" for x in fin.languages]
        lines += [f"languages: {x}" for x in fin.languages_skipped]
        lines += [f"lists: {x}" for x in fin.lists_nested_skipped]
        lines += [f"bookmarks: {x}" for x in fin.bookmarks]
        lines += [f"links: {x}" for x in fin.links]
        lines += [f"links: not written: {x}" for x in fin.links_skipped]
        lines += [f"form: {x}" for x in fin.fields]
        lines += [f"form: {x}" for x in fin.fields_skipped]
        if self.finalize.attestation_written:
            lines.append("review: attestation written to the PDF's XMP metadata")
        if self.finalize.xmp_schemas_described:
            names = ", ".join(self.finalize.xmp_schemas_described)
            lines.append(
                f"metadata: the file claims PDF/A; described the XMP schemas {names} "
                "as PDF/A requires"
            )
        if self.ua1_failed is not None:
            lines.append(
                "veraPDF PDF/UA-1: machine checks passed"
                if not self.ua1_failed
                else f"veraPDF PDF/UA-1: {count(len(self.ua1_failed), 'rule')} failed"
            )
            lines += [f"  {r}: {d}" for r, d in self.ua1_failed.items()]
            lines += [f"fidelity PROBLEM: {p}" for p in self.fidelity_problems]
            lines += [f"fidelity note: {n}" for n in self.fidelity_notes]
        return lines


def export(
    reviewed: Path | dict,
    output: Path,
    *,
    check: bool = False,
    workdir: Path | None = None,
) -> ExportResult:
    """Tag and finalize. `reviewed` is the reviewed-document JSON (path or dict); its `source`
    is the original PDF. Intermediate files (the writer's tagged PDF and continuation map) go to
    `workdir`, or a temporary folder that is removed afterwards."""
    doc = (
        reviewed
        if isinstance(reviewed, dict)
        else json.loads(Path(reviewed).read_text(encoding="utf-8"))
    )
    with tempfile.TemporaryDirectory(prefix="pdf-review-export-") as tmp:
        work = Path(workdir) if workdir else Path(tmp)
        work.mkdir(parents=True, exist_ok=True)
        original = Path(doc["source"])
        refuse_xfa_only(original)
        lines = used(doc.get("recognised"))
        if lines and doc.get("tags_choice") != "keep":
            # From here on the recognised text is the scan's text.
            source = work / "with-recognised-text.pdf"
            figures = [
                (e["page"], e["bbox"])
                for e in doc.get("elements") or []
                if e["type"] == "Figure"
            ]
            add_text_layer(original, source, lines, figures)
            doc = {**doc, "source": str(source.resolve())}
        form = read_fields(Path(doc["source"]), doc.get("elements"))
        if hosts := hosts_of(form):
            # The writer records these in its map, so that their tags can be found again.
            doc = {
                **doc,
                "elements": [
                    {**e, "holds_fields": True} if i in hosts else e
                    for i, e in enumerate(doc["elements"])
                ],
            }
        reviewed_path = work / "reviewed.json"
        reviewed_path.write_text(
            json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8"
        )
        if doc.get("tags_choice") == "keep":
            # The existing structure is kept, so the reviewed elements are not used and there
            # is no element-by-element review to attest.
            tagged = Path(doc["source"])
            but = ", except for the names of its form fields" if form.fields else ""
            report = WriterReport(
                lines=[
                    f"existing tags kept: the original's structure tree is unchanged{but}"
                ]
            )
            if lines:
                report.lines.append(
                    "WARNING scanned pages: their recognised text is not added when the existing "
                    "tags are kept, so screen readers find no text there"
                )
            review = {}
        else:
            tagged = work / "tagged.pdf"
            report = run_writer(reviewed_path, tagged)
            review = attestation(doc)
        fin = finalize(
            tagged,
            Path(output),
            doc.get("title") or "Untitled",
            doc.get("lang", "en-US"),
            review=review,
            edits=len(doc.get("edits") or []),
            original=None if tagged == Path(doc["source"]) else Path(doc["source"]),
            characters=doc.get("characters"),
            elements=None if tagged == Path(doc["source"]) else doc.get("elements"),
            bookmarks=doc.get("bookmarks"),
            links=doc.get("links"),
            form=form,
            fields=doc.get("fields"),
        )
        if check and fin.characters_mapped:
            # The reviewer's texts change the extracted text on purpose: compare the text with
            # the original given the same texts (pixels are still compared with the original).
            text_reference = work / "original-with-character-texts.pdf"
            _with_character_texts(
                Path(doc["source"]), text_reference, doc["characters"]
            )
        else:
            text_reference = Path(doc["source"])
        result = ExportResult(
            output=Path(output), writer=report, finalize=fin, review=review
        )
        if check:
            from pdf_accessibility_review.checks import fidelity
            from pdf_accessibility_review.verapdf import failed_rules

            result.ua1_failed = failed_rules(result.output)
            fid = fidelity(original, result.output, text_reference=text_reference)
            result.fidelity_problems, result.fidelity_notes = fid.problems, fid.notes
    return result


def _with_character_texts(src: Path, dst: Path, characters: list[dict]) -> None:
    import pikepdf

    from pdf_accessibility_review.unicode_map import add_unicode

    with pikepdf.open(src) as pdf:
        add_unicode(pdf, characters)
        pdf.save(dst)
