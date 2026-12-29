// Text a model read on scanned pages: which lines still need a person, where their words are, and
// the elements' texts after a correction.

import type { Run } from "./pageText";
import type { BBox, Element, RecognisedLine } from "./types";

export type Line = RecognisedLine;

/** It goes into the export. */
export const isUsed = (l: Line) => !l.left_out && l.text.trim() !== "";

/** Read differently the second time, and nobody has looked yet. */
export const isDoubtful = (l: Line) => Boolean(l.other) && !l.checked;

/** Lines nobody compared, an emptied one included until it is marked. */
export const isOpen = (l: Line) => !l.left_out && !l.checked;

/** Positions in `lines` of what was read on a page, from top to bottom as the model gave it. */
export function linesOn(lines: Line[] | undefined, page: number): number[] {
  return (lines ?? []).flatMap((l, i) => (l.page === page && !l.left_out ? [i] : []));
}

/** The next page after `page` (then from the start) with lines nobody compared. */
export function nextOpenPage(lines: Line[] | undefined, page: number): number | null {
  const pages = [...new Set((lines ?? []).filter(isOpen).map((l) => l.page))].filter((p) => p !== page).sort((a, b) => a - b);
  return pages.find((p) => p > page) ?? pages[0] ?? null;
}

const centreIn = ([x0, y0, x1, y1]: BBox, box: BBox | null | undefined) => {
  const [x, y] = [(x0 + x1) / 2, (y0 + y1) / 2];
  return Boolean(box) && x >= box![0] && x <= box![2] && y >= box![1] && y <= box![3];
};

/** Most of the line's length is in the box: one that runs over several cells is not the text of one. */
const within = (l: BBox, box: BBox) => Math.min(l[2], box[2]) - Math.max(l[0], box[0]) >= 0.8 * (l[2] - l[0]);

const clean = (text: string) => text.replace(/\s+/g, " ").trim();

function textIn(lines: Line[], page: number, box: BBox): string {
  return lines
    .filter((l) => l.page === page && isUsed(l) && centreIn(l.bbox, box))
    .sort((a, b) => b.bbox[3] - a.bbox[3] || a.bbox[0] - b.bbox[0])
    .map((l) => l.text)
    .join(" ");
}

/** After line `l` changed from `old`, put its text into the elements it is part of. Mutates
 * elements. (Proposals follow the same rule: `retext` in recognise.py.) */
export function retext(elements: Element[], lines: Line[], l: Line, old: string) {
  for (const e of elements) {
    if (e.page !== l.page) continue;
    const parts: { text?: string; bbox: BBox | null }[] = e.type === "L" ? (e.items ?? []) : e.type === "Table" ? (e.cells ?? []) : [e];
    for (const part of parts) {
      if (part.text === undefined || !centreIn(l.bbox, part.bbox)) continue;
      const at = old ? part.text.indexOf(old) : -1;
      if (at >= 0 && part.text.indexOf(old, at + 1) < 0)
        part.text = clean(part.text.slice(0, at) + l.text + part.text.slice(at + old.length));
      else if (within(l.bbox, part.bbox!)) part.text = textIn(lines, e.page, part.bbox!);
    }
  }
}

/** The words of a scanned page with about where each one is, or null for a page with its own text. */
export function scanRuns(lines: Line[] | undefined, page: number): Run[] | null {
  const here = linesOn(lines, page).map((i) => lines![i]);
  if (!here.length) return null;
  return here.flatMap((l) => {
    const [x0, y0, x1, y1] = l.bbox;
    return [...l.text.matchAll(/\S+/g)].map((m) => ({
      x: x0 + ((m.index + m[0].length / 2) / l.text.length) * (x1 - x0),
      y: (y0 + y1) / 2,
      text: m[0],
    }));
  });
}

/** The words of `text` that `other` doesn't have, to show where two readings differ. */
export function differing(text: string, other: string): { word: string; differs: boolean }[] {
  const known = new Map<string, number>();
  for (const w of other.split(/\s+/)) known.set(w, (known.get(w) ?? 0) + 1);
  return text
    .split(/\s+/)
    .filter(Boolean)
    .map((word) => {
      const left = known.get(word) ?? 0;
      if (left) known.set(word, left - 1);
      return { word, differs: !left };
    });
}
