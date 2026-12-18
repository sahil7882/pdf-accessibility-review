import { Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { useReview } from "../store";
import type { ElementSource, ExistingTags, Proposal, TagsChoice } from "../types";

const CHOICES: { value: TagsChoice; label: string; detail: string }[] = [
  {
    value: "retag",
    label: "Tag it again",
    detail: "Start from the layout model's proposal and write new tags from what you review here.",
  },
  {
    value: "repair",
    label: "Repair the existing tags",
    detail:
      "Start from the original's own tags: their reading order, headings, lists, tables and alt text. Fix what is wrong; new tags are written from your review.",
  },
  {
    value: "keep",
    label: "Keep the existing tags",
    detail:
      "Export the original's own tags unchanged. Only the title, language and document settings are written.",
  },
];

/** Where the elements of each choice come from; "keep" doesn't use them. */
const SOURCE: Record<TagsChoice, ElementSource | null> = { retag: "detected", repair: "tags", keep: null };

/** For an original that is already tagged: what its tags cover, where they came from, and the
 * reviewer's choice of what to do with them. Shown only when the contract has `tags_choice`. */
export function ExistingTagsPanel({ docId }: { docId: string }) {
  const choice = useReview((s) => s.reviewed?.tags_choice);
  const elementsFrom = useReview((s) => s.reviewed?.elements_from ?? "detected");
  const setTagsChoice = useReview((s) => s.setTagsChoice);
  const startFrom = useReview((s) => s.startFrom);
  const tagged = choice !== undefined;
  const report = useExistingTags(docId, tagged);
  const repair = useRepairProposal(docId, tagged);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!tagged) return null;

  const choose = async (next: TagsChoice) => {
    setError(null);
    const source = SOURCE[next];
    if (!source || source === elementsFrom) return setTagsChoice(next);
    // Switching between the layout model's elements and the tags' replaces what is reviewed.
    setBusy(true);
    try {
      const proposal = source === "tags" && repair && repair !== "missing" ? repair : await api.proposal(docId, source);
      startFrom(source, proposal, next);
    } catch (e) {
      setError(`Could not load the ${source === "tags" ? "existing tags" : "detected layout"}: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  };
  const repairUsable =
    repair && repair !== "missing" && repair.elements.some((e) => !e.review?.some((f) => f.code === "not-in-original-tags"));
  return (
    <section className="card" aria-labelledby="tags-heading">
      <div className="card-body stack-sm">
        <h2 id="tags-heading" className="mono-title">
          Existing tags{" "}
          {choice === null && (
            <span className="pill pill-warn">
              to decide
            </span>
          )}
        </h2>
        <TagsReport report={report} recoverable={Boolean(repairUsable)} />
        <fieldset className="choice-group" disabled={busy} aria-busy={busy}>
          <legend className="small strong">This PDF is already tagged. What should happen to its tags?</legend>
          {CHOICES.map((c) => (
            <label key={c.value} className="choice">
              <input
                type="radio"
                name="tags-choice"
                value={c.value}
                checked={choice === c.value}
                onChange={() => void choose(c.value)}
                disabled={c.value === "repair" && repair === "missing"}
                aria-describedby={`tags-choice-${c.value}`}
              />
              <span>
                <span className="strong">{c.label}</span>
                <span id={`tags-choice-${c.value}`} className="small muted choice-detail">
                  {c.value === "repair" && repair === "missing"
                    ? "Not available for this document: its tags could not be read as elements."
                    : c.detail}
                </span>
                {c.value === "repair" && repair && repair !== "missing" && repair.notes.length > 0 && (
                  <ul className="small choice-notes">
                    {repair.notes.map((n) => (
                      <li key={n}>{n}</li>
                    ))}
                  </ul>
                )}
              </span>
            </label>
          ))}
        </fieldset>
        <p className="small muted">
          {busy ? (
            <>
              <Loader2 size={12} className="spin" aria-hidden="true" /> Loading the elements…
            </>
          ) : (
            "Switching between tagging again and repairing replaces the elements under review; Undo brings them back."
          )}
        </p>
        {error && (
          <p className="alert alert-error" role="alert">
            {error}
          </p>
        )}
        {choice === "keep" && (
          <p className="notice small" role="note">
            The existing tags are kept: the reading order, boxes and tags shown here are not used in the export.
          </p>
        )}
      </div>
    </section>
  );
}

const percent = (n: number) => `${Number.isInteger(n) ? n : n.toFixed(1)}%`;

function TagsReport({ report, recoverable }: { report: ExistingTags | null | "missing"; recoverable: boolean }) {
  if (report === null) return <p className="empty-line">Loading what the tags cover…</p>;
  if (report === "missing") return <p className="empty-line">No report on the existing tags for this document.</p>;
  const c = report.coverage;
  const total = c.tagged + c.artifact + c.untagged;
  const failed = Object.entries(report.ua1_failed ?? {});
  const counts = [
    [report.headings, "heading", "headings"],
    [report.tables, "table", "tables"],
    [report.lists, "list", "lists"],
    [report.figures, "figure", "figures"],
  ] as const;
  return (
    <div className="stack-xs">
      {total > 0 ? (
        <>
          <p className="tags-headline">
            <strong>{percent(c.tagged_percent)}</strong> of the text is tagged
          </p>
          <div className="coverage-bar" aria-hidden="true">
            <span className="cov-tagged" style={{ width: `${c.tagged_percent}%` }} />
            <span className="cov-artifact" style={{ width: `${c.artifact_percent}%` }} />
            <span className="cov-untagged" style={{ width: `${c.untagged_percent}%` }} />
          </div>
          <ul className="coverage-legend small">
            <li>
              <span className="swatch cov-tagged" aria-hidden="true" /> Tagged: {percent(c.tagged_percent)}
            </li>
            <li>
              <span className="swatch cov-artifact" aria-hidden="true" /> Marked as decoration: {percent(c.artifact_percent)}
            </li>
            <li>
              <span className="swatch cov-untagged" aria-hidden="true" /> Neither (a screen reader may skip it):{" "}
              {percent(c.untagged_percent)}
            </li>
          </ul>
          {c.tagged === 0 && report.elements > 0 && (
            <p className="notice small" role="note">
              The tags are not connected to any text on the pages: a screen reader finds nothing through them.
              {recoverable && " Repairing them can still recover what they meant."}
            </p>
          )}
        </>
      ) : (
        <p className="small">The pages have no text to tag.</p>
      )}
      <p className="mono-small">
        {[
          report.creator && `Made with ${report.creator}`,
          report.producer && `PDF by ${report.producer}`,
        ]
          .filter(Boolean)
          .join(" · ") || "The PDF does not say which program made it."}
      </p>
      <p className="small">
        {report.elements.toLocaleString()} tag{report.elements === 1 ? "" : "s"}
        {report.truncated ? " (counting stopped early)" : ""}:{" "}
        {counts.map(([n, one, many]) => `${n} ${n === 1 ? one : many}`).join(", ")}
        {report.figures_without_alt > 0 &&
          ` (${report.figures_without_alt} without alt text)`}
        .
      </p>
      {report.custom_types.length > 0 && (
        <p className="small">Its own tag names: {report.custom_types.join(", ")}.</p>
      )}
      <div className="pill-row">
        {report.claims_pdfua && <span className="pill pill-light">Says it meets PDF/UA-{report.claims_pdfua}</span>}
        {report.ua1_failed && (
          <span className={`pill ${failed.length ? "pill-warn" : "pill-ok"}`}>
            {failed.length
              ? `Fails ${failed.length} PDF/UA-1 rule${failed.length === 1 ? "" : "s"}`
              : "PDF/UA-1 machine checks passed"}
          </span>
        )}
      </div>
      {failed.length > 0 && (
        <details className="tags-failed">
          <summary className="small strong">Rules the original fails</summary>
          <ul className="small">
            {failed.map(([rule, description]) => (
              <li key={rule}>
                <span className="mono-small">{rule}</span> {description}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

/** Loads the report once per document, only when the original is tagged; "missing" when the
 * server has none (documents uploaded before the report existed). */
function useExistingTags(docId: string, tagged: boolean): ExistingTags | null | "missing" {
  const [report, setReport] = useState<ExistingTags | null | "missing">(null);
  useEffect(() => {
    if (!tagged) return;
    let live = true;
    setReport(null);
    api.existingTags(docId).then(
      (r) => live && setReport(r),
      () => live && setReport("missing"),
    );
    return () => {
      live = false;
    };
  }, [docId, tagged]);
  return report;
}

/** The repair proposal (elements from the original's own tags), loaded with the card for its
 * notes; "missing" when the server has none. */
function useRepairProposal(docId: string, tagged: boolean): Proposal | null | "missing" {
  const [proposal, setProposal] = useState<Proposal | null | "missing">(null);
  useEffect(() => {
    if (!tagged) return;
    let live = true;
    setProposal(null);
    api.proposal(docId, "tags").then(
      (p) => live && setProposal(p),
      () => live && setProposal("missing"),
    );
    return () => {
      live = false;
    };
  }, [docId, tagged]);
  return proposal;
}
