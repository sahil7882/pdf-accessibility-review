import { useEffect, useState } from "react";
import { describe, useReview } from "../store";
import type { ReviewFlag } from "../types";

function Flags({ flags }: { flags?: ReviewFlag[] }) {
  if (!flags?.length) return null;
  return (
    <ul className="flags">
      {flags.map((f, i) => (
        <li key={i} className={`flag ${f.level}`}>
          <strong>{f.level === "decide" ? "Decide" : "Check"}:</strong> {f.message}
        </li>
      ))}
    </ul>
  );
}

/** Edit the selected element. Only the edits the skeleton supports: tag, heading level, alt text,
 * remove. Table grids and list items are reviewed in later iterations. */
export function Inspector() {
  const reviewed = useReview((s) => s.reviewed);
  const index = useReview((s) => s.selected);
  const retag = useReview((s) => s.retag);
  const setAlt = useReview((s) => s.setAlt);
  const remove = useReview((s) => s.remove);
  const e = index === null ? undefined : reviewed?.elements[index];
  const [alt, setAltDraft] = useState(e?.alt ?? "");
  useEffect(() => setAltDraft(e?.alt ?? ""), [e?.alt, index]);

  if (!e || index === null) {
    return (
      <section className="inspector" aria-labelledby="inspector-heading">
        <h2 id="inspector-heading">Element</h2>
        <p className="hint">Select an element on the page or in the reading order.</p>
      </section>
    );
  }
  const tag = e.type === "H" ? `H${e.level ?? 1}` : e.type;
  return (
    <section className="inspector" aria-labelledby="inspector-heading">
      <h2 id="inspector-heading">
        Element {describe(e, index)} <span className="muted">page {e.page}</span>
      </h2>
      <Flags flags={e.review} />
      {(e.type === "H" || e.type === "P") && (
        <div className="field">
          <label htmlFor="tag-select">Tag</label>
          <select
            id="tag-select"
            value={tag}
            onChange={(ev) => {
              const v = ev.target.value;
              if (v === "P") retag(index, "P");
              else retag(index, "H", Number(v.slice(1)));
            }}
          >
            <option value="P">P — paragraph</option>
            {[1, 2, 3, 4, 5, 6].map((n) => (
              <option key={n} value={`H${n}`}>
                H{n} — heading level {n}
              </option>
            ))}
          </select>
        </div>
      )}
      {e.type === "Figure" && (
        <div className="field">
          <label htmlFor="alt-text">Alternative text</label>
          <textarea
            id="alt-text"
            rows={4}
            value={alt}
            aria-describedby="alt-hint"
            onChange={(ev) => setAltDraft(ev.target.value)}
            onBlur={() => setAlt(index, alt.trim())}
          />
          <p className="hint" id="alt-hint">
            Describe what the figure shows and why it matters. A figure without alt text fails review.
          </p>
        </div>
      )}
      {e.type === "Table" && (
        <p className="hint">
          Table: {e.rows}×{e.cols}, {e.cells?.filter((c) => c.header).length ?? 0} header cells.
        </p>
      )}
      {e.type === "L" && <p className="hint">List: {e.items?.length ?? 0} items.</p>}
      {e.text && (
        <details className="text-preview">
          <summary>Text</summary>
          <p>{e.text}</p>
        </details>
      )}
      <button type="button" className="danger" onClick={() => remove(index)}>
        Remove element (its content becomes an Artifact)
      </button>
    </section>
  );
}

/** Running headers, footers and page numbers, which are left out of the reading order. Ones that
 * read like content are flagged; promoting one makes it a paragraph, read once. */
export function Furniture() {
  const artifacts = useReview((s) => s.reviewed?.artifacts ?? []);
  const promote = useReview((s) => s.promote);
  if (!artifacts.length) return null;
  const order = artifacts
    .map((a, i) => ({ a, i }))
    .sort((x, y) => Number(!!y.a.review?.length) - Number(!!x.a.review?.length));
  return (
    <section className="furniture" aria-labelledby="furniture-heading">
      <h2 id="furniture-heading">Headers and footers ({artifacts.length})</h2>
      <p className="hint">Skipped by screen readers. Promote one if it is real content.</p>
      <ul>
        {order.map(({ a, i }) => (
          <li key={i}>
            <span className="muted">
              {a.kind.replace("page_", "")}, page {a.page}:
            </span>{" "}
            {a.text.slice(0, 90)}
            <Flags flags={a.review} />
            <button type="button" className="link-button" onClick={() => promote(i)}>
              Promote to content<span className="visually-hidden">: {a.text.slice(0, 40)}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
