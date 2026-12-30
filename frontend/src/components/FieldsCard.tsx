import { AlertTriangle, ArrowRight, Check } from "lucide-react";
import { useEffect, useState } from "react";
import { fieldKey, KIND_NAME, unchecked, unnamed, type FieldView } from "../forms";
import { summary } from "../review";
import { describe, useReview } from "../store";
import type { FormField } from "../types";
import { CollapsibleCard } from "./CollapsibleCard";
import { Pager, pageSlice } from "./Pager";

const PAGE_SIZE = 6;
const MAX_NAME = 500;

const FROM: Record<FormField["name_from"], string> = {
  pdf: "The form's own name.",
  spoken: "From the form's text for screen readers.",
  caption: "From the caption on the button.",
  page: "From the words next to it.",
  "": "",
};
/** Always a line, so that the rows below don't move when a name is accepted. */
const said = (from: FormField["name_from"], checked: boolean) => (checked && from !== "pdf" ? "Checked by you." : FROM[from]);

/** A name to change, or to accept as it is. */
function NameInput(props: {
  id: string;
  label: string;
  value: string;
  checked: boolean;
  describedBy: string;
  onSet: (text: string | null) => void;
}) {
  const [draft, setDraft] = useState(props.value);
  useEffect(() => setDraft(props.value), [props.value]);
  return (
    <>
      <input
        id={props.id}
        type="text"
        maxLength={MAX_NAME}
        value={draft}
        aria-label={props.label}
        aria-describedby={props.describedBy}
        onChange={(ev) => setDraft(ev.target.value)}
        onBlur={() => {
          const text = draft.trim().replace(/\s+/g, " ");
          setDraft(text || props.value);
          if (text !== props.value) props.onSet(text || null);
        }}
      />
      {props.value && !props.checked && (
        <button
          type="button"
          className="icon-button tiny"
          aria-label={`${props.label}: right as it is`}
          title="Right as it is"
          onClick={() => {
            props.onSet(props.value);
            document.getElementById(props.id)?.focus(); // this button goes away
          }}
        >
          <Check aria-hidden="true" />
        </button>
      )}
    </>
  );
}

function FieldRow({ view, onShow }: { view: FieldView; onShow: () => void }) {
  const setField = useReview((s) => s.setField);
  const placeField = useReview((s) => s.placeField);
  const elements = useReview((s) => s.reviewed!.elements);
  const keep = useReview((s) => s.reviewed!.tags_choice === "keep");
  const { field, name, checked, question } = view;
  const kind = KIND_NAME[field.kind];
  const id = `field-${field.page}-${field.index}`;
  const place = view.places[0];
  const where = `${kind.toLowerCase()} on page ${field.page}${name ? `: ${name}` : ""}`;
  return (
    <li className="link-row">
      {question && (
        <div className="field-question">
          <span className="small strong">Question these buttons answer</span>
          <div className="link-field">
            <NameInput
              id={`${id}-question`}
              label={`Question for the buttons on page ${field.page}`}
              value={question.text}
              checked={question.checked}
              describedBy={`${id}-question-more`}
              onSet={(text) => setField(field, { question: text })}
            />
          </div>
          <p id={`${id}-question-more`} className={`small${question.text ? "" : " link-why"}`}>
            {question.text ? (
              said(field.group!.question_from as FormField["name_from"], question.checked)
            ) : (
              <>
                <AlertTriangle aria-hidden="true" /> <span>No question: only the answers are read.</span>
              </>
            )}
          </p>
        </div>
      )}
      <div className="link-field">
        <NameInput
          id={id}
          label={`Name of the ${where}`}
          value={name}
          checked={checked}
          describedBy={`${id}-more`}
          onSet={(text) => setField(field, { name: text })}
        />
        <button type="button" className="icon-button tiny" aria-label={`Show the ${where}`} onClick={onShow}>
          <ArrowRight aria-hidden="true" />
        </button>
      </div>
      <div id={`${id}-more`}>
        <p className="mono-small link-target">
          p{field.page} · {kind}
          {field.required ? " · required" : ""}
          {field.read_only ? " · read only" : ""}
        </p>
        {!name ? (
          <p className="small link-why">
            <AlertTriangle aria-hidden="true" /> <span>No name: a screen reader can&rsquo;t say what to fill in.</span>
          </p>
        ) : (
          <p className="small">{said(field.name_from, checked)}</p>
        )}
        {name && field.flag === "same-name" && name === field.name && (
          <p className="small link-why">
            <AlertTriangle aria-hidden="true" /> <span>Another field has the same name. Say what sets this one apart.</span>
          </p>
        )}
      </div>
      {!keep && (
        <label className="field-place small">
          <span>Read with</span>
          <select
            aria-label={`Read the ${where} with`}
            value={place.chosen && place.element !== null ? String(place.element) : ""}
            onChange={(ev) => placeField(place, ev.target.value === "" ? null : Number(ev.target.value), name || kind)}
          >
            <option value="">
              {place.chosen || place.element === null
                ? "Where it stands on the page"
                : `${describe(elements[place.element], place.element)} ${summary(elements[place.element]).slice(0, 40)}`}
            </option>
            {elements.map((e, i) =>
              e.page === place.page && (place.chosen || i !== place.element) ? (
                <option key={i} value={i}>
                  {describe(e, i)} {summary(e).slice(0, 40)}
                </option>
              ) : null,
            )}
          </select>
        </label>
      )}
    </li>
  );
}

/** The fields of a fillable form: what a screen reader calls each one, and where it is read. */
export function FieldsCard({ views, xfa, onShow }: { views: FieldView[]; xfa: string | null; onShow: (view: FieldView) => void }) {
  const acceptFields = useReview((s) => s.acceptFields);
  const [all, setAll] = useState(false);
  const [page, setPage] = useState(0);
  if (!views.length) return null;

  const needsLook = (v: FieldView) =>
    v.field.name_from !== "pdf" ||
    v.field.flag !== null ||
    Boolean(v.question && v.field.group?.question_from !== "pdf");
  // A field named just now stays in the list, so the keyboard is not left on a row that is gone.
  const flagged = views.filter(needsLook);
  const shown = all || !flagged.length ? views : flagged;
  const { start, end } = pageSlice(shown.length, PAGE_SIZE, page);
  const rows = shown.slice(start, end);
  const suggested = unchecked(rows);
  const missing = unnamed(views);
  const open = unchecked(views);
  const show = (value: boolean) => {
    setAll(value);
    setPage(0);
  };
  return (
    <CollapsibleCard
      id="fields"
      title={
        <>
          Form fields <span className="count-pill">{views.length}</span>
        </>
      }
    >
      <p className="hint small">
        What a screen reader calls each field. Suggested names have a check mark: press it when the name is
        right, or type a better one. What the form holds and submits stays the same.
      </p>
      <p className="small" role="status">
        {missing || open
          ? [missing && `${missing} without a name or question`, open && `${open} to check`].filter(Boolean).join(", ")
          : "Nothing left to check"}
      </p>
      {xfa === "partial" && (
        <p className="notice small">
          This form has a second copy (XFA) with fields the normal form lacks, so export keeps it. Viewers that use that
          copy ignore these names.
        </p>
      )}
      {flagged.length > 0 && flagged.length < views.length && (
        <div className="filter-pills" role="group" aria-label="Show form fields">
          <button type="button" className="pill-button" aria-pressed={!all} onClick={() => show(false)}>
            To check <span className="count">{flagged.length}</span>
          </button>
          <button type="button" className="pill-button" aria-pressed={all} onClick={() => show(true)}>
            All <span className="count">{views.length}</span>
          </button>
        </div>
      )}
      <ul className="link-list" aria-label="Form fields">
        {rows.map((v) => (
          <FieldRow key={fieldKey(v.field)} view={v} onShow={() => onShow(v)} />
        ))}
      </ul>
      {suggested > 1 && (
        <button type="button" className="btn btn-light btn-sm" onClick={() => acceptFields(rows)}>
          <Check aria-hidden="true" /> The {suggested} suggestions shown here are right
        </button>
      )}
      <Pager label="Form field pages" total={shown.length} size={PAGE_SIZE} index={page} onChange={setPage} compact />
    </CollapsibleCard>
  );
}
