import {
  AlertCircle,
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  FileOutput,
  FileWarning,
  Loader2,
  SquareDashedMousePointer,
  Redo2,
  RotateCcw,
  Save,
  Undo2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { api } from "../api";
import { boxText } from "../pageText";
import { openPdf } from "../pdf";
import { notesFor, openDecisions } from "../review";
import { useReview } from "../store";
import { toast } from "../toasts";
import type { DocumentInfo } from "../types";
import { ExistingTagsPanel } from "./ExistingTagsPanel";
import { ExportPanel } from "./ExportPanel";
import { FormulaBulkPanel } from "./FormulaBulkPanel";
import { RefreshPanel } from "./RefreshPanel";
import { FontsPanel, useFontReport } from "./FontsPanel";
import { Furniture, Inspector } from "./Inspector";
import { OrderList } from "./OrderList";
import { PageView, type Zoom } from "./PageView";
import { rememberDoc, TopNav } from "./Shell";

const ZOOMS: Zoom[] = ["fit", 0.75, 1, 1.25, 1.5];
const zoomLabel = (z: Zoom) => (z === "fit" ? "Fit" : `${Math.round(z * 100)}%`);
const LANGS = ["en", "en-US", "en-GB", "fr-FR", "de-DE", "es-ES", "it-IT", "nl-NL", "pt-BR"];
type Pane = "order" | "page" | "details";

/** Commits on blur or Enter, so one edit is one undo step rather than one per keystroke. */
function MetaInput(props: {
  id: string;
  label: string;
  value: string;
  className: string;
  list?: string;
  describedBy?: string;
  onCommit: (v: string) => void;
}) {
  const [draft, setDraft] = useState(props.value);
  useEffect(() => setDraft(props.value), [props.value]);
  return (
    <div className="meta-field">
      <label htmlFor={props.id} className="mono-label">
        {props.label}
      </label>
      <input
        id={props.id}
        className={props.className}
        value={draft}
        list={props.list}
        aria-describedby={props.describedBy}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => props.onCommit(draft.trim())}
        onKeyDown={(e) => e.key === "Enter" && props.onCommit(draft.trim())}
      />
    </div>
  );
}

function useWidth(): [React.RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(800);
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(node);
    return () => observer.disconnect();
  });
  return [ref, width];
}

export function ReviewScreen({ docId }: { docId: string }) {
  const [doc, setDoc] = useState<DocumentInfo | null>(null);
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState<Zoom>("fit");
  const [overlays, setOverlays] = useState(true);
  const [drawing, setDrawing] = useState(false);
  const endDraw = useCallback(() => setDrawing(false), []);
  const [pane, setPane] = useState<Pane>("page");
  const [saveError, setSaveError] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [confirmExport, setConfirmExport] = useState(false);
  const s = useReview();
  const [viewport, width] = useWidth();

  useEffect(() => {
    let closed = false;
    let loaded: PDFDocumentProxy | null = null;
    setError(null);
    Promise.all([api.get(docId), api.reviewed(docId), openPdf(api.originalUrl(docId))])
      .then(([info, reviewed, opened]) => {
        loaded = opened;
        if (closed) return void opened.loadingTask.destroy();
        setDoc(info);
        useReview.getState().load(reviewed);
        setPdf(opened);
        rememberDoc(docId);
      })
      .catch((e: Error) => !closed && setError(e.message));
    return () => {
      closed = true;
      void loaded?.loadingTask.destroy();
    };
  }, [docId, attempt]);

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
      setSaveError(null);
      // The server drops an earlier export when the review changes.
      setDoc((d) => d && { ...d, export_status: "none", export_result: null });
      toast("Review saved.");
      return true;
    } catch (e) {
      setSaveError((e as Error).message);
      return false;
    }
  }, [docId]);

  // Export: save first, start, then follow progress until it finishes.
  const exporting = doc?.export_status === "exporting";
  const onExportChange = useCallback((next: DocumentInfo) => {
    setDoc(next);
    if (next.export_status === "exported")
      toast(
        next.export_result?.machine_checks_passed
          ? "Machine checks passed (veraPDF, PDF/UA-1)."
          : "Export finished: machine checks found problems.",
        next.export_result?.machine_checks_passed ? "success" : "error",
      );
    if (next.export_status === "export_failed") toast("Export failed.", "error");
  }, []);
  useEffect(() => {
    if (!exporting) return;
    return api.watch(docId, onExportChange);
  }, [docId, exporting, onExportChange]);
  const startExport = useCallback(async () => {
    setExportError(null);
    if (!(await save())) return;
    try {
      onExportChange(await api.startExport(docId));
    } catch (e) {
      setExportError((e as Error).message);
    }
  }, [docId, save, onExportChange]);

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

  const elements = s.reviewed?.elements ?? [];
  const notes = useMemo(() => notesFor(elements), [elements]);
  const issueIndexes = useMemo(
    () => notes.flatMap((n, i) => (n.length ? [i] : [])),
    [notes],
  );

  // A language nobody has checked yet: the PDF didn't declare one, so the server's default was used.
  const langGuessed = s.reviewed?.lang_from === "default";
  const fontReport = useFontReport(docId);
  const tagsChoice = s.reviewed?.tags_choice;
  const openCount = useMemo(
    () => openDecisions(elements, s.reviewed?.artifacts ?? [], { langGuessed, tagsChoice }).total,
    [elements, s.reviewed?.artifacts, langGuessed, tagsChoice],
  );
  // Both export buttons ask first while decisions are open (see ExportPanel).
  const requestExport = () => {
    if (openCount === 0) return void startExport();
    setConfirmExport(true);
    setPane("details");
  };

  const exportButton = (
    <button type="button" className="btn btn-dark" onClick={requestExport} disabled={!doc || exporting}>
      {exporting ? <Loader2 size={14} className="spin" aria-hidden="true" /> : <FileOutput size={14} aria-hidden="true" />}
      Export PDF
    </button>
  );

  if (error) {
    return (
      <div className="screen">
        <TopNav view="workbench" />
        <main id="main" tabIndex={-1} className="center-stage">
          <div className="state-card bad">
            <span className="tile-icon danger" aria-hidden="true">
              <FileWarning size={22} />
            </span>
            <h1 className="editorial">Could not open the document</h1>
            <p className="mono-small error-text" role="alert">
              {error}
            </p>
            <div className="button-row">
              <a className="btn btn-dark" href="#/">
                Back to documents
              </a>
              <button type="button" className="btn btn-light" onClick={() => setAttempt(attempt + 1)}>
                <RotateCcw size={14} aria-hidden="true" /> Retry
              </button>
            </div>
          </div>
        </main>
      </div>
    );
  }
  if (!doc || !pdf || !s.reviewed) {
    return (
      <div className="screen">
        <TopNav view="workbench" />
        <main id="main" tabIndex={-1} className="center-stage">
          <div className="state-card" role="status">
            <span className="tile-icon" aria-hidden="true">
              <Loader2 size={22} className="spin" />
            </span>
            <p className="mono-title">Loading the document…</p>
            <div className="skeleton" aria-hidden="true">
              <span />
              <span />
            </div>
          </div>
        </main>
      </div>
    );
  }

  const pages = pdf.numPages;
  const selected = s.selected;
  const undoLabel = s.undoStack.at(-1)?.label;
  const redoLabel = s.redoStack.at(-1)?.label;
  const step = (delta: number) => {
    if (!elements.length) return;
    const from = selected ?? (delta > 0 ? -1 : 0);
    s.select((from + delta + elements.length) % elements.length);
  };
  const nextIssue = () => {
    const after = issueIndexes.find((i) => selected === null || i > selected);
    s.select(after ?? issueIndexes[0]);
  };

  return (
    <div className="screen screen-workbench">
      <TopNav view="workbench" actions={exportButton} />

      <div className="sub-bar">
        <div className="sub-bar-left">
          <div className="doc-chip" title={doc.name}>
            <BookOpen size={14} aria-hidden="true" />
            <h1>
              <span className="visually-hidden">Reviewing </span>
              {doc.name}
            </h1>
          </div>
          <MetaInput id="doc-title" label="Title" className="input-pill wide" value={s.reviewed.title} onCommit={s.setTitle} />
          <MetaInput
            id="doc-lang"
            label="Language"
            className="input-pill narrow"
            list="lang-list"
            value={s.reviewed.lang}
            describedBy={langGuessed ? "doc-lang-hint" : undefined}
            onCommit={s.setLang}
          />
          {langGuessed && (
            <p className="lang-hint">
              <span id="doc-lang-hint">Default: the PDF doesn&rsquo;t state its language.</span>
              <button
                type="button"
                className="btn btn-light btn-sm"
                aria-label={`Confirm language ${s.reviewed.lang}`}
                onClick={() => s.setLang(s.reviewed!.lang)}
              >
                Confirm
              </button>
            </p>
          )}
          <datalist id="lang-list">
            {LANGS.map((l) => (
              <option key={l} value={l} />
            ))}
          </datalist>
        </div>
        <div className="sub-bar-right">
          <div className="segmented icons" role="group" aria-label="History">
            <button
              type="button"
              onClick={s.undo}
              disabled={!undoLabel}
              aria-label={undoLabel ? `Undo: ${undoLabel}` : "Undo"}
              title="Undo (Ctrl+Z)"
            >
              <Undo2 size={15} aria-hidden="true" />
            </button>
            <button
              type="button"
              onClick={s.redo}
              disabled={!redoLabel}
              aria-label={redoLabel ? `Redo: ${redoLabel}` : "Redo"}
              title="Redo (Ctrl+Shift+Z)"
            >
              <Redo2 size={15} aria-hidden="true" />
            </button>
          </div>
          {s.dirty ? (
            <button type="button" className="btn btn-amber btn-sm" onClick={() => void save()} title="Save (Ctrl+S)">
              <Save size={14} aria-hidden="true" /> Save changes
            </button>
          ) : (
            <span className="pill pill-ok">
              <CheckCircle2 size={13} aria-hidden="true" /> Saved
            </span>
          )}
        </div>
      </div>

      {saveError && (
        <div className="banner banner-error" role="alert">
          <AlertCircle size={16} aria-hidden="true" />
          <span>Could not save: {saveError}</span>
          <button type="button" className="icon-button" aria-label="Dismiss" onClick={() => setSaveError(null)}>
            <X size={14} aria-hidden="true" />
          </button>
        </div>
      )}

      <div className="pane-tabs" role="group" aria-label="Show pane">
        {(
          [
            ["order", "Reading order"],
            ["page", "Page"],
            ["details", "Inspector"],
          ] as const
        ).map(([key, name]) => (
          <button key={key} type="button" aria-pressed={pane === key} onClick={() => setPane(key)}>
            {name}
          </button>
        ))}
      </div>

      <main id="main" tabIndex={-1} className={`studio show-${pane}`}>
        <aside className="pane pane-left" aria-label="Reading order">
          <OrderList page={page} />
        </aside>

        <section className="pane pane-center" aria-labelledby="page-heading">
          <div className="canvas-bar">
            <div className="stepper">
              <button
                type="button"
                className="icon-button"
                onClick={() => setPage(page - 1)}
                disabled={page <= 1}
                aria-label="Previous page"
              >
                <ChevronLeft size={15} aria-hidden="true" />
              </button>
              <h2 id="page-heading" className="mono-small strong">
                Page {page} of {pages}
              </h2>
              <button
                type="button"
                className="icon-button"
                onClick={() => setPage(page + 1)}
                disabled={page >= pages}
                aria-label="Next page"
              >
                <ChevronRight size={15} aria-hidden="true" />
              </button>
            </div>
            <div className="segmented small" role="group" aria-label="Zoom">
              {ZOOMS.map((z) => (
                <button key={String(z)} type="button" aria-pressed={zoom === z} onClick={() => setZoom(z)}>
                  {zoomLabel(z)}
                </button>
              ))}
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={overlays}
              className={`btn btn-sm ${overlays ? "btn-dark" : "btn-light"}`}
              onClick={() => setOverlays(!overlays)}
            >
              {overlays ? <Eye size={14} aria-hidden="true" /> : <EyeOff size={14} aria-hidden="true" />}
              Boxes
            </button>
            <button
              type="button"
              aria-pressed={drawing}
              className={`btn btn-sm ${drawing ? "btn-dark" : "btn-light"}`}
              onClick={() => {
                setDrawing(!drawing);
                if (!drawing) setOverlays(true);
              }}
              title="Draw a box for content the detector missed"
            >
              <SquareDashedMousePointer size={14} aria-hidden="true" /> Add box
            </button>
          </div>
          {drawing && (
            <div className="draw-hint" role="status">
              <span>Drag on the page to draw the new box. Text under it becomes a paragraph; no text, a figure.</span>
              <button
                type="button"
                className="btn btn-light btn-sm"
                onClick={async () => {
                  // Keyboard path: a box in the middle of the page, then set its edges in the inspector.
                  const v = (await pdf.getPage(page)).getViewport({ scale: 1 });
                  const bbox: [number, number, number, number] = [
                    Math.round(v.width * 0.25),
                    Math.round(v.height * 0.45),
                    Math.round(v.width * 0.75),
                    Math.round(v.height * 0.55),
                  ];
                  const text = await boxText(pdf, page, bbox);
                  s.addElement(text ? { type: "P", page, bbox, text } : { type: "Figure", page, bbox, alt: "" });
                  setDrawing(false);
                }}
              >
                Add a box in the middle
              </button>
              <button type="button" className="btn btn-ghost btn-sm" onClick={endDraw}>
                Cancel
              </button>
            </div>
          )}
          <div className="canvas-scroll" ref={viewport}>
            <PageView
              pdf={pdf}
              page={page}
              zoom={zoom}
              availableWidth={width - 64}
              showOverlays={overlays}
              drawing={drawing}
              onDrawEnd={endDraw}
            />
          </div>
          <div className="dock" role="group" aria-label="Step through elements">
            <button type="button" className="dock-button" onClick={() => step(-1)} aria-label="Previous element">
              <ChevronLeft size={15} aria-hidden="true" />
            </button>
            <span className="dock-count">
              {selected === null ? "—" : selected + 1}
              <span className="dim"> / </span>
              {elements.length}
            </span>
            <button type="button" className="dock-button" onClick={() => step(1)} aria-label="Next element">
              <ChevronRight size={15} aria-hidden="true" />
            </button>
            {issueIndexes.length > 0 && (
              <button type="button" className="dock-issue" onClick={nextIssue}>
                <AlertTriangle size={13} aria-hidden="true" /> Next to review ({issueIndexes.length})
              </button>
            )}
          </div>
        </section>

        <aside className="pane pane-right" aria-label="Details">
          <RefreshPanel docId={docId} />
          <ExistingTagsPanel docId={docId} />
          <FormulaBulkPanel docId={docId} />
          <Inspector pdf={pdf} docId={docId} />
          <ExportPanel
            doc={doc}
            startError={exportError}
            onExport={() => void startExport()}
            fontRules={fontReport && fontReport !== "missing" && fontReport.available ? fontReport.expected_rules : []}
            confirming={confirmExport}
            onConfirming={setConfirmExport}
            onJump={(index) => {
              s.select(index);
              setPane("page");
            }}
          />
          <FontsPanel docId={docId} report={fontReport} />
          <Furniture />
        </aside>
      </main>
    </div>
  );
}
