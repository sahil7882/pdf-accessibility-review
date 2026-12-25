import { describe, expect, it } from "vitest";
import { elementsIn, readCells, readingOf, writtenLevels } from "./reading";
import type { Element, TableCell } from "./types";

const el = (over: Partial<Element>): Element => ({ type: "P", page: 1, bbox: [0, 0, 1, 1], ...over });
const items = (...texts: [string, number?][]) => texts.map(([text, level]) => ({ bbox: [0, 0, 1, 1] as Element["bbox"], text, ...(level ? { level } : {}) }));
const cell = (row: number, col: number, text: string, header: TableCell["header"] = null, over: Partial<TableCell> = {}): TableCell => ({
  row, col, row_span: 1, col_span: 1, bbox: null, header, text, ...over,
});
const headers = (cells: TableCell[]) => readCells(cells).map((r) => r.map((c) => c.headers.join("/")));

describe("writtenLevels", () => {
  // What the pinned tagging engine wrote for these levels.
  it.each([
    [[1, 3, 3, 2, 4, 6, 1, 3, 5, 2, 3, 1, 4, 1, 3], [1, 2, 2, 1, 2, 3, 1, 2, 3, 1, 2, 1, 2, 1, 2]],
    [[3, 2, 1, 3, 4, 2, 5, 5, 6, 3, 1, 2, 2, 3, 2], [1, 1, 1, 2, 3, 1, 2, 2, 3, 1, 1, 2, 2, 3, 2]],
    [[2, 4, 4, 3, 2, 1, 6, 6, 4, 5, 2, 2, 3, 2, 4], [1, 2, 2, 1, 1, 1, 2, 2, 1, 2, 1, 1, 2, 1, 2]],
  ])("%j", (set, written) => expect(writtenLevels(set)).toEqual(written));
});

describe("readCells", () => {
  it("one header row and one header column", () => {
    expect(headers([cell(0, 0, "Part", "column"), cell(0, 1, "Weight", "column"), cell(1, 0, "Essay", "row"), cell(1, 1, "20%")])).toEqual([
      ["", ""],
      ["Part", "Weight/Essay"],
    ]);
  });
  it("two header rows with a spanning header, and an empty header that stands for something", () => {
    expect(
      headers([
        cell(0, 0, "", "column", { row_span: 2, header_text: "Item" }), cell(0, 1, "Budget", "column", { col_span: 2 }),
        cell(1, 1, "2026", "column"), cell(1, 2, "2027", "column"),
        cell(2, 0, "Rent"), cell(2, 1, "5"), cell(2, 2, "6"),
      ]),
    ).toEqual([["", ""], ["Budget", "Budget"], ["Item", "Budget/2026", "Budget/2027"]]);
  });
});

describe("readingOf", () => {
  it("counts the items of each list, nested ones too, across pages and with blocks in items", () => {
    const [list, after, ...rest] = readingOf([
      el({ type: "L", items: items(["a"], ["a1", 1], ["a2", 1], ["b"]) }),
      el({ text: "inside  b", in_item: true }),
      el({ type: "L", page: 2, continues: true, items: items(["b1", 1], ["c"]) }),
      el({ text: "after", page: 2, in_item: false }),
    ]);
    if (list.kind !== "list") throw new Error(list.kind);
    expect(list.items.map((i) => [i.text, i.opens])).toEqual([["a", 3], ["a1", 2], ["a2", undefined], ["b", undefined], ["b1", 1], ["c", undefined]]);
    expect(list.items[3].blocks).toMatchObject([{ kind: "text", text: "inside b", index: 1 }]);
    expect(elementsIn(list)).toEqual([0, 2, 1]);
    expect(after).toMatchObject({ kind: "text", text: "after", index: 3 });
    expect(rest).toEqual([]);
  });

  it("joins a table over pages, reads its repeated header once, and reads what lies between after it", () => {
    const part = (texts: string[], page: number, over: Partial<Element> = {}) =>
      el({ type: "Table", page, rows: texts.length + 1, cols: 1, cells: [cell(0, 0, "Name", "column"), ...texts.map((t, i) => cell(i + 1, 0, t))], ...over });
    const blocks = readingOf([part(["x"], 1), el({ text: "note" }), part(["y"], 2, { continues: true, repeat_header_rows: 1 })]);
    expect(blocks.map((b) => b.kind)).toEqual(["table", "text"]);
    expect(blocks[0]).toMatchObject({ parts: [0, 2], headers: true, rows: [[{ text: "Name" }], [{ text: "x", headers: ["Name"] }], [{ text: "y", headers: ["Name"] }]] });
  });

  it("a block that says it is in an item, without a list before it, stays on its own", () => {
    expect(readingOf([el({ type: "L", items: items(["a"]) }), el({ type: "H", level: 3, text: "h" }), el({ text: "p", in_item: true })]).map((b) => b.kind)).toEqual(["list", "heading", "text"]);
  });
});
