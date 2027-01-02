import {
  AlertCircle,
  AlertTriangle,
  BookOpen,
  BookOpenText,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  FileOutput,
  FileText,
  FileWarning,
  Loader2,
  SquareDashedMousePointer,
  Redo2,
  RotateCcw,
  Undo2,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fieldViews, unchecked, unnamed, useForm } from "../forms";
import { DOCUMENT_LANGS, languageName, langUnchecked, validLang } from "../languages";
import { Switch } from "./Switch";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { api } from "../api";
import { boxText } from "../pageText";
import { openPdf } from "../pdf";
import { commitField, fetchReview, leaveReview, loadServerVersion, openReview, RETRY_AFTER, save, SAVE_AFTER, useSaving } from "../saving";
import { notesFor, openDecisions, reviewCounts } from "../review";
import { useReview } from "../store";
import { toast } from "../toasts";
import type { BBox, DocumentInfo } from "../types";
import { DecorativeCard } from "./Decorative";
import { ExistingTagsPanel } from "./ExistingTagsPanel";
import { ExportPanel } from "./ExportPanel";
import { FormulaBulkPanel } from "./FormulaBulkPanel";
import { RefreshPanel } from "./RefreshPanel";
import { FontsPanel, useFontReport } from "./FontsPanel";
import { HeadingsCard } from "./HeadingsCard";
import { Furniture, Inspector } from "./Inspector";
import { FieldsCard } from "./FieldsCard";
import { LinksCard } from "./LinksCard";
import { OrderList } from "./OrderList";
import { PageView, type Zoom } from "./PageView";
import { ReadPreview } from "./ReadPreview";
import { CompareButton, ScanView } from "./ScanView";
import { ReportCard } from "./ReportCard";
import { rememberDoc, TopNav } from "./Shell";

const ZOOMS: Zoom[] = ["fit", 0.75, 1, 1.25, 1.5];
const zoomLabel = (z: Zoom) => (z === "fit" ? "Fit" : `${Math.round(z * 100)}%`);
const EXPORT_REMOVED = "The review changed, so the earlier export was removed.";

type Pane = "order" | "page" | "details";

/** Commits on blur or Enter, so one edit is one undo step rather than one per keystroke. */
function MetaInput(props: {
  id: string;
  label: string;
  value: string;
  className: string;
  list?: string;
  describedBy?: string;
  /** Why a text can't be used, or null. It is not committed then, and the reason is shown. */
  problem?: (v: string) => string | null;
  onCommit: (v: string) => void;
}) {
  const [draft, setDraft] = useState(props.value);
  const [refused, setRefused] = useState<string | null>(null);
  useEffect(() => {
    setDraft(props.value);
    setRefused(null);
  }, [props.value]);
  const commit = () => {
    const why = props.problem?.(draft.trim()) ?? null;
    setRefused(why);
    if (!why) props.onCommit(draft.trim());
  };
  const problemId = `${props.id}-problem`;
  return (
    <div className="meta-field">
      <label htmlFor={props.id} className="meta-label">
        {props.label}
      </label>
      <input
        id={props.id}
        className={props.className}
        value={draft}
        list={props.list}
        aria-describedby={[refused && problemId, props.describedBy].filter(Boolean).join(" ") || undefined}
        aria-invalid={refused ? true : undefined}
        onChange={(e) => {
          setDraft(e.target.value);
          setRefused(null);
        }}
        onBlur={commit}
        onKeyDown={(e) => e.key === "Enter" && commit()}
      />
      {refused && (
        <span id={problemId} role="alert" className="small error-text">
          {refused}
        </span>
      )}
    </div>
  );
}

/** The page number, to type where to go. Past the end is the last page; no number, no move. */
function PageNumber({ page, pages, onGo }: { page: number; pages: number; onGo: (page: number) => void }) {
  const [draft, setDraft] = useState(String(page));
  useEffect(() => setDraft(String(page)), [page]);
  const go = () => {
    const n = /^\d+$/.test(draft.trim()) ? Math.min(Math.max(1, Number(draft)), pages) : page;
    setDraft(String(n));
    if (n !== page) onGo(n);
  };
  return (
    <>
      <h2 id="page-heading" className="visually-hidden">
        Page {page} of {pages}
      </h2>
      <label htmlFor="page-number" className="mono-small strong fold-word">
        Page
      </label>
      <input
        id="page-number"
        className="page-number"
        inputMode="numeric"
        autoComplete="off"
        aria-describedby="page-heading"
        title="Type a page number and press Enter"
        style={{ width: `${String(pages).length + 2}ch` }}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onFocus={(e) => e.target.select()}
        onBlur={go}
        onKeyDown={(e) => {
          if (e.key === "Enter") go();
          else if (e.key === "Escape") setDraft(String(page));
        }}
      />
      <span className="mono-small strong page-total" aria-hidden="true">
        of {pages}
      </span>
    </>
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

/** `arrived`: opened from another screen, so the focus goes to the review once it is there. */
export function ReviewScreen({ docId, arrived = false }: { docId: string; arrived?: boolean }) {
  const [doc, setDoc] = useState<DocumentInfo | null>(null);
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState<Zoom>("fit");
  const [overlays, setOverlays] = useState(true);
  const [mark, setMark] = useState<{ page: number; bboxes: BBox[] } | null>(null); // the link shown
  const [shown, setShown] = useState(0); // counts requests to show an element, also the one selected already
  const [drawing, setDrawing] = useState(false);
  // What the middle shows: the page, the text preview, or the lines read on a scanned page.
  const [view, setView] = useState<"page" | "read" | "scan">("page");
  const reading = view === "read";
  const compare = (at: number) => {
    setDrawing(false);
    setPage(at);
    setView("scan");
    setPane("page");
  };
  const endDraw = useCallback(() => setDrawing(false), []);
  const [pane, setPane] = useState<Pane>("page");
  const [exportError, setExportError] = useState<string | null>(null);
  const [confirmExport, setConfirmExport] = useState(false);
  const s = useReview();
  const [viewport, width] = useWidth();

  useEffect(() => {
    let closed = false;
    let loaded: PDFDocumentProxy | null = null;
    setError(null);
    Promise.all([api.get(docId), fetchReview(docId), openPdf(api.pagesUrl(docId))])
      .then(([info, found, opened]) => {
        loaded = opened;
        if (closed) return void opened.loadingTask.destroy();
        setDoc(info);
        openReview(docId, found);
        setPdf(opened);
        rememberDoc(docId);
      })
      .catch((e: Error) => !closed && setError(e.message));
    return () => {
      closed = true;
      leaveReview(docId);
      void loaded?.loadingTask.destroy();
    };
  }, [docId, attempt]);

  // Follow the selection to its page.
  const selectedPage = s.selected === null ? null : s.reviewed?.elements[s.selected]?.page;
  useEffect(() => {
    if (selectedPage) {
      setPage(selectedPage);
      setMark(null);
    }
  }, [s.selected, selectedPage]);

  // Also when the element is selected already and another page is on screen.
  const show = useCallback((index: number) => {
    const { reviewed, select } = useReview.getState();
    select(index);
    setShown((n) => n + 1);
    if (reviewed?.elements[index]) setPage(reviewed.elements[index].page);
  }, []);

  // The "Loading" screen had the focus and is gone.
  const ready = Boolean(doc && pdf && s.reviewed);
  const takeFocus = useRef(arrived);
  useEffect(() => {
    if (!ready || !takeFocus.current) return;
    takeFocus.current = false;
    if (document.activeElement === document.body) document.getElementById("main")?.focus({ preventScroll: true });
  }, [ready]);

  const saving = useSaving();
  // The server drops an earlier export when the review changes.
  useEffect(() => {
    if (!saving.saves) return;
    if (doc?.export_status === "exported") toast(EXPORT_REMOVED, "info");
    setDoc((d) => d && { ...d, export_status: "none", export_result: null });
  }, [saving.saves]); // eslint-disable-line react-hooks/exhaustive-deps -- once per save

  // Keep the version saved elsewhere; that save may have dropped or made an export too.
  const loadOther = async () => {
    await loadServerVersion(docId);
    setDoc(await api.get(docId));
  };
  // A refresh replaces the review, so the server drops an earlier export as well.
  const refreshed = async () => {
    if (doc?.export_status === "exported") toast(EXPORT_REMOVED, "info");
    await loadOther();
  };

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
  }, [docId, onExportChange]);

  // Save by itself: shortly after the last edit, and again after a failure. Not during an export,
  // which the server would refuse; a conflict waits for the reviewer.
  useEffect(() => {
    if (!s.dirty || exporting || saving.status === "saving" || saving.status === "conflict") return;
    const timer = setTimeout(() => void save(), saving.status === "error" ? RETRY_AFTER : SAVE_AFTER);
    return () => clearTimeout(timer);
  }, [s.reviewed, s.dirty, exporting, saving.status]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (!(e.ctrlKey || e.metaKey)) return;
      const key = e.key.toLowerCase();
      if (key === "s") {
        e.preventDefault();
        commitField()?.focus();
        // Always answered, also when the edit was saved already.
        void save().then((ok) => ok && toast("Review saved."));
        return;
      }
      const target = e.target as HTMLElement;
      if (target.closest("input, textarea, select")) return; // native undo inside fields
      if (key === "z" && !e.shiftKey) {
        e.preventDefault();
        useReview.getState().undo();
      } else if ((key === "z" && e.shiftKey) || key === "y") {
        e.preventDefault();
        useReview.getState().redo();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const elements = s.reviewed?.elements ?? [];
  const notes = useMemo(() => notesFor(elements), [elements]);
  const issueIndexes = useMemo(
    () => notes.flatMap((n, i) => (n.length ? [i] : [])),
    [notes],
  );

  const langGuessed = langUnchecked(s.reviewed);
  const fontReport = useFontReport(docId);
  const tagsChoice = s.reviewed?.tags_choice;
  const recognised = s.reviewed?.recognised;
  // The form's fields, read again after a save: the suggestions follow the elements.
  const form = useForm((f) => (f.docId === docId && f.found !== "failed" ? f.found : null));
  const formFailed = useForm((f) => f.docId === docId && f.found === "failed");
  const formElements = useForm((f) => f.before);
  const readForm = useForm((f) => f.read);
  const [signedSeen, setSignedSeen] = useState(false);
  useEffect(() => setSignedSeen(false), [docId]);
  useEffect(() => {
    const now = useReview.getState();
    if (!ready || now.dirty || !now.reviewed) return;
    if (saving.saves && useForm.getState().docId === docId && form && !form.fields.length) return; // no form
    void readForm(docId, now.reviewed.elements);
  }, [docId, ready, saving.saves, s.dirty]); // eslint-disable-line react-hooks/exhaustive-deps -- once per saved version
  const fields = useMemo(
    () => (form && s.reviewed ? fieldViews(form, formElements, s.reviewed) : []),
    [form, formElements, s.reviewed],
  );
  const unnamedFields = useMemo(() => unnamed(fields), [fields]);
  const signed = form?.signed ?? 0;
  const openCount = useMemo(
    () => openDecisions(elements, s.reviewed?.artifacts ?? [], { langGuessed, tagsChoice, recognised, unnamedFields }).total,
    [elements, s.reviewed?.artifacts, langGuessed, tagsChoice, recognised, unnamedFields],
  );
  // Both export buttons ask first while decisions are open, or when the PDF is signed (see ExportPanel).
  const requestExport = () => {
    if (openCount === 0 && !signed) return void startExport();
    setConfirmExport(true);
    setPane("details");
  };

  const exportButton = (
    <button type="button" className="btn btn-dark" onClick={requestExport} disabled={!doc || exporting}>
      {exporting ? <Loader2 className="spin" aria-hidden="true" /> : <FileOutput aria-hidden="true" />}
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
              <FileWarning size={24} />
            </span>
            <h1 className="state-title">Could not open the document</h1>
            <p className="mono-small error-text" role="alert">
              {error}
            </p>
            <div className="button-row">
              <a className="btn btn-dark" href="#/">
                Back to documents
              </a>
              <button type="button" className="btn btn-light" onClick={() => setAttempt(attempt + 1)}>
                <RotateCcw aria-hidden="true" /> Retry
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
              <Loader2 size={24} className="spin" />
            </span>
            <p className="section-title">Loading the document…</p>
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
  const { decide, check } = reviewCounts(elements);
  const nextIssue = () => {
    const after = issueIndexes.find((i) => selected === null || i > selected);
    s.select(after ?? issueIndexes[0]);
  };

  return (
    <div className="screen screen-workbench">
      <TopNav view="workbench" actions={exportButton} />

      {/* One landmark for everything about the document as a whole. */}
      <section className="doc-bars" aria-label="Document">
        <div className="sub-bar">
          <div className="sub-bar-left">
            <div className="doc-chip" title={doc.name}>
              <BookOpen aria-hidden="true" />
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
              problem={(v) =>
                validLang(v)
                  ? null
                  : `Not used: write a language tag, such as en-US or de. The language is still ${languageName(s.reviewed!.lang)}.`
              }
              onCommit={s.setLang}
            />
            {langGuessed && (
              <p className="lang-hint">
                <span id="doc-lang-hint">
                  {s.reviewed.lang_from === "text"
                    ? `Most of the text reads as ${languageName(s.reviewed.lang)}.`
                    : "Default: the PDF doesn’t state its language."}
                </span>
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
              {DOCUMENT_LANGS.map((l) => (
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
                <Undo2 aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={s.redo}
                disabled={!redoLabel}
                aria-label={redoLabel ? `Redo: ${redoLabel}` : "Redo"}
                title="Redo (Ctrl+Shift+Z)"
              >
                <Redo2 aria-hidden="true" />
              </button>
            </div>
            {/* Not a live region: it changes with every edit. A failure is an alert, below. */}
            {saving.error || saving.status === "conflict" ? (
              <span className="pill pill-warn">
                <AlertTriangle aria-hidden="true" /> Not saved
              </span>
            ) : s.dirty ? (
              <span className="pill">
                <Loader2 className="spin" aria-hidden="true" /> Saving…
              </span>
            ) : (
              <span className="pill pill-ok" title="Changes are saved as you make them (Ctrl+S saves now)">
                <CheckCircle2 aria-hidden="true" /> Saved
              </span>
            )}
          </div>
        </div>

        {saving.error && saving.status !== "conflict" && (
          <div className="banner banner-error" role="alert">
            <AlertCircle aria-hidden="true" />
            <span>Your last changes are not saved yet: {saving.error}. Trying again every few seconds.</span>
            <button type="button" className="btn btn-light btn-sm" onClick={() => void save()}>
              Try now
            </button>
          </div>
        )}
        {signed > 0 && !signedSeen && (
          <div className="banner banner-info" role="status">
            <AlertTriangle aria-hidden="true" />
            <span>
              This PDF is digitally signed. Tagging changes the file, so the exported copy will not be validly signed.
              Your original stays as it is.
            </span>
            <button type="button" className="btn btn-light btn-sm" onClick={() => setSignedSeen(true)}>
              OK
            </button>
          </div>
        )}
        {saving.status === "conflict" && (
          <div className="banner banner-error" role="alert">
            <AlertCircle aria-hidden="true" />
            <span>
              This review was also changed somewhere else, such as another tab. Your changes here are not saved. Which
              version do you want to keep?
            </span>
            <button
              type="button"
              className="btn btn-light btn-sm"
              onClick={() => void loadOther().catch((e: Error) => toast(`Could not load it: ${e.message}`, "error"))}
            >
              Load the other version
            </button>
            <button type="button" className="btn btn-danger btn-sm" onClick={() => void save(true)}>
              Keep mine
            </button>
          </div>
        )}

        <Switch className="pane-tabs" aria-label="Show pane">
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
        </Switch>
      </section>

      <main id="main" tabIndex={-1} className={`studio show-${pane}`}>
        <aside className="pane pane-left" aria-label="Reading order">
          <OrderList page={page} pdf={pdf} onSelect={show} />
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
                <ChevronLeft aria-hidden="true" />
              </button>
              <PageNumber page={page} pages={pages} onGo={setPage} />
              <button
                type="button"
                className="icon-button"
                onClick={() => setPage(page + 1)}
                disabled={page >= pages}
                aria-label="Next page"
              >
                <ChevronRight aria-hidden="true" />
              </button>
            </div>
            {view !== "page" ? (
              <p className="mono-small read-title">{reading ? "As a screen reader reads it" : "The text of this scan"}</p>
            ) : (
              <>
                <select
                  className="zoom-select"
                  aria-label="Zoom"
                  title="Zoom"
                  value={String(zoom)}
                  onChange={(ev) => setZoom(ZOOMS.find((z) => String(z) === ev.target.value) ?? "fit")}
                >
                  {ZOOMS.map((z) => (
                    <option key={String(z)} value={String(z)}>
                      {zoomLabel(z)}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  role="switch"
                  aria-checked={overlays}
                  className={`btn btn-sm ${overlays ? "btn-dark" : "btn-light"}`}
                  onClick={() => setOverlays(!overlays)}
                  title="Show the elements' boxes on the page"
                >
                  {overlays ? <Eye aria-hidden="true" /> : <EyeOff aria-hidden="true" />}
                  <span className="fold-word">Boxes</span>
                </button>
                <CompareButton page={page} onOpen={() => compare(page)} />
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
                  <SquareDashedMousePointer aria-hidden="true" /> <span className="fold-word">Add box</span>
                </button>
              </>
            )}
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
            {reading ? (
              <ReadPreview page={page} fields={fields} onSelect={show} />
            ) : view === "scan" ? (
              <ScanView pdf={pdf} page={page} onPage={setPage} />
            ) : (
              <PageView
                pdf={pdf}
                page={page}
                zoom={zoom}
                availableWidth={width - (width <= 368 ? 32 : 64)} // the padding of .canvas-scroll
                showOverlays={overlays}
                drawing={drawing}
                onDrawEnd={endDraw}
                mark={mark}
                fields={fields}
                shown={shown}
              />
            )}
          </div>
          <div className="dock" role="group" aria-label="Step through elements">
            <button type="button" className="dock-button" onClick={() => step(-1)} aria-label="Previous element">
              <ChevronLeft aria-hidden="true" />
            </button>
            <span className="dock-count">
              {selected === null ? "—" : selected + 1}
              <span className="dim"> / </span>
              {elements.length}
            </span>
            <button type="button" className="dock-button" onClick={() => step(1)} aria-label="Next element">
              <ChevronRight aria-hidden="true" />
            </button>
            {issueIndexes.length > 0 && (
              <button type="button" className="dock-issue" onClick={nextIssue} title={`Elements with a note: ${decide} to decide, ${check} to check`}>
                <AlertTriangle aria-hidden="true" /> <span className="fold-word">Next to review</span> (
                {issueIndexes.length})
              </button>
            )}
            <button
              type="button"
              className="dock-read"
              onClick={() => {
                setView(view === "page" ? "read" : "page");
                setDrawing(false);
              }}
              title={view !== "page" ? "Show the page again" : "The whole document as text, the way a screen reader reads it"}
            >
              {view !== "page" ? <FileText aria-hidden="true" /> : <BookOpenText aria-hidden="true" />}{" "}
              <span className="fold-word">{view !== "page" ? "Back to page" : "Read as text"}</span>
            </button>
          </div>
        </section>

        <aside className="pane pane-right" aria-label="Details">
          <RefreshPanel docId={docId} onRefreshed={refreshed} />
          <ExistingTagsPanel docId={docId} />
          <FormulaBulkPanel docId={docId} />
          <Inspector pdf={pdf} docId={docId} onCompare={compare} />
          <ExportPanel
            doc={doc}
            startError={exportError}
            onExport={() => void startExport()}
            fontRules={fontReport && fontReport !== "missing" && fontReport.available ? fontReport.expected_rules : []}
            unnamedFields={unnamedFields}
            uncheckedFields={unchecked(fields)}
            signed={signed}
            confirming={confirmExport}
            onCompare={compare}
            onConfirming={setConfirmExport}
            onJump={(index) => {
              show(index);
              setPane("page");
            }}
          />
          {formFailed && (
            <p className="notice small" role="status">
              The PDF&rsquo;s form fields could not be read, so their names are not shown here. Reload the page to try
              again.
            </p>
          )}
          <FieldsCard
            views={fields}
            xfa={form?.xfa ?? null}
            onShow={(v) => {
              s.select(null);
              setMark({ page: v.field.page, bboxes: v.field.places.filter((p) => p.page === v.field.page).map((p) => p.bbox) });
              setView("page");
              setOverlays(true);
              setPage(v.field.page);
              setPane("page");
            }}
          />
          <ReportCard doc={doc} />
          <HeadingsCard
            onShow={(index) => {
              show(index);
              setPane("page");
            }}
          />
          <LinksCard
            docId={docId}
            onShow={(link) => {
              s.select(null);
              setMark({ page: link.page, bboxes: link.bboxes });
              setView("page");
              setOverlays(true);
              setPage(link.page);
              setPane("page");
            }}
          />
          <FontsPanel docId={docId} report={fontReport} />
          <DecorativeCard
            onShowPage={(n) => {
              setView("page");
              setPage(n);
              setPane("page");
            }}
          />
          <Furniture />
        </aside>
      </main>
    </div>
  );
}
