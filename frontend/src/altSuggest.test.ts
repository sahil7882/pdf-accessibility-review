import { describe, expect, it } from "vitest";
import { altFrom, nearbyText } from "./components/AltSuggestPanel";
import type { Element } from "./types";

const el = (type: Element["type"], page: number, text: string): Element => ({ type, page, bbox: [0, 0, 10, 10], text });

describe("nearbyText", () => {
  it("takes the text just before and after the figure on its page", () => {
    const elements = [el("H", 1, "Results"), el("Figure", 1, ""), el("P", 1, "Figure 1. Enrolment."), el("P", 1, "Later.")];
    expect(nearbyText(elements, 1)).toBe("Results\nFigure 1. Enrolment.");
  });
  it("skips neighbours on another page, other figures and empty text", () => {
    const elements = [el("P", 1, "Page one."), el("Figure", 2, ""), el("Figure", 2, ""), el("P", 2, "  ")];
    expect(nearbyText(elements, 1)).toBe("");
  });
  it("caps each neighbour", () => {
    const elements = [el("Figure", 1, ""), el("P", 1, "x".repeat(5000))];
    expect(nearbyText(elements, 0)).toHaveLength(1000);
  });
});

describe("altFrom", () => {
  it("adds the longer description only when kept", () => {
    expect(altFrom(" A chart. ", "Five bars.", true)).toBe("A chart. Five bars.");
    expect(altFrom("A chart.", "Five bars.", false)).toBe("A chart.");
    expect(altFrom("A logo.", "  ", true)).toBe("A logo.");
  });
});
