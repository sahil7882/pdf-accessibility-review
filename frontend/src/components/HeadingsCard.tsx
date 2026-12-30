import { AlertTriangle, ArrowRight, IndentDecrease, IndentIncrease } from "lucide-react";
import { useMemo, useState } from "react";
import { DOUBTFUL_HEADING, notesFor, tagOf } from "../review";
import { describe, useReview } from "../store";
import { toast } from "../toasts";
import type { Element } from "../types";
import { CollapsibleCard } from "./CollapsibleCard";
import { Pager, pageSlice } from "./Pager";

const PAGE_SIZE = 15;
const LEVELS = [1, 2, 3, 4, 5, 6];
const HEADING_NOTES = new Set([DOUBTFUL_HEADING, "heading-skip", "heading-another-h1"]);

// A heading is remembered by where it is, not by its place in the reading order, so the
// selection survives moving, adding and removing elements.
const keyOf = (e: Element) => `${e.page}|${e.bbox.join()}|${e.text ?? ""}`;

/**
 * The document's outline, to set the level of several headings in one step (and one undo).
 * Fixing the levels one by one is slow in a long document.
 */
export function HeadingsCard({ onShow }: { onShow: (index: number) => void }) {
  const elements = useReview((s) => s.reviewed?.elements);
  const levelHeadings = useReview((s) => s.levelHeadings);
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set());
  const [page, setPage] = useState(0);
  const headings = useMemo(
    () => (elements ?? []).flatMap((e, index) => (e.type === "H" ? [{ e, index, key: keyOf(e) }] : [])),
    [elements],
  );
  const notes = useMemo(() => notesFor(elements ?? []), [elements]);
  if (!headings.length) return null;

  const chosen = headings.filter((h) => picked.has(h.key));
  const { start, end } = pageSlice(headings.length, PAGE_SIZE, page);
  const pick = (group: typeof headings) => setPicked(new Set(group.map((h) => h.key)));
  const doubtful = headings.filter((h) => notes[h.index].some((n) => n.code === DOUBTFUL_HEADING));
  // The first H1 is usually the title: the others are the ones to change.
  const levels = LEVELS.map((level) => {
    const all = headings.filter((h) => (h.e.level ?? 1) === level);
    return level === 1
      ? { label: "H1 after the first", found: all.slice(1), show: all.length > 1 }
      : { label: `All H${level}`, found: all, show: all.length > 1 };
  });
  const groups = [{ label: "May not be headings", found: doubtful, show: doubtful.length > 0 }, ...levels].filter(
    (g) => g.show,
  );

  const apply = (to: number | "P" | "up" | "down") => {
    const done = levelHeadings(
      chosen.map((h) => h.index),
      to,
    );
    if (done) toast(done);
    else if (to === "up") toast("Not changed: H1 is the highest level.", "info");
    else if (to === "down") toast("Not changed: H6 is the lowest level.", "info");
    // The paragraphs leave this list, and with nothing selected the button just used is disabled.
    if (to === "P") document.querySelector<HTMLButtonElement>("#headings-heading button")?.focus();
  };

  return (
    <CollapsibleCard
      id="headings"
      title={
        <>
          Headings <span className="count-pill">{headings.length}</span>
        </>
      }
    >
      <p className="hint small">
        The outline a screen reader user moves through. Select headings, then set their level in one step.
      </p>
      {groups.length > 0 && (
        <div className="filter-pills" role="group" aria-label="Select headings">
          {groups.map((g) => (
            <button key={g.label} type="button" className="btn btn-light btn-sm" onClick={() => pick(g.found)}>
              {g.label} <span className="count">{g.found.length}</span>
            </button>
          ))}
        </div>
      )}
      <ul className="outline" aria-label="Outline">
        {headings.slice(start, end).map(({ e, index, key }) => {
          const note = notes[index].find((n) => HEADING_NOTES.has(n.code));
          return (
            <li key={index} className="outline-row t-H" style={{ paddingLeft: `${((e.level ?? 1) - 1) * 0.8}rem` }}>
              <label>
                <input
                  type="checkbox"
                  checked={picked.has(key)}
                  onChange={(ev) => {
                    const next = new Set(picked);
                    if (ev.target.checked) next.add(key);
                    else next.delete(key);
                    setPicked(next);
                  }}
                />
                <span className="tag-badge">{tagOf(e)}</span>{" "}
                <span className="outline-text">{e.text?.trim() || "(no text)"}</span>
                {note && (
                  <span className="outline-note" title={note.message}>
                    <AlertTriangle aria-hidden="true" />
                    <span className="visually-hidden">, {note.message.split(". ")[0]}</span>
                  </span>
                )}
              </label>
              <button
                type="button"
                className="icon-button tiny"
                aria-label={`Show ${describe(e, index)} on the page`}
                onClick={() => onShow(index)}
              >
                <ArrowRight aria-hidden="true" />
              </button>
            </li>
          );
        })}
      </ul>
      <Pager label="Heading pages" total={headings.length} size={PAGE_SIZE} index={page} onChange={setPage} compact />
      <p className="small outline-status" id="headings-selected">
        <span role="status">
          <strong>{chosen.length}</strong> of {headings.length} selected
        </span>
        {chosen.length > 0 && (
          <button
            type="button"
            className="link-button"
            onClick={() => {
              setPicked(new Set());
              document.querySelector<HTMLButtonElement>("#headings-heading button")?.focus();
            }}
          >
            Clear
          </button>
        )}
      </p>
      <div className="tag-grid" role="group" aria-label="Set the level of the selected headings">
        {LEVELS.map((n) => (
          <button
            key={n}
            type="button"
            disabled={!chosen.length}
            aria-label={`H${n}, set the selected headings to level ${n}`}
            onClick={() => apply(n)}
          >
            H{n}
          </button>
        ))}
        <button
          type="button"
          disabled={!chosen.length}
          aria-label="P, make the selected headings paragraphs"
          onClick={() => apply("P")}
        >
          P
        </button>
      </div>
      <div className="button-row">
        <button type="button" className="btn btn-light btn-sm" disabled={!chosen.length} onClick={() => apply("up")}>
          <IndentDecrease aria-hidden="true" /> One level up
        </button>
        <button type="button" className="btn btn-light btn-sm" disabled={!chosen.length} onClick={() => apply("down")}>
          <IndentIncrease aria-hidden="true" /> One level down
        </button>
      </div>
    </CollapsibleCard>
  );
}
