// The document as a screen reader goes through it, worked out from the reviewed elements the way
// the export writes them: page parts joined, blocks read inside their list item, heading levels
// without gaps, and each table cell with the headers that apply to it.

import { IN_ITEM_TYPES, itemLevel } from "./review";
import { gridOf } from "./tableGrid";
import type { Element, TableCell } from "./types";

export interface ReadCell {
  text: string;
  /** The header cells announced with it, column headers first. */
  headers: string[];
  header: boolean;
}

/** One item of a list; `opens` is the number of items of the list that starts with it. */
export interface ReadItem {
  text: string;
  level: number;
  opens?: number;
  blocks: ReadBlock[];
}

interface Base {
  /** The element it starts with, and every element read as part of it. */
  index: number;
  parts: number[];
  page: number;
}
export type ReadBlock = Base &
  (
    | { kind: "heading"; text: string; level: number; set: number }
    | { kind: "text"; text: string }
    | { kind: "figure"; alt: string }
    | { kind: "list"; items: ReadItem[] }
    | { kind: "table"; rows: ReadCell[][]; cols: number; headers: boolean }
  );

/**
 * The levels the tagging engine writes. It never writes a gap: a heading deeper than the one before
 * goes one level down, whatever its own level, and one that is higher goes up by the difference.
 * So after a skipped level, headings that were right can come out higher than they were set.
 */
export function writtenLevels(levels: number[]): number[] {
  let set = 0;
  let written = 0;
  return levels.map((level) => {
    if (level > set) written += 1;
    else written = Math.max(1, written - (set - level));
    set = level;
    return written;
  });
}

const clean = (text: string | undefined) => (text ?? "").replace(/\s+/g, " ").trim();
const cellText = (c: TableCell) => clean(c.text) || clean(c.header_text);

/** Each cell with its headers: the nearest run of column headers above it in each of its columns,
 * and the nearest run of row headers to its left in each of its rows (as the export links them). */
export function readCells(cells: TableCell[]): ReadCell[][] {
  const slot = new Map<string, TableCell>();
  for (const c of cells)
    for (let r = c.row; r < c.row + c.row_span; r++)
      for (let k = c.col; k < c.col + c.col_span; k++) slot.set(`${r},${k}`, c);

  const run = (from: TableCell, steps: string[], kind: "column" | "row") => {
    const found: TableCell[] = [];
    for (const step of steps) {
      const other = slot.get(step);
      if (other && other !== from && other.header === kind) {
        if (!found.includes(other)) found.push(other);
      } else if (found.length) break;
    }
    return found.reverse();
  };
  const down = (n: number) => Array.from({ length: n }, (_, i) => n - 1 - i);
  const span = (from: number, n: number) => Array.from({ length: n }, (_, i) => from + i);
  const headersOf = (c: TableCell) => {
    const columns = span(c.col, c.col_span).flatMap((k) => run(c, down(c.row).map((r) => `${r},${k}`), "column"));
    const rows =
      c.header === "column"
        ? []
        : span(c.row, c.row_span).flatMap((r) => run(c, down(c.col).map((k) => `${r},${k}`), "row"));
    return [...new Set([...columns, ...rows])].map(cellText).filter(Boolean);
  };

  const rows = new Map<number, TableCell[]>();
  for (const c of cells) rows.set(c.row, [...(rows.get(c.row) ?? []), c]);
  return [...rows.entries()]
    .sort(([a], [b]) => a - b)
    .map(([, row]) =>
      row
        .sort((a, b) => a.col - b.col)
        .map((c) => ({ text: cellText(c), headers: headersOf(c), header: c.header !== null })),
    );
}

/** How many items the list starting at `i` has: those at its level, up to the first higher one. */
function opened(items: ReadItem[], i: number): number | undefined {
  const { level } = items[i];
  for (let k = i - 1; k >= 0 && items[k].level >= level; k--) if (items[k].level === level) return undefined;
  let n = 0;
  for (let k = i; k < items.length && items[k].level >= level; k++) n += Number(items[k].level === level);
  return n;
}

type ListBlock = Extract<ReadBlock, { kind: "list" }>;
type TableBlock = Extract<ReadBlock, { kind: "table" }>;
interface OpenTable {
  block: TableBlock;
  cells: TableCell[];
  rows: number;
}

export function readingOf(elements: Element[]): ReadBlock[] {
  const headings = elements.flatMap((e, i) => (e.type === "H" ? [i] : []));
  const written = new Map(
    writtenLevels(headings.map((i) => elements[i].level ?? 1)).map((level, k) => [headings[k], level]),
  );
  const blocks: ReadBlock[] = [];
  let list: ListBlock | undefined;
  const tables: OpenTable[] = [];
  let inItem = false; // nothing but blocks of the item since the list

  for (const [index, e] of elements.entries()) {
    const base: Base = { index, parts: [index], page: e.page };
    let block: ReadBlock | null = null;
    if (e.type === "H") {
      block = { ...base, kind: "heading", text: clean(e.text), level: written.get(index)!, set: e.level ?? 1 };
    } else if (e.type === "Figure") {
      block = { ...base, kind: "figure", alt: clean(e.alt) };
    } else if (e.type === "L") {
      const items = (e.items ?? []).map((it) => ({ text: clean(it.text), level: itemLevel(it), blocks: [] }));
      if (e.continues && list) {
        list.items.push(...items);
        list.parts.push(index);
      } else {
        block = list = { ...base, kind: "list", items };
      }
    } else if (e.type === "Table") {
      const grid = gridOf(e);
      const table = tables.at(-1);
      if (e.continues && table) {
        // Header rows repeated on the next page are read once.
        const again = Math.min(e.repeat_header_rows ?? 0, grid.rows - 1);
        const at = table.rows - again;
        table.cells.push(...grid.cells.filter((c) => c.row >= again).map((c) => ({ ...c, row: c.row + at })));
        table.rows += grid.rows - again;
        table.block.cols = Math.max(table.block.cols, grid.cols);
        table.block.parts.push(index);
      } else {
        const made: TableBlock = { ...base, kind: "table", rows: [], cols: grid.cols, headers: false };
        tables.push({ block: made, cells: [...grid.cells], rows: grid.rows });
        block = made;
      }
    } else {
      block = { ...base, kind: "text", text: clean(e.text) };
    }

    const last: ReadItem | undefined = list?.items.at(-1);
    if (block && last && inItem && e.in_item && IN_ITEM_TYPES.has(e.type)) last.blocks.push(block);
    else if (block) blocks.push(block);
    inItem = e.type === "L" || (inItem && Boolean(e.in_item) && IN_ITEM_TYPES.has(e.type));
  }

  for (const t of tables) {
    t.block.rows = readCells(t.cells);
    t.block.headers = t.cells.some((c) => c.header !== null);
  }
  for (const b of blocks)
    if (b.kind === "list") b.items.forEach((it, i) => (it.opens = opened(b.items, i)));
  return blocks;
}

/** Every element read in a block, those inside list items too. */
export function elementsIn(block: ReadBlock): number[] {
  return block.kind === "list"
    ? [...block.parts, ...block.items.flatMap((it) => it.blocks.flatMap(elementsIn))]
    : block.parts;
}
