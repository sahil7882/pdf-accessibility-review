import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { DocumentInfo } from "../types";

const STAGE: Record<string, string> = {
  queued: "Waiting",
  detecting: "Detecting layout",
  proposing: "Proposing structure",
  fonts: "Checking fonts",
  ready: "Ready to review",
  failed: "Failed",
};

export function DocumentList() {
  const [docs, setDocs] = useState<DocumentInfo[] | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const watching = useRef(new Map<string, () => void>());

  const update = useCallback((doc: DocumentInfo) => {
    setDocs((prev) => (prev ?? []).map((d) => (d.id === doc.id ? doc : d)));
    if (doc.status === "ready") setMessage(`${doc.name} is ready to review.`);
    if (doc.status === "failed") setMessage(`${doc.name} failed: ${doc.error ?? "unknown error"}`);
  }, []);

  const watch = useCallback(
    (doc: DocumentInfo) => {
      if (doc.status === "ready" || doc.status === "failed" || watching.current.has(doc.id)) return;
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
      .catch((e) => setMessage(`Could not load documents: ${e.message}`));
    return () => {
      active.forEach((stop) => stop());
      active.clear();
    };
  }, [watch]);

  async function onUpload(event: React.FormEvent) {
    event.preventDefault();
    const file = fileInput.current?.files?.[0];
    if (!file) {
      setMessage("Choose a PDF file first.");
      return;
    }
    setBusy(true);
    try {
      const doc = await api.upload(file);
      setDocs((prev) => [doc, ...(prev ?? [])]);
      setMessage(`${doc.name} uploaded. Detecting its structure, this takes a few seconds per page.`);
      watch(doc);
      if (fileInput.current) fileInput.current.value = "";
    } catch (e) {
      setMessage(`Upload failed: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  async function onDelete(doc: DocumentInfo) {
    if (!window.confirm(`Delete ${doc.name} and all its files from this computer?`)) return;
    try {
      await api.remove(doc.id);
      setDocs((prev) => (prev ?? []).filter((d) => d.id !== doc.id));
      setMessage(`${doc.name} deleted.`);
    } catch (e) {
      setMessage(`Could not delete: ${(e as Error).message}`);
    }
  }

  return (
    <main id="main" tabIndex={-1} className="page-list">
      <h1>Documents</h1>
      <form className="upload" onSubmit={onUpload}>
        <label htmlFor="pdf-file">PDF to make accessible</label>
        <input id="pdf-file" ref={fileInput} type="file" accept="application/pdf,.pdf" />
        <button type="submit" disabled={busy}>
          {busy ? "Uploading…" : "Upload and detect"}
        </button>
      </form>
      <p role="status" aria-live="polite" className="status-line">
        {message}
      </p>
      {docs === null ? (
        <p>Loading…</p>
      ) : docs.length === 0 ? (
        <p>No documents yet. Upload an untagged PDF to start.</p>
      ) : (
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
            {docs.map((d) => (
              <tr key={d.id}>
                <th scope="row">
                  {d.status === "ready" ? <a href={`#/doc/${d.id}`}>{d.name}</a> : d.name}
                </th>
                <td>{d.pages ?? "–"}</td>
                <td>
                  {STAGE[d.status] ?? d.status}
                  {d.export_status === "exported" ? " · exported" : ""}
                  {d.status === "failed" && d.error ? <div className="error-text">{d.error}</div> : null}
                </td>
                <td>
                  <button type="button" className="link-button" onClick={() => onDelete(d)}>
                    Delete<span className="visually-hidden"> {d.name}</span>
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </main>
  );
}
