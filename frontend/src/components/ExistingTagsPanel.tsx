import { useEffect, useState } from "react";
import { api } from "../api";
import { useReview } from "../store";
import type { ExistingTags, TagsChoice } from "../types";

const CHOICES: { value: TagsChoice; label: string; detail: string }[] = [
  {
    value: "retag",
    label: "Tag it again",
    detail: "Replace the existing tags with new ones written from the elements you review here.",
  },
  {
    value: "keep",
    label: "Keep the existing tags",
    detail:
      "Export the original's own tags unchanged. Only the title, language and document settings are written.",
  },
];

/** For an original that is already tagged: what its tags cover, where they came from, and the
 * reviewer's choice of what to do with them. Shown only when the contract has `tags_choice`. */
export function ExistingTagsPanel({ docId }: { docId: string }) {
  const choice = useReview((s) => s.reviewed?.tags_choice);
  const setTagsChoice = useReview((s) => s.setTagsChoice);
  const report = useExistingTags(docId, choice !== undefined);
  if (choice === undefined) return null;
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
        <TagsReport report={report} />
        <fieldset className="choice-group">
          <legend className="small strong">This PDF is already tagged. What should happen to its tags?</legend>
          {CHOICES.map((c) => (
            <label key={c.value} className="choice">
              <input
                type="radio"
                name="tags-choice"
                value={c.value}
                checked={choice === c.value}
                onChange={() => setTagsChoice(c.value)}
                aria-describedby={`tags-choice-${c.value}`}
              />
              <span>
                <span className="strong">{c.label}</span>
                <span id={`tags-choice-${c.value}`} className="small muted choice-detail">
                  {c.detail}
                </span>
              </span>
            </label>
          ))}
        </fieldset>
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

function TagsReport({ report }: { report: ExistingTags | null | "missing" }) {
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
