import { AlertCircle, CheckCircle2, Cloud, Info, Lock, Settings } from "lucide-react";
import type { ReactNode } from "react";
import { privacyLine, useAi } from "../aiSettings";
import { useToasts } from "../toasts";

const LAST_DOC = "pdf-accessibility-review.last-doc";

export function rememberDoc(id: string) {
  try {
    sessionStorage.setItem(LAST_DOC, id);
  } catch {
    // storage unavailable: the Workbench link stays disabled
  }
}

function lastDoc(): string | null {
  try {
    return sessionStorage.getItem(LAST_DOC);
  } catch {
    return null;
  }
}

/** The bar on every screen: brand, where documents go, Documents/Workbench/Settings, screen actions. */
export function TopNav({ view, actions }: { view: "documents" | "workbench" | "settings"; actions?: ReactNode }) {
  const docId = lastDoc();
  const privacy = privacyLine(useAi((s) => s.settings));
  return (
    <header className="top-nav">
      <a className="brand" href="#/">
        PDF Accessibility Review
      </a>
      <nav className="segmented" aria-label="Screens">
        <a href="#/" aria-current={view === "documents" ? "page" : undefined}>
          Documents
        </a>
        {docId || view === "workbench" ? (
          <a
            href={docId ? `#/doc/${docId}` : window.location.hash}
            aria-current={view === "workbench" ? "page" : undefined}
          >
            Workbench
          </a>
        ) : (
          <span className="segmented-disabled" title="Open a document first">
            Workbench
          </span>
        )}
        <a href="#/settings" aria-current={view === "settings" ? "page" : undefined}>
          <Settings aria-hidden="true" /> Settings
        </a>
      </nav>
      <div className="top-nav-actions">
        <a className={`local-pill${privacy.cloud ? " cloud" : ""}`} href="#/settings">
          {privacy.cloud ? <Cloud aria-hidden="true" /> : <Lock aria-hidden="true" />}
          {privacy.text}
        </a>
        {actions}
      </div>
    </header>
  );
}

/** Toasts, announced politely. Rendered once, in App. */
export function Toaster() {
  const toasts = useToasts((s) => s.toasts);
  return (
    <div className="toasts" role="status" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.tone}${t.leaving ? " leaving" : ""}`}>
          {t.tone === "success" && <CheckCircle2 aria-hidden="true" />}
          {t.tone === "info" && <Info aria-hidden="true" />}
          {t.tone === "error" && <AlertCircle aria-hidden="true" />}
          <span>{t.message}</span>
        </div>
      ))}
    </div>
  );
}
