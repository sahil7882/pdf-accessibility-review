import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  ArrowUpRight,
  Check,
  FileText,
  FolderOpen,
  LayoutGrid,
  Loader2,
  Table as TableIcon,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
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
const ACCENTS = ["ube", "pistachio", "banoffee"] as const;

const processing = (d: DocumentInfo) => d.status !== "ready" && d.status !== "failed";
const matches = (d: DocumentInfo, f: Filter) =>
  f === "All" ||
  (f === "Ready" && d.status === "ready") ||
  (f === "Processing" && processing(d)) ||
  (f === "Failed" && d.status === "failed");

function ExportBadge({ doc }: { doc: DocumentInfo }) {
  if (doc.export_status !== "exported") return null;
  const passed = doc.export_result?.machine_checks_passed;
  return (
    <span className={`pill ${passed ? "pill-ok" : "pill-warn"}`}>
      {passed ? <Check size={11} aria-hidden="true" /> : <AlertTriangle size={11} aria-hidden="true" />}
      {passed ? "Exported · machine checks passed" : "Exported · checks found problems"}
    </span>
  );
}

function StatusBadge({ doc }: { doc: DocumentInfo }) {
  if (doc.status === "ready")
    return (
      <span className="pill pill-dark">
        <span className="dot" aria-hidden="true" />
        Ready to review
      </span>
    );
  if (doc.status === "failed")
    return (
      <span className="pill pill-danger">
        <AlertTriangle size={11} aria-hidden="true" />
        Failed
      </span>
    );
  return (
    <span className="pill pill-light">
      <Loader2 size={11} className="spin" aria-hidden="true" />
      {STAGE[doc.status] ?? doc.status}
    </span>
  );
}

function DeleteControl({ doc, onDelete }: { doc: DocumentInfo; onDelete: (d: DocumentInfo) => void }) {
  const [confirming, setConfirming] = useState(false);
  const yes = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (confirming) yes.current?.focus();
  }, [confirming]);
  if (!confirming)
    return (
      <button
        type="button"
        className="icon-button"
        onClick={() => setConfirming(true)}
        aria-label={`Delete ${doc.name}`}
      >
        <Trash2 size={15} aria-hidden="true" />
      </button>
    );
  return (
    <span className="confirm-delete" role="group" aria-label={`Delete ${doc.name} and all its files?`}>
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

  async function onUpload(event?: React.FormEvent) {
    event?.preventDefault();
    if (!file) {
      setUploadError("Choose a PDF file first.");
      return;
    }
    setBusy(true);
    setUploadError(null);
    try {
      const doc = await api.upload(file);
      setDocs((prev) => [doc, ...(prev ?? [])]);
      toast(`${doc.name} uploaded. Detecting its structure on this computer.`, "info");
      watch(doc);
      setFile(null);
      if (fileInput.current) fileInput.current.value = "";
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
      setDocs((prev) => (prev ?? []).filter((d) => d.id !== doc.id));
      toast(`${doc.name} deleted.`, "info");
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
      <TopNav
        view="documents"
        actions={
          <button type="button" className="btn btn-dark" onClick={() => fileInput.current?.click()}>
            <Upload size={14} aria-hidden="true" />
            Upload PDF
          </button>
        }
      />

      <main id="main" tabIndex={-1}>
        <section className="hero page-width">
          <p className="kicker">
            {cloud
              ? "Review workbench · AI is on: page crops can go to the provider in Settings"
              : "Local review workbench · documents stay on this computer"}
          </p>
          <div className="hero-row">
            <h1 className="display">On the desk</h1>
            <p className="editorial quote">
              “Structure proposed by the machine, checked by veraPDF, confirmed by a person.
              {cloud ? "" : " Nothing leaves your computer."}”
            </p>
          </div>
        </section>

        <div className="marquee" aria-hidden="true">
          <div className="marquee-track">
            {[0, 1].map((n) => (
              <span key={n} className="marquee-group">
                <span className="outline">{cloud ? "AI suggestions on" : "Local only"}</span>
                <span className="star">✦</span>
                <span>{cloud ? "A person checks every suggestion" : "Documents stay on this computer"}</span>
                <span className="star">✦</span>
                <span className="outline">Machine checks by veraPDF</span>
                <span className="star">✦</span>
                <span>A person confirms the rest</span>
                <span className="star">✦</span>
              </span>
            ))}
          </div>
        </div>

        <div className="page-width stack">
          <form
            className={`dropzone${dragging ? " dragging" : ""}`}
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
            <div className="dropzone-text">
              <span className="tile-icon" aria-hidden="true">
                <Upload size={20} />
              </span>
              <div>
                <h2 className="card-title">PDF to make accessible</h2>
                <p className="hint">
                  Drop an untagged PDF here or choose a file. Headings, lists, tables and reading order are
                  detected on this computer.
                </p>
                {file && (
                  <span className="file-chip">
                    <FileText size={12} aria-hidden="true" />
                    {file.name}
                    <button type="button" aria-label={`Clear ${file.name}`} onClick={() => setFile(null)}>
                      <X size={12} aria-hidden="true" />
                    </button>
                  </span>
                )}
              </div>
            </div>
            <div className="dropzone-actions">
              <button type="button" className="btn btn-light" onClick={() => fileInput.current?.click()}>
                <FolderOpen size={14} aria-hidden="true" />
                Choose file
              </button>
              <button type="submit" className="btn btn-dark" disabled={busy}>
                {busy && <Loader2 size={14} className="spin" aria-hidden="true" />}
                {busy ? "Uploading…" : "Upload and detect"}
                {!busy && <ArrowRight size={14} aria-hidden="true" />}
              </button>
            </div>
            {uploadError && (
              <p className="alert alert-error" role="alert">
                <AlertCircle size={16} aria-hidden="true" />
                {uploadError}
              </p>
            )}
          </form>

          <div className="list-bar">
            <div className="filter-pills" role="group" aria-label="Show documents">
              {FILTERS.map((f) => (
                <button
                  key={f}
                  type="button"
                  className="pill-button"
                  aria-pressed={filter === f}
                  onClick={() => setFilter(f)}
                >
                  {f} <span className="count">{counts[f] ?? 0}</span>
                </button>
              ))}
            </div>
            <div className="segmented small" role="group" aria-label="Layout">
              <button type="button" aria-pressed={layout === "grid"} onClick={() => setLayout("grid")}>
                <LayoutGrid size={14} aria-hidden="true" /> Grid
              </button>
              <button type="button" aria-pressed={layout === "table"} onClick={() => setLayout("table")}>
                <TableIcon size={14} aria-hidden="true" /> Table
              </button>
            </div>
          </div>

          {loadError ? (
            <p className="alert alert-error" role="alert">
              <AlertCircle size={16} aria-hidden="true" />
              Could not load documents: {loadError}
            </p>
          ) : docs === null ? (
            <p className="hint" role="status">
              Loading…
            </p>
          ) : shown.length === 0 ? (
            <div className="empty-card">
              <span className="empty-icon" aria-hidden="true">
                <FileText size={28} />
              </span>
              <p className="kicker">
                {docs.length === 0 ? "00 / 00 — the desk is empty" : `No ${filter.toLowerCase()} documents`}
              </p>
              <h2 className="editorial">
                {docs.length === 0
                  ? "No documents yet. Upload an untagged PDF to start."
                  : "Nothing to show with this filter."}
              </h2>
              <p className="hint">Layout detection, review and veraPDF checks all run on this computer.</p>
            </div>
          ) : layout === "grid" ? (
            <ul className="doc-grid" aria-label="Documents">
              {onScreen.map((d, at) => {
                const i = start + at;
                const accent =
                  d.status === "failed" ? "cherry" : d.status === "ready" ? ACCENTS[i % 3] : "slate";
                return (
                  <li key={d.id} className={`doc-card accent-${accent}`}>
                    <span className="watermark" aria-hidden="true" data-mark={String(i + 1).padStart(2, "0")} />
                    <div className="doc-card-body">
                      <div className="pill-row">
                        <span className="pill pill-light">
                          {d.pages ? `${d.pages} ${d.pages === 1 ? "page" : "pages"}` : "— pages"}
                        </span>
                        <StatusBadge doc={d} />
                        <ExportBadge doc={d} />
                      </div>
                      <h2 className="doc-card-title">{d.name.replace(/\.pdf$/i, "").replace(/[_-]+/g, " ")}</h2>
                      <p className="mono-small">{d.name}</p>
                      {d.status === "failed" && d.error && <p className="error-box">{d.error}</p>}
                    </div>
                    <div className="doc-card-foot">
                      {d.status === "ready" ? (
                        <a className="btn btn-dark btn-sm" href={`#/doc/${d.id}`} aria-label={`Open workbench: ${d.name}`}>
                          Open workbench
                          <ArrowUpRight size={14} aria-hidden="true" />
                        </a>
                      ) : (
                        <span className="mono-small upper">
                          {processing(d) ? "Processing on this computer…" : "Cannot open"}
                        </span>
                      )}
                      <DeleteControl doc={d} onDelete={onDelete} />
                    </div>
                  </li>
                );
              })}
            </ul>
          ) : (
            <div className="table-card">
              <table className="doc-table">
                <caption className="visually-hidden">Uploaded documents</caption>
                <thead>
                  <tr>
                    <th scope="col">Document</th>
                    <th scope="col">Pages</th>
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
                        {d.status === "failed" && d.error && <div className="error-text mono-small">{d.error}</div>}
                      </th>
                      <td className="mono-small">{d.pages ?? "—"}</td>
                      <td>
                        <div className="pill-row">
                          <StatusBadge doc={d} />
                          <ExportBadge doc={d} />
                        </div>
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
          <Pager label="Document list pages" total={shown.length} size={DOCS_PER_PAGE} index={listPage} onChange={setListPage} />
        </div>
      </main>
    </div>
  );
}
