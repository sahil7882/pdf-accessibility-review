// The one place where contract coordinates meet the screen.
//
// Contract boxes are in displayed page space: points, the page's /Rotate already applied, origin at
// the bottom-left of the visible page, y up. That is the space Docling reports and the tagging
// engine matches text in (checked on rotated and offset-MediaBox pages of the corpus). pdf.js renders
// the same displayed page, so the overlay's SVG uses a viewBox of the displayed page in points and
// only the y axis flips: no rotation or CropBox arithmetic happens here, by design.

import type { BBox } from "./types";

/** Size of the displayed page in points (pdf.js: page.getViewport({ scale: 1 })). */
export interface PageSize {
  width: number;
  height: number;
}

/** An SVG rectangle in the overlay's viewBox (points, origin top-left, y down). */
export interface SvgRect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export function toSvg(bbox: BBox, page: PageSize): SvgRect {
  const [x0, y0, x1, y1] = bbox;
  const left = Math.min(x0, x1);
  const right = Math.max(x0, x1);
  const bottom = Math.min(y0, y1);
  const top = Math.max(y0, y1);
  return { x: left, y: page.height - top, width: right - left, height: top - bottom };
}

export function toContract(rect: SvgRect, page: PageSize): BBox {
  const round = (v: number) => Math.round(v * 100) / 100;
  return [
    round(rect.x),
    round(page.height - rect.y - rect.height),
    round(rect.x + rect.width),
    round(page.height - rect.y),
  ];
}

/** The overlay's viewBox attribute for a displayed page. */
export function viewBox(page: PageSize): string {
  return `0 0 ${page.width} ${page.height}`;
}
