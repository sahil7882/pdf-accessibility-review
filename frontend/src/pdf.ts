// pdf.js setup: page bitmaps only (no text or annotation layer: the SVG overlay is the interactive
// layer), everything loaded from this origin. pdf.js 6 has no eval path at all, so the CSP needs none.

import { getDocument, GlobalWorkerOptions, type PDFDocumentProxy } from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";

GlobalWorkerOptions.workerSrc = workerUrl;

const assets = new URL("pdfjs/", document.baseURI).href;

export function openPdf(url: string): Promise<PDFDocumentProxy> {
  return getDocument({
    url,
    withCredentials: true,
    enableXfa: false,
    cMapUrl: `${assets}cmaps/`,
    cMapPacked: true,
    standardFontDataUrl: `${assets}standard_fonts/`,
    wasmUrl: `${assets}wasm/`,
  }).promise;
}
