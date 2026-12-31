import { describe, expect, it } from "vitest";
import { furnitureGroups, headerPattern, notesFor, openDecisions, pageRanges, pagesText, reviewCounts, summary, tableOfCaption, tableOverlaps, tagOf } from "./review";
import type { Artifact, Element } from "./types";
import { pageSlice } from "./components/Pager";

const box: [number, number, number, number] = [0, 0, 10, 10];
// Each call a fresh box below the last, so fixtures don't overlap unless a test means them to.
let row = 0;
const next = (): [number, number, number, number] => [0, (row += 20), 10, row + 10];
const h = (level: number): Element => ({ type: "H", level, page: 1, bbox: next(), text: `H${level}` });

describe("summary", () => {
  it("describes lists, tables and figures, which carry no text of their own", () => {
    expect(summary({ type: "L", page: 1, bbox: box, items: [{ bbox: next(), text: "First" }, { bbox: next(), text: "Second" }] })).toBe(
      "2 items: First",
    );
    const cell = (col: number, text: string, header: "column" | null) => ({
      row: 0, col, row_span: 1, col_span: 1, bbox: null, header, text,
    });
    expect(
      summary({ type: "Table", page: 1, bbox: box, rows: 12, cols: 2, cells: [cell(0, "Week", "column"), cell(1, "Topic", "column")] }),
    ).toBe("12×2: Week | Topic");
    expect(summary({ type: "Table", page: 1, bbox: box, rows: 3, cols: 3, cells: [] })).toBe("3×3, no header cells");
    expect(summary({ type: "Figure", page: 1, bbox: box })).toBe("(no alt text)");
    expect(summary({ type: "Figure", page: 1, bbox: box, alt: " Bar chart " })).toBe("Bar chart");
  });
});

describe("tableOfCaption", () => {
  const at = (type: Element["type"], y0: number, y1: number, over: Partial<Element> = {}): Element => ({
    type, page: 1, bbox: [70, y0, 370, y1], ...over,
  });
  const cap = (y: number, text = "Costs", over: Partial<Element> = {}) => at("P", y, y + 12, { role: "Caption", text, ...over });
  const table = at("Table", 560, 610);

  // The same cases as the export's own rule (test_semantic_tags.py).
  it.each<[string, Element[], number, number | null]>([
    ["after its table", [table, cap(540)], 1, 0],
    ["before its table", [cap(615), table], 0, 1],
    ["the table is nearer than the figure", [at("Figure", 660, 800), cap(615), table], 1, 2],
    ["the figure is nearer than the table", [at("Figure", 660, 800), cap(645), table], 1, null],
    ["its words name a figure", [table, cap(540, "Fig. 2: Costs")], 1, null],
    ["something in between", [cap(615), at("P", 612, 614), table], 0, null],
    ["another page", [cap(615, "Costs", { page: 2 }), table], 0, null],
    ["between two parts of a table", [table, cap(540), { ...table, continues: true }], 1, null],
    ["not a caption", [table, at("P", 540, 552, { text: "Costs" })], 1, null],
  ])("%s", (_, elements, index, expected) => expect(tableOfCaption(elements, index)).toBe(expected));

  it("a role is the tag the reviewer sees", () => {
    expect(tagOf(cap(1))).toBe("Caption");
    expect(tagOf(at("Figure", 0, 1, { role: "Formula" }))).toBe("Formula");
  });
});

describe("notesFor", () => {
  it("flags a figure without alt text and a table without headers as decisions", () => {
    const [fig, table] = notesFor([
      { type: "Figure", page: 1, bbox: box },
      { type: "Table", page: 1, bbox: box, cells: [] },
    ]);
    expect(fig.map((n) => [n.code, n.level])).toEqual([["figure-no-alt", "decide"]]);
    expect(table.map((n) => n.code)).toEqual(["table-no-headers"]);
  });

  it("notes skipped heading levels and a second H1", () => {
    const notes = notesFor([h(1), h(3), h(2), h(1)]);
    expect(notes.map((n) => n.map((x) => x.code))).toEqual([[], ["heading-skip"], [], ["heading-another-h1"]]);
  });

  it("counts what must be decided apart from what is only worth a check", () => {
    const flag = { code: "code-guessed", level: "confirm" as const, message: "?" };
    const figure: Element = { type: "Figure", page: 1, bbox: next(), review: [flag] }; // both kinds: to decide
    expect(reviewCounts([h(1), h(3), figure, h(1)])).toEqual({ decide: 1, check: 2 });
    expect(reviewCounts([h(1), h(2)])).toEqual({ decide: 0, check: 0 });
  });

  it("keeps the pipeline's flags and does not duplicate them", () => {
    const flag = { code: "figure-no-alt", level: "decide" as const, message: "from the pipeline" };
    const [notes] = notesFor([{ type: "Figure", page: 1, bbox: box, review: [flag] }]);
    expect(notes).toEqual([flag]);
  });
});

describe("furnitureGroups", () => {
  it("groups repeated headers and footers and lists flagged groups first", () => {
    const a = (page: number, text: string, extra: Partial<Artifact> = {}): Artifact => ({
      kind: "page_footer", page, bbox: next(), text, ...extra,
    });
    const groups = furnitureGroups([
      a(1, "Page 1"),
      a(1, "Notice", { group: "g1", review: [{ code: "furniture-has-content", level: "decide", message: "m" }] }),
      a(2, "Notice", { group: "g1" }),
    ]);
    expect(groups.map((g) => [g.text, g.pages, g.indexes])).toEqual([
      ["Notice", [1, 2], [1, 2]],
      ["Page 1", [1], [0]],
    ]);
    expect(groups[0].kind).toBe("footer");
  });
});

describe("pageRanges", () => {
  it("collapses runs and drops duplicates", () => {
    expect(pageRanges([7, 1, 2, 3, 4, 9, 4])).toBe("1–4, 7, 9");
    expect(pageRanges([5])).toBe("5");
  });
});

describe("notesFor cache", () => {
  it("returns the same notes for the same element list", () => {
    const elements = [{ type: "Figure", page: 1, bbox: [0, 0, 1, 1] }] as never[];
    expect(notesFor(elements)).toBe(notesFor(elements));
  });
});

describe("pageSlice", () => {
  it("clamps the page and gives the slice bounds", () => {
    expect(pageSlice(250, 100, 0)).toEqual({ pages: 3, current: 0, start: 0, end: 100 });
    expect(pageSlice(250, 100, 2)).toEqual({ pages: 3, current: 2, start: 200, end: 250 });
    expect(pageSlice(250, 100, 9)).toEqual({ pages: 3, current: 2, start: 200, end: 250 });
    expect(pageSlice(0, 100, 0)).toEqual({ pages: 1, current: 0, start: 0, end: 0 });
  });
});

describe("pagesText", () => {
  it("names one page, short ranges, or the span of scattered pages", () => {
    expect(pagesText([4])).toBe("page 4");
    expect(pagesText([1, 2, 3, 7])).toBe("pages 1–3, 7");
    expect(pagesText([2, 4, 6, 8, 10])).toBe("pages 2–10 (5 pages)");
  });
});

describe("openDecisions", () => {
  const fig = (alt?: string): Element => ({ type: "Figure", page: 1, bbox: next(), alt });
  it("counts decisions by kind and points at the first element", () => {
    const elements: Element[] = [
      { type: "P", page: 1, bbox: next(), text: "x" },
      fig(),
      fig("A chart"),
      { type: "Table", page: 2, bbox: [200, 200, 300, 300], rows: 1, cols: 1, cells: [] },
      { type: "P", page: 2, bbox: next(), text: "y", review: [{ code: "maybe-heading", level: "decide", message: "m" }] },
      { type: "P", page: 2, bbox: next(), text: "z", review: [{ code: "x", level: "confirm", message: "m" }] },
    ];
    const artifacts: Artifact[] = [
      { kind: "page_header", page: 1, bbox: next(), text: "Notice", review: [{ code: "c", level: "decide", message: "m" }] },
      { kind: "page_footer", page: 1, bbox: next(), text: "1" },
    ];
    const open = openDecisions(elements, artifacts);
    expect(open.total).toBe(4);
    expect(open.first).toBe(1);
    expect(open.lines).toEqual([
      "1 figure without alt text",
      "1 table without header cells",
      "1 element the detector asks you to decide on",
      "1 header or footer that may be real content",
    ]);
  });
  it("is empty when nothing is open", () => {
    expect(openDecisions([fig("ok")], [])).toEqual({ total: 0, first: null, lines: [], language: false, scans: null, tags: false, fields: false });
  });

  it("asks about recognised text nobody compared, once for all scanned pages", () => {
    const line = (page: number, over = {}) => ({ page, bbox: [0, 0, 9, 9] as [number, number, number, number], text: "x", ...over });
    const recognised = [line(1, { checked: true }), line(4), line(3), line(2, { left_out: true })];
    const open = openDecisions([fig("ok")], [], { recognised });
    expect(open.lines).toEqual(["the text of 2 scanned pages: read by a model, compare it with the page"]);
    expect(open).toMatchObject({ total: 1, scans: 3 });
    expect(openDecisions([fig("ok")], [], { recognised, tagsChoice: "keep" }).total).toBe(0);
    expect(openDecisions([fig("ok")], [], { recognised: [recognised[0], recognised[3]] }).total).toBe(0);
  });

  it("counts a default language nobody confirmed as one decision", () => {
    expect(openDecisions([fig("ok")], [], { langGuessed: true })).toEqual({
      total: 1,
      first: null,
      lines: ["the document language: a guess to confirm"],
      language: true,
      scans: null,
      tags: false,
      fields: false,
    });
  });

  it("asks what to do with an original's tags until someone decides", () => {
    const open = openDecisions([fig()], [], { tagsChoice: null });
    expect(open.tags).toBe(true);
    expect(open.lines).toEqual(["what to do with the existing tags", "1 figure without alt text"]);
    expect(open.total).toBe(2);
    expect(openDecisions([fig()], [], { tagsChoice: "retag" }).tags).toBe(false);
  });

  it("counts only document decisions when the original's tags are kept", () => {
    // The elements are not written: a figure without alt text in them is not a decision.
    expect(openDecisions([fig()], [], { tagsChoice: "keep", langGuessed: true })).toEqual({
      total: 1,
      first: null,
      lines: ["the document language: a guess to confirm"],
      language: true,
      scans: null,
      tags: false,
      fields: false,
    });
  });
});

describe("table overlaps", () => {
  const table: Element = {
    type: "Table", page: 1, bbox: [100, 100, 400, 300], rows: 2, cols: 2,
    cells: [{ row: 0, col: 0, text: "Name", header: "column", bbox: [100, 250, 250, 300] }],
  } as Element;
  const inside: Element = { type: "P", page: 1, bbox: [110, 200, 390, 240], text: "Ada 1815" };
  const mostlyOut: Element = { type: "P", page: 1, bbox: [100, 280, 400, 380], text: "Caption above" };
  const otherPage: Element = { type: "P", page: 2, bbox: [110, 200, 390, 240], text: "Ada 1815" };

  it("finds text mostly inside a table on the same page", () => {
    const o = tableOverlaps([table, inside, mostlyOut, otherPage]);
    expect([...o.byTable]).toEqual([[0, [1]]]);
    expect([...o.byText]).toEqual([[1, 0]]);
  });

  it("notes both sides and counts one decision per table", () => {
    const elements = [inside, table];
    const notes = notesFor(elements);
    expect(notes[0].map((n) => n.code)).toEqual(["overlaps-table"]);
    expect(notes[0][0].message).toContain("table #2");
    expect(notes[1].map((n) => n.code)).toEqual(["overlaps-text"]);
    expect(notes[1][0].message).toContain("Another element (#1)");
    const open = openDecisions(elements, []);
    expect(open.lines).toEqual(["1 table whose text is also tagged as text"]);
    expect(open.total).toBe(1);
    expect(open.first).toBe(0);
  });
});

describe("headerPattern", () => {
  const grid = (kinds: (string | null)[][]): Element => ({
    type: "Table", page: 1, bbox: box, rows: kinds.length, cols: kinds[0].length,
    cells: kinds.flatMap((r, row) =>
      r.map((k, col) => ({ row, col, row_span: 1, col_span: 1, bbox: null, header: k as "column" | "row" | null, text: `${row}${col}` })),
    ),
  });
  it("reads header rows on top and header columns at the left", () => {
    expect(headerPattern(grid([["column", "column"], [null, null]]))).toEqual({ rows: 1, cols: 0 });
    expect(headerPattern(grid([["column", "column"], ["row", null], ["row", null]]))).toEqual({ rows: 1, cols: 1 });
    expect(headerPattern(grid([["row", null], ["row", null]]))).toEqual({ rows: 0, cols: 1 });
    expect(headerPattern(grid([[null, null], [null, null]]))).toEqual({ rows: 0, cols: 0 });
  });
  it("returns null for headers outside the pattern", () => {
    expect(headerPattern(grid([[null, "column"], [null, null]]))).toBeNull();
    expect(headerPattern(grid([["column", null], [null, null]]))).toBeNull();
  });
  it("an empty corner made a data cell still fits the pattern", () => {
    const t = grid([[null, "column"], ["row", null]]);
    t.cells![0].text = "";
    expect(headerPattern(t)).toEqual({ rows: 1, cols: 1 });
  });
});

describe("checked elements", () => {
  it("drop check notes and detector flags, keep what needs an edit", () => {
    const flagged: Element = {
      type: "H", level: 3, page: 1, bbox: next(), text: "Skip", confirmed: true,
      review: [{ code: "maybe-heading", level: "decide", message: "m" }],
    };
    const figure: Element = { type: "Figure", page: 1, bbox: box, confirmed: true };
    const notes = notesFor([{ type: "H", level: 1, page: 1, bbox: next(), text: "Title" }, flagged, figure]);
    expect(notes[1]).toEqual([]);
    expect(notes[2].map((n) => n.code)).toEqual(["figure-no-alt"]);
  });
});

describe("text boxes over each other", () => {
  const p = (bbox: [number, number, number, number], page = 1): Element => ({ type: "P", page, bbox, text: "t" });
  it("notes the later element when most of a box lies on an earlier one", () => {
    const notes = notesFor([p([0, 0, 100, 100]), p([10, 10, 90, 60]), p([0, 200, 100, 300]), p([10, 10, 90, 60], 2)]);
    expect(notes.map((n) => n.map((x) => x.code))).toEqual([[], ["overlaps-element"], [], []]);
    expect(notes[1][0].message).toContain("#1");
  });
  it("ignores a small overlap and figures", () => {
    const fig: Element = { type: "Figure", page: 1, bbox: [0, 0, 100, 100], alt: "a" };
    const notes = notesFor([p([0, 0, 100, 100]), p([0, 90, 100, 190]), fig]);
    expect(notes.flat().map((n) => n.code)).toEqual([]);
  });
});
