import { AlertCircle, AlertTriangle, Check, FileOutput, FileText, LayoutGrid, Loader2, Table as TableIcon, Trash2, Upload, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Switch } from "./Switch";
import { withTransition } from "../motion";
import { useBulkExport } from "../bulkExport";
import { BulkExport } from "./BulkExport";
import { PageProof } from "./PageProof";
import { Pager, pageSlice } from "./Pager";
import { api } from "../api";
import { privacyLine, useAi } from "../aiSettings";
import { forgetReview } from "../saving";
import { toast } from "../toasts";
import type { DocumentInfo } from "../types";
import { TopNav } from "./Shell";

const STAGE: Record<string, string> = {
  queued: "Waiting",
  recognising: "Reading scanned pages",
  detecting: "Detecting layout",
  proposing: "Proposing structure",
  fonts: "Checking fonts",
  ready: "Ready to review",
  failed: "Failed",
};

type Filter = "All" | "Ready" | "Processing" | "Failed";
const FILTERS: Filter[] = ["All", "Ready", "Processing", "Failed"];

const exporting = (d: DocumentInfo) => d.export_status === "exporting";
const processing = (d: DocumentInfo) => d.status !== "ready" && d.status !== "failed";
const matches = (d: DocumentInfo, f: Filter) =>
  f === "All" ||
  (f === "Ready" && d.status === "ready") ||
  (f === "Processing" && processing(d)) ||
  (f === "Failed" && d.status === "failed");

/** "today, 14:05", "yesterday" or a date: when a document last changed. */
export function when(seconds: number, now = new Date()): string {
  const then = new Date(seconds * 1000);
  const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((day(now) - day(then)) / 86_400_000);
  if (days === 0) return `today, ${then.toLocaleTimeString("en", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" })}`;
  if (days === 1) return "yesterday";
  return then.toLocaleDateString("en", { day: "numeric", month: "short", year: "numeric" });
}

/** How far the review of a document is, and when it last changed. */
function Progress({ doc }: { doc: DocumentInfo }) {
  const { elements = 0, checked = 0 } = doc.review ?? {};
  if (doc.status !== "ready" || !elements) return null;
  return (
    <span className="doc-progress">
      <span>
        {checked} of {elements} checked
      </span>
      <span className="progress-track" aria-hidden="true">
        <span style={{ transform: `scaleX(${checked / elements})` }} />
      </span>
    </span>
  );
}

/** Files that can't be PDFs, by name or type: a dropped folder or picture. */
const isPdf = (f: File) => f.type === "application/pdf" || /\.pdf$/i.test(f.name);
const nFiles = (n: number) => `${n} PDF${n === 1 ? "" : "s"}`;

/** How often the list is asked for while documents are processed. One request covers them all: a
 * connection for each would use up the few a browser opens to one server. */
const POLL_MS = 1500;

function ExportBadge({ doc }: { doc: DocumentInfo }) {
  const passed = doc.export_result?.machine_checks_passed;
  return (
    <span className={`pill ${passed ? "pill-ok" : "pill-warn"}`}>
      {passed ? <Check aria-hidden="true" /> : <AlertTriangle aria-hidden="true" />}
      {passed ? "Exported · machine checks passed" : "Exported · checks found problems"}
    </span>
  );
}

function Status({ doc }: { doc: DocumentInfo }) {
  if (doc.status === "failed")
    return (
      <span className="pill pill-danger">
        <AlertTriangle aria-hidden="true" />
        Failed
      </span>
    );
  if (doc.status === "ready" && doc.export_status === "exported") return <ExportBadge doc={doc} />;
  if (doc.status === "ready" && doc.export_status === "export_failed")
    return (
      <span className="pill pill-danger">
        <AlertTriangle aria-hidden="true" />
        Export failed
      </span>
    );
  return (
    <span className="status">
      {(processing(doc) || exporting(doc)) && <Loader2 className="spin" aria-hidden="true" />}
      {exporting(doc) ? "Exporting" : (STAGE[doc.status] ?? doc.status)}
    </span>
  );
}

const pagesOf = (d: DocumentInfo) => (d.pages ? `${d.pages} ${d.pages === 1 ? "page" : "pages"}` : null);

function DeleteControl({ doc, onDelete }: { doc: DocumentInfo; onDelete: (d: DocumentInfo) => void }) {
  const [confirming, setConfirming] = useState(false);
  const yes = useRef<HTMLButtonElement>(null);
  const bin = useRef<HTMLButtonElement>(null);
  const asked = useRef(false);
  useEffect(() => {
    if (confirming) yes.current?.focus();
    else if (asked.current) bin.current?.focus(); // back to where the question came from
    asked.current = confirming;
  }, [confirming]);
  if (!confirming)
    return (
      <button
        type="button"
        ref={bin}
        className="icon-button"
        onClick={() => setConfirming(true)}
        aria-label={`Delete ${doc.name}`}
      >
        <Trash2 aria-hidden="true" />
      </button>
    );
  return (
    <span
      className="confirm-delete"
      role="group"
      aria-label={`Delete ${doc.name} and all its files?`}
      onKeyDown={(e) => e.key === "Escape" && setConfirming(false)}
    >
      <span aria-hidden="true">Delete?</span>
      <button type="button" ref={yes} className="btn btn-danger btn-sm" onClick={() => onDelete(doc)}>
        Yes, delete
      </button>
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setConfirming(false)}>
        Cancel
      </button>
    </span>
  );
}

/** While documents are picked for an export: whether this one is. */
function PickBox({ doc }: { doc: DocumentInfo }) {
  const step = useBulkExport((s) => s.step);
  const picked = useBulkExport((s) => s.picked);
  const pick = useBulkExport((s) => s.pick);
  if (step !== "pick" || doc.status !== "ready") return null;
  return (
    <input
      type="checkbox"
      className="pick-doc"
      aria-label={`Export ${doc.name}`}
      checked={picked.has(doc.id)}
      onChange={(e) => pick(e.target.checked ? [...picked, doc.id] : [...picked].filter((id) => id !== doc.id))}
    />
  );
}

/** The same margin tag as in the workbench. The word after it says what it means. */
function Tag({ type, text }: { type: string; text: string }) {
  return (
    <span className={`tag-badge t-${type}`} aria-hidden="true">
      {text}
    </span>
  );
}

// Three cards a row, four rows a page.
const DOCS_PER_PAGE = 12;

export function DocumentList() {
  const [docs, setDocs] = useState<DocumentInfo[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [uploadError, setUploadError] = useState<string[]>([]);
  const [upload, setUpload] = useState<{ at: number; of: number } | null>(null);
  const busy = upload !== null;
  const [dragging, setDragging] = useState(false);
  const [filter, setFilter] = useState<Filter>("All");
  const [layout, setLayout] = useState<"grid" | "table">("grid");
  const fileInput = useRef<HTMLInputElement>(null);
  const chooseButton = useRef<HTMLButtonElement>(null);
  const uploadButton = useRef<HTMLButtonElement>(null);
  // Counts the changes made here: a list asked for before one of them is out of date.
  const changes = useRef(0);

  const refresh = useCallback(async () => {
    const at = changes.current;
    const list = await api.list();
    if (at === changes.current) setDocs(list);
  }, []);

  useEffect(() => {
    refresh().catch((e: Error) => setLoadError(e.message));
    // Documents can also be added from the command line.
    const again = () => void refresh().catch(() => {});
    window.addEventListener("focus", again);
    return () => window.removeEventListener("focus", again);
  }, [refresh]);

  // Say what finished since the last list.
  const before = useRef(new Map<string, string>());
  useEffect(() => {
    if (!docs) return;
    const changed = docs.filter((d) => (before.current.get(d.id) ?? d.status) !== d.status);
    const ready = changed.filter((d) => d.status === "ready");
    const failed = changed.filter((d) => d.status === "failed");
    if (ready.length) toast(ready.length === 1 ? `${ready[0].name} is ready to review.` : `${nFiles(ready.length)} are ready to review.`);
    if (failed.length)
      toast(failed.length === 1 ? `${failed[0].name} failed: ${failed[0].error ?? "unknown error"}` : `${nFiles(failed.length)} failed.`, "error");
    before.current = new Map(docs.map((d) => [d.id, d.status]));
  }, [docs]);

  const waiting = docs?.some((d) => processing(d) || exporting(d)) ?? false;
  useEffect(() => {
    if (!waiting) return;
    const timer = window.setInterval(() => void refresh().catch(() => {}), POLL_MS);
    return () => window.clearInterval(timer);
  }, [waiting, refresh]);

  function choose(chosen: Iterable<File> | null | undefined) {
    const all = [...(chosen ?? [])];
    if (!all.length) return;
    const pdfs = all.filter(isPdf);
    const others = all.filter((f) => !isPdf(f));
    if (pdfs.length) setFiles(pdfs);
    setUploadError(others.length ? [`Left out, not a PDF: ${others.map((f) => f.name).join(", ")}`] : []);
  }

  function clear() {
    setFiles([]);
    if (fileInput.current) fileInput.current.value = "";
  }

  // "Choose PDFs" and "Upload and detect" take each other's place, so a focus lost with one goes to the other.
  const hadFile = useRef(false);
  useEffect(() => {
    if (document.activeElement === document.body) {
      if (files.length && !hadFile.current) uploadButton.current?.focus();
      if (!files.length && hadFile.current) chooseButton.current?.focus();
    }
    hadFile.current = files.length > 0;
  }, [files]);

  async function onUpload(event?: React.FormEvent) {
    event?.preventDefault();
    if (!files.length || busy) return;
    setUploadError([]);
    const failed: { file: File; why: string }[] = [];
    const added: DocumentInfo[] = [];
    for (const [i, file] of files.entries()) {
      setUpload({ at: i + 1, of: files.length });
      try {
        const doc = await api.upload(file);
        added.push(doc);
        changes.current++;
        withTransition(() => setDocs((prev) => [doc, ...(prev ?? [])]));
      } catch (e) {
        failed.push({ file, why: (e as Error).message });
      }
    }
    setUpload(null);
    if (added.length)
      toast(`${added.length === 1 ? added[0].name : nFiles(added.length)} uploaded. Detecting structure on this computer.`, "info");
    // What failed stays chosen, to try again.
    setUploadError(failed.map(({ file, why }) => `${file.name} was not uploaded: ${why}`));
    if (failed.length) setFiles(failed.map((f) => f.file));
    else clear();
  }

  async function onDelete(doc: DocumentInfo) {
    try {
      await api.remove(doc.id);
      forgetReview(doc.id);
      changes.current++;
      withTransition(() => setDocs((prev) => (prev ?? []).filter((d) => d.id !== doc.id)));
      toast(`${doc.name} deleted.`, "info");
      document.getElementById("main")?.focus({ preventScroll: true }); // the button pressed is gone
    } catch (e) {
      toast(`Could not delete ${doc.name}: ${(e as Error).message}`, "error");
    }
  }

  const shown = useMemo(() => (docs ?? []).filter((d) => matches(d, filter)), [docs, filter]);
  const [listPage, setListPage] = useState(0);
  useEffect(() => setListPage(0), [filter]);
  const { start, end } = pageSlice(shown.length, DOCS_PER_PAGE, listPage);
  const onScreen = shown.slice(start, end);
  const counts = useMemo(
    () => Object.fromEntries(FILTERS.map((f) => [f, (docs ?? []).filter((d) => matches(d, f)).length])),
    [docs],
  );

  const bulk = useBulkExport((s) => s.step);
  const startBulk = useBulkExport((s) => s.start);
  const anyReady = (counts.Ready ?? 0) > 0;

  const cloud = privacyLine(useAi((s) => s.settings)).cloud;

  return (
    <div className="screen screen-documents">
      <TopNav view="documents" />

      <main id="main" tabIndex={-1} className="page-width stack">
        <div className="page-intro">
          <h1 className="page-title">Documents</h1>
          <p>Check and correct the tags a screen reader follows, then save a tagged copy of your PDF</p>
        </div>

        <form
          className={`dropzone${dragging ? " dragging" : ""}`}
          aria-label="Add PDFs"
          onSubmit={onUpload}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            if (!busy) choose(e.dataTransfer.files);
          }}
        >
          <input
            id="pdf-file"
            ref={fileInput}
            type="file"
            accept="application/pdf,.pdf"
            multiple
            className="visually-hidden"
            tabIndex={-1}
            aria-hidden="true"
            onChange={(e) => choose(e.target.files)}
          />
          {files.length > 0 ? (
            <>
              {files.length === 1 ? (
                <p className="chosen-file">
                  <FileText aria-hidden="true" />
                  <span>{files[0].name}</span>
                </p>
              ) : (
                <div className="chosen-files">
                  <p className="strong" id="chosen-files-label">
                    {nFiles(files.length)} chosen
                  </p>
                  {/* Focusable: a long list scrolls, and the keyboard must reach it. */}
                  <ul tabIndex={0} aria-labelledby="chosen-files-label">
                    {files.map((f, i) => (
                      <li key={i}>{f.name}</li>
                    ))}
                  </ul>
                </div>
              )}
              <div className="dropzone-actions">
                <button type="button" className="btn btn-ghost" aria-label={`Clear ${files.length === 1 ? files[0].name : "the chosen PDFs"}`} onClick={clear} disabled={busy}>
                  <X aria-hidden="true" />
                  Clear
                </button>
                {/* Not disabled while busy: a disabled button would lose the focus. */}
                <button type="submit" ref={uploadButton} className="btn btn-dark" aria-disabled={busy}>
                  {busy ? <Loader2 className="spin" aria-hidden="true" /> : <Upload aria-hidden="true" />}
                  {!upload ? "Upload and detect" : upload.of > 1 ? `Uploading ${upload.at} of ${upload.of}…` : "Uploading…"}
                </button>
              </div>
            </>
          ) : (
            <>
              <div>
                <p className="strong">Drop PDFs here</p>
                <p className="hint">
                  Their <Tag type="H" text="H1" /> headings, <Tag type="P" text="P" /> paragraphs, <Tag type="L" text="L" /> lists,{" "}
                  <Tag type="Table" text="Table" /> tables and <Tag type="Figure" text="Figure" /> pictures are found on this computer.
                  {cloud && " AI is on: page crops can go to the provider in Settings."}
                </p>
              </div>
              <button type="button" ref={chooseButton} className="btn btn-dark" onClick={() => fileInput.current?.click()}>
                Choose PDFs
              </button>
            </>
          )}
          {uploadError.length > 0 && (
            <div className="alert alert-error" role="alert">
              <AlertCircle aria-hidden="true" />
              <div>
                {uploadError.map((line) => (
                  <p key={line}>{line}</p>
                ))}
              </div>
            </div>
          )}
        </form>

        {docs !== null && docs.length > 0 && (
          <div className="list-bar">
            <div className="filter-pills" role="group" aria-label="Show documents">
              {FILTERS.map((f) => (
                <button key={f} type="button" className="pill-button" aria-pressed={filter === f} onClick={() => withTransition(() => setFilter(f))}>
                  {f} <span className="count">{counts[f] ?? 0}</span>
                </button>
              ))}
            </div>
            {bulk === "off" && anyReady && (
              <button type="button" id="export-several" className="btn btn-light btn-sm" onClick={startBulk}>
                <FileOutput aria-hidden="true" /> Export several
              </button>
            )}
            <a className="btn btn-light btn-sm list-report" href={api.overviewUrl} download title="One page with where every document stands">
              <FileText aria-hidden="true" /> Overview report
            </a>
            <Switch className="segmented" aria-label="Layout">
              <button type="button" aria-pressed={layout === "grid"} onClick={() => withTransition(() => setLayout("grid"))}>
                <LayoutGrid aria-hidden="true" /> Grid
              </button>
              <button type="button" aria-pressed={layout === "table"} onClick={() => withTransition(() => setLayout("table"))}>
                <TableIcon aria-hidden="true" /> Table
              </button>
            </Switch>
          </div>
        )}

        {docs !== null && <BulkExport docs={docs} refresh={refresh} />}

        {loadError ? (
          <p className="alert alert-error" role="alert">
            <AlertCircle aria-hidden="true" />
            Could not load documents: {loadError}
          </p>
        ) : docs === null ? (
          <p className="hint" role="status">
            Loading…
          </p>
        ) : shown.length === 0 ? (
          <div className="empty-list">
            <h2 className="card-title">{docs.length === 0 ? "No documents yet" : `No ${filter.toLowerCase()} documents`}</h2>
            <p className="hint">
              {docs.length === 0 ? "PDFs you add are listed here, with how far each one has got" : "Choose another filter to see the rest"}
            </p>
          </div>
        ) : layout === "grid" ? (
          <ul className="doc-grid" aria-label="Documents">
            {onScreen.map((d) => (
              <li key={d.id} className="doc-card" style={{ viewTransitionName: `doc-${d.id}` }}>
                <PageProof id={d.id} />
                <div className="doc-card-body">
                  <div className="doc-card-head">
                    <PickBox doc={d} />
                    <h2 className="card-title" title={d.name}>
                      {d.name}
                    </h2>
                  </div>
                  <p className="doc-meta">
                    {pagesOf(d) && <span>{pagesOf(d)}</span>}
                    <Status doc={d} />
                  </p>
                  <Progress doc={d} />
                  <p className="doc-meta">Changed {when(d.updated)}</p>
                  {d.status === "failed" && d.error && <p className="error-text small">{d.error}</p>}
                  <div className="doc-card-foot">
                    {d.status === "ready" && (
                      <a className="btn btn-light" href={`#/doc/${d.id}`} aria-label={`Open ${d.name}`}>
                        Open
                      </a>
                    )}
                    <DeleteControl doc={d} onDelete={onDelete} />
                  </div>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <div className="table-card">
            <table className="doc-table">
              <caption className="visually-hidden">Uploaded documents</caption>
              <thead>
                <tr>
                  <th scope="col">Document</th>
                  <th scope="col" className="number-cell">
                    Pages
                  </th>
                  <th scope="col">Status</th>
                  <th scope="col">Review</th>
                  <th scope="col">Changed</th>
                  <th scope="col">
                    <span className="visually-hidden">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {onScreen.map((d) => (
                  <tr key={d.id}>
                    <th scope="row">
                      <PickBox doc={d} />
                      {d.status === "ready" ? <a href={`#/doc/${d.id}`}>{d.name}</a> : d.name}
                      {d.status === "failed" && d.error && <div className="error-text small">{d.error}</div>}
                    </th>
                    <td className="number-cell">{d.pages ?? "—"}</td>
                    <td>
                      <Status doc={d} />
                    </td>
                    <td>
                      <Progress doc={d} />
                    </td>
                    <td className="when-cell">{when(d.updated)}</td>
                    <td className="actions-cell">
                      <DeleteControl doc={d} onDelete={onDelete} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <Pager label="Document list pages" total={shown.length} size={DOCS_PER_PAGE} index={listPage} onChange={(p) => withTransition(() => setListPage(p))} />
      </main>
    </div>
  );
}
