// The local server's API (backend/src/pdf_accessibility_review/server/app.py). Same origin: the access
// cookie the server set when the launch link was opened goes with every request.

import type {
  AiModels,
  AiProviderId,
  AiSettings,
  AiSettingsChange,
  AltSuggestion,
  BBox,
  CheckResult,
  DocumentChecks,
  DocumentInfo,
  DocumentFields,
  DocumentLinks,
  ElementSource,
  ExistingTags,
  FontReport,
  FormulaPass,
  FormulaReader,
  FormulaSuggestion,
  OriginalBookmarks,
  Proposal,
  RefreshCheck,
  Reviewed,
} from "./types";

/** Milliseconds before asking again when following a document broke off. */
export const WATCH_AGAIN = 2000;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

/** The answer, once it is known to be a success; otherwise an ApiError with the server's reason. */
async function send(path: string, init?: RequestInit): Promise<Response> {
  const r = await fetch(`api/${path}`, { credentials: "same-origin", ...init });
  if (!r.ok) {
    let detail = r.statusText;
    try {
      const body = await r.json();
      detail =
        typeof body.detail === "string"
          ? body.detail
          : (body.detail?.problems ?? []).join("; ") || detail;
    } catch {
      // not JSON
    }
    throw new ApiError(r.status, detail);
  }
  return r;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await send(path, init);
  return (r.status === 204 ? undefined : await r.json()) as T;
}

export const api = {
  list: () => call<DocumentInfo[]>("documents"),
  get: (id: string) => call<DocumentInfo>(`documents/${id}`),
  upload: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return call<DocumentInfo>("documents", { method: "POST", body: form });
  },
  remove: (id: string) => call<void>(`documents/${id}`, { method: "DELETE" }),
  /** The review and the tag of its version (see `save`). */
  reviewed: async (id: string) => {
    const r = await send(`documents/${id}/reviewed`);
    return { reviewed: (await r.json()) as Reviewed, etag: r.headers.get("etag") };
  },
  fonts: (id: string) => call<FontReport>(`documents/${id}/fonts`),
  existingTags: (id: string) => call<ExistingTags>(`documents/${id}/existing-tags`),
  bookmarks: (id: string) => call<OriginalBookmarks>(`documents/${id}/bookmarks`),
  fields: (id: string) => call<DocumentFields>(`documents/${id}/fields`),
  links: (id: string) => call<DocumentLinks>(`documents/${id}/links`),
  proposal: (id: string, source: ElementSource) => call<Proposal>(`documents/${id}/proposal/${source}`),
  /** Saves, and returns the new version's tag. With `etag`, the version the edits were made to,
   * the server refuses (412) when the review was saved somewhere else since. */
  save: async (id: string, reviewed: Reviewed, etag: string | null) => {
    const r = await send(`documents/${id}/reviewed`, {
      method: "PUT",
      headers: { "Content-Type": "application/json", ...(etag ? { "If-Match": etag } : {}) },
      body: JSON.stringify(reviewed),
    });
    return r.headers.get("etag");
  },
  /** LaTeX for a box: read by the model on this computer (seconds; the first use downloads it), or,
   * with reader "ai", by the provider turned on in Settings (only the box's crop is sent). */
  suggestFormula: (id: string, page: number, bbox: BBox, reader: FormulaReader = "local") =>
    call<FormulaSuggestion>(`documents/${id}/formula`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ page, bbox, reader }),
    }),
  /** Alt text for a figure from the AI provider: its crop and `context` (nearby text) are sent. */
  suggestAltText: (id: string, page: number, bbox: BBox, context: string) =>
    call<AltSuggestion>(`documents/${id}/alt-text`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ page, bbox, context }),
    }),
  /** Read many formulas in the background, locally (about 4 s each) or with the AI provider. */
  readFormulas: (id: string, boxes: { page: number; bbox: BBox }[], reader: FormulaReader = "local") =>
    call<FormulaPass>(`documents/${id}/formulas`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ boxes, reader }),
    }),
  /** The pass's progress and the results from position `since` on. 404: no pass yet. */
  formulaPass: (id: string, since = 0) => call<FormulaPass>(`documents/${id}/formulas?since=${since}`),
  stopFormulaPass: (id: string) => call<FormulaPass>(`documents/${id}/formulas`, { method: "DELETE" }),
  refreshCheck: (id: string) => call<RefreshCheck>(`documents/${id}/refresh`),
  /** Rebuild the proposals from the stored layout result; replaces the review. */
  refresh: (id: string, replaceReview: boolean) =>
    call<RefreshCheck>(`documents/${id}/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ replace_review: replaceReview }),
    }),
  startExport: (id: string) => call<DocumentInfo>(`documents/${id}/export`, { method: "POST" }),
  aiSettings: () => call<AiSettings>("settings/ai"),
  changeAiSettings: (change: AiSettingsChange) =>
    call<AiSettings>("settings/ai", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(change),
    }),
  /** Kept in the operating system's keychain by the server; never sent back. */
  saveAiKey: (provider: AiProviderId, key: string) =>
    call<AiSettings>(`settings/ai/${provider}/key`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key }),
    }),
  removeAiKey: (provider: AiProviderId) => call<AiSettings>(`settings/ai/${provider}/key`, { method: "DELETE" }),
  /** The models the stored key can use: checks the key and address, sends no document. */
  aiModels: (provider: AiProviderId) => call<AiModels>(`settings/ai/${provider}/models`, { method: "POST" }),
  originalUrl: (id: string) => `api/documents/${id}/original.pdf`,
  /** The original, or for scanned pages the same pages with the recognised text on them. */
  pagesUrl: (id: string) => `api/documents/${id}/pages.pdf`,
  checks: (id: string) => call<DocumentChecks>(`documents/${id}/checks`),
  recordCheck: (id: string, key: string, result: CheckResult | null, note: string) =>
    call<DocumentChecks>(`documents/${id}/checks/${key}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ result, note }),
    }),
  nameReviewer: (id: string, reviewer: string) =>
    call<DocumentChecks>(`documents/${id}/checks`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reviewer }),
    }),
  reportUrl: (id: string) => `api/documents/${id}/report.html`,
  /** One page with where every document stands. */
  overviewUrl: "api/overview.html",
  /** The tagged PDFs of these exported documents and their reports, in one ZIP file. */
  exportsUrl: (ids: string[]) => `api/exports.zip?ids=${ids.join(",")}`,
  exportUrl: (id: string) => `api/documents/${id}/export.pdf`,

  /** Status changes until processing and any export are finished. Returns a function that stops. */
  watch(id: string, onChange: (doc: DocumentInfo) => void): () => void {
    let source: EventSource;
    let again: ReturnType<typeof setTimeout> | undefined;
    let finished = false;
    const open = () => {
      source = new EventSource(`api/documents/${id}/events`);
      source.onmessage = (event) => {
        const doc = JSON.parse(event.data) as DocumentInfo;
        finished = (doc.status === "ready" || doc.status === "failed") && doc.export_status !== "exporting";
        onChange(doc);
      };
      // The server ends the stream when there is nothing left. Before that, the connection broke (a
      // computer that slept, for example): ask again, the first answer says where it is now.
      source.onerror = () => {
        source.close();
        if (!finished) again = setTimeout(open, WATCH_AGAIN);
      };
    };
    open();
    return () => {
      finished = true;
      clearTimeout(again);
      source.close();
    };
  },
};
