import { useCallback, useEffect, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { api } from "../api";
import { openPdf } from "../pdf";
import { useReview } from "../store";
import type { DocumentInfo } from "../types";
import { ExportPanel } from "./ExportPanel";
import { Furniture, Inspector } from "./Inspector";
import { OrderList } from "./OrderList";
import { PageView } from "./PageView";

const ZOOMS = [0.75, 1, 1.25, 1.5, 2];

/** Commits on blur or Enter, so one edit is one undo step rather than one per keystroke. */
function MetaInput(props: { id: string; label: string; value: string; onCommit: (v: string) => void }) {
  const [draft, setDraft] = useState(props.value);
  useEffect(() => setDraft(props.value), [props.value]);
  return (
    <div className="field inline">
      <label htmlFor={props.id}>{props.label}</label>
      <input
        id={props.id}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => props.onCommit(draft.trim())}
        onKeyDown={(e) => e.key === "Enter" && props.onCommit(draft.trim())}
      />
    </div>
  );
}

export function ReviewScreen({ docId }: { docId: string }) {
  const [doc, setDoc] = useState<DocumentInfo | null>(null);
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(1);
  const [message, setMessage] = useState("");
  const s = useReview();

  useEffect(() => {
    let closed = false;
    let loaded: PDFDocumentProxy | null = null;
    Promise.all([api.get(docId), api.reviewed(docId), openPdf(api.originalUrl(docId))])
      .then(([info, reviewed, opened]) => {
        loaded = opened;
        if (closed) return void opened.loadingTask.destroy();
        setDoc(info);
        useReview.getState().load(reviewed);
        setPdf(opened);
      })
      .catch((e: Error) => !closed && setError(e.message));
    return () => {
      closed = true;
      void loaded?.loadingTask.destroy();
    };
  }, [docId]);

  // Follow the selection to its page.
  const selectedPage = s.selected === null ? null : s.reviewed?.elements[s.selected]?.page;
  useEffect(() => {
    if (selectedPage) setPage(selectedPage);
  }, [selectedPage]);

  const save = useCallback(async (): Promise<boolean> => {
    const { reviewed, dirty, markSaved } = useReview.getState();
    if (!reviewed || !dirty) return true;
    try {
      await api.save(docId, reviewed);
      markSaved();
      // The server drops an earlier export when the review changes.
      setDoc((d) => d && { ...d, export_status: "none", export_result: null });
      setMessage("Review saved.");
      return true;
    } catch (e) {
      setMessage(`Could not save: ${(e as Error).message}`);
      return false;
    }
  }, [docId]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (!(e.ctrlKey || e.metaKey)) return;
      const target = e.target as HTMLElement;
      if (target.closest("input, textarea, select")) return; // native undo inside fields
      const key = e.key.toLowerCase();
      if (key === "z" && !e.shiftKey) {
        e.preventDefault();
        useReview.getState().undo();
      } else if ((key === "z" && e.shiftKey) || key === "y") {
        e.preventDefault();
        useReview.getState().redo();
      } else if (key === "s") {
        e.preventDefault();
        void save();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [save]);

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (useReview.getState().dirty) e.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, []);

  if (error) {
    return (
      <main id="main" tabIndex={-1}>
        <p className="error-text">Could not open the document: {error}</p>
        <a href="#/">Back to documents</a>
      </main>
    );
  }
  if (!doc || !pdf || !s.reviewed) {
    return (
      <main id="main" tabIndex={-1}>
        <p role="status">Loading the document…</p>
      </main>
    );
  }

  const pages = pdf.numPages;
  const undoLabel = s.undoStack.at(-1)?.label;
  const redoLabel = s.redoStack.at(-1)?.label;
  return (
    <main id="main" tabIndex={-1} className="review">
      <h1 className="doc-name">{doc.name}</h1>
      <div className="toolbar" role="toolbar" aria-label="Document">
        <MetaInput id="doc-title" label="Title" value={s.reviewed.title} onCommit={s.setTitle} />
        <MetaInput id="doc-lang" label="Language" value={s.reviewed.lang} onCommit={s.setLang} />
        <button
          type="button"
          onClick={s.undo}
          disabled={!undoLabel}
          aria-label={undoLabel ? `Undo: ${undoLabel}` : "Undo"}
        >
          Undo
        </button>
        <button
          type="button"
          onClick={s.redo}
          disabled={!redoLabel}
          aria-label={redoLabel ? `Redo: ${redoLabel}` : "Redo"}
        >
          Redo
        </button>
        <button type="button" onClick={() => void save()} disabled={!s.dirty}>
          {s.dirty ? "Save" : "Saved"}
        </button>
        <a href="#/">Documents</a>
      </div>
      <div role="status" className="status-line">
        {message}
      </div>

      <div className="workspace">
        <OrderList />
        <section className="page-panel" aria-labelledby="page-heading">
          <div className="page-nav">
            <h2 id="page-heading">
              Page {page} of {pages}
            </h2>
            <button type="button" onClick={() => setPage(page - 1)} disabled={page <= 1}>
              Previous page
            </button>
            <button type="button" onClick={() => setPage(page + 1)} disabled={page >= pages}>
              Next page
            </button>
            <label htmlFor="zoom">Zoom</label>
            <select id="zoom" value={zoom} onChange={(e) => setZoom(Number(e.target.value))}>
              {ZOOMS.map((z) => (
                <option key={z} value={z}>
                  {Math.round(z * 100)}%
                </option>
              ))}
            </select>
          </div>
          <div className="page-scroll">
            <PageView pdf={pdf} page={page} scale={zoom} />
          </div>
        </section>
        <aside className="side-panel" aria-label="Details">
          <Inspector />
          <Furniture />
          <ExportPanel doc={doc} saveFirst={save} onChange={setDoc} />
        </aside>
      </div>
    </main>
  );
}
