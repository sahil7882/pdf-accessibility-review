import { defineConfig, devices } from "@playwright/test";

// `pnpm screens`: a screenshot of every UI state into screenshots/ (gitignored), for design review.
// Same production build and mocked API as the e2e tests; not part of the test run.
export default defineConfig({
  testDir: "screens",
  fullyParallel: true,
  reporter: "list",
  use: {
    baseURL: "http://127.0.0.1:4174",
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
    contextOptions: { reducedMotion: "reduce" },
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
  webServer: {
    command: "node scripts/copy-pdfjs-assets.mjs && vite build && vite preview --port 4174 --strictPort --host 127.0.0.1",
    url: "http://127.0.0.1:4174",
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
