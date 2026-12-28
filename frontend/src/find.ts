import { languageName, partLanguages } from "./languages";
import { ROLE_NAME, tagOf, TYPE_NAME } from "./review";
import type { Element, Role } from "./types";

// Finding elements by their text, the way people type it: case, accents, ligatures ("ﬁ") and the
// line breaks of the PDF make no difference, and soft hyphens don't count.
const MARKS = /[\p{M}\u00ad]/gu;

const foldChar = (c: string) => (/\s/.test(c) ? " " : c.normalize("NFKD").replace(MARKS, "").toLowerCase());

export function fold(text: string): string {
  return text.normalize("NFKD").replace(MARKS, "").toLowerCase().replace(/\s+/g, " ");
}

/** Everything in an element a reader could look for: its text, items, cells, alt text and LaTeX. */
export function textOf(e: Element): string {
  if (e.type === "L") return (e.items ?? []).map((it) => it.text).join(" · ");
  if (e.type === "Table") return (e.cells ?? []).map((c) => c.text || c.header_text || "").filter(Boolean).join(" | ");
  return [e.alt, e.text, e.latex].filter(Boolean).join(" · ");
}

// An unedited element keeps its identity, so a long book is folded once, not at every key press.
const folded = new WeakMap<Element, string>();

/** `query` is already folded and trimmed. */
export function matches(e: Element, query: string): boolean {
  let text = folded.get(e);
  if (text === undefined) folded.set(e, (text = fold(textOf(e))));
  return text.includes(query);
}

export interface Snippet {
  before: string;
  match: string;
  after: string;
}

const LEAD = 20; // characters shown before the match

/** The words around the first match, or null when there is none. `query` is folded and trimmed. */
export function snippet(text: string, query: string, length = 110): Snippet | null {
  if (!query) return null;
  // Fold one character at a time, remembering where each folded one came from.
  let plain = "";
  const from: number[] = [];
  let at = 0;
  for (const c of text) {
    for (const f of foldChar(c)) {
      if (f === " " && plain.endsWith(" ")) continue;
      plain += f;
      for (let i = 0; i < f.length; i++) from.push(at);
    }
    at += c.length;
  }
  const hit = plain.indexOf(query);
  if (hit < 0) return null;
  const start = from[hit];
  const last = from[hit + query.length - 1];
  const end = last + String.fromCodePoint(text.codePointAt(last)!).length;
  let lead = Math.max(0, start - LEAD);
  if (lead > 0) {
    const space = text.slice(lead, start).search(/\s/);
    if (space >= 0) lead += space + 1; // start at a whole word
  }
  const stop = Math.max(end, lead + length);
  return {
    before: (lead > 0 ? "…" : "") + text.slice(lead, start),
    match: text.slice(start, end),
    after: text.slice(end, stop) + (stop < text.length ? "…" : ""),
  };
}

export interface Kind {
  /** "H" is every heading; "H2" one level; "lang:fr" what is in French. */
  value: string;
  label: string;
  count: number;
}

export const isKind = (e: Element, kind: string) =>
  !kind || (kind === "H" ? e.type === "H" : kind.startsWith("lang:") ? e.lang === kind.slice(5) : tagOf(e) === kind);

/** The types to filter by: those the document has, headings also by level. */
export function kindsOf(elements: Element[]): Kind[] {
  const counts = new Map<string, number>();
  for (const e of elements) counts.set(tagOf(e), (counts.get(tagOf(e)) ?? 0) + 1);
  const levels = [...counts.keys()].filter((t) => /^H\d$/.test(t)).sort();
  const kinds: Kind[] = levels.map((t) => ({ value: t, label: `Heading ${t.slice(1)}`, count: counts.get(t)! }));
  if (levels.length > 1)
    kinds.unshift({ value: "H", label: "All headings", count: kinds.reduce((n, k) => n + k.count, 0) });
  for (const type of ["P", "L", "Table", "Figure"] as const)
    if (counts.has(type)) kinds.push({ value: type, label: `${TYPE_NAME[type]}s`, count: counts.get(type)! });
  for (const [role, name] of Object.entries(ROLE_NAME) as [Role, string][])
    if (counts.has(role)) kinds.push({ value: role, label: role === "TOC" ? "Tables of contents" : `${name}s`, count: counts.get(role)! });
  for (const lang of partLanguages(elements))
    kinds.push({ value: `lang:${lang}`, label: `In ${languageName(lang)}`, count: elements.filter((e) => e.lang === lang).length });
  return kinds;
}
