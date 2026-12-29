// The text a box covers, for the reviewer to read while drawing or resizing it. pdf.js gives text
// runs with their position; a run counts when its centre is inside the box, the same rule the
// writer uses for text chunks. This is a preview: the writer decides what is tagged.

import type { PDFDocumentProxy } from "pdfjs-dist";
import { scanRuns } from "./scans";
import { useReview } from "./store";
import type { BBox } from "./types";

/** A text run, its centre in contract space (displayed page, points, origin bottom-left). */
export interface Run {
  x: number;
  y: number;
  text: string;
}

const cache = new WeakMap<PDFDocumentProxy, Map<number, Promise<Run[]>>>();

export function pageRuns(pdf: PDFDocumentProxy, page: number): Promise<Run[]> {
  // A scanned page: the text as the reviewer has corrected it, not as it was first read.
  const scanned = scanRuns(useReview.getState().reviewed?.recognised, page);
  if (scanned) return Promise.resolve(scanned);
  let byPage = cache.get(pdf);
  if (!byPage) cache.set(pdf, (byPage = new Map()));
  let runs = byPage.get(page);
  if (!runs) {
    runs = loadRuns(pdf, page);
    byPage.set(page, runs);
  }
  return runs;
}

async function loadRuns(pdf: PDFDocumentProxy, page: number): Promise<Run[]> {
  const proxy = await pdf.getPage(page);
  const viewport = proxy.getViewport({ scale: 1 });
  const content = await proxy.getTextContent();
  const runs: Run[] = [];
  for (const item of content.items) {
    if (!("str" in item) || !item.str.trim()) continue;
    // The run's centre in PDF space: half its width along the baseline, half its height up.
    const [a, b, c, d, e, f] = item.transform as number[];
    const along = Math.hypot(a, b) || 1;
    const up = Math.hypot(c, d) || 1;
    const px = e + (a / along) * (item.width / 2) + (c / up) * (item.height / 2);
    const py = f + (b / along) * (item.width / 2) + (d / up) * (item.height / 2);
    // Viewport space applies /Rotate and the CropBox offset: top-left origin, y down.
    const [vx, vy] = viewport.convertToViewportPoint(px, py) as [number, number];
    runs.push({ x: vx, y: viewport.height - vy, text: item.str });
  }
  return runs;
}

/** Text of the runs whose centre is inside the box, in content order. */
export function textIn(runs: Run[], bbox: BBox): string {
  const [x0, y0, x1, y1] = bbox;
  return runs
    .filter((r) => r.x >= x0 && r.x <= x1 && r.y >= y0 && r.y <= y1)
    .map((r) => r.text.trim())
    .join(" ")
    .replace(/\s+/g, " ")
    .trim();
}

export async function boxText(pdf: PDFDocumentProxy, page: number, bbox: BBox): Promise<string> {
  return textIn(await pageRuns(pdf, page), bbox);
}
