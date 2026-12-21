import { useEffect, useState } from "react";
import { DocumentList } from "./components/DocumentList";
import { ReviewScreen } from "./components/ReviewScreen";
import { SettingsScreen } from "./components/SettingsScreen";
import { Toaster } from "./components/Shell";
import { useAi } from "./aiSettings";

/** Hash routes: "#/" the document list, "#/doc/<id>" the review workbench, "#/settings". */
function route(): { docId: string | null; settings: boolean } {
  const m = /^#\/doc\/([0-9a-f]{32})$/.exec(window.location.hash);
  return { docId: m ? m[1] : null, settings: window.location.hash === "#/settings" };
}

export function App() {
  const [{ docId, settings }, setRoute] = useState(route);
  const loadAi = useAi((s) => s.load);
  useEffect(() => {
    void loadAi();
  }, [loadAi]);
  useEffect(() => {
    const onHash = () => setRoute(route());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  return (
    <>
      <a className="skip-link" href="#main">
        Skip to main content
      </a>
      {docId ? <ReviewScreen key={docId} docId={docId} /> : settings ? <SettingsScreen /> : <DocumentList />}
      <Toaster />
    </>
  );
}
