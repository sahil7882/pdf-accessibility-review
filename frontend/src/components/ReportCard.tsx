import { AlertTriangle, FileText } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { save, useSaving } from "../saving";
import { useReview } from "../store";
import { toast } from "../toasts";
import type { CheckResult, DocumentChecks, DocumentInfo, PersonCheck } from "../types";
import { CollapsibleCard } from "./CollapsibleCard";

type Record = (key: string, result: CheckResult | null, note: string) => Promise<void>;

function CheckRow({ check, record }: { check: PersonCheck; record: Record }) {
  const [note, setNote] = useState(check.note);
  useEffect(() => setNote(check.note), [check.note]);
  const id = `check-${check.key}`;
  return (
    <li className="person-check">
      <div className="check-line">
        <label htmlFor={id} className="small strong">
          {check.title}
        </label>
        <select
          id={id}
          value={check.result ?? ""}
          aria-describedby={`${id}-about`}
          onChange={(ev) => void record(check.key, (ev.target.value || null) as CheckResult | null, note)}
        >
          <option value="">Not checked</option>
          <option value="ok">No problems</option>
          <option value="problem">Problems found</option>
          <option value="na">Does not apply</option>
        </select>
      </div>
      <p className="hint small" id={`${id}-about`}>
        {check.about}
      </p>
      {check.outdated && (
        <p className="small check-old">
          <AlertTriangle size={13} aria-hidden="true" /> <span>Checked before the last changes.</span>{" "}
          <button type="button" className="link-button" onClick={() => void record(check.key, check.result, note)}>
            Still right <span className="visually-hidden">for {check.title}</span>
          </button>
        </p>
      )}
      {check.result && (
        <input
          type="text"
          className="check-note"
          aria-label={`Note on ${check.title}`}
          placeholder={check.result === "problem" ? "What is wrong, and where?" : "Note (optional)"}
          maxLength={2000}
          value={note}
          onChange={(ev) => setNote(ev.target.value)}
          onBlur={() => note.trim() !== check.note && void record(check.key, check.result, note)}
        />
      )}
    </li>
  );
}

/** What a person has to judge, recorded for the accessibility report, and the report itself. */
export function ReportCard({ doc }: { doc: DocumentInfo }) {
  const [found, setFound] = useState<DocumentChecks | null>(null);
  const [name, setName] = useState("");
  const saves = useSaving((s) => s.saves);
  const reviewer = found?.reviewer ?? "";
  useEffect(() => setName(reviewer), [reviewer]);
  // Again after each save: a check made before it is then out of date.
  useEffect(() => {
    let live = true;
    api
      .checks(doc.id)
      .then((c) => live && setFound(c))
      .catch(() => undefined); // the card stays away; the review works without it
    return () => {
      live = false;
    };
  }, [doc.id, saves]);
  if (!found) return null;

  const failed = (e: unknown) => toast(`Not saved: ${(e as Error).message}`, "error");
  const record: Record = async (key, result, note) => {
    // The check belongs to the review as the reviewer sees it, so edits not saved yet go first.
    if (useReview.getState().dirty) await save();
    await api.recordCheck(doc.id, key, result, note).then(setFound, failed);
  };
  const done = found.checks.filter((c) => c.result).length;
  const exported = doc.export_status === "exported";
  return (
    <CollapsibleCard
      id="report"
      title={
        <>
          Report{" "}
          <span className="count-pill">
            {done}/{found.checks.length}
            <span className="visually-hidden"> checks recorded</span>
          </span>
        </>
      }
    >
      <p className="hint small">
        Software can't judge these. Record what you checked; it goes into a report you can send along with the PDF.
      </p>
      <div>
        <label htmlFor="report-reviewer" className="small strong">
          Reviewer's name (optional)
        </label>
        <input
          id="report-reviewer"
          type="text"
          className="check-note"
          autoComplete="name"
          maxLength={200}
          value={name}
          onChange={(ev) => setName(ev.target.value)}
          onBlur={() => name.trim() !== found.reviewer && void api.nameReviewer(doc.id, name).then(setFound, failed)}
        />
      </div>
      <ul className="check-list" aria-label="Checks by a person">
        {found.checks.map((c) => (
          <CheckRow key={c.key} check={c} record={record} />
        ))}
      </ul>
      {exported ? (
        <a className="btn btn-light btn-block" href={api.reportUrl(doc.id)} download>
          <FileText size={14} aria-hidden="true" /> Download the report
        </a>
      ) : (
        <p className="small">Export the PDF to get its report.</p>
      )}
    </CollapsibleCard>
  );
}
