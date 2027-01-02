// Review state: the reviewed document plus selection, with every change made through a named
// command. A command is recorded as Immer patches (undo/redo) and as a line in `edits`, the audit
// trail the contract carries to the export.

import { applyPatches, enablePatches, produceWithPatches, type Patch } from "immer";
import { create } from "zustand";
import {
  DOUBTFUL_HEADING,
  boxKey,
  canIndent,
  canOutdent,
  fixLevels,
  headerFor,
  IN_ITEM_TYPES,
  listBefore,
  partsOf,
  itemLevel,
  MODEL_READ,
  pageRanges,
  pagesText,
  subtreeEnd,
  tableJoin,
  tagOf,
  unionBox,
  isDecorative,
  readableFormulas,
  unreadableFormulas,
} from "./review";
import { gridOf, mergeWithNext, splitCell, splitInTwo, type Axis, type Grid, type TextFor } from "./tableGrid";
import { LANG_FLAGS, languageName, langUnchecked, sameLanguage, validLang } from "./languages";
import { isOpen, retext } from "./scans";
import type { FieldView } from "./forms";
import type {
  Artifact,
  BBox,
  BookmarksChoice,
  BoxTag,
  DocumentLink,
  Element,
  ElementSource,
  ElementType,
  FormField,
  FormulaRead,
  FormulasChoice,
  Proposal,
  Reviewed,
  Role,
  TagsChoice,
} from "./types";

enablePatches();

interface Entry {
  label: string;
  patches: Patch[];
  inverse: Patch[];
}

export interface ReviewState {
  reviewed: Reviewed | null;
  selected: number | null;
  /** Elements picked to change together. They keep their pick when the reading order changes. */
  picked: ReadonlySet<number>;
  dirty: boolean;
  undoStack: Entry[];
  redoStack: Entry[];

  /** `unsaved`: it holds edits the server doesn't have yet. */
  load: (reviewed: Reviewed, unsaved?: boolean) => void;
  select: (index: number | null) => void;
  setPicked: (indexes: Iterable<number>) => void;
  /** Change, move or remove several elements in one step. Each returns what was done, or null.
   * Lists and tables keep their type. `texts`: what a figure's box covers, for one turned into text. */
  retagMany: (indexes: number[], type: BoxTag, level?: number, texts?: Map<number, string>) => string | null;
  /** Put them together, in the order they have, the first at position `to`. */
  moveMany: (indexes: number[], to: number) => string | null;
  removeMany: (indexes: number[]) => string | null;
  /** `version` was saved; edits made while it was being saved are still unsaved. */
  markSaved: (version: Reviewed) => void;
  undo: () => void;
  redo: () => void;

  /** Change a heading, paragraph (or caption, note ...) or figure into another. `text`: what the box covers, for a figure turned into text. */
  retag: (index: number, type: BoxTag, level?: number, text?: string) => void;
  /** Set several headings to one level, make them paragraphs, or move each one level up or down
   * (all or none: a move past H1 or H6 changes nothing). Returns what was done, or null. */
  levelHeadings: (indexes: number[], to: number | "P" | "up" | "down") => string | null;
  /** Figure alt text; `from` names the model whose suggestion the reviewer used. */
  setAlt: (index: number, alt: string, from?: string) => void;
  /** The formula's LaTeX as the reviewer accepted it ("" removes it). H, P and Figure only. */
  setLatex: (index: number, latex: string) => void;
  move: (from: number, to: number) => void;
  remove: (index: number) => void;
  /** A figure that conveys nothing: it leaves the structure and is listed (and counted) as the
   * reviewer's decision. `text`: what is printed inside it, skipped with it. */
  markDecorative: (index: number, text?: string) => void;
  /** A decorative image is a figure after all: back into the reading order. */
  restoreFigure: (artifactIndex: number) => void;
  /** Keep one reading of text that two elements cover: remove `drop` in one step, select `keep`. */
  keepReading: (keep: number, drop: number[]) => void;
  /** Record that a reviewer checked (or un-checked) elements; `label` names a batch. */
  setChecked: (indexes: number[], checked: boolean, label?: string) => void;
  /** Mark the element checked and select the next unchecked one after it. */
  checkAndNext: (index: number) => void;
  /** Header rows at the top (column headers) and header columns at the left (row headers). */
  setTableHeaders: (index: number, rows: number, cols: number) => void;
  /** Join list item `item` with the one after it (one item the detector split in two). */
  mergeListItems: (index: number, item: number) => void;
  /** Move list item `item` (with the items nested in it) one level deeper (+1) or back (-1). */
  setListItemLevel: (index: number, item: number, delta: 1 | -1) => void;
  /** Add the paragraph at `index` to the list just before it, as its last item. */
  appendToList: (index: number) => void;
  /** Read a P or Table as part of the list item before it, or as its own block again. */
  setInItem: (index: number, inItem: boolean) => void;
  /** Join a list to the list before it, past the paragraphs and tables in that list's last item. */
  continueList: (index: number) => void;
  /** Replace a list with one paragraph per item (text that only looked like a list). `boxOf`: where a
   * form field of its page is, so that one placed in the list goes to the nearest paragraph. */
  listToParagraphs: (index: number, boxOf?: (field: number) => BBox | undefined) => void;
  /** The list, with all its page parts, is a table of contents; or a plain list again. */
  setContents: (index: number, on: boolean) => void;
  /** Elements in another language than the document (with all their page parts); null: in the
   * document's. Returns what was done, or null. */
  setLanguage: (indexes: number[], lang: string | null) => string | null;
  /** The text of a line read on a scanned page (position in `recognised`), as the reviewer has it,
   * and whether they compared it with the page. The elements it is part of follow. */
  setLine: (line: number, text: string, checked: boolean) => void;
  /** The reviewer compared these lines with the page: they are right. */
  checkLines: (lines: number[]) => void;
  /** Merge table row/column `k` with the next one (a wrapped cell read as a second line). */
  mergeTableLines: (index: number, axis: Axis, k: number, textFor?: TextFor) => void;
  /** Split table row/column `k` in two at its middle (two lines read as one). */
  splitTableLine: (index: number, axis: Axis, k: number, textFor?: TextFor) => void;
  /** Split a merged table cell back into one cell per slot. */
  splitTableCell: (index: number, cell: number, textFor?: TextFor) => void;
  promote: (artifactIndex: number) => void;
  /** Move or resize an element's box; `text` is what the new box covers (H and P only). */
  setBox: (index: number, bbox: BBox, text?: string) => void;
  /** Add an element the detector missed, placed in reading order by its position. */
  addElement: (element: Element) => void;
  setTitle: (title: string) => void;
  setLang: (lang: string) => void;
  /** For an already-tagged original: tag it again, or keep its own tags. */
  setTagsChoice: (choice: TagsChoice) => void;
  /** An original's own bookmarks: keep them, or build new ones from the headings. */
  setBookmarks: (choice: BookmarksChoice) => void;
  /** What a screen reader says for a link; null goes back to what export writes by itself. */
  setLinkText: (link: DocumentLink, text: string | null) => void;
  /** A field's name, or the question of its group of buttons; null goes back to the suggestion. */
  setField: (field: FormField, text: { name: string | null } | { question: string | null }) => void;
  /** These suggested names and questions are right. */
  acceptFields: (views: FieldView[]) => void;
  /** Read a field with element `to`, or (null) where it stands on the page. */
  placeField: (at: { page: number; index: number }, to: number | null, name: string) => void;
  /** Start the review over from a proposal: the layout model's, or the original's own tags.
   * One step, so Undo brings back the elements as they were. */
  startFrom: (source: ElementSource, proposal: Proposal, choice: TagsChoice) => void;
  /** How the unreadable formulas are handled, decided for all at once. */
  setFormulasChoice: (choice: FormulasChoice) => void;
  /** Remove every unreadable formula: its content is exported as decoration. */
  leaveOutFormulas: () => void;
  /** Apply a model pass's readings to the unreadable formulas they were read from: each becomes
   * a Figure with the LaTeX as alt text, flagged as not checked by a person. */
  applyFormulaReads: (results: FormulaRead[], model: string) => number;
  /** For an empty header cell: the header it stands for (empty text removes it). */
  setHeaderText: (index: number, row: number, col: number, text: string) => void;
  /** Join table `index` to the table before it: one table, read with that table's header row.
   * Text between them becomes full-width rows at the top of this part. */
  joinTable: (index: number) => void;
  /** Undo a join: this part is its own table again (rows that were text stay rows). */
  separateTable: (index: number) => void;
  /** Turn an empty header cell into a data cell. */
  makeDataCell: (index: number, row: number, col: number) => void;
  /** The text a character with no Unicode meaning stands for; empty text removes it. */
  setCharacterText: (font: string, code: number, text: string) => void;
}

const FORMULAS_CHOICE_LOG: Record<FormulasChoice, string> = {
  manual: "one by one",
  model: "read all with the formula model",
  leave_out: "left out as decoration",
};

const TAGS_CHOICE_LOG: Record<TagsChoice, string> = {
  retag: "existing tags replaced by new tags",
  repair: "existing tags repaired",
  keep: "existing tags kept",
};

/** Elements whose box is the whole story: lists and tables are made of their items and cells. */
export const BOXED = new Set<ElementType>(["H", "P", "Figure"]);

const boxLabel = (b: BBox) => `[${b.join(", ")}]`;

export const FORMULA_FLAGS = new Set(["formula-unreadable", "formula-as-text"]);

const HEADER_FLAGS = new Set(["table-no-headers", "table-headers-from-style"]);

export function describe(e: Element, index: number): string {
  return `#${index + 1} ${tagOf(e)}`;
}

/** Where promoted furniture goes in reading order: before the first element on a later page, or
 * lower on the same page (the same rule as the backend's review.promote). */
export function promoteIndex(elements: Element[], artifact: Pick<Artifact, "page" | "bbox"> & Partial<Artifact>): number {
  const top = artifact.bbox[3];
  const at = elements.findIndex(
    (e) => e.page > artifact.page || (e.page === artifact.page && e.bbox[3] < top),
  );
  return at === -1 ? elements.length : at;
}

/** "3 elements (#2–4)"; a long scattered list is only counted. */
function several(indexes: number[]): string {
  const n = `${indexes.length} element${indexes.length === 1 ? "" : "s"}`;
  const ranges = pageRanges(indexes.map((i) => i + 1));
  return ranges.split(", ").length > 8 ? n : `${n} (#${ranges})`;
}

/** Take away the detector's flags that the reviewer has just answered. */
function dropFlags(el: Element, ...codes: string[]) {
  if (!el.review) return;
  el.review = el.review.filter((f) => !codes.includes(f.code));
  if (!el.review.length) delete el.review;
}

/** What leaves the list item when the block at `index` does: the blocks after it in the same item
 * (up to `end`), and a list joined past them (`list`), which is a list of its own again. */
function afterInItem(elements: Element[], index: number): { end: number; list: number | null } {
  let end = index + 1;
  while (end < elements.length && elements[end].in_item && IN_ITEM_TYPES.has(elements[end].type)) end++;
  return { end, list: elements[end]?.type === "L" && elements[end].continues ? end : null };
}

function leaveItem(elements: Element[], index: number) {
  const { end, list } = afterInItem(elements, index);
  for (let k = index; k < end; k++) {
    delete elements[k].in_item;
    dropFlags(elements[k], "list-item-block");
  }
  if (list !== null) {
    delete elements[list].continues;
    if (elements[list].items) fixLevels(elements[list].items);
  }
}

/** ", with the 2 blocks after it; #5 L is a list of its own again", or nothing. */
function alsoLeaves(elements: Element[], index: number): string {
  const { end, list } = afterInItem(elements, index);
  const n = end - index - 1;
  return (
    (n ? `, with the ${n} block${n === 1 ? "" : "s"} after it` : "") +
    (list !== null ? `; ${describe(elements[list], list)} is a list of its own again` : "")
  );
}

const typeOf = (tag: BoxTag) => (tag === "H" || tag === "P" ? tag : tag === "Figure" || tag === "Formula" ? "Figure" : "P");

/** Turn the heading, paragraph or figure at `index` into another of these. A list item can hold
 * paragraphs and tables only: anything else is read after the list. */
function applyTag(elements: Element[], index: number, tag: BoxTag, level?: number, text?: string) {
  const el = elements[index];
  const wasFigure = el.type === "Figure";
  const type = typeOf(tag);
  if (el.in_item && type !== "P") leaveItem(elements, index);
  el.type = type;
  if (tag === type) delete el.role;
  else el.role = tag as Role;
  if (type === "H") el.level = level;
  else delete el.level;
  if (type === "Figure") {
    el.alt ??= "";
  } else if (wasFigure) {
    delete el.alt;
    if (text !== undefined) el.text = text;
  }
  dropFlags(el, "code-guessed", DOUBTFUL_HEADING);
  // Math or text turned into a figure (or back) is the reviewer's answer to the formula note.
  if (el.review && (type === "Figure" || wasFigure)) {
    el.review = el.review.filter((f) => !FORMULA_FLAGS.has(f.code));
    if (!el.review.length) delete el.review;
  }
}

/** Fields the reviewer put on `from`, which becomes part of `to`, stay with its words. */
function takeFields(to: Element, from: Element) {
  if (from.fields?.length && from.page === to.page) to.fields = [...(to.fields ?? []), ...from.fields];
}

/** Record the reviewer's text for a field, or (null) forget it. */
function sayField(d: Reviewed, at: { page: number; index: number }, key: "name" | "question", value: string | null) {
  d.fields ??= [];
  const same = (f: { page: number; index: number }) => f.page === at.page && f.index === at.index;
  if (!d.fields.some(same)) d.fields.push({ page: at.page, index: at.index });
  const said = d.fields.find(same)!; // the draft's copy
  if (value === null) delete said[key];
  else said[key] = value;
  d.fields = d.fields.filter((f) => f.name !== undefined || f.question !== undefined);
  if (!d.fields.length) delete d.fields;
}

/** Give an element its language, or (undefined) the document's; either answers the question. */
function speak(el: Element, lang: string | undefined) {
  if (lang) el.lang = lang;
  else delete el.lang;
  if (el.review) {
    el.review = el.review.filter((f) => !LANG_FLAGS.has(f.code));
    if (!el.review.length) delete el.review;
  }
}

/** Where the elements at `indexes` are after an edit, an undo or a redo. An untouched element is
 * the same object, or an equal copy (undo copies what it brings back); one that changed in place is
 * found by its position. Anything else is left out: a lost pick is safer than a wrong one. */
export function follow(before: Element[], after: Element[], indexes: Iterable<number>): number[] {
  const wanted = [...indexes];
  if (!wanted.length || before === after) return wanted;
  const now = new Map(after.map((e, i) => [e, i]));
  if (wanted.every((i) => now.has(before[i]))) return wanted.map((i) => now.get(before[i])!);

  const old = new Set(before);
  const copies = new Map<string, number[]>(); // elements that are new objects, by content
  after.forEach((e, i) => {
    if (old.has(e)) return;
    const key = JSON.stringify(e);
    copies.set(key, [...(copies.get(key) ?? []), i]);
  });
  const found = new Set<number>();
  const changed: number[] = [];
  const known = new Set<string>(); // content that was there before: moved, not changed
  before.forEach((e) => !now.has(e) && known.add(JSON.stringify(e)));
  for (const i of wanted) {
    const at = now.get(before[i]) ?? copies.get(JSON.stringify(before[i]))?.shift();
    if (at !== undefined) found.add(at);
    else changed.push(i);
  }
  if (before.length === after.length)
    for (const i of changed) if (!old.has(after[i]) && !known.has(JSON.stringify(after[i]))) found.add(i);
  return [...found].sort((a, b) => a - b);
}

export const useReview = create<ReviewState>()((set, get) => {
  /** Apply a command: change the document, log `label` in `edits`, push the undo entry. */
  const command = (label: string, recipe: (draft: Reviewed) => void, select?: number | null) => {
    const current = get().reviewed;
    if (!current) return;
    const [next, patches, inverse] = produceWithPatches(current, (draft) => {
      recipe(draft);
      draft.edits.push(label);
    });
    if (patches.length <= 1) return; // only the log line changed: nothing to record
    set((s) => ({
      reviewed: next,
      dirty: true,
      undoStack: [...s.undoStack, { label, patches, inverse }],
      redoStack: [],
      selected: select === undefined ? s.selected : select,
      picked: new Set(follow(current.elements, next.elements, s.picked)),
    }));
  };

  /** The elements among `indexes`, in reading order. */
  const inOrder = (indexes: number[]) => {
    const elements = get().reviewed?.elements ?? [];
    return [...new Set(indexes)].filter((i) => elements[i]).sort((a, b) => a - b);
  };

  /** Apply a grid edit to table `index`; `line`/`delta` keep the repeated header rows in step. */
  const editGrid = (
    index: number,
    edit: (g: Grid) => Grid | null,
    what: string,
    axis: Axis,
    line: number,
    delta: number,
  ) => {
    const e = get().reviewed?.elements[index];
    if (!e || e.type !== "Table" || !e.cells?.length) return;
    const next = edit(gridOf(e));
    if (!next) return;
    command(`${describe(e, index)} ${what}: now ${next.rows}×${next.cols}`, (d) => {
      const t = d.elements[index];
      t.cells = next.cells;
      t.rows = next.rows;
      t.cols = next.cols;
      if (axis === "row" && delta && t.repeat_header_rows && line < t.repeat_header_rows) {
        t.repeat_header_rows = Math.max(0, Math.min(next.rows, t.repeat_header_rows + delta));
        if (!t.repeat_header_rows) delete t.repeat_header_rows;
      }
    });
  };

  return {
    reviewed: null,
    selected: null,
    picked: new Set(),
    dirty: false,
    undoStack: [],
    redoStack: [],

    load: (reviewed, unsaved = false) =>
      set({ reviewed, selected: null, picked: new Set(), dirty: unsaved, undoStack: [], redoStack: [] }),
    select: (index) => set({ selected: index }),
    setPicked: (indexes) => set({ picked: new Set(indexes) }),
    markSaved: (version) => set((s) => (s.reviewed === version ? { dirty: false } : {})),

    undo: () => {
      const { reviewed, undoStack } = get();
      const entry = undoStack.at(-1);
      if (!reviewed || !entry) return;
      const next = applyPatches(reviewed, entry.inverse);
      set((s) => ({
        reviewed: next,
        undoStack: s.undoStack.slice(0, -1),
        redoStack: [...s.redoStack, entry],
        dirty: true,
        selected: clamp(s.selected, next.elements.length),
        picked: new Set(follow(reviewed.elements, next.elements, s.picked)),
      }));
    },
    redo: () => {
      const { reviewed, redoStack } = get();
      const entry = redoStack.at(-1);
      if (!reviewed || !entry) return;
      const next = applyPatches(reviewed, entry.patches);
      set((s) => ({
        reviewed: next,
        redoStack: s.redoStack.slice(0, -1),
        undoStack: [...s.undoStack, entry],
        dirty: true,
        selected: clamp(s.selected, next.elements.length),
        picked: new Set(follow(reviewed.elements, next.elements, s.picked)),
      }));
    },

    retag: (index, type, level, text) => {
      const e = get().reviewed?.elements[index];
      if (!e || !BOXED.has(e.type)) return;
      const newLevel = type === "H" ? (level ?? e.level ?? 1) : undefined;
      const name = type === "H" ? `H${newLevel}` : type;
      if (tagOf(e) === name && e.level === newLevel) return;
      const elements = get().reviewed!.elements;
      const leaves = e.in_item && typeOf(type) !== "P" ? `, out of the list item${alsoLeaves(elements, index)}` : "";
      command(`${describe(e, index)} retagged as ${name}${leaves}`, (d) =>
        applyTag(d.elements, index, type, newLevel, text),
      );
    },

    retagMany: (indexes, type, level = 1, texts) => {
      const elements = get().reviewed?.elements ?? [];
      const target = type === "H" ? level : undefined;
      const name = type === "H" ? `H${level}` : type;
      const change = inOrder(indexes).filter(
        (i) => BOXED.has(elements[i].type) && !(tagOf(elements[i]) === name && elements[i].level === target),
      );
      if (!change.length) return null;
      const label = `${several(change)} retagged as ${name}`;
      command(label, (d) => {
        for (const i of change) applyTag(d.elements, i, type, target, texts?.get(i));
      });
      return label;
    },

    moveMany: (indexes, to) => {
      const elements = get().reviewed?.elements ?? [];
      const moved = inOrder(indexes);
      const at = Math.min(Math.max(0, to), elements.length - moved.length);
      if (!moved.length || moved.every((i, k) => i === at + k)) return null;
      const gone = new Set(moved);
      const order = elements.map((_, i) => i).filter((i) => !gone.has(i));
      order.splice(at, 0, ...moved);
      const label = `reading order: ${several(moved)} moved to position ${at + 1}`;
      const { selected } = get();
      command(
        label,
        (d) => {
          d.elements = order.map((i) => elements[i]);
        },
        selected === null ? null : order.indexOf(selected),
      );
      return label;
    },

    removeMany: (indexes) => {
      const elements = get().reviewed?.elements ?? [];
      const gone = inOrder(indexes);
      if (!gone.length) return null;
      const label = `${several(gone)} removed: ${gone.length === 1 ? "its" : "their"} content becomes an Artifact`;
      const { selected } = get();
      command(
        label,
        (d) => {
          const drop = new Set(gone);
          d.elements = elements.filter((_, i) => !drop.has(i));
        },
        selected === null || gone.includes(selected) ? null : selected - gone.filter((i) => i < selected).length,
      );
      return label;
    },

    levelHeadings: (indexes, to) => {
      const elements = get().reviewed?.elements ?? [];
      const levelOf = (i: number) => elements[i].level ?? 1;
      const target = (i: number) => (to === "up" ? levelOf(i) - 1 : to === "down" ? levelOf(i) + 1 : to);
      const changed = indexes.filter((i) => elements[i]?.type === "H" && target(i) !== elements[i].level);
      if (!changed.length || changed.some((i) => target(i) === 0 || target(i) === 7)) return null;
      const n = `${changed.length} heading${changed.length === 1 ? "" : "s"}`;
      const label =
        to === "P"
          ? `${n} turned into ${changed.length === 1 ? "a paragraph" : "paragraphs"}`
          : typeof to === "number"
            ? `${n} set to H${to}`
            : `${n} moved one level ${to}`;
      command(label, (d) => {
        for (const i of changed) {
          const level = target(i);
          dropFlags(d.elements[i], DOUBTFUL_HEADING);
          if (level === "P") {
            d.elements[i].type = "P";
            delete d.elements[i].level;
          } else d.elements[i].level = level as number;
        }
      });
      return label;
    },

    setAlt: (index, alt, from) => {
      const e = get().reviewed?.elements[index];
      if (!e || e.type !== "Figure" || (e.alt ?? "") === alt) return;
      const what = alt ? (from ? `set from ${from}'s suggestion` : "set") : "cleared";
      command(`${describe(e, index)} alt text ${what}`, (d) => {
        d.elements[index].alt = alt;
      });
    },

    setLatex: (index, latex) => {
      const e = get().reviewed?.elements[index];
      const value = latex.trim();
      if (!e || !BOXED.has(e.type) || (e.latex ?? "") === value) return;
      command(`${describe(e, index)} formula LaTeX ${value ? (e.latex ? "changed" : "set") : "removed"}`, (d) => {
        if (value) d.elements[index].latex = value;
        else delete d.elements[index].latex;
      });
    },

    move: (from, to) => {
      const els = get().reviewed?.elements;
      if (!els || from === to || !els[from] || to < 0 || to >= els.length) return;
      command(
        `reading order: ${describe(els[from], from)} moved to position ${to + 1}`,
        (d) => {
          const [moved] = d.elements.splice(from, 1);
          d.elements.splice(to, 0, moved);
        },
        to,
      );
    },

    remove: (index) => {
      const e = get().reviewed?.elements[index];
      if (!e) return;
      const n = get().reviewed!.elements.length - 1;
      command(
        `${describe(e, index)} removed: its content becomes an Artifact`,
        (d) => {
          d.elements.splice(index, 1);
        },
        n === 0 ? null : Math.min(index, n - 1),
      );
    },

    markDecorative: (index, text = "") => {
      const e = get().reviewed?.elements[index];
      if (e?.type !== "Figure") return;
      const left = get().reviewed!.elements.length - 1;
      command(
        `${describe(e, index)} on page ${e.page} marked as decorative`,
        (d) => {
          d.elements.splice(index, 1);
          d.artifacts.push({
            kind: "decorative",
            page: e.page,
            bbox: [...e.bbox],
            text,
            ...(e.alt?.trim() ? { alt: e.alt } : {}),
          });
        },
        left === 0 ? null : Math.min(index, left - 1),
      );
    },

    restoreFigure: (artifactIndex) => {
      const r = get().reviewed;
      const a = r?.artifacts[artifactIndex];
      if (!r || !a || !isDecorative(a)) return;
      const at = promoteIndex(r.elements, a);
      command(
        `decorative image on page ${a.page} is a figure again (#${at + 1})`,
        (d) => {
          d.elements.splice(at, 0, { type: "Figure", page: a.page, bbox: [...a.bbox], alt: a.alt ?? "" });
          d.artifacts.splice(artifactIndex, 1);
        },
        at,
      );
    },

    keepReading: (keep, drop) => {
      const elements = get().reviewed?.elements;
      if (!elements || !elements[keep] || drop.length === 0 || drop.includes(keep)) return;
      const gone = [...new Set(drop)].filter((i) => elements[i]).sort((a, b) => a - b);
      const label =
        `overlap on page ${elements[keep].page}: kept ${describe(elements[keep], keep)}, removed ` +
        gone.map((i) => describe(elements[i], i)).join(", ");
      const keptAt = keep - gone.filter((i) => i < keep).length;
      command(
        label,
        (d) => {
          for (const i of [...gone].reverse()) d.elements.splice(i, 1);
        },
        keptAt,
      );
    },

    setChecked: (indexes, checked, label) => {
      const elements = get().reviewed?.elements;
      if (!elements) return;
      const change = indexes.filter((i) => elements[i] && Boolean(elements[i].confirmed) !== checked);
      if (!change.length) return;
      const text =
        label ??
        (change.length === 1
          ? `${describe(elements[change[0]], change[0])} ${checked ? "checked" : "unchecked"}`
          : `${change.length} elements ${checked ? "checked" : "unchecked"}`);
      command(text, (d) => {
        for (const i of change) {
          if (checked) d.elements[i].confirmed = true;
          else delete d.elements[i].confirmed;
        }
      });
    },

    checkAndNext: (index) => {
      get().setChecked([index], true);
      const elements = get().reviewed?.elements ?? [];
      const n = elements.length;
      for (let step = 1; step < n; step++) {
        const i = (index + step) % n;
        if (!elements[i].confirmed) return set({ selected: i });
      }
    },

    setTableHeaders: (index, rows, cols) => {
      const e = get().reviewed?.elements[index];
      if (!e || e.type !== "Table" || !e.cells?.length) return;
      const n = (k: number, one: string) => `${k} ${one}${k === 1 ? "" : "s"}`;
      command(`${describe(e, index)} headers: ${n(rows, "header row")}, ${n(cols, "header column")}`, (d) => {
        const t = d.elements[index];
        for (const c of t.cells ?? []) {
          // An empty cell already made a data cell stays one: a blank header reads as nothing.
          if (!(c.header === null && !c.text.trim())) c.header = headerFor(c.row, c.col, rows, cols);
          if (!c.header) delete c.header_text;
        }
        // The reviewer has now decided the headers: the proposal's header to-dos are done.
        if (t.review) {
          t.review = t.review.filter((f) => !HEADER_FLAGS.has(f.code));
          if (!t.review.length) delete t.review;
        }
      });
    },

    mergeListItems: (index, item) => {
      const e = get().reviewed?.elements[index];
      const items = e?.type === "L" ? e.items : undefined;
      if (!e || !items?.[item] || !items[item + 1]) return;
      command(`${describe(e, index)} items ${item + 1} and ${item + 2} merged`, (d) => {
        const list = d.elements[index].items!;
        const [a, b] = [list[item], list[item + 1]];
        a.bbox = unionBox(a.bbox, b.bbox);
        a.text = [a.text.trim(), b.text.trim()].filter(Boolean).join(" ");
        list.splice(item + 1, 1);
        fixLevels(list, d.elements[index].continues); // items nested in the second one move up
      });
    },

    setListItemLevel: (index, item, delta) => {
      const e = get().reviewed?.elements[index];
      const items = e?.type === "L" ? e.items : undefined;
      if (!e || !items?.[item]) return;
      if (delta > 0 ? !canIndent(items, item, e.continues) : !canOutdent(items, item)) return;
      const level = itemLevel(items[item]) + delta;
      const end = subtreeEnd(items, item);
      const nested = end - item - 1;
      command(
        `${describe(e, index)} item ${item + 1}${nested ? ` and the ${nested} item${nested === 1 ? "" : "s"} in it` : ""} ` +
          (delta > 0 ? `indented to level ${level + 1}` : `outdented to level ${level + 1}`),
        (d) => {
          const list = d.elements[index].items!;
          for (let k = item; k < end; k++) {
            const v = itemLevel(list[k]) + delta;
            if (v) list[k].level = v;
            else delete list[k].level;
          }
        },
      );
    },

    appendToList: (index) => {
      const els = get().reviewed?.elements;
      const p = els?.[index];
      const list = els?.[index - 1];
      if (!p || !list || p.type !== "P" || list.type !== "L" || list.page !== p.page) return;
      command(
        `${describe(p, index)} added to ${describe(list, index - 1)} as item ${(list.items?.length ?? 0) + 1}`,
        (d) => {
          const l = d.elements[index - 1];
          (l.items ??= []).push({ bbox: [...p.bbox], text: p.text ?? "" });
          l.bbox = unionBox(l.bbox, p.bbox);
          takeFields(l, p);
          d.elements.splice(index, 1);
        },
        index - 1,
      );
    },

    setInItem: (index, inItem) => {
      const els = get().reviewed?.elements;
      const e = els?.[index];
      if (!els || !e || !IN_ITEM_TYPES.has(e.type) || Boolean(e.in_item) === inItem) return;
      const list = listBefore(els, index);
      if (inItem && list === null) return;
      const what = inItem
        ? `${describe(e, index)} read as part of item ${els[list!].items?.length ?? 0} of ${describe(els[list!], list!)}`
        : `${describe(e, index)} taken out of the list item${alsoLeaves(els, index)}`;
      command(what, (d) => {
        if (inItem) d.elements[index].in_item = true;
        else leaveItem(d.elements, index);
      });
    },
    continueList: (index) => {
      const els = get().reviewed?.elements;
      const e = els?.[index];
      if (!els || !e || e.type !== "L" || e.continues) return;
      const list = listBefore(els, index);
      if (list === null || list === index - 1) return;
      command(`${describe(e, index)} joined to ${describe(els[list], list)}, past the text in its last item`, (d) => {
        const l = d.elements[index];
        l.continues = true;
        if (l.items) fixLevels(l.items, true);
      });
    },

    setContents: (index, on) => {
      const els = get().reviewed?.elements;
      const e = els?.[index];
      if (!els || e?.type !== "L" || (e.role === "TOC") === on) return;
      const parts = partsOf(els, index);
      command(`${describe(els[parts[0]], parts[0])} ${on ? "is a table of contents" : "is a plain list again"}`, (d) => {
        for (const i of parts) {
          const part = d.elements[i];
          if (on) part.role = "TOC";
          else delete part.role;
          part.review = part.review?.filter((f) => f.code !== "contents-guessed");
          if (!part.review?.length) delete part.review;
        }
      });
    },

    setLanguage: (indexes, lang) => {
      const current = get().reviewed;
      if (!current || (lang !== null && !validLang(lang))) return null;
      const { elements } = current;
      const to = lang === null || sameLanguage(lang, current.lang) ? undefined : lang;
      const change = inOrder(indexes.flatMap((i) => (elements[i] ? partsOf(elements, i) : []))).filter(
        (i) => elements[i].lang !== to,
      );
      if (!change.length) return null;
      const what = change.length === 1 ? describe(elements[change[0]], change[0]) : several(change);
      const label = `${what} ${to ? `marked as ${languageName(to)}` : "in the document's language again"}`;
      command(label, (d) => {
        for (const i of change) speak(d.elements[i], to);
      });
      return label;
    },

    setLine: (line, text, checked) => {
      const l = get().reviewed?.recognised?.[line];
      const value = text.replace(/\s+/g, " ").trim();
      if (!l || (l.text === value && Boolean(l.checked) === checked)) return;
      const what =
        l.text !== value
          ? value
            ? `corrected: "${l.text}" is "${value}"`
            : `emptied: "${l.text}" is not text`
          : checked
            ? "compared"
            : "to compare again";
      command(`scanned page ${l.page}: line ${what}`, (d) => {
        const target = d.recognised![line];
        const old = target.text;
        if (old !== value) {
          target.read ??= old;
          target.text = value;
          if (target.read === value) delete target.read;
          retext(d.elements, d.recognised!, target, old);
        }
        if (checked) target.checked = true;
        else delete target.checked;
      });
    },

    checkLines: (lines) => {
      const all = get().reviewed?.recognised ?? [];
      const change = lines.filter((i) => all[i] && isOpen(all[i]));
      if (!change.length) return;
      const pages = pagesText([...new Set(change.map((i) => all[i].page))]);
      command(`scanned ${pages}: ${change.length} line${change.length === 1 ? "" : "s"} compared`, (d) => {
        for (const i of change) d.recognised![i].checked = true;
      });
    },

    listToParagraphs: (index, boxOf) => {
      const e = get().reviewed?.elements[index];
      const items = e?.type === "L" ? e.items : undefined;
      if (!e || !items?.length) return;
      command(
        `${describe(e, index)} turned into ${items.length} paragraph${items.length === 1 ? "" : "s"}`,
        (d) => {
          const made: Element[] = items.map((it) => ({ type: "P", page: e.page, bbox: [...it.bbox], text: it.text, ...(e.lang ? { lang: e.lang } : {}) }));
          for (const field of e.fields ?? []) {
            const box = boxOf?.(field);
            const away = (p: Element) => (box ? Math.abs(p.bbox[1] + p.bbox[3] - box[1] - box[3]) : 0);
            const to = made.reduce((a, b) => (away(b) < away(a) ? b : a));
            to.fields = [...(to.fields ?? []), field];
          }
          d.elements.splice(index, 1, ...made);
        },
        index,
      );
    },

    mergeTableLines: (index, axis, k, textFor) => {
      const name = axis === "row" ? "rows" : "columns";
      editGrid(index, (g) => mergeWithNext(g, axis, k, textFor), `${name} ${k + 1} and ${k + 2} merged`, axis, k + 1, -1);
    },
    splitTableLine: (index, axis, k, textFor) => {
      editGrid(index, (g) => splitInTwo(g, axis, k, undefined, textFor), `${axis === "row" ? "row" : "column"} ${k + 1} split in two`, axis, k, 1);
    },
    splitTableCell: (index, cell, textFor) => {
      const c = get().reviewed?.elements[index]?.cells?.[cell];
      if (!c) return;
      editGrid(index, (g) => splitCell(g, cell, textFor), `merged cell at row ${c.row + 1}, column ${c.col + 1} split`, "col", 0, 0);
    },

    promote: (artifactIndex) => {
      const r = get().reviewed;
      const a = r?.artifacts[artifactIndex];
      if (!r || !a) return;
      const at = promoteIndex(r.elements, a);
      command(
        `${a.kind.replace("page_", "")} on page ${a.page} promoted to content (P #${at + 1})`,
        (d) => {
          d.elements.splice(at, 0, { type: "P", page: a.page, bbox: [...a.bbox], text: a.text });
          d.artifacts.splice(artifactIndex, 1);
        },
        at,
      );
    },

    setBox: (index, bbox, text) => {
      const e = get().reviewed?.elements[index];
      if (!e || !BOXED.has(e.type)) return;
      const box = bbox.map((v) => Math.round(v * 100) / 100) as BBox;
      if (box.every((v, i) => v === e.bbox[i])) return;
      command(`${describe(e, index)} box changed to ${boxLabel(box)}`, (d) => {
        const el = d.elements[index];
        el.bbox = box;
        if (text !== undefined && (el.type === "H" || el.type === "P")) el.text = text;
      });
    },

    addElement: (element) => {
      const r = get().reviewed;
      if (!r || !BOXED.has(element.type)) return;
      const box = element.bbox.map((v) => Math.round(v * 100) / 100) as BBox;
      const at = promoteIndex(r.elements, { page: element.page, bbox: box });
      command(
        `${describe(element, at)} added on page ${element.page} at ${boxLabel(box)}`,
        (d) => {
          d.elements.splice(at, 0, { ...element, bbox: box });
        },
        at,
      );
    },

    setTitle: (title) => {
      if (get().reviewed?.title === title) return;
      command(`title set to "${title}"`, (d) => {
        d.title = title;
      });
    },
    setLang: (lang) => {
      const current = get().reviewed;
      if (!current || !validLang(lang)) return;
      const same = current.lang === lang;
      // Committing the same language again confirms a guessed default; otherwise nothing to do.
      if (same && !langUnchecked(current)) return;
      command(same ? `language ${lang} confirmed` : `language set to ${lang}`, (d) => {
        d.lang = lang;
        d.lang_from = "set";
        // Parts marked as in this language are now in the document's.
        for (const e of d.elements) if (e.lang && sameLanguage(e.lang, lang)) speak(e, undefined);
      });
    },
    setTagsChoice: (choice) => {
      const current = get().reviewed;
      if (!current || current.tags_choice === undefined || current.tags_choice === choice) return;
      command(TAGS_CHOICE_LOG[choice], (d) => {
        d.tags_choice = choice;
      });
    },
    setBookmarks: (choice) => {
      const current = get().reviewed;
      if (!current || (current.bookmarks ?? "keep") === choice) return;
      command(
        choice === "headings" ? "bookmarks: built from the headings" : "bookmarks: the original's kept",
        (d) => {
          d.bookmarks = choice;
        },
      );
    },
    setLinkText: (link, text) => {
      const current = get().reviewed;
      if (!current) return;
      const same = (l: { page: number; index: number }) => l.page === link.page && l.index === link.index;
      if ((current.links?.find(same)?.text ?? null) === text) return;
      const name = `link "${(link.text || link.target).slice(0, 60)}" on page ${link.page}`;
      command(text === null ? `${name}: description put back` : `${name}: described as "${text}"`, (d) => {
        const rest = (d.links ?? []).filter((l) => !same(l));
        if (text !== null) rest.push({ page: link.page, index: link.index, text });
        if (rest.length) d.links = rest;
        else delete d.links;
      });
    },
    setField: (field, text) => {
      const current = get().reviewed;
      if (!current) return;
      const [key, value] = Object.entries(text)[0] as ["name" | "question", string | null];
      const before = current.fields?.find((f) => f.page === field.page && f.index === field.index)?.[key];
      if ((before ?? null) === value) return;
      const what = key === "name" ? `form field "${(field.name || field.kind).slice(0, 60)}" on page ${field.page}` : `question of the buttons on page ${field.page}`;
      command(value === null ? `${what}: suggestion put back` : `${what}: ${key === "name" ? "named" : "set to"} "${value}"`, (d) =>
        sayField(d, field, key, value),
      );
    },
    acceptFields: (views) => {
      const names = views.filter((v) => v.name && !v.checked);
      const questions = views.filter((v) => v.question?.text && !v.question.checked);
      const n = names.length + questions.length;
      if (!n) return;
      command(`${n} suggested name${n === 1 ? "" : "s"} of form fields ${n === 1 ? "is" : "are"} right`, (d) => {
        for (const v of names) sayField(d, v.field, "name", v.name);
        for (const v of questions) sayField(d, v.field, "question", v.question!.text);
      });
    },
    placeField: (at, to, name) => {
      const elements = get().reviewed?.elements;
      const target = to === null ? undefined : elements?.[to];
      if (!elements || (to !== null && target?.page !== at.page) || target?.fields?.includes(at.index)) return;
      const label = `form field "${name.slice(0, 60)}" on page ${at.page}`;
      command(target ? `${label}: read with ${describe(target, to!)}` : `${label}: read where it stands on the page`, (d) => {
        for (const e of d.elements)
          if (e.page === at.page && e.fields?.includes(at.index)) {
            e.fields = e.fields.filter((k) => k !== at.index);
            if (!e.fields.length) delete e.fields;
          }
        if (to !== null) (d.elements[to].fields ??= []).push(at.index);
      });
    },
    joinTable: (index) => {
      const elements = get().reviewed?.elements;
      if (!elements) return;
      const join = tableJoin(elements, index);
      if (join.problem || join.target === null || elements[index].continues) return;
      const e = elements[index];
      const labels = join.between.length;
      const what = labels ? ` (${labels} line${labels === 1 ? "" : "s"} of text between became rows)` : "";
      command(
        `${describe(e, index)} joined to #${join.target + 1}, read with its header row${what}`,
        (d) => {
          const t = d.elements[index];
          const cols = t.cols ?? 1;
          const rows = join.between.map((k, i) => {
            const label = d.elements[k];
            return { row: i, col: 0, row_span: 1, col_span: cols, bbox: label.bbox, header: null, text: label.text ?? "" };
          });
          for (const k of join.between) takeFields(t, d.elements[k]);
          for (const c of t.cells ?? []) c.row += labels;
          t.cells = [...rows, ...(t.cells ?? [])];
          t.rows = (t.rows ?? 0) + labels;
          for (const r of rows) t.bbox = unionBox(t.bbox, r.bbox);
          t.continues = true;
          if (t.review) {
            t.review = t.review.filter((f) => !HEADER_FLAGS.has(f.code));
            if (!t.review.length) delete t.review;
          }
          d.elements.splice(join.target! + 1, labels);
        },
        index - labels,
      );
    },
    separateTable: (index) => {
      const e = get().reviewed?.elements[index];
      if (!e?.continues) return;
      command(`${describe(e, index)} separated from the table before it`, (d) => {
        const t = d.elements[index];
        delete t.continues;
        delete t.repeat_header_rows;
        if (t.items) fixLevels(t.items); // a list of its own starts at its outer level
      });
    },
    setHeaderText: (index, row, col, text) => {
      const e = get().reviewed?.elements[index];
      const c = e?.cells?.find((x) => x.row === row && x.col === col);
      if (!e || !c?.header || (c.header_text ?? "") === text) return;
      const where = `${describe(e, index)} row ${row + 1}, column ${col + 1}`;
      command(text ? `${where}: header text "${text}"` : `${where}: header text removed`, (d) => {
        const cell = d.elements[index].cells!.find((x) => x.row === row && x.col === col)!;
        if (text) cell.header_text = text;
        else delete cell.header_text;
      });
    },
    makeDataCell: (index, row, col) => {
      const e = get().reviewed?.elements[index];
      const c = e?.cells?.find((x) => x.row === row && x.col === col);
      if (!e || !c?.header) return;
      command(`${describe(e, index)} row ${row + 1}, column ${col + 1}: data cell, not a header`, (d) => {
        const cell = d.elements[index].cells!.find((x) => x.row === row && x.col === col)!;
        cell.header = null;
        delete cell.header_text;
      });
    },
    setCharacterText: (font, code, text) => {
      const current = get().reviewed;
      if (!current) return;
      const before = current.characters?.find((c) => c.font === font && c.code === code)?.text ?? "";
      if (before === text) return;
      const face = font.replace(/^[A-Z]{6}\+/, "");
      command(
        text ? `character ${code} of ${face} reads as "${text}"` : `character ${code} of ${face}: text removed`,
        (d) => {
          const rest = (d.characters ?? []).filter((c) => !(c.font === font && c.code === code));
          d.characters = text ? [...rest, { font, code, text }] : rest;
        },
      );
    },
    setFormulasChoice: (choice) => {
      if (!get().reviewed || get().reviewed?.formulas_choice === choice) return;
      command(`unreadable formulas: ${FORMULAS_CHOICE_LOG[choice]}`, (d) => {
        d.formulas_choice = choice;
      });
    },
    leaveOutFormulas: () => {
      const current = get().reviewed;
      if (!current) return;
      const drop = new Set(unreadableFormulas(current.elements));
      if (!drop.size) return;
      command(
        `${drop.size} unreadable formula${drop.size === 1 ? "" : "s"} left out as decoration`,
        (d) => {
          d.elements = d.elements.filter((_, i) => !drop.has(i));
          d.formulas_left_out = (d.formulas_left_out ?? 0) + drop.size;
          d.formulas_choice = "leave_out";
        },
        null,
      );
    },
    applyFormulaReads: (results, model) => {
      const current = get().reviewed;
      if (!current) return 0;
      const read = new Map(results.filter((r) => r.latex).map((r) => [boxKey(r.page, r.bbox), r.latex!]));
      const targets = [...unreadableFormulas(current.elements), ...readableFormulas(current.elements)]
        .sort((a, b) => a - b)
        .filter((i) => read.has(boxKey(current.elements[i].page, current.elements[i].bbox)));
      if (!targets.length) return 0;
      const flag = {
        code: MODEL_READ,
        level: "confirm" as const,
        message: `Read by ${model}; nobody has checked it. Compare it with the page and fix the alt text: until you check this element, the export reports it as unchecked.`,
      };
      command(
        `${targets.length} formula${targets.length === 1 ? "" : "s"} read by ${model} (not checked)`,
        (d) => {
          for (const i of targets) {
            const el = d.elements[i];
            const latex = read.get(boxKey(el.page, el.bbox))!;
            applyTag(d.elements, i, "Formula");
            el.latex = latex;
            el.alt = latex;
            el.review = [...(el.review ?? []).filter((f) => !FORMULA_FLAGS.has(f.code)), flag];
            delete el.confirmed;
          }
          d.formulas_choice = "model";
        },
      );
      return targets.length;
    },
    startFrom: (source, proposal, choice) => {
      const label = source === "tags" ? "review started from the existing tags" : "review started from the detected layout";
      command(
        label,
        (d) => {
          d.elements = proposal.elements;
          // They were detected with the text as it was first read.
          for (const l of d.recognised ?? []) if (l.read !== undefined) retext(d.elements, d.recognised!, l, l.read);
          d.artifacts = proposal.artifacts;
          d.elements_from = source;
          d.tags_choice = choice;
          // What was decided about the formulas of the elements that are gone.
          delete d.formulas_left_out;
          delete d.formulas_choice;
        },
        null,
      );
    },
  };
});

function clamp(selected: number | null, length: number): number | null {
  if (selected === null || length === 0) return null;
  return Math.min(selected, length - 1);
}

export type { ElementType };
