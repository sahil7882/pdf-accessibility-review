// What the reviewer sees about each element: a one-line summary and the review notes. Notes come
// from the pipeline (`review` flags in the contract) plus a few checks done here, on the current
// edit state, so they update as the reviewer works. None of them is a PDF/UA verdict: they
// point at what a person should look at.

import { isOpen } from "./scans";
import type { Artifact, BBox, Element, ListItem, RecognisedLine, ReviewFlag, Role, TableCell, TagsChoice } from "./types";

export type NoteLevel = ReviewFlag["level"];

export interface Note {
  code: string;
  level: NoteLevel; // "decide": the reviewer must act; "confirm": the reviewer should check
  message: string;
}

/** The smallest box that holds both boxes. */
export function unionBox(a: BBox, b: BBox): BBox {
  return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])];
}

/** The detector's flag on a heading that may be a list item or a sentence. */
export const DOUBTFUL_HEADING = "heading-doubtful";

/** The tag as a reviewer reads it: H2, P, Caption, L, Table, Figure. */
export function tagOf(e: Element): string {
  return e.type === "H" ? `H${e.level ?? 1}` : (e.role ?? e.type);
}

export const ROLE_NAME: Record<Role, string> = {
  Caption: "Caption",
  Note: "Note",
  BlockQuote: "Quote",
  Code: "Code block",
  Formula: "Formula",
  TOC: "Table of contents",
};

export const TYPE_NAME: Record<Element["type"], string> = {
  H: "Heading",
  P: "Paragraph",
  L: "List",
  Table: "Table",
  Figure: "Figure",
};

export const nameOf = (e: Element) => (e.role ? ROLE_NAME[e.role] : TYPE_NAME[e.type]);

export function missingAlt(e: Element): boolean {
  return e.type === "Figure" && !e.alt?.trim();
}

export function columnHeaders(e: Element): string[] {
  return (e.cells ?? [])
    .filter((c) => c.header === "column")
    .sort((a, b) => a.row - b.row || a.col - b.col)
    .map((c) => c.text.trim())
    .filter(Boolean);
}

/** One line for the reading-order list: the text, or what a list, table or figure holds. */
export function summary(e: Element): string {
  if (e.type === "Figure") return e.alt?.trim() || "(no alt text)";
  if (e.type === "L") {
    const items = e.items ?? [];
    const first = items[0]?.text.trim();
    return `${items.length} item${items.length === 1 ? "" : "s"}${first ? `: ${first}` : ""}`;
  }
  if (e.type === "Table") {
    const headers = columnHeaders(e);
    const size = `${e.rows ?? "?"}×${e.cols ?? "?"}`;
    return headers.length ? `${size}: ${headers.join(" | ")}` : `${size}, no header cells`;
  }
  return (e.text ?? "").trim();
}

const gap = (a: BBox, b: BBox) => Math.max(0, a[1] - b[3], b[1] - a[3]);

/** The table a caption is exported inside, or null: the one right before or after it on its page,
 * unless a figure on the other side is nearer or its words name a figure; not between two page parts
 * of a table. (The export has the same rule: `table_of_caption`.) */
export function tableOfCaption(elements: Element[], index: number): number | null {
  const e = elements[index];
  if (e.role !== "Caption" || /^\s*(fig|abb)/i.test(e.text ?? "")) return null;
  const near = [index - 1, index + 1].filter((k) => {
    const o = elements[k];
    return o && (o.type === "Table" || o.type === "Figure") && o.page === e.page && Boolean(o.in_item) === Boolean(e.in_item);
  });
  if (!near.length) return null;
  const k = near.reduce((a, b) => (gap(e.bbox, elements[b].bbox) < gap(e.bbox, elements[a].bbox) ? b : a));
  if (elements[k].type !== "Table") return null;
  const part = k > index ? elements[k] : elements.slice(index + 1).find((o) => o.type === "Table");
  return part?.continues ? null : k;
}

// Several components need the notes; a 700-page book has over 10,000 elements, so compute them
// once per version of the element list (the store replaces the array on every edit).
const notesCache = new WeakMap<Element[], Note[][]>();

/** Review notes for every element, in reading order. */
export function notesFor(elements: Element[]): Note[][] {
  let notes = notesCache.get(elements);
  if (!notes) {
    notes = computeNotes(elements);
    notesCache.set(elements, notes);
  }
  return notes;
}

/**
 * Text elements that sit on a table's text. Docling sometimes proposes a table and paragraphs over
 * the same words; the writer tags each word once, in the first element in reading order, and skips
 * the rest with a note. The reviewer should pick the reading instead.
 */
export interface Overlaps {
  byTable: Map<number, number[]>; // table index -> text element indexes on it
  byText: Map<number, number>; // text element index -> its table
}

// A text element counts when at least this share of its box is inside the table's box: the
// writer assigns words by their centre, so mostly-inside text is the text it would skip.
const OVERLAP_SHARE = 0.5;
const overlapCache = new WeakMap<Element[], Overlaps>();

export function tableOverlaps(elements: Element[]): Overlaps {
  const cached = overlapCache.get(elements);
  if (cached) return cached;
  const tablesByPage = new Map<number, number[]>();
  elements.forEach((e, i) => {
    if (e.type === "Table") tablesByPage.set(e.page, [...(tablesByPage.get(e.page) ?? []), i]);
  });
  const result: Overlaps = { byTable: new Map(), byText: new Map() };
  elements.forEach((e, i) => {
    if (e.type !== "P" && e.type !== "H" && e.type !== "L") return;
    const [x0, y0, x1, y1] = e.bbox;
    const area = Math.max(0, x1 - x0) * Math.max(0, y1 - y0);
    if (area === 0) return;
    for (const t of tablesByPage.get(e.page) ?? []) {
      const [tx0, ty0, tx1, ty1] = elements[t].bbox;
      const w = Math.min(x1, tx1) - Math.max(x0, tx0);
      const h = Math.min(y1, ty1) - Math.max(y0, ty0);
      if (w > 0 && h > 0 && (w * h) / area >= OVERLAP_SHARE) {
        result.byTable.set(t, [...(result.byTable.get(t) ?? []), i]);
        result.byText.set(i, t);
        break;
      }
    }
  });
  overlapCache.set(elements, result);
  return result;
}

const TEXT_TYPES = new Set(["H", "P", "L"]);

/**
 * Text elements whose box lies mostly on an earlier text element's box (≥ half of the smaller
 * box). The writer tags each word once, in the first element in reading order, so the later one
 * loses the shared words. Detectors rarely do this; a drawn or resized box can.
 * Returns: later element index -> the earlier one it overlaps.
 */
export function textOverlaps(elements: Element[]): Map<number, number> {
  const cached = textOverlapCache.get(elements);
  if (cached) return cached;
  const byPage = new Map<number, number[]>();
  elements.forEach((e, i) => {
    if (TEXT_TYPES.has(e.type)) byPage.set(e.page, [...(byPage.get(e.page) ?? []), i]);
  });
  const result = new Map<number, number>();
  const area = (b: BBox) => Math.max(0, b[2] - b[0]) * Math.max(0, b[3] - b[1]);
  for (const indexes of byPage.values()) {
    for (let j = 1; j < indexes.length; j++) {
      const b = elements[indexes[j]].bbox;
      for (let k = 0; k < j; k++) {
        const a = elements[indexes[k]].bbox;
        const w = Math.min(a[2], b[2]) - Math.max(a[0], b[0]);
        const h = Math.min(a[3], b[3]) - Math.max(a[1], b[1]);
        const smaller = Math.min(area(a), area(b));
        if (w > 0 && h > 0 && smaller > 0 && (w * h) / smaller >= OVERLAP_SHARE) {
          result.set(indexes[j], indexes[k]);
          break;
        }
      }
    }
  }
  textOverlapCache.set(elements, result);
  return result;
}
const textOverlapCache = new WeakMap<Element[], Map<number, number>>();

const refs = (indexes: number[]) =>
  indexes.length > 4
    ? `${indexes.slice(0, 3).map((i) => `#${i + 1}`).join(", ")} and ${indexes.length - 3} more`
    : indexes.map((i) => `#${i + 1}`).join(", ");

/** Every part of the list or table that part `index` belongs to, over the pages it continues on.
 * Any other element is its only part. */
export function partsOf(elements: Element[], index: number): number[] {
  const { type } = elements[index];
  if (type !== "L" && type !== "Table") return [index];
  const lists = elements.flatMap((e, i) => (e.type === type ? [i] : []));
  let from = lists.indexOf(index);
  let to = from + 1;
  while (from > 0 && elements[lists[from]].continues) from--;
  while (to < lists.length && elements[lists[to]].continues) to++;
  return lists.slice(from, to);
}

/** What can be read inside a list item besides its text. */
export const IN_ITEM_TYPES = new Set(["P", "Table"]);

/** The list a block at `index` would belong to as part of a list item: the L right before it,
 * past other blocks in the same item; null if anything else comes first. */
export function listBefore(elements: Element[], index: number): number | null {
  for (let k = index - 1; k >= 0; k--) {
    const e = elements[k];
    if (e.type === "L") return k;
    if (!(e.in_item && IN_ITEM_TYPES.has(e.type))) return null;
  }
  return null;
}

/** Notes that checking an element cannot answer: they need an edit. */
export const NEEDS_EDIT = new Set([
  "figure-no-alt",
  "table-no-headers",
  "table-empty-header",
  "overlaps-table",
  "overlaps-text",
  "overlaps-element",
  "list-item-no-list",
]);

function computeNotes(elements: Element[]): Note[][] {
  let previousLevel: number | null = null;
  let seenH1 = false;
  const overlaps = tableOverlaps(elements);
  const shared = textOverlaps(elements);
  return elements.map((e, index) => {
    const notes: Note[] = (e.review ?? []).map((f) => ({ ...f }));
    const add = (note: Note) => {
      if (!notes.some((n) => n.code === note.code)) notes.push(note);
    };
    if (missingAlt(e)) {
      add({
        code: "figure-no-alt",
        level: "decide",
        message:
          "No alternative text. Describe what the figure shows, or mark it as decorative if it tells the reader nothing.",
      });
    }
    // A joined part reads with the header row of the table it continues.
    if (e.type === "Table" && !e.continues && !(e.cells ?? []).some((c) => c.header)) {
      const join = tableJoin(elements, index);
      add({
        code: "table-no-headers",
        level: "decide",
        message:
          "No header cells. Screen reader users hear the cells without their row or column names." +
          (join.target !== null && !join.problem
            ? ` If it shares the header row of table #${join.target + 1} above, join it to that table.`
            : ""),
      });
    }
    const empty = emptyHeaderCells(e).length;
    if (empty) {
      add({
        code: "table-empty-header",
        level: "decide",
        message: `${empty === 1 ? "A header cell is" : `${empty} header cells are`} empty. A screen reader announces ${empty === 1 ? "it" : "them"} as blank with every cell ${empty === 1 ? "it heads" : "they head"}. Give each the header it stands for, or make it a data cell.`,
      });
    }
    if (e.type === "H") {
      const level = e.level ?? 1;
      if (previousLevel !== null && level - previousLevel > 1) {
        add({
          code: "heading-skip",
          level: "confirm",
          message: `Heading level skips from H${previousLevel} to H${level}. Check the outline.`,
        });
      }
      if (level === 1 && seenH1) {
        add({
          code: "heading-another-h1",
          level: "confirm",
          message: "Another H1. Check whether this is a top-level heading or a section (H2).",
        });
      }
      if (level === 1) seenH1 = true;
      previousLevel = level;
    }
    const table = overlaps.byText.get(index);
    if (table !== undefined) {
      notes.push({
        code: "overlaps-table",
        level: "decide",
        message: `Its text is also inside table #${table + 1}. Keep one reading: the table, or the text without the table.`,
      });
    }
    const texts = overlaps.byTable.get(index);
    if (texts) {
      notes.push({
        code: "overlaps-text",
        level: "decide",
        message: `${texts.length === 1 ? "Another element" : `${texts.length} other elements`} (${refs(texts)}) cover text inside this table. Keep one reading: the table, or the text without the table.`,
      });
    }
    const earlier = shared.get(index);
    if (earlier !== undefined) {
      notes.push({
        code: "overlaps-element",
        level: "decide",
        message: `Its box lies over #${earlier + 1}. Words in both boxes are tagged once, in #${earlier + 1}, which comes first. Resize one of the boxes, or remove one.`,
      });
    }
    if (e.in_item && listBefore(elements, index) === null) {
      add({
        code: "list-item-no-list",
        level: "decide",
        message:
          "Marked as part of a list item, but no list comes right before it, so it is read where it is. Move it after the list, or take it out of the item.",
      });
    }
    // Checking an element answers its "check" notes and the detector's flags; what only an edit
    // can fix stays until it is fixed.
    return e.confirmed ? notes.filter((n) => NEEDS_EDIT.has(n.code)) : notes;
  });
}

/** Headers and footers grouped by their repeated text, in page order. */
export interface FurnitureGroup {
  key: string;
  kind: string;
  text: string;
  pages: number[];
  indexes: number[]; // into reviewed.artifacts, same order as pages
  review: ReviewFlag[];
}

/** An image the reviewer marked as decorative; every other artifact is a header, footer or number. */
export const isDecorative = (a: Artifact) => a.kind === "decorative";

export function furnitureGroups(artifacts: Artifact[]): FurnitureGroup[] {
  const groups = new Map<string, FurnitureGroup>();
  artifacts.forEach((a, i) => {
    if (isDecorative(a)) return;
    const key = a.group ?? `${a.kind}:${a.text.trim()}`;
    const g = groups.get(key);
    if (g) {
      g.pages.push(a.page);
      g.indexes.push(i);
      g.review.push(...(a.review ?? []));
    } else {
      groups.set(key, {
        key,
        kind: a.kind.replace("page_", ""),
        text: a.text.trim(),
        pages: [a.page],
        indexes: [i],
        review: [...(a.review ?? [])],
      });
    }
  });
  return [...groups.values()].sort(
    (x, y) => Number(y.review.length > 0) - Number(x.review.length > 0) || x.pages[0] - y.pages[0],
  );
}

/** "1–4, 7, 9" for a sorted or unsorted list of page numbers. */
/** "page 4", "pages 1–3, 7", or for scattered pages "pages 21–93 (37 pages)". */
export function pagesText(pages: number[]): string {
  if (pages.length === 1) return `page ${pages[0]}`;
  const ranges = pageRanges(pages);
  // Running headers often sit on every other page: "pages 21–93 (37 pages)" reads better than 37 numbers.
  return ranges.split(", ").length > 4
    ? `pages ${Math.min(...pages)}–${Math.max(...pages)} (${new Set(pages).size} pages)`
    : `pages ${ranges}`;
}

export function pageRanges(pages: number[]): string {
  const sorted = [...new Set(pages)].sort((a, b) => a - b);
  const parts: string[] = [];
  for (let i = 0; i < sorted.length; i++) {
    let j = i;
    while (j + 1 < sorted.length && sorted[j + 1] === sorted[j] + 1) j++;
    parts.push(j > i ? `${sorted[i]}–${sorted[j]}` : String(sorted[i]));
    i = j;
  }
  return parts.join(", ");
}

/** The elements with a note: how many hold up the export until the reviewer decides, and how many
 * only have something to check. */
export function reviewCounts(elements: Element[]): { decide: number; check: number } {
  const noted = notesFor(elements).filter((n) => n.length);
  const decide = noted.filter((n) => n.some((x) => x.level === "decide")).length;
  return { decide, check: noted.length - decide };
}

/** What the reviewer still has to decide before export, counted for the export checklist. */
export interface OpenDecisions {
  total: number;
  first: number | null; // first element (reading order) with a decision, to jump to
  lines: string[]; // "2 figures without alt text", in a stable order
  language: boolean; // the document language is a default or a guess nobody has confirmed
  scans: number | null; // the first page with recognised text nobody compared
  fields: boolean; // form fields without a name
  tags: boolean; // the original is tagged and nobody has said what to do with its tags
}

export interface DecisionContext {
  langGuessed?: boolean;
  /** `Reviewed.tags_choice`: undefined for an untagged original, null while undecided. */
  tagsChoice?: TagsChoice | null;
  /** Text a model read on scanned pages. */
  recognised?: RecognisedLine[];
  /** Form fields without a name, and groups of buttons without a question. */
  unnamedFields?: number;
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export function openDecisions(elements: Element[], artifacts: Artifact[], context: DecisionContext = {}): OpenDecisions {
  const langGuessed = Boolean(context.langGuessed);
  const tagsOpen = context.tagsChoice === null;
  const documentLines = [
    tagsOpen && "what to do with the existing tags",
    langGuessed && "the document language: a guess to confirm",
  ].filter((l): l is string => Boolean(l));
  const keep = context.tagsChoice === "keep";
  const unread = keep ? [] : (context.recognised ?? []).filter(isOpen);
  const scans = unread.length ? Math.min(...unread.map((l) => l.page)) : null;
  if (scans !== null) {
    const n = new Set(unread.map((l) => l.page)).size;
    documentLines.push(`the text of ${plural(n, "scanned page", "scanned pages")}: read by a model, compare it with the page`);
  }
  const documentTotal = documentLines.length + (context.unnamedFields ?? 0);
  if (context.unnamedFields)
    documentLines.push(plural(context.unnamedFields, "form field without a name or question", "form fields without a name or question"));
  // Keeping the original's tags: the elements are not written, so only document-level
  // decisions (language) still count.
  if (keep)
    return { total: documentTotal, first: null, lines: documentLines, language: langGuessed, scans, tags: false, fields: Boolean(context.unnamedFields) };
  const notes = notesFor(elements);
  let figures = 0;
  let tables = 0;
  let emptyHeaders = 0;
  let flagged = 0;
  let first: number | null = null;
  let overlapping = 0;
  notes.forEach((list, index) => {
    const decide = list.filter((n) => n.level === "decide");
    if (!decide.length) return;
    first ??= index;
    // Each kind is its own decision; an overlap is counted once, on its table.
    const codes = new Set(decide.map((n) => n.code));
    if (codes.delete("figure-no-alt")) figures++;
    if (codes.delete("table-no-headers")) tables++;
    if (codes.delete("table-empty-header")) emptyHeaders++;
    if (codes.delete("overlaps-text")) overlapping++;
    codes.delete("overlaps-table");
    if (codes.size) flagged++;
  });
  const furniture = furnitureGroups(artifacts).filter((g) => g.review.some((f) => f.level === "decide")).length;
  const lines = [
    ...documentLines,
    figures && plural(figures, "figure without alt text", "figures without alt text"),
    tables && plural(tables, "table without header cells", "tables without header cells"),
    emptyHeaders && plural(emptyHeaders, "table with empty header cells", "tables with empty header cells"),
    overlapping &&
      plural(overlapping, "table whose text is also tagged as text", "tables whose text is also tagged as text"),
    flagged && plural(flagged, "element the detector asks you to decide on", "elements the detector asks you to decide on"),
    furniture &&
      plural(furniture, "header or footer that may be real content", "headers or footers that may be real content"),
  ].filter((l): l is string => Boolean(l));
  const total = figures + tables + emptyHeaders + overlapping + flagged + furniture + documentTotal;
  return { total, first, lines, language: langGuessed, scans, tags: tagsOpen, fields: Boolean(context.unnamedFields) };
}

/** Text elements that can sit between two parts of one table: they become full-width rows. */
const LABEL_TYPES = new Set(["P", "H"]);

/**
 * Whether table `index` can be joined to the table before it (one table, read with that table's
 * header row): `target` is that table, `between` the text elements between them (they become
 * full-width rows of the joined table), `problem` why it can't be joined, if it can't.
 */
export function tableJoin(
  elements: Element[],
  index: number,
): { target: number | null; between: number[]; problem: string | null } {
  const e = elements[index];
  let target: number | null = null;
  for (let k = index - 1; k >= 0; k--) {
    if (elements[k].type === "Table") {
      target = k;
      break;
    }
  }
  const between = target === null ? [] : Array.from({ length: index - target - 1 }, (_, i) => target! + 1 + i);
  if (e?.type !== "Table" || target === null) return { target: null, between: [], problem: "There is no table before it." };
  const t = elements[target];
  if ((t.cols ?? 0) !== (e.cols ?? 0))
    return { target, between, problem: `Table #${target + 1} has ${t.cols} columns, this one ${e.cols}.` };
  const other = between.find((k) => !LABEL_TYPES.has(elements[k].type) || elements[k].role);
  if (other !== undefined)
    return { target, between, problem: `#${other + 1} (${nameOf(elements[other])}) is between them: move it first.` };
  const elsewhere = between.find((k) => elements[k].page !== e.page);
  if (elsewhere !== undefined)
    return { target, between, problem: `#${elsewhere + 1} is between them on another page: move it first.` };
  return { target, between, problem: null };
}

/** Header cells with nothing in them and no header text: a screen reader reads them as blank. */
export function emptyHeaderCells(e: Element): TableCell[] {
  if (e.type !== "Table") return [];
  // Header rows repeated on a later page are left out of the export.
  const repeated = e.continues ? (e.repeat_header_rows ?? 0) : 0;
  return (e.cells ?? []).filter((c) => c.header && c.row >= repeated && !c.text.trim() && !c.header_text?.trim());
}

/** An empty cell the reviewer made a data cell: it fits a header slot of the pattern too. */
const blankData = (c: TableCell) => c.header === null && !c.text.trim();

/** Header kind a cell gets from "n header rows at the top, m header columns at the left". */
export function headerFor(row: number, col: number, rows: number, cols: number): TableCell["header"] {
  if (row < rows) return "column";
  if (col < cols) return "row";
  return null;
}

/**
 * The table's headers as "header rows at the top, header columns at the left", or null when they
 * follow no such pattern (the reviewer then sees "Custom" and can replace it with a pattern).
 */
export function headerPattern(e: Element): { rows: number; cols: number } | null {
  const cells = e.cells ?? [];
  if (!cells.length) return { rows: 0, cols: 0 };
  const maxRow = Math.max(...cells.map((c) => c.row));
  const maxCol = Math.max(...cells.map((c) => c.col));
  let rows = 0;
  const rowIsHeader = (r: number) => {
    const row = cells.filter((c) => c.row === r);
    return row.some((c) => c.header === "column") && row.every((c) => c.header === "column" || blankData(c));
  };
  while (rows <= maxRow && rowIsHeader(rows)) rows++;
  let cols = 0;
  const colIsHeader = (k: number) => {
    const col = cells.filter((c) => c.col === k && c.row >= rows);
    return col.some((c) => c.header === "row") && col.every((c) => c.header === "row" || blankData(c));
  };
  while (cols <= maxCol && colIsHeader(cols)) cols++;
  if (rows > maxRow) rows = maxRow + 1;
  const fits = cells.every((c) => {
    const expected = headerFor(c.row, c.col, rows, cols);
    return c.header === expected || (expected !== null && blankData(c));
  });
  return fits ? { rows, cols } : null;
}

/** Review flag on a formula whose LaTeX and alt text the model wrote in a bulk pass. */
export const MODEL_READ = "formula-model-read";

/** Indexes of formulas whose characters don't read as text and that nobody has resolved yet. */
export function unreadableFormulas(elements: Element[]): number[] {
  return elements.flatMap((e, i) => (e.review?.some((f) => f.code === "formula-unreadable") ? [i] : []));
}

/** Indexes of formulas whose characters do read as text, still tagged as text: a model can turn
 * them into a figure with LaTeX alt text too, if the reviewer asks. */
export function readableFormulas(elements: Element[]): number[] {
  return elements.flatMap((e, i) =>
    e.type !== "Figure" && e.review?.some((f) => f.code === "formula-as-text") ? [i] : [],
  );
}

/** The key that ties a model result back to its element: page and box, as they were sent. */
export const boxKey = (page: number, bbox: BBox) => `${page}:${bbox.join(",")}`;

/** Nested lists: an item's `level` (0 when absent) is its depth; see the contract. */
export const MAX_LIST_LEVEL = 7;

export const itemLevel = (it: ListItem): number => it.level ?? 0;

/** The items right after item `i` that are deeper than it: the lists nested in it. */
export function subtreeEnd(items: ListItem[], i: number): number {
  let end = i + 1;
  while (end < items.length && itemLevel(items[end]) > itemLevel(items[i])) end++;
  return end;
}

/** Item `i` can go one level deeper: there is an item before it at its level or deeper
 * (a continuation part's first item may, since the list goes on from the page before). */
export function canIndent(items: ListItem[], i: number, continues = false): boolean {
  const level = itemLevel(items[i]);
  const deepest = Math.max(...items.slice(i, subtreeEnd(items, i)).map(itemLevel));
  if (deepest >= MAX_LIST_LEVEL) return false;
  if (i === 0) return continues;
  return level <= itemLevel(items[i - 1]);
}

export function canOutdent(items: ListItem[], i: number): boolean {
  return itemLevel(items[i]) > 0;
}

/** Levels every list can express: the first at 0 (unless the list continues one), each at
 * most one deeper than the one before. */
export function fixLevels(items: ListItem[], continues = false): void {
  let prev = continues ? MAX_LIST_LEVEL : -1;
  for (const it of items) {
    const level = Math.max(0, Math.min(itemLevel(it), prev + 1, MAX_LIST_LEVEL));
    if (level) it.level = level;
    else delete it.level;
    prev = level;
  }
}
