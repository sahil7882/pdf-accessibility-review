import { ArrowDown, ArrowUp, Check, Trash2, X } from "lucide-react";
import { useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { boxText } from "../pageText";
import { validLang } from "../languages";
import { BOXED, useReview } from "../store";
import type { BoxTag } from "../types";
import { LanguageSelect, OTHER } from "./LanguageSelect";
import { toast } from "../toasts";

const TYPES = ["H1", "H2", "H3", "H4", "H5", "H6", "P", "Caption", "Note", "BlockQuote", "Code", "Formula", "Figure"] as const;
const NAMES: Record<string, string> = {
  P: "P, paragraph", Caption: "Caption", Note: "Note, footnote or endnote", BlockQuote: "BlockQuote, quotation",
  Code: "Code, program code", Formula: "Formula, described by alt text", Figure: "Figure",
};

const MOVE_HINT = "Moves them together, in the order they have now. The first one gets this number.";

/** What can be done with all the picked elements at once. Each action is one step to undo. */
export function BulkBar({ shown, pdf, onDone }: { shown: number[]; pdf?: PDFDocumentProxy; onDone: () => void }) {
  const elements = useReview((s) => s.reviewed!.elements);
  const picked = useReview((s) => s.picked);
  const setPicked = useReview((s) => s.setPicked);
  const { setLanguage, retagMany, moveMany, removeMany, setChecked } = useReview.getState();
  const [type, setType] = useState("");
  const [lang, setLang] = useState("");
  const [tag, setTag] = useState("");
  const [busy, setBusy] = useState(false);
  const [place, setPlace] = useState("");

  const all = [...picked].sort((a, b) => a - b);
  const none = all.length === 0;
  const onShow = new Set(shown);
  const hidden = all.filter((i) => !onShow.has(i)).length;
  const allPicked = shown.length > 0 && all.length - hidden === shown.length;
  const checked = !none && all.every((i) => elements[i].confirmed);
  const say = (done: string | null) => done && toast(`${done}. Undo takes it back.`);
  // The button just used is disabled when nothing is left to work on.
  const refocus = () => {
    if (!useReview.getState().picked.size) document.getElementById("pick-all")?.focus();
  };

  async function retag() {
    const to = type.startsWith("H") ? "H" : (type as BoxTag);
    const before = useReview.getState().reviewed;
    const texts = new Map<number, string>();
    if (to !== "Figure" && to !== "Formula" && pdf) {
      setBusy(true);
      try {
        // A figure turned into text takes the text its box covers on the page.
        for (const i of all)
          if (elements[i].type === "Figure") texts.set(i, await boxText(pdf, elements[i].page, elements[i].bbox));
      } catch {
        return void toast("Not changed: the text of a figure could not be read.", "error");
      } finally {
        setBusy(false);
      }
      if (useReview.getState().reviewed !== before)
        return void toast("Not changed: the review was edited in the meantime. Try again.", "error");
    }
    const left = all.filter((i) => !BOXED.has(elements[i].type)).length;
    const done = retagMany(all, to, to === "H" ? Number(type[1]) : undefined, texts);
    const kept = left ? ` ${left} list${left === 1 ? " or table" : "s or tables"} left as ${left === 1 ? "it is" : "they are"}.` : "";
    if (done) toast(`${done}.${kept} Undo takes it back.`);
    else toast(`Nothing to change.${kept}`, "info");
  }

  const max = elements.length - all.length + 1;
  const first = all[0] ?? 0;
  const last = all[all.length - 1] ?? 0;
  const at = /^\d+$/.test(place.trim()) ? Math.min(Math.max(1, Number(place)), max) : null;

  return (
    <div className="bulk-bar" role="group" aria-label="Selected elements">
      <div className="bulk-row">
        <span role="status" className="bulk-count">
          <strong>{all.length}</strong> selected{hidden > 0 && `, ${hidden} not in this list`}
        </span>
        <button
          id="pick-all"
          type="button"
          className="link-button"
          onClick={() => setPicked(allPicked ? [] : [...new Set([...all, ...shown])])}
        >
          {allPicked ? "Select none" : `Select all ${shown.length}`}
        </button>
        {!none && !allPicked && (
          <button
            type="button"
            className="link-button"
            onClick={() => {
              setPicked([]);
              refocus();
            }}
          >
            Clear
          </button>
        )}
        <button type="button" className="icon-button tiny bulk-close" aria-label="Stop selecting" onClick={onDone}>
          <X aria-hidden="true" />
        </button>
      </div>
      <form
        className="bulk-row"
        onSubmit={(e) => {
          e.preventDefault();
          void retag();
        }}
      >
        <select aria-label="New type" className="input-pill" value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">Type…</option>
          {TYPES.map((t) => (
            <option key={t} value={t}>
              {NAMES[t] ?? `${t}, heading level ${t[1]}`}
            </option>
          ))}
        </select>
        <button type="submit" className="btn btn-light btn-sm" disabled={none || !type || busy}>
          Change type
        </button>
      </form>
      <form
        className="bulk-row"
        onSubmit={(e) => {
          e.preventDefault();
          const done = setLanguage(all, lang === "document" ? null : lang === OTHER ? tag.trim() : lang);
          if (done) say(done);
          else toast("Nothing to change.", "info");
        }}
      >
        <LanguageSelect label="New language" value={lang} empty="Language…" offerDocument onChange={setLang} />
        {lang === OTHER && (
          <input
            aria-label="Language tag, such as cy or fr-CA"
            className="input-pill lang-tag"
            placeholder="fr-CA"
            autoComplete="off"
            spellCheck={false}
            value={tag}
            onChange={(e) => setTag(e.target.value)}
          />
        )}
        <button
          type="submit"
          className="btn btn-light btn-sm"
          disabled={none || !lang || (lang === OTHER && !validLang(tag.trim()))}
        >
          Set language
        </button>
      </form>
      <form
        className="bulk-row"
        onSubmit={(e) => {
          e.preventDefault();
          if (at !== null) say(moveMany(all, at - 1));
        }}
      >
        <button
          type="button"
          className="icon-button"
          aria-label="Move the selected elements up"
          disabled={none || first === 0}
          onClick={() => say(moveMany(all, first - 1))}
        >
          <ArrowUp aria-hidden="true" />
        </button>
        <button
          type="button"
          className="icon-button"
          aria-label="Move the selected elements down"
          disabled={none || last === elements.length - 1}
          onClick={() => say(moveMany(all, last - all.length + 2))}
        >
          <ArrowDown aria-hidden="true" />
        </button>
        <label htmlFor="bulk-place" className="mono-small">
          to #
        </label>
        <input
          id="bulk-place"
          className="input-pill"
          inputMode="numeric"
          autoComplete="off"
          aria-describedby="bulk-move-hint"
          title={MOVE_HINT}
          value={place}
          onChange={(e) => setPlace(e.target.value)}
        />
        <button type="submit" className="btn btn-light btn-sm" disabled={none || at === null}>
          Move
        </button>
        <span id="bulk-move-hint" className="visually-hidden">
          {MOVE_HINT}
        </span>
      </form>
      <div className="bulk-row">
        <button
          type="button"
          className="btn btn-light btn-sm"
          disabled={none}
          onClick={() => {
            setChecked(all, !checked);
            toast(`${all.length} element${all.length === 1 ? "" : "s"} marked as ${checked ? "not checked" : "checked"}.`);
          }}
        >
          <Check aria-hidden="true" /> {checked ? "Mark as not checked" : "Mark as checked"}
        </button>
        <button
          type="button"
          className="btn btn-outline-danger btn-sm"
          aria-label="Remove the selected elements from the structure"
          title="Screen readers will skip their content"
          disabled={none}
          onClick={() => {
            say(removeMany(all));
            refocus();
          }}
        >
          <Trash2 aria-hidden="true" /> Remove
        </button>
      </div>
    </div>
  );
}
