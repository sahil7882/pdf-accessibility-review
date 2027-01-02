import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import type { AiProvider, AiSettings, Artifact, DocumentChecks, DocumentFields, DocumentInfo, DocumentLink, DocumentLinks, Element, ExistingTags, FontReport, FormField, Proposal, Reviewed, TableCell } from "../src/types";

const fixture = (name: string) =>
  fileURLToPath(new URL(`../tests/fixtures/${name}`, import.meta.url));
const PDF = readFileSync(fixture("layout.pdf"));
const REVIEWED = JSON.parse(readFileSync(fixture("layout.reviewed.json"), "utf-8")) as Reviewed;
const ID = "0123456789abcdef0123456789abcdef";

/** The server's Content-Security-Policy, read from app.py so the UI is tested under the real one. */
const CSP = (() => {
  const source = readFileSync(
    fileURLToPath(new URL("../../backend/src/pdf_accessibility_review/server/app.py", import.meta.url)),
    "utf-8",
  );
  const block = /^CSP = \(\r?\n([\s\S]*?)\r?\n\)/m.exec(source)?.[1];
  if (!block) throw new Error("CSP not found in app.py");
  return [...block.matchAll(/"([^"]*)"/g)].map((m) => m[1]).join("");
})();

function info(overrides: Partial<DocumentInfo> = {}): DocumentInfo {
  return {
    id: ID,
    name: "layout.pdf",
    pages: 3,
    status: "ready",
    error: null,
    export_status: "none",
    export_result: null,
    created: 0,
    updated: 0,
    ...overrides,
  };
}

/** A fake of the local API. Returns the bodies of saved reviews, newest last. */
const NO_FONT_PROBLEMS: FontReport = { available: true, problems: [], expected_rules: [], truncated: false };

async function mockApi(page: Page, reviewed: Reviewed = REVIEWED, fonts: FontReport = NO_FONT_PROBLEMS): Promise<Reviewed[]> {
  const saved: Reviewed[] = [];
  const detected = reviewed; // saves replace `reviewed`, not the proposal
  await page.route(
    (url) => url.pathname === "/" || url.pathname === "/index.html",
    async (route) => {
      const response = await route.fetch();
      await route.fulfill({
        response,
        headers: { ...response.headers(), "content-security-policy": CSP },
      });
    },
  );
  page.on("console", (m) => {
    if (/Content.Security.Policy|Refused to/i.test(m.text())) cspErrors.push(m.text());
  });
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^.*\/api\//, "");
    const method = route.request().method();
    if (path === "documents") return route.fulfill({ json: [info()] });
    if (path === `documents/${ID}`) return route.fulfill({ json: info() });
    if (path === `documents/${ID}/original.pdf` || path === `documents/${ID}/pages.pdf`)
      return route.fulfill({ body: PDF, contentType: "application/pdf" });
    if (path === `documents/${ID}/reviewed` && method === "GET")
      return route.fulfill({ json: reviewed, headers: { etag: `"v${version}"` } });
    if (path === `documents/${ID}/reviewed` && method === "PUT") {
      if (saveFails) return route.fulfill({ status: 500, json: { detail: "disk full" } });
      const expected = route.request().headers()["if-match"];
      if (expected && expected !== `"v${version}"`)
        return route.fulfill({ status: 412, json: { detail: "the review was changed" } });
      reviewed = route.request().postDataJSON() as Reviewed;
      saved.push(reviewed);
      return route.fulfill({ json: { saved: true }, headers: { etag: `"v${++version}"` } });
    }
    if (path === `documents/${ID}/fonts`) return route.fulfill({ json: fonts });
    if (path === `documents/${ID}/checks` && method === "PUT")
      personChecks = { ...personChecks, reviewer: route.request().postDataJSON().reviewer };
    if (path.startsWith(`documents/${ID}/checks/`)) {
      const key = path.split("/").at(-1);
      const given = route.request().postDataJSON();
      personChecks = {
        ...personChecks,
        checks: personChecks.checks.map((c) => (c.key === key ? { ...c, ...given, at: 1766470000, outdated: false } : c)),
      };
    }
    if (path.startsWith(`documents/${ID}/checks`)) return route.fulfill({ json: personChecks });
    if (path === `documents/${ID}/fields`) return route.fulfill({ json: documentFields });
    if (path === `documents/${ID}/links`) return route.fulfill({ json: documentLinks });
    if (path === `documents/${ID}/bookmarks`) return route.fulfill({ json: { original: originalBookmarks, pages: 3 } });
    if (path === `documents/${ID}/existing-tags` && existingTags) return route.fulfill({ json: existingTags });
    if (path === `documents/${ID}/formulas` && method === "POST") {
      const body = route.request().postDataJSON() as { boxes: { page: number; bbox: number[] }[]; reader?: string };
      const boxes = body.boxes;
      formulaBoxes.push(...boxes);
      formulaReaders.push(body.reader ?? "local");
      return route.fulfill({
        status: 202,
        json: { state: "running", total: boxes.length, done: 0, failed: 0, model: "TexTeller", error: null, seconds_per_formula: null, since: 0, results: [] },
      });
    }
    if (path === `documents/${ID}/formulas` && method === "GET") {
      if (!formulaBoxes.length) return route.fulfill({ status: 404, json: { detail: "none" } });
      const since = Number(url.searchParams.get("since") ?? 0);
      const results = formulaBoxes.map((b, i) => ({ ...b, latex: `x_{${i + 1}}^{2}` }));
      return route.fulfill({
        json: { state: "done", total: results.length, done: results.length, failed: 0, model: "TexTeller", error: null, seconds_per_formula: 3.5, since, results: results.slice(since) },
      });
    }
    if (path === `documents/${ID}/proposal/tags` && tagsProposal) return route.fulfill({ json: tagsProposal });
    if (path === `documents/${ID}/proposal/detected`)
      return route.fulfill({ json: { elements: detected.elements, artifacts: detected.artifacts, notes: [] } });
    if (path === `documents/${ID}/alt-text` && method === "POST") {
      altRequests.push(route.request().postDataJSON());
      return route.fulfill({ json: { ...altAnswer, image: PIXEL } });
    }
    if (path === `documents/${ID}/formula` && method === "POST") {
      formulaRequests.push(route.request().postDataJSON());
      return route.fulfill({ json: { latex: "E = m c^{3}", model: "TexTeller", image: PIXEL } });
    }
    if (path === `documents/${ID}/export` && method === "POST")
      return route.fulfill({
        status: 202,
        json: info({
          export_status: "exported",
          export_result: {
            machine_checks_passed: true,
            ua1_failed: {},
            writer_warnings: [],
            merged: [],
            lists_nested: ["#2 L: 2 of 5 items in a nested list"],
            headers_linked: ["table 1 (page 1): 11 cells linked to their 7 header cells"],
            blocks_in_items: ["#2 P (page 1): put into item 1 of the list before it (#1)"],
            bookmarks: ["3 bookmarks built from the headings (1 level)"],
            review: { elements: 3, checked: 1, figures_without_alt: 1, tables_without_headers: 0 },
            attestation_embedded: true,
            xmp_schemas_described: ["pdfuaid", "pdfreview"],
          },
        }),
      });
    if (path === `documents/${ID}/refresh` && method === "GET")
      return route.fulfill(refreshState ? { json: refreshState } : { status: 404, json: { detail: "none" } });
    if (path === `documents/${ID}/refresh` && method === "POST") {
      reviewed = refreshedReview!;
      refreshState = { outdated: false, reasons: [], edits: 0 };
      return route.fulfill({ json: { ...refreshState, filled: 2 } });
    }
    if (path.startsWith("settings/ai")) return aiRoute(path, method, route.request().postDataJSON(), (r) => route.fulfill(r));
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
  return saved;
}

/** A fake of the AI settings endpoints: keys are remembered only as "stored", like the server. */
const KEY = "sk-e2e-not-a-real-key";
let ai: AiSettings;
const aiRequests: { path: string; body: unknown }[] = [];
/** What a local Ollama would list, with the tool's presets. */
const ENDPOINT_MODELS = [
  { id: "qwen3.5:9b", label: "qwen3.5:9b", images: true, preset: { family: "Qwen3.5", licence: "Apache-2.0", warning: null, figures: true } },
  {
    id: "qwen2.5vl:3b", label: "qwen2.5vl:3b", images: true,
    preset: { family: "Qwen2.5-VL 3B", licence: "Qwen Research License", warning: "Non-commercial use only.", figures: true },
  },
  { id: "paddleocr-vl", label: "paddleocr-vl", images: true, preset: { family: "PaddleOCR-VL", licence: "Apache-2.0", warning: null, figures: false } },
];
function freshAi(): AiSettings {
  const p = (id: AiProvider["id"], name: string, destination: string, over: Partial<AiProvider> = {}): AiProvider => ({
    id, name, model: "", default_model: "", base_url: "", parallel: 4, needs_base_url: false, key_optional: false,
    has_key: false, destination, leaves_machine: true, unencrypted: false, ...over,
  });
  return {
    enabled: false, enabled_at: null, provider: null, leaves_machine: false,
    keychain: { available: true, name: "Windows Credential Manager" },
    providers: [
      p("anthropic", "Claude (Anthropic)", "Anthropic", { model: "claude-opus-5-5", default_model: "claude-opus-5-5" }),
      p("openai", "OpenAI", "OpenAI"),
      p("gemini", "Google Gemini", "Google"),
      p("openai_compatible", "OpenAI-compatible endpoint", "the endpoint you enter", { needs_base_url: true, key_optional: true, parallel: 1 }),
    ],
  };
}
async function aiRoute(
  path: string,
  method: string,
  body: unknown,
  fulfill: (r: { status?: number; json: unknown }) => Promise<void>,
) {
  aiRequests.push({ path: `${method} ${path}`, body });
  const m = /^settings\/ai\/(\w+)\/(key|models)$/.exec(path);
  const prov = m ? ai.providers.find((p) => p.id === m[1]) : undefined;
  if (path === "settings/ai" && method === "GET") return fulfill({ json: ai });
  if (path === "settings/ai" && method === "PUT") {
    const b = body as { enabled?: boolean; provider?: AiProvider["id"]; providers?: Record<string, { model?: string; base_url?: string; parallel?: number }> };
    for (const [id, conf] of Object.entries(b.providers ?? {})) {
      const p = ai.providers.find((x) => x.id === id)!;
      if (conf.model !== undefined) p.model = conf.model;
      if (conf.parallel !== undefined) p.parallel = conf.parallel;
      if (conf.base_url !== undefined) {
        p.base_url = conf.base_url.replace(/\/+$/, "");
        p.leaves_machine = !/^https?:\/\/(localhost|127\.)/.test(p.base_url);
      }
    }
    if (b.provider !== undefined) ai.provider = b.provider;
    if (b.enabled !== undefined) {
      const p = ai.providers.find((x) => x.id === ai.provider);
      if (b.enabled && p && !p.has_key && !p.key_optional)
        return fulfill({ status: 422, json: { detail: { problems: [`save a ${p.name} key before turning AI on`] } } });
      ai.enabled = b.enabled;
    }
    const active = ai.providers.find((x) => x.id === ai.provider);
    ai.leaves_machine = ai.enabled && !!active?.leaves_machine;
    ai.enabled_at = ai.enabled ? 1 : null;
    return fulfill({ json: ai });
  }
  if (prov && m![2] === "key" && method === "PUT") {
    prov.has_key = true;
    return fulfill({ json: ai });
  }
  if (prov && m![2] === "key" && method === "DELETE") {
    prov.has_key = false;
    if (ai.provider === prov.id) ai.enabled = ai.leaves_machine = false;
    return fulfill({ json: ai });
  }
  if (prov && m![2] === "models")
    return fulfill({
      json: prov.has_key
        ? { ok: true, models: prov.id === "openai_compatible" ? ENDPOINT_MODELS : [{ id: "gpt-vision", label: "gpt-vision", images: true, preset: null }, { id: "gpt-text", label: "gpt-text", images: false, preset: null }] }
        : prov.id === "openai_compatible"
          ? { ok: true, models: ENDPOINT_MODELS }
          : { ok: false, message: "the key was refused by OpenAI" },
    });
  return fulfill({ status: 404, json: { detail: "not mocked" } });
}

const cspErrors: string[] = [];
const formulaRequests: unknown[] = [];
const altRequests: { page: number; bbox: number[]; context: string }[] = [];
const CHART_ANSWER = {
  alt: "Bar chart of enrolment by year, rising from 2019 to 2023.",
  details: "Five bars, one a year, from about 1,200 in 2019 to about 2,000 in 2023.",
  decorative: false,
  model: "claude-opus-5-5 (Anthropic)",
  image: "",
};
let altAnswer = CHART_ANSWER;
let existingTags: ExistingTags | null = null; // the report for an already-tagged original
let version = 1; // of the stored review: raise it to act as another tab
let saveFails = false;
const freshChecks = (): DocumentChecks => ({
  reviewer: "",
  checks: [
    { key: "contrast", title: "Contrast", about: "Text stands out from its background.", result: null, note: "", at: null, outdated: false },
    { key: "color", title: "Use of color", about: "Nothing is told by color alone.", result: "ok", note: "", at: 1766470000, outdated: true },
  ],
});
let personChecks = freshChecks();
let documentLinks: DocumentLinks = { links: [], plain: [] };
let documentFields: DocumentFields = { fields: [], signed: 0, xfa: null };
let originalBookmarks = 0; // how many bookmarks the original has
let tagsProposal: Proposal | null = null;
let refreshState: { outdated: boolean; reasons: string[]; edits: number } | null = null;
let refreshedReview: Reviewed | null = null; // what the review becomes after a refresh
const formulaReaders: string[] = []; // the reader each formula pass was started with
const formulaBoxes: { page: number; bbox: number[] }[] = []; // sent to the mocked formula pass // elements from an already-tagged original's own tags
/** A 1x1 white PNG: the crop the fake model "read". */
const PIXEL =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/5+hHgAHggJ/PchI7wAAAABJRU5ErkJggg==";
test.beforeEach(() => {
  ai = freshAi();
  aiRequests.length = 0;
  cspErrors.length = 0;
  formulaRequests.length = 0;
  altRequests.length = 0;
  altAnswer = CHART_ANSWER;
  existingTags = null;
  version = 1;
  saveFails = false;
  originalBookmarks = 0;
  documentLinks = { links: [], plain: [] };
  documentFields = { fields: [], signed: 0, xfa: null };
  personChecks = freshChecks();
  tagsProposal = null;
  refreshState = null;
  refreshedReview = null;
  formulaBoxes.length = 0;
  formulaReaders.length = 0;
});
test.afterEach(() => {
  expect(cspErrors, "the page broke the server's CSP").toEqual([]);
});

test("the CSP under test is the server's", () => {
  expect(CSP).toContain("script-src 'self' 'wasm-unsafe-eval'");
  expect(CSP).toContain("frame-ancestors 'none'");
});

async function expectNoAxeViolations(page: Page) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  const summary = results.violations.map(
    (v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(", ")})`,
  );
  expect(summary).toEqual([]);
}

async function openReview(page: Page) {
  await page.goto(`/#/doc/${ID}`);
  await expect(page.getByRole("heading", { name: "Page 1 of 3" })).toBeVisible();
  await expect(page.locator("svg.overlay rect.box").first()).toBeVisible();
}

test("document list: links to a ready document and has no axe violations", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Open layout.pdf" })).toBeVisible();
  await expect(page.getByText("Ready to review")).toBeVisible();
  await expectNoAxeViolations(page);
  // The table layout too.
  await page.getByRole("button", { name: "Table" }).click();
  await expect(page.getByRole("link", { name: "layout.pdf" })).toBeVisible();
  await expectNoAxeViolations(page);
});

test("document list: shows a page of each PDF, and takes a new one", async ({ page }) => {
  await mockApi(page);
  await page.route("**/api/documents", (route) =>
    route.request().method() === "POST"
      ? route.fulfill({ json: info({ id: "f".repeat(32), name: "new.pdf", pages: null, status: "failed", error: "not a PDF" }) })
      : route.fallback(),
  );
  await page.goto("/");
  await expect(page.locator(".proof canvas")).toHaveCount(1);

  const choose = page.getByRole("button", { name: "Choose PDFs" });
  const upload = page.getByRole("button", { name: "Upload and detect" });
  await choose.focus();
  await page.locator("#pdf-file").setInputFiles({ name: "new.pdf", mimeType: "application/pdf", buffer: PDF });
  await expect(upload).toBeFocused();
  await expectNoAxeViolations(page);
  await page.getByRole("button", { name: "Clear new.pdf" }).click();
  await expect(choose).toBeFocused();
  await page.locator("#pdf-file").setInputFiles({ name: "new.pdf", mimeType: "application/pdf", buffer: PDF });
  await upload.click();
  // A PDF that can't be drawn (this one has no original in the mock) keeps its icon and stays usable.
  const card = page.getByRole("listitem").filter({ hasText: "new.pdf" });
  await expect(card).toContainText("not a PDF");
  await expect(card.locator(".proof svg")).toBeVisible();
  await expect(page.locator(".proof canvas")).toHaveCount(1);
  await expect(choose).toBeFocused();
});

test("document list: many PDFs at once, followed with one request for all", async ({ page }) => {
  await mockApi(page);
  const docs: DocumentInfo[] = [info({ review: { elements: 8, checked: 2 }, updated: 1766470000 })];
  const followed: string[] = [];
  page.on("request", (r) => r.url().includes("/events") && followed.push(r.url()));
  await page.route("**/api/documents", async (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: docs });
    const name = /filename="([^"]+)"/.exec(route.request().postDataBuffer()!.toString("latin1"))![1];
    if (name === "big.pdf") return route.fulfill({ status: 413, json: { detail: "larger than 200 MB" } });
    const doc = info({ id: String(docs.length).repeat(32), name, pages: null, status: "queued" });
    docs.unshift(doc);
    return route.fulfill({ status: 201, json: doc });
  });
  await page.goto("/");
  await expect(page.getByText("2 of 8 checked")).toBeVisible();
  const pdf = (name: string, mimeType = "application/pdf") => ({ name, mimeType, buffer: PDF });
  const names = Array.from({ length: 8 }, (_, i) => `file-${i + 1}.pdf`);
  await page.locator("#pdf-file").setInputFiles([...names.map((n) => pdf(n)), pdf("big.pdf"), pdf("photo.png", "image/png")]);
  await expect(page.getByText("9 PDFs chosen")).toBeVisible();
  await expect(page.getByRole("alert")).toContainText("Left out, not a PDF: photo.png");
  await expectNoAxeViolations(page);
  await page.getByRole("button", { name: "Upload and detect" }).click();
  // The one that failed stays chosen, with the reason.
  await expect(page.getByRole("alert")).toContainText("big.pdf was not uploaded: larger than 200 MB");
  await expect(page.locator(".chosen-file")).toHaveText("big.pdf");
  await expect(page.getByRole("button", { name: /^Processing/ })).toContainText("8");

  docs.forEach((d, i) => (docs[i] = { ...d, status: "ready", pages: 3 }));
  await expect(page.getByRole("button", { name: /^Processing/ })).toContainText("0");
  await expect(page.getByText("8 PDFs are ready to review.").first()).toBeAttached();
  expect(followed).toEqual([]);
  await expect(page.getByRole("link", { name: "Overview report" })).toHaveAttribute("href", "api/overview.html");
  await page.getByRole("button", { name: "Table" }).click();
  await expect(page.getByRole("row", { name: /layout\.pdf/ })).toContainText("2 of 8 checked");
  await expectNoAxeViolations(page);
});

test("many documents are exported together: what is open is left out unless it is included", async ({ page }) => {
  await mockApi(page);
  const clean: Reviewed = {
    ...REVIEWED, lang_from: "set", artifacts: [],
    elements: REVIEWED.elements.filter((e) => e.type === "P").map(({ review: _, ...e }) => ({ ...e, confirmed: true })),
  };
  const named = ["done.pdf", "signed.pdf", "untouched.pdf", "earlier.pdf"];
  const id = (i: number) => String(i + 1).repeat(32);
  let docs = named.map((name, i) => info({ id: id(i), name }));
  docs[3] = { ...docs[3], export_status: "exported", export_result: { machine_checks_passed: true } as DocumentInfo["export_result"] };
  docs.push(info({ id: "9".repeat(32), name: "waiting.pdf", status: "queued" }));
  const reviews = [clean, clean, { ...clean, elements: clean.elements.map((e) => ({ ...e, confirmed: false })) }];
  const started: string[] = [];
  await page.route("**/api/documents", (route) => route.fulfill({ json: docs }));
  await page.route(/api\/documents\/([1-9])\1{31}\//, (route) => {
    const [, doc, what] = /documents\/(\w{32})\/(.+)$/.exec(route.request().url())!;
    const i = Number(doc[0]) - 1;
    if (what === "reviewed") return route.fulfill({ json: reviews[i], headers: { etag: '"v1"' } });
    if (what === "fields") return route.fulfill({ json: { fields: [], signed: i === 1 ? 1 : 0, xfa: null } });
    if (what === "export") {
      started.push(named[i]);
      docs = docs.map((d) => (d.id === doc ? { ...d, export_status: "exporting" } : d));
      return route.fulfill({ status: 202, json: docs[i] });
    }
    return route.fulfill({ status: 404, json: { detail: "none" } });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Export several" }).click();
  const panel = page.locator(".bulk-export");
  await expect(panel.getByRole("heading")).toBeFocused();
  await expect(page.getByRole("checkbox")).toHaveCount(4); // not the one still waiting
  await expect(panel.getByRole("button", { name: "Export", exact: true })).toBeDisabled();
  await page.getByRole("checkbox", { name: "Export done.pdf" }).check();
  await expect(panel.getByRole("status")).toHaveText("1 PDF picked");
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await expect(panel.getByRole("button", { name: "Export", exact: true })).toBeInViewport({ ratio: 1 });
  await panel.getByRole("button", { name: "Pick none" }).click();
  await panel.getByRole("button", { name: "Pick all 4" }).click();
  await expectNoAxeViolations(page);
  await panel.getByRole("button", { name: "Export", exact: true }).click();

  await expect(panel.getByRole("heading")).toHaveText("2 PDFs left out, because something is open");
  await expect(panel.getByRole("heading")).toBeFocused();
  expect(started).toEqual([]); // nothing before the reviewer has seen this
  await expect(panel).toContainText(`nobody has checked its tags: 0 of ${clean.elements.length} elements`);
  await expect(panel).toContainText("it is digitally signed");
  await expect(panel).toContainText("The other 2 can be exported.");
  await expect(panel.getByRole("button", { name: "Export 2 PDFs" })).toBeVisible();
  await expectNoAxeViolations(page);
  await panel.getByRole("checkbox", { name: "Export all the same: signed.pdf" }).check();
  await panel.getByRole("button", { name: "Export 3 PDFs" }).click();

  await expect(panel.getByRole("heading")).toHaveText("Exporting 3 PDFs");
  await expect(panel.getByRole("status")).toContainText("1 of 3 done"); // exported before, and not changed since
  expect(started).toEqual(["done.pdf", "signed.pdf"]);
  await expect(page.getByRole("listitem").filter({ hasText: "signed.pdf" })).toContainText("Exporting");
  await expectNoAxeViolations(page);
  // Still there after a look at another screen.
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.getByRole("link", { name: "Documents", exact: true }).click();
  await expect(panel.getByRole("heading")).toHaveText("Exporting 3 PDFs");

  docs = docs.map((d, i) =>
    i === 0
      ? { ...d, export_status: "exported", export_result: { machine_checks_passed: false } as DocumentInfo["export_result"] }
      : i === 1
        ? { ...d, export_status: "export_failed", export_result: { error: "disk full" } as DocumentInfo["export_result"] }
        : d,
  );
  await expect(panel.getByRole("heading")).toHaveText("2 PDFs exported");
  await expect(panel.getByRole("status")).toContainText("Machine checks passed for 1 of 2.");
  await expect(panel.getByRole("alert")).toContainText("signed.pdf was not exported: disk full");
  await expect(panel.getByRole("link", { name: "Download ZIP file" })).toHaveAttribute("href", `api/exports.zip?ids=${id(0)},${id(3)}`);
  await expectNoAxeViolations(page);
  await panel.getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("button", { name: "Export several" })).toBeFocused();
});

test("many documents: what was finished meanwhile is no longer left out", async ({ page }) => {
  let reviewed: Reviewed = { ...REVIEWED, lang_from: "default", artifacts: [], elements: REVIEWED.elements.filter((e) => e.type === "P").map(({ review: _, ...e }) => ({ ...e, confirmed: true })) };
  await mockApi(page, reviewed);
  await page.route(`**/api/documents/${ID}/reviewed`, (route) => route.fulfill({ json: reviewed, headers: { etag: '"v1"' } }));
  let exports = 0;
  await page.route(`**/api/documents/${ID}/export`, (route) => {
    exports++;
    return route.fulfill({ status: 202, json: info({ export_status: "exporting" }) });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Export several" }).click();
  await page.getByRole("button", { name: "Pick all 1" }).click();
  await page.locator(".bulk-export").getByRole("button", { name: "Export", exact: true }).click();
  await expect(page.getByText("the document language: a guess to confirm")).toBeVisible();
  await expect(page.getByRole("button", { name: "Nothing to export" })).toBeDisabled();
  await page.locator(".bulk-export").getByRole("link", { name: "Open layout.pdf" }).click();
  await expect(page.locator("svg.overlay rect.box").first()).toBeVisible();
  reviewed = { ...reviewed, lang_from: "set" };
  await page.getByRole("link", { name: "Documents", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Ready to export" })).toBeVisible();
  expect(exports).toBe(0); // looked at again, but not exported without asking
  await page.getByRole("button", { name: "Export 1 PDF" }).click();
  await expect.poll(() => exports).toBe(1);
});

test("motion: screens, cards and switches move, and end up where they belong", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await mockApi(page);
  await page.goto("/");
  await page.getByRole("link", { name: "Open layout.pdf" }).click();
  await expect(page.locator("svg.overlay rect.box").first()).toBeVisible();

  const card = page.locator("#export-body");
  const toggle = page.getByRole("button", { name: "Export and checks" });
  const full = (await card.boundingBox())!.height;
  await toggle.click();
  const heights = await card.evaluate(async (el) => {
    const seen: number[] = [];
    for (let i = 0; i < 40; i++) {
      seen.push(el.getBoundingClientRect().height);
      await new Promise(requestAnimationFrame);
    }
    return seen;
  });
  expect(heights.some((h) => h > 0 && h < full)).toBe(true); // on its way, not at once
  await expect(card).toBeHidden();
  await toggle.click();
  await expect.poll(async () => (await card.boundingBox())!.height).toBe(full);

  // The surface behind the chosen item lands exactly on it.
  const group = page.getByRole("group", { name: "Show elements" });
  await group.getByRole("button", { name: /^Page 1/ }).click();
  await expect
    .poll(() =>
      group.evaluate((el) => {
        const on = el.querySelector<HTMLElement>('[aria-pressed="true"]')!;
        const at = new DOMMatrix(getComputedStyle(el, "::before").transform);
        return Math.round(at.e - on.offsetLeft) + Math.round(parseFloat(getComputedStyle(el, "::before").width) - on.offsetWidth);
      }),
    )
    .toBe(0);
  await page.getByRole("link", { name: "Documents", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Documents", level: 1 })).toBeVisible();
  await page.getByRole("button", { name: "Table" }).click();
  await expect(page.getByRole("table")).toBeVisible();
  expect(cspErrors).toEqual([]);
});

test("review screen has no axe violations", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await expectNoAxeViolations(page);
  // Again with an element selected, so the inspector's form is checked too.
  await page.getByRole("button", { name: /^#1 H1, reading order 1/ }).click();
  await expect(page.getByRole("group", { name: "Tag" })).toBeVisible();
  await expectNoAxeViolations(page);
});

test("overlay boxes are keyboard operable and drive the inspector", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  const first = page.getByRole("button", { name: /^#1 H1, reading order 1/ });
  await first.focus();
  await page.keyboard.press("ArrowDown");
  const second = page.getByRole("button", { name: /^#2 P, reading order 2/ });
  await expect(second).toBeFocused();
  await expect(second).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("#2 · P · p1")).toBeVisible();
});

test("retag, undo and save send the edited contract", async ({ page }) => {
  const saved = await mockApi(page);
  await openReview(page);
  await page.getByRole("button", { name: /^#2 P, reading order 2/ }).click();
  await page.getByRole("button", { name: "H2, heading level 2" }).click();
  await expect(page.getByRole("button", { name: "Undo: #2 P retagged as H2" })).toBeEnabled();
  await page.getByRole("button", { name: "Undo: #2 P retagged as H2" }).click();
  await expect(page.getByRole("button", { name: "Redo: #2 P retagged as H2" })).toBeEnabled();
  await page.getByRole("button", { name: "Redo: #2 P retagged as H2" }).click();
  await page.keyboard.press("Control+s");
  await expect(page.getByRole("status").filter({ hasText: "Review saved." })).toBeVisible();
  expect(saved.at(-1)!.elements[1]).toMatchObject({ type: "H", level: 2 });
  expect(saved.at(-1)!.edits).toEqual(["#2 P retagged as H2"]);
});

test("an image is marked as decorative, listed with the text it contains, and brought back", async ({ page }) => {
  // The box lies over a line of the page's own text.
  const figure: Element = { type: "Figure", page: 1, bbox: REVIEWED.elements[1].bbox, alt: "" };
  const saved = await mockApi(page, { ...REVIEWED, elements: [REVIEWED.elements[0], figure, REVIEWED.elements[2]], artifacts: [] });
  await openReview(page);
  const card = page.getByRole("region", { name: /^Decorative images/ });
  await expect(card).toHaveCount(0);
  await page.getByRole("button", { name: /^#2 Figure, reading order 2/ }).click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  const words = REVIEWED.elements[1].text!.split(" ").slice(0, 3).join(" ");
  await expect(inspector.getByText("It contains text that would be skipped too")).toContainText(words);
  await expectNoAxeViolations(page);
  await inspector.getByRole("button", { name: "Mark as decorative" }).click();

  await expect(card.getByRole("listitem")).toHaveCount(1);
  await expect(card.getByText(/Text inside, also skipped/)).toContainText(words);
  await expect(page.getByRole("button", { name: /^#2 Figure/ })).toHaveCount(0);
  await expect(page.getByRole("region", { name: /^Headers and footers/ }).getByText("No headers or footers detected.")).toBeVisible();
  await expectNoAxeViolations(page);
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.artifacts).toMatchObject([{ kind: "decorative", page: 1, bbox: figure.bbox }]);

  await page.reload(); // no undo any more
  await card.getByRole("button", { name: "Not decorative (image 1, page 1)" }).click();
  await expect(card).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^#2 Figure, reading order 2/ })).toBeVisible();
  await expect(inspector.getByRole("textbox", { name: "Alternative text" })).toBeVisible();
});

test("edits save themselves, also when the reviewer leaves in the middle of typing", async ({ page }) => {
  const saved = await mockApi(page);
  await openReview(page);
  await page.getByRole("textbox", { name: "Title" }).fill("Typed and left alone");
  await page.getByRole("textbox", { name: "Title" }).press("Enter");
  await expect(page.getByText("Saving…")).toBeVisible();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.title).toBe("Typed and left alone");

  // Leave through the app's own link straight after an edit, and come back.
  await page.getByRole("textbox", { name: "Title" }).fill("Left at once");
  await page.getByRole("link", { name: "Documents", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Documents", level: 1 })).toBeVisible();
  await page.getByRole("link", { name: "Workbench", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "Title" })).toHaveValue("Left at once");
  await expect.poll(() => saved.at(-1)!.title).toBe("Left at once");

  // The browser's Back button leaves the field without a blur of its own.
  await page.getByRole("textbox", { name: "Title" }).fill("Back button");
  await page.goBack();
  await expect(page.getByRole("heading", { name: "Documents", level: 1 })).toBeVisible();
  await expect.poll(() => saved.at(-1)!.title).toBe("Back button");
});

test("a save that fails says so, keeps the edits and can be tried again", async ({ page }) => {
  const saved = await mockApi(page);
  await openReview(page);
  saveFails = true;
  await page.getByRole("textbox", { name: "Title" }).fill("Kept");
  await page.keyboard.press("Control+s"); // works inside a field too
  await expect(page.getByRole("alert")).toContainText("Your last changes are not saved yet: disk full.");
  await expect(page.getByText("Not saved", { exact: true })).toBeVisible();
  await expectNoAxeViolations(page);
  await page.getByRole("link", { name: "Documents", exact: true }).click();
  await page.getByRole("link", { name: "Workbench", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "Title" })).toHaveValue("Kept");
  await expect(page.getByRole("alert")).toContainText("not saved yet");
  saveFails = false;
  await page.getByRole("button", { name: "Try now" }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
  expect(saved.at(-1)!.title).toBe("Kept");
});

test("a review also changed in another tab is not overwritten without asking", async ({ page }) => {
  const saved = await mockApi(page);
  await openReview(page);
  version++; // the other tab saved
  await page.getByRole("textbox", { name: "Title" }).fill("Mine");
  await page.getByRole("textbox", { name: "Title" }).press("Enter");
  const alert = page.getByRole("alert");
  await expect(alert).toContainText("This review was also changed somewhere else");
  expect(saved).toHaveLength(0);
  await expectNoAxeViolations(page);
  await alert.getByRole("button", { name: "Load the other version" }).click();
  await expect(page.getByRole("textbox", { name: "Title" })).toHaveValue(REVIEWED.title);
  await expect(alert).toHaveCount(0);

  version++;
  await page.getByRole("textbox", { name: "Title" }).fill("Mine after all");
  await page.getByRole("textbox", { name: "Title" }).press("Enter");
  await alert.getByRole("button", { name: "Keep mine" }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.title).toBe("Mine after all");
});

test("a default language asks to be confirmed, and the confirmation is saved", async ({ page }) => {
  const saved = await mockApi(page, { ...REVIEWED, lang: "en-US", lang_from: "default" });
  await openReview(page);
  const field = page.getByRole("combobox", { name: "Language" });
  await expect(field).toHaveAccessibleDescription("Default: the PDF doesn’t state its language.");
  const line = page.getByRole("listitem").filter({ hasText: "the document language: a guess to confirm" });
  await expect(line).toBeVisible(); // export asks about it like any other open decision
  await expectNoAxeViolations(page);
  await page.getByRole("button", { name: "Confirm language en-US" }).click();
  await expect(page.getByRole("button", { name: "Confirm language en-US" })).toHaveCount(0);
  await expect(line).toHaveCount(0);
  await expect(field).not.toHaveAttribute("aria-describedby");
  await page.keyboard.press("Control+s");
  await expect(page.getByRole("status").filter({ hasText: "Review saved." })).toBeVisible();
  expect(saved.at(-1)!).toMatchObject({ lang: "en-US", lang_from: "set", edits: ["language en-US confirmed"] });
});

test("a language typed as a word is not used, and the field says what to write", async ({ page }) => {
  const saved = await mockApi(page, { ...REVIEWED, lang: "en-US" });
  await openReview(page);
  const field = page.getByRole("combobox", { name: "Language" }).first();
  await field.fill("German");
  await field.press("Enter");
  await expect(page.getByRole("alert").filter({ hasText: "such as en-US or de" })).toBeVisible();
  await expect(field).toHaveAttribute("aria-invalid", "true");
  await expect(field).toHaveAccessibleDescription(/The language is still English/);
  await expectNoAxeViolations(page);
  await field.fill("de");
  await field.press("Enter");
  await expect(field).not.toHaveAttribute("aria-invalid");
  await page.keyboard.press("Control+s");
  await expect(page.getByRole("status").filter({ hasText: "Review saved." })).toBeVisible();
  expect(saved.at(-1)!).toMatchObject({ lang: "de", edits: ["language set to de"] });
});

test("font problems in the original are explained and tied to the failed rule", async ({ page }) => {
  const report = JSON.parse(readFileSync(fixture("fonts.report.json"), "utf-8")) as FontReport;
  await mockApi(page, REVIEWED, report);
  await page.route(`**/api/documents/${ID}/export`, (route) =>
    route.fulfill({
      status: 202,
      json: info({
        export_status: "exported",
        export_result: {
          machine_checks_passed: false,
          ua1_failed: { "7.21.4.1-1": "The font programs for all fonts used for rendering shall be embedded" },
          writer_warnings: [],
          merged: [],
        },
      }),
    }),
  );
  await openReview(page);
  const fonts = page.getByRole("region", { name: /^Fonts/ });
  await expect(fonts.getByRole("button", { name: "Fonts 1 problem" })).toHaveAttribute("aria-expanded", "true");
  await expect(fonts.getByText("Font not embedded in the file")).toBeVisible();
  await expect(fonts.getByText("Helvetica-BoldOblique")).toBeVisible();
  await expect(fonts.getByText("pages 1–2 · page content · 3 uses")).toBeVisible();
  await expect(fonts.getByText(/^What to do:/)).toBeVisible();
  await expectNoAxeViolations(page);
  await page.getByRole("button", { name: "Export tagged PDF" }).click();
  await expect(page.getByText("A font problem in the original: see Fonts.")).toBeVisible();
});

test("the reviewer gives characters with no Unicode meaning their text", async ({ page }) => {
  const report: FontReport = {
    available: true,
    expected_rules: ["7.21.7-1"],
    truncated: false,
    problems: [
      {
        kind: "unicode",
        severity: "blocks reading",
        title: "Characters a screen reader cannot read",
        fonts: ["ABCDEF+CMEX10", "Odd-Identity"],
        font_info: { "ABCDEF+CMEX10": "Type1, subset embedded", "Odd-Identity": "Type0/CIDFontType0, embedded" },
        rules: ["7.21.7-1"],
        pages: [1],
        where: "page content",
        occurrences: 3,
        glyphs: 2,
        explanation: "Some characters drawn with these fonts have no Unicode meaning in the file.",
        action: "Give each character the text it stands for.",
      },
    ],
    characters: [
      { font: "ABCDEF+CMEX10", code: 20, pages: [1], uses: 2, image: PIXEL, fixable: true, reason: null },
      {
        font: "Odd-Identity",
        code: 7,
        pages: [1],
        uses: 1,
        image: null,
        fixable: false,
        reason: "its font uses a character encoding this tool does not change",
      },
      { font: "ABCDEF+CMEX10", code: 32, pages: [1], uses: 1, image: null, blank: true, fixable: true, reason: null },
    ],
  };
  const saved = await mockApi(page, REVIEWED, report);
  await openReview(page);
  const fonts = page.getByRole("region", { name: /^Fonts/ });
  await expect(fonts.getByText("0 of 2 characters given a text")).toBeVisible();
  await expect(fonts.getByRole("img", { name: "How character 20 of CMEX10 is drawn" })).toBeVisible();
  await expect(fonts.getByText(/Can't be given a text here: its font uses a character encoding/)).toBeVisible();
  // "Blank" invites a space as the answer: only for one that was drawn and shows nothing.
  await expect(fonts.getByText("blank", { exact: true })).toHaveCount(1);
  await expect(fonts.getByText("none", { exact: true })).toHaveCount(1);
  const field = fonts.getByRole("textbox", { name: "Character 20 of CMEX10" });
  await field.fill("⎡");
  await field.press("Enter");
  await expect(fonts.getByText("1 of 2 characters given a text")).toBeVisible();
  await expectNoAxeViolations(page);
  await page.keyboard.press("Control+s");
  await expect(page.getByRole("status").filter({ hasText: "Review saved." })).toBeVisible();
  expect(saved.at(-1)!.characters).toEqual([{ font: "ABCDEF+CMEX10", code: 20, text: "⎡" }]);
  expect(saved.at(-1)!.edits).toEqual(['character 20 of CMEX10 reads as "⎡"']);
});

test("a document without font problems says so, collapsed", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  const toggle = page.getByRole("button", { name: "Fonts", exact: true });
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await toggle.click();
  await expect(page.getByText("No font problems found.")).toBeVisible();
});

test("reading order can be changed with the keyboard alone", async ({ page }) => {
  const saved = await mockApi(page);
  await openReview(page);
  const row = page.getByRole("button", { name: /^1 H1 An ordinary page/ });
  await row.focus();
  await page.keyboard.press("Space");
  // Each key waits for the announcement of the step before it: a key pressed before the drag has
  // started (or moved) is lost on a slow machine.
  await expect(page.getByRole("status").filter({ hasText: "#1 H1 is now at position 1." })).toBeAttached();
  // The announcement can come just before the list listens for arrow keys: press again if it was lost.
  await expect(async () => {
    if (await page.getByRole("status").filter({ hasText: "is now at position 1." }).count())
      await page.keyboard.press("ArrowDown");
    await expect(page.getByRole("status").filter({ hasText: "is now at position 2" })).toBeAttached({ timeout: 1500 });
  }).toPass({ timeout: 10_000 });
  await page.keyboard.press("Space");
  await expect(page.getByRole("button", { name: /^2 H1 An ordinary page/ })).toBeVisible();
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.elements.map((e) => e.text)).toEqual([
    REVIEWED.elements[1].text,
    REVIEWED.elements[0].text,
    ...REVIEWED.elements.slice(2).map((e) => e.text),
  ]);
  expect(saved.at(-1)!.edits).toEqual(["reading order: #1 H1 moved to position 2"]);
});

test("export reports machine checks without claiming accessibility", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await page.getByRole("button", { name: "Export tagged PDF" }).click();
  await expect(page.getByRole("region", { name: "Export and checks" }).getByText("Machine checks passed")).toBeVisible();
  await expect(page.getByText(/A person must still confirm/)).toBeVisible();
  // The reviewer's attestation comes back with the export, with what went out unresolved.
  await expect(page.getByText("At export you had checked 1 of 3 elements.")).toBeVisible();
  await expect(page.getByText("1 list tagged with nested lists, from the item levels.")).toBeVisible();
  await expect(page.getByText(/1 complex table: each cell is linked to all of its header cells/)).toBeVisible();
  await expect(page.getByText(/1 paragraph or table read\s+inside the list item before it/)).toBeVisible();
  await expect(page.getByText("1 figure went out without alt text.")).toBeVisible();
  await expect(page.getByText("Bookmarks: 3 bookmarks built from the headings (1 level).")).toBeVisible();
  await expect(page.getByText("This record is also written into the PDF's metadata (XMP).")).toBeVisible();
  await expect(page.getByText(/The file claims PDF\/A, so the new metadata is described/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Download tagged PDF" })).toBeVisible();
});

test("a page is reached by typing its number", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  const number = page.getByRole("textbox", { name: "Page", exact: true });
  const shows = (n: number) => expect(page.getByRole("heading", { name: `Page ${n} of 3` })).toBeVisible();
  await number.fill("2");
  await number.press("Enter");
  await shows(2);
  await number.fill("99"); // past the end: the last page
  await number.press("Enter");
  await shows(3);
  await expect(number).toHaveValue("3");
  await number.fill("x");
  await number.press("Enter");
  await expect(number).toHaveValue("3");
  await number.fill("1");
  await number.press("Escape");
  await expect(number).toHaveValue("3");
  // An element that is selected already still brings its page back.
  const row = page.getByRole("button", { name: /^1 H1 An ordinary page/ });
  await row.click();
  await shows(1);
  await number.fill("2");
  await number.press("Tab");
  await shows(2);
  await row.click();
  await shows(1);
});

test("elements are found by their text and type, across the whole document", async ({ page }) => {
  // Long enough that the list starts with the page on screen only.
  const extra: Element[] = Array.from({ length: 320 }, (_, i) => ({ type: "P", page: 1, bbox: [40, 40, 90, 60], text: `Filler ${i + 1}` }));
  await mockApi(page, { ...REVIEWED, elements: [...REVIEWED.elements.slice(0, 3), ...extra, ...REVIEWED.elements.slice(3)] });
  await openReview(page);
  const search = page.getByRole("searchbox", { name: "Search text in the reading order" });
  const list = page.getByRole("list", { name: "Reading order elements" });
  const status = page.getByRole("search").locator("+ [role=status]");
  const pageView = page.getByRole("button", { name: /^Page 1 \d+$/ });
  await expect(pageView).toHaveAttribute("aria-pressed", "true");

  await search.fill("WRAP over");
  await expect(status).toHaveText("5 found");
  await expect(list.locator("li")).toHaveCount(5);
  await expect(list.locator("mark").first()).toHaveText("wrap over");
  await expect(page.getByText("To reorder, clear the search and show all types.")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Move #/ })).toHaveCount(0);
  await expectNoAxeViolations(page);

  // Enter walks through the matches and the page follows.
  await search.press("Enter");
  await expect(status).toHaveText("1 of 5 found");
  await search.press("Enter");
  await expect(page.getByRole("heading", { name: "Page 2 of 3" })).toBeVisible();
  await expect(search).toBeFocused();
  await search.press("Shift+Enter");
  await search.press("Shift+Enter"); // round to the last one
  await expect(status).toHaveText("5 of 5 found");
  await expect(page.getByRole("heading", { name: "Page 3 of 3" })).toBeVisible();

  // Enter right after typing goes by what was typed, not by the list still on screen.
  await search.fill("rotated");
  await search.press("Enter");
  await expect(page.getByRole("button", { name: /^324 H1 A rotated page/ })).toHaveAttribute("aria-current", "true");
  await expect(page.getByRole("button", { name: "All 1", exact: true })).toBeVisible();
  await search.press("Escape");
  await expect(search).toHaveValue("");
  await expect(page.getByRole("button", { name: /^Page 2 \d+$/ })).toHaveAttribute("aria-pressed", "true");

  await page.getByRole("combobox", { name: "Type of element" }).selectOption({ label: "Heading 1 (3)" });
  await expect(list.locator("li")).toHaveCount(3);
  await search.fill("nowhere");
  await expect(page.getByText("Nothing found")).toBeVisible();
  await page.getByRole("button", { name: "Show everything again" }).click();
  await expect(search).toHaveValue("");
  await expect(list.locator("li").first()).toBeVisible();
});

test("several elements are changed, moved, checked and removed together", async ({ page }) => {
  const saved = await mockApi(page);
  await openReview(page);
  await page.getByRole("button", { name: "Select several" }).click();
  const bar = page.getByRole("group", { name: "Selected elements" });
  const status = bar.getByRole("status");
  const tick = (n: number) => page.getByRole("checkbox", { name: new RegExp(`^Select #${n} `) });
  await expect(bar.getByRole("button", { name: "Mark as checked" })).toBeDisabled();

  // A range with Shift, also from the keyboard; then the filter picks a type.
  await tick(2).click();
  await tick(5).click({ modifiers: ["Shift"] });
  await expect(status).toHaveText("4 selected");
  await tick(3).focus();
  await page.keyboard.press("Space");
  await expect(status).toHaveText("3 selected");
  await expect(page.locator("rect.box.picked")).toHaveCount(1); // #2, on page 1
  await expectNoAxeViolations(page);
  await bar.getByRole("button", { name: "Clear" }).click();
  await expect(status).toHaveText("0 selected");

  await page.getByRole("combobox", { name: "Type of element" }).selectOption({ label: "Heading 1 (3)" });
  await bar.getByRole("button", { name: "Select all 3" }).click();
  await bar.getByRole("combobox", { name: "New type" }).selectOption("H2");
  await bar.getByRole("button", { name: "Change type" }).click();
  await expect(page.getByText("3 elements (#1, 4, 7) retagged as H2. Undo takes it back.")).toBeVisible();
  // They no longer match the filter, but they are still selected, and it says so.
  await expect(status).toHaveText("3 selected, 3 not in this list");
  await page.getByRole("combobox", { name: "Type of element" }).selectOption({ label: "All types" });
  await expect(status).toHaveText("3 selected");

  await bar.getByRole("button", { name: "Mark as checked" }).click();
  await expect(bar.getByRole("button", { name: "Mark as not checked" })).toBeVisible();
  await bar.getByRole("textbox", { name: "to #" }).fill("7");
  await bar.getByRole("button", { name: "Move", exact: true }).click();
  await expect(tick(7)).toBeChecked();
  await expect(tick(9)).toBeChecked();
  await expect(bar.getByRole("button", { name: "Move the selected elements down" })).toBeDisabled();
  await bar.getByRole("button", { name: "Move the selected elements up" }).click();
  await expect(tick(6)).toBeChecked();
  await expect(tick(9)).not.toBeChecked();

  await bar.getByRole("button", { name: "Remove the selected elements from the structure" }).click();
  await expect(status).toHaveText("0 selected");
  await expect(bar.getByRole("button", { name: "Select all 6" })).toBeFocused();
  await page.getByRole("button", { name: /^Undo/ }).click();
  await bar.getByRole("button", { name: "Stop selecting" }).click();
  await expect(bar).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Select several" })).toBeFocused();

  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.elements.map((e) => (e.type === "H" ? `H${e.level}` : e.type)).join(" ")).toBe("P P P P P H2 H2 H2 P");
  expect(saved.at(-1)!.edits).toEqual([
    "3 elements (#1, 4, 7) retagged as H2",
    "3 elements checked",
    "reading order: 3 elements (#1, 4, 7) moved to position 7",
    "reading order: 3 elements (#7–9) moved to position 6",
  ]);
});

test("the document can be read as text, the way a screen reader reads it", async ({ page }) => {
  const box: Element["bbox"] = [72, 300, 300, 400];
  const c = (row: number, col: number, text: string, header: TableCell["header"] = null): TableCell => ({ row, col, row_span: 1, col_span: 1, bbox: null, header, text });
  const extra: Element[] = [
    { type: "L", page: 3, bbox: box, items: [{ bbox: box, text: "Bread" }, { bbox: box, text: "Rye", level: 1 }, { bbox: box, text: "Milk" }] },
    { type: "Table", page: 3, bbox: box, rows: 2, cols: 2, cells: [c(0, 0, "Part", "column"), c(0, 1, "Weight", "column"), c(1, 0, "Essay", "row"), c(1, 1, "20%")] },
    { type: "Figure", page: 3, bbox: box, alt: "" },
    { type: "H", level: 3, page: 3, bbox: box, text: "Too deep" },
  ];
  await mockApi(page, { ...REVIEWED, elements: [...REVIEWED.elements, ...extra] });
  await openReview(page);
  await page.getByRole("button", { name: "Read as text" }).click();
  const read = page.getByRole("list", { name: "What a screen reader says" });
  const item = (n: number) => read.locator("> li").nth(n - 1);
  await expect(item(1)).toContainText("heading level 1 An ordinary page");
  await expect(item(10)).toContainText(/list with 2 items\s*Bread\s*list with 1 item\s*Rye\s*Milk\s*out of list/);
  await expect(item(11)).toContainText("table with 2 rows and 2 columns");
  await expect(item(11)).toContainText("row 2 Part: Essay | Weight, Essay: 20%");
  await expect(item(12)).toContainText("graphic no alternative text");
  await expect(item(13)).toContainText("heading level 2 Too deep");
  await expect(item(13)).toContainText("You set H3. The export writes H2");
  await expectNoAxeViolations(page);

  // Turning the page goes to its text; a number selects the element, to fix it beside the text.
  await page.getByRole("button", { name: "Next page" }).click();
  await expect(item(4)).toBeInViewport();
  await item(13).getByRole("button", { name: "Select #13 H3" }).click();
  await expect(page.getByRole("heading", { name: "Page 3 of 3" })).toBeVisible();
  await page.getByRole("button", { name: "H2, heading level 2" }).click();
  await expect(item(13)).toContainText("heading level 2 Too deep");
  await expect(item(13)).not.toContainText("You set");
  await page.getByRole("button", { name: /^1 H1 An ordinary page/ }).click();
  await expect(item(1)).toBeInViewport();

  await page.getByRole("button", { name: "Back to page" }).click();
  await expect(page.locator("svg.overlay rect.box").first()).toBeVisible();
});

test("300 boxes on one page render and stay responsive", async ({ page }) => {
  const many: Element[] = Array.from({ length: 300 }, (_, i) => {
    const col = i % 10;
    const row = Math.floor(i / 10);
    const x = 40 + col * 54;
    const y = 740 - row * 23;
    return { type: "P", page: 1, bbox: [x, y - 18, x + 50, y], text: `Cell ${i + 1}` };
  });
  await mockApi(page, { ...REVIEWED, elements: many, artifacts: [] });
  const start = Date.now();
  await openReview(page);
  await expect(page.locator("svg.overlay rect.box")).toHaveCount(300);
  const loaded = Date.now() - start;
  // Selecting the last box re-renders overlay, list and inspector together.
  const t0 = Date.now();
  await page.getByRole("button", { name: /^#300 P, reading order 300/ }).click();
  await expect(page.getByText("#300 · P · p1")).toBeVisible();
  const selectMs = Date.now() - t0;
  test.info().annotations.push({ type: "timing", description: `load ${loaded} ms, select ${selectMs} ms` });
  expect(loaded).toBeLessThan(5000);
  expect(selectMs).toBeLessThan(1000);

  // The reading order is paged (100 rows) and turned to the page holding the selection.
  const list = page.getByRole("list", { name: "Reading order elements" });
  await expect(list.locator("li")).toHaveCount(100);
  const pager = page.getByRole("navigation", { name: "Reading order list pages" }).first();
  await expect(pager).toContainText("201–300 of 300");
  await expect(list.getByText("Cell 300")).toBeVisible();
  await pager.getByRole("button", { name: "Show previous items" }).click();
  await expect(pager).toContainText("101–200 of 300");
  await expect(list.getByText("Cell 101", { exact: true })).toBeVisible();
});

test("long lists never make the workbench page scroll", async ({ page }) => {
  // Each Promote button carries a visually hidden label; unpositioned panes let those labels
  // escape the scrolling panel and stretch the document.
  const artifacts: Artifact[] = Array.from({ length: 120 }, (_, i) => ({
    kind: "page_header",
    page: 1,
    bbox: [40, 800 - i, 300, 810 - i],
    text: `Running header ${i + 1}`,
  }));
  const elements: Element[] = Array.from({ length: 400 }, (_, i) => ({
    type: "P",
    page: 1 + (i % 3),
    bbox: [40, 700 - (i % 30) * 20, 500, 715 - (i % 30) * 20],
    text: `Paragraph ${i + 1}`,
  }));
  await mockApi(page, { ...REVIEWED, elements, artifacts });
  await openReview(page);
  for (const name of [/^All/, /^Needs review/, /^Page \d/]) {
    await page.getByRole("button", { name }).click();
    const { scroll, view } = await page.evaluate(() => ({
      scroll: document.scrollingElement!.scrollHeight,
      view: window.innerHeight,
    }));
    expect(scroll, `document height in view ${name}`).toBeLessThanOrEqual(view);
  }
});

const TAGGED: ExistingTags = {
  tagged: true,
  marked: true,
  claims_pdfua: null,
  creator: "Writer",
  producer: "LibreOffice 7.6",
  pages: 3,
  coverage: { tagged: 26, artifact: 5, untagged: 10, tagged_percent: 63.4, artifact_percent: 12.2, untagged_percent: 24.4 },
  elements: 4,
  types: { H1: 1, P: 1, Figure: 1, Document: 1 },
  headings: 1,
  figures: 1,
  figures_without_alt: 1,
  tables: 0,
  lists: 0,
  custom_types: ["MyHeading"],
  truncated: false,
  ua1_failed: { "7.3-1": "Figure tags shall include an alternative representation or replacement text" },
};

test("an already-tagged original shows what its tags cover and asks what to do with them", async ({ page }) => {
  existingTags = TAGGED;
  const elements: Element[] = [...REVIEWED.elements.slice(0, 2), { type: "Figure", page: 1, bbox: [300, 300, 400, 400], alt: "" }];
  const saved = await mockApi(page, { ...REVIEWED, elements, tags_choice: null });
  await openReview(page);
  const card = page.getByRole("region", { name: /^Existing tags/ });
  await expect(card.getByText("of the text is tagged")).toContainText("63.4%");
  await expect(card.getByText("Neither (a screen reader may skip it): 24.4%")).toBeVisible();
  await expect(card.getByText("Made with Writer · PDF by LibreOffice 7.6")).toBeVisible();
  await expect(card.getByText("4 tags: 1 heading, 0 tables, 0 lists, 1 figure (1 without alt text).")).toBeVisible();
  await expect(card.getByText("Fails 1 PDF/UA-1 rule")).toBeVisible();

  const panel = page.getByRole("region", { name: "Export and checks" });
  await expect(panel.getByText("Before export: 2 decisions open")).toBeVisible();
  await expect(panel.getByText("what to do with the existing tags")).toBeVisible();
  await panel.getByRole("button", { name: "Go to the existing tags" }).click();
  await expect(card.getByRole("radio", { name: /^Tag it again/ })).toBeFocused();
  await expectNoAxeViolations(page);

  // Keeping the original's tags: the elements are not written, so the figure is no decision.
  await card.getByRole("radio", { name: /^Keep the existing tags/ }).check();
  await expect(card.getByRole("note")).toContainText("not used in the export");
  await expect(panel.getByText("No open decisions")).toBeVisible();
  await expect(panel.getByRole("button", { name: "Export with the existing tags" })).toBeVisible();
  await expectNoAxeViolations(page);
  await page.keyboard.press("Control+s");
  await expect(page.getByRole("status").filter({ hasText: "Review saved." })).toBeVisible();
  expect(saved.at(-1)!).toMatchObject({ tags_choice: "keep", edits: ["existing tags kept"] });
});

test("repairing starts the review from the original's own tags; tagging again swaps back", async ({ page }) => {
  existingTags = TAGGED;
  tagsProposal = {
    elements: [
      { type: "H", level: 1, page: 1, bbox: [72, 716, 180, 733], text: "Annual report" },
      { type: "P", page: 1, bbox: [72, 688, 155, 698], text: "Tagged text here" },
      {
        type: "P", page: 1, bbox: [72, 655, 140, 670], text: "Loose words",
        review: [{ code: "not-in-original-tags", level: "decide", message: "The original's tags leave this text out, so a screen reader skips it." }],
      },
    ],
    artifacts: [],
    notes: ["1 tag had no content on the pages and was left out."],
  };
  const saved = await mockApi(page, { ...REVIEWED, tags_choice: null, elements_from: "detected" });
  await openReview(page);
  const card = page.getByRole("region", { name: /^Existing tags/ });
  await expect(card.getByText("1 tag had no content on the pages and was left out.")).toBeVisible();
  await card.getByRole("radio", { name: /^Repair the existing tags/ }).click(); // checked once loaded
  await expect(card.getByRole("radio", { name: /^Repair the existing tags/ })).toBeChecked();
  const order = page.getByRole("list", { name: "Reading order elements" });
  await expect(order.getByText("Loose words")).toBeVisible();
  const panel = page.getByRole("region", { name: "Export and checks" });
  await expect(panel.getByText("1 element the detector asks you to decide on")).toBeVisible();
  await expectNoAxeViolations(page);
  await page.keyboard.press("Control+s");
  await expect(page.getByRole("status").filter({ hasText: "Review saved." })).toBeVisible();
  expect(saved.at(-1)!).toMatchObject({ tags_choice: "repair", elements_from: "tags", edits: ["review started from the existing tags"] });
  expect(saved.at(-1)!.elements.map((e) => e.text)).toEqual(["Annual report", "Tagged text here", "Loose words"]);

  // Tagging again swaps the layout model's elements back in.
  await card.getByRole("radio", { name: /^Tag it again/ }).click();
  await expect(order.getByText("Loose words")).toHaveCount(0);
  await expect(card.getByRole("radio", { name: /^Tag it again/ })).toBeChecked();
});

const unreadableFormula = (y: number): Element => ({
  type: "P", page: 1, bbox: [100, y, 300, y + 30], text: "\ufffd\ufffd\ufffd",
  review: [{ code: "formula-unreadable", level: "decide", message: "Math whose characters don't read as text." }],
});

test("unreadable formulas can all be read by the model at once, marked as not checked", async ({ page }) => {
  const elements = [...REVIEWED.elements.slice(0, 2), unreadableFormula(300), unreadableFormula(250)];
  const saved = await mockApi(page, { ...REVIEWED, elements });
  await openReview(page);
  const card = page.getByRole("region", { name: /^Unreadable formulas/ });
  await expect(card.getByText("2 formulas (page 1) have characters that don't read as text")).toBeVisible();
  const panel = page.getByRole("region", { name: "Export and checks" });
  await expect(panel.getByText("2 elements the detector asks you to decide on")).toBeVisible();
  await expectNoAxeViolations(page);

  await card.getByRole("radio", { name: /^Read them all with the model/ }).check();
  await expect(card.getByText("Read 2 of 2")).toBeVisible();
  await expect(card.getByRole("status")).toHaveText("2 formulas updated. Undo takes them back.");
  await expect(card.getByText("2 read by the model and not checked yet.", { exact: false })).toBeVisible();
  await expect(panel.getByText("No open decisions")).toBeVisible();
  expect(formulaBoxes.map((b) => b.bbox)).toEqual([[100, 300, 300, 330], [100, 250, 300, 280]]);
  expect(formulaReaders).toEqual(["local"]); // no AI provider is on: no choice offered
  await expect(card.getByRole("group", { name: "Which model reads them?" })).toHaveCount(0);
  await expectNoAxeViolations(page);

  await page.keyboard.press("Control+s");
  await expect(page.getByRole("status").filter({ hasText: "Review saved." })).toBeVisible();
  const last = saved.at(-1)!;
  expect(last.formulas_choice).toBe("model");
  expect(last.elements.slice(2).map((e) => [e.type, e.alt, e.review?.map((f) => f.code)])).toEqual([
    ["Figure", "x_{1}^{2}", ["formula-model-read"]],
    ["Figure", "x_{2}^{2}", ["formula-model-read"]],
  ]);
});

test("unreadable formulas can all be left out as decoration, and undo brings them back", async ({ page }) => {
  const elements = [...REVIEWED.elements.slice(0, 2), unreadableFormula(300), unreadableFormula(250)];
  await mockApi(page, { ...REVIEWED, elements });
  await openReview(page);
  const card = page.getByRole("region", { name: /^Unreadable formulas/ });
  await card.getByRole("radio", { name: /^Leave them out/ }).check();
  await expect(card.getByText("2 left out as decoration.", { exact: false })).toBeVisible();
  await expect(page.getByRole("list", { name: "Reading order elements" }).getByRole("listitem")).toHaveCount(2);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(page.getByRole("list", { name: "Reading order elements" }).getByRole("listitem")).toHaveCount(4);
  await expect(card.getByRole("radio", { name: /^Leave them out/ })).not.toBeChecked();
});

test("bookmarks come from the headings; an original's own are kept unless the reviewer replaces them", async ({ page }) => {
  const saved = await mockApi(page);
  await openReview(page);
  const panel = page.getByRole("region", { name: "Export and checks" });
  await expect(panel.getByText("Bookmarks: 3 bookmarks from the headings.")).toBeVisible();
  await expect(panel.getByRole("radio")).toHaveCount(0);

  originalBookmarks = 12;
  await page.reload();
  await expect(page.getByRole("heading", { name: "Page 1 of 3" })).toBeVisible();
  const choice = page.getByRole("group", { name: "The original has 12 bookmarks" });
  await expect(choice.getByRole("radio", { name: "Keep them" })).toBeChecked();
  await choice.getByRole("radio", { name: "Replace them with 3 bookmarks from the headings" }).check();
  await page.keyboard.press("Control+s");
  await expect(page.getByRole("status").filter({ hasText: "Review saved." })).toBeVisible();
  expect(saved.at(-1)?.bookmarks).toBe("headings");
  expect(saved.at(-1)?.edits).toEqual(["bookmarks: built from the headings"]);
  expect(await new AxeBuilder({ page }).include(".bookmarks-choice").analyze().then((r) => r.violations)).toEqual([]);
});

test("an untagged original has no existing-tags card", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await expect(page.getByRole("region", { name: /^Existing tags/ })).toHaveCount(0);
});

test("export asks before exporting with open decisions", async ({ page }) => {
  const elements: Element[] = [
    ...REVIEWED.elements.slice(0, 2),
    { type: "Figure", page: 1, bbox: [300, 300, 400, 400], alt: "" },
  ];
  let exports = 0;
  page.on("request", (r) => {
    if (r.method() === "POST" && r.url().endsWith("/export")) exports++;
  });
  await mockApi(page, { ...REVIEWED, elements });
  await openReview(page);
  const panel = page.getByRole("region", { name: "Export and checks" });
  await expect(panel.getByText("Before export: 1 decision open")).toBeVisible();
  await expect(panel.getByText("1 figure without alt text")).toBeVisible();

  // First click asks; "Review first" (focused) selects the figure and exports nothing.
  await panel.getByRole("button", { name: "Export tagged PDF" }).click();
  await expect(panel.getByText("1 decision is still open. Export anyway?")).toBeVisible();
  await expect(panel.getByRole("button", { name: "Review first" })).toBeFocused();
  await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze().then((r) =>
    expect(r.violations.map((v) => v.id)).toEqual([]),
  );
  await page.keyboard.press("Enter");
  await expect(page.getByText("#3 · Figure · p1")).toBeVisible();
  expect(exports).toBe(0);

  // Adding alt text closes the decision; export then runs without asking.
  await page.getByRole("textbox", { name: /alt/i }).fill("A diagram of the layout");
  await page.getByRole("textbox", { name: /alt/i }).blur();
  await expect(panel.getByText("No open decisions")).toBeVisible();
  await panel.getByRole("button", { name: "Export tagged PDF" }).click();
  await expect(panel.getByText("Machine checks passed")).toBeVisible();
  expect(exports).toBe(1);
});

test("export anyway still exports", async ({ page }) => {
  const elements: Element[] = [...REVIEWED.elements.slice(0, 2), { type: "Figure", page: 1, bbox: [300, 300, 400, 400] }];
  await mockApi(page, { ...REVIEWED, elements });
  await openReview(page);
  const panel = page.getByRole("region", { name: "Export and checks" });
  // The top-bar button asks too, and moves focus to the question.
  await page.getByRole("button", { name: "Export PDF", exact: true }).click();
  await expect(panel.getByRole("button", { name: "Review first" })).toBeFocused();
  await panel.getByRole("button", { name: "Export anyway" }).click();
  await expect(panel.getByText("Machine checks passed")).toBeVisible();
});

test("table and text over the same words: the reviewer keeps one reading", async ({ page }) => {
  const table: Element = {
    type: "Table",
    page: 1,
    bbox: [100, 100, 400, 300],
    rows: 2,
    cols: 2,
    cells: [
      { row: 0, col: 0, row_span: 1, col_span: 1, bbox: [100, 200, 250, 300], header: "column", text: "Name" },
      { row: 0, col: 1, row_span: 1, col_span: 1, bbox: [250, 200, 400, 300], header: "column", text: "Born" },
      { row: 1, col: 0, row_span: 1, col_span: 1, bbox: [100, 100, 250, 200], header: null, text: "Ada" },
      { row: 1, col: 1, row_span: 1, col_span: 1, bbox: [250, 100, 400, 200], header: null, text: "1815" },
    ],
  };
  const elements: Element[] = [
    REVIEWED.elements[0],
    table,
    { type: "P", page: 1, bbox: [110, 220, 390, 290], text: "Name Born" },
    { type: "P", page: 1, bbox: [110, 120, 390, 190], text: "Ada 1815" },
  ];
  const saved = await mockApi(page, { ...REVIEWED, elements, artifacts: [] });
  await openReview(page);
  const panel = page.getByRole("region", { name: "Export and checks" });
  await expect(panel.getByText("1 table whose text is also tagged as text")).toBeVisible();

  await page.getByRole("button", { name: /^#3 P, reading order 3/ }).click();
  const choice = page.getByRole("group", { name: "Two readings of the same text" });
  await expect(choice).toBeVisible();
  await expect(page.getByRole("region", { name: "Element inspector" }).getByText(/Its text is also inside table #2/)).toBeVisible();
  const axe = await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(axe.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(" ")} ${n.any[0]?.message ?? ""}`))).toEqual([]);

  await choice.getByRole("button", { name: "Keep the table" }).click();
  await expect(page.getByText("#2 · Table · p1")).toBeVisible();
  await expect(panel.getByText("No open decisions")).toBeVisible();
  await page.getByRole("button", { name: /^Undo:/ }).click();

  await page.getByRole("button", { name: /^#4 P, reading order 4/ }).click();
  await choice.getByRole("button", { name: "Keep the text" }).click();
  await expect(page.getByText("#3 · P · p1")).toBeVisible();
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.elements.map((e) => e.type)).toEqual([REVIEWED.elements[0].type, "P", "P"]);
  expect(saved.at(-1)!.edits).toEqual(["overlap on page 1: kept #4 P, removed #2 Table"]);
});

test("table headers are set by pattern, previewed as a real table and saved", async ({ page }) => {
  const cell = (row: number, col: number, text: string) => ({
    row, col, row_span: 1, col_span: 1, bbox: [100 + col * 150, 250 - row * 50, 250 + col * 150, 300 - row * 50] as [number, number, number, number],
    header: null, text,
  });
  const table: Element = {
    type: "Table", page: 1, bbox: [100, 150, 400, 300], rows: 3, cols: 2,
    cells: [cell(0, 0, "Name"), cell(0, 1, "Born"), cell(1, 0, "Ada"), cell(1, 1, "1815"), cell(2, 0, "Alan"), cell(2, 1, "1912")],
    review: [{ code: "table-no-headers", level: "decide", message: "No header cells were detected." }],
  };
  const saved = await mockApi(page, { ...REVIEWED, elements: [REVIEWED.elements[0], table], artifacts: [] });
  await openReview(page);
  const exportPanel = page.getByRole("region", { name: "Export and checks" });
  await expect(exportPanel.getByText("1 table without header cells")).toBeVisible();

  await page.getByRole("button", { name: /^#2 Table, reading order 2/ }).click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  const rowsGroup = inspector.getByRole("group", { name: "Header rows at the top" });
  await expect(rowsGroup.getByRole("button", { name: "0" })).toHaveAttribute("aria-pressed", "true");
  await rowsGroup.getByRole("button", { name: "1" }).click();
  await expect(rowsGroup.getByRole("button", { name: "1" })).toHaveAttribute("aria-pressed", "true");

  const preview = inspector.getByRole("table", { name: "Preview" });
  await expect(preview.getByRole("columnheader")).toHaveText(["Name", "Born"]);
  await expect(preview.getByRole("cell")).toHaveText(["Ada", "1815", "Alan", "1912"]);
  await expect(exportPanel.getByText("No open decisions")).toBeVisible();
  const axe = await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(axe.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(" ")}`))).toEqual([]);

  await inspector.getByRole("group", { name: "Header columns at the left" }).getByRole("button", { name: "1" }).click();
  await expect(preview.getByRole("rowheader")).toHaveText(["Ada", "Alan"]);
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  const t = saved.at(-1)!.elements[1];
  expect(t.cells!.map((c) => c.header)).toEqual(["column", "column", "row", null, "row", null]);
  expect(t.review).toBeUndefined();
  expect(saved.at(-1)!.edits).toEqual([
    "#2 Table headers: 1 header row, 0 header columns",
    "#2 Table headers: 1 header row, 1 header column",
  ]);
});

test("the reviewer marks elements as checked, one by one or by page", async ({ page }) => {
  const elements: Element[] = [
    { type: "H", level: 1, page: 1, bbox: [72, 700, 500, 730], text: "Title" },
    { type: "H", level: 3, page: 1, bbox: [72, 650, 500, 680], text: "Skipped level" },
    { type: "P", page: 1, bbox: [72, 500, 500, 640], text: "Body" },
    { type: "P", page: 1, bbox: [72, 400, 500, 480], text: "More" },
  ];
  const saved = await mockApi(page, { ...REVIEWED, elements, artifacts: [] });
  await openReview(page);
  const order = page.getByRole("region", { name: "Reading order" });
  await expect(order.getByText("Checked 0 / 4")).toBeVisible();
  await expect(order.getByRole("button", { name: /^Needs review/ })).toContainText("1");

  // Checking the skipped heading answers its "check" note.
  await page.getByRole("button", { name: /^#2 H3, reading order 2/ }).click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  await inspector.getByRole("button", { name: "Mark as checked" }).click();
  await expect(inspector.getByRole("button", { name: "Checked" })).toHaveAttribute("aria-pressed", "true");
  await expect(order.getByRole("button", { name: /^Needs review/ })).toContainText("0");
  await expect(page.getByRole("button", { name: /^#2 H3, reading order 2.*; checked$/ })).toBeVisible();

  // "Check and go to next" on an already-checked element just moves on to the next unchecked one.
  await inspector.getByRole("button", { name: "Check and go to next" }).click();
  await expect(page.getByText("#3 · P · p1")).toBeVisible();
  const axe = await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(axe.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(" ")}`))).toEqual([]);

  // The rest of the page in one step.
  await order.getByRole("button", { name: /^Page 1/ }).click();
  await order.getByRole("button", { name: "Check all 3 on page 1" }).click();
  await expect(order.getByText("Checked 4 / 4")).toBeVisible();
  await expect(page.getByRole("region", { name: "Export and checks" }).getByText("Elements checked by you: 4 of 4")).toBeVisible();

  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.elements.map((e) => e.confirmed)).toEqual([true, true, true, true]);
  expect(saved.at(-1)!.edits).toEqual(["#2 H3 checked", "page 1: 3 elements checked"]);
});

test("list items are joined, a missed item is added, and a false list becomes paragraphs", async ({ page }) => {
  const list: Element = {
    type: "L", page: 1, bbox: [100, 400, 450, 560],
    items: [
      { bbox: [100, 530, 450, 560], text: "• Bring a pen" },
      { bbox: [118, 505, 400, 528], text: "and paper" },
      { bbox: [100, 400, 450, 500], text: "• Arrive early" },
    ],
  };
  const extra: Element = { type: "P", page: 1, bbox: [100, 350, 450, 395], text: "• Bring water" };
  const saved = await mockApi(page, { ...REVIEWED, elements: [REVIEWED.elements[0], list, extra], artifacts: [] });
  await openReview(page);
  const inspector = page.getByRole("region", { name: "Element inspector" });

  await page.getByRole("button", { name: /^#3 P, reading order 3/ }).click();
  await inspector.getByRole("button", { name: "Add to the list above" }).click();
  const items = inspector.getByRole("list", { name: "List items" }).getByRole("listitem");
  await expect(items).toHaveCount(4);

  await inspector.getByRole("button", { name: "Join with next: item 1 with item 2" }).click();
  await expect(items).toHaveCount(3);
  await expect(items.first()).toContainText("• Bring a pen and paper");
  const axe = await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(axe.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(" ")}`))).toEqual([]);

  await inspector.getByRole("button", { name: "Not a list: make 3 paragraphs" }).click();
  await expect(page.getByRole("button", { name: /^#4 P, reading order 4/ })).toBeVisible();
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.elements.map((e) => e.type)).toEqual([REVIEWED.elements[0].type, "P", "P", "P"]);
  expect(saved.at(-1)!.elements[1].bbox).toEqual([100, 505, 450, 560]);
  expect(saved.at(-1)!.edits).toEqual([
    "#3 P added to #2 L as item 4",
    "#2 L items 1 and 2 merged",
    "#2 L turned into 3 paragraphs",
  ]);
});

test("list items are indented into a nested list and back, by keyboard", async ({ page }) => {
  const list: Element = {
    type: "L", page: 1, bbox: [100, 400, 450, 560],
    items: [
      { bbox: [100, 530, 450, 560], text: "1. Two essays" },
      { bbox: [100, 505, 450, 528], text: "a. A short analysis" },
      { bbox: [100, 480, 450, 503], text: "b. A research essay" },
      { bbox: [100, 400, 450, 478], text: "2. A final exam" },
    ],
  };
  const saved = await mockApi(page, { ...REVIEWED, elements: [REVIEWED.elements[0], list], artifacts: [] });
  await openReview(page);
  const inspector = page.getByRole("region", { name: "Element inspector" });
  await page.getByRole("button", { name: /^#2 L, reading order 2/ }).click();
  const items = inspector.getByRole("list", { name: "List items" }).getByRole("listitem");

  await expect(inspector.getByRole("button", { name: "Indent item 1" })).toBeDisabled();
  await inspector.getByRole("button", { name: "Indent item 2" }).focus();
  await page.keyboard.press("Enter");
  await inspector.getByRole("button", { name: "Indent item 3" }).focus();
  await page.keyboard.press("Enter");
  await expect(items.nth(1)).toContainText("in item 1: a. A short analysis");
  await expect(items.nth(2)).toContainText("in item 1: b. A research essay");
  await expect(inspector.getByRole("button", { name: "Indent item 2" })).toBeDisabled(); // already one deeper than item 1
  const axe = await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(axe.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(" ")}`))).toEqual([]);

  await inspector.getByRole("button", { name: "Outdent item 3" }).click();
  await expect(items.nth(2)).not.toContainText("in item");
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.elements[1].items!.map((it) => it.level ?? 0)).toEqual([0, 1, 0, 0]);
  expect(saved.at(-1)!.edits).toEqual([
    "#2 L item 2 indented to level 2",
    "#2 L item 3 indented to level 2",
    "#2 L item 3 outdented to level 1",
  ]);
});

test("a paragraph is read inside the list item above it, and the list goes on after it", async ({ page }) => {
  const step1: Element = { type: "L", page: 1, bbox: [100, 520, 450, 560], items: [{ bbox: [100, 530, 450, 560], text: "1. Fill in the form" }] };
  const more: Element = { type: "P", page: 1, bbox: [118, 470, 450, 515], text: "Use black ink." };
  const step2: Element = { type: "L", page: 1, bbox: [100, 400, 450, 460], items: [{ bbox: [100, 430, 450, 460], text: "2. Sign it" }] };
  const saved = await mockApi(page, { ...REVIEWED, elements: [REVIEWED.elements[0], step1, more, step2], artifacts: [] });
  await openReview(page);
  const inspector = page.getByRole("region", { name: "Element inspector" });

  await page.getByRole("button", { name: /^#4 L, reading order 4/ }).click();
  await expect(inspector.getByText(/Goes on from list/)).toHaveCount(0); // a plain paragraph is between
  await page.getByRole("button", { name: /^#3 P, reading order 3/ }).click();
  await expect(inspector.getByText("Part of the list item above?")).toBeVisible();
  await inspector.getByRole("button", { name: "Read as part of item 1 of list #2" }).click();
  await expect(inspector.getByText("Part of item 1 of list #2: read inside that item, after its text.")).toBeVisible();
  await expect(inspector.getByRole("button", { name: "Add to the list above" })).toHaveCount(0);

  await page.getByRole("button", { name: /^#4 L, reading order 4/ }).click();
  await inspector.getByRole("button", { name: "Join with list #2" }).click();
  await expect(inspector.getByText(/Goes on from list #2, past the text in its last item/)).toBeVisible();
  const axe = await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(axe.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(" ")}`))).toEqual([]);

  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.elements[2].in_item).toBe(true);
  expect(saved.at(-1)!.elements[3].continues).toBe(true);
  expect(saved.at(-1)!.edits).toEqual([
    "#3 P read as part of item 1 of #2 L",
    "#4 L joined to #2 L, past the text in its last item",
  ]);
});

/** Screen position of a point given in contract space (points, origin bottom-left) on the shown page. */
async function screenPoint(page: Page, x: number, y: number) {
  return page.locator("svg.overlay").evaluate(
    (svg, [px, py]) => {
      const r = svg.getBoundingClientRect();
      const [, , w, h] = svg.getAttribute("viewBox")!.split(" ").map(Number);
      return { x: r.left + (px / w) * r.width, y: r.top + ((h - py) / h) * r.height };
    },
    [x, y] as const,
  );
}

test("boxes are drawn, dragged and typed, and take the text they cover", async ({ page }) => {
  const saved = await mockApi(page);
  await openReview(page);
  const inspector = page.getByRole("region", { name: "Element inspector" });

  // Draw a box over empty space at the bottom of page 1: no text under it, so a figure.
  await page.getByRole("button", { name: "Add box" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Drag on the page" })).toBeVisible();
  const a = await screenPoint(page, 100, 300);
  const b = await screenPoint(page, 300, 150);
  await page.mouse.move(a.x, a.y);
  await page.mouse.down();
  await page.mouse.move((a.x + b.x) / 2, (a.y + b.y) / 2);
  await page.mouse.move(b.x, b.y);
  await page.mouse.up();
  await expect(page.getByRole("button", { name: /^#4 Figure, reading order 4/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Add box", pressed: false })).toBeVisible();

  // Drag the bottom-right corner of paragraph #2 up past paragraph 1's last line.
  await page.getByRole("button", { name: /^#2 P, reading order 2/ }).click();
  const corner = page.locator("rect.handle-se");
  const from = await corner.boundingBox();
  const to = await screenPoint(page, 537.89, 640);
  await page.mouse.move(from!.x + from!.width / 2, from!.y + from!.height / 2);
  await page.mouse.down();
  await page.mouse.move(to.x, to.y, { steps: 4 });
  await page.mouse.up();

  // Keyboard: the heading on the rotated page 2, set by its edges.
  await page.getByRole("button", { name: "Next page" }).click();
  await page.getByRole("button", { name: /^#5 H1, reading order 5/ }).click();
  await inspector.getByText("Box position").click();
  const edges = inspector.getByRole("group", { name: /Box edges/ });
  await edges.getByRole("spinbutton", { name: "Right" }).fill("100");
  await edges.getByRole("spinbutton", { name: "Right" }).press("Enter");
  await expect(inspector.getByText("Box position [72, 536, 100, 554]")).toBeVisible();
  await edges.getByRole("spinbutton", { name: "Right" }).fill("220");
  await edges.getByRole("spinbutton", { name: "Right" }).press("Enter");
  await expect(edges.getByRole("spinbutton", { name: "Right" })).toHaveValue("220");
  // And on page 3, whose CropBox is offset: shrink the heading to its first word, then restore it.
  await page.getByRole("button", { name: "Next page" }).click();
  await page.getByRole("button", { name: /^#8 H1, reading order 8/ }).click();
  await inspector.getByText("Box position").click();
  const right = inspector.getByRole("group", { name: /Box edges/ }).getByRole("spinbutton", { name: "Right" });
  await right.fill("215");
  await right.press("Enter");
  await expect(inspector.getByText("Box position [72, 716, 215, 734]")).toBeVisible();
  await page.getByRole("button", { name: /^#8 H1, reading order 8/ }).focus(); // shortcuts stay native in fields

  const axe = await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(axe.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(" ")}`))).toEqual([]);

  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  const els = saved.at(-1)!.elements;
  expect(els[3]).toMatchObject({ type: "Figure", page: 1, alt: "" });
  expect(els[3].bbox.map(Math.round)).toEqual([100, 150, 300, 300]);
  const p = els[1];
  expect(p.bbox[1]).toBeGreaterThan(630);
  expect(p.text).toMatch(/^Paragraph 1\. This paragraph/);
  expect(p.text!.length).toBeLessThan(REVIEWED.elements[1].text!.length);
  expect(els[4]).toMatchObject({ type: "H", bbox: [72, 535.86, 220, 554.36], text: "A rotated page" });
  expect(saved.at(-1)!.edits[0]).toBe("#4 Figure added on page 1 at [100, 150, 300, 300]");
  expect(saved.at(-1)!.edits[1]).toMatch(/^#2 P box changed to /);
  expect(saved.at(-1)!.edits.slice(2)).toEqual([
    "#5 H1 box changed to [72, 535.86, 100, 554.36]",
    "#5 H1 box changed to [72, 535.86, 220, 554.36]",
    "#8 H1 box changed to [72, 715.86, 215, 734.36]",
  ]);
  expect(els[7].text).toBe("An offset page");
});

test("the table grid is fixed by rows, columns and merged cells, reading the page", async ({ page }) => {
  // A grid laid over paragraph 1's lines on page 1, so each cell has real text under it.
  const rowsY = [691.9, 667, 642, 617, 592];
  const cell = (row: number, col: number, extra: Partial<TableCell> = {}): TableCell => ({
    row, col, row_span: 1, col_span: 1,
    bbox: [72 + col * 233, rowsY[row + (extra.row_span ?? 1)], 72 + (col + (extra.col_span ?? 1)) * 233, rowsY[row]],
    header: row === 0 ? "column" : null, text: `r${row}c${col}`, ...extra,
  });
  const table: Element = {
    type: "Table", page: 1, bbox: [72, 592, 538, 692], rows: 4, cols: 2,
    cells: [cell(0, 0, { col_span: 2 }), cell(1, 0), cell(1, 1), cell(2, 0), cell(2, 1), cell(3, 0), cell(3, 1)],
  };
  const saved = await mockApi(page, { ...REVIEWED, elements: [REVIEWED.elements[0], table], artifacts: [] });
  await openReview(page);
  await page.getByRole("button", { name: /^#2 Table, reading order 2/ }).click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  const grid = inspector.getByRole("group", { name: "Fix the grid" });

  // Rows 2 and 3 are one wrapped row.
  await grid.getByRole("combobox", { name: "Row" }).selectOption("2");
  await grid.getByRole("button", { name: "Merge with next row" }).click();
  const preview = inspector.getByRole("table", { name: "Preview" });
  await expect(preview.getByRole("row")).toHaveCount(3);
  await expect(preview.getByRole("row").nth(1).getByRole("cell").first()).toContainText(/\w/);

  // The title spans both columns: split it back.
  await grid.getByRole("button", { name: "Split the merged cell at row 1, column 1" }).click();
  await expect(grid.getByRole("list", { name: "Merged cells" })).toHaveCount(0);

  // Column 2 holds two columns.
  await grid.getByRole("combobox", { name: "Column" }).selectOption("2");
  await grid.getByRole("button", { name: "Split column in two" }).click();
  await expect(preview.getByRole("row").first().getByRole("columnheader")).toHaveCount(3);

  const axe = await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(axe.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(" ")}`))).toEqual([]);

  await page.getByRole("button", { name: /^#2 Table, reading order 2/ }).focus();
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  const t = saved.at(-1)!.elements[1];
  expect([t.rows, t.cols]).toEqual([3, 3]);
  expect(t.cells!.map((c) => [c.row, c.col, c.row_span, c.col_span])).toEqual([
    [0, 0, 1, 1], [0, 1, 1, 1], [0, 2, 1, 1],
    [1, 0, 1, 1], [1, 1, 1, 1], [1, 2, 1, 1],
    [2, 0, 1, 1], [2, 1, 1, 1], [2, 2, 1, 1],
  ]);
  // Cells an edit touched read the page under their new box (paragraph 1's words); the one cell
  // no edit touched (old row 4, column 1) keeps its text.
  expect(t.cells!.filter((c) => /^r\dc\d$/.test(c.text)).map((c) => [c.row, c.col, c.text])).toEqual([[2, 0, "r3c0"]]);
  expect(t.cells!.map((c) => c.text).join(" ")).toMatch(/Paragraph 1/);
  expect(saved.at(-1)!.edits).toEqual([
    "#2 Table rows 2 and 3 merged: now 3×2",
    "#2 Table merged cell at row 1, column 1 split: now 3×2",
    "#2 Table column 2 split in two: now 3×3",
  ]);
});

test("unreadable math becomes a described figure, and a figure can become text again", async ({ page }) => {
  const elements: Element[] = [
    REVIEWED.elements[0],
    {
      ...REVIEWED.elements[1],
      text: "� aJ T 4� (1.1)",
      review: [{ code: "formula-unreadable", level: "decide", message: "Math whose characters don't read as text. Change its tag to Formula and describe it." }],
    },
  ];
  const saved = await mockApi(page, { ...REVIEWED, elements, artifacts: [] });
  await openReview(page);
  await page.getByRole("button", { name: /^#2 P, reading order 2/ }).click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  await expect(inspector.getByText("Math whose characters don't read as text")).toBeVisible();

  const tags = inspector.getByRole("group", { name: "Tag" });
  await tags.getByRole("button", { name: "Figure, described by alt text" }).click();
  await expect(tags.getByRole("button", { name: "Figure, described by alt text" })).toHaveAttribute("aria-pressed", "true");
  await expect(inspector.getByText("Math whose characters don't read as text")).toHaveCount(0);
  await inspector.getByLabel("Alternative text").fill("A paragraph, described");
  await inspector.getByLabel("Alternative text").blur();
  const axe = await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(axe.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(" ")}`))).toEqual([]);

  // Back to text: the paragraph takes the words under its box on the page.
  await tags.getByRole("button", { name: "P, paragraph" }).click();
  await page.getByRole("button", { name: /^#2 P, reading order 2/ }).focus();
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  const p = saved.at(-1)!.elements[1];
  expect(p.type).toBe("P");
  expect(p.alt).toBeUndefined();
  expect(p.review).toBeUndefined();
  expect(p.text).toMatch(/^Paragraph 1\. This paragraph is long enough to wrap/);
  expect(saved.at(-1)!.edits).toEqual(["#2 P retagged as Figure", "#2 Figure alt text set", "#2 Figure retagged as P"]);
});

test("a caption, a note and a quote are tagged as what they are", async ({ page }) => {
  const saved = await mockApi(page);
  await openReview(page);
  await page.getByRole("button", { name: /^#2 P, reading order 2/ }).click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  const tags = inspector.getByRole("group", { name: "Tag" });
  await tags.getByRole("button", { name: "Quote, quoted paragraph" }).click();
  await expect(inspector.getByText("exported as one quotation")).toBeVisible();
  await tags.getByRole("button", { name: "Caption, of a table or figure" }).click();
  await expect(tags.getByRole("button", { name: "Caption, of a table or figure" })).toHaveAttribute("aria-pressed", "true");
  // The pointer is still on it: the label stays readable.
  await expect(tags.getByRole("button", { name: "Caption, of a table or figure" })).toHaveCSS("color", "rgb(245, 239, 230)");
  await expect(inspector.getByText("Read on its own, where it is in the reading order.")).toBeVisible();
  await expectNoAxeViolations(page);
  await tags.getByRole("button", { name: "Note, footnote or endnote" }).click();
  await page.getByRole("button", { name: /^#2 Note, reading order 2/ }).focus();
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.elements[1]).toMatchObject({ type: "P", role: "Note" });
});

test("a list is made a table of contents, and is read as one", async ({ page }) => {
  const item = (y: number, text: string, level?: number) => ({ bbox: [100, y, 400, y + 12] as Element["bbox"], text, ...(level ? { level } : {}) });
  const list: Element = { type: "L", page: 1, bbox: [100, 560, 400, 612], items: [item(600, "1 Light 1"), item(580, "1.1 Waves 2", 1), item(560, "2 Sound 3")] };
  const saved = await mockApi(page, { ...REVIEWED, elements: [REVIEWED.elements[0], list], artifacts: [] });
  await openReview(page);
  await page.getByRole("button", { name: /^#2 L, reading order 2/ }).click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  await inspector.getByRole("button", { name: "This is a table of contents" }).click();
  await expect(inspector.getByText("Table of contents: 3 entries")).toBeVisible();
  await expectNoAxeViolations(page);
  await page.getByRole("button", { name: "Read as text" }).click();
  const text = page.getByRole("list", { name: "What a screen reader says" });
  await expect(text.getByText("table of contents with 2 entries", { exact: true })).toBeVisible();
  await expect(text.getByText("list with 1 entry", { exact: true })).toBeVisible();
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.elements[1]).toMatchObject({ type: "L", role: "TOC" });
});

test("a passage in another language is found, corrected and read with its voice", async ({ page }) => {
  const flag = { code: "lang-guessed", level: "confirm" as const, message: "Reads as French. A screen reader is told to pronounce it that way, not in the document's language. Check that it is right." };
  const elements = REVIEWED.elements.map((e, i) => (i === 1 ? { ...e, text: "Le comité s'est réuni mardi.", lang: "fr", review: [flag] } : e));
  const saved = await mockApi(page, { ...REVIEWED, elements });
  await openReview(page);
  await page.getByRole("combobox", { name: /type/i }).first().selectOption({ label: "In French (1)" });
  await page.getByRole("button", { name: /^#2 P, reading order 2/ }).click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  await expect(inspector.getByText("Reads as French")).toBeVisible();
  const language = inspector.getByRole("combobox", { name: "Language" });
  await expect(language).toHaveValue("fr");
  await expectNoAxeViolations(page);
  await language.selectOption({ label: "Another, by its tag…" });
  const tag = inspector.getByRole("textbox", { name: "Language tag" });
  await expect(tag).toBeFocused();
  await tag.fill("fr CA");
  await expect(inspector.getByRole("button", { name: "Set", exact: true })).toBeDisabled();
  await tag.fill("fr-CA");
  await expectNoAxeViolations(page);
  await tag.press("Enter");
  await expect(language).toHaveValue("fr-CA");
  await expect(inspector.getByText("Reads as French")).toHaveCount(0);
  await page.getByRole("button", { name: "Read as text" }).click();
  const text = page.getByRole("list", { name: "What a screen reader says" });
  await expect(text.locator('[lang="fr-CA"]')).toContainText("Le comité s'est réuni mardi.");
  await expectNoAxeViolations(page);
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.elements[1]).toMatchObject({ lang: "fr-CA" });
  expect(saved.at(-1)!.edits).toEqual(["#2 P marked as French (Canada)"]);
});

test("the text of a scan is compared line by line, corrected and marked, by keyboard", async ({ page }) => {
  const first = REVIEWED.elements[1];
  const [x0, , x1, y1] = first.bbox;
  const line = (k: number, text: string, over = {}) => ({ page: 1, bbox: [x0, y1 - 14 * (k + 1), x1, y1 - 14 * k - 2] as Element["bbox"], text, score: 0.99, ...over });
  const recognised = [line(0, "The committee metin June."), line(1, "It agreed ona plan.", { other: "It agreed on a plan." }), { ...line(0, "Page two"), page: 2 }];
  const elements = REVIEWED.elements.map((e, i) => (i === 1 ? { ...e, text: "The committee metin June. It agreed ona plan." } : e));
  const saved = await mockApi(page, { ...REVIEWED, elements, recognised });
  await openReview(page);
  await expect(page.getByText("the text of 2 scanned pages: read by a model")).toBeVisible();
  await page.getByRole("button", { name: /^#2 P, reading order 2/ }).click();
  await page.getByRole("button", { name: "Correct the text of this scan" }).click();
  const list = page.getByRole("list", { name: "Lines read on page 1" });
  await expect(list.getByRole("listitem")).toHaveCount(2);
  await expect(list.getByText("Read a second time as:")).toHaveCount(1);
  await expectNoAxeViolations(page);

  await page.getByRole("textbox", { name: "Text of line 1" }).fill("The committee met in June.");
  await page.keyboard.press("Enter"); // right, and on to the next line
  await expect(page.getByRole("textbox", { name: "Text of line 2" })).toBeFocused();
  await expect(page.getByText("1 of 2 compared")).toBeVisible();
  await page.getByRole("button", { name: "Use this for line 2" }).click();
  await expect(page.getByRole("textbox", { name: "Text of line 2" })).toHaveValue("It agreed on a plan.");
  await page.getByRole("button", { name: "Line 2 is right" }).click();
  await expect(page.getByText("Every line on this page is compared")).toBeVisible();
  await expect(page.locator(".page-text")).toHaveText("The committee met in June. It agreed on a plan.");
  await expectNoAxeViolations(page);

  await page.getByRole("button", { name: "Go to page 2" }).click();
  await page.getByRole("button", { name: "I compared them all" }).click();
  await expect(page.getByText("the text of 2 scanned pages")).toHaveCount(0);
  await page.getByRole("button", { name: "Back to page" }).click();
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.recognised).toMatchObject([
    { text: "The committee met in June.", read: "The committee metin June.", checked: true },
    { text: "It agreed on a plan.", read: "It agreed ona plan.", checked: true },
    { text: "Page two", checked: true },
  ]);
});

test("several elements get a language at once", async ({ page }) => {
  const saved = await mockApi(page);
  await openReview(page);
  await page.getByRole("button", { name: "Select several" }).click();
  await page.getByRole("button", { name: /^Select all/ }).click();
  const bar = page.getByRole("group", { name: "Selected elements" });
  await bar.getByRole("combobox", { name: "New language" }).selectOption("de");
  await expectNoAxeViolations(page);
  await bar.getByRole("button", { name: "Set language" }).click();
  await expect(page.getByText(/marked as German\. Undo takes it back/)).toBeVisible();
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.elements.every((e) => e.lang === "de")).toBe(true);
});

test("a formula suggestion is checked against the page, corrected, accepted and used as alt text", async ({ page }) => {
  const elements: Element[] = [
    REVIEWED.elements[0],
    {
      ...REVIEWED.elements[1],
      text: "\uFFFD = mc\uFFFD",
      review: [{ code: "formula-unreadable", level: "decide", message: "Math whose characters don't read as text. Change its tag to Formula and describe it." }],
    },
  ];
  const saved = await mockApi(page, { ...REVIEWED, elements, artifacts: [] });
  await openReview(page);
  await page.getByRole("button", { name: /^#2 P, reading order 2/ }).click();
  const inspector = page.getByRole("region", { name: "Element inspector" });

  await inspector.getByRole("button", { name: "Suggest LaTeX" }).click();
  await expect(inspector.getByRole("img", { name: "The formula as printed on the page" })).toBeVisible();
  const rendered = inspector.getByRole("group", { name: "Your LaTeX, rendered" });
  await expect(rendered.locator(".katex")).toBeVisible();
  expect(formulaRequests).toEqual([{ page: elements[1].page, bbox: elements[1].bbox, reader: "local" }]);
  // Nothing is stored until the reviewer accepts.
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved).toHaveLength(0);

  const field = inspector.getByLabel("LaTeX", { exact: true });
  await field.fill("E = mc^{2");
  await expect(inspector.getByTestId("formula-problem")).toBeVisible();
  await field.fill("E = mc^{2}");
  await expect(rendered.locator(".katex")).toBeVisible();
  const axe = await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(axe.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(" ")}`))).toEqual([]);
  await inspector.getByRole("button", { name: "Accept LaTeX" }).click();
  await expect(inspector.getByText("LaTeX accepted")).toBeVisible();
  await expect(inspector.getByRole("group", { name: "Accepted formula, rendered" }).locator(".katex")).toBeVisible();

  // Read aloud only as a described figure.
  await inspector.getByRole("group", { name: "Tag" }).getByRole("button", { name: "Figure, described by alt text" }).click();
  await inspector.getByRole("button", { name: "Use as alt text" }).click();
  await expect(inspector.getByLabel("Alternative text")).toHaveValue("E = mc^{2}");

  await page.getByRole("button", { name: /^#2 Figure, reading order 2/ }).focus();
  await page.keyboard.press("Control+s");
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  expect(saved.at(-1)!.elements[1]).toMatchObject({ type: "Figure", latex: "E = mc^{2}", alt: "E = mc^{2}" });
  expect(saved.at(-1)!.edits).toEqual([
    "#2 P formula LaTeX set",
    "#2 P retagged as Figure",
    "#2 Figure alt text set",
  ]);
});

test("an empty header cell gets the header it stands for, or becomes a data cell", async ({ page }) => {
  const cell = (row: number, col: number, header: TableCell["header"], text: string): TableCell => ({
    row, col, row_span: 1, col_span: 1, bbox: [72 + col * 155, 667 - row * 25, 227 + col * 155, 692 - row * 25], header, text,
  });
  const table: Element = {
    type: "Table", page: 1, bbox: [72, 617, 538, 692], rows: 3, cols: 3,
    cells: [
      cell(0, 0, "column", ""), cell(0, 1, "column", "2025"), cell(0, 2, "column", ""),
      cell(1, 0, "row", "Parks"), cell(1, 1, null, "12"), cell(1, 2, null, "note"),
      cell(2, 0, "row", "Pools"), cell(2, 1, null, "3"), cell(2, 2, null, "-"),
    ],
  };
  const saved = await mockApi(page, { ...REVIEWED, elements: [REVIEWED.elements[0], table], artifacts: [] });
  await openReview(page);
  await page.getByRole("button", { name: /^#2 Table, reading order 2/ }).click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  await expect(inspector.getByText(/2 header cells are empty/)).toBeVisible();
  const empty = inspector.getByRole("list", { name: "Empty header cells" });
  await expect(empty.getByText("Heads: Parks, Pools")).toBeVisible();

  const corner = empty.getByRole("textbox", { name: "Row 1, column 1 (column header)" });
  await corner.fill("Program");
  await corner.press("Enter");
  await empty.getByRole("button", { name: "Make it a data cell: row 1, column 3" }).click();
  await expect(inspector.getByText(/header cells? (is|are) empty/)).toHaveCount(0);
  await expect(inspector.getByRole("table", { name: "Preview" }).getByRole("columnheader").first()).toContainText("(Program)");
  await expectNoAxeViolations(page);

  await page.keyboard.press("Control+s");
  await expect(page.getByRole("status").filter({ hasText: "Review saved." })).toBeVisible();
  const cells = saved.at(-1)!.elements[1].cells!;
  expect(cells[0]).toMatchObject({ header: "column", header_text: "Program" });
  expect(cells[2]).toMatchObject({ header: null });
  expect(saved.at(-1)!.edits).toEqual([
    '#2 Table row 1, column 1: header text "Program"',
    "#2 Table row 1, column 3: data cell, not a header",
  ]);
});

test("a small table without headers joins the table above it and reads with its header row", async ({ page }) => {
  const cell = (row: number, col: number, y: number, text: string, header: TableCell["header"] = null): TableCell => ({
    row, col, row_span: 1, col_span: 1, bbox: [72 + col * 233, y - 20, 305 + col * 233, y], header, text,
  });
  const first: Element = {
    type: "Table", page: 1, bbox: [72, 652, 538, 692], rows: 2, cols: 2,
    cells: [cell(0, 0, 692, "Week", "column"), cell(0, 1, 692, "Topic", "column"), cell(1, 0, 672, "1"), cell(1, 1, 672, "Sources")],
  };
  const label: Element = { type: "P", page: 1, bbox: [72, 625, 300, 645], text: "Unit 2" };
  const second: Element = {
    type: "Table", page: 1, bbox: [72, 580, 538, 620], rows: 2, cols: 2,
    cells: [cell(0, 0, 620, "3"), cell(0, 1, 620, "Empire"), cell(1, 0, 600, "4"), cell(1, 1, 600, "Revolution")],
  };
  const saved = await mockApi(page, { ...REVIEWED, elements: [first, label, second], artifacts: [] });
  await openReview(page);
  await page.getByRole("button", { name: /^#3 Table, reading order 3/ }).click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  await expect(inspector.getByText("Shares the header row of table #1?")).toBeVisible();
  await expect(inspector.getByText(/The text between them \("Unit 2"\) becomes a row of the table/)).toBeVisible();
  await expectNoAxeViolations(page);
  await inspector.getByRole("button", { name: "Join to #1" }).click();

  await expect(inspector.getByText("Joined to table #1: read as one table, with its header row.")).toBeVisible();
  await expect(page.getByRole("list", { name: "Reading order elements" }).getByRole("listitem")).toHaveCount(2);
  await page.keyboard.press("Control+s");
  await expect(page.getByRole("status").filter({ hasText: "Review saved." })).toBeVisible();
  const joined = saved.at(-1)!.elements[1];
  expect(joined).toMatchObject({ type: "Table", continues: true, rows: 3 });
  expect(joined.cells![0]).toMatchObject({ row: 0, col_span: 2, text: "Unit 2" });
  expect(saved.at(-1)!.edits).toEqual(["#3 Table joined to #1, read with its header row (1 line of text between became rows)"]);
});

test("AI settings: store a key, list models, turn a cloud provider on, and the top bar says so", async ({ page }) => {
  await mockApi(page);
  await page.goto("/#/settings");
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  const pill = page.locator(".local-pill");
  await expect(pill).toHaveText("Local only · documents stay on this computer");

  await page.getByRole("radio", { name: "OpenAI", exact: true }).check();
  // Turning on without a key is refused with the server's reason.
  // The box follows the server's answer, so click (not check) and then look.
  await page.getByRole("checkbox", { name: "Use OpenAI for AI suggestions" }).click();
  await expect(page.getByRole("alert")).toContainText("save a OpenAI key before turning AI on");
  await expect(page.getByRole("checkbox", { name: "Use OpenAI for AI suggestions" })).not.toBeChecked();

  await page.getByRole("button", { name: "Test connection and list models" }).click();
  await expect(page.getByText("the key was refused by OpenAI")).toBeVisible();

  await page.getByLabel("API key").fill(KEY);
  await page.getByRole("button", { name: "Save key" }).click();
  await expect(page.getByText("Stored in Windows Credential Manager")).toBeVisible();
  await expect(page.getByLabel("API key")).toHaveCount(0); // the key field is gone, nothing to show

  await page.getByRole("button", { name: "Test connection and list models" }).click();
  await expect(page.getByText("Connected: 2 models available.")).toBeVisible();
  await page.getByLabel("Model").fill("gpt-text");
  await expect(page.getByText("says this model does not read images")).toBeVisible();
  await page.getByLabel("Model").fill("gpt-vision");
  await expect(page.getByText("says this model does not read images")).toHaveCount(0);

  const consent = page.getByRole("checkbox", { name: "Use OpenAI for AI suggestions" });
  await expect(page.getByText(/sent to OpenAI for every document/)).toBeVisible();
  await consent.click();
  await expect(consent).toBeChecked();
  await expect(pill).toHaveText("AI on · page crops can go to OpenAI");
  await expect(page.getByText("On · OpenAI")).toBeVisible();
  // The model was saved before AI was turned on, and the key went only to the key endpoint.
  expect(aiRequests.map((r) => r.path)).toContain("PUT settings/ai/openai/key");
  const puts = aiRequests.filter((r) => r.path === "PUT settings/ai");
  expect(puts.at(-2)?.body).toEqual({ providers: { openai: { model: "gpt-vision" } } });
  expect(puts.at(-1)?.body).toEqual({ enabled: true, provider: "openai" });
  expect(JSON.stringify(puts)).not.toContain(KEY);

  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  expect(results.violations).toEqual([]);

  // The documents screen no longer claims that nothing leaves the computer.
  await page.getByRole("link", { name: "Documents", exact: true }).click();
  await expect(page.getByText("Nothing leaves your computer")).toHaveCount(0);
  await expect(page.getByText(/AI is on: page crops can go to the provider/)).toBeVisible();

  // Removing the key turns AI off again.
  await page.getByRole("link", { name: "Settings" }).click();
  await page.getByRole("button", { name: "Remove key" }).click();
  await expect(pill).toHaveText("Local only · documents stay on this computer");
});

test("AI settings: an OpenAI-compatible endpoint on this computer needs no key and stays local", async ({ page }) => {
  await mockApi(page);
  await page.goto("/#/settings");
  await page.getByRole("radio", { name: "OpenAI-compatible endpoint" }).check();
  await page.getByLabel("Endpoint address").fill("http://localhost:11434/v1/");
  await page.getByLabel("Model").fill("qwen2.5vl:7b");
  const consent = page.getByRole("checkbox", { name: "Use OpenAI-compatible endpoint for AI suggestions" });
  await consent.click();
  await expect(consent).toBeChecked();
  await expect(page.locator(".local-pill")).toHaveText("Local only · AI runs on this computer");
  await expect(page.getByText("Requests go to localhost:11434 on this computer; nothing leaves it.", { exact: true })).toBeVisible();
});

test("with an AI provider on, formulas can be read by it, in bulk or one at a time", async ({ page }) => {
  const elements = [...REVIEWED.elements.slice(0, 2), unreadableFormula(300), unreadableFormula(250)];
  await mockApi(page, { ...REVIEWED, elements });
  const claude = ai.providers.find((p) => p.id === "anthropic")!;
  claude.has_key = true;
  Object.assign(ai, { enabled: true, provider: "anthropic", leaves_machine: true, enabled_at: 1 });
  await openReview(page);
  const card = page.getByRole("region", { name: /^Unreadable formulas/ });
  const readers = card.getByRole("group", { name: "Which model reads them?" });
  await expect(readers.getByRole("radio", { name: /claude-opus-5-5 \(Claude \(Anthropic\)\): crops go to Anthropic/ })).toBeChecked();
  await expect(card.getByText(/the crop of each formula, and nothing else, is sent to Anthropic, which bills your key/)).toBeVisible();
  await expectNoAxeViolations(page);

  // Back to this computer and the detail says so; then the AI again for the pass.
  await readers.getByRole("radio", { name: "The formula model on this computer" }).check();
  await expect(card.getByText(/The formula model reads every one on this computer/)).toBeVisible();
  await readers.getByRole("radio", { name: /claude-opus-5-5/ }).check();
  await card.getByRole("radio", { name: /^Read them all with the model/ }).check();
  await expect(card.getByText("Read 2 of 2")).toBeVisible();
  expect(formulaReaders).toEqual(["ai"]);

  // One at a time from the inspector.
  await page.getByRole("button", { name: /^#3 Formula, reading order 3/ }).first().click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  await expect(inspector.getByText("Sends the crop of this box, and nothing else, to Anthropic (Claude (Anthropic)).")).toBeVisible();
  await inspector.getByRole("button", { name: "Ask claude-opus-5-5" }).click();
  await expect.poll(() => formulaRequests.at(-1)).toMatchObject({ reader: "ai" });
});

test("an export whose pages changed says so, and names languages that were not written", async ({ page }) => {
  await mockApi(page);
  await page.route(`**/api/documents/${ID}`, (route) =>
    route.fulfill({
      json: info({
        export_status: "exported",
        export_result: {
          machine_checks_passed: false,
          ua1_failed: {},
          fidelity_problems: ["page 2: pixel diff 65"],
          languages: ["1 element marked as French"],
          languages_skipped: ["#3 P (page 1): its tag was not found"],
        },
      }),
    }),
  );
  await openReview(page);
  const card = page.getByRole("region", { name: "Export and checks" });
  await expect(card.getByText("veraPDF found no problem, but the comparison with the original did")).toBeVisible();
  await expect(card.getByText("0 failed rules")).toHaveCount(0);
  await expect(card.getByText("page 2: pixel diff 65")).toBeVisible();
  await expect(card.getByText("Languages: 1 element marked as French.")).toBeVisible();
  await expect(card.getByText("Languages not written: #3 P (page 1): its tag was not found.")).toBeVisible();
  await expectNoAxeViolations(page);
});

test("an old document's proposals are refreshed, and readable formulas can be read with the rest", async ({ page }) => {
  const stale = { type: "P" as const, page: 1, bbox: [100, 300, 300, 330] as Element["bbox"], text: "" };
  const readable: Element = {
    type: "P", page: 1, bbox: [100, 200, 300, 220], text: "x = 2y",
    review: [{ code: "formula-as-text", level: "confirm", message: "Math tagged as text: x = 2y." }],
  };
  await mockApi(page, { ...REVIEWED, elements: [...REVIEWED.elements.slice(0, 2), stale], edits: ["title set"] });
  refreshState = {
    outdated: true,
    reasons: ["1 formula without text: a refresh reads the page's text under them and flags them for review"],
    edits: 1,
  };
  refreshedReview = { ...REVIEWED, elements: [...REVIEWED.elements.slice(0, 2), unreadableFormula(300), readable] };
  // Exported from the old review: the server drops that export with it.
  await page.route(`**/api/documents/${ID}`, (route) =>
    route.fulfill({
      json: info(refreshState?.outdated ? { export_status: "exported", export_result: { machine_checks_passed: true } } : {}),
    }),
  );
  await openReview(page);

  const card = page.getByRole("region", { name: "Proposals out of date" });
  const download = page.getByText("Download tagged PDF", { exact: true });
  await expect(download).toBeVisible();
  await expect(card.getByText("1 formula without text")).toBeVisible();
  await expect(card.getByText(/Refreshing replaces your review \(1 change\)\./)).toBeVisible();
  await expect(page.getByRole("region", { name: /^Unreadable formulas/ })).toHaveCount(0);
  await expectNoAxeViolations(page);
  await card.getByRole("button", { name: "Refresh the proposals" }).click();
  await expect(card.getByRole("button", { name: "Replace my review" })).toBeFocused();
  await card.getByRole("button", { name: "Replace my review" }).click();
  await expect(page.getByRole("region", { name: "Proposals out of date" })).toHaveCount(0);
  await expect(page.getByText("The review changed, so the earlier export was removed.")).toBeVisible();
  await expect(download).toHaveCount(0);

  const formulas = page.getByRole("region", { name: /^Unreadable formulas/ });
  await expect(formulas.getByText("1 formula (page 1) has characters that don't read as text")).toBeVisible();
  await formulas.getByRole("checkbox", { name: /Also read the 1 formula whose characters do read as text/ }).check();
  await formulas.getByRole("radio", { name: /^Read them all with the model/ }).check();
  await expect(formulas.getByText("Read 2 of 2")).toBeVisible();
  expect(formulaBoxes.map((b) => b.bbox)).toEqual([[100, 300, 300, 330], [100, 200, 300, 220]]);
  await expect(formulas.getByRole("status")).toHaveText("2 formulas updated. Undo takes them back.");
  await expectNoAxeViolations(page);
});

test("with an AI provider on, a figure's alt text can be suggested, checked and used", async ({ page }) => {
  const figure: Element = { type: "Figure", page: 1, bbox: [100, 300, 300, 450], text: "" };
  const caption: Element = { type: "P", page: 1, bbox: [100, 270, 300, 290], text: "Figure 1. Enrolment by year." };
  const saved = await mockApi(page, { ...REVIEWED, elements: [...REVIEWED.elements.slice(0, 2), figure, caption] });
  const claude = ai.providers.find((p) => p.id === "anthropic")!;
  claude.has_key = true;
  Object.assign(ai, { enabled: true, provider: "anthropic", leaves_machine: true, enabled_at: 1 });
  await openReview(page);
  await page.getByRole("button", { name: /^#3 Figure, reading order 3/ }).first().click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  await expect(
    inspector.getByText(
      "Sends the crop of this figure and the text just before and after it, and nothing else, to Anthropic (Claude (Anthropic)).",
    ),
  ).toBeVisible();
  await inspector.getByRole("button", { name: "Suggest alt text with claude-opus-5-5" }).click();

  await expect(inspector.getByRole("textbox", { name: "Suggested alt text" })).toHaveValue(CHART_ANSWER.alt);
  expect(altRequests).toHaveLength(1);
  expect(altRequests[0]).toMatchObject({ page: 1, bbox: figure.bbox });
  expect(altRequests[0].context).toContain("Figure 1. Enrolment by year.");
  await expect(inspector.getByRole("textbox", { name: "Longer description" })).toHaveValue(CHART_ANSWER.details);
  await expectNoAxeViolations(page);

  await inspector.getByRole("textbox", { name: "Suggested alt text" }).fill("Bar chart: enrolment rose every year.");
  await inspector.getByRole("button", { name: "Use this alt text" }).click();
  await expect(inspector.getByRole("textbox", { name: "Alternative text" })).toHaveValue(
    `Bar chart: enrolment rose every year. ${CHART_ANSWER.details}`,
  );
  await expect(inspector.getByRole("button", { name: "Mark as checked" })).toHaveAttribute("aria-pressed", "false");
  await page.keyboard.press("Control+s");
  await expect(page.getByRole("status").filter({ hasText: "Review saved." })).toBeVisible();
  expect(saved.at(-1)?.edits).toEqual(["#3 Figure alt text set from claude-opus-5-5 (Anthropic)'s suggestion"]);
  expect(saved.at(-1)?.elements[2].confirmed).toBeFalsy();

  // A figure the model thinks is decorative: nothing to use, the reviewer decides.
  altAnswer = { ...CHART_ANSWER, alt: "", details: "", decorative: true };
  await inspector.getByRole("button", { name: "Suggest alt text with claude-opus-5-5" }).click();
  await expect(inspector.getByText(/thinks this figure is decorative/)).toBeVisible();
  await expect(inspector.getByRole("button", { name: /alt text with this|Use this alt text/ })).toHaveCount(0);
  await inspector.getByRole("button", { name: "Discard" }).click();
  await expect(inspector.getByRole("textbox", { name: "Alternative text" })).toHaveValue(
    `Bar chart: enrolment rose every year. ${CHART_ANSWER.details}`,
  );
});

test("without an AI provider, figures offer no alt text suggestion", async ({ page }) => {
  const figure: Element = { type: "Figure", page: 1, bbox: [100, 300, 300, 450], text: "" };
  await mockApi(page, { ...REVIEWED, elements: [...REVIEWED.elements.slice(0, 2), figure] });
  await openReview(page);
  await page.getByRole("button", { name: /^#3 Figure, reading order 3/ }).first().click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  await expect(inspector.getByRole("textbox", { name: "Alternative text" })).toBeVisible();
  await expect(inspector.getByRole("button", { name: /Suggest alt text/ })).toHaveCount(0);
});

test("the right-hand cards fold away, stay folded after a reload, and unfold when the app takes you there", async ({ page }) => {
  existingTags = TAGGED;
  const elements: Element[] = [...REVIEWED.elements.slice(0, 2), { type: "Figure", page: 1, bbox: [300, 300, 400, 400], alt: "" }];
  await mockApi(page, { ...REVIEWED, elements, tags_choice: null });
  await openReview(page);
  const fold = async (name: RegExp) => {
    const toggle = page.getByRole("button", { name, expanded: true });
    await toggle.click();
    await expect(page.getByRole("button", { name, expanded: false })).toBeVisible();
  };
  await fold(/^Existing tags/);
  await fold(/^Element inspector/);
  await fold(/^Export and checks/);
  await expect(page.getByRole("radio", { name: /^Tag it again/ })).toBeHidden();
  await expect(page.getByText("No element selected")).toBeHidden();
  await expectNoAxeViolations(page);

  await page.reload();
  await expect(page.getByRole("heading", { name: "Page 1 of 3" })).toBeVisible();
  for (const name of [/^Existing tags/, /^Element inspector/, /^Export and checks/])
    await expect(page.getByRole("button", { name, expanded: false })).toBeVisible();

  // The export card's link to the existing tags unfolds that card and lands on its choice.
  await page.getByRole("button", { name: /^Export and checks/ }).click();
  await page.getByRole("button", { name: "Go to the existing tags" }).click();
  await expect(page.getByRole("button", { name: /^Existing tags/, expanded: true })).toBeVisible();
  await expect(page.getByRole("radio", { name: /^Tag it again/ })).toBeFocused();

  // Selecting an element shows it in the inspector.
  await page.getByRole("button", { name: /^#3 Figure, reading order 3/ }).first().click();
  await expect(page.getByRole("button", { name: /^Element inspector/, expanded: true })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Alternative text" })).toBeVisible();
});

test("the export card tells decisions from things to check", async ({ page }) => {
  const elements: Element[] = [
    { type: "H", level: 1, page: 1, bbox: [72, 716, 180, 733], text: "Title" },
    { type: "H", level: 3, page: 1, bbox: [72, 680, 180, 695], text: "Skips a level" },
    { type: "Figure", page: 1, bbox: [300, 300, 400, 400], alt: "" },
  ];
  await mockApi(page, { ...REVIEWED, elements, artifacts: [], lang_from: "set" });
  await openReview(page);
  const next = page.getByRole("button", { name: /^Next to review/ });
  await expect(next).toContainText("(2)");
  await expect(next).toHaveAttribute("title", "Elements with a note: 1 to decide, 1 to check");
  const panel = page.getByRole("region", { name: "Export and checks" });
  await expect(panel.getByText("Before export: 1 decision open")).toBeVisible();
  await expect(panel.getByText("1 element has something to check. That does not hold up the export.")).toBeVisible();
  await expectNoAxeViolations(page);
});

test("several headings change level in one step, from the outline card", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await page.getByRole("button", { name: /^#1 H1, reading order 1/ }).first().click();
  await page.getByRole("button", { name: "Change several headings" }).click();
  await expect(page.getByRole("button", { name: /^Headings/ })).toBeFocused();

  const card = page.getByRole("region", { name: /^Headings/ });
  const outline = card.getByRole("list", { name: "Outline" });
  await expect(outline.getByRole("listitem")).toHaveCount(3);
  await expect(card.getByRole("button", { name: /^H2, set the selected/ })).toBeDisabled();
  await card.getByRole("button", { name: /^H1 after the first/ }).click();
  await expect(card.getByRole("status")).toHaveText("2 of 3 selected");
  await expect(outline.getByRole("checkbox").first()).not.toBeChecked();
  await expectNoAxeViolations(page);

  await card.getByRole("button", { name: /^H2, set the selected/ }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText("2 headings set to H2")).toBeVisible();
  await expect(outline.getByRole("checkbox", { name: /^H2/ })).toHaveCount(2);
  await expect(outline.getByRole("checkbox", { name: /^H1/ })).toHaveCount(1);
  await expect(card.getByRole("status")).toHaveText("2 of 3 selected"); // kept, to go on with

  // One undo brings all of them back.
  await page.getByRole("button", { name: /^Undo/ }).first().click();
  await expect(outline.getByRole("checkbox", { name: /^H1/ })).toHaveCount(3);

  // A level that can't be reached changes nothing, and says so.
  await card.getByRole("button", { name: "One level up" }).click();
  await expect(page.getByText("Not changed: H1 is the highest level.")).toBeVisible();

  // Paragraphs leave the outline; the keyboard stays in the card.
  await card.getByRole("button", { name: /^P, make the selected/ }).click();
  await expect(outline.getByRole("listitem")).toHaveCount(1);
  await expect(page.getByRole("button", { name: /^Headings/ })).toBeFocused();

  await outline.getByRole("button", { name: /^Show #1 H1/ }).click();
  await expect(page.getByRole("button", { name: /^#1 H1, reading order 1/ }).first()).toBeVisible();
});

test("headings that may be list items are picked at once and made paragraphs", async ({ page }) => {
  const doubt = { code: "heading-doubtful", level: "confirm" as const, message: "This may be a list item or a sentence, not a heading. If so, change its tag to P." };
  let n = 0;
  const elements = REVIEWED.elements.map((e) => (e.type === "H" && n++ > 0 ? { ...e, level: 2, review: [doubt] } : e));
  const saved = await mockApi(page, { ...REVIEWED, elements });
  await openReview(page);
  await page.getByRole("button", { name: /^#1 H1, reading order 1/ }).first().click();
  await page.getByRole("button", { name: "Change several headings" }).click();
  const card = page.getByRole("region", { name: /^Headings/ });
  const outline = card.getByRole("list", { name: "Outline" });
  await expect(outline.getByRole("checkbox", { name: /This may be a list item or a sentence/ })).toHaveCount(n - 1);
  await card.getByRole("button", { name: /^May not be headings/ }).click();
  await expect(card.getByRole("status")).toHaveText(`${n - 1} of ${n} selected`);
  await expectNoAxeViolations(page);
  await card.getByRole("button", { name: /^P, make the selected/ }).click();
  await expect(outline.getByRole("listitem")).toHaveCount(1);
  await expect(card.getByRole("button", { name: /^May not be headings/ })).toHaveCount(0);
  await expect.poll(() => saved.at(-1)?.elements.filter((e) => e.review?.some((f) => f.code === doubt.code)).length).toBe(0);
});

test("links: vague ones are flagged, described by the reviewer, shown on the page and saved", async ({ page }) => {
  const link = (index: number, on: number, text: string, target: string, flag: DocumentLink["flag"], description = text): DocumentLink => ({
    page: on, index, bboxes: [[72, 600, 180, 614]], text, description, kind: "web", target, flag,
  });
  documentLinks = {
    links: [
      link(0, 1, "tagging guide", "https://example.org/guide", null),
      link(1, 1, "click here", "https://example.org/form", "generic"),
      link(0, 2, "", "https://example.org/logo", "no-text", "https://example.org/logo"),
      link(1, 2, "the results", "Page 3", "differs", "Section link"),
    ],
    plain: [{ page: 2, text: "help@example.org" }],
  };
  const saved = await mockApi(page);
  await openReview(page);
  const card = page.getByRole("region", { name: /^Links/ });
  await expect(card.getByRole("status")).toHaveText("3 to check");
  const list = card.getByRole("list", { name: "Links" });
  await expect(list.getByRole("listitem")).toHaveCount(3); // the good one is left out
  await expectNoAxeViolations(page);

  const field = card.getByRole("textbox", { name: "Description of the link on page 1: click here" });
  await field.fill("Application form");
  await field.press("Tab");
  await expect(card.getByRole("status")).toHaveText("2 to check");
  await expect(card.getByText("Read instead of: click here")).toBeVisible();
  // The row stays, and so does the keyboard's place.
  await expect(card.getByRole("button", { name: "Show the link on page 1: click here" })).toBeFocused();

  await card.getByRole("button", { name: "Use the words on the page" }).click();
  await expect(card.getByRole("textbox", { name: /on page 2: the results/ })).toHaveValue("the results");
  await expect(card.getByRole("status")).toHaveText("1 to check");
  await expect.poll(() => saved.at(-1)?.links).toEqual([
    { page: 1, index: 1, text: "Application form" },
    { page: 2, index: 1, text: "the results" },
  ]);

  // Emptying a field puts the default back.
  await field.fill("");
  await field.press("Tab");
  await expect(field).toHaveValue("click here");
  await expect(card.getByRole("status")).toHaveText("2 to check");

  await card.getByRole("button", { name: "Show the link on page 2: no words" }).click();
  await expect(page.getByRole("heading", { name: "Page 2 of 3" })).toBeVisible();
  await expect(page.locator(".box.marked")).toHaveCount(1);

  await card.getByRole("button", { name: /^All/ }).click();
  await expect(list.getByRole("listitem")).toHaveCount(4);
  await card.getByText("1 address in the text is not a link").click();
  await expect(card.getByText("help@example.org")).toBeVisible();
  await expectNoAxeViolations(page);
});

/** A form field on page 1, read with element `element`. */
function formField(index: number, name: string, element: number, more: Partial<FormField> = {}): FormField {
  const y = 600 - index * 30;
  return {
    page: 1, index, kind: "text", name, name_from: name ? "page" : "", required: false, read_only: false,
    flag: name ? null : "no-name", group: null,
    places: [{ page: 1, index, bbox: [300, y, 420, y + 18], element, cell: null, item: null, inside: true }],
    ...more,
  };
}

test("form fields: names are checked, corrected and accepted; a field is moved, and read in the preview", async ({ page }) => {
  const group = { page: 1, index: 2, question: "", question_from: "" };
  documentFields = {
    signed: 0,
    xfa: null,
    fields: [
      formField(0, "Name", 1, { required: true }),
      formField(1, "", 1, { kind: "dropdown" }),
      formField(2, "Yes", 1, { kind: "radio", group }),
      formField(3, "No", 1, { kind: "radio", group }),
      formField(4, "Given name", 1, { name_from: "pdf" }),
    ],
  };
  const saved = await mockApi(page);
  await openReview(page);
  await expect(page.locator("svg.overlay .box.field")).toHaveCount(5);
  await expect(page.locator("svg.overlay .box.field.nameless")).toHaveCount(1);
  const card = page.getByRole("region", { name: /^Form fields/ });
  const status = card.getByRole("status");
  await expect(status).toHaveText("2 without a name or question, 3 to check");
  await expect(card.getByRole("listitem")).toHaveCount(4); // the form's own name is left out
  await expect(page.getByText("2 form fields without a name or question")).toBeVisible();
  await expectNoAxeViolations(page);

  const nameless = card.getByRole("textbox", { name: "Name of the dropdown on page 1" });
  await nameless.fill("Country");
  await nameless.press("Tab");
  await card.getByRole("textbox", { name: "Question for the buttons on page 1" }).fill("Will you come?");
  await card.getByRole("textbox", { name: "Question for the buttons on page 1" }).press("Tab");
  await expect(status).toHaveText("3 to check");
  // Accepting a name must not move the rows below: the next check mark stays under the pointer.
  const height = async () => (await card.getByRole("listitem").first().boundingBox())!.height;
  const before = await height();
  await card.getByRole("button", { name: "Name of the text field on page 1: Name: right as it is" }).click();
  await expect(card.getByText("Checked by you.").first()).toBeVisible();
  expect(await height()).toBe(before);
  await expect(card.getByRole("textbox", { name: "Name of the text field on page 1: Name" })).toBeFocused();
  await expect(status).toHaveText("2 to check");
  await card.getByRole("button", { name: "The 2 suggestions shown here are right" }).click();
  await expect(status).toHaveText("Nothing left to check");
  await expect
    .poll(() => saved.at(-1)?.fields)
    .toEqual([
      { page: 1, index: 1, name: "Country" },
      { page: 1, index: 2, question: "Will you come?", name: "Yes" },
      { page: 1, index: 0, name: "Name" },
      { page: 1, index: 3, name: "No" },
    ]);

  await card.getByRole("combobox", { name: "Read the dropdown on page 1: Country with" }).selectOption({ index: 1 });
  await expect.poll(() => saved.at(-1)?.elements[0].fields).toEqual([1]);
  await card.getByRole("button", { name: "Show the dropdown on page 1: Country" }).click();
  await expect(page.locator(".box.marked")).toHaveCount(1);

  await page.getByRole("button", { name: "Read as text" }).click();
  const preview = page.getByRole("list", { name: "What a screen reader says" });
  await expect(preview.getByRole("listitem").nth(0)).toContainText("Country combo box");
  await expect(preview.getByRole("listitem").nth(1)).toContainText("Name edit, required");
  await expect(preview.getByRole("listitem").nth(1)).toContainText("Will you come?: Yes radio button");
  await expectNoAxeViolations(page);
});

test("a signed PDF: said on opening, and asked before every export", async ({ page }) => {
  documentFields = { fields: [], signed: 1, xfa: null };
  await mockApi(page, { ...REVIEWED, lang_from: "set", artifacts: [], elements: REVIEWED.elements.filter((e) => e.type === "P").map(({ review: _, ...e }) => e) });
  let exports = 0;
  await page.route(`**/api/documents/${ID}/export`, (route) => {
    exports++;
    return route.fulfill({ status: 202, json: info({ export_status: "exporting" }) });
  });
  await openReview(page);
  const banner = page.getByText("This PDF is digitally signed. Tagging changes the file");
  await expect(banner).toBeVisible();
  await expectNoAxeViolations(page);
  await page.getByRole("button", { name: "OK", exact: true }).click();
  await expect(banner).toHaveCount(0);

  await expect(page.getByText("No open decisions")).toBeVisible();
  // Also from further down the cards, the question comes into view, not just its buttons.
  await page.locator(".pane-right").evaluate((pane) => pane.scrollTo(0, pane.scrollHeight));
  await page.getByRole("button", { name: "Export PDF" }).click();
  await expect(page.locator("#confirm-export-text")).toBeInViewport({ ratio: 1 });
  await expect(page.getByText("Export a copy without a valid signature?")).toBeVisible();
  await expect(page.getByRole("button", { name: "Don't export" })).toBeFocused();
  await expectNoAxeViolations(page);
  await page.getByRole("button", { name: "Don't export" }).click();
  expect(exports).toBe(0);
  await page.getByRole("button", { name: "Export tagged PDF" }).click();
  await page.getByRole("button", { name: "Export anyway" }).click();
  await expect.poll(() => exports).toBe(1);
});

test("report: the reviewer records what software can't judge, and downloads the report after export", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  const card = page.getByRole("region", { name: /^Report/ });
  await expect(card.getByRole("button", { name: "Report 1/2 checks recorded" })).toBeVisible();
  await expect(card.getByText("Export the PDF to get its report.")).toBeVisible();
  await expect(card.getByText("Checked before the last changes.")).toBeVisible();
  await expectNoAxeViolations(page);

  await card.getByRole("combobox", { name: "Contrast" }).selectOption("Problems found");
  const note = card.getByRole("textbox", { name: "Note on Contrast" });
  await note.fill("Grey text on page 2");
  await note.press("Tab");
  await expect.poll(() => personChecks.checks[0]).toMatchObject({ result: "problem", note: "Grey text on page 2" });
  await expect(card.getByRole("button", { name: "Report 2/2 checks recorded" })).toBeVisible();

  await card.getByRole("button", { name: "Still right for Use of color" }).click();
  await expect(card.getByText("Checked before the last changes.")).toHaveCount(0);

  await card.getByRole("textbox", { name: /^Reviewer's name/ }).fill("Ada");
  await page.keyboard.press("Tab");
  await expect.poll(() => personChecks.reviewer).toBe("Ada");

  await page.getByRole("button", { name: "Export tagged PDF" }).click();
  await expect(card.getByRole("link", { name: "Download the report" })).toHaveAttribute("href", `api/documents/${ID}/report.html`);
  await expectNoAxeViolations(page);
});

test("small windows: nothing is cut off, and the bars leave room for the page", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  const cutOff = () =>
    page.evaluate(() =>
      [...document.querySelectorAll("header *, section[aria-label=Document] *, .canvas-bar *, .dock *")]
        .filter((e) => e.getBoundingClientRect().right > window.innerWidth + 1)
        .map((e) => e.className || e.tagName),
    );
  // 1024 x 700 is also a 1280 px window at 125 % zoom; 320 px is a 1280 px window at 400 %.
  for (const [width, height, room] of [[1024, 700, 0.75], [390, 800, 0.6], [320, 640, 0.4]]) {
    await page.setViewportSize({ width, height });
    if (width < 1024) await page.getByRole("button", { name: "Page", exact: true }).click();
    expect(await cutOff()).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    const canvas = (await page.locator(".canvas-scroll").boundingBox())!;
    expect(canvas.height / height).toBeGreaterThan(room);
    // Folded words are still the buttons' names.
    await expect(page.getByRole("heading", { name: "Page 1 of 3" })).toBeVisible();
    await expect(page.getByRole("switch", { name: "Boxes" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Add box" })).toBeVisible();
    await expect(page.getByRole("button", { name: /^Next to review/ })).toBeVisible();
    await page.getByRole("button", { name: "Read as text" }).click();
    expect(await cutOff()).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    await page.getByRole("button", { name: "Back to page" }).click();
    await expectNoAxeViolations(page);
  }
  // Too low for the bars and the page together: the window scrolls down to the page.
  await page.setViewportSize({ width: 320, height: 256 });
  await page.getByRole("switch", { name: "Boxes" }).click();
  await expect(page.getByRole("switch", { name: "Boxes" })).toBeInViewport();
  await page.getByRole("combobox", { name: "Zoom" }).selectOption("150%");

  await page.setViewportSize({ width: 320, height: 640 });
  for (const hash of ["#/", "#/settings"]) {
    await page.goto(`/${hash}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  }
});

test("AI settings: a local server is picked by name, its models show their licence, and requests at a time are saved", async ({ page }) => {
  await mockApi(page);
  await page.goto("/#/settings");
  await page.getByRole("radio", { name: "OpenAI-compatible endpoint" }).check();
  await page.getByRole("button", { name: "Ollama" }).click();
  await expect(page.getByLabel("Endpoint address")).toHaveValue("http://localhost:11434/v1");
  await expect(page.getByRole("button", { name: "Ollama" })).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByLabel("Requests at a time")).toHaveValue("1");
  await page.getByLabel("Requests at a time").fill("2");
  await page.getByRole("button", { name: "Test connection and list models" }).click();
  await expect(page.getByText("Connected: 3 models available.")).toBeVisible();
  const put = aiRequests.find((r) => r.path === "PUT settings/ai");
  expect(put?.body).toMatchObject({
    providers: { openai_compatible: { base_url: "http://localhost:11434/v1", parallel: 2 } },
  });

  const model = page.getByLabel("Model");
  await model.fill("qwen3.5:9b");
  await expect(page.getByText("Qwen3.5: weights under Apache-2.0.")).toBeVisible();
  await expect(page.getByText(/^Licence:/)).toHaveCount(0);
  await model.fill("qwen2.5vl:3b");
  await expect(page.getByRole("note").filter({ hasText: "Licence: Non-commercial use only." })).toBeVisible();
  await model.fill("paddleocr-vl");
  await expect(page.getByRole("note").filter({ hasText: "PaddleOCR-VL reads formulas and text only" })).toBeVisible();
  await expectNoAxeViolations(page);

  await page.getByLabel("Requests at a time").fill("40");
  await expect(page.getByText("A whole number from 1 to 16.")).toBeVisible();
});

/** A page of paragraphs from top to bottom, and one more on page 2. */
function longPage(): Reviewed {
  const p = (page: number, y: number, text: string) =>
    ({ type: "P", page, bbox: [72, y, 400, y + 24], text }) as unknown as Element;
  return {
    ...REVIEWED,
    elements: [...Array.from({ length: 12 }, (_, i) => p(1, 700 - i * 58, `Paragraph ${i + 1}`)), p(2, 60, "Last one")],
  };
}

test("the selected element is brought into view, clear of the dock, with its details", async ({ page }) => {
  await mockApi(page, longPage());
  await page.setViewportSize({ width: 1536, height: 742 });
  await openReview(page);
  const scrolled = () => page.locator(".canvas-scroll").evaluate((e) => e.scrollTop);
  const selected = page.locator("svg.overlay rect.box.selected");
  const dock = page.getByRole("group", { name: "Step through elements" });
  for (let i = 1; i <= 13; i++) {
    await dock.getByRole("button", { name: "Next element" }).click();
    await expect(dock).toContainText(`${i} / 13`);
    await expect(selected).toHaveCount(1);
    await expect
      .poll(async () => {
        const [box, bar, view] = await Promise.all([
          selected.boundingBox(),
          dock.boundingBox(),
          page.locator(".canvas-scroll").boundingBox(),
        ]);
        return box!.y >= view!.y && box!.y + box!.height <= bar!.y;
      })
      .toBe(true);
  }
  // Turning the page starts at its top.
  expect(await scrolled()).toBeGreaterThan(0);
  await page.getByRole("button", { name: "Next page" }).click();
  await expect(page.getByRole("heading", { name: "Page 3 of 3" })).toBeVisible();
  await expect.poll(scrolled).toBe(0);

  // A click on the page itself doesn't move it, also at the edge.
  await page.getByRole("button", { name: "Previous page" }).click();
  await page.getByRole("button", { name: "Previous page" }).click();
  await expect(page.locator("svg.overlay rect.box")).toHaveCount(12);
  await page.locator(".canvas-scroll").evaluate((e) => e.scrollTo(0, 60));
  await page.locator("svg.overlay rect.box").nth(1).click();
  expect(await scrolled()).toBe(60);

  // The inspector comes back when another card was scrolled to.
  const pane = page.getByRole("complementary", { name: "Details" });
  await pane.evaluate((e) => e.scrollTo(0, e.scrollHeight));
  const inspector = page.getByRole("button", { name: /^Element inspector/ });
  await expect(inspector).not.toBeInViewport();
  await page.getByRole("button", { name: /^3 P Paragraph 3/ }).click();
  await expect(inspector).toBeInViewport();
});

test("a page wider than its pane can be scrolled to its left edge", async ({ page }) => {
  await mockApi(page);
  await page.setViewportSize({ width: 1100, height: 742 });
  await openReview(page);
  await page.getByRole("combobox", { name: "Zoom" }).selectOption("150%");
  const left = (sel: string) => page.locator(sel).evaluate((e) => (e.scrollTo?.(0, 0), e.getBoundingClientRect().left));
  await expect.poll(async () => (await left(".paper")) - (await left(".canvas-scroll"))).toBeGreaterThanOrEqual(0);
});

test("a quick drop leaves no message about moving, and a drag with the pointer shows none", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  // Pressed, moved and let go before the list is drawn again.
  await page.locator(".order-handle").first().evaluate((row) => {
    const r = row.getBoundingClientRect();
    const send = (type: string, on: EventTarget, y: number) =>
      on.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, isPrimary: true, button: 0, pointerId: 1, clientX: r.x + 60, clientY: y }));
    send("pointerdown", row, r.y + 10);
    send("pointermove", document, r.y + 25);
    send("pointerup", document, r.y + 25);
  });
  await page.waitForTimeout(300);
  await expect(page.locator(".moving-banner")).toHaveCount(0);

  const row = page.locator(".order-handle").first();
  await row.focus();
  await page.keyboard.press("Space");
  await expect(page.getByText("Moving #1: arrow keys to move")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator(".moving-banner")).toHaveCount(0);
});

test("a box ends where the pointer was let go, also after a quick drag", async ({ page }) => {
  const saved = await mockApi(page);
  await openReview(page);
  await page.getByRole("button", { name: "Add box" }).click();
  await page.locator("svg.overlay").evaluate(async (svg) => {
    const r = svg.getBoundingClientRect();
    const scale = r.width / (svg as SVGSVGElement).viewBox.baseVal.width;
    svg.setPointerCapture = () => undefined; // a made-up pointer can't be captured
    const send = (type: string, x: number, y: number) =>
      svg.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, button: 0, pointerId: 1, clientX: r.x + x * scale, clientY: r.y + y * scale }));
    send("pointerdown", 100, 400);
    await new Promise((done) => setTimeout(done, 50));
    send("pointermove", 120, 410); // drawn too late to count
    send("pointerup", 200, 460);
  });
  await page.keyboard.press("Control+s");
  await expect.poll(() => saved.length).toBeGreaterThan(0);
  const [x0, y0, x1, y1] = saved.at(-1)!.elements.find((e) => e.type === "Figure")!.bbox;
  expect([Math.round(x1 - x0), Math.round(y1 - y0)]).toEqual([100, 60]);
});

test("the skip link stays on the screen, and each screen has its title and takes the focus", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await expect(page).toHaveTitle("Workbench - PDF Accessibility Review");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to main content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("main")).toBeFocused();
  await expect(page.getByRole("heading", { name: "Page 1 of 3" })).toBeVisible();

  await page.getByRole("link", { name: "Settings" }).click();
  await expect(page).toHaveTitle("Settings - PDF Accessibility Review");
  await expect(page.locator("main.settings")).toBeFocused();
  await page.getByRole("link", { name: "Documents", exact: true }).click();
  await expect(page).toHaveTitle("Documents - PDF Accessibility Review");
  await page.getByRole("link", { name: "Open layout.pdf" }).click();
  await expect(page.locator("main.studio")).toBeFocused(); // after "Loading the document"
});

test("the delete question is left with Escape, and gives the focus back", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  const bin = page.getByRole("button", { name: "Delete layout.pdf" });
  await bin.click();
  await expect(page.getByRole("button", { name: "Yes, delete" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(bin).toBeFocused();
  await bin.click();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(bin).toBeFocused();
});
