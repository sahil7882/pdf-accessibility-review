import { Loader2, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ApiError, api } from "../api";
import { useReview } from "../store";
import { toast } from "../toasts";
import type { RefreshCheck } from "../types";

/** For a document processed by an older version whose proposals a refresh would change (for
 * example formulas that came without text): say what would change and offer to rebuild the
 * proposals from the stored layout result. A refresh replaces the review, so ask first when the
 * reviewer has made changes. */
export function RefreshPanel({ docId }: { docId: string }) {
  const dirty = useReview((s) => s.dirty);
  const load = useReview((s) => s.load);
  const [found, setFound] = useState<RefreshCheck | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const replace = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    let live = true;
    api.refreshCheck(docId).then(
      (r) => live && setFound(r),
      () => undefined, // an older server: nothing to offer
    );
    return () => {
      live = false;
    };
  }, [docId]);
  useEffect(() => {
    if (confirming) replace.current?.focus();
  }, [confirming]);

  if (!found?.outdated) return null;
  const changes = found.edits > 0 || dirty;

  async function run() {
    setBusy(true);
    setError(null);
    try {
      const r = await api.refresh(docId, true);
      load(await api.reviewed(docId));
      setFound(r);
      setConfirming(false);
      toast(`Proposals refreshed: ${r.filled ?? 0} block${r.filled === 1 ? "" : "s"} given the page's text.`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" aria-labelledby="refresh-heading">
      <div className="card-body stack-sm">
        <h2 id="refresh-heading" className="mono-title">
          Proposals out of date
        </h2>
        <p className="small">
          This document was processed by an older version of the tool. Refreshing rebuilds the proposals from the
          layout found then, in a few seconds:
        </p>
        <ul className="small">
          {found.reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
        {changes && (
          <p className="notice small" role="note">
            Refreshing replaces your review
            {found.edits > 0 ? ` (${found.edits} saved change${found.edits === 1 ? "" : "s"})` : ""}
            {dirty ? ", and the changes you haven't saved" : ""}. The title and language are kept.
          </p>
        )}
        {!confirming ? (
          <button
            type="button"
            className="btn btn-dark btn-sm"
            disabled={busy}
            onClick={() => (changes ? setConfirming(true) : void run())}
          >
            {busy ? <Loader2 size={12} className="spin" aria-hidden="true" /> : <RefreshCw size={12} aria-hidden="true" />}
            Refresh the proposals
          </button>
        ) : (
          <div className="btn-row" role="group" aria-label="Replace your review with refreshed proposals?">
            <button type="button" ref={replace} className="btn btn-danger btn-sm" disabled={busy} onClick={() => void run()}>
              {busy && <Loader2 size={12} className="spin" aria-hidden="true" />}
              Replace my review
            </button>
            <button type="button" className="btn btn-ghost btn-sm" disabled={busy} onClick={() => setConfirming(false)}>
              Cancel
            </button>
          </div>
        )}
        {error && (
          <p className="alert alert-error" role="alert">
            Could not refresh: {error}
          </p>
        )}
      </div>
    </section>
  );
}
