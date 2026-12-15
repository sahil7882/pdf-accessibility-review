// End-to-end check of the coordinate convention: the boxes the pipeline proposed (fixture made by
// make_fixtures.py with Docling) must sit on the text pdf.js draws, on an ordinary page, a
// /Rotate 90 page and an offset-MediaBox page. If this fails, the overlay is drawing boxes in the
// wrong place, whatever the unit tests of coords.ts say.

import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { getDocument } from "pdfjs-dist/legacy/build/pdf.mjs";
import { describe, expect, it } from "vitest";
import { toSvg } from "../src/coords";
import type { Reviewed } from "../src/types";

const fixture = (name: string) => fileURLToPath(new URL(`fixtures/${name}`, import.meta.url));
const reviewed = JSON.parse(readFileSync(fixture("layout.reviewed.json"), "utf-8")) as Reviewed;
const TOLERANCE = 2; // points
const pdfjsDir = dirname(createRequire(import.meta.url).resolve("pdfjs-dist/package.json"));

const words = (s: string) => s.replace(/\s+/g, " ").trim();

describe("contract boxes match what pdf.js displays", async () => {
  const data = new Uint8Array(readFileSync(fixture("layout.pdf")));
  const pdf = await getDocument({
    data,
    isOffscreenCanvasSupported: false,
    standardFontDataUrl: join(pdfjsDir, "standard_fonts") + "/",
  }).promise;

  it("has the three kinds of page", async () => {
    expect(pdf.numPages).toBe(3);
    expect((await pdf.getPage(2)).rotate).toBe(90);
    expect((await pdf.getPage(3)).view.slice(0, 2)).toEqual([100, 200]);
  });

  for (const pageNumber of [1, 2, 3]) {
    it(`page ${pageNumber}: every text run starts inside the box whose text contains it`, async () => {
      const page = await pdf.getPage(pageNumber);
      const viewport = page.getViewport({ scale: 1 }); // displayed page, origin top-left, y down
      const size = { width: viewport.width, height: viewport.height };
      const elements = reviewed.elements.filter((e) => e.page === pageNumber && e.text);
      expect(elements.length).toBeGreaterThan(0);

      const content = await page.getTextContent();
      let checked = 0;
      for (const item of content.items) {
        if (!("str" in item) || !words(item.str)) continue;
        // The run's origin (baseline start) in displayed coordinates, the same space as SvgRect.
        const [x, y] = viewport.convertToViewportPoint(item.transform[4], item.transform[5]);
        const owners = elements.filter((e) => words(e.text!).includes(words(item.str)));
        expect(owners.length, `no element contains "${item.str}"`).toBeGreaterThan(0);
        const inside = owners.some((e) => {
          const r = toSvg(e.bbox, size);
          return (
            x >= r.x - TOLERANCE &&
            x <= r.x + r.width + TOLERANCE &&
            y >= r.y - TOLERANCE &&
            y <= r.y + r.height + TOLERANCE
          );
        });
        expect(inside, `"${item.str}" at (${x.toFixed(1)}, ${y.toFixed(1)}) is outside its box`).toBe(
          true,
        );
        checked += 1;
      }
      expect(checked).toBeGreaterThan(3);
    });
  }
});
