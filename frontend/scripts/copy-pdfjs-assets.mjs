// Copies the pdf.js data files the viewer loads at run time (character maps, the standard 14 fonts,
// and the WebAssembly image decoders) into public/pdfjs/, so the app serves them from its own origin
// (the server's Content-Security-Policy allows nothing else).
import { cpSync, mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";

const require = createRequire(import.meta.url);
const root = dirname(require.resolve("pdfjs-dist/package.json"));
const out = join(import.meta.dirname, "..", "public", "pdfjs");
mkdirSync(out, { recursive: true });
for (const dir of ["cmaps", "standard_fonts", "wasm"]) {
  cpSync(join(root, dir), join(out, dir), { recursive: true });
}
console.log(`pdf.js assets -> ${out}`);
