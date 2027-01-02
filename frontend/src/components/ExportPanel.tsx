import { AlertCircle, AlertTriangle, ArrowRight, CheckCircle2, Download, FileOutput, ListChecks, Loader2, RotateCcw } from "lucide-react";
import { useEffect, useMemo, useRef } from "react";
import { langUnchecked } from "../languages";
import { scrollHow } from "../motion";
import { api } from "../api";
import { usePanels } from "../panels";
import { openDecisions, reviewCounts } from "../review";
import { useReview } from "../store";
import type { DocumentInfo } from "../types";
import { BookmarksChoice } from "./BookmarksChoice";
import { CollapsibleCard } from "./CollapsibleCard";

interface Props {
  doc: DocumentInfo;
  startError: string | null;
  onExport: () => void;
  /** Open the lines read on a scanned page. */
  onCompare: (page: number) => void;
  onJump: (index: number) => void; // select an element and show it
  fontRules: string[]; // rules the original's fonts fail: expected, and not fixable by tagging
  unnamedFields: number; // form fields without a name, and groups without a question
  uncheckedFields: number; // suggested names of form fields nobody has checked
  signed: number; // digital signatures an export makes invalid
  confirming: boolean; // export was asked for with decisions open
  onConfirming: (asking: boolean) => void;
}

const REMINDER =
  "Machine checks cannot judge reading order, alt text quality, heading levels or table headers. A person must still confirm those before the document is called accessible.";

/** Export the tagged PDF and show what the machine checks found. Wording: a pass is
 * "machine checks passed", never a claim that the document is accessible. */
export function ExportPanel({ doc, startError, onExport, onJump, fontRules, unnamedFields, uncheckedFields, signed, confirming, onConfirming: setConfirming, onCompare }: Props) {
  const exporting = doc.export_status === "exporting";
  const elements = useReview((s) => s.reviewed?.elements);
  const artifacts = useReview((s) => s.reviewed?.artifacts);
  const langGuessed = useReview((s) => langUnchecked(s.reviewed));
  const tagsChoice = useReview((s) => s.reviewed?.tags_choice);
  const recognised = useReview((s) => s.reviewed?.recognised);
  const keep = tagsChoice === "keep";
  const open = useMemo(
    () => openDecisions(elements ?? [], artifacts ?? [], { langGuessed, tagsChoice, recognised, unnamedFields }),
    [elements, artifacts, langGuessed, tagsChoice, recognised, unnamedFields],
  );
  const checked = useMemo(() => (elements ?? []).filter((e) => e.confirmed).length, [elements]);
  const total = elements?.length ?? 0;
  const toCheck = useMemo(() => reviewCounts(elements ?? []).check, [elements]);
  // Exporting with open decisions asks first (ReviewScreen holds the state, so the top-bar
  // button asks too): a figure without alt text exports, but a screen reader user gets nothing.
  const reviewFirst = useRef<HTMLButtonElement>(null);
  const unfold = usePanels((s) => s.open);
  useEffect(() => {
    if (confirming) unfold("export"); // the question is asked in this card
  }, [confirming, unfold]);
  useEffect(() => {
    if (confirming) {
      // The question with its buttons, not the buttons alone.
      reviewFirst.current?.closest(".confirm-export")?.scrollIntoView({ block: "nearest", behavior: scrollHow() });
      reviewFirst.current?.focus({ preventScroll: true });
    }
  }, [confirming]);
  useEffect(() => {
    if (open.total === 0 && !signed) setConfirming(false);
  }, [open.total, signed, setConfirming]);
  const jumpToFirst = async () => {
    setConfirming(false);
    if (open.tags) {
      unfold("tags");
      await new Promise(requestAnimationFrame); // let the card unfold before focusing in it
      const choice = document.querySelector<HTMLInputElement>('input[name="tags-choice"]');
      choice?.scrollIntoView({ block: "nearest", behavior: scrollHow() });
      return choice?.focus({ preventScroll: true });
    }
    if (open.first !== null) return onJump(open.first);
    if (open.language) return document.getElementById("doc-lang")?.focus();
    if (open.scans) return onCompare(open.scans);
    if (open.fields) {
      unfold("fields");
      await new Promise(requestAnimationFrame);
      const card = document.querySelector<HTMLButtonElement>("#fields-heading button");
      card?.scrollIntoView({ block: "start", behavior: scrollHow() });
      return card?.focus({ preventScroll: true });
    }
    // Only headers/footers are open: take the reviewer to that card.
    const heading = document.querySelector<HTMLButtonElement>("#furniture-heading button");
    heading?.scrollIntoView({ block: "start", behavior: scrollHow() });
    heading?.focus({ preventScroll: true });
  };
  const r = doc.export_result;
  const failed = Object.entries(r?.ua1_failed ?? {});
  return (
    <CollapsibleCard id="export" title="Export and checks">
      <div className={`checklist ${open.total ? "open" : "clear"}`}>
        <p className="checklist-title">
          <ListChecks aria-hidden="true" />
          {open.total ? `Before export: ${open.total} decision${open.total === 1 ? "" : "s"} open` : "No open decisions"}
        </p>
        {open.total ? (
          <>
            <ul className="checklist-items">
              {open.lines.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
            <button type="button" className="btn btn-light btn-sm" onClick={() => void jumpToFirst()}>
              {open.tags
                ? "Go to the existing tags"
                : open.first !== null
                  ? "Go to the first"
                  : open.language
                    ? "Go to the language"
                    : open.scans
                      ? "Go to the first scanned page"
                      : open.fields
                        ? "Go to the form fields"
                      : "Go to headers and footers"}{" "}
              <ArrowRight aria-hidden="true" />
            </button>
          </>
        ) : keep ? (
          <p className="small">The original's own tags are exported as they are; check them in a screen reader.</p>
        ) : (
          <p className="small">Still check the reading order and heading levels yourself.</p>
        )}
        {!keep && toCheck > 0 && (
          <p className="small checked-line">
            {toCheck === 1 ? "1 element has" : `${toCheck} elements have`} something to check. That does not hold up
            the export.
          </p>
        )}
        {!keep && (
          <p className="small checked-line">
            Elements checked by you: <strong>{checked}</strong> of {total}
          </p>
        )}
        {uncheckedFields > 0 && (
          <p className="small checked-line">
            Suggested form field names to check: <strong>{uncheckedFields}</strong>
          </p>
        )}
      </div>
      {!keep && <BookmarksChoice docId={doc.id} />}
      {confirming ? (
        <div className="confirm-export" role="group" aria-labelledby="confirm-export-text">
          <p id="confirm-export-text" className="small strong">
            {signed > 0 &&
              `This PDF is digitally signed. The exported copy will not be validly signed; your original stays as it is. `}
            {open.total > 0 && `${open.total} decision${open.total === 1 ? " is" : "s are"} still open. `}
            {open.total > 0 ? "Export anyway?" : "Export a copy without a valid signature?"}
          </p>
          <div className="button-row">
            <button ref={reviewFirst} type="button" className="btn btn-dark btn-sm" onClick={() => (open.total ? void jumpToFirst() : setConfirming(false))}>
              {open.total ? "Review first" : "Don't export"}
            </button>
            <button
              type="button"
              className="btn btn-light btn-sm"
              onClick={() => {
                setConfirming(false);
                onExport();
              }}
            >
              Export anyway
            </button>
          </div>
        </div>
      ) : (
      <button
        type="button"
        className="btn btn-dark btn-block"
        onClick={() => (open.total || signed ? setConfirming(true) : onExport())}
        disabled={exporting}
      >
        {exporting ? (
          <Loader2 className="spin" aria-hidden="true" />
        ) : (
          <FileOutput aria-hidden="true" />
        )}
        {exporting ? "Exporting and checking…" : keep ? "Export with the existing tags" : "Export tagged PDF"}
      </button>
      )}

      <div role="status" className="export-status">
        {exporting && (
          <div className="result-box neutral">
            <p className="mono-small strong">Writing tags and running veraPDF (PDF/UA-1)…</p>
            <div className="progress" aria-hidden="true">
              <span />
            </div>
          </div>
        )}
        {startError && (
          <p className="alert alert-error">
            <AlertCircle aria-hidden="true" /> Export could not start: {startError}
          </p>
        )}
      </div>

      {doc.export_status === "export_failed" && (
        <div className="result-box bad">
          <p className="result-title">
            <AlertCircle aria-hidden="true" /> Export failed
          </p>
          <p className="mono-small">{r?.error ?? "unknown error"}</p>
          <button type="button" className="btn btn-danger btn-sm" onClick={onExport}>
            <RotateCcw aria-hidden="true" /> Retry export
          </button>
        </div>
      )}

      {doc.export_status === "exported" && r && (
        <div className={`result-box ${r.machine_checks_passed ? "good" : "bad"}`}>
          {r.machine_checks_passed ? (
            <p className="result-title">
              <CheckCircle2 aria-hidden="true" /> Machine checks passed (veraPDF, PDF/UA-1)
            </p>
          ) : (
            <>
              <p className="result-title">
                <AlertTriangle aria-hidden="true" />{" "}
                {failed.length
                  ? `Machine checks found ${failed.length} failed rule${failed.length === 1 ? "" : "s"} (veraPDF, PDF/UA-1)`
                  : "veraPDF found no problem, but the comparison with the original did"}
              </p>
              <ul className="rule-list">
                {failed.map(([rule, text]) => (
                  <li key={rule}>
                    <code>{rule}</code> <span>{text}</span>
                    {fontRules.includes(rule) && (
                      <span className="rule-note"> A font problem in the original: see Fonts.</span>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}
          {!!r.fidelity_problems?.length && (
            <>
              <p className="strong">The page content changed. This is a bug; please report it:</p>
              <ul className="rule-list">
                {r.fidelity_problems.map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ul>
            </>
          )}
          {!!r.writer_warnings?.length && (
            <details>
              <summary>Writer warnings ({r.writer_warnings.length})</summary>
              <ul className="rule-list">
                {r.writer_warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </details>
          )}
          {!!r.merged?.length && <p className="small">Merged across pages: {r.merged.join("; ")}</p>}
          {!!r.blocks_in_items?.length && (
            <p className="small">
              {r.blocks_in_items.length} paragraph{r.blocks_in_items.length === 1 ? " or table" : "s or tables"} read
              inside the list item before {r.blocks_in_items.length === 1 ? "it" : "them"}.
            </p>
          )}
          {!!r.blocks_in_items_skipped?.length && (
            <p className="small">Left after the list: {r.blocks_in_items_skipped.join("; ")}</p>
          )}
          {!!r.lists_nested?.length && (
            <p className="small">
              {r.lists_nested.length} list{r.lists_nested.length === 1 ? "" : "s"} tagged with nested lists, from the
              item levels.
            </p>
          )}
          {!!r.lists_nested_skipped?.length && (
            <p className="small">Left flat: {r.lists_nested_skipped.join("; ")}</p>
          )}
          {!!r.headers_linked?.length && (
            <p className="small">
              {r.headers_linked.length} complex table{r.headers_linked.length === 1 ? "" : "s"}: each cell is linked to
              all of its header cells, so a screen reader can name them.
            </p>
          )}
          {!!r.semantic_tags?.length && <p className="small">{r.semantic_tags.join("; ")}.</p>}
          {!!r.semantic_tags_skipped?.length && (
            <p className="small">Exported without their own tag: {r.semantic_tags_skipped.join("; ")}.</p>
          )}
          {!!r.languages?.length && <p className="small">Languages: {r.languages.join("; ")}.</p>}
          {!!r.languages_skipped?.length && (
            <p className="small">Languages not written: {r.languages_skipped.join("; ")}.</p>
          )}
          {!!r.links?.length && <p className="small">Links: {r.links.join("; ")}.</p>}
          {!!r.fields?.length && <p className="small">Form: {r.fields.join("; ")}.</p>}
          {!!r.fields_skipped?.length && (
            <p className="small">
              Form, needs a look: {r.fields_skipped.map((x) => x.replace(/^WARNING /, "")).join("; ")}.
            </p>
          )}
          {!!r.links_skipped?.length && (
            <p className="small">Link descriptions not written: {r.links_skipped.join("; ")}.</p>
          )}
          {!!r.bookmarks?.length && <p className="small">Bookmarks: {r.bookmarks.join("; ")}.</p>}
          {Boolean(r.actualtext_restored) && (
            <p className="small">
              Kept {r.actualtext_restored} replacement text{r.actualtext_restored === 1 ? "" : "s"} (ActualText) of
              the original.
            </p>
          )}
          {Boolean(r.characters_mapped) && (
            <p className="small">
              {r.characters_mapped} character{r.characters_mapped === 1 ? "" : "s"} with no Unicode meaning now
              read{r.characters_mapped === 1 ? "s" : ""} as the text you gave.
            </p>
          )}
          {Boolean(r.header_texts_written) && (
            <p className="small">
              {r.header_texts_written} empty header cell{r.header_texts_written === 1 ? "" : "s"} now read
              {r.header_texts_written === 1 ? "s" : ""} as the header you gave.
            </p>
          )}
          {!!(r.characters_skipped?.length || r.actualtext_skipped?.length || r.header_texts_skipped?.length) && (
            <details className="small">
              <summary>
                Texts not written (
                {(r.characters_skipped?.length ?? 0) +
                  (r.actualtext_skipped?.length ?? 0) +
                  (r.header_texts_skipped?.length ?? 0)}
                )
              </summary>
              <ul className="rule-list">
                {[...(r.characters_skipped ?? []), ...(r.actualtext_skipped ?? []), ...(r.header_texts_skipped ?? [])].map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </details>
          )}
          {r.review && (
            <div className="attestation">
              <p className="small strong">
                At export you had checked {r.review.checked} of {r.review.elements} element
                {r.review.elements === 1 ? "" : "s"}.
              </p>
              {(r.review.figures_without_alt > 0 ||
                r.review.tables_without_headers > 0 ||
                Boolean(r.review.empty_header_cells) ||
                Boolean(r.review.formulas_model_unchecked) ||
                Boolean(r.review.formulas_left_out) ||
                Boolean(r.review.recognised_unchecked) ||
                Boolean(r.review.figures_decorative)) && (
                <ul className="rule-list">
                  {Boolean(r.review.recognised_unchecked) && (
                    <li>
                      {r.review.recognised_unchecked} of {r.review.recognised_lines} lines read from scanned pages went
                      out without a person comparing them.
                    </li>
                  )}
                  {r.review.figures_without_alt > 0 && (
                    <li>
                      {r.review.figures_without_alt} figure{r.review.figures_without_alt === 1 ? "" : "s"} went out
                      without alt text.
                    </li>
                  )}
                  {r.review.tables_without_headers > 0 && (
                    <li>
                      {r.review.tables_without_headers} table{r.review.tables_without_headers === 1 ? "" : "s"} went
                      out without header cells.
                    </li>
                  )}
                  {Boolean(r.review.empty_header_cells) && (
                    <li>
                      {r.review.empty_header_cells} header cell{r.review.empty_header_cells === 1 ? "" : "s"} went out
                      empty, read as blank.
                    </li>
                  )}
                  {Boolean(r.review.formulas_model_unchecked) && (
                    <li>
                      {r.review.formulas_model_unchecked} formula{r.review.formulas_model_unchecked === 1 ? "" : "s"}{" "}
                      went out with alt text read by the model that nobody checked.
                    </li>
                  )}
                  {Boolean(r.review.formulas_left_out) && (
                    <li>
                      {r.review.formulas_left_out} unreadable formula{r.review.formulas_left_out === 1 ? " was" : "s were"}{" "}
                      left out as decoration.
                    </li>
                  )}
                  {Boolean(r.review.figures_decorative) && (
                    <li>
                      You marked {r.review.figures_decorative} image{r.review.figures_decorative === 1 ? "" : "s"} as
                      decorative: screen readers skip {r.review.figures_decorative === 1 ? "it" : "them"}.
                    </li>
                  )}
                </ul>
              )}
              {r.attestation_embedded && (
                <p className="small muted">This record is also written into the PDF's metadata (XMP).</p>
              )}
              {Boolean(r.xmp_schemas_described?.length) && (
                <p className="small muted">
                  The file claims PDF/A, so the new metadata is described the way PDF/A requires.
                </p>
              )}
            </div>
          )}
          <p className="small">{REMINDER}</p>
          <a className="btn btn-light btn-block" href={api.exportUrl(doc.id)} download>
            <Download aria-hidden="true" /> Download tagged PDF
          </a>
        </div>
      )}
    </CollapsibleCard>
  );
}
