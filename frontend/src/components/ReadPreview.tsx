import { AlertTriangle } from "lucide-react";
import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { fieldsByElement, type FieldView, type SaidField } from "../forms";
import { languageName } from "../languages";
import { elementsIn, readingOf, type ReadBlock } from "../reading";
import { describe, useReview } from "../store";
import { Pager, pageSlice } from "./Pager";

const PAGE_SIZE = 60;

/** Words a screen reader adds to the text. */
const Say = ({ children }: { children: ReactNode }) => <span className="say" lang="en">{children}</span>;
const Warn = ({ children }: { children: ReactNode }) => (
  <span className="read-warn" lang="en">
    <AlertTriangle aria-hidden="true" /> {children}
  </span>
);
const count = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/** What is said before a text that is more than a paragraph. */
const SAID = { Caption: "caption", Note: "note", BlockQuote: "block quote", Code: "code", Formula: "formula", TOC: "table of contents" } as const;

/** The form fields read at this point. */
function Fields({ fields }: { fields?: SaidField[] }) {
  return fields?.map((f) => (
    <p key={f.key} className="read-field">
      {f.question && <Say>{f.question}:</Say>} {f.name || <Warn>field without a name</Warn>}{" "}
      <Say>
        {f.kind}
        {f.required && ", required"}
      </Say>
    </p>
  ));
}

/** A block in its language, which says how a screen reader pronounces it. */
function Spoken({ block, docLang, className }: { block: ReadBlock; docLang: string; className?: string }) {
  return (
    <div className={className} lang={block.lang ?? docLang}>
      {block.lang && (
        <span className="lang-badge" lang="en">
          <span className="visually-hidden">Read with the voice for </span>
          {languageName(block.lang)}
        </span>
      )}
      <Content block={block} docLang={docLang} />
      <Fields fields={block.fields} />
    </div>
  );
}

function Content({ block: b, docLang }: { block: ReadBlock; docLang: string }) {
  switch (b.kind) {
    case "heading":
      return (
        <p>
          <Say>heading level {b.level}</Say> <strong>{b.text || <Warn>no text</Warn>}</strong>
          {b.level !== b.set && (
            <Warn>
              You set H{b.set}. The export writes H{b.level}, because headings start at H1 and don&rsquo;t skip a level.
            </Warn>
          )}
        </p>
      );
    case "figure":
      return (
        <p>
          <Say>{b.role ? SAID[b.role] : "graphic"}</Say> {b.alt || <Warn>no alternative text</Warn>}
        </p>
      );
    case "text":
      return (
        <p>
          {b.role && <Say>{SAID[b.role]}</Say>} {b.text || <Warn>nothing to read: this element has no text</Warn>}
        </p>
      );
    case "list":
      return (
        <>
          {b.items.map((it, i) => (
            <div key={i} style={{ paddingLeft: `${it.level * 1.4}rem` }}>
              {it.opens !== undefined && (
                <p>
                  <Say>
                    {b.role && i === 0 ? SAID[b.role] : "list"} with{" "}
                    {b.role ? `${it.opens} entr${it.opens === 1 ? "y" : "ies"}` : count(it.opens, "item")}
                  </Say>
                </p>
              )}
              <div className="read-item">
                <p>{it.text || <Warn>empty item</Warn>}</p>
                <Fields fields={it.fields} />
                {it.blocks.map((inner) => (
                  <Spoken key={inner.index} block={inner} docLang={docLang} />
                ))}
              </div>
            </div>
          ))}
          <p>
            <Say>out of {b.role ? SAID[b.role] : "list"}</Say>
          </p>
        </>
      );
    case "table":
      return (
        <>
          <p>
            <Say>
              table with {count(b.rows.length, "row")} and {count(b.cols, "column")}
            </Say>
            {!b.headers && <Warn>no header cells: values are read without saying what they are</Warn>}
          </p>
          {b.rows.map((row, r) => (
            <p key={r} className="read-row">
              <Say>row {r + 1}</Say>{" "}
              {row.map((c, k) => (
                <Fragment key={k}>
                  {k > 0 && <span className="read-sep"> | </span>}
                  {c.headers.length > 0 && <Say>{c.headers.join(", ")}:</Say>}{" "}
                  {c.text ? c.header ? <strong>{c.text}</strong> : c.text : !c.fields && <Say>blank</Say>}
                  {c.fields?.map((f) => (
                    <Fragment key={f.key}>
                      {" "}
                      {f.name || <Warn>field without a name</Warn>} <Say>{f.kind}</Say>
                    </Fragment>
                  ))}
                </Fragment>
              ))}
            </p>
          ))}
          <p>
            <Say>out of table</Say>
          </p>
        </>
      );
  }
}

/** The whole document as text, in the order and with the words a screen reader gives it. */
export function ReadPreview({ page, fields, onSelect }: { page: number; fields: FieldView[]; onSelect: (index: number) => void }) {
  const reviewed = useReview((s) => s.reviewed!);
  const selected = useReview((s) => s.selected);
  const { elements } = reviewed;
  const blocks = useMemo(() => readingOf(elements, fieldsByElement(fields)), [elements, fields]);
  const blockOf = useMemo(() => {
    const map = new Map<number, number>();
    blocks.forEach((b, k) => elementsIn(b).forEach((i) => map.set(i, k)));
    return map;
  }, [blocks]);
  const [listPage, setListPage] = useState(0);
  const [target, setTarget] = useState<number | null>(null); // the block to bring into view
  const top = useRef<HTMLDivElement>(null);
  const rows = useRef(new Map<number, HTMLLIElement>());

  // Follow the selection, and the page when the reviewer turns to another one.
  const current = selected === null ? undefined : blockOf.get(selected);
  const wanted = useRef({ blocks, current, selected, elements });
  wanted.current = { blocks, current, selected, elements };
  useEffect(() => {
    const now = wanted.current;
    const onPage = now.selected !== null && now.elements[now.selected]?.page === page;
    const at = onPage ? now.current : now.blocks.findIndex((b) => b.page >= page);
    if (at === undefined || at < 0) return;
    setListPage(Math.floor(at / PAGE_SIZE));
    setTarget(at);
  }, [page, selected]);
  useEffect(() => {
    if (target === null) return;
    // To the top when the page was turned (the very first with the introduction above it), just into
    // view for a selection.
    const node = target === 0 ? top.current : rows.current.get(target);
    node?.scrollIntoView({ block: target > 0 && target === wanted.current.current ? "nearest" : "start" });
    setTarget(null);
  }, [target, listPage]);

  const { start, end } = pageSlice(blocks.length, PAGE_SIZE, listPage);
  const pager = (
    <Pager label="Reading preview pages" total={blocks.length} size={PAGE_SIZE} index={listPage} onChange={setListPage} compact />
  );
  return (
    <div className="read-view" ref={top}>
      <p className="hint small">
        What a screen reader says, in reading order, if you export now. The <Say>small words</Say> are the ones it adds;
        each screen reader words them a little differently. Headers, footers and decorative images are missing here
        because they are skipped.
      </p>
      {reviewed.tags_choice === "keep" && (
        <p className="notice small">
          This export keeps the PDF&rsquo;s own tags. The preview shows the elements in this review, which are not used
          then.
        </p>
      )}
      {pager}
      {blocks.length === 0 ? (
        <p className="strong">Nothing would be read: the review has no elements.</p>
      ) : (
        <ol className="read-list" aria-label="What a screen reader says">
          {blocks.slice(start, end).map((b, k) => {
            const at = start + k;
            return (
              <li
                key={b.index}
                ref={(node) => {
                  if (node) rows.current.set(at, node);
                  else rows.current.delete(at);
                }}
                className={at === current ? "selected" : undefined}
              >
                {(k === 0 || b.page !== blocks[at - 1].page) && <p className="read-page">Page {b.page}</p>}
                <div className="read-block">
                  <button
                    type="button"
                    className="read-num"
                    aria-label={`Select ${describe(elements[b.index], b.index)}`}
                    aria-current={at === current ? "true" : undefined}
                    onClick={() => onSelect(b.index)}
                  >
                    {b.index + 1}
                  </button>
                  <Spoken className="read-text" block={b} docLang={reviewed.lang} />
                </div>
              </li>
            );
          })}
        </ol>
      )}
      {pager}
    </div>
  );
}
