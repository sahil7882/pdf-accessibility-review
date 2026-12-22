import { Bookmark } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { useReview } from "../store";
import type { OriginalBookmarks } from "../types";

/** Acrobat's accessibility check expects bookmarks from this many pages (the export agrees). */
const LONG = 21;

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** What export does with the bookmarks: built from the reviewed headings, or, when the original
 * has its own, the reviewer's choice between keeping them and building new ones. */
export function BookmarksChoice({ docId }: { docId: string }) {
  const elements = useReview((s) => s.reviewed?.elements);
  const choice = useReview((s) => s.reviewed?.bookmarks ?? "keep");
  const setBookmarks = useReview((s) => s.setBookmarks);
  const [original, setOriginal] = useState<OriginalBookmarks | null>(null);
  useEffect(() => {
    let live = true;
    api
      .bookmarks(docId)
      .then((found) => live && setOriginal(found))
      .catch(() => live && setOriginal(null)); // an older server: say what the headings give
    return () => {
      live = false;
    };
  }, [docId]);
  const headings = useMemo(
    () => (elements ?? []).filter((e) => e.type === "H" && (e.text ?? "").trim()).length,
    [elements],
  );
  const own = original?.original ?? 0;
  const long = (original?.pages ?? 0) >= LONG;

  if (own === 0)
    return (
      <p className="small bookmarks-line">
        <Bookmark size={13} aria-hidden="true" />{" "}
        {headings
          ? `Bookmarks: ${plural(headings, "bookmark")} from the headings${long ? ", shown when the PDF opens" : ""}.`
          : long
            ? "No headings, so no bookmarks: a long document needs them to be navigable."
            : "No headings, so no bookmarks."}
      </p>
    );
  return (
    <fieldset className="choice-group bookmarks-choice">
      <legend className="small strong">
        <Bookmark size={13} aria-hidden="true" /> The original has {plural(own, "bookmark")}
      </legend>
      <label className="choice">
        <input type="radio" name="bookmarks" checked={choice === "keep"} onChange={() => setBookmarks("keep")} />
        <span className="small">Keep them</span>
      </label>
      <label className="choice">
        <input
          type="radio"
          name="bookmarks"
          checked={choice === "headings"}
          disabled={!headings}
          onChange={() => setBookmarks("headings")}
        />
        <span className="small">
          {headings ? `Replace them with ${plural(headings, "bookmark")} from the headings` : "Replace them (no headings yet)"}
        </span>
      </label>
    </fieldset>
  );
}
