import { useEffect, useState } from "react";
import { DocumentList } from "./components/DocumentList";
import { ReviewScreen } from "./components/ReviewScreen";
import { Toaster } from "./components/Shell";

/** Hash routes: "#/" the document list, "#/doc/<id>" the review workbench. */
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
      {docId ? <ReviewScreen key={docId} docId={docId} /> : <DocumentList />}
      <Toaster />
    </>
  );
}
