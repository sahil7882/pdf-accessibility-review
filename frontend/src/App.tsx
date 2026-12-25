import { useEffect, useRef, useState } from "react";
import { LucideProvider } from "lucide-react";
import { DocumentList } from "./components/DocumentList";
import { ReviewScreen } from "./components/ReviewScreen";
import { SettingsScreen } from "./components/SettingsScreen";
import { Toaster } from "./components/Shell";
import { useAi } from "./aiSettings";
import { withTransition } from "./motion";
import { commitField, hasUnsaved } from "./saving";

/** Hash routes: "#/" the document list, "#/doc/<id>" the review workbench, "#/settings". */
function route(): { docId: string | null; settings: boolean } {
  const m = /^#\/doc\/([0-9a-f]{32})$/.exec(window.location.hash);
  return { docId: m ? m[1] : null, settings: window.location.hash === "#/settings" };
}

const toMain = () => document.getElementById("main")?.focus({ preventScroll: true });

export function App() {
  const [{ docId, settings }, setRoute] = useState(route);
  const loadAi = useAi((s) => s.load);
  useEffect(() => {
    void loadAi();
  }, [loadAi]);
  useEffect(() => {
    const onHash = () => {
      commitField(); // the browser's Back button leaves a field without a blur
      withTransition(() => setRoute(route()));
    };
    const onUnload = (e: BeforeUnloadEvent) => {
      commitField();
      if (hasUnsaved()) e.preventDefault();
    };
    window.addEventListener("hashchange", onHash);
    window.addEventListener("beforeunload", onUnload);
    return () => {
      window.removeEventListener("hashchange", onHash);
      window.removeEventListener("beforeunload", onUnload);
    };
  }, []);

  // A new screen: say so in the tab title and take the focus along, or a screen reader stays silent.
  // No file name in the title, which browsers keep in a history that may be synced.
  const screen = docId ? `doc ${docId}` : settings ? "settings" : "documents";
  const last = useRef(screen);
  const moved = last.current !== screen;
  useEffect(() => {
    document.title = `${docId ? "Workbench" : settings ? "Settings" : "Documents"} - PDF Accessibility Review`;
    if (last.current === screen) return;
    last.current = screen;
    toMain();
  }, [screen, docId, settings]);

  return (
    <LucideProvider size={16} strokeWidth={1.75}>
      <a
        className="skip-link"
        href="#main"
        onClick={(e) => {
          e.preventDefault(); // the address after # is the screen, so following it would leave this one
          toMain();
        }}
      >
        Skip to main content
      </a>
      {docId ? <ReviewScreen key={docId} docId={docId} arrived={moved} /> : settings ? <SettingsScreen /> : <DocumentList />}
      <Toaster />
    </LucideProvider>
  );
}
