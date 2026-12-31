import { describe, expect, it } from "vitest";
import { gridProblems, mergeWithNext, middleOf, splitCell, splitInTwo, type Grid } from "./tableGrid";
import type { BBox, TableCell } from "./types";

// A 3×2 table, rows 20 pt tall from y = 300 down, columns 100 pt wide from x = 0.
const box = (row: number, col: number, rows = 1, cols = 1): BBox => [
  col * 100,
  300 - (row + rows) * 20,
  (col + cols) * 100,
  300 - row * 20,
];
const cell = (row: number, col: number, text: string, extra: Partial<TableCell> = {}): TableCell => ({
  row, col, row_span: 1, col_span: 1, bbox: box(row, col, extra.row_span, extra.col_span), header: null, text, ...extra,
});
const grid = (): Grid => ({
  rows: 3,
  cols: 2,
  cells: [
    cell(0, 0, "Name", { header: "column" }), cell(0, 1, "Note", { header: "column" }),
    cell(1, 0, "Ada"), cell(1, 1, "wrote the first"),
    cell(2, 0, ""), cell(2, 1, "program"),
  ],
});
const texts = (g: Grid) => g.cells.map((c) => `${c.row},${c.col}:${c.text}`);

describe("mergeWithNext", () => {
  it("joins a wrapped row into the row above", () => {
    const g = mergeWithNext(grid(), "row", 1)!;
    expect(g.rows).toBe(2);
    expect(texts(g)).toEqual(["0,0:Name", "0,1:Note", "1,0:Ada", "1,1:wrote the first program"]);
    expect(g.cells[3].bbox).toEqual([100, 240, 200, 280]);
    expect(gridProblems(g)).toEqual([]);
  });

  it("reads the text under the merged box when it can", () => {
    const g = mergeWithNext(grid(), "row", 1, (b) => `text in ${b.join(",")}`)!;
    expect(g.cells[3].text).toBe("text in 100,240,200,280");
  });

  it("merges columns, keeping the header of the first cell", () => {
    const g = mergeWithNext(grid(), "col", 0)!;
    expect(g.cols).toBe(1);
    expect(texts(g)).toEqual(["0,0:Name Note", "1,0:Ada wrote the first", "2,0:program"]);
    expect(g.cells[0].header).toBe("column");
    expect(gridProblems(g)).toEqual([]);
  });

  it("keeps a span over both rows as it is and shrinks it", () => {
    const g0: Grid = {
      rows: 3, cols: 2,
      cells: [cell(0, 0, "Group", { row_span: 3 }), cell(0, 1, "a"), cell(1, 1, "b"), cell(2, 1, "c")],
    };
    const g = mergeWithNext(g0, "row", 1)!;
    expect(texts(g)).toEqual(["0,0:Group", "0,1:a", "1,1:b c"]);
    expect(g.cells[0].row_span).toBe(2);
    expect(gridProblems(g)).toEqual([]);
  });

  it("pulls a neighbour along when a span crosses the stripe", () => {
    const g0: Grid = {
      rows: 3, cols: 2,
      cells: [cell(0, 0, "A", { row_span: 2 }), cell(0, 1, "a"), cell(1, 1, "b"), cell(2, 0, "C"), cell(2, 1, "c")],
    };
    const g = mergeWithNext(g0, "row", 1)!; // row 1 col 0 belongs to A, which starts on row 0
    expect(g.rows).toBe(2);
    expect(texts(g)).toEqual(["0,0:A C", "0,1:a", "1,1:b c"]);
    expect(g.cells[0].row_span).toBe(2);
    expect(gridProblems(g)).toEqual([]);
  });

  it("moves a cell up that has nothing above it", () => {
    // An empty top-left corner; rows [–, Q1], [North, 5], [South, 7].
    const g0: Grid = {
      rows: 3, cols: 2,
      cells: [cell(0, 1, "Q1"), cell(1, 0, "North"), cell(1, 1, "5"), cell(2, 0, "South"), cell(2, 1, "7")],
    };
    const g = mergeWithNext(g0, "row", 0)!;
    expect(texts(g)).toEqual(["0,0:North", "0,1:Q1 5", "1,0:South", "1,1:7"]);
    expect(gridProblems(g)).toEqual([]);
    // The last two rows: the cell must not end up below the table.
    const last = mergeWithNext({ ...g0, cells: g0.cells.filter((c) => c.text !== "North") }, "row", 1)!;
    expect(texts(last)).toEqual(["0,1:Q1", "1,0:South", "1,1:5 7"]);
    expect(gridProblems(last)).toEqual([]);
  });

  it("moves a spanning cell left that has nothing beside it", () => {
    const g0: Grid = { rows: 2, cols: 3, cells: [cell(0, 0, "a"), cell(0, 1, "b"), cell(0, 2, "c"), cell(1, 1, "wide", { col_span: 2 })] };
    const g = mergeWithNext(g0, "col", 0)!;
    expect(texts(g)).toEqual(["0,0:a b", "0,1:c", "1,0:wide"]);
    expect(g.cells[2].col_span).toBe(2);
    expect(gridProblems(g)).toEqual([]);
  });

  it("refuses the last line and a 1×1 result", () => {
    expect(mergeWithNext(grid(), "row", 2)).toBeNull();
    expect(mergeWithNext({ rows: 2, cols: 1, cells: [cell(0, 0, "a"), cell(1, 0, "b")] }, "row", 0)).toBeNull();
  });
});

describe("splitInTwo", () => {
  it("cuts a row at its middle; each part takes the text under it", () => {
    const merged = mergeWithNext(grid(), "row", 1)!;
    expect(middleOf(merged, "row", 1)).toBe(260);
    const g = splitInTwo(merged, "row", 1, undefined, (b) => (b[1] >= 260 ? "upper" : "lower"))!;
    expect(g.rows).toBe(3);
    expect(texts(g)).toEqual(["0,0:Name", "0,1:Note", "1,0:upper", "1,1:upper", "2,0:lower", "2,1:lower"]);
    expect(g.cells[3].bbox).toEqual([100, 260, 200, 280]);
    expect(g.cells[5].bbox).toEqual([100, 240, 200, 260]);
    expect(gridProblems(g)).toEqual([]);
  });

  it("without the page, the upper part keeps the text", () => {
    const g = splitInTwo(grid(), "row", 0)!;
    expect(texts(g).slice(0, 4)).toEqual(["0,0:Name", "0,1:Note", "1,0:", "1,1:"]);
    expect(g.cells[2].header).toBe("column"); // a split header row is still header
  });

  it("grows a span across the line and cuts columns left/right", () => {
    const g0: Grid = { rows: 2, cols: 2, cells: [cell(0, 0, "Title", { col_span: 2 }), cell(1, 0, "x"), cell(1, 1, "y")] };
    const g = splitInTwo(g0, "col", 0, 50)!;
    expect(g.cols).toBe(3);
    expect(g.cells[0].col_span).toBe(3);
    expect(texts(g)).toEqual(["0,0:Title", "1,0:x", "1,1:", "1,2:y"]);
    expect(g.cells[1].bbox).toEqual([0, 260, 50, 280]);
    expect(g.cells[2].bbox).toEqual([50, 260, 100, 280]);
    expect(gridProblems(g)).toEqual([]);
  });

  it("puts a box that lies wholly on one side there, with an empty cell on the other", () => {
    const g = splitInTwo(grid(), "row", 1, 300)!; // above the whole row
    expect(g.cells.filter((c) => c.row === 1).map((c) => c.bbox)).toEqual([null, null]);
    expect(g.cells.filter((c) => c.row === 2).map((c) => c.text)).toEqual(["Ada", "wrote the first"]);
    expect(gridProblems(g)).toEqual([]);
  });
});

describe("splitCell", () => {
  it("gives a merged cell back its slots, sharing out the box", () => {
    const g0: Grid = { rows: 2, cols: 2, cells: [cell(0, 0, "Title", { col_span: 2 }), cell(1, 0, "x"), cell(1, 1, "y")] };
    const g = splitCell(g0, 0)!;
    expect(texts(g)).toEqual(["0,0:Title", "0,1:", "1,0:x", "1,1:y"]);
    expect(g.cells[1].bbox).toEqual([100, 280, 200, 300]);
    expect(gridProblems(g)).toEqual([]);
    expect(splitCell(g, 0)).toBeNull();
  });
});

describe("gridProblems", () => {
  it("finds two cells on one slot and spans past the edge", () => {
    expect(gridProblems({ rows: 1, cols: 2, cells: [cell(0, 0, "a", { col_span: 2 }), cell(0, 1, "b")] })).toEqual([
      "slot (0, 1) has two cells",
    ]);
    expect(gridProblems({ rows: 1, cols: 1, cells: [cell(0, 0, "a", { col_span: 2 })] })).toEqual([
      "cell 0 reaches outside the grid at (0, 1)",
    ]);
  });
});

describe("any sequence of edits", () => {
  it.each([["full tables", 0], ["tables with empty places", 3]])("keeps %s in order: no slot has two cells, no text is lost", (_, holes) => {
    let seed = 7;
    const rand = (n: number) => {
      seed = (seed * 1103515245 + 12345) % 2147483648;
      return seed % n;
    };
    for (let run = 0; run < 300; run++) {
      const rows = 2 + rand(4);
      const cols = 2 + rand(3);
      let g: Grid = {
        rows,
        cols,
        cells: Array.from({ length: rows * cols }, (_, i) => cell(Math.floor(i / cols), i % cols, `t${i}`)).filter(
          () => !holes || rand(holes) > 0,
        ),
      };
      const words = (x: Grid) => x.cells.flatMap((c) => c.text.split(" ")).filter(Boolean).sort();
      const before = words(g);
      for (let step = 0; step < 12; step++) {
        const axis = rand(2) ? "row" : "col";
        const n = axis === "row" ? g.rows : g.cols;
        const op = rand(3);
        const next =
          op === 0
            ? mergeWithNext(g, axis, rand(n))
            : op === 1
              ? splitInTwo(g, axis, rand(n))
              : splitCell(g, rand(g.cells.length));
        if (!next) continue;
        g = next;
        expect(gridProblems(g)).toEqual([]);
        expect(words(g)).toEqual(before);
        const covered = g.cells.reduce((sum, c) => sum + c.row_span * c.col_span, 0);
        if (!holes) expect(covered).toBe(g.rows * g.cols);
      }
    }
  });
});
