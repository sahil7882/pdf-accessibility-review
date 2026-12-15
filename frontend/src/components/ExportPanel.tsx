import { AlertCircle, AlertTriangle, CheckCircle2, Download, FileOutput, Loader2, RotateCcw } from "lucide-react";
import { api } from "../api";
import type { DocumentInfo } from "../types";

interface Props {
  doc: DocumentInfo;
  startError: string | null;
  onExport: () => void;
}

const REMINDER =
  "Machine checks cannot judge reading order, alt text quality, heading levels or table headers. A person must still confirm those before the document is called accessible.";

/** Export the tagged PDF and show what the machine checks found. Wording follows D5: a pass is
 * "machine checks passed", never a claim that the document is accessible. */
export function ExportPanel({ doc, startError, onExport }: Props) {
  const exporting = doc.export_status === "exporting";
  const r = doc.export_result;
  const failed = Object.entries(r?.ua1_failed ?? {});
  return (
    <section className="card" aria-labelledby="export-heading">
      <div className="card-body stack-sm">
        <h2 id="export-heading" className="mono-title">
          Export and checks
        </h2>
        <button type="button" className="btn btn-dark btn-block" onClick={onExport} disabled={exporting}>
          {exporting ? (
            <Loader2 size={14} className="spin" aria-hidden="true" />
          ) : (
            <FileOutput size={14} aria-hidden="true" />
          )}
          {exporting ? "Exporting and checking…" : "Export tagged PDF"}
        </button>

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
              <AlertCircle size={16} aria-hidden="true" /> Export could not start: {startError}
            </p>
          )}
        </div>

        {doc.export_status === "export_failed" && (
          <div className="result-box bad">
            <p className="result-title">
              <AlertCircle size={16} aria-hidden="true" /> Export failed
            </p>
            <p className="mono-small">{r?.error ?? "unknown error"}</p>
            <button type="button" className="btn btn-danger btn-sm" onClick={onExport}>
              <RotateCcw size={14} aria-hidden="true" /> Retry export
            </button>
          </div>
        )}

        {doc.export_status === "exported" && r && (
          <div className={`result-box ${r.machine_checks_passed ? "good" : "bad"}`}>
            {r.machine_checks_passed ? (
              <p className="result-title">
                <CheckCircle2 size={16} aria-hidden="true" /> Machine checks passed (veraPDF, PDF/UA-1)
              </p>
            ) : (
              <>
                <p className="result-title">
                  <AlertTriangle size={16} aria-hidden="true" /> Machine checks found {failed.length} failed rule
                  {failed.length === 1 ? "" : "s"} (veraPDF, PDF/UA-1)
                </p>
                <ul className="rule-list">
                  {failed.map(([rule, text]) => (
                    <li key={rule}>
                      <code>{rule}</code> <span>{text}</span>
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
            <p className="small">{REMINDER}</p>
            <a className="btn btn-light btn-block" href={api.exportUrl(doc.id)} download>
              <Download size={14} aria-hidden="true" /> Download tagged PDF
            </a>
          </div>
        )}
      </div>
    </section>
  );
}
