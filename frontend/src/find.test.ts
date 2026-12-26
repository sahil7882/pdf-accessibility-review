import { describe, expect, it } from "vitest";
import { fold, isKind, kindsOf, matches, snippet, textOf } from "./find";
import type { Element } from "./types";

const el = (over: Partial<Element>): Element => ({ type: "P", page: 1, bbox: [0, 0, 1, 1], ...over });

describe("find", () => {
  it("ignores case, accents, ligatures, line breaks and soft hyphens", () => {
    const e = el({ text: "The e\ufb03cient Caf\u00e9\n  sys\u00adtem" });
    for (const q of ["EFFICIENT", "cafe system", "Café"]) expect(matches(e, fold(q)), q).toBe(true);
    expect(matches(e, fold("tea"))).toBe(false);
  });

  it("looks in list items, table cells, alt text and LaTeX", () => {
    expect(matches(el({ type: "L", items: [{ bbox: [0, 0, 1, 1], text: "one" }, { bbox: [0, 0, 1, 1], text: "two" }] }), "two")).toBe(true);
    const cell = { row: 0, col: 0, row_span: 1, col_span: 1, bbox: null, header: null };
    expect(matches(el({ type: "Table", cells: [{ ...cell, text: "42 km" }] }), "42 km")).toBe(true);
    expect(textOf(el({ type: "Figure", alt: "A bridge", latex: "x^2" }))).toBe("A bridge · x^2");
  });

  it("shows the words around the match as they are in the text", () => {
    const s = snippet(`${"word ".repeat(30)}the E\ufb03cient\n Café, ${"more ".repeat(40)}`, fold("efficient cafe"))!;
    expect(s.match).toBe("E\ufb03cient\n Café");
    expect(s.before).toMatch(/^…word .*the $/);
    expect(s.after).toMatch(/^, more .*…$/);
    expect(snippet("short text", "text")).toEqual({ before: "short ", match: "text", after: "" });
    expect(snippet("short text", "none")).toBeNull();
  });

  it("keeps emoji and other wide characters whole", () => {
    expect(snippet("a 𝑥 b", fold("𝑥"))).toEqual({ before: "a ", match: "𝑥", after: " b" });
  });

  it("offers the types the document has, headings also by level", () => {
    const list = [el({ type: "H", level: 2 }), el({ type: "H", level: 1 }), el({}), el({ type: "Figure" })];
    expect(kindsOf(list).map((k) => `${k.value} ${k.label} ${k.count}`)).toEqual([
      "H All headings 2", "H1 Heading 1 1", "H2 Heading 2 1", "P Paragraphs 1", "Figure Figures 1",
    ]);
    expect(kindsOf([el({ type: "L", role: "TOC" })])[0].label).toBe("Tables of contents");
    const roles = [el({}), el({ role: "Note" }), el({ role: "BlockQuote" })];
    expect(kindsOf(roles).map((k) => `${k.value} ${k.label} ${k.count}`)).toEqual(["P Paragraphs 1", "Note Notes 1", "BlockQuote Quotes 1"]);
    expect(roles.map((e) => isKind(e, "P"))).toEqual([true, false, false]);
    expect(list.map((e) => isKind(e, "H"))).toEqual([true, true, false, false]);
    expect(list.map((e) => isKind(e, "H2"))).toEqual([true, false, false, false]);
  });
});
