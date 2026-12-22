/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Development: `pnpm dev` proxies /api to a running `python -m pdf_accessibility_review serve --port 8765`.
// The proxy adds the server's access token (PDF_REVIEW_TOKEN, printed by `serve`) and drops the browser's
// Origin header, which the server would otherwise refuse as cross-origin (Vite runs on its own port).
const api = process.env.PDF_REVIEW_API ?? "http://127.0.0.1:8765";
const token = process.env.PDF_REVIEW_TOKEN ?? "";

export default defineConfig({
  plugins: [react()],
  base: "./",
  // pdf.js is most of the bundle; the UI is served locally, so one chunk is fine.
  build: {
    outDir: "dist",
    sourcemap: true,
    chunkSizeWarningLimit: 1500,
    // Small fonts would be inlined as data: URIs, which the server's CSP (font-src 'self') blocks.
    assetsInlineLimit: (file: string) => (/\.woff2?$/.test(file) ? false : undefined),
  },
  server: {
    proxy: {
      "/api": {
        target: api,
        changeOrigin: true,
        configure: (proxy) => {
          proxy.on("proxyReq", (req) => {
            req.removeHeader("origin");
            if (token) req.setHeader("authorization", `Bearer ${token}`);
          });
        },
      },
    },
  },
  test: {
    include: ["src/**/*.test.{ts,tsx}", "tests/**/*.test.ts"],
    environment: "node",
  },
});
