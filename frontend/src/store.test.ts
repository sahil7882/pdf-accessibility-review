import { beforeEach, describe, expect, it } from "vitest";
import { promoteIndex, useReview } from "./store";
import { notesFor, tableJoin } from "./review";
import type { Reviewed } from "./types";

function doc(): Reviewed {
  return {
    source: "x.pdf",
    title: "Report",
    lang: "en",
    edits: [],
    dropped: [],
    elements: [
      { type: "H", level: 1, page: 1, bbox: [72, 700, 500, 730], text: "Title" },
      { type: "P", page: 1, bbox: [72, 500, 500, 690], text: "Intro" },
      { type: "Figure", page: 1, bbox: [72, 200, 300, 480], alt: "" },
      { type: "P", page: 2, bbox: [72, 600, 500, 700], text: "More" },
    ],
    artifacts: [
      { kind: "page_header", page: 1, bbox: [72, 750, 500, 770], text: "Running head" },
      { kind: "page_footer", page: 2, bbox: [72, 20, 500, 40], text: "2" },
    ],
  };
}

const state = () => useReview.getState();
const types = () => state().reviewed!.elements.map((e) => (e.type === "H" ? `H${e.level}` : e.type));

beforeEach(() => state().load(doc()));

describe("commands", () => {
  it("a figure marked as decorative is listed, and can come back later with its alt text", () => {
    state().setAlt(2, "A border");
    state().markDecorative(2, "Est. 1990");
    expect(types()).toEqual(["H1", "P", "P"]);
    expect(state().reviewed!.artifacts.at(-1)).toEqual({
      kind: "decorative", page: 1, bbox: [72, 200, 300, 480], text: "Est. 1990", alt: "A border",
    });
    // A saved review opened later: no undo history.
    state().load(state().reviewed!);
    state().restoreFigure(0); // a header: not an image
    expect(types()).toEqual(["H1", "P", "P"]);
    state().restoreFigure(2);
    expect(types()).toEqual(["H1", "P", "Figure", "P"]);
    expect(state().reviewed!.elements[2].alt).toBe("A border");
    expect(state().selected).toBe(2);
    expect(state().reviewed!.artifacts).toHaveLength(2);
    expect(state().reviewed!.edits.slice(1)).toEqual([
      "#3 Figure on page 1 marked as decorative",
      "decorative image on page 1 is a figure again (#3)",
    ]);
    state().markDecorative(0); // only figures
    expect(types()[0]).toBe("H1");
  });

  it("several elements are retagged in one step; lists and tables keep their type", () => {
    const d = doc();
    d.elements.push({ type: "L", page: 2, bbox: [72, 400, 500, 500], items: [] });
    state().load(d);
    expect(state().retagMany([4, 3, 1, 2, 1], "H", 2, new Map([[2, "Text in the box"]]))).toBe("3 elements (#2–4) retagged as H2");
    expect(types()).toEqual(["H1", "H2", "H2", "H2", "L"]);
    expect(state().reviewed!.elements[2]).toMatchObject({ text: "Text in the box" });
    expect(state().reviewed!.elements[2].alt).toBeUndefined();
    expect(state().retagMany([1, 4], "H", 2)).toBeNull();
    state().undo();
    expect(state().reviewed!.elements).toEqual(d.elements);
  });

  it("several elements move together and keep their order, and the picks and selection go with them", () => {
    state().setPicked([0, 2]);
    state().select(3);
    expect(state().moveMany([2, 0], 2)).toBe("reading order: 2 elements (#1, 3) moved to position 3");
    expect(types()).toEqual(["P", "P", "H1", "Figure"]);
    expect([...state().picked]).toEqual([2, 3]);
    expect(state().selected).toBe(1);
    expect(state().moveMany([2, 3], 99)).toBeNull(); // at the end already
    expect(state().moveMany([2, 3], -5)).not.toBeNull();
    expect(types()).toEqual(["H1", "Figure", "P", "P"]);
    state().undo();
    state().undo();
    expect(types()).toEqual(["H1", "P", "Figure", "P"]);
    expect([...state().picked].sort()).toEqual([0, 2]);
  });

  it("several elements are removed in one step", () => {
    state().select(3);
    state().setPicked([1, 2]);
    expect(state().removeMany([1, 2])).toBe("2 elements (#2–3) removed: their content becomes an Artifact");
    expect(types()).toEqual(["H1", "P"]);
    expect(state().selected).toBe(1);
    expect(state().picked.size).toBe(0);
    state().undo();
    expect(types()).toEqual(["H1", "P", "Figure", "P"]);
  });

  it("picks follow the elements through other edits", () => {
    state().setPicked([1, 3]);
    state().setAlt(2, "A bridge");
    state().retag(1, "H", 2); // changed in place: still picked
    expect([...state().picked]).toEqual([1, 3]);
    state().remove(0);
    expect([...state().picked]).toEqual([0, 2]);
    state().remove(0); // a picked one goes, the other stays picked
    expect([...state().picked]).toEqual([1]);
    state().undo();
    state().undo();
    expect([...state().picked]).toEqual([3]);
    state().undo(); // the retag of #2: not a picked one any more
    state().setPicked([1]);
    state().redo();
    expect(types()[1]).toBe("H2");
    expect([...state().picked]).toEqual([1]);
    state().load(doc());
    expect(state().picked.size).toBe(0);
  });

  it("retag changes type and level, logs an edit and marks the review dirty", () => {
    state().retag(1, "H", 2);
    expect(types()).toEqual(["H1", "H2", "Figure", "P"]);
    expect(state().reviewed!.edits).toEqual(["#2 P retagged as H2"]);
    expect(state().dirty).toBe(true);
  });

  it("a new tag or level answers the note that a heading may not be one", () => {
    const h = (text: string) => ({
      type: "H" as const, level: 3, page: 1, bbox: [0, 0, 9, 9] as [number, number, number, number], text,
      review: [{ code: "heading-doubtful", level: "confirm" as const, message: "?" }],
    });
    state().load({ ...doc(), elements: [h("One"), h("Two"), h("Three"), h("Four")] });
    state().levelHeadings([0, 1], "P");
    state().levelHeadings([2], 2);
    state().retag(3, "P");
    expect(types()).toEqual(["P", "P", "H2", "P"]);
    for (const e of state().reviewed!.elements) expect(e).not.toHaveProperty("review");
    state().undo();
    expect(state().reviewed!.elements[3].review).toHaveLength(1);
  });

  it("several headings change level in one step, and one undo brings them back", () => {
    const h = (level: number, text: string) => ({ type: "H" as const, level, page: 1, bbox: [0, 0, 9, 9] as [number, number, number, number], text });
    state().load({ ...doc(), elements: [h(1, "Title"), h(1, "One"), { ...h(1, "Text"), type: "P", level: undefined }, h(2, "Part"), h(1, "Two")] });
    expect(state().levelHeadings([1, 2, 4], 2)).toBe("2 headings set to H2"); // the paragraph is not a heading
    expect(types()).toEqual(["H1", "H2", "P", "H2", "H2"]);
    expect(state().levelHeadings([3], "down")).toBe("1 heading moved one level down");
    expect(state().levelHeadings([0, 1], "up")).toBeNull(); // H1 can't go up, so neither moves
    expect(state().levelHeadings([1], 2)).toBeNull();
    expect(state().levelHeadings([], 3)).toBeNull();
    expect(types()).toEqual(["H1", "H2", "P", "H3", "H2"]);
    expect(state().undoStack).toHaveLength(2);
    expect(state().levelHeadings([3, 4], "P")).toBe("2 headings turned into paragraphs");
    expect(state().reviewed!.elements[3]).not.toHaveProperty("level");
    state().undo();
    state().undo();
    state().undo();
    expect(types()).toEqual(["H1", "H1", "P", "H2", "H1"]);
  });

  it("retag to P drops the level", () => {
    state().retag(0, "P");
    expect(state().reviewed!.elements[0]).not.toHaveProperty("level");
  });

  it("retag gives a paragraph or figure a role, and takes it away", () => {
    const el = (i: number) => state().reviewed!.elements[i];
    state().retag(1, "Note");
    expect(el(1)).toMatchObject({ type: "P", role: "Note", text: "Intro" });
    state().retag(1, "Note"); // nothing to change
    state().retag(1, "Caption");
    state().retag(1, "H", 2);
    expect(el(1).role).toBeUndefined();
    state().retag(2, "Formula");
    expect(el(2)).toMatchObject({ type: "Figure", role: "Formula", alt: "" });
    state().retag(2, "Code", undefined, "x = 1");
    expect(el(2)).toMatchObject({ type: "P", role: "Code", text: "x = 1" });
    expect(el(2).alt).toBeUndefined();
    expect(state().reviewed!.edits).toEqual([
      "#2 P retagged as Note", "#2 Note retagged as Caption", "#2 Caption retagged as H2",
      "#3 Figure retagged as Formula", "#3 Formula retagged as Code",
    ]);
    expect(state().retagMany([1, 2, 3], "BlockQuote")).toBe("3 elements (#2–4) retagged as BlockQuote");
    expect(state().retagMany([1, 3], "P")).toBe("2 elements (#2, 4) retagged as P");
    expect(el(1)).toEqual({ type: "P", page: 1, bbox: [72, 500, 500, 690], text: "Intro" });
  });

  it("a list is made a table of contents with all its page parts", () => {
    const d = doc();
    const list = (page: number, over = {}) => ({ type: "L" as const, page, bbox: [72, 100, 500, 200] as [number, number, number, number], items: [], ...over });
    d.elements.push(list(2), list(3, { continues: true, review: [{ code: "contents-guessed", level: "confirm", message: "?" }] }), list(3));
    state().load(d);
    const roles = () => state().reviewed!.elements.map((e) => e.role);
    state().setContents(5, true);
    expect(roles().slice(4)).toEqual(["TOC", "TOC", undefined]);
    expect(state().reviewed!.elements[5].review).toBeUndefined();
    state().setContents(0, true); // not a list
    state().setContents(4, true); // already is
    state().setContents(4, false);
    expect(roles().every((r) => r === undefined)).toBe(true);
    expect(state().reviewed!.edits).toEqual(["#5 L is a table of contents", "#5 TOC is a plain list again"]);
  });

  it("a passage gets a language, a list or table with all its page parts", () => {
    const d = doc();
    const flag = { code: "lang-guessed", level: "confirm" as const, message: "?" };
    const table = (page: number, over = {}) => ({ type: "Table" as const, page, bbox: [72, 100, 500, 200] as [number, number, number, number], cells: [], ...over });
    d.elements[1] = { ...d.elements[1], lang: "it", review: [flag] };
    d.elements.push(table(2), table(3, { continues: true }));
    state().load(d);
    const langs = () => state().reviewed!.elements.map((e) => e.lang);
    expect(state().setLanguage([5], "fr")).toBe("2 elements (#5–6) marked as French");
    expect(langs()).toEqual([undefined, "it", undefined, undefined, "fr", "fr"]);
    expect(state().setLanguage([1], "la")).toBe("#2 P marked as Latin");
    expect(state().reviewed!.elements[1].review).toBeUndefined();
    expect(state().setLanguage([1], "not a tag")).toBeNull();
    expect(state().setLanguage([0], "en-US")).toBeNull(); // the document is in en
    expect(state().setLanguage([1], "en")).toBe("#2 P in the document's language again");
    state().undo();
    expect(langs()[1]).toBe("la");
    state().setLang("fr-FR"); // now the table is in the document's language
    expect(langs()).toEqual([undefined, "la", undefined, undefined, undefined, undefined]);
  });

  it("a language read from the text is confirmed like a default", () => {
    state().load({ ...doc(), lang: "de", lang_from: "text" });
    state().setLang("de");
    expect(state().reviewed).toMatchObject({ lang_from: "set", edits: ["language de confirmed"] });
  });

  it("choosing a tag answers the question whether text is code", () => {
    const d = doc();
    d.elements[1] = { ...d.elements[1], role: "Code", review: [{ code: "code-guessed", level: "confirm", message: "?" }] };
    state().load(d);
    state().retag(1, "P");
    expect(state().reviewed!.elements[1].review).toBeUndefined();
  });

  it("retag ignores lists, tables and no-op changes", () => {
    state().load({ ...doc(), elements: [...doc().elements, { type: "Table", page: 2, bbox: [0, 0, 9, 9], cells: [] }] });
    state().retag(4, "P");
    state().retag(0, "H", 1);
    state().retag(2, "Figure");
    expect(state().undoStack).toHaveLength(0);
    expect(state().dirty).toBe(false);
  });

  it("retag turns math into a figure to describe, answering its formula note", () => {
    state().load({
      ...doc(),
      elements: [
        {
          type: "P", page: 1, bbox: [72, 500, 300, 530], text: "\ufffd aJ T 4\ufffd",
          review: [{ code: "formula-unreadable", level: "decide", message: "m" }],
        },
      ],
    });
    state().retag(0, "Figure");
    expect(state().reviewed!.elements[0]).toMatchObject({ type: "Figure", alt: "" });
    expect(state().reviewed!.elements[0].review).toBeUndefined();
    expect(state().reviewed!.edits).toEqual(["#1 P retagged as Figure"]);
  });

  it("retag turns a figure back into text with the text its box covers", () => {
    state().setAlt(2, "Chart");
    state().retag(2, "H", 2, "Enrolment by year");
    const e = state().reviewed!.elements[2];
    expect(e).toMatchObject({ type: "H", level: 2, text: "Enrolment by year" });
    expect(e.alt).toBeUndefined();
  });

  it("setAlt only applies to figures", () => {
    state().setAlt(2, "Bar chart of enrolment by year");
    state().setAlt(1, "not a figure");
    expect(state().reviewed!.elements[2].alt).toBe("Bar chart of enrolment by year");
    expect(state().reviewed!.elements[1].alt).toBeUndefined();
    expect(state().reviewed!.edits).toEqual(["#3 Figure alt text set"]);
  });

  it("setLatex records accepted LaTeX on H, P and Figure, logs it and undoes", () => {
    state().setLatex(2, "  E = mc^{2} ");
    expect(state().reviewed!.elements[2].latex).toBe("E = mc^{2}");
    state().setLatex(2, "E = mc^{2}"); // no-op
    state().setLatex(2, "E = m c^{2}");
    state().setLatex(1, "x");
    state().setLatex(1, "");
    expect(state().reviewed!.elements[1]).not.toHaveProperty("latex");
    expect(state().reviewed!.edits).toEqual([
      "#3 Figure formula LaTeX set",
      "#3 Figure formula LaTeX changed",
      "#2 P formula LaTeX set",
      "#2 P formula LaTeX removed",
    ]);
    state().undo();
    expect(state().reviewed!.elements[1].latex).toBe("x");
  });

  it("setLatex ignores lists and tables, and leaves the formula note for the reviewer", () => {
    const d = doc();
    d.elements.push({ type: "L", page: 2, bbox: [72, 100, 500, 200], items: [] });
    d.elements[1].review = [{ code: "formula-unreadable", level: "decide", message: "math" }];
    state().load(d);
    state().setLatex(4, "x");
    expect(state().reviewed!.elements[4]).not.toHaveProperty("latex");
    state().setLatex(1, "x^{2}");
    // LaTeX alone is not read aloud: the note stays until it becomes a described figure.
    expect(state().reviewed!.elements[1].review).toHaveLength(1);
  });

  it("move reorders and selects the moved element", () => {
    state().move(3, 0);
    expect(types()).toEqual(["P", "H1", "P", "Figure"]);
    expect(state().selected).toBe(0);
    expect(state().reviewed!.edits).toEqual(["reading order: #4 P moved to position 1"]);
  });

  it("move rejects out-of-range targets", () => {
    state().move(0, 9);
    expect(state().undoStack).toHaveLength(0);
  });

  it("remove deletes the element and keeps a valid selection", () => {
    state().select(3);
    state().remove(3);
    expect(state().reviewed!.elements).toHaveLength(3);
    expect(state().selected).toBe(2);
  });

  it("keepReading removes the other reading in one undoable step and selects the kept element", () => {
    state().keepReading(2, [0, 1]); // keep the figure, drop the heading and the paragraph
    expect(types()).toEqual(["Figure", "P"]);
    expect(state().selected).toBe(0);
    expect(state().reviewed!.edits).toEqual(["overlap on page 1: kept #3 Figure, removed #1 H1, #2 P"]);
    state().undo();
    expect(types()).toEqual(["H1", "P", "Figure", "P"]);
    state().keepReading(0, [2]);
    expect(types()).toEqual(["H1", "P", "P"]);
    expect(state().selected).toBe(0);
  });

  it("setTableHeaders applies a header pattern, clears the header to-dos and undoes", () => {
    const cells = [0, 1].flatMap((row) =>
      [0, 1].map((col) => ({ row, col, row_span: 1, col_span: 1, bbox: null, header: null, text: `${row}${col}` })),
    );
    state().load({
      ...doc(),
      elements: [
        {
          type: "Table", page: 1, bbox: [72, 100, 500, 300], rows: 2, cols: 2, cells,
          review: [
            { code: "table-no-headers", level: "decide", message: "m" },
            { code: "table-grid-repaired", level: "confirm", message: "m" },
          ],
        },
      ],
    });
    state().setTableHeaders(0, 1, 1);
    const t = state().reviewed!.elements[0];
    expect(t.cells!.map((c) => c.header)).toEqual(["column", "column", "row", null]);
    expect(t.review!.map((f) => f.code)).toEqual(["table-grid-repaired"]);
    expect(state().reviewed!.edits).toEqual(["#1 Table headers: 1 header row, 1 header column"]);
    state().undo();
    expect(state().reviewed!.elements[0].cells!.every((c) => c.header === null)).toBe(true);
    expect(state().reviewed!.elements[0].review).toHaveLength(2);
  });

  it("an empty header cell gets a header text, or becomes a data cell that patterns keep", () => {
    const cells = [0, 1].flatMap((row) =>
      [0, 1].map((col) => ({
        row, col, row_span: 1, col_span: 1, bbox: null,
        header: row === 0 ? ("column" as const) : col === 0 ? ("row" as const) : null,
        text: row === 0 && col === 0 ? "" : `${row}${col}`,
      })),
    );
    state().load({ ...doc(), elements: [{ type: "Table", page: 1, bbox: [72, 100, 500, 300], rows: 2, cols: 2, cells }] });
    expect(notesFor(state().reviewed!.elements)[0].map((n) => n.code)).toContain("table-empty-header");

    state().setHeaderText(0, 0, 0, "Program");
    expect(state().reviewed!.elements[0].cells![0].header_text).toBe("Program");
    expect(notesFor(state().reviewed!.elements)[0].map((n) => n.code)).not.toContain("table-empty-header");
    state().setHeaderText(0, 1, 1, "x"); // a data cell: no header text
    expect(state().reviewed!.elements[0].cells![3].header_text).toBeUndefined();

    state().makeDataCell(0, 0, 0);
    expect(state().reviewed!.elements[0].cells![0]).toMatchObject({ header: null });
    expect(state().reviewed!.elements[0].cells![0].header_text).toBeUndefined();
    state().setTableHeaders(0, 1, 1); // the blank cell stays a data cell
    expect(state().reviewed!.elements[0].cells!.map((c) => c.header)).toEqual([null, "column", "row", null]);
    expect(state().reviewed!.edits).toEqual([
      '#1 Table row 1, column 1: header text "Program"',
      "#1 Table row 1, column 1: data cell, not a header",
    ]); // re-applying the same pattern changed nothing, so no step
    state().undo();
    expect(state().reviewed!.elements[0].cells![0]).toMatchObject({ header: "column", header_text: "Program" });
  });

  it("setChecked records the attestation, skips no-ops and undoes", () => {
    state().setChecked([1], true);
    expect(state().reviewed!.elements[1].confirmed).toBe(true);
    state().setChecked([1], true); // already checked: nothing recorded
    expect(state().undoStack).toHaveLength(1);
    state().setChecked([0, 1, 2], true, "page 1: 3 elements checked");
    expect(state().reviewed!.edits).toEqual(["#2 P checked", "page 1: 3 elements checked"]);
    state().setChecked([1], false);
    expect(state().reviewed!.elements[1].confirmed).toBeUndefined();
    state().undo();
    expect(state().reviewed!.elements[1].confirmed).toBe(true);
  });

  it("checkAndNext selects the next unchecked element, wrapping round", () => {
    state().setChecked([0], true);
    state().select(2);
    state().checkAndNext(2);
    expect(state().selected).toBe(3);
    state().checkAndNext(3);
    expect(state().selected).toBe(1); // 0 is checked, so it wraps past it to 1
  });

  it("keepReading ignores a keep that is also dropped", () => {
    state().keepReading(1, [1]);
    expect(state().undoStack).toHaveLength(0);
  });

  it("promote moves an artifact into reading order as a paragraph", () => {
    state().promote(0); // the page-1 header sits above everything on page 1
    expect(state().reviewed!.elements[0]).toMatchObject({ type: "P", text: "Running head" });
    expect(state().reviewed!.artifacts).toHaveLength(1);
    expect(state().selected).toBe(0);
  });

  it("title and language changes are logged", () => {
    state().setTitle("Annual report");
    state().setLang("en-GB");
    expect(state().reviewed!.edits).toEqual(['title set to "Annual report"', "language set to en-GB"]);
  });

  it("a default language is confirmed by committing it unchanged", () => {
    state().load({ ...doc(), lang: "en-US", lang_from: "default" });
    state().setLang("en-US");
    expect(state().reviewed!.lang_from).toBe("set");
    expect(state().reviewed!.edits).toEqual(["language en-US confirmed"]);
    state().setLang("en-US"); // already confirmed: nothing more to log
    state().setLang(""); // an emptied field is not a language
    state().setLang("English"); // nor is a word: the server refuses it
    expect(state().reviewed!.edits).toHaveLength(1);
    state().undo();
    expect(state().reviewed!.lang_from).toBe("default");
  });

  it("changing a language marks it as set by the reviewer", () => {
    state().load({ ...doc(), lang: "en-US", lang_from: "pdf" });
    state().setLang("de-DE");
    expect(state().reviewed).toMatchObject({ lang: "de-DE", lang_from: "set" });
  });

  it("the choice for an already-tagged original is logged and undoable", () => {
    state().load({ ...doc(), tags_choice: null });
    state().setTagsChoice("keep");
    state().setTagsChoice("keep"); // unchanged: nothing more to log
    state().setTagsChoice("retag");
    expect(state().reviewed!.tags_choice).toBe("retag");
    expect(state().reviewed!.edits).toEqual(["existing tags kept", "existing tags replaced by new tags"]);
    state().undo();
    expect(state().reviewed!.tags_choice).toBe("keep");
  });

  it("a link's description is kept, changed, put back, and undone", () => {
    state().load(doc());
    const link = { page: 1, index: 2, bboxes: [], text: "click here", description: "click here", kind: "web", target: "https://example.org/form", flag: "generic" } as const;
    const at = { ...link, bboxes: [] };
    state().setLinkText(at, null); // nothing to put back
    expect(state().undoStack).toHaveLength(0);
    state().setLinkText(at, "Application form");
    state().setLinkText(at, "Application form");
    expect(state().reviewed!.links).toEqual([{ page: 1, index: 2, text: "Application form" }]);
    expect(state().reviewed!.edits.at(-1)).toBe('link "click here" on page 1: described as "Application form"');
    expect(state().undoStack).toHaveLength(1);
    state().setLinkText(at, null);
    expect(state().reviewed).not.toHaveProperty("links");
    state().undo();
    expect(state().reviewed!.links).toHaveLength(1);
  });

  it("the choice for an original's bookmarks is logged and undoable", () => {
    state().load(doc());
    state().setBookmarks("keep"); // the default: nothing to log
    state().setBookmarks("headings");
    expect(state().reviewed!.bookmarks).toBe("headings");
    expect(state().reviewed!.edits).toEqual(["bookmarks: built from the headings"]);
    state().undo();
    expect(state().reviewed!.bookmarks).toBeUndefined();
  });

  it("starting from the original's tags replaces the elements in one undoable step", () => {
    state().load({ ...doc(), tags_choice: null, elements_from: "detected" });
    state().select(2);
    const fromTags = {
      elements: [{ type: "H" as const, level: 1, page: 1, bbox: [72, 700, 500, 730] as [number, number, number, number], text: "Title" }],
      artifacts: [],
      notes: ["1 tag had no content on the pages and was left out."],
    };
    state().startFrom("tags", fromTags, "repair");
    expect(state().reviewed).toMatchObject({ tags_choice: "repair", elements_from: "tags", artifacts: [] });
    expect(state().reviewed!.elements).toHaveLength(1);
    expect(state().selected).toBeNull();
    expect(state().reviewed!.edits).toEqual(["review started from the existing tags"]);
    state().setTagsChoice("keep");
    expect(state().reviewed!.edits.at(-1)).toBe("existing tags kept");
    state().undo();
    state().undo();
    expect(state().reviewed).toMatchObject({ tags_choice: null, elements_from: "detected" });
    expect(state().reviewed!.elements).toHaveLength(4);
  });

  it("an untagged original has no tags choice to make", () => {
    state().setTagsChoice("keep");
    expect(state().reviewed!.tags_choice).toBeUndefined();
    expect(state().reviewed!.edits).toEqual([]);
  });
});

describe("unreadable formulas, all at once", () => {
  const unreadable = { code: "formula-unreadable", level: "decide" as const, message: "m" };
  const withFormulas = (): Reviewed => ({
    ...doc(),
    elements: [
      ...doc().elements,
      { type: "P", page: 2, bbox: [72, 400, 300, 430], text: "\ufffd\ufffd", review: [unreadable] },
      { type: "P", page: 2, bbox: [72, 300, 300, 330], text: "\ufffd", review: [unreadable] },
    ],
  });

  it("leaving them out removes them in one undoable step and counts them", () => {
    state().load(withFormulas());
    state().leaveOutFormulas();
    expect(state().reviewed!.elements).toHaveLength(4);
    expect(state().reviewed).toMatchObject({ formulas_choice: "leave_out", formulas_left_out: 2 });
    expect(state().reviewed!.edits).toEqual(["2 unreadable formulas left out as decoration"]);
    state().undo();
    expect(state().reviewed!.elements).toHaveLength(6);
    expect(state().reviewed!.formulas_left_out).toBeUndefined();
  });

  it("starting over brings the formulas back, so none is left out any more", () => {
    state().load(withFormulas());
    state().leaveOutFormulas();
    state().startFrom("detected", { elements: withFormulas().elements, artifacts: [], notes: [] }, "retag");
    expect(state().reviewed!.elements).toHaveLength(6);
    expect(state().reviewed!.formulas_left_out).toBeUndefined();
    expect(state().reviewed!.formulas_choice).toBeUndefined();
    state().undo();
    expect(state().reviewed).toMatchObject({ formulas_choice: "leave_out", formulas_left_out: 2 });
  });

  it("formulas that read as text become figures too when they were read, and are left alone otherwise", () => {
    const asText = { code: "formula-as-text", level: "confirm" as const, message: "Math tagged as text." };
    state().load({
      ...withFormulas(),
      elements: [...withFormulas().elements, { type: "P", page: 3, bbox: [72, 500, 300, 520], text: "x = 2y", review: [asText] }],
    });
    const n = state().applyFormulaReads(
      [
        { page: 3, bbox: [72, 500, 300, 520], latex: "x = 2y" },
        { page: 2, bbox: [72, 300, 300, 330], latex: "a" },
      ],
      "TexTeller",
    );
    expect(n).toBe(2);
    const els = state().reviewed!.elements;
    expect(els[6]).toMatchObject({ type: "Figure", latex: "x = 2y", alt: "x = 2y" });
    expect(els[6].review!.map((f) => f.code)).toEqual(["formula-model-read"]);
    expect(els[5].type).toBe("Figure");
    expect(state().reviewed!.edits).toEqual(["2 formulas read by TexTeller (not checked)"]);
  });

  it("model readings become figures with alt text, flagged as not checked", () => {
    state().load(withFormulas());
    const n = state().applyFormulaReads(
      [
        { page: 2, bbox: [72, 400, 300, 430], latex: "E = mc^{2}" },
        { page: 2, bbox: [72, 300, 300, 330], error: "the box is empty" },
        { page: 1, bbox: [1, 2, 3, 4], latex: "x" }, // no formula there (anymore)
      ],
      "TexTeller",
    );
    expect(n).toBe(1);
    const read = state().reviewed!.elements[4];
    expect(read).toMatchObject({ type: "Figure", latex: "E = mc^{2}", alt: "E = mc^{2}" });
    expect(read.review!.map((f) => f.code)).toEqual(["formula-model-read"]);
    expect(state().reviewed!.elements[5].review![0].code).toBe("formula-unreadable");
    expect(state().reviewed!.formulas_choice).toBe("model");
    expect(state().reviewed!.edits).toEqual(["1 formula read by TexTeller (not checked)"]);
    // Applying the same results again changes nothing: that formula is no longer unreadable.
    expect(state().applyFormulaReads([{ page: 2, bbox: [72, 400, 300, 430], latex: "y" }], "TexTeller")).toBe(0);
  });
});

describe("small tables that share one header block", () => {
  const cell = (row: number, col: number, text: string, header: "column" | null = null) => ({
    row, col, row_span: 1, col_span: 1, bbox: [72 + col * 200, 600 - row * 20, 272 + col * 200, 616 - row * 20] as [number, number, number, number], header, text,
  });
  const tables = (between: Reviewed["elements"]): Reviewed => ({
    ...doc(),
    elements: [
      { type: "Table", page: 1, bbox: [72, 560, 472, 616], rows: 2, cols: 2, cells: [cell(0, 0, "Week", "column"), cell(0, 1, "Topic", "column"), cell(1, 0, "1"), cell(1, 1, "Sources")] },
      ...between,
      { type: "Table", page: 1, bbox: [72, 400, 472, 456], rows: 1, cols: 2, cells: [cell(0, 0, "3"), cell(0, 1, "Empire")] },
    ],
  });

  it("joins a table to the one above; text between becomes a full-width row", () => {
    state().load(tables([{ type: "P", page: 1, bbox: [72, 470, 200, 486], text: "Unit 2" }]));
    expect(notesFor(state().reviewed!.elements)[2].find((n) => n.code === "table-no-headers")!.message).toContain(
      "join it to that table",
    );
    state().joinTable(2);
    const els = state().reviewed!.elements;
    expect(els).toHaveLength(2);
    expect(els[1]).toMatchObject({ continues: true, rows: 2, bbox: [72, 400, 472, 486] });
    expect(els[1].cells![0]).toMatchObject({ row: 0, col: 0, col_span: 2, text: "Unit 2", header: null });
    expect(els[1].cells![1]).toMatchObject({ row: 1, text: "3" });
    expect(notesFor(els)[1].map((n) => n.code)).not.toContain("table-no-headers");
    expect(state().selected).toBe(1);
    expect(state().reviewed!.edits).toEqual([
      "#3 Table joined to #1, read with its header row (1 line of text between became rows)",
    ]);
    state().separateTable(1);
    expect(state().reviewed!.elements[1].continues).toBeUndefined();
    state().undo();
    state().undo();
    expect(state().reviewed!.elements).toHaveLength(3);
  });

  it("refuses a join across other elements or different columns", () => {
    state().load(tables([{ type: "Figure", page: 1, bbox: [72, 470, 200, 520] }]));
    expect(tableJoin(state().reviewed!.elements, 2).problem).toBe("#2 (Figure) is between them: move it first.");
    state().joinTable(2);
    expect(state().reviewed!.elements[2].continues).toBeUndefined();
    const wide = tables([]);
    wide.elements[1] = { ...wide.elements[1], cols: 3 };
    expect(tableJoin(wide.elements, 1).problem).toBe("Table #1 has 2 columns, this one 3.");
  });
});

describe("characters with no Unicode meaning", () => {
  it("each text is one undoable step; an empty text removes it", () => {
    state().setCharacterText("ABCDEF+CMEX10", 20, "⎡");
    state().setCharacterText("ABCDEF+CMEX10", 21, "⎣");
    state().setCharacterText("ABCDEF+CMEX10", 20, "[");
    state().setCharacterText("ABCDEF+CMEX10", 20, "["); // unchanged: no step
    expect(state().reviewed!.characters).toEqual([
      { font: "ABCDEF+CMEX10", code: 21, text: "⎣" },
      { font: "ABCDEF+CMEX10", code: 20, text: "[" },
    ]);
    expect(state().reviewed!.edits).toEqual([
      'character 20 of CMEX10 reads as "⎡"',
      'character 21 of CMEX10 reads as "⎣"',
      'character 20 of CMEX10 reads as "["',
    ]);
    state().setCharacterText("ABCDEF+CMEX10", 21, "");
    expect(state().reviewed!.characters).toEqual([{ font: "ABCDEF+CMEX10", code: 20, text: "[" }]);
    expect(state().reviewed!.edits.at(-1)).toBe("character 21 of CMEX10: text removed");
    state().undo();
    expect(state().reviewed!.characters).toHaveLength(2);
  });
});

describe("undo and redo", () => {
  it("undo restores the document and the edit log; redo reapplies", () => {
    state().retag(1, "H", 2);
    state().move(3, 0);
    const after = state().reviewed;
    state().undo();
    state().undo();
    expect(state().reviewed).toEqual(doc());
    state().redo();
    state().redo();
    expect(state().reviewed).toEqual(after);
  });

  it("a new command clears the redo stack", () => {
    state().retag(1, "H", 2);
    state().undo();
    state().setTitle("Other");
    expect(state().redoStack).toHaveLength(0);
  });

  it("undo keeps the selection inside the document", () => {
    state().promote(1);
    state().select(4);
    state().undo();
    expect(state().selected).toBe(3);
  });

  it("load resets history and dirty state", () => {
    state().retag(1, "H", 2);
    state().load(doc());
    expect(state().undoStack).toHaveLength(0);
    expect(state().dirty).toBe(false);
  });
});

describe("promoteIndex", () => {
  const els = doc().elements;
  it("goes before the first element lower on the same page", () => {
    expect(promoteIndex(els, { kind: "page_header", page: 1, bbox: [0, 600, 10, 695], text: "" })).toBe(1);
  });
  it("goes before the first element on a later page", () => {
    expect(promoteIndex(els, { kind: "page_footer", page: 1, bbox: [0, 10, 10, 30], text: "" })).toBe(3);
  });
  it("goes last when nothing follows", () => {
    expect(promoteIndex(els, { kind: "page_footer", page: 2, bbox: [0, 10, 10, 30], text: "" })).toBe(4);
  });
});

describe("list commands", () => {
  const listDoc = (): Reviewed => ({
    ...doc(),
    elements: [
      { type: "H", level: 1, page: 1, bbox: [72, 700, 500, 730], text: "Title" },
      {
        type: "L",
        page: 1,
        bbox: [72, 560, 500, 690],
        items: [
          { bbox: [72, 660, 500, 690], text: "• first item" },
          { bbox: [90, 640, 400, 658], text: "wraps here" },
          { bbox: [72, 560, 500, 630], text: "• second item" },
        ],
      },
      { type: "P", page: 1, bbox: [72, 500, 480, 550], text: "• third item" },
      { type: "P", page: 2, bbox: [72, 600, 500, 700], text: "More" },
    ],
  });
  beforeEach(() => state().load(listDoc()));
  const list = () => state().reviewed!.elements[1];

  it("mergeListItems joins an item with the next: one box, one text", () => {
    state().mergeListItems(1, 0);
    expect(list().items).toEqual([
      { bbox: [72, 640, 500, 690], text: "• first item wraps here" },
      { bbox: [72, 560, 500, 630], text: "• second item" },
    ]);
    expect(state().reviewed!.edits).toEqual(["#2 L items 1 and 2 merged"]);
    state().undo();
    expect(list().items).toHaveLength(3);
  });

  it("mergeListItems ignores the last item", () => {
    state().mergeListItems(1, 2);
    expect(state().undoStack).toHaveLength(0);
  });

  it("appendToList moves the paragraph after a list into it and grows the list box", () => {
    state().appendToList(2);
    expect(types()).toEqual(["H1", "L", "P"]);
    expect(list().items?.at(-1)).toEqual({ bbox: [72, 500, 480, 550], text: "• third item" });
    expect(list().bbox).toEqual([72, 500, 500, 690]);
    expect(state().selected).toBe(1);
    expect(state().reviewed!.edits).toEqual(["#3 P added to #2 L as item 4"]);
  });

  it("appendToList needs a list just before, on the same page", () => {
    state().appendToList(3); // after a P
    state().listToParagraphs(1);
    state().appendToList(1); // after an H
    expect(state().undoStack).toHaveLength(1);
  });

  it("listToParagraphs replaces the list with one paragraph per item, in order", () => {
    state().listToParagraphs(1);
    expect(types()).toEqual(["H1", "P", "P", "P", "P", "P"]);
    expect(state().reviewed!.elements[3]).toEqual({
      type: "P",
      page: 1,
      bbox: [72, 560, 500, 630],
      text: "• second item",
    });
    expect(state().reviewed!.edits).toEqual(["#2 L turned into 3 paragraphs"]);
    state().undo();
    expect(types()).toEqual(["H1", "L", "P", "P"]);
  });

  it("listToParagraphs keeps the form fields placed in the list, each with the nearest paragraph", () => {
    const d = structuredClone(state().reviewed!);
    d.elements[1].fields = [4, 7, 9];
    state().load(d);
    const [first, second] = d.elements[1].items!;
    const boxes: Record<number, typeof first.bbox> = { 4: second.bbox, 7: first.bbox };
    state().listToParagraphs(1, (field) => boxes[field]);
    const made = state().reviewed!.elements.slice(1, 4);
    expect(made.map((e) => e.fields)).toEqual([[7, 9], [4], undefined]); // nobody knows where 9 is
  });

  const levels = () => list().items!.map((it) => it.level ?? 0);

  it("setListItemLevel indents an item into a list inside the item before it, and back", () => {
    state().setListItemLevel(1, 0, 1); // the first item has no item before it
    expect(state().undoStack).toHaveLength(0);
    state().setListItemLevel(1, 1, 1);
    expect(levels()).toEqual([0, 1, 0]);
    expect(list().items![0]).not.toHaveProperty("level"); // level 0 is not written
    state().setListItemLevel(1, 1, 1); // already one deeper than the item before it
    expect(levels()).toEqual([0, 1, 0]);
    state().setListItemLevel(1, 2, 1);
    state().setListItemLevel(1, 2, 1);
    expect(levels()).toEqual([0, 1, 2]);
    expect(state().reviewed!.edits.at(-1)).toBe("#2 L item 3 indented to level 3");
    state().setListItemLevel(1, 1, -1); // the item nested in it moves out with it
    expect(levels()).toEqual([0, 0, 1]);
    expect(state().reviewed!.edits.at(-1)).toBe("#2 L item 2 and the 1 item in it outdented to level 1");
    state().setListItemLevel(1, 0, -1); // already at the outer level
    expect(state().undoStack).toHaveLength(4);
    state().undo();
    expect(levels()).toEqual([0, 1, 2]);
  });

  it("joining items keeps the levels a list can express", () => {
    state().setListItemLevel(1, 1, 1);
    state().setListItemLevel(1, 2, 1);
    state().setListItemLevel(1, 2, 1); // [0, 1, 2]
    state().mergeListItems(1, 0); // item 3 now follows an outer item: one level deeper at most
    expect(levels()).toEqual([0, 1]);
  });
});

describe("box commands", () => {
  it("setBox moves a box, takes the text it now covers, and undoes", () => {
    state().setBox(1, [72, 480.123, 500, 690], "Intro and more");
    const p = state().reviewed!.elements[1];
    expect(p.bbox).toEqual([72, 480.12, 500, 690]);
    expect(p.text).toBe("Intro and more");
    expect(state().reviewed!.edits).toEqual(["#2 P box changed to [72, 480.12, 500, 690]"]);
    state().undo();
    expect(state().reviewed!.elements[1].text).toBe("Intro");
  });

  it("setBox keeps a figure's text out and ignores an unchanged box", () => {
    state().setBox(2, [72, 200, 300, 480], "label");
    expect(state().undoStack).toHaveLength(0);
    state().setBox(2, [70, 200, 300, 480], "axis label");
    expect(state().reviewed!.elements[2].text).toBeUndefined();
  });

  it("addElement places the new element in reading order by position and selects it", () => {
    state().addElement({ type: "P", page: 1, bbox: [72, 150, 500, 190], text: "Missed" });
    expect(types()).toEqual(["H1", "P", "Figure", "P", "P"]);
    expect(state().selected).toBe(3);
    expect(state().reviewed!.edits).toEqual(["#4 P added on page 1 at [72, 150, 500, 190]"]);
  });

  it("addElement and setBox leave lists and tables alone", () => {
    state().addElement({ type: "Table", page: 1, bbox: [0, 0, 10, 10] });
    expect(state().undoStack).toHaveLength(0);
  });
});

describe("table grid commands", () => {
  const cell = (row: number, col: number, text: string) => ({
    row, col, row_span: 1, col_span: 1, bbox: [col * 100, 280 - row * 20, col * 100 + 100, 300 - row * 20] as [number, number, number, number],
    header: row === 0 ? ("column" as const) : null, text,
  });
  beforeEach(() =>
    state().load({
      ...doc(),
      elements: [
        {
          type: "Table", page: 1, bbox: [0, 220, 200, 300], rows: 4, cols: 2, repeat_header_rows: 2,
          cells: [cell(0, 0, "Name"), cell(0, 1, "Year"), cell(1, 0, "(full)"), cell(1, 1, ""), cell(2, 0, "Ada"), cell(2, 1, "1815"), cell(3, 0, "Alan"), cell(3, 1, "1912")],
        },
      ],
    }),
  );
  const table = () => state().reviewed!.elements[0];

  it("merges rows, logs the new size and keeps repeated header rows in step", () => {
    state().mergeTableLines(0, "row", 0);
    expect(table().rows).toBe(3);
    expect(table().cells![0].text).toBe("Name (full)");
    expect(table().repeat_header_rows).toBe(1);
    expect(state().reviewed!.edits).toEqual(["#1 Table rows 1 and 2 merged: now 3×2"]);
    state().undo();
    expect(table().rows).toBe(4);
  });

  it("splits a column and a merged cell, using the page text when given", () => {
    state().splitTableLine(0, "col", 1, () => "x");
    expect(table().cols).toBe(3);
    expect(state().reviewed!.edits).toEqual(["#1 Table column 2 split in two: now 4×3"]);
    state().mergeTableLines(0, "col", 0);
    const spanning = table().cells!.findIndex((c) => c.col_span > 1);
    expect(spanning).toBe(-1); // merging two columns collapses the grid instead of spanning
  });

  it("ignores edits that cannot apply", () => {
    state().mergeTableLines(0, "row", 3);
    state().splitTableCell(0, 0);
    expect(state().undoStack).toHaveLength(0);
  });
});

describe("blocks in list items", () => {
  const blockDoc = (): Reviewed => ({
    ...doc(),
    elements: [
      { type: "L", page: 1, bbox: [72, 680, 500, 700], items: [{ bbox: [72, 680, 500, 700], text: "1. Step" }] },
      { type: "P", page: 1, bbox: [90, 640, 500, 670], text: "More about step 1" },
      {
        type: "Table",
        page: 1,
        bbox: [90, 560, 500, 630],
        rows: 1,
        cols: 1,
        in_item: true,
        review: [{ code: "list-item-block", level: "confirm", message: "Indented under item 1" }],
        cells: [],
      },
      {
        type: "L",
        page: 1,
        bbox: [72, 500, 500, 550],
        items: [{ bbox: [72, 530, 500, 550], text: "2. Step", level: 1 }],
      },
      { type: "P", page: 1, bbox: [72, 400, 500, 450], text: "After" },
    ],
  });
  beforeEach(() => state().load(blockDoc()));
  const el = (i: number) => state().reviewed!.elements[i];

  it("setInItem reads a paragraph after a list as part of its last item", () => {
    state().setInItem(1, true);
    expect(el(1).in_item).toBe(true);
    expect(state().reviewed!.edits).toEqual(["#2 P read as part of item 1 of #1 L"]);
  });

  it("setInItem needs a list right before, past other blocks in the item", () => {
    state().setInItem(4, true); // right after #4 L
    expect(el(4).in_item).toBe(true);
    state().undo();
    state().setInItem(0, true); // not a P or Table
    expect(state().undoStack).toHaveLength(0);
  });

  it("taking a block out takes the blocks after it out too, and separates the list joined past them", () => {
    state().setInItem(1, true);
    state().continueList(3);
    expect(el(3).continues).toBe(true);
    expect(el(3).items?.[0].level).toBe(1); // a continued list keeps its level
    state().setInItem(1, false);
    expect(el(1).in_item).toBeUndefined();
    expect(el(2).in_item).toBeUndefined();
    expect(el(2).review).toBeUndefined(); // the proposal's flag goes with it
    expect(el(3).continues).toBeUndefined();
    expect(el(3).items?.[0].level).toBeUndefined(); // a list of its own starts at level 0
    expect(state().reviewed!.edits.at(-1)).toBe(
      "#2 P taken out of the list item, with the 1 block after it; #4 L is a list of its own again",
    );
  });

  it.each([
    ["H", () => state().retag(1, "H", 2), "#2 P retagged as H2, out of the list item, with the 1 block after it; #4 L is a list of its own again"],
    ["Figure", () => state().retagMany([1], "Formula"), "1 element (#2) retagged as Formula"],
  ])("a block that becomes a %s leaves the list item, which can hold paragraphs and tables only", (type, change, label) => {
    state().setInItem(1, true);
    state().continueList(3);
    change();
    expect(el(1)).toMatchObject({ type });
    expect(state().reviewed!.elements.some((e) => e.in_item || e.continues)).toBe(false);
    expect(el(2).review).toBeUndefined();
    expect(el(3).items?.[0].level).toBeUndefined();
    expect(state().reviewed!.edits.at(-1)).toBe(label);
    state().undo();
    expect([el(1).in_item, el(2).in_item, el(3).continues]).toEqual([true, true, true]);
  });

  it("a formula read by the model leaves the list item; a caption or a note stays in it", () => {
    state().setInItem(1, true);
    state().retag(1, "Note");
    expect([el(1).in_item, el(2).in_item]).toEqual([true, true]);
    const d = structuredClone(state().reviewed!);
    d.elements[1].review = [{ code: "formula-unreadable", level: "decide", message: "" }];
    state().load(d);
    expect(state().applyFormulaReads([{ page: 1, bbox: el(1).bbox, latex: "x^2" }], "m")).toBe(1);
    expect(el(1)).toMatchObject({ type: "Figure", role: "Formula" });
    expect(el(1).in_item).toBeUndefined();
  });

  it("continueList needs blocks between the two lists", () => {
    state().continueList(3); // #2 P is not in the item: the list before is not reachable
    expect(state().undoStack).toHaveLength(0);
  });

  it("a block with no list right before it gets a note to fix", () => {
    state().setInItem(1, true);
    state().remove(0);
    const notes = notesFor(state().reviewed!.elements)[0];
    expect(notes.map((n) => n.code)).toContain("list-item-no-list");
  });
});
