// Saving the review: by itself shortly after an edit, and when the reviewer leaves the document.
// Edits a save could not store are kept here and come back when the document is opened again.
import { create } from "zustand";
import { ApiError, api } from "./api";
import { useReview } from "./store";
import { toast } from "./toasts";
import type { Reviewed } from "./types";

/** Quiet time after the last edit before it is saved, and between tries after a failure. */
export const SAVE_AFTER = 1500;
export const RETRY_AFTER = 10_000;

interface Saving {
  docId: string | null; // the open document
  /** conflict: the review was saved somewhere else (another tab) since it was loaded here. */
  status: "idle" | "saving" | "error" | "conflict";
  error: string | null;
  /** Counts saves, so the screen can react to one (the server drops an earlier export). */
  saves: number;
}

const CLOSED: Saving = { docId: null, status: "idle", error: null, saves: 0 };
export const useSaving = create<Saving>()(() => CLOSED);

/** A review as fetched; `unsaved` when it holds edits an earlier save could not store. */
export interface Loaded {
  reviewed: Reviewed;
  etag: string | null;
  unsaved: boolean;
}

const etags = new Map<string, string | null>(); // the server's version each review is based on
const drafts = new Map<string, Reviewed>(); // left with edits that could not be saved
const leaving = new Map<string, Promise<void>>();
const stored = new WeakSet<Reviewed>(); // reviews never change in place, so each is one version
let running: Promise<unknown> = Promise.resolve();

/** One save at a time, in order: each one needs the version tag the one before it got. */
function queue<T>(job: () => Promise<T>): Promise<T> {
  const next = running.then(job);
  running = next.catch(() => undefined);
  return next;
}

async function put(docId: string, reviewed: Reviewed, overwrite = false) {
  etags.set(docId, await api.save(docId, reviewed, overwrite ? null : (etags.get(docId) ?? null)));
  stored.add(reviewed);
}

/** The review to open: the edits left behind when there are any, else the server's version. */
export async function fetchReview(docId: string): Promise<Loaded> {
  await leaving.get(docId); // a save from leaving it a moment ago
  const draft = drafts.get(docId);
  if (draft) return { reviewed: draft, etag: etags.get(docId) ?? null, unsaved: true };
  return { ...(await api.reviewed(docId)), unsaved: false };
}

export function openReview(docId: string, { reviewed, etag, unsaved }: Loaded) {
  drafts.delete(docId);
  etags.set(docId, etag);
  useReview.getState().load(reviewed, unsaved);
  useSaving.setState({ ...CLOSED, docId });
}

/** Save the open review now. False when it could not be saved; the reason is in the state.
 * `overwrite` replaces a version saved somewhere else. */
export function save(overwrite = false): Promise<boolean> {
  return queue(async () => {
    const { docId, status } = useSaving.getState();
    const { reviewed, dirty } = useReview.getState();
    if (!docId || !reviewed || !dirty) return true;
    if (status === "conflict" && !overwrite) return false; // the reviewer decides first
    const open = () => useSaving.getState().docId === docId;
    useSaving.setState({ status: "saving" }); // an earlier error stays up until a save works
    try {
      await put(docId, reviewed, overwrite);
      useReview.getState().markSaved(reviewed);
      if (open()) useSaving.setState((s) => ({ status: "idle", error: null, saves: s.saves + 1 }));
      return true;
    } catch (e) {
      const conflict = e instanceof ApiError && e.status === 412;
      if (open())
        useSaving.setState(
          conflict ? { status: "conflict", error: null } : { status: "error", error: (e as Error).message },
        );
      return false;
    }
  });
}

/** Drop the edits made here and load what the server has. */
export async function loadServerVersion(docId: string) {
  const found = await api.reviewed(docId);
  if (useSaving.getState().docId === docId) openReview(docId, { ...found, unsaved: false });
}

/** The document is no longer on screen: save what is left in the background. */
export function leaveReview(docId: string) {
  const { docId: open, status } = useSaving.getState();
  if (open !== docId) return;
  const { reviewed, dirty } = useReview.getState();
  useSaving.setState(CLOSED);
  if (!reviewed || !dirty) return;
  drafts.set(docId, reviewed);
  const done = queue(async () => {
    try {
      if (status === "conflict") throw new Error("it was also changed in another tab");
      if (!stored.has(reviewed)) await put(docId, reviewed);
      drafts.delete(docId);
      useReview.getState().markSaved(reviewed);
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) return forgetReview(docId); // deleted
      toast(`Your last changes are not saved yet: ${(e as Error).message}. Open the document again to keep them.`, "error");
    }
  }).finally(() => {
    if (leaving.get(docId) === done) leaving.delete(docId);
  });
  leaving.set(docId, done);
}

/** The document was deleted: nothing of it is kept. */
export function forgetReview(docId: string) {
  drafts.delete(docId);
  etags.delete(docId);
}

/** Whether closing the window now would lose edits. */
export const hasUnsaved = () => drafts.size > 0 || (useSaving.getState().docId !== null && useReview.getState().dirty);

/** Text fields hand over their text when they lose focus: do that before saving or leaving. */
export function commitField() {
  const field = document.activeElement;
  if (field instanceof HTMLInputElement || field instanceof HTMLTextAreaElement) {
    field.blur();
    return field;
  }
  return null;
}
