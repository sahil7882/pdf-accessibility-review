// The fields of a fillable form as the review shows them: the server's reading of the PDF
// (`GET …/fields`) with the reviewer's names and places on top.

import { create } from "zustand";
import { api } from "./api";
import { follow } from "./store";
import type { BBox, DocumentFields, Element, FormField, Reviewed } from "./types";

export interface FieldView {
  field: FormField;
  /** What a screen reader calls it; "" when it has no name. */
  name: string;
  /** The reviewer gave or accepted the name, or it is the form's own. */
  checked: boolean;
  /** On the first button of a group: the question all of them answer. */
  question?: { text: string; checked: boolean };
  /** Where each of its boxes is read. */
  places: FieldPlace[];
}

export interface FieldPlace {
  page: number;
  index: number;
  /** The element it is read with, null when that is not known. */
  element: number | null;
  /** The reviewer chose the element. */
  chosen: boolean;
  cell: [number, number] | null;
  item: number | null;
  /** Read in the element, not after it. */
  inside: boolean;
}

export const KIND_NAME: Record<FormField["kind"], string> = {
  text: "Text field",
  checkbox: "Checkbox",
  radio: "Radio button",
  dropdown: "Dropdown",
  list: "List of choices",
  button: "Button",
  signature: "Signature field",
};

export const fieldKey = (f: { page: number; index: number }) => `${f.page}/${f.index}`;

/** The fields with what the reviewer said. `before`: the elements the server worked with. */
export function fieldViews(found: DocumentFields, before: Element[], reviewed: Reviewed): FieldView[] {
  const { elements } = reviewed;
  const given = new Map((reviewed.fields ?? []).map((f) => [fieldKey(f), f]));
  const chosen = new Map<string, number>();
  elements.forEach((e, i) => e.fields?.forEach((k) => chosen.set(fieldKey({ page: e.page, index: k }), i)));
  const now = new Map<number, number | null>(); // the server's element positions, after the edits since
  const move = (i: number | null) => {
    if (i === null || !before[i]) return null;
    if (!now.has(i)) now.set(i, follow(before, elements, [i])[0] ?? null);
    return now.get(i)!;
  };
  return found.fields.map((field) => {
    const said = given.get(fieldKey(field));
    const g = field.group;
    return {
      field,
      name: said?.name ?? field.name,
      checked: said?.name !== undefined || field.name_from === "pdf",
      ...(g && g.page === field.page && g.index === field.index
        ? {
            question: {
              text: said?.question ?? g.question,
              checked: said?.question !== undefined || g.question_from === "pdf",
            },
          }
        : {}),
      places: field.places.map((p) => {
        const automatic = move(p.element);
        const mine = chosen.get(fieldKey(p));
        const same = mine === undefined || mine === automatic;
        return {
          page: p.page,
          index: p.index,
          element: mine ?? automatic,
          chosen: mine !== undefined,
          cell: same ? p.cell : null,
          item: same ? p.item : null,
          inside: same ? p.inside : elements[mine!].type === "P",
        };
      }),
    };
  });
}

/** Where field `index` of a page is, as far as the server has said. */
export function fieldBox(page: number, index: number): BBox | undefined {
  const { found } = useForm.getState();
  if (!found || found === "failed") return undefined;
  return found.fields.flatMap((f) => f.places).find((p) => p.page === page && p.index === index)?.bbox;
}

/** Fields nobody could fill in by ear, and groups of buttons without a question. */
export function unnamed(views: FieldView[]): number {
  return views.filter((v) => !v.name).length + views.filter((v) => v.question && !v.question.text).length;
}

/** Suggested names and questions nobody has looked at. */
export function unchecked(views: FieldView[]): number {
  return (
    views.filter((v) => v.name && !v.checked).length +
    views.filter((v) => v.question?.text && !v.question.checked).length
  );
}

/** A field as the reading preview says it, and where in its element. */
export interface SaidField {
  key: string;
  name: string;
  kind: string;
  required: boolean;
  question?: string;
  cell: [number, number] | null;
  item: number | null;
  inside: boolean;
}

const KIND_SAID: Record<FormField["kind"], string> = {
  text: "edit",
  checkbox: "checkbox",
  radio: "radio button",
  dropdown: "combo box",
  list: "list box",
  button: "button",
  signature: "signature field",
};

/** The fields read with each element, down the page and along each row. */
export function fieldsByElement(views: FieldView[]): Map<number, SaidField[]> {
  const questions = new Map(views.flatMap((v) => (v.question ? [[fieldKey(v.field), v.question.text]] : [])));
  const found = new Map<number, { said: SaidField; top: number; bottom: number; left: number }[]>();
  for (const v of views)
    v.places.forEach((p, k) => {
      if (p.element === null) return;
      const [left, bottom, , top] = v.field.places[k].bbox;
      const g = v.field.group;
      const said: SaidField = {
        key: fieldKey(p),
        name: v.name,
        kind: KIND_SAID[v.field.kind],
        required: v.field.required,
        ...(g ? { question: questions.get(fieldKey(g)) ?? "" } : {}),
        cell: p.cell,
        item: p.item,
        inside: p.inside,
      };
      found.set(p.element, [...(found.get(p.element) ?? []), { said, top, bottom, left }]);
    });
  const out = new Map<number, SaidField[]>();
  for (const [element, all] of found) {
    all.sort((a, b) => b.top + b.bottom - a.top - a.bottom);
    const rows: (typeof all)[] = [];
    for (const f of all) {
      const row = rows.at(-1);
      const shared = row ? Math.min(row[0].top, f.top) - Math.max(row[0].bottom, f.bottom) : 0;
      if (row && shared > 0.5 * Math.min(row[0].top - row[0].bottom, f.top - f.bottom)) row.push(f);
      else rows.push([f]);
    }
    out.set(element, rows.flatMap((r) => r.sort((a, b) => a.left - b.left)).map((f) => f.said));
  }
  return out;
}

interface FormState {
  docId: string | null;
  found: DocumentFields | "failed" | null;
  /** The elements the server had when it answered. */
  before: Element[];
  /** Ask the server; names and places it suggests depend on the saved elements. */
  read: (docId: string, elements: Element[]) => Promise<void>;
}

export const useForm = create<FormState>()((set, get) => ({
  docId: null,
  found: null,
  before: [],
  read: async (docId, elements) => {
    if (get().docId !== docId) set({ docId, found: null, before: [] });
    try {
      const found = await api.fields(docId);
      if (get().docId === docId) set({ found, before: elements });
    } catch {
      // What was read before is still about right.
      if (get().docId === docId && !get().found) set({ found: "failed" });
    }
  },
}));
