// One screenshot per UI state, written to screenshots/NN-name.png. Run: pnpm screens
// The data are the public synthetic samples (spikes/samples) with the structure the pipeline
// proposed for them (tests/fixtures/samples), served by a mocked API.

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { test, type Page } from "@playwright/test";
import type { DocumentInfo, ExportResult, Reviewed } from "../src/types";

const repo = (path: string) => fileURLToPath(new URL(`../../${path}`, import.meta.url));
const SAMPLES = {
  schedule: {
    id: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    name: "schedule_embedded_untagged.pdf",
    pages: 3,
  },
  syllabus: {
    id: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    name: "syllabus_embedded_untagged.pdf",
    pages: 2,
  },
} as const;
type Sample = keyof typeof SAMPLES;
const pdf = (s: Sample) => readFileSync(repo(`spikes/samples/${SAMPLES[s].name}`));
const reviewed = (s: Sample) =>
  JSON.parse(
    readFileSync(
      repo(`frontend/tests/fixtures/samples/${SAMPLES[s].name.replace(".pdf", ".reviewed.json")}`),
      "utf-8",
    ),
  ) as Reviewed;

function info(s: Sample, overrides: Partial<DocumentInfo> = {}): DocumentInfo {
  const { id, name, pages } = SAMPLES[s];
  return {
    id,
    name,
    pages,
    status: "ready",
    error: null,
    export_status: "none",
    export_result: null,
    created: 0,
    updated: 0,
    ...overrides,
  };
}

interface Mock {
  list?: DocumentInfo[];
  delay?: number; // ms before document requests answer
  getFails?: boolean;
  saveFails?: boolean;
  exportAs?: Partial<DocumentInfo>; // what POST export returns
  edit?: (r: Reviewed) => Reviewed; // change the sample's reviewed JSON before serving it
  fonts?: unknown; // the font report (default: no problems)
  existingTags?: unknown; // the existing-tags report (default: none, 404)
  tagsProposal?: (r: Reviewed) => unknown; // elements from the original's tags (default: none)
  formulaPass?: unknown; // the formula pass's progress (default: none, 404)
}

async function mockApi(page: Page, mock: Mock = {}) {
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace(/^.*\/api\//, "");
    const method = route.request().method();
    if (path === "documents" && method === "GET")
      return route.fulfill({ json: mock.list ?? [info("schedule"), info("syllabus")] });
    if (path.endsWith("/events")) return route.fulfill({ status: 204 });
    const m = /^documents\/([0-9a-f]{32})(\/.*)?$/.exec(path);
    const sample = (Object.keys(SAMPLES) as Sample[]).find((k) => SAMPLES[k].id === m?.[1]);
    if (!m || !sample) return route.fulfill({ status: 404, json: { detail: "not found" } });
    if (mock.delay) await new Promise((r) => setTimeout(r, mock.delay));
    const rest = m[2] ?? "";
    if (mock.getFails && rest === "")
      return route.fulfill({ status: 500, json: { detail: "the document store could not be read" } });
    if (rest === "") return route.fulfill({ json: info(sample) });
    if (rest === "/original.pdf" || rest === "/pages.pdf") return route.fulfill({ body: pdf(sample), contentType: "application/pdf" });
    if (rest === "/reviewed" && method === "GET") return route.fulfill({ json: (mock.edit ?? ((r) => r))(reviewed(sample)) });
    if (rest === "/reviewed" && method === "PUT")
      return mock.saveFails
        ? route.fulfill({ status: 422, json: { detail: { problems: ["element 3: bbox outside the page"] } } })
        : route.fulfill({ json: { saved: true } });
    if (rest === "/existing-tags" && mock.existingTags) return route.fulfill({ json: mock.existingTags });
    if (rest.startsWith("/formulas") && mock.formulaPass) return route.fulfill({ json: mock.formulaPass });
    if (rest === "/proposal/tags" && mock.tagsProposal) return route.fulfill({ json: mock.tagsProposal(reviewed(sample)) });
    if (rest === "/proposal/detected") {
      const r = reviewed(sample);
      return route.fulfill({ json: { elements: r.elements, artifacts: r.artifacts, notes: [] } });
    }
    if (rest === "/fonts")
      return route.fulfill({ json: mock.fonts ?? { available: true, problems: [], expected_rules: [], truncated: false } });
    if (rest === "/formula" && method === "POST")
      return route.fulfill({
        json: {
          latex: "a^{2}+b^{2}=c^{2}",
          model: "TexTeller",
          image: `data:image/png;base64,${readFileSync(repo("frontend/tests/fixtures/formula-crop.png")).toString("base64")}`,
        },
      });
    if (rest === "/export" && method === "POST")
      return route.fulfill({ status: 202, json: info(sample, mock.exportAs ?? { export_status: "exporting" }) });
    return route.fulfill({ status: 404, json: { detail: "not mocked" } });
  });
}

async function shot(page: Page, name: string) {
  await page.waitForTimeout(300); // let pdf.js paint and transitions settle
  // The workbench fills the window and scrolls inside its panes; the documents screen scrolls.
  const fullPage = !page.url().includes("#/doc/");
  await page.screenshot({ path: `screenshots/${name}.png`, fullPage });
}

async function openReview(page: Page, s: Sample = "schedule") {
  await page.goto(`/#/doc/${SAMPLES[s].id}`);
  await page.locator("svg.overlay rect.box").first().waitFor();
}

const box = (page: Page, n: number) =>
  page.getByRole("button", { name: new RegExp(`^#${n} [A-Za-z0-9]+, reading order ${n}\\b`) });

// --- Documents screen ---------------------------------------------------------------------------

test("01 documents, empty", async ({ page }) => {
  await mockApi(page, { list: [] });
  await page.goto("/");
  await page.getByText("No documents yet").waitFor();
  await shot(page, "01-documents-empty");
});

test("02 documents, every status", async ({ page }) => {
  await mockApi(page, {
    list: [
      info("schedule", { id: "c".repeat(32), name: "annual-report-2026.pdf", pages: null, status: "queued" }),
      info("schedule", { id: "d".repeat(32), name: "board-minutes-march.pdf", pages: 12, status: "detecting" }),
      info("schedule", { id: "e".repeat(32), name: "campus-map.pdf", pages: 1, status: "fonts" }),
      info("schedule", {
        id: "f".repeat(32),
        name: "scanned-letter.pdf",
        pages: 2,
        status: "failed",
        error: "detecting: ValueError: page 1 has no text layer (scanned pages are not supported yet)",
      }),
      info("schedule", { review: { elements: 40, checked: 12 }, updated: Date.now() / 1000 }),
      info("syllabus", {
        review: { elements: 28, checked: 28 },
        updated: 1766470000,
        export_status: "exported",
        export_result: { machine_checks_passed: true },
      }),
    ],
  });
  await page.goto("/");
  await page.getByRole("list", { name: "Documents" }).waitFor();
  await page.locator(".proof canvas").nth(1).waitFor(); // drawn one after the other
  await shot(page, "02-documents-statuses");
  await page.getByRole("button", { name: "Table" }).click();
  await shot(page, "02b-documents-table");
});

test("03 documents, a file chosen", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  await page.locator("#pdf-file").setInputFiles(repo(`spikes/samples/${SAMPLES.syllabus.name}`));
  await page.getByRole("button", { name: "Upload and detect" }).waitFor();
  await page.locator(".proof canvas").nth(1).waitFor(); // the page is drawn by now
  await shot(page, "03-documents-file-chosen");
});

test("03b documents, several files chosen", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  const names = Object.values(SAMPLES).map((x) => x.name);
  await page.locator("#pdf-file").setInputFiles(names.map((n) => repo(`spikes/samples/${n}`)));
  await page.getByRole("button", { name: "Upload and detect" }).waitFor();
  await page.locator(".proof canvas").nth(1).waitFor(); // the page is drawn by now
  await shot(page, "03b-documents-files-chosen");
});

// --- Review screen: loading and errors ----------------------------------------------------------

test("04 review, loading", async ({ page }) => {
  await mockApi(page, { delay: 60_000 });
  await page.goto(`/#/doc/${SAMPLES.schedule.id}`);
  await page.getByText("Loading the document").waitFor();
  await shot(page, "04-review-loading");
});

test("05 review, load error", async ({ page }) => {
  await mockApi(page, { getFails: true });
  await page.goto(`/#/doc/${SAMPLES.schedule.id}`);
  await page.getByText("Could not open the document").waitFor();
  await shot(page, "05-review-load-error");
});

// --- Review screen: browsing and selecting ------------------------------------------------------

test("06 review, first view", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await shot(page, "06-review-initial");
});

test("07 review, heading selected", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await box(page, 2).click();
  await shot(page, "07-review-heading-selected");
});

test("08 review, paragraph selected", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await box(page, 5).click();
  await shot(page, "08-review-paragraph-selected");
});

test("51 review, a paragraph tagged as a caption", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await box(page, 5).click();
  await page.getByRole("group", { name: "Tag" }).getByRole("button", { name: /^Caption/ }).click();
  await shot(page, "51-review-caption");
});

test("52 review, a table of contents", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await box(page, 22).click();
  await page.getByRole("button", { name: "This is a table of contents" }).click();
  await shot(page, "52-review-contents");
});

test("09 review, list selected", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await box(page, 22).click();
  await shot(page, "09-review-list-selected");
});

test("10 review, flagged table on page 2", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await page.getByRole("button", { name: "Next page" }).click();
  await box(page, 25).click();
  await shot(page, "10-review-table-selected-page2");
});

test("11 review, figure without alt text", async ({ page }) => {
  await mockApi(page);
  await openReview(page, "syllabus");
  await box(page, 9).click();
  await shot(page, "11-review-figure-no-alt");
});

test("12 review, two-column page", async ({ page }) => {
  await mockApi(page);
  await openReview(page, "syllabus");
  await page.getByRole("button", { name: "Next page" }).click();
  await page.getByRole("heading", { name: "Page 2 of 2" }).waitFor();
  await shot(page, "12-review-two-columns");
});

test("13 review, keyboard focus on a box", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await box(page, 1).focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await shot(page, "13-review-box-keyboard-focus");
});

test("14 review, zoom 150%", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await page.getByRole("combobox", { name: "Zoom" }).selectOption("150%");
  await shot(page, "14-review-zoom-150");
});

// --- Review screen: editing ---------------------------------------------------------------------

test("15 review, unsaved edit", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await box(page, 2).click();
  await page.getByRole("button", { name: "H2, heading level 2" }).click();
  await shot(page, "15-review-unsaved-edit");
});

test("16 review, saved", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await box(page, 2).click();
  await page.getByRole("button", { name: "H2, heading level 2" }).click();
  await page.keyboard.press("Control+s");
  await page.getByText("Review saved.").waitFor();
  await shot(page, "16-review-saved");
});

test("17 review, save failed", async ({ page }) => {
  await mockApi(page, { saveFails: true });
  await openReview(page);
  await box(page, 2).click();
  await page.getByRole("button", { name: "H2, heading level 2" }).click();
  await page.keyboard.press("Control+s");
  await page.getByText("not saved yet").waitFor();
  await shot(page, "17-review-save-failed");
});

test("18 review, reordering with the keyboard", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await page.getByRole("button", { name: /^3 P / }).focus();
  await page.keyboard.press("Space");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await shot(page, "18-review-reorder-in-progress");
});

test("19 review, furniture promoted", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await page.getByRole("button", { name: /^Promote to content: Students who need/ }).first().click();
  await shot(page, "19-review-furniture-promoted");
});

// --- Review screen: export ----------------------------------------------------------------------

async function exportWith(page: Page, name: string, exportAs: Partial<DocumentInfo>) {
  await mockApi(page, { exportAs });
  await openReview(page);
  await page.getByRole("button", { name: "Export tagged PDF" }).click();
  // The schedule has an open header/footer decision, so export asks first.
  await page.getByRole("button", { name: "Export anyway" }).click();
  await shot(page, name);
}

test("20 export running", async ({ page }) => {
  await exportWith(page, "20-export-running", { export_status: "exporting" });
});

test("21 export, machine checks passed", async ({ page }) => {
  const r: ExportResult = {
    machine_checks_passed: true,
    ua1_failed: {},
    writer_warnings: [],
    merged: ["List on pages 1-2", "Table on pages 2-3 (1 repeated header row)"],
    review: { elements: 27, checked: 27, figures_without_alt: 0, tables_without_headers: 0 },
    attestation_embedded: true,
  };
  await exportWith(page, "21-export-passed", { export_status: "exported", export_result: r });
});

test("22 export, failed rules and warnings", async ({ page }) => {
  const r: ExportResult = {
    machine_checks_passed: false,
    ua1_failed: {
      "7.21.4.1-1":
        "The font programs for all fonts used for rendering within a conforming file shall be embedded within that file, as defined in ISO 32000-1:2008, 9.9",
      "7.3-1": "Figure tags shall include an alternative representation or replacement text",
    },
    writer_warnings: [
      "element 14 (P, page 1): no text found inside its box; left as Artifact",
      "table 25: 2 cells overlap a spanned cell; kept the first",
    ],
    merged: ["Table on pages 2-3 (1 repeated header row)"],
  };
  await exportWith(page, "22-export-failed-rules", { export_status: "exported", export_result: r });
});

test("23 export, error", async ({ page }) => {
  await exportWith(page, "23-export-error", {
    export_status: "export_failed",
    export_result: { error: "writer: exited with code 1 (java.lang.OutOfMemoryError)" },
  });
});

// --- Workbench tools ---------------------------------------------------------------------------

test("25 review, needs-review filter", async ({ page }) => {
  await mockApi(page);
  await openReview(page, "syllabus");
  await page.getByRole("button", { name: /^Needs review/ }).click();
  await shot(page, "25-review-needs-review-filter");
});

test("26 review, keyboard help open", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await page.getByRole("button", { name: "Keyboard help" }).click();
  await shot(page, "26-review-keyboard-help");
});

test("27 review, boxes hidden", async ({ page }) => {
  await mockApi(page);
  await openReview(page);
  await page.getByRole("switch", { name: "Boxes" }).click();
  await shot(page, "27-review-boxes-hidden");
});

test("28 documents, table layout", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  await page.getByRole("button", { name: "Table" }).click();
  await shot(page, "28-documents-table-layout");
});

test("29 documents, delete confirmation", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  await page.getByRole("button", { name: "Delete syllabus_embedded_untagged.pdf" }).click();
  await shot(page, "29-documents-delete-confirm");
});

test("30 review, narrow window, inspector tab", async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 800 });
  await mockApi(page);
  await openReview(page, "syllabus");
  await page.getByRole("button", { name: "Inspector" }).click();
  await shot(page, "30-review-narrow-inspector-tab");
});

// --- Narrow window ------------------------------------------------------------------------------

test("24 review, narrow window", async ({ page }) => {
  await page.setViewportSize({ width: 1000, height: 800 });
  await mockApi(page);
  await openReview(page);
  await box(page, 2).click();
  await shot(page, "24-review-narrow");
});

test("31 documents, paged library", async ({ page }) => {
  const list = Array.from({ length: 15 }, (_, i) =>
    info(i % 2 ? "syllabus" : "schedule", {
      id: (i + 10).toString(16).padStart(2, "0").repeat(16),
      name: `course-handout-${String(i + 1).padStart(2, "0")}.pdf`,
    }),
  );
  await mockApi(page, { list });
  await page.goto("/");
  await page.getByRole("navigation", { name: "Document list pages" }).getByRole("button", { name: "Show next items" }).click();
  await shot(page, "31-documents-paged");
});


test("32 export, open decisions ask first", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/#/doc/${"b".repeat(32)}`); // syllabus: a figure without alt text, a flagged header
  await page.getByRole("heading", { name: /Page 1 of/ }).waitFor();
  await page.getByRole("button", { name: "Export tagged PDF" }).click();
  await page.getByRole("button", { name: "Review first" }).waitFor();
  await shot(page, "32-export-confirm-open-decisions");
});

test("33 review, table and text over the same words", async ({ page }) => {
  // Docling's failure mode on some real documents: paragraphs proposed over a table's rows.
  await mockApi(page, {
    edit: (r) => {
      const t = r.elements.findIndex((e) => e.type === "Table");
      const table = r.elements[t];
      const rows = new Map<number, { text: string[]; bbox: number[] }>();
      for (const c of table.cells ?? []) {
        if (!c.bbox) continue;
        const row = rows.get(c.row) ?? { text: [], bbox: [Infinity, Infinity, -Infinity, -Infinity] };
        row.text.push(c.text);
        row.bbox = [Math.min(row.bbox[0], c.bbox[0]), Math.min(row.bbox[1], c.bbox[1]), Math.max(row.bbox[2], c.bbox[2]), Math.max(row.bbox[3], c.bbox[3])];
        rows.set(c.row, row);
      }
      const paragraphs = [...rows.values()].slice(1, 4).map((row) => ({
        type: "P" as const,
        page: table.page,
        bbox: row.bbox as [number, number, number, number],
        text: row.text.join(" "),
      }));
      r.elements.splice(t + 1, 0, ...paragraphs);
      return r;
    },
  });
  await page.goto(`/#/doc/${"b".repeat(32)}`);
  await page.getByRole("heading", { name: /Page 1 of/ }).waitFor();
  await page.getByRole("button", { name: /^#10 P, reading order 10/ }).click();
  await page.getByRole("group", { name: "Two readings of the same text" }).waitFor();
  await shot(page, "33-review-table-text-overlap");
});

test("34 review, table header editor", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/#/doc/${"b".repeat(32)}`); // syllabus: the Grading table, 5×3
  await page.getByRole("heading", { name: /Page 1 of/ }).waitFor();
  await page.getByRole("button", { name: /^#8 Table, reading order 8/ }).click();
  await page.getByRole("group", { name: "Header columns at the left" }).getByRole("button", { name: "1" }).click();
  await page.getByRole("table", { name: /Preview/ }).scrollIntoViewIfNeeded();
  await shot(page, "34-review-table-headers");
});

test("35 review, elements checked", async ({ page }) => {
  await mockApi(page, {
    edit: (r) => {
      r.elements.slice(0, 6).forEach((e) => (e.confirmed = true));
      return r;
    },
  });
  await page.goto(`/#/doc/${"b".repeat(32)}`); // syllabus
  await page.getByRole("heading", { name: /Page 1 of/ }).waitFor();
  await page.getByRole("button", { name: /^#7 H1, reading order 7/ }).click();
  await shot(page, "35-review-checked");
});

test("36 review, list item editor", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/#/doc/${"b".repeat(32)}`); // syllabus: a 3-item list
  await page.getByRole("heading", { name: /Page 1 of/ }).waitFor();
  await page.getByRole("button", { name: /^#6 L, reading order 6/ }).click();
  await page.getByRole("list", { name: "List items" }).scrollIntoViewIfNeeded();
  await shot(page, "36-review-list-items");
});

test("37 review, box handles and edges", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/#/doc/${"b".repeat(32)}`); // syllabus
  await page.getByRole("heading", { name: /Page 1 of/ }).waitFor();
  await page.getByRole("button", { name: /^#3 P, reading order 3/ }).click();
  await page.getByText("Box position").click();
  await page.getByRole("button", { name: "Add box" }).click();
  await page.getByRole("button", { name: "Add box" }).click(); // off again: handles show only outside draw mode
  await shot(page, "37-review-box-handles");
});

test("38 review, drawing a new box", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/#/doc/${"b".repeat(32)}`); // syllabus
  await page.getByRole("heading", { name: /Page 1 of/ }).waitFor();
  await page.getByRole("button", { name: "Add box" }).click();
  const svg = await page.locator("svg.overlay").boundingBox();
  await page.mouse.move(svg!.x + svg!.width * 0.1, svg!.y + svg!.height * 0.66);
  await page.mouse.down();
  await page.mouse.move(svg!.x + svg!.width * 0.6, svg!.y + svg!.height * 0.74, { steps: 3 });
  await shot(page, "38-review-drawing-box");
  await page.mouse.up();
});

test("39 review, table grid editor", async ({ page }) => {
  await mockApi(page);
  await page.goto(`/#/doc/${"b".repeat(32)}`); // syllabus: the Grading table, 5×3
  await page.getByRole("heading", { name: /Page 1 of/ }).waitFor();
  await page.getByRole("button", { name: /^#8 Table, reading order 8/ }).click();
  const grid = page.getByRole("group", { name: "Fix the grid" });
  await grid.getByRole("combobox", { name: "Row" }).selectOption("3");
  await grid.getByRole("combobox", { name: "Column" }).selectOption("2");
  await grid.scrollIntoViewIfNeeded();
  await shot(page, "39-review-table-grid");
});

test("40 review, formula suggestion next to the page", async ({ page }) => {
  // The synthetic syllabus has no math: mark paragraph 3 as unreadable math to show the panel.
  await mockApi(page, {
    edit: (r) => {
      r.elements[2].review = [
        { code: "formula-unreadable", level: "decide", message: "Math whose characters don't read as text. Change its tag to Formula and describe it." },
      ];
      return r;
    },
  });
  await page.goto(`/#/doc/${"b".repeat(32)}`);
  await page.getByRole("heading", { name: /Page 1 of/ }).waitFor();
  await box(page, 3).click();
  const inspector = page.getByRole("region", { name: "Element inspector" });
  await inspector.getByRole("button", { name: "Suggest LaTeX" }).click();
  const rendered = inspector.getByRole("group", { name: "Your LaTeX, rendered" });
  await rendered.locator(".katex").waitFor();
  await rendered.scrollIntoViewIfNeeded();
  await shot(page, "40-review-formula-suggestion");
  await inspector.getByRole("button", { name: "Accept LaTeX" }).click();
  await inspector.getByText("LaTeX accepted").scrollIntoViewIfNeeded();
  await shot(page, "41-review-formula-accepted");
});

test("42 review, default language to confirm", async ({ page }) => {
  await mockApi(page, { edit: (r) => ({ ...r, lang: "en-US", lang_from: "default" }) });
  await openReview(page);
  await shot(page, "42-review-default-language");
});

test("43 review, font problems in the original", async ({ page }) => {
  await mockApi(page, { fonts: JSON.parse(readFileSync(repo("frontend/tests/fixtures/fonts.report.json"), "utf-8")) });
  await openReview(page);
  await page.getByRole("region", { name: /^Fonts/ }).scrollIntoViewIfNeeded();
  await shot(page, "43-review-font-problems");
});

/** The sample's elements as if they came from its own tags: one passage the tags leave out. */
const fromTags = (r: Reviewed) => ({
  elements: r.elements.map((e, i) =>
    i === 3
      ? {
          ...e,
          review: [
            {
              code: "not-in-original-tags",
              level: "decide",
              message:
                "The original's tags leave this text out, so a screen reader skips it. Keep it (check its type and place in the reading order), or delete it to leave it as decoration.",
            },
          ],
        }
      : { ...e, review: undefined },
  ),
  artifacts: r.artifacts,
  notes: [
    "2 paragraph or heading tags held no text (empty lines or drawings) and were left out.",
    "1 passage the tags leave out was added from the layout model, marked to decide.",
  ],
});

test("44 review, an already-tagged original", async ({ page }) => {
  await mockApi(page, {
    edit: (r) => ({ ...r, tags_choice: null, elements_from: "detected" }),
    tagsProposal: fromTags,
    existingTags: {
      tagged: true,
      marked: true,
      claims_pdfua: "1",
      creator: "Writer",
      producer: "LibreOffice 7.6",
      pages: 2,
      coverage: { tagged: 812, artifact: 96, untagged: 140, tagged_percent: 77.5, artifact_percent: 9.2, untagged_percent: 13.4 },
      elements: 64,
      types: { H1: 1, H2: 4, P: 40, Table: 1, L: 2, Figure: 2 },
      headings: 5,
      figures: 2,
      figures_without_alt: 1,
      tables: 1,
      lists: 2,
      custom_types: ["Title"],
      truncated: false,
      ua1_failed: {
        "7.3-1": "Figure tags shall include an alternative representation or replacement text",
        "7.2-34": "Natural language for text in page content shall be determined",
      },
    },
  });
  await openReview(page);
  await page.getByRole("region", { name: /^Existing tags/ }).getByText("Rules the original fails").click();
  await shot(page, "44-review-existing-tags");
  await page.getByRole("radio", { name: /^Keep the existing tags/ }).check();
  await page.getByRole("region", { name: "Export and checks" }).scrollIntoViewIfNeeded();
  await shot(page, "45-review-existing-tags-kept");
  await page.getByRole("radio", { name: /^Repair the existing tags/ }).click();
  await page.getByRole("radio", { name: /^Repair the existing tags/ }).and(page.locator(":checked")).waitFor();
  await box(page, 3).click();
  await shot(page, "46-review-existing-tags-repaired");
});

test("47 review, unreadable formulas read in the background", async ({ page }) => {
  const formula = (r: Reviewed, i: number) => ({
    ...r.elements[i],
    review: [{ code: "formula-unreadable", level: "decide" as const, message: "Math whose characters don't read as text." }],
  });
  await mockApi(page, {
    edit: (r) => ({
      ...r,
      formulas_choice: "model",
      elements: r.elements.map((e, i) => (i >= 5 && i < 9 ? formula(r, i) : e)),
    }),
    formulaPass: {
      state: "running", total: 3769, done: 412, failed: 3, model: "TexTeller", error: null,
      seconds_per_formula: 4.1, since: 0, results: [],
    },
  });
  await openReview(page);
  await page.getByRole("region", { name: /^Unreadable formulas/ }).scrollIntoViewIfNeeded();
  await shot(page, "47-review-formulas-in-background");
});

test("48 review, characters with no Unicode meaning given their text", async ({ page }) => {
  const square = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAEIAAABDCAAAAAANY4yRAAAAVElEQVR4nO3XoQ7AIAwA0Zbs/3+5iCbc7AYCcU9AECAODFmxa2yfEB6Bp6eKP7LHei2+6r3eCGwBW8AWsAVsAVvAFrAFbAFbwBawxdEW6bd/ueNpTctaBYMeVs0yAAAAAElFTkSuQmCC";
  const triangle = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAEIAAABCCAAAAADGP180AAABIElEQVR4nO3XW27EIBBE0TvZWGfl7exsojxs83JwFfmc/kZXR2As8XiyOm/LBV4JYS+2j9mKx+xQ35k2nn9PwjZZMksExFoiv7djKRFfiVhJ5O+pLCTiJxF+Io+Pw07Engg3kcU3aibiTISXyOqqWIkoE+Eksr5Lm5GIOhF6ItsrvcmJaBOhJrL/s2xiIvpEaInsC5cMbiO4YnAfwQWD+wguGAgIxgwEBGMGCoIhAwXBkIGEYMRAQjBioCEYMNAQDBiICHoGIoKegYqgY6Ai6BjICFoGMoKWgY6gYaAjaBgYCGoGBoKagYOgYuAgqBhYCEoGFoKSgYegYOAhKBiYCE4GJoKTgYvgYOAiOBjYCHYGNoKdMX3ezef14D7nH/biE5EetfnBQydTAAAAAElFTkSuQmCC";
  await mockApi(page, {
    edit: (r) => ({ ...r, characters: [{ font: "Symbols", code: 65, text: "\u25a0" }] }),
    fonts: {
      available: true,
      expected_rules: ["7.21.7-1"],
      truncated: false,
      problems: [
        {
          kind: "unicode", severity: "blocks reading", title: "Characters a screen reader cannot read",
          fonts: ["Symbols"], font_info: { Symbols: "Type3, embedded" }, rules: ["7.21.7-1"], pages: [1, 2],
          where: "page content", occurrences: 9, glyphs: 3,
          explanation: "Some characters drawn with these fonts have no Unicode meaning in the file. A screen reader will skip them or read them wrongly, and copy, search and reflow fail on them too. Tags cannot repair this.",
          action: "Best: re-export the PDF from the source document with current software (fonts that come with a full Unicode map). Otherwise, give each character the text it stands for: the export adds it to the font's Unicode map, so screen readers, copy and search get that text and this PDF/UA rule passes. The page does not change.",
        },
      ],
      characters: [
        { font: "Symbols", code: 65, pages: [1, 2], uses: 6, image: square, fixable: true, reason: null },
        { font: "Symbols", code: 66, pages: [2], uses: 2, image: triangle, fixable: true, reason: null },
        { font: "Symbols", code: 67, pages: [2], uses: 1, image: null, fixable: true, reason: null },
      ],
    },
  });
  await openReview(page);
  await page.getByRole("heading", { name: "Give each character its text" }).scrollIntoViewIfNeeded();
  await shot(page, "48-review-character-texts");
});

test("49 review, an empty header cell", async ({ page }) => {
  await mockApi(page, {
    edit: (r) => ({
      ...r,
      elements: r.elements.map((e) =>
        e.type === "Table"
          ? {
              ...e,
              cells: e.cells?.map((c) =>
                c.row === 0 && c.col === 0
                  ? { ...c, text: "" }
                  : c.row > 0 && c.col === 0
                    ? { ...c, header: "row" as const }
                    : c,
              ),
            }
          : e,
      ),
    }),
  });
  await page.goto(`/#/doc/${"b".repeat(32)}`); // syllabus: the Grading table
  await page.getByRole("heading", { name: /Page 1 of/ }).waitFor();
  await page.getByRole("button", { name: /^#8 Table, reading order 8/ }).click();
  await page.getByRole("list", { name: "Empty header cells" }).scrollIntoViewIfNeeded();
  await shot(page, "49-review-empty-header-cell");
});

test("50 review, a nested list", async ({ page }) => {
  await mockApi(page, {
    edit: (r) => ({
      ...r,
      elements: r.elements.map((e) =>
        e.type === "L"
          ? {
              ...e,
              items: e.items?.map((it, k) => (k === 1 ? { ...it, level: 1 } : it)),
              review: [
                {
                  code: "list-nested",
                  level: "confirm" as const,
                  message:
                    "1 of 3 items is indented further than an item before and read as a list inside that item. " +
                    "Check the levels: indent or outdent an item to fix one.",
                },
              ],
            }
          : e,
      ),
    }),
  });
  await page.goto(`/#/doc/${"b".repeat(32)}`); // syllabus: the course outcomes list
  await page.getByRole("heading", { name: /Page 1 of/ }).waitFor();
  await page.getByRole("button", { name: /^#6 L, reading order 6/ }).click();
  await page.getByRole("list", { name: "List items" }).scrollIntoViewIfNeeded();
  await shot(page, "50-review-nested-list");
});

test("53 a passage in another language, in the inspector and read as text", async ({ page }) => {
  await mockApi(page, {
    edit: (r) => ({
      ...r,
      elements: r.elements.map((e, i) =>
        i === 1
          ? {
              ...e,
              lang: "fr",
              text: "Le comité s'est réuni mardi pour discuter du nouveau plan.",
              review: [
                {
                  code: "lang-guessed",
                  level: "confirm" as const,
                  message:
                    "Reads as French. A screen reader is told to pronounce it that way, not in the document's language. Check that it is right.",
                },
              ],
            }
          : e,
      ),
    }),
  });
  await page.goto(`/#/doc/${"b".repeat(32)}`);
  await page.getByRole("heading", { name: /Page 1 of/ }).waitFor();
  await page.getByRole("button", { name: /^#2 /  }).first().click();
  await shot(page, "53-review-language");
  await page.getByRole("button", { name: "Select several" }).click();
  await shot(page, "53b-review-language-several");
  await page.getByRole("button", { name: "Read as text" }).click();
  await shot(page, "53c-review-language-read");
});
