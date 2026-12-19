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

from pdfua_remediator.finalize import FinalizeResult, finalize
from pdfua_remediator.review import attestation
from pdfua_remediator.writer import WriterReport, run_writer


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
                    f"review: {r['figures_without_alt']} figure(s) without alt text"
                )
            if r["tables_without_headers"]:
                lines.append(
                    f"review: {r['tables_without_headers']} table(s) without header cells"
                )
            if r.get("formulas_model_unchecked"):
                lines.append(
                    f"review: {r['formulas_model_unchecked']} formula(s) with alt text read "
                    "by a model, not checked by a person"
                )
            if r.get("formulas_left_out"):
                lines.append(
                    f"review: {r['formulas_left_out']} unreadable formula(s) left out as "
                    "decoration"
                )
        if self.finalize.attestation_written:
            lines.append("review: attestation written to the PDF's XMP metadata")
        elif self.finalize.attestation_skipped:
            lines.append(
                f"review: attestation not embedded: {self.finalize.attestation_skipped}"
            )
        if self.ua1_failed is not None:
            lines.append(
                "veraPDF PDF/UA-1: machine checks passed"
                if not self.ua1_failed
                else f"veraPDF PDF/UA-1: {len(self.ua1_failed)} rule(s) failed"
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
    with tempfile.TemporaryDirectory(prefix="pdfua-export-") as tmp:
        work = Path(workdir) if workdir else Path(tmp)
        work.mkdir(parents=True, exist_ok=True)
        reviewed_path = work / "reviewed.json"
        reviewed_path.write_text(
            json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8"
        )
        if doc.get("tags_choice") == "keep":
            # The existing structure is kept, so the reviewed elements are not used and there
            # is no element-by-element review to attest.
            tagged = Path(doc["source"])
            report = WriterReport(
                lines=["existing tags kept: the original's structure tree is unchanged"]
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
        )
    result = ExportResult(
        output=Path(output), writer=report, finalize=fin, review=review
    )
    if check:
        from pdfua_remediator.checks import fidelity
        from pdfua_remediator.verapdf import failed_rules

        result.ua1_failed = failed_rules(result.output)
        fid = fidelity(Path(doc["source"]), result.output)
        result.fidelity_problems, result.fidelity_notes = fid.problems, fid.notes
    return result
