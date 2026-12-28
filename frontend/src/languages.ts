// Languages of the document and of the parts that are in another one.

import type { Element, Reviewed } from "./types";

/** Offered for the document (with a region) and for a part of it. */
export const DOCUMENT_LANGS = ["en", "en-US", "en-GB", "fr-FR", "de-DE", "es-ES", "it-IT", "nl-NL", "pt-BR"];
export const PART_LANGS = [
  "ar", "ca", "zh", "cs", "da", "nl", "en", "fi", "fr", "de", "el", "he", "hi", "hu", "it", "ja", "ko", "la", "nb",
  "pl", "pt", "ro", "ru", "es", "sv", "tr", "uk", "vi",
];

/** The shape the server accepts: language, then script, region or variant. */
const TAG = /^[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*$/;
export const validLang = (tag: string) => TAG.test(tag);

const names = new Intl.DisplayNames(["en"], { type: "language", languageDisplay: "standard", fallback: "code" });

/** "French", "German (Austria)"; the tag itself when it names no known language. */
export function languageName(tag: string): string {
  try {
    return names.of(tag) ?? tag;
  } catch {
    return tag;
  }
}

/** The same tag, or the same language where one of the two names no region: needs no mark.
 * (The export has the same rule: `same_language`.) */
export function sameLanguage(a: string, b: string): boolean {
  const primary = (tag: string) => tag.split("-")[0].toLowerCase().replace(/^no$/, "nb");
  return a.toLowerCase() === b.toLowerCase() || (primary(a) === primary(b) && !(a.includes("-") && b.includes("-")));
}

/** The flags that a choice of language answers. */
export const LANG_FLAGS = new Set(["lang-guessed", "lang-differs"]);

/** Nobody has confirmed the document's language: it is a default, or was read from the text. */
export const langUnchecked = (r: Reviewed | null) => r?.lang_from === "default" || r?.lang_from === "text";

/** The languages of parts of the document, most used first. */
export function partLanguages(elements: Element[]): string[] {
  const counts = new Map<string, number>();
  for (const e of elements) if (e.lang) counts.set(e.lang, (counts.get(e.lang) ?? 0) + 1);
  return [...counts.keys()].sort((a, b) => counts.get(b)! - counts.get(a)! || a.localeCompare(b));
}
