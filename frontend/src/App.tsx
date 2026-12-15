import { useEffect, useState } from "react";
import { DocumentList } from "./components/DocumentList";
import { ReviewScreen } from "./components/ReviewScreen";

/** Hash routes: "#/" the document list, "#/doc/<id>" the review screen. */
function route(): { docId: string | null } {
  const m = /^#\/doc\/([0-9a-f]{32})$/.exec(window.location.hash);
  return { docId: m ? m[1] : null };
}

export function App() {
  const [{ docId }, setRoute] = useState(route);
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
      <header className="app-header">
        <a className="app-name" href="#/">
          PDF/UA Remediator
        </a>
        <span className="app-tagline">local review workbench — documents stay on this computer</span>
      </header>
      {docId ? <ReviewScreen key={docId} docId={docId} /> : <DocumentList />}
    </>
  );
}
