import { defineConfig, devices } from "@playwright/test";

// The e2e tests run the production build against a mocked API (page.route), so they need neither
// the Python server nor Docling.
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  // Without motion, so that a check never sees something half-way. The motion has a test of its own.
  use: { baseURL: "http://127.0.0.1:4173", trace: "retain-on-failure", contextOptions: { reducedMotion: "reduce" } },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: "node scripts/copy-pdfjs-assets.mjs && vite build && vite preview --port 4173 --strictPort --host 127.0.0.1",
    url: "http://127.0.0.1:4173",
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
