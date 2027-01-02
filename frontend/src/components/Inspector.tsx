import { AlertTriangle, ArrowRight, ArrowUpFromLine, Check, ChevronDown, Image as ImageIcon, IndentDecrease, IndentIncrease, Languages, Layers, ListChecks, ListTree, Merge, Pilcrow, Table2, Trash2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Switch } from "./Switch";
import { calm, EASE, scrollHow } from "../motion";
import { AltSuggestPanel } from "./AltSuggestPanel";
import { MarkDecorative } from "./Decorative";
import { FormulaPanel, isFormulaCandidate } from "./FormulaPanel";
import { LanguageSelect, OTHER } from "./LanguageSelect";
import { fieldBox } from "../forms";
import { languageName, validLang } from "../languages";
import { Pager, pageSlice } from "./Pager";
import {
  canIndent,
  canOutdent,
  furnitureGroups,
  headerPattern,
  IN_ITEM_TYPES,
  itemLevel,
  isDecorative,
  listBefore,
  missingAlt, nameOf, notesFor, pagesText, summary, tableJoin, tableOfCaption, tableOverlaps, tagOf, TYPE_NAME, type Note } from "../review";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { boxText, pageRuns, textIn } from "../pageText";
import { gridOf, type Axis, type TextFor } from "../tableGrid";
import { linesOn } from "../scans";
import { BOXED, describe, useReview } from "../store";
import { useOpen, usePanels } from "../panels";
import type { BBox, BoxTag, ListItem, TableCell } from "../types";
import { toast } from "../toasts";

function Notes({ notes }: { notes: Note[] }) {
  if (!notes.length) return null;
  return (
    <ul className="notes">
      {notes.map((n) => (
        <li key={n.code} className={`note ${n.level}`}>
          <AlertTriangle aria-hidden="true" />
          <span>
            <strong>{n.level === "decide" ? "Decide:" : "Check:"}</strong> {n.message}
          </span>
        </li>
      ))}
    </ul>
  );
}

const LEVELS = [1, 2, 3, 4, 5, 6];
const PREVIEW_ROWS = 6;

/** What part of the table the reviewer is working on: the preview follows it. */
interface Focus {
  row: number;
  col: number;
}

/**
 * Header cells as a pattern: n header rows at the top (column headers), m header columns at the
 * left (row headers). Covers what real tables do; a per-cell pattern shows as "Custom" until the
 * reviewer picks one.
 */
function TableHeaders({ index }: { index: number }) {
  const e = useReview((s) => s.reviewed!.elements[index]);
  const setTableHeaders = useReview((s) => s.setTableHeaders);
  const { rows: rowCount, cols: colCount } = gridOf(e);
  const pattern = headerPattern(e);
  const current = pattern ?? { rows: -1, cols: -1 };
  const choose = (rows: number, cols: number) => setTableHeaders(index, rows, cols);
  const options = (max: number) => Array.from({ length: Math.max(0, max) + 1 }, (_, n) => n);
  return (
    <div className="stack-sm">
      <div className="header-picker">
        <p className="field-label" id="header-rows-label">
          Header rows at the top
        </p>
        <Switch className="segmented small" aria-labelledby="header-rows-label">
          {options(Math.min(3, rowCount - 1)).map((n) => (
            <button
              key={n}
              type="button"
              aria-pressed={current.rows === n}
              onClick={() => choose(n, pattern ? pattern.cols : 0)}
            >
              {n}
            </button>
          ))}
        </Switch>
        <p className="field-label" id="header-cols-label">
          Header columns at the left
        </p>
        <Switch className="segmented small" aria-labelledby="header-cols-label">
          {options(Math.min(2, colCount - 1)).map((n) => (
            <button
              key={n}
              type="button"
              aria-pressed={current.cols === n}
              onClick={() => choose(pattern ? pattern.rows : 0, n)}
            >
              {n}
            </button>
          ))}
        </Switch>
      </div>
      {!pattern && (
        <p className="note confirm small">
          Custom headers: they follow no row/column pattern. Choosing a number above replaces them.
        </p>
      )}
    </div>
  );
}

/**
 * The grid as a real table (th with scope for headers), so screen reader users can check it too.
 * Long tables show a window of rows around the focused row; the focused row and column are marked.
 */
function TablePreview({ index, focus }: { index: number; focus: Focus }) {
  const e = useReview((s) => s.reviewed!.elements[index]);
  const { cells, rows: rowCount } = gridOf(e);
  const first = Math.max(0, Math.min(focus.row - 2, rowCount - PREVIEW_ROWS));
  const last = Math.min(rowCount, first + PREVIEW_ROWS);
  const shown = Array.from({ length: last - first }, (_, k) =>
    cells.filter((c) => c.row === first + k).sort((a, b) => a.col - b.col),
  );
  return (
    <div className="mini-table-wrap">
      <table className="mini-table">
        <caption>
          Preview{rowCount > PREVIEW_ROWS ? `: rows ${first + 1}–${last} of ${rowCount}` : ""}
        </caption>
        <tbody>
          {shown.map((row, k) => (
            <tr key={first + k} className={first + k === focus.row ? "focus-row" : undefined}>
              {row.map((c) => {
                const Cell = c.header ? "th" : "td";
                const inFocusCol = focus.col >= c.col && focus.col < c.col + c.col_span;
                return (
                  <Cell
                    key={c.col}
                    className={inFocusCol ? "focus-col" : undefined}
                    rowSpan={c.row_span > 1 ? Math.min(c.row_span, last - c.row) : undefined}
                    colSpan={c.col_span > 1 ? c.col_span : undefined}
                    scope={c.header === "column" ? "col" : c.header === "row" ? "row" : undefined}
                  >
                    {c.text.length > 24
                      ? `${c.text.slice(0, 24)}…`
                      : c.text || <span className="muted">{c.header_text ? `(${c.header_text})` : "(empty)"}</span>}
                  </Cell>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * Fix the grid the detector proposed: merge a row or column with the next (a wrapped cell read
 * as two lines), split one in two (two lines read as one), or split a merged cell. Cells take the
 * text under their new boxes, read from the page.
 */
function GridEditor({
  index,
  pdf,
  focus,
  setFocus,
}: {
  index: number;
  pdf?: PDFDocumentProxy;
  focus: Focus;
  setFocus: (f: Focus) => void;
}) {
  const e = useReview((s) => s.reviewed!.elements[index]);
  const mergeTableLines = useReview((s) => s.mergeTableLines);
  const splitTableLine = useReview((s) => s.splitTableLine);
  const splitTableCell = useReview((s) => s.splitTableCell);
  const grid = gridOf(e);
  const textFor = async (): Promise<TextFor | undefined> => {
    if (!pdf) return undefined;
    const runs = await pageRuns(pdf, e.page);
    return (b) => textIn(runs, b);
  };
  const merged = grid.cells
    .map((c, i) => ({ c, i }))
    .filter(({ c }) => c.row_span > 1 || c.col_span > 1);
  const range = (start: number, n: number) => (n > 1 ? `${start + 1}–${start + n}` : `${start + 1}`);

  const line = (axis: Axis) => {
    const isRow = axis === "row";
    const count = isRow ? grid.rows : grid.cols;
    const k = Math.min(isRow ? focus.row : focus.col, count - 1);
    const id = `grid-${axis}`;
    const name = isRow ? "row" : "column";
    const canMerge = k + 1 < count && !(count === 2 && (isRow ? grid.cols : grid.rows) === 1);
    return (
      <div className="grid-line">
        <label htmlFor={id} className="field-label">
          {isRow ? "Row" : "Column"}
        </label>
        <select
          id={id}
          value={k}
          onChange={(ev) => setFocus(isRow ? { ...focus, row: Number(ev.target.value) } : { ...focus, col: Number(ev.target.value) })}
        >
          {Array.from({ length: count }, (_, n) => (
            <option key={n} value={n}>
              {n + 1}
            </option>
          ))}
        </select>
        <div className="grid-actions">
        <button
          type="button"
          className="btn btn-light btn-sm"
          disabled={!canMerge}
          onClick={async () => {
            mergeTableLines(index, axis, k, await textFor());
            toast(`${isRow ? "Rows" : "Columns"} ${k + 1} and ${k + 2} merged`);
          }}
        >
          Merge with next {name}
        </button>
        <button
          type="button"
          className="btn btn-light btn-sm"
          onClick={async () => {
            splitTableLine(index, axis, k, await textFor());
            toast(`${isRow ? "Row" : "Column"} ${k + 1} split in two`);
          }}
        >
          Split {name} in two
        </button>
        </div>
      </div>
    );
  };

  return (
    <div className="grid-editor" role="group" aria-labelledby="grid-editor-label">
      <p className="field-label" id="grid-editor-label">
        Fix the grid
      </p>
      {line("row")}
      {line("col")}
      {merged.length > 0 && (
        <ul className="merged-cells" aria-label="Merged cells">
          {merged.slice(0, 6).map(({ c, i }) => (
            <li key={i}>
              <span>
                {c.text.trim().slice(0, 28) || "(empty)"}{" "}
                <span className="muted">
                  rows {range(c.row, c.row_span)}, columns {range(c.col, c.col_span)}
                </span>
              </span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={async () => {
                  splitTableCell(index, i, await textFor());
                  toast("Merged cell split");
                }}
                aria-label={`Split the merged cell at row ${c.row + 1}, column ${c.col + 1}`}
              >
                Split
              </button>
            </li>
          ))}
          {merged.length > 6 && <li className="muted">and {merged.length - 6} more</li>}
        </ul>
      )}
      <p className="hint small">
        Split cuts at the middle and reads the text under each part; undo if the line falls wrong and split again.
      </p>
    </div>
  );
}

/**
 * Small tables that share one header block: a table without header cells can join the table
 * before it (same columns), so its rows are read with that table's header row. A joined part
 * says so and can be separated again.
 */
function TableJoin({ index }: { index: number }) {
  const elements = useReview((s) => s.reviewed!.elements);
  const joinTable = useReview((s) => s.joinTable);
  const separateTable = useReview((s) => s.separateTable);
  const e = elements[index];
  const join = useMemo(() => tableJoin(elements, index), [elements, index]);
  if (e.continues) {
    return (
      <div className="join-box">
        <p className="small">
          Joined to {join.target !== null ? `table #${join.target + 1}` : "the table before it"}: read as one table,
          with its header row.
        </p>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => separateTable(index)}>
          Separate
        </button>
      </div>
    );
  }
  if (join.target === null || (e.cells ?? []).some((c) => c.header)) return null;
  const labels = join.between.map((k) => (elements[k].text ?? "").trim()).filter(Boolean);
  return (
    <div className="join-box">
      <p className="small strong">Shares the header row of table #{join.target + 1}?</p>
      {join.problem ? (
        <p className="small">Can't be joined: {join.problem}</p>
      ) : (
        <>
          <p className="small">
            Join it to #{join.target + 1}: a screen reader then reads its rows with that table's column names.
            {labels.length > 0 &&
              ` The text between them (${labels.map((l) => `"${l.length > 30 ? `${l.slice(0, 30)}…` : l}"`).join(", ")}) becomes a row of the table, read in its place.`}
          </p>
          <button type="button" className="btn btn-light btn-sm" onClick={() => joinTable(index)}>
            Join to #{join.target + 1}
          </button>
        </>
      )}
    </div>
  );
}

/** What an empty header cell heads: the cells below it (column header) or to its right (row header). */
function headed(cells: TableCell[], c: TableCell): string[] {
  const inCol = (x: TableCell) => x.col >= c.col && x.col < c.col + c.col_span;
  const inRow = (x: TableCell) => x.row >= c.row && x.row < c.row + c.row_span;
  const under =
    c.header === "column"
      ? cells.filter((x) => inCol(x) && x.row >= c.row + c.row_span).sort((a, b) => a.row - b.row)
      : cells.filter((x) => inRow(x) && x.col >= c.col + c.col_span).sort((a, b) => a.col - b.col);
  return under.map((x) => x.text.trim()).filter(Boolean);
}

/**
 * Header cells with nothing in them (often the corner above the row headers). A screen reader
 * reads each as a blank header with every cell it heads: the reviewer says what it stands for, or
 * makes it a data cell.
 */
function EmptyHeaders({ index }: { index: number }) {
  const e = useReview((s) => s.reviewed!.elements[index]);
  const cells = e.cells ?? [];
  const empty = cells.filter((c) => c.header && !c.text.trim());
  if (!empty.length) return null;
  const labelId = `empty-headers-${index}`;
  return (
    <div className="stack-sm">
      <p className="field-label" id={labelId}>
        Empty header cells
      </p>
      <p className="hint small" id={`${labelId}-hint`}>
        A screen reader reads an empty header cell as blank with every cell it heads. Type what it stands for (read
        in its place), or make it a data cell, as the corner above row headers usually is.
      </p>
      <ul className="empty-headers" aria-labelledby={labelId}>
        {empty.map((c) => (
          <EmptyHeaderRow key={`${c.row}-${c.col}`} index={index} cell={c} heads={headed(cells, c)} hintId={`${labelId}-hint`} />
        ))}
      </ul>
    </div>
  );
}

function EmptyHeaderRow(props: { index: number; cell: TableCell; heads: string[]; hintId: string }) {
  const { index, cell: c, heads, hintId } = props;
  const setHeaderText = useReview((s) => s.setHeaderText);
  const makeDataCell = useReview((s) => s.makeDataCell);
  const [draft, setDraft] = useState(c.header_text ?? "");
  useEffect(() => setDraft(c.header_text ?? ""), [c.header_text]);
  const id = `header-text-${index}-${c.row}-${c.col}`;
  const where = `Row ${c.row + 1}, column ${c.col + 1}`;
  const commit = () => setHeaderText(index, c.row, c.col, draft.trim());
  const shown = heads.slice(0, 3).map((t) => (t.length > 20 ? `${t.slice(0, 20)}…` : t));
  return (
    <li className="empty-header">
      <label htmlFor={id} className="mono-small">
        {where} ({c.header === "column" ? "column header" : "row header"})
      </label>
      <span className="empty-header-controls">
        <input
          id={id}
          className="header-text-input"
          value={draft}
          maxLength={200}
          placeholder="What it stands for"
          aria-describedby={`${id}-heads ${hintId}`}
          onChange={(ev) => setDraft(ev.target.value)}
          onBlur={commit}
          onKeyDown={(ev) => ev.key === "Enter" && commit()}
        />
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          aria-label={`Make it a data cell: ${where.toLowerCase()}`}
          onClick={() => makeDataCell(index, c.row, c.col)}
        >
          Make it a data cell
        </button>
      </span>
      <span className="small muted" id={`${id}-heads`}>
        {shown.length ? `Heads: ${shown.join(", ")}${heads.length > 3 ? `, and ${heads.length - 3} more` : ""}` : "Heads no cells with text"}
      </span>
    </li>
  );
}

/** The table section: headers, preview, grid. */
function TableEditor({ index, pdf }: { index: number; pdf?: PDFDocumentProxy }) {
  const e = useReview((s) => s.reviewed!.elements[index]);
  const [focus, setFocus] = useState<Focus>({ row: 0, col: 0 });
  if (!e.cells?.length) return <p className="hint small">This table has no cells to edit.</p>;
  return (
    <div className="stack-sm">
      <TableHeaders index={index} />
      <EmptyHeaders index={index} />
      <TablePreview index={index} focus={focus} />
      <p className="hint small">
        A screen reader reads the header with each data cell, so the listener knows which column or row a value
        belongs to.
      </p>
      <GridEditor index={index} pdf={pdf} focus={focus} setFocus={setFocus} />
    </div>
  );
}

const LIST_PAGE = 8;

/** The item a nested item belongs to: the nearest item before it one level up (`shift`: as if
 * the item were that much deeper). */
function parentItem(items: ListItem[], i: number, shift = 0): number {
  const level = itemLevel(items[i]) + shift;
  for (let k = i - 1; k >= 0; k--) if (itemLevel(items[k]) < level) return k;
  return -1;
}

/**
 * The items of a list, as the writer will tag them (one LI each). Detectors split a wrapped item
 * in two, or call text a list that isn't one: the reviewer joins items or turns the list back
 * into paragraphs. An indented item is part of a list inside the item it belongs to (a nested
 * list); the reviewer indents or outdents items to fix what the proposal read from the indents.
 */
function ListItems({ index }: { index: number }) {
  const e = useReview((s) => s.reviewed!.elements[index]);
  const mergeListItems = useReview((s) => s.mergeListItems);
  const setListItemLevel = useReview((s) => s.setListItemLevel);
  const listToParagraphs = useReview((s) => s.listToParagraphs);
  const [page, setPage] = useState(0);
  const items = e.items ?? [];
  const { start, end } = pageSlice(items.length, LIST_PAGE, page);
  return (
    <div className="stack-sm">
      <ol className="list-items" start={start + 1} aria-label="List items">
        {items.slice(start, end).map((item, k) => {
          const i = start + k;
          const level = itemLevel(item);
          return (
            <li key={i} className="list-item" style={level ? { marginLeft: `${level * 1.1}rem` } : undefined}>
              {level > 0 && <span className="list-level">in item {parentItem(items, i) + 1}: </span>}
              <span className="list-item-text">{item.text.trim() || <span className="muted">(no text)</span>}</span>
              <span className="list-item-actions">
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={!canIndent(items, i, e.continues)}
                  onClick={() => {
                    setListItemLevel(index, i, 1);
                    toast(`Item ${i + 1} moved into a list inside item ${parentItem(items, i, 1) + 1}`);
                  }}
                  aria-label={`Indent item ${i + 1}`}
                  title="Make it part of a list inside the item before it"
                >
                  <IndentIncrease aria-hidden="true" /> Indent
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  disabled={!canOutdent(items, i)}
                  onClick={() => {
                    setListItemLevel(index, i, -1);
                    toast(`Item ${i + 1} moved out one level`);
                  }}
                  aria-label={`Outdent item ${i + 1}`}
                  title="Move it out of the list it is nested in"
                >
                  <IndentDecrease aria-hidden="true" /> Outdent
                </button>
              {i + 1 < items.length && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => {
                    mergeListItems(index, i);
                    toast(`Items ${i + 1} and ${i + 2} joined`);
                  }}
                  aria-label={`Join with next: item ${i + 1} with item ${i + 2}`}
                  title="Join with the next item (one item split in two)"
                >
                  <Merge aria-hidden="true" /> Join with next
                </button>
              )}
              </span>
            </li>
          );
        })}
      </ol>
      <Pager label="List item pages" total={items.length} size={LIST_PAGE} index={page} onChange={setPage} compact />
      {items.length > 0 && (
        <button
          type="button"
          className="btn btn-light btn-sm"
          onClick={() => {
            listToParagraphs(index, (field) => fieldBox(e.page, field));
            toast(`List turned into ${items.length} paragraph${items.length === 1 ? "" : "s"}`);
          }}
        >
          <Pilcrow aria-hidden="true" /> Not a list: make {items.length === 1 ? "it a paragraph" : `${items.length} paragraphs`}
        </button>
      )}
    </div>
  );
}

/** A paragraph right after a list on the same page may be the list's missed last item. */
function JoinList({ index }: { index: number }) {
  const prev = useReview((s) => s.reviewed!.elements[index - 1]);
  const e = useReview((s) => s.reviewed!.elements[index]);
  const appendToList = useReview((s) => s.appendToList);
  if (!prev || prev.type !== "L" || prev.page !== e.page) return null;
  return (
    <div className="context-box">
      <p className="context-title">
        <ListChecks aria-hidden="true" /> Follows a list ({describe(prev, index - 1)})
      </p>
      <p className="hint small">If this paragraph is the list's last item, add it so it is read as one.</p>
      <button
        type="button"
        className="btn btn-light btn-sm"
        onClick={() => {
          appendToList(index);
          toast(`Added to ${describe(prev, index - 1)} as an item`);
        }}
      >
        <ListChecks aria-hidden="true" /> Add to the list above
      </button>
    </div>
  );
}

/**
 * A paragraph or table that goes on from the last item of the list right before it (a second
 * paragraph, a table in that item) is read inside that item.
 */
function InItem({ index }: { index: number }) {
  const elements = useReview((s) => s.reviewed!.elements);
  const setInItem = useReview((s) => s.setInItem);
  const e = elements[index];
  const list = useMemo(() => listBefore(elements, index), [elements, index]);
  if (!IN_ITEM_TYPES.has(e.type)) return null;
  const what = e.type === "Table" ? "table" : "paragraph";
  const item = list !== null ? `item ${elements[list].items?.length ?? 0} of list #${list + 1}` : "";
  if (e.in_item) {
    return (
      <div className="join-box">
        <p className="small">
          {list !== null
            ? `Part of ${item}: read inside that item, after its text.`
            : "Marked as part of a list item, but no list comes right before it: read where it is."}
        </p>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setInItem(index, false)}>
          Take out of the list item
        </button>
      </div>
    );
  }
  if (list === null) return null;
  return (
    <div className="join-box">
      <p className="small strong">Part of the list item above?</p>
      <p className="small">
        If this {what} goes on from {item} (say, its second paragraph), it is read inside that item.
      </p>
      <button
        type="button"
        className="btn btn-light btn-sm"
        onClick={() => {
          setInItem(index, true);
          toast(`Read as part of ${item}`);
        }}
      >
        <ListChecks aria-hidden="true" /> Read as part of {item}
      </button>
    </div>
  );
}

/**
 * A list after the paragraphs and tables in the last item of the list before it: often the same
 * list going on. Joined, they are read as one list.
 */
function ListContinue({ index }: { index: number }) {
  const elements = useReview((s) => s.reviewed!.elements);
  const continueList = useReview((s) => s.continueList);
  const separateTable = useReview((s) => s.separateTable);
  const e = elements[index];
  const list = useMemo(() => listBefore(elements, index), [elements, index]);
  if (list === null || list === index - 1) return null;
  if (e.continues) {
    return (
      <div className="join-box">
        <p className="small">Goes on from list #{list + 1}, past the text in its last item: read as one list.</p>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => separateTable(index)}>
          Separate
        </button>
      </div>
    );
  }
  return (
    <div className="join-box">
      <p className="small strong">Goes on from list #{list + 1}?</p>
      <p className="small">The text between is part of that list's last item. Join them to read one list.</p>
      <button type="button" className="btn btn-light btn-sm" onClick={() => continueList(index)}>
        <ListChecks aria-hidden="true" /> Join with list #{list + 1}
      </button>
    </div>
  );
}

/**
 * A table and text elements over the same words: the reviewer keeps one reading. Removing the
 * other lets what is kept tag those words (the writer tags each word once, first come first served).
 */
function OverlapChoice({ index }: { index: number }) {
  const elements = useReview((s) => s.reviewed!.elements);
  const select = useReview((s) => s.select);
  const keepReading = useReview((s) => s.keepReading);
  const overlaps = tableOverlaps(elements);
  const table = elements[index].type === "Table" ? index : overlaps.byText.get(index);
  const texts = table === undefined ? undefined : overlaps.byTable.get(table);
  if (table === undefined || !texts?.length) return null;
  const keepText = texts.includes(index) ? index : texts[0];
  const n = texts.length;
  return (
    <div className="context-box overlap-box" role="group" aria-labelledby="overlap-title">
      <p className="context-title" id="overlap-title">
        <Table2 aria-hidden="true" /> Two readings of the same text
      </p>
      <ul className="context-list">
        <li>
          <button type="button" className="link-button" onClick={() => select(table)}>
            {describe(elements[table], table)}
          </button>{" "}
          {summary(elements[table]).slice(0, 60)}
        </li>
        {texts.slice(0, 5).map((i) => (
          <li key={i}>
            <button type="button" className="link-button" onClick={() => select(i)}>
              {describe(elements[i], i)}
            </button>{" "}
            {summary(elements[i]).slice(0, 60)}
          </li>
        ))}
        {n > 5 && <li className="muted">and {n - 5} more</li>}
      </ul>
      <div className="button-row">
        <button
          type="button"
          className="btn btn-dark btn-sm"
          onClick={() => {
            keepReading(table, texts);
            toast(`Kept the table; removed ${n} text element${n === 1 ? "" : "s"}.`);
          }}
        >
          Keep the table
        </button>
        <button
          type="button"
          className="btn btn-light btn-sm"
          onClick={() => {
            keepReading(keepText, [table]);
            toast("Kept the text; removed the table.");
          }}
        >
          Keep the text
        </button>
      </div>
      <p className="hint small">
        Keep the table to read it cell by cell, or the text to read it as {n === 1 ? "a paragraph" : "paragraphs"}.
        Words that what you keep does not cover are not read aloud. Undo reverses either choice.
      </p>
    </div>
  );
}

/** Edit the selected element: what the writer supports today (tag and heading level, alt text,
 * remove). The page text is shown, never edited: export does not change what is on the page. */
const EDGES = ["Left", "Bottom", "Right", "Top"] as const;

/**
 * The box's edges in points (origin bottom-left of the page): the keyboard way to move or resize
 * a box, and exact where dragging is not. Commits on Enter or when focus leaves the group.
 */
function BoxFields({ index, pdf }: { index: number; pdf?: PDFDocumentProxy }) {
  const e = useReview((s) => s.reviewed!.elements[index]);
  const setBox = useReview((s) => s.setBox);
  const [draft, setDraft] = useState(e.bbox.map(String));
  useEffect(() => setDraft(e.bbox.map(String)), [e.bbox]);
  const values = draft.map(Number);
  const valid =
    values.every((v, i) => draft[i].trim() !== "" && Number.isFinite(v) && v >= 0) &&
    values[2] - values[0] >= 1 &&
    values[3] - values[1] >= 1;
  const commit = async () => {
    if (!valid) return;
    const bbox = values as BBox;
    setBox(index, bbox, pdf ? await boxText(pdf, e.page, bbox) : undefined);
  };
  return (
    <details className="box-details">
      <summary>
        Box position <span className="mono-small muted">[{e.bbox.map((v) => Math.round(v)).join(", ")}]</span>
      </summary>
      <div
        className="box-fields"
        role="group"
        aria-label="Box edges, in points from the bottom-left of the page"
        onBlur={(ev) => {
          if (!ev.currentTarget.contains(ev.relatedTarget as Node | null)) void commit();
        }}
      >
        {EDGES.map((edge, i) => (
          <label key={edge} className="box-field">
            <span className="field-label">{edge}</span>
            <input
              type="number"
              inputMode="decimal"
              step="1"
              min="0"
              value={draft[i]}
              aria-invalid={!valid}
              onChange={(ev) => setDraft(draft.map((d, k) => (k === i ? ev.target.value : d)))}
              onKeyDown={(ev) => ev.key === "Enter" && void commit()}
            />
          </label>
        ))}
      </div>
      {!valid && <p className="note decide small">Right must be past left and top above bottom, by at least 1 point.</p>}
      <p className="hint small">Or drag a corner of the box on the page. The text it covers updates with it.</p>
    </details>
  );
}

const BOX_TAGS: { tag: Exclude<BoxTag, "H">; label: string; about: string }[] = [
  { tag: "P", label: "P", about: "paragraph" },
  { tag: "Caption", label: "Caption", about: "of a table or figure" },
  { tag: "Note", label: "Note", about: "footnote or endnote" },
  { tag: "BlockQuote", label: "Quote", about: "quoted paragraph (BlockQuote)" },
  { tag: "Code", label: "Code", about: "program code" },
  { tag: "Formula", label: "Formula", about: "math described by alt text" },
  { tag: "Figure", label: "Figure", about: "described by alt text" },
];

/** Whether a list is a table of contents. */
function ContentsChoice({ index }: { index: number }) {
  const contents = useReview((s) => s.reviewed!.elements[index].role === "TOC");
  const setContents = useReview((s) => s.setContents);
  return (
    <div className="stack-sm">
      <p className="hint small">
        {contents
          ? "Tag: Table of contents. Each item is one entry; an entry indented under another belongs to it."
          : "Tag: List. If it is not really a list, turn it into paragraphs below."}
      </p>
      <button
        type="button"
        className="btn btn-ghost btn-sm"
        onClick={() => {
          setContents(index, !contents);
          toast(contents ? "Read as a plain list" : "Read as a table of contents");
        }}
      >
        {contents ? "Make it a plain list" : "This is a table of contents"}
      </button>
    </div>
  );
}

/** The language of a part that is not in the document's, so that a screen reader pronounces it right. */
function LanguageChoice({ index }: { index: number }) {
  const lang = useReview((s) => s.reviewed!.elements[index].lang);
  const docLang = useReview((s) => s.reviewed!.lang);
  const setLanguage = useReview((s) => s.setLanguage);
  const [asking, setAsking] = useState(false);
  const [draft, setDraft] = useState("");
  const apply = (to: string | null) => {
    const done = setLanguage([index], to);
    if (done) toast(`${done}. Undo takes it back.`);
    setAsking(false);
  };
  const bad = draft.trim() !== "" && !validLang(draft.trim());
  return (
    <div className="lang-choice">
      <label htmlFor="element-lang" className="field-label">
        <Languages aria-hidden="true" /> Language
      </label>
      <LanguageSelect
        id="element-lang"
        value={asking ? OTHER : (lang ?? "")}
        empty={`The document’s (${languageName(docLang)})`}
        describedBy="element-lang-hint"
        onChange={(v) => {
          if (v !== OTHER) return apply(v || null);
          setDraft(lang ?? "");
          setAsking(true);
        }}
      />
      {asking && (
        <form
          className="lang-other"
          onSubmit={(ev) => {
            ev.preventDefault();
            if (draft.trim() && !bad) apply(draft.trim());
          }}
        >
          <input
            aria-label="Language tag"
            aria-describedby="lang-tag-hint"
            aria-invalid={bad}
            className="input-pill"
            autoFocus
            autoComplete="off"
            spellCheck={false}
            value={draft}
            onChange={(ev) => setDraft(ev.target.value)}
          />
          <button type="submit" className="btn btn-light btn-sm" disabled={!draft.trim() || bad}>
            Set
          </button>
          <span className="hint small" id="lang-tag-hint">
            A language tag: cy for Welsh, fr-CA for French in Canada.
          </span>
        </form>
      )}
      <p className="hint small" id="element-lang-hint">
        For a quotation or passage in another language. A screen reader then switches to the voice for it.
      </p>
    </div>
  );
}

/** What the export does with a caption, note, quote or piece of code. */
function TagHint({ index }: { index: number }) {
  const elements = useReview((s) => s.reviewed!.elements);
  const { role } = elements[index];
  if (!role || role === "Formula" || role === "TOC") return null;
  const table = tableOfCaption(elements, index);
  const hint = {
    Caption:
      table !== null
        ? `Read as part of table #${table + 1}.`
        : "Read on its own, where it is in the reading order. For a table, put it right before or after the table.",
    Note: "A footnote or endnote. It is read where it is in the reading order.",
    BlockQuote: "Quoted paragraphs that follow each other are exported as one quotation.",
    Code: "Program code or computer output, not ordinary text.",
  }[role];
  return <p className="hint small">{hint}</p>;
}

export function Inspector({ pdf, docId, onCompare }: { pdf?: PDFDocumentProxy; docId?: string; onCompare?: (page: number) => void } = {}) {
  const reviewed = useReview((s) => s.reviewed);
  const index = useReview((s) => s.selected);
  const retag = useReview((s) => s.retag);
  // A figure turned into text takes the text its box covers on the page.
  const retagTo = async (type: BoxTag, level?: number) => {
    if (index === null || !e) return;
    const text = e.type === "Figure" && type !== "Figure" && type !== "Formula" && pdf ? await boxText(pdf, e.page, e.bbox) : undefined;
    retag(index, type, level, text);
  };
  const setAlt = useReview((s) => s.setAlt);
  const remove = useReview((s) => s.remove);
  const setChecked = useReview((s) => s.setChecked);
  const checkAndNext = useReview((s) => s.checkAndNext);
  const e = index === null ? undefined : reviewed?.elements[index];
  const notes = useMemo(() => notesFor(reviewed?.elements ?? []), [reviewed]);
  const [alt, setAltDraft] = useState(e?.alt ?? "");
  useEffect(() => setAltDraft(e?.alt ?? ""), [e?.alt, index]);

  const open = useOpen("inspector");
  const toggle = usePanels((s) => s.toggle);
  const unfold = usePanels((s) => s.open);
  // Selecting an element shows it, even when the inspector was folded away.
  useEffect(() => {
    if (index !== null) unfold("inspector");
  }, [index, unfold]);
  // And brings it back when another card was scrolled to, unless the work is going on in that card.
  const card = useRef<HTMLElement>(null);
  useEffect(() => {
    const pane = card.current?.closest(".pane-right");
    if (index === null || !card.current || !pane?.clientHeight || pane.contains(document.activeElement)) return;
    const c = card.current.getBoundingClientRect();
    const p = pane.getBoundingClientRect();
    if (c.bottom < p.top + 160 || c.top > p.bottom - 160)
      pane.scrollBy({ top: c.top - p.top - 16, behavior: scrollHow() });
  }, [index]);
  // The new element's details settle into place. Not remounted, so the focus stays where it is.
  const details = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (index === null || calm()) return;
    details.current?.animate({ opacity: [0.3, 1], transform: ["translateY(6px)", "none"] }, { duration: 260, easing: EASE });
  }, [index]);

  const tone = e ? `t-${e.type}${missingAlt(e) ? " missing" : ""}` : "";
  return (
    <section ref={card} className={`card inspector ${tone}${open ? "" : " folded"}`} aria-labelledby="inspector-title">
      <div className="card-head tinted">
        <h2 id="inspector-heading" className="inspector-toggle">
          <button type="button" aria-expanded={open} aria-controls="inspector-body" onClick={() => toggle("inspector")}>
            <span id="inspector-title" className="section-title">
              Element inspector
            </span>
            {e && index !== null && (
              <span className="inspected">
                #{index + 1} · <span className="tag-badge">{tagOf(e)}</span> · p{e.page}
              </span>
            )}
            <ChevronDown className={open ? "rotate" : ""} aria-hidden="true" />
          </button>
        </h2>
      </div>

      <div id="inspector-body" className="fold" hidden={!open}>
        {!e || index === null ? (
          <div className="empty-pane">
            <Layers size={24} aria-hidden="true" />
            <p className="strong">No element selected</p>
            <p className="hint">Select an element on the page or in the reading order.</p>
          </div>
        ) : (
          <div className="card-body stack-sm" ref={details}>
            <div className="check-row">
              <button
                type="button"
                className={`btn btn-sm ${e.confirmed ? "btn-ok" : "btn-light"}`}
                aria-pressed={Boolean(e.confirmed)}
                onClick={() => setChecked([index], !e.confirmed)}
              >
                <Check aria-hidden="true" /> {e.confirmed ? "Checked" : "Mark as checked"}
              </button>
              <button type="button" className="btn btn-dark btn-sm" onClick={() => checkAndNext(index)}>
                Check and go to next <ArrowRight aria-hidden="true" />
              </button>
            </div>
            <Notes notes={notes[index] ?? []} />
            <OverlapChoice index={index} />

            {e.type === "H" || e.type === "P" || e.type === "Figure" ? (
              <div>
                <p className="field-label" id="tag-label">
                  Tag
                </p>
                <div className="tag-grid" role="group" aria-labelledby="tag-label">
                  {LEVELS.map((n) => (
                    <button
                      key={n}
                      type="button"
                      aria-pressed={e.type === "H" && (e.level ?? 1) === n}
                      aria-label={`H${n}, heading level ${n}`}
                      onClick={() => void retagTo("H", n)}
                    >
                      H{n}
                    </button>
                  ))}
                  {BOX_TAGS.map(({ tag, label, about }) => (
                    <button
                      key={tag}
                      type="button"
                      className={tag === "Code" || tag === "Formula" || tag === "Figure" ? "wide" : "mid"}
                      aria-pressed={tagOf(e) === tag}
                      aria-label={`${label}, ${about}`}
                      onClick={() => void retagTo(tag)}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <TagHint index={index} />
                {e.type === "H" && reviewed!.elements.filter((x) => x.type === "H").length > 1 && (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => {
                      unfold("headings");
                      const heading = document.querySelector<HTMLButtonElement>("#headings-heading button");
                      heading?.scrollIntoView({ block: "start", behavior: scrollHow() });
                      heading?.focus({ preventScroll: true });
                    }}
                  >
                    <ListTree aria-hidden="true" /> Change several headings
                  </button>
                )}
                {e.type !== "Figure" && !e.role && (
                  <p className="hint small">
                    Formula and Figure: for math, or a picture made of text, that does not read well. You then describe
                    it in alt text.
                  </p>
                )}
              </div>
            ) : e.type === "L" ? (
              <ContentsChoice index={index} />
            ) : (
              <p className="hint small">
                Tag: {TYPE_NAME[e.type]}. Changing a {TYPE_NAME[e.type].toLowerCase()} into another type is not
                supported yet.
              </p>
            )}

            <LanguageChoice key={`lang-${index}`} index={index} />

            {e.type === "P" && !e.role && !e.in_item && <JoinList index={index} />}
            {(e.type === "P" || e.type === "Table") && <InItem index={index} />}

            {BOXED.has(e.type) && <BoxFields key={index} index={index} pdf={pdf} />}

            {e.type === "L" && (
              <div className="context-box">
                <p className="context-title">
                  <ListChecks aria-hidden="true" /> {nameOf(e)}: {e.items?.length ?? 0} {e.role ? "entries" : "items"}
                  {e.continues && " · continues the list before it"}
                </p>
                <ListContinue index={index} />
                <ListItems key={index} index={index} />
              </div>
            )}

            {e.type === "Table" && (
              <div className="context-box">
                <p className="context-title">
                  <Table2 aria-hidden="true" /> Table: {e.rows}×{e.cols},{" "}
                  {e.cells?.filter((c) => c.header).length ?? 0} header cells
                </p>
                <TableJoin index={index} />
                <TableEditor key={index} index={index} pdf={pdf} />
                {!!e.repeat_header_rows && (
                  <p className="hint small">
                    {e.repeat_header_rows} repeated header row{e.repeat_header_rows > 1 ? "s" : ""} on this page are
                    skipped (read once).
                  </p>
                )}
              </div>
            )}

            {e.type === "Figure" && (
              <div>
                <div className="field-label-row">
                  <label htmlFor="alt-text" className="field-label">
                    <ImageIcon aria-hidden="true" /> Alternative text
                  </label>
                  <span className={`pill ${alt.trim() ? "pill-ok" : "pill-danger"}`}>
                    {alt.trim() ? "Added" : "Missing"}
                  </span>
                </div>
                <textarea
                  id="alt-text"
                  lang={e.lang ?? reviewed!.lang}
                  rows={4}
                  value={alt}
                  aria-describedby="alt-hint"
                  placeholder="What does the figure show, and why does it matter here?"
                  onChange={(ev) => setAltDraft(ev.target.value)}
                  onBlur={() => setAlt(index, alt.trim())}
                />
                <p className="hint small" id="alt-hint">
                  Describe what the figure shows and why it matters. Saved when you leave the field.
                </p>
              </div>
            )}

            {docId && e.type === "Figure" && <AltSuggestPanel key={`alt-${index}`} index={index} docId={docId} />}

            {e.type === "Figure" && <MarkDecorative key={`decorative-${index}`} index={index} pdf={pdf} />}

            {docId && BOXED.has(e.type) && isFormulaCandidate(e) && (
              <FormulaPanel key={`formula-${index}`} index={index} docId={docId} />
            )}

            {e.text && (
              <div>
                <p className="field-label" id="page-text-label">
                  Text on the page
                </p>
                {/* Focusable: long text scrolls, and the keyboard must reach it. */}
                <blockquote className="page-text" lang={e.lang ?? reviewed!.lang} tabIndex={0} aria-labelledby="page-text-label">
                  {e.text}
                </blockquote>
                {onCompare && linesOn(reviewed!.recognised, e.page).length > 0 && (
                  <button type="button" className="link-button" onClick={() => onCompare(e.page)}>
                    Correct the text of this scan
                  </button>
                )}
              </div>
            )}

            <div className="remove-row">
              <button
                type="button"
                className="btn btn-outline-danger btn-sm"
                aria-describedby="remove-hint"
                onClick={() => {
                  remove(index);
                  toast("Removed from the structure. Its content becomes an Artifact.", "info");
                }}
              >
                <Trash2 aria-hidden="true" /> Remove from structure
              </button>
              <p className="hint small" id="remove-hint">
                {e.type === "Figure"
                  ? "For a box that should not be here. An image that tells the reader nothing is better marked as decorative: that is recorded."
                  : "Its content becomes an Artifact, which screen readers skip."}
              </p>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

// Flagged groups come first; a long book can have hundreds of distinct running headers.
const FURNITURE_PAGE = 20;

/** Running headers, footers and page numbers, grouped by repeated text. Ones that read like
 * content are flagged; promoting one makes its first occurrence a paragraph, read once. */
export function Furniture() {
  const artifacts = useReview((s) => s.reviewed?.artifacts ?? []);
  const promote = useReview((s) => s.promote);
  const [open, setOpen] = useState(true);
  const [listPage, setListPage] = useState(0);
  const groups = useMemo(() => furnitureGroups(artifacts), [artifacts]);
  const { start, end } = pageSlice(groups.length, FURNITURE_PAGE, listPage);
  const shown = groups.slice(start, end);
  return (
    <section className="card" aria-labelledby="furniture-heading">
      <h2 id="furniture-heading" className="card-head-button">
        <button type="button" aria-expanded={open} aria-controls="furniture-body" onClick={() => setOpen(!open)}>
          <span className="section-title">
            Headers and footers <span className="count-pill">{artifacts.filter((a) => !isDecorative(a)).length}</span>
          </span>
          <ChevronDown className={open ? "rotate" : ""} aria-hidden="true" />
        </button>
      </h2>
      <div id="furniture-body" className="card-body stack-sm fold" hidden={!open}>
        <p className="hint small">Skipped by screen readers. Promote one if it is real content.</p>
        {groups.length === 0 ? (
          <p className="empty-line">No headers or footers detected.</p>
        ) : (
          <ul className="furniture-list">
            {shown.map((g) => (
              <li key={g.key} className={`furniture-item${g.review.length ? " flagged" : ""}`}>
                {g.review.length > 0 && (
                  <Notes notes={g.review.filter((f, i, all) => all.findIndex((x) => x.code === f.code) === i)} />
                )}
                <div className="furniture-row">
                  <div className="furniture-text">
                    <p>{g.text}</p>
                    <span className="mono-small">
                      {g.kind} · {pagesText(g.pages)}
                    </span>
                  </div>
                  <button
                    type="button"
                    className={`btn btn-sm ${g.review.length ? "btn-dark" : "btn-light"}`}
                    onClick={() => {
                      promote(g.indexes[0]);
                      toast(`Promoted to reading order as a paragraph (page ${g.pages[0]}).`);
                    }}
                  >
                    <ArrowUpFromLine aria-hidden="true" />
                    Promote<span className="visually-hidden"> to content: {g.text.slice(0, 50)}</span>
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
        <Pager
          label="Header and footer list pages"
          total={groups.length}
          size={FURNITURE_PAGE}
          index={listPage}
          onChange={setListPage}
          compact
        />
      </div>
    </section>
  );
}
