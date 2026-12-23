import { AlertTriangle, ArrowRight } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { useReview } from "../store";
import type { DocumentLink, DocumentLinks } from "../types";
import { CollapsibleCard } from "./CollapsibleCard";
import { Pager, pageSlice } from "./Pager";

const PAGE_SIZE = 6;
const MAX_TEXT = 500;

const WHY: Record<NonNullable<DocumentLink["flag"]>, string> = {
  "no-text": "No readable words on the page. Say where the link leads.",
  generic: "Says nothing about where the link leads when it is read on its own.",
  address: "Read as a web address, character by character in some screen readers. A name is easier to follow.",
  differs: "The PDF's own description is read instead of the words on the page.",
};

function LinkRow({ link, onShow }: { link: DocumentLink; onShow: () => void }) {
  const given = useReview(
    (s) => s.reviewed?.links?.find((l) => l.page === link.page && l.index === link.index)?.text,
  );
  const setLinkText = useReview((s) => s.setLinkText);
  const said = given ?? link.description;
  const [draft, setDraft] = useState(said);
  useEffect(() => setDraft(said), [said]);
  const id = `link-${link.page}-${link.index}`;
  const warn = given === undefined && link.flag;
  const words = link.text || "no words";
  return (
    <li className="link-row">
      <label htmlFor={id} className="visually-hidden">
        Description of the link on page {link.page}: {words}
      </label>
      <div className="link-field">
        <input
          id={id}
          type="text"
          maxLength={MAX_TEXT}
          value={draft}
          aria-describedby={`${id}-more`}
          onChange={(ev) => setDraft(ev.target.value)}
          onBlur={() => {
            const text = draft.trim().replace(/\s+/g, " ");
            // Empty, or what export writes anyway: nothing of the reviewer's to keep.
            setLinkText(link, text && text !== link.description ? text : null);
            setDraft(text || link.description);
          }}
        />
        <button
          type="button"
          className="icon-button tiny"
          aria-label={`Show the link on page ${link.page}: ${words}`}
          onClick={onShow}
        >
          <ArrowRight size={13} aria-hidden="true" />
        </button>
      </div>
      <div id={`${id}-more`}>
        <p className="mono-small link-target">
          p{link.page} · {link.target}
        </p>
        {warn && (
          <p className="small link-why">
            <AlertTriangle size={13} aria-hidden="true" /> <span>{WHY[warn]}</span>
          </p>
        )}
        {given !== undefined && link.text && given !== link.text && (
          <p className="small">Read instead of: {link.text}</p>
        )}
        {warn === "differs" && <p className="small">On the page: {link.text}</p>}
      </div>
      {warn === "differs" && (
        <button type="button" className="link-button" onClick={() => setLinkText(link, link.text)}>
          Use the words on the page
        </button>
      )}
    </li>
  );
}

/** The document's links: what a screen reader says for each, where it leads, and which ones need a
 * better description. Without the reviewer's, export describes a link by its own words. */
export function LinksCard({ docId, onShow }: { docId: string; onShow: (link: DocumentLink) => void }) {
  const chosen = useReview((s) => s.reviewed?.links);
  const keep = useReview((s) => s.reviewed?.tags_choice === "keep");
  const [found, setFound] = useState<DocumentLinks | "failed" | null>(null);
  const [all, setAll] = useState(false);
  const [page, setPage] = useState(0);
  useEffect(() => {
    let live = true;
    setFound(null);
    api
      .links(docId)
      .then((r) => live && setFound(r))
      .catch(() => live && setFound("failed"));
    return () => {
      live = false;
    };
  }, [docId]);

  // The original's own tags go out unchanged, links included.
  if (keep || !found) return null;
  if (found === "failed")
    return (
      <CollapsibleCard id="links" title="Links">
        <p className="small">The links could not be read. Reload the page to try again.</p>
      </CollapsibleCard>
    );
  const { links, plain } = found;
  if (!links.length && !plain.length) return null;

  const flagged = links.filter((l) => l.flag);
  const done = new Set((chosen ?? []).map((l) => `${l.page}/${l.index}`));
  const open = flagged.filter((l) => !done.has(`${l.page}/${l.index}`)).length;
  // A link described just now stays in the list, so the keyboard is not left on a row that is gone.
  const shown = all || !flagged.length ? links : flagged;
  const { start, end } = pageSlice(shown.length, PAGE_SIZE, page);
  const show = (value: boolean) => {
    setAll(value);
    setPage(0);
  };
  return (
    <CollapsibleCard
      id="links"
      title={
        <>
          Links <span className="count-pill">{links.length}</span>
        </>
      }
    >
      {links.length > 0 && (
        <>
          <p className="hint small">
            What a screen reader says for each link. Change a description that doesn't say where the link leads; the
            page itself stays the same.
          </p>
          <p className="small" role="status">
            {open ? `${open} to check` : "Nothing left to check"}
          </p>
          {flagged.length > 0 && (
            <div className="filter-pills" role="group" aria-label="Show links">
              <button type="button" className="pill-button" aria-pressed={!all} onClick={() => show(false)}>
                Flagged <span className="count">{flagged.length}</span>
              </button>
              <button type="button" className="pill-button" aria-pressed={all} onClick={() => show(true)}>
                All <span className="count">{links.length}</span>
              </button>
            </div>
          )}
          <ul className="link-list" aria-label="Links">
            {shown.slice(start, end).map((l) => (
              <LinkRow key={`${l.page}/${l.index}`} link={l} onShow={() => onShow(l)} />
            ))}
          </ul>
          <Pager label="Link pages" total={shown.length} size={PAGE_SIZE} index={page} onChange={setPage} compact />
        </>
      )}
      {plain.length > 0 && (
        <details className="small">
          <summary>
            {plain.length} address{plain.length === 1 ? "" : "es"} in the text {plain.length === 1 ? "is" : "are"} not
            {plain.length === 1 ? " a link" : " links"}
          </summary>
          <p>Screen readers may not offer these as links. Adding links would change the page, so do that in the source
            document.</p>
          <ul className="plain-links">
            {plain.slice(0, 50).map((p, i) => (
              <li key={i}>
                p{p.page} · {p.text}
              </li>
            ))}
          </ul>
          {plain.length > 50 && <p>And {plain.length - 50} more.</p>}
        </details>
      )}
    </CollapsibleCard>
  );
}
