import { beforeEach, describe, expect, it } from "vitest";
import { differing, linesOn, nextOpenPage, scanRuns } from "./scans";
import { useReview } from "./store";
import type { BBox, Element, RecognisedLine, Reviewed } from "./types";

const line = (page: number, y: number, text: string, over: Partial<RecognisedLine> = {}): RecognisedLine => ({ page, bbox: [100, y, 300, y + 12], text, ...over });
const cell = (col: number, x: number, text: string) => ({ row: 0, col, row_span: 1, col_span: 1, bbox: [x, 300, x + 100, 320] as BBox, header: null, text });
const doc = (elements: Element[], recognised: RecognisedLine[]): Reviewed => ({
  source: "x.pdf", title: "T", lang: "en", edits: [], dropped: [], artifacts: [], elements, recognised,
});
const state = () => useReview.getState();
const elements = () => state().reviewed!.elements;

describe("text read on scanned pages", () => {
  beforeEach(() =>
    state().load(
      doc(
        [
          { type: "P", page: 1, bbox: [90, 480, 310, 530], text: "The committee metin June. It agreed on a plan." },
          { type: "L", page: 1, bbox: [90, 390, 310, 420], items: [{ bbox: [90, 395, 310, 415], text: "• first itern" }] },
          { type: "Table", page: 1, bbox: [100, 300, 300, 320], cells: [cell(0, 100, "Essays"), cell(1, 200, "2O%")] },
          { type: "P", page: 2, bbox: [90, 480, 310, 530], text: "The committee metin June." },
        ],
        [
          line(1, 510, "The committee metin June."),
          line(1, 490, "It agreed on a plan."),
          line(1, 400, "• first itern"),
          line(1, 305, "Essays 2O%"),
          line(3, 100, "x", { left_out: true }),
        ],
      ),
    ),
  );

  it("a corrected line changes the element it is part of, on its page only", () => {
    state().setLine(0, "The committee met  in June.", true);
    expect(elements()[0].text).toBe("The committee met in June. It agreed on a plan.");
    expect(elements()[3].text).toBe("The committee metin June.");
    expect(state().reviewed!.recognised![0]).toMatchObject({ text: "The committee met in June.", read: "The committee metin June.", checked: true });
    expect(state().reviewed!.edits).toEqual(['scanned page 1: line corrected: "The committee metin June." is "The committee met in June."']);
    state().undo();
    expect(elements()[0].text).toBe("The committee metin June. It agreed on a plan.");
    state().setLine(2, "• first item", false);
    expect(elements()[1].items![0].text).toBe("• first item");
  });

  it("text that was joined otherwise is put together again; a line over several cells is not", () => {
    state().setLine(1, "It agreed on aplan.", false);
    const other = structuredClone(state().reviewed!);
    other.elements[0].text = "The committee metin June. It agreed on a-plan.";
    state().load(other);
    state().setLine(1, "It agreed on a plan.", false);
    expect(elements()[0].text).toBe("The committee metin June. It agreed on a plan.");
    expect(state().reviewed!.recognised![1].read).toBeUndefined(); // as it was read at first
    state().setLine(3, "Essays 20%", true);
    expect(elements()[2].cells!.map((c) => c.text)).toEqual(["Essays", "2O%"]);
  });

  it("an emptied line is not text", () => {
    state().setLine(1, "  ", true);
    expect(elements()[0].text).toBe("The committee metin June.");
    expect(scanRuns(state().reviewed!.recognised, 1)!.some((r) => r.text === "agreed")).toBe(false);
  });

  it("a page is compared in one step, and the next one with open lines is found", () => {
    const lines = state().reviewed!.recognised;
    expect(linesOn(lines, 3)).toEqual([]);
    expect(nextOpenPage([line(1, 1, "a"), line(4, 1, "b"), line(6, 1, "c", { checked: true })], 4)).toBe(1);
    expect(nextOpenPage(lines, 1)).toBeNull();
    state().checkLines([0, 1, 2, 3, 4]);
    expect(state().reviewed!.edits).toEqual(["scanned page 1: 4 lines compared"]);
    state().checkLines([0]);
    expect(state().undoStack).toHaveLength(1);
  });

  it("proposals made with the first reading get the corrections", () => {
    state().setLine(0, "The committee met in June.", true);
    state().startFrom("detected", { elements: [{ type: "P", page: 1, bbox: [90, 500, 310, 530], text: "The committee metin June." }], artifacts: [], notes: [] }, "retag");
    expect(elements()[0].text).toBe("The committee met in June.");
  });

  it("words are found where they are on the page", () => {
    const runs = scanRuns([line(1, 100, "ab cdef")], 1)!;
    expect(runs.map((r) => r.text)).toEqual(["ab", "cdef"]);
    expect(runs[0].x).toBeCloseTo(100 + (200 * 1) / 7);
    expect(runs[1]).toMatchObject({ y: 106 });
    expect(scanRuns([], 1)).toBeNull();
  });

  it("two readings are compared word by word", () => {
    expect(differing("met in June in", "metin June in").map((w) => w.differs)).toEqual([true, false, false, true]);
  });
});
