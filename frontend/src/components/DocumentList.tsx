import { AlertCircle, AlertTriangle, Check, FileText, LayoutGrid, Loader2, Table as TableIcon, Trash2, Upload, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Switch } from "./Switch";
import { withTransition } from "../motion";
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
  detecting: "Detecting layout",
  proposing: "Proposing structure",
  fonts: "Checking fonts",
  ready: "Ready to review",
  failed: "Failed",
};

type Filter = "All" | "Ready" | "Processing" | "Failed";
const FILTERS: Filter[] = ["All", "Ready", "Processing", "Failed"];

const processing = (d: DocumentInfo) => d.status !== "ready" && d.status !== "failed";
const matches = (d: DocumentInfo, f: Filter) =>
  f === "All" ||
  (f === "Ready" && d.status === "ready") ||
  (f === "Processing" && processing(d)) ||
  (f === "Failed" && d.status === "failed");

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
  return (
    <span className="status">
      {processing(doc) && <Loader2 className="spin" aria-hidden="true" />}
      {STAGE[doc.status] ?? doc.status}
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
  const [file, setFile] = useState<File | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [filter, setFilter] = useState<Filter>("All");
  const [layout, setLayout] = useState<"grid" | "table">("grid");
  const fileInput = useRef<HTMLInputElement>(null);
  const chooseButton = useRef<HTMLButtonElement>(null);
  const uploadButton = useRef<HTMLButtonElement>(null);
  const watching = useRef(new Map<string, () => void>());

  const update = useCallback((doc: DocumentInfo) => {
    setDocs((prev) => (prev ?? []).map((d) => (d.id === doc.id ? doc : d)));
    if (doc.status === "ready") toast(`${doc.name} is ready to review.`);
    if (doc.status === "failed") toast(`${doc.name} failed: ${doc.error ?? "unknown error"}`, "error");
  }, []);

  const watch = useCallback(
    (doc: DocumentInfo) => {
      if (!processing(doc) || watching.current.has(doc.id)) return;
      watching.current.set(doc.id, api.watch(doc.id, update));
    },
    [update],
  );

  useEffect(() => {
    const active = watching.current;
    api
      .list()
      .then((list) => {
        setDocs(list);
        list.forEach(watch);
      })
      .catch((e: Error) => setLoadError(e.message));
    return () => {
      active.forEach((stop) => stop());
      active.clear();
    };
  }, [watch]);

  function choose(f: File | null | undefined) {
    if (!f) return;
    setFile(f);
    setUploadError(null);
  }

  function clear() {
    setFile(null);
    if (fileInput.current) fileInput.current.value = "";
  }

  // "Choose a PDF" and "Upload and detect" take each other's place, so a focus lost with one goes to the other.
  const hadFile = useRef(false);
  useEffect(() => {
    if (document.activeElement === document.body) {
      if (file && !hadFile.current) uploadButton.current?.focus();
      if (!file && hadFile.current) chooseButton.current?.focus();
    }
    hadFile.current = file !== null;
  }, [file]);

  async function onUpload(event?: React.FormEvent) {
    event?.preventDefault();
    if (!file || busy) return;
    setBusy(true);
    setUploadError(null);
    try {
      const doc = await api.upload(file);
      withTransition(() => setDocs((prev) => [doc, ...(prev ?? [])]));
      toast(`${doc.name} uploaded. Detecting its structure on this computer.`, "info");
      watch(doc);
      clear();
    } catch (e) {
      setUploadError(`Upload failed: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function onDelete(doc: DocumentInfo) {
    try {
      await api.remove(doc.id);
      forgetReview(doc.id);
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
          aria-label="Add a PDF"
          onSubmit={onUpload}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            choose(e.dataTransfer.files?.[0]);
          }}
        >
          <input
            id="pdf-file"
            ref={fileInput}
            type="file"
            accept="application/pdf,.pdf"
            className="visually-hidden"
            tabIndex={-1}
            aria-hidden="true"
            onChange={(e) => choose(e.target.files?.[0])}
          />
          {file ? (
            <>
              <p className="chosen-file">
                <FileText aria-hidden="true" />
                <span>{file.name}</span>
              </p>
              <div className="dropzone-actions">
                <button type="button" className="btn btn-ghost" aria-label={`Clear ${file.name}`} onClick={clear} disabled={busy}>
                  <X aria-hidden="true" />
                  Clear
                </button>
                {/* Not disabled while busy: a disabled button would lose the focus. */}
                <button type="submit" ref={uploadButton} className="btn btn-dark" aria-disabled={busy}>
                  {busy ? <Loader2 className="spin" aria-hidden="true" /> : <Upload aria-hidden="true" />}
                  {busy ? "Uploading…" : "Upload and detect"}
                </button>
              </div>
            </>
          ) : (
            <>
              <div>
                <p className="strong">Drop a PDF here</p>
                <p className="hint">
                  Its <Tag type="H" text="H1" /> headings, <Tag type="P" text="P" /> paragraphs, <Tag type="L" text="L" /> lists,{" "}
                  <Tag type="Table" text="Table" /> tables and <Tag type="Figure" text="Figure" /> pictures are found on this computer.
                  {cloud && " AI is on: page crops can go to the provider in Settings."}
                </p>
              </div>
              <button type="button" ref={chooseButton} className="btn btn-dark" onClick={() => fileInput.current?.click()}>
                Choose a PDF
              </button>
            </>
          )}
          {uploadError && (
            <p className="alert alert-error" role="alert">
              <AlertCircle aria-hidden="true" />
              {uploadError}
            </p>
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
                  <h2 className="card-title" title={d.name}>
                    {d.name}
                  </h2>
                  <p className="doc-meta">
                    {pagesOf(d) && <span>{pagesOf(d)}</span>}
                    <Status doc={d} />
                  </p>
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
                  <th scope="col">
                    <span className="visually-hidden">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {onScreen.map((d) => (
                  <tr key={d.id}>
                    <th scope="row">
                      {d.status === "ready" ? <a href={`#/doc/${d.id}`}>{d.name}</a> : d.name}
                      {d.status === "failed" && d.error && <div className="error-text small">{d.error}</div>}
                    </th>
                    <td className="number-cell">{d.pages ?? "—"}</td>
                    <td>
                      <Status doc={d} />
                    </td>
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
