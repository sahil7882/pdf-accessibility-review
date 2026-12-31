// Table grid edits, as pure functions on the contract's cells: row, col, row_span, col_span,
// bbox, header, text. The writer places cells by (row, col) and spans and tags the text inside each
// cell's bbox, so every edit keeps the grid consistent: no two cells on one slot, spans inside the
// grid, `rows`/`cols` matching the cells. Detectors mostly get rows wrong (a wrapped cell becomes
// a second row, or two rows become one), so the edits work on whole rows and columns, plus
// splitting a merged cell back into its slots.

import type { BBox, Element, TableCell } from "./types";

export type Axis = "row" | "col";

/** Text under a box, when the caller can read the page (see pageText.ts). */
export type TextFor = (bbox: BBox) => string;

export interface Grid {
  cells: TableCell[];
  rows: number;
  cols: number;
}

interface Rect {
  r0: number;
  r1: number; // inclusive
  c0: number;
  c1: number; // inclusive
}

const pos = (c: TableCell, a: Axis) => (a === "row" ? c.row : c.col);
const span = (c: TableCell, a: Axis) => (a === "row" ? c.row_span : c.col_span);

export function gridOf(e: Element): Grid {
  const cells = e.cells ?? [];
  return {
    cells,
    rows: e.rows ?? Math.max(0, ...cells.map((c) => c.row + c.row_span)),
    cols: e.cols ?? Math.max(0, ...cells.map((c) => c.col + c.col_span)),
  };
}

function inOrder(cells: TableCell[]): TableCell[] {
  return [...cells].sort((a, b) => a.row - b.row || a.col - b.col);
}

export function boxAround(boxes: (BBox | null)[]): BBox | null {
  const real = boxes.filter((b): b is BBox => b !== null);
  if (!real.length) return null;
  return [
    Math.min(...real.map((b) => b[0])),
    Math.min(...real.map((b) => b[1])),
    Math.max(...real.map((b) => b[2])),
    Math.max(...real.map((b) => b[3])),
  ];
}

const overlaps = (c: TableCell, r: Rect) =>
  c.row <= r.r1 && c.row + c.row_span - 1 >= r.r0 && c.col <= r.c1 && c.col + c.col_span - 1 >= r.c0;

/** Grow a rectangle of slots until every cell it touches lies wholly inside it. */
function closure(cells: TableCell[], rect: Rect): Rect {
  const r = { ...rect };
  for (let changed = true; changed; ) {
    changed = false;
    for (const c of cells) {
      if (!overlaps(c, r)) continue;
      const next = {
        r0: Math.min(r.r0, c.row),
        r1: Math.max(r.r1, c.row + c.row_span - 1),
        c0: Math.min(r.c0, c.col),
        c1: Math.max(r.c1, c.col + c.col_span - 1),
      };
      if (next.r0 !== r.r0 || next.r1 !== r.r1 || next.c0 !== r.c0 || next.c1 !== r.c1) {
        Object.assign(r, next);
        changed = true;
      }
    }
  }
  return r;
}

function joinText(cells: TableCell[], bbox: BBox | null, textFor?: TextFor): string {
  if (bbox && textFor) return textFor(bbox);
  return inOrder(cells)
    .map((c) => c.text.trim())
    .filter(Boolean)
    .join(" ");
}

/** Merge every cell inside the rectangle (already closed) into one cell anchored at its top-left. */
function mergeRect(cells: TableCell[], rect: Rect, textFor?: TextFor): TableCell[] {
  const inside = inOrder(cells.filter((c) => overlaps(c, rect)));
  const rest = cells.filter((c) => !overlaps(c, rect));
  const bbox = boxAround(inside.map((c) => c.bbox));
  const merged: TableCell = {
    row: rect.r0,
    col: rect.c0,
    row_span: rect.r1 - rect.r0 + 1,
    col_span: rect.c1 - rect.c0 + 1,
    bbox,
    header: inside[0]?.header ?? null,
    text: joinText(inside, bbox, textFor),
  };
  return [...rest, merged];
}

/** Remove line `k` (a row or a column) after merging it into the one before: spans across it shrink,
 * and what starts on it or further on moves back (a cell still on it had nothing to merge with). */
function collapse(cells: TableCell[], axis: Axis, k: number): TableCell[] {
  return cells.map((c) => {
    const p = pos(c, axis);
    const s = span(c, axis);
    if (p >= k) return axis === "row" ? { ...c, row: c.row - 1 } : { ...c, col: c.col - 1 };
    if (p < k && p + s > k) return axis === "row" ? { ...c, row_span: s - 1 } : { ...c, col_span: s - 1 };
    return c;
  });
}

/**
 * Merge row (or column) `k` with the next one: what the detector split in two, like a cell that
 * wraps onto a second line. Cells that meet across the two lines become one; a cell spanning
 * further pulls its neighbours along (the grid stays rectangular). Null when there is no next.
 */
export function mergeWithNext(grid: Grid, axis: Axis, k: number, textFor?: TextFor): Grid | null {
  const count = axis === "row" ? grid.rows : grid.cols;
  const across = axis === "row" ? grid.cols : grid.rows;
  if (k < 0 || k + 1 >= count) return null;
  if (count === 2 && across === 1) return null; // would leave a 1×1 table, which the writer avoids
  let cells = grid.cells;
  for (let j = 0; j < across; j++) {
    const start: Rect = axis === "row" ? { r0: k, r1: k + 1, c0: j, c1: j } : { r0: j, r1: j, c0: k, c1: k + 1 };
    const rect = closure(cells, start);
    // Already one cell over both lines (a span): nothing to merge in this stripe.
    const inside = cells.filter((c) => overlaps(c, rect));
    if (inside.length > 1) cells = mergeRect(cells, rect, textFor);
    j = axis === "row" ? rect.c1 : rect.r1;
  }
  cells = collapse(cells, axis, k + 1);
  return axis === "row"
    ? { cells: inOrder(cells), rows: grid.rows - 1, cols: grid.cols }
    : { cells: inOrder(cells), rows: grid.rows, cols: grid.cols - 1 };
}

/** Where row or column `k` splits in half: the middle of its single-line cells' boxes. */
export function middleOf(grid: Grid, axis: Axis, k: number): number | null {
  const boxes = grid.cells
    .filter((c) => pos(c, axis) === k && span(c, axis) === 1 && c.bbox)
    .map((c) => c.bbox as BBox);
  const band = boxAround(boxes);
  if (!band) return null;
  return axis === "row" ? (band[1] + band[3]) / 2 : (band[0] + band[2]) / 2;
}

/**
 * Split row (or column) `k` in two at `at` (points: a y for a row, an x for a column; by default
 * the middle): what the detector read as one line but is two. Cells on the line are cut at `at`
 * and take the text under each part; cells spanning across the line grow by one. Rows run top
 * to bottom, so a row's upper part stays row k; a column's left part stays column k.
 */
export function splitInTwo(grid: Grid, axis: Axis, k: number, at?: number, textFor?: TextFor): Grid | null {
  const count = axis === "row" ? grid.rows : grid.cols;
  if (k < 0 || k >= count) return null;
  const cut = at ?? middleOf(grid, axis, k);
  if (cut === null) return null;
  const out: TableCell[] = [];
  const shift = (c: TableCell, by: number): TableCell =>
    axis === "row" ? { ...c, row: c.row + by } : { ...c, col: c.col + by };
  for (const c of grid.cells) {
    const p = pos(c, axis);
    const s = span(c, axis);
    if (p > k) {
      out.push(shift(c, 1));
    } else if (p + s - 1 < k) {
      out.push(c);
    } else if (s > 1) {
      out.push(axis === "row" ? { ...c, row_span: s + 1 } : { ...c, col_span: s + 1 });
    } else {
      // On the line: cut its box. First part keeps the cell's place, second goes to k + 1.
      const b = c.bbox;
      let first: BBox | null = null;
      let second: BBox | null = null;
      if (b) {
        if (axis === "row") {
          first = cut < b[3] ? [b[0], Math.max(b[1], cut), b[2], b[3]] : null; // upper part
          second = cut > b[1] ? [b[0], b[1], b[2], Math.min(b[3], cut)] : null; // lower part
          if (first && first[3] - first[1] <= 0) first = null;
          if (second && second[3] - second[1] <= 0) second = null;
        } else {
          first = cut > b[0] ? [b[0], b[1], Math.min(b[2], cut), b[3]] : null; // left part
          second = cut < b[2] ? [Math.max(b[0], cut), b[1], b[2], b[3]] : null; // right part
          if (first && first[2] - first[0] <= 0) first = null;
          if (second && second[2] - second[0] <= 0) second = null;
        }
      }
      const text = (box: BBox | null, fallback: string) => (box && textFor ? textFor(box) : fallback);
      out.push({ ...c, bbox: first, text: text(first, first || !b ? c.text : "") });
      out.push(shift({ ...c, bbox: second, text: text(second, !first && second ? c.text : "") }, 1));
    }
  }
  return axis === "row"
    ? { cells: inOrder(out), rows: grid.rows + 1, cols: grid.cols }
    : { cells: inOrder(out), rows: grid.rows, cols: grid.cols + 1 };
}

/** Split a merged (spanning) cell back into one cell per slot; its box is shared out evenly. */
export function splitCell(grid: Grid, index: number, textFor?: TextFor): Grid | null {
  const c = grid.cells[index];
  if (!c || (c.row_span === 1 && c.col_span === 1)) return null;
  const parts: TableCell[] = [];
  const b = c.bbox;
  for (let r = 0; r < c.row_span; r++) {
    for (let k = 0; k < c.col_span; k++) {
      const bbox: BBox | null = b
        ? [
            b[0] + ((b[2] - b[0]) * k) / c.col_span,
            b[3] - ((b[3] - b[1]) * (r + 1)) / c.row_span,
            b[0] + ((b[2] - b[0]) * (k + 1)) / c.col_span,
            b[3] - ((b[3] - b[1]) * r) / c.row_span,
          ].map((v) => Math.round(v * 100) / 100) as BBox
        : null;
      const first = r === 0 && k === 0;
      parts.push({
        row: c.row + r,
        col: c.col + k,
        row_span: 1,
        col_span: 1,
        bbox,
        header: c.header,
        text: bbox && textFor ? textFor(bbox) : first ? c.text : "",
      });
    }
  }
  return { ...grid, cells: inOrder([...grid.cells.filter((_, i) => i !== index), ...parts]) };
}

/** Every slot covered exactly once, spans inside the grid: what the writer needs. */
export function gridProblems(grid: Grid): string[] {
  const problems: string[] = [];
  const owner = Array.from({ length: grid.rows }, () => Array<number>(grid.cols).fill(-1));
  grid.cells.forEach((c, i) => {
    for (let r = c.row; r < c.row + c.row_span; r++) {
      for (let k = c.col; k < c.col + c.col_span; k++) {
        if (r >= grid.rows || k >= grid.cols || r < 0 || k < 0) {
          problems.push(`cell ${i} reaches outside the grid at (${r}, ${k})`);
        } else if (owner[r][k] !== -1) {
          problems.push(`slot (${r}, ${k}) has two cells`);
        } else owner[r][k] = i;
      }
    }
  });
  return problems;
}

