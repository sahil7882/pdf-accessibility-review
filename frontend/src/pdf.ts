// pdf.js setup: page bitmaps only (no text or annotation layer: the SVG overlay is the interactive
// layer), everything loaded from this origin. pdf.js 6 has no eval path at all, so the CSP needs none.

import { getDocument, GlobalWorkerOptions, type PDFDocumentLoadingTask, type PDFDocumentProxy } from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";

GlobalWorkerOptions.workerSrc = workerUrl;

const assets = new URL("pdfjs/", document.baseURI).href;

function load(url: string, onePage = false): PDFDocumentLoadingTask {
  return getDocument({
    url,
    withCredentials: true,
    enableXfa: false,
    cMapUrl: `${assets}cmaps/`,
    cMapPacked: true,
    standardFontDataUrl: `${assets}standard_fonts/`,
    wasmUrl: `${assets}wasm/`,
    // For one page, ask the server only for the parts of the file that page needs.
    disableAutoFetch: onePage,
    disableStream: onePage,
  });
}

export function openPdf(url: string): Promise<PDFDocumentProxy> {
  return load(url).promise;
}

/** The top of page 1, `width` x `height` CSS pixels, for a document card. Frees the document again. */
export async function drawFirstPage(url: string, width: number, height: number): Promise<HTMLCanvasElement> {
  const task = load(url, true);
  try {
    const page = await (await task.promise).getPage(1);
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    const viewport = page.getViewport({ scale: (width * ratio) / page.getViewport({ scale: 1 }).width });
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(viewport.width);
    canvas.height = Math.round(Math.min(viewport.height, height * ratio));
    await page.render({ canvas, viewport }).promise;
    return canvas;
  } finally {
    void task.destroy();
  }
}
