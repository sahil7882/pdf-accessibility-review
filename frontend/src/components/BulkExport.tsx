import { AlertTriangle, CheckCircle2, Download, FileOutput, Loader2, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { api } from "../api";
import { MOST, useBulkExport } from "../bulkExport";
import type { DocumentInfo } from "../types";

const nPdfs = (n: number) => `${n} PDF${n === 1 ? "" : "s"}`;

/** Pick documents, see what is still open in them, export them, and get one ZIP file. */
export function BulkExport({ docs, refresh }: { docs: DocumentInfo[]; refresh: () => Promise<void> }) {
  const s = useBulkExport();
  const title = useRef<HTMLHeadingElement>(null);
  const { step } = s;
  // Each step takes the place of the one before, with the button that was pressed.
  useEffect(() => {
    if (step !== "off" && step !== "look") title.current?.focus();
  }, [step]);
  // Back from one of the documents: what was open in it may be done.
  const back = useRef(step === "ask");
  useEffect(() => {
    if (back.current) void s.look(docs, refresh, true);
    back.current = false;
  }, []); // eslint-disable-line react-hooks/exhaustive-deps -- once, on arrival
  if (step === "off") return null;

  const ready = docs.filter((d) => d.status === "ready");
  const picked = ready.filter((d) => s.picked.has(d.id));
  const close = () => {
    s.stop();
    // The button that opened this is back when the panel is gone.
    requestAnimationFrame(() => document.getElementById("export-several")?.focus());
  };
  const closeButton = (label: string) => (
    <button type="button" className="btn btn-ghost btn-sm" onClick={close}>
      <X aria-hidden="true" /> {label}
    </button>
  );
  const heading = (text: string) => (
    <h2 ref={title} tabIndex={-1} id="bulk-export-title" className="card-title">
      {text}
    </h2>
  );

  if (step === "pick" || step === "look") {
    const all = ready.slice(0, MOST);
    const tooMany = picked.length > MOST;
    return (
      <section className="bulk-export picking" aria-labelledby="bulk-export-title">
        {heading("Export several PDFs")}
        <p className="hint">
          Tick the documents below. They are tagged and checked one after another, and you get one ZIP file with the tagged
          PDFs and a report for each.
        </p>
        <div className="bulk-row">
          <span role="status" className="bulk-count">
            {step === "look"
              ? `Looking at what is still open: ${s.looked} of ${picked.length}`
              : tooMany
                ? `${nPdfs(picked.length)} picked. At most ${MOST} fit in one ZIP file.`
                : `${nPdfs(picked.length)} picked`}
          </span>
          {step === "pick" && (
            <button type="button" className="btn btn-light btn-sm" onClick={() => s.pick(picked.length ? [] : all.map((d) => d.id))}>
              {picked.length ? "Pick none" : ready.length > MOST ? `Pick the newest ${MOST}` : `Pick all ${ready.length}`}
            </button>
          )}
          {/* Not disabled while busy: a disabled button would lose the focus. */}
          <button
            type="button"
            className="btn btn-dark btn-sm"
            disabled={!picked.length || tooMany}
            aria-disabled={step === "look"}
            onClick={() => step === "pick" && void s.look(docs, refresh)}
          >
            {step === "look" ? <Loader2 className="spin" aria-hidden="true" /> : <FileOutput aria-hidden="true" />} Export
          </button>
          {closeButton("Cancel")}
        </div>
      </section>
    );
  }

  if (step === "ask") {
    const open = picked.filter((d) => s.open.has(d.id));
    const going = picked.length - open.length + open.filter((d) => s.include.has(d.id)).length;
    return (
      <section className="bulk-export" aria-labelledby="bulk-export-title">
        {heading(open.length ? `${nPdfs(open.length)} left out, because something is open` : "Ready to export")}
        {open.length > 0 && (
          <p className="hint">
          Open one to finish its review, or tick it to export it as it is.
          {picked.length > open.length && ` The other ${picked.length - open.length} can be exported.`}
          </p>
        )}
        {open.length > 0 && (
          <ul className="bulk-open" aria-label="Left out" tabIndex={0}>
          {open.map((d) => (
            <li key={d.id}>
              <label>
                <input type="checkbox" checked={s.include.has(d.id)} onChange={(e) => s.setInclude(d.id, e.target.checked)} />
                <span>
                  <span className="visually-hidden">Export all the same: </span>
                  {d.name}
                </span>
              </label>
              <a href={`#/doc/${d.id}`} aria-label={`Open ${d.name}`}>
                Open
              </a>
              <ul>
                {s.open.get(d.id)!.map((why) => (
                  <li key={why}>{why}</li>
                ))}
              </ul>
            </li>
          ))}
          </ul>
        )}
        <div className="bulk-row">
          <button type="button" className="btn btn-dark btn-sm" disabled={!going} onClick={() => void s.run(docs, refresh)}>
            <FileOutput aria-hidden="true" /> {going ? `Export ${nPdfs(going)}` : "Nothing to export"}
          </button>
          {closeButton("Cancel")}
        </div>
      </section>
    );
  }

  const running = s.running.flatMap((id) => docs.filter((d) => d.id === id));
  const done = running.filter((d) => d.export_status === "exported");
  const passed = done.filter((d) => d.export_result?.machine_checks_passed).length;
  const failed = running.filter((d) => d.export_status === "export_failed" || s.refused.has(d.id));
  // One that was changed since is no longer exported, and not on its way either.
  const left = running.filter((d) => d.export_status === "none" && !s.refused.has(d.id));
  const busy = s.starting || running.some((d) => d.export_status === "exporting");
  return (
    <section className="bulk-export" aria-labelledby="bulk-export-title">
      {heading(busy ? `Exporting ${nPdfs(running.length)}` : `${nPdfs(done.length)} exported`)}
      <div role="status">
        {busy ? (
          <p>
            <Loader2 className="spin" aria-hidden="true" /> {done.length + failed.length} of {running.length} done. This goes on
            when you leave this page.
          </p>
        ) : (
          <>
            {done.length > 0 && (
              <p>
                {passed === done.length ? <CheckCircle2 aria-hidden="true" /> : <AlertTriangle aria-hidden="true" />} Machine
                checks passed for {passed} of {done.length}.
                {passed < done.length && " The reports say what was found."}
              </p>
            )}
            {left.length > 0 && <p>Changed since, so not in the ZIP file: {left.map((d) => d.name).join(", ")}.</p>}
          </>
        )}
      </div>
      {failed.length > 0 && (
        <div className="alert alert-error" role="alert">
          <AlertTriangle aria-hidden="true" />
          <div>
            {failed.map((d) => (
              <p key={d.id}>
                {d.name} was not exported: {s.refused.get(d.id) ?? d.export_result?.error ?? "unknown error"}
              </p>
            ))}
          </div>
        </div>
      )}
      {!busy && done.length > 0 && (
        <p className="hint">
          Machine checks cannot judge reading order, alt text quality, heading levels or table headers. A person must still
          confirm those.
        </p>
      )}
      <div className="bulk-row">
        {!busy && done.length > 0 && (
          <a className="btn btn-dark btn-sm" href={api.exportsUrl(done.map((d) => d.id))} download>
            <Download aria-hidden="true" /> Download ZIP file
          </a>
        )}
        {closeButton("Close")}
      </div>
    </section>
  );
}
