import { useMemo } from "react";
import { languageName, PART_LANGS, partLanguages } from "../languages";
import { useReview } from "../store";

/** The value for a language that is not in the list. */
export const OTHER = "other";

/** A choice of language for a part of the document: those already in use first. */
export function LanguageSelect(props: {
  id?: string;
  label?: string;
  value: string;
  /** What the empty value says. */
  empty: string;
  /** Offer the document's own language, as "document". */
  offerDocument?: boolean;
  describedBy?: string;
  onChange: (value: string) => void;
}) {
  const elements = useReview((s) => s.reviewed!.elements);
  const docLang = useReview((s) => s.reviewed!.lang);
  const used = useMemo(() => {
    const langs = partLanguages(elements);
    return langs.includes(props.value) || ["", OTHER, "document"].includes(props.value) ? langs : [props.value, ...langs];
  }, [elements, props.value]);
  const others = PART_LANGS.filter((l) => !used.includes(l) && l !== docLang).sort((a, b) =>
    languageName(a).localeCompare(languageName(b)),
  );
  const option = (l: string) => (
    <option key={l} value={l}>
      {languageName(l)}
    </option>
  );
  return (
    <select
      id={props.id}
      aria-label={props.label}
      aria-describedby={props.describedBy}
      className="input-pill"
      value={props.value}
      onChange={(e) => props.onChange(e.target.value)}
    >
      <option value="">{props.empty}</option>
      {props.offerDocument && <option value="document">The document&rsquo;s ({languageName(docLang)})</option>}
      {used.length > 0 && <optgroup label="In this document">{used.map(option)}</optgroup>}
      <optgroup label={used.length ? "Others" : "Languages"}>{others.map(option)}</optgroup>
      <option value={OTHER}>Another, by its tag…</option>
    </select>
  );
}
