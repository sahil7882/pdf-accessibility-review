import { useEffect, useState } from "react";
import { api } from "../api";
import type { DocumentInfo } from "../types";

interface Props {
  doc: DocumentInfo;
  /** Saves the review if it has unsaved changes; resolves false if saving failed. */
  saveFirst: () => Promise<boolean>;
  onChange: (doc: DocumentInfo) => void;
}

/** Export the tagged PDF and show what the machine checks found. Wording follows D5: a pass is
 * "machine checks passed", never a claim that the document is accessible. */
export function ExportPanel({ doc, saveFirst, onChange }: Props) {
  const [error, setError] = useState<string | null>(null);
  const exporting = doc.export_status === "exporting";

  useEffect(() => {
    if (!exporting) return;
    return api.watch(doc.id, onChange);
  }, [doc.id, exporting, onChange]);

  async function start() {
    setError(null);
    if (!(await saveFirst())) return;
    try {
      onChange(await api.startExport(doc.id));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const r = doc.export_result;
  const failed = Object.entries(r?.ua1_failed ?? {});
  return (
    <section className="export-panel" aria-labelledby="export-heading">
      <h2 id="export-heading">Export</h2>
      <button type="button" onClick={start} disabled={exporting}>
        {exporting ? "Exporting…" : "Export tagged PDF"}
      </button>
      <div role="status" className="status-line">
        {exporting && "Writing tags and running veraPDF. This takes a few seconds."}
        {error && <span className="error-text">Export could not start: {error}</span>}
      </div>
      {doc.export_status === "export_failed" && (
        <p className="error-text">Export failed: {r?.error ?? "unknown error"}</p>
      )}
      {doc.export_status === "exported" && r && (
        <div className="export-result">
          {r.machine_checks_passed ? (
            <p className="ok-text">
              <strong>Machine checks passed</strong> (veraPDF, PDF/UA-1).
            </p>
          ) : (
            <>
              <p className="error-text">
                <strong>Machine checks found {failed.length} failed rule(s)</strong> (veraPDF, PDF/UA-1):
              </p>
              <ul>
                {failed.map(([rule, text]) => (
                  <li key={rule}>
                    <code>{rule}</code> {text}
                  </li>
                ))}
              </ul>
            </>
          )}
          {!!r.fidelity_problems?.length && (
            <>
              <p className="error-text">The page content changed (this is a bug, please report it):</p>
              <ul>
                {r.fidelity_problems.map((p) => (
                  <li key={p}>{p}</li>
                ))}
              </ul>
            </>
          )}
          {!!r.writer_warnings?.length && (
            <details>
              <summary>Writer warnings ({r.writer_warnings.length})</summary>
              <ul>
                {r.writer_warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </details>
          )}
          {!!r.merged?.length && (
            <p className="hint">Merged across pages: {r.merged.join("; ")}</p>
          )}
          <p className="hint">
            Machine checks cannot judge reading order, alt text quality, heading levels or table
            headers. A person must still confirm those before the document is called accessible.
          </p>
          <a className="button-link" href={api.exportUrl(doc.id)} download>
            Download tagged PDF
          </a>
        </div>
      )}
    </section>
  );
}
