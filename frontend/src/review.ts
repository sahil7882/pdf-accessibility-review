// What the reviewer sees about each element: a one-line summary and the review notes. Notes come
// from the pipeline (`review` flags in the contract) plus a few checks done here, on the current
// edit state, so they update as the reviewer works. None of them is a PDF/UA verdict (D5): they
// point at what a person should look at.

import type { Artifact, Element, ReviewFlag } from "./types";

export type NoteLevel = ReviewFlag["level"];

export interface Note {
  code: string;
  level: NoteLevel; // "decide": the reviewer must act; "confirm": the reviewer should check
  message: string;
}

/** The tag as a reviewer reads it: H2, P, L, Table, Figure. */
export function tagOf(e: Element): string {
  return e.type === "H" ? `H${e.level ?? 1}` : e.type;
}

export const TYPE_NAME: Record<Element["type"], string> = {
  H: "Heading",
  P: "Paragraph",
  L: "List",
  Table: "Table",
  Figure: "Figure",
};

export function missingAlt(e: Element): boolean {
  return e.type === "Figure" && !e.alt?.trim();
}

export function columnHeaders(e: Element): string[] {
  return (e.cells ?? [])
    .filter((c) => c.header === "column")
    .sort((a, b) => a.row - b.row || a.col - b.col)
    .map((c) => c.text.trim())
    .filter(Boolean);
}

/** One line for the reading-order list: the text, or what a list, table or figure holds. */
export function summary(e: Element): string {
  if (e.type === "Figure") return e.alt?.trim() || "(no alt text)";
  if (e.type === "L") {
    const items = e.items ?? [];
    const first = items[0]?.text.trim();
    return `${items.length} item${items.length === 1 ? "" : "s"}${first ? `: ${first}` : ""}`;
  }
  if (e.type === "Table") {
    const headers = columnHeaders(e);
    const size = `${e.rows ?? "?"}×${e.cols ?? "?"}`;
    return headers.length ? `${size}: ${headers.join(" | ")}` : `${size}, no header cells`;
  }
  return (e.text ?? "").trim();
}

// Several components need the notes; a 700-page book has over 10,000 elements, so compute them
// once per version of the element list (the store replaces the array on every edit).
const notesCache = new WeakMap<Element[], Note[][]>();

/** Review notes for every element, in reading order. */
export function notesFor(elements: Element[]): Note[][] {
  let notes = notesCache.get(elements);
  if (!notes) {
    notes = computeNotes(elements);
    notesCache.set(elements, notes);
  }
  return notes;
}

function computeNotes(elements: Element[]): Note[][] {
  let previousLevel: number | null = null;
  let seenH1 = false;
  return elements.map((e) => {
    const notes: Note[] = (e.review ?? []).map((f) => ({ ...f }));
    const add = (note: Note) => {
      if (!notes.some((n) => n.code === note.code)) notes.push(note);
    };
    if (missingAlt(e)) {
      add({
        code: "figure-no-alt",
        level: "decide",
        message:
          "No alternative text. Describe what the figure shows, or remove it from the structure if it is decoration.",
      });
    }
    if (e.type === "Table" && !(e.cells ?? []).some((c) => c.header)) {
      add({
        code: "table-no-headers",
        level: "decide",
        message: "No header cells. Screen reader users hear the cells without their row or column names.",
      });
    }
    if (e.type === "H") {
      const level = e.level ?? 1;
      if (previousLevel !== null && level - previousLevel > 1) {
        add({
          code: "heading-skip",
          level: "confirm",
          message: `Heading level skips from H${previousLevel} to H${level}. Check the outline.`,
        });
      }
      if (level === 1 && seenH1) {
        add({
          code: "heading-another-h1",
          level: "confirm",
          message: "Another H1. Check whether this is a top-level heading or a section (H2).",
        });
      }
      if (level === 1) seenH1 = true;
      previousLevel = level;
    }
    return notes;
  });
}

/** Headers and footers grouped by their repeated text, in page order. */
export interface FurnitureGroup {
  key: string;
  kind: string;
  text: string;
  pages: number[];
  indexes: number[]; // into reviewed.artifacts, same order as pages
  review: ReviewFlag[];
}

export function furnitureGroups(artifacts: Artifact[]): FurnitureGroup[] {
  const groups = new Map<string, FurnitureGroup>();
  artifacts.forEach((a, i) => {
    const key = a.group ?? `${a.kind}:${a.text.trim()}`;
    const g = groups.get(key);
    if (g) {
      g.pages.push(a.page);
      g.indexes.push(i);
      g.review.push(...(a.review ?? []));
    } else {
      groups.set(key, {
        key,
        kind: a.kind.replace("page_", ""),
        text: a.text.trim(),
        pages: [a.page],
        indexes: [i],
        review: [...(a.review ?? [])],
      });
    }
  });
  return [...groups.values()].sort(
    (x, y) => Number(y.review.length > 0) - Number(x.review.length > 0) || x.pages[0] - y.pages[0],
  );
}

/** "1–4, 7, 9" for a sorted or unsorted list of page numbers. */
export function pageRanges(pages: number[]): string {
  const sorted = [...new Set(pages)].sort((a, b) => a - b);
  const parts: string[] = [];
  for (let i = 0; i < sorted.length; i++) {
    let j = i;
    while (j + 1 < sorted.length && sorted[j + 1] === sorted[j] + 1) j++;
    parts.push(j > i ? `${sorted[i]}–${sorted[j]}` : String(sorted[i]));
    i = j;
  }
  return parts.join(", ");
}

/** What the reviewer still has to decide before export, counted for the export checklist. */
export interface OpenDecisions {
  total: number;
  first: number | null; // first element (reading order) with a decision, to jump to
  lines: string[]; // "2 figures without alt text", in a stable order
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export function openDecisions(elements: Element[], artifacts: Artifact[]): OpenDecisions {
  const notes = notesFor(elements);
  let figures = 0;
  let tables = 0;
  let flagged = 0;
  let first: number | null = null;
  notes.forEach((list, index) => {
    const decide = list.filter((n) => n.level === "decide");
    if (!decide.length) return;
    first ??= index;
    if (decide.some((n) => n.code === "figure-no-alt")) figures++;
    else if (decide.some((n) => n.code === "table-no-headers")) tables++;
    else flagged++;
  });
  const furniture = furnitureGroups(artifacts).filter((g) => g.review.some((f) => f.level === "decide")).length;
  const lines = [
    figures && plural(figures, "figure without alt text", "figures without alt text"),
    tables && plural(tables, "table without header cells", "tables without header cells"),
    flagged && plural(flagged, "element the detector asks you to decide on", "elements the detector asks you to decide on"),
    furniture &&
      plural(furniture, "header or footer that may be real content", "headers or footers that may be real content"),
  ].filter((l): l is string => Boolean(l));
  return { total: figures + tables + flagged + furniture, first, lines };
}
