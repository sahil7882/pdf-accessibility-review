import { beforeEach, describe, expect, it } from "vitest";
import { fieldsByElement, fieldViews, unchecked, unnamed } from "./forms";
import { readingOf } from "./reading";
import { useReview } from "./store";
import type { BBox, DocumentFields, Element, FormField, Reviewed } from "./types";

const el = (text: string, more: Partial<Element> = {}): Element => ({ type: "P", page: 1, bbox: [72, 700, 200, 712], text, ...more });
const field = (index: number, element: number | null, more: Partial<FormField> = {}, bbox: BBox = [200, 700, 300, 712]): FormField => ({
  page: 1, index, kind: "text", name: `Field ${index}`, name_from: "page", required: false, read_only: false, flag: null, group: null,
  places: [{ page: 1, index, bbox, element, cell: null, item: null, inside: true }],
  ...more,
});
const form = (...fields: FormField[]): DocumentFields => ({ fields, signed: 0, xfa: null });
const doc = (...elements: Element[]): Reviewed => ({ source: "", title: "", lang: "en", edits: [], dropped: [], elements, artifacts: [] });
const state = () => useReview.getState();
const views = (found: DocumentFields, before: Element[]) => fieldViews(found, before, state().reviewed!);

describe("form fields", () => {
  beforeEach(() => state().load(doc(el("Name"), el("Email"), el("Other"))));

  it("a field follows its element when the reading order changes, until the reviewer puts it elsewhere", () => {
    const before = state().reviewed!.elements;
    const found = form(field(5, 0));
    state().move(0, 2);
    expect(views(found, before)[0].places[0]).toMatchObject({ element: 2, chosen: false });
    state().placeField({ page: 1, index: 5 }, 0, "Field 5");
    expect(state().reviewed!.elements[0].fields).toEqual([5]);
    expect(views(found, before)[0].places[0]).toMatchObject({ element: 0, chosen: true });
    state().placeField({ page: 1, index: 5 }, 1, "Field 5"); // in one place only
    expect(state().reviewed!.elements.map((e) => e.fields)).toEqual([undefined, [5], undefined]);
    state().placeField({ page: 1, index: 5 }, null, "Field 5");
    expect(state().reviewed!.elements.some((e) => e.fields)).toBe(false);
    expect(state().reviewed!.edits.at(-1)).toBe('form field "Field 5" on page 1: read where it stands on the page');
  });

  it("does not put a field on another page", () => {
    state().load(doc(el("a"), el("b", { page: 2 })));
    state().placeField({ page: 1, index: 0 }, 1, "x");
    expect(state().undoStack).toHaveLength(0);
  });

  it("names and questions are given, accepted and put back", () => {
    const group = { page: 1, index: 0, question: "Meal", question_from: "page" };
    const found = form(field(0, 0, { kind: "radio", group }), field(1, 0, { kind: "radio", group }), field(2, 1, { name: "", name_from: "" }), field(3, 1, { name_from: "pdf" }));
    const now = () => views(found, state().reviewed!.elements);
    expect([unnamed(now()), unchecked(now())]).toEqual([1, 3]);
    state().setField(found.fields[2], { name: "Email" });
    state().acceptFields(now());
    expect([unnamed(now()), unchecked(now())]).toEqual([0, 0]);
    expect(state().reviewed!.fields).toHaveLength(3); // the form's own name needs no answer
    expect(state().reviewed!.edits.at(-1)).toBe("3 suggested names of form fields are right");
    state().setField(found.fields[0], { name: null });
    expect(state().reviewed!.fields).toContainEqual({ page: 1, index: 0, question: "Meal" });
    state().undo();
    state().undo();
    state().undo();
    expect(state().reviewed).not.toHaveProperty("fields");
  });

  it("a paragraph that becomes a list item takes its fields along", () => {
    state().load(doc(el("", { type: "L", items: [{ bbox: [72, 720, 200, 732], text: "one" }] }), el("two", { fields: [4] })));
    state().appendToList(1);
    expect(state().reviewed!.elements[0].fields).toEqual([4]);
  });

  it("the preview reads fields in their item, cell or paragraph, along each row", () => {
    const elements = [
      el("Name"),
      el("", { type: "L", items: [{ bbox: [72, 600, 200, 612], text: "one" }, { bbox: [72, 580, 200, 592], text: "two" }] }),
      el("", { type: "Table", rows: 1, cols: 2, cells: [{ row: 0, col: 0, row_span: 1, col_span: 1, bbox: [72, 500, 200, 512], header: null, text: "Day" }] }),
    ];
    state().load(doc(...elements));
    const at = (index: number, element: number, more: object, bbox?: BBox) => {
      const f = field(index, element, {}, bbox);
      Object.assign(f.places[0], more);
      return f;
    };
    const found = form(at(0, 0, {}, [400, 700, 450, 712]), at(1, 0, {}, [250, 699, 300, 711]), at(2, 1, { item: 1 }), at(3, 2, { cell: [0, 1] }));
    const [text, list, table] = readingOf(elements, fieldsByElement(views(found, elements)));
    expect(text.fields!.map((f) => f.name)).toEqual(["Field 1", "Field 0"]);
    expect(list.kind === "list" && list.items.map((i) => i.fields?.length)).toEqual([undefined, 1]);
    expect(table.kind === "table" && table.rows[0].map((c) => c.fields?.[0].name)).toEqual([undefined, "Field 3"]);
  });
});
