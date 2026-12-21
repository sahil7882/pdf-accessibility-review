// Alt text for a figure suggested by the AI provider turned on in Settings. The reviewer sees the
// crop the model saw, edits the suggestion and uses it, or discards it. Nothing is stored until
// then, and using it does not mark the figure as checked.

import { Sparkles } from "lucide-react";
import { useState } from "react";
import { api } from "../api";
import { activeProvider, useAi } from "../aiSettings";
import { useReview } from "../store";
import type { AltSuggestion, Element } from "../types";
import { providerPlace } from "./FormulaBulkPanel";

const CONTEXT_EACH = 1000; // characters from each neighbour; the server takes at most 2000

/** The text just before and after the figure in reading order, on its page: usually its caption. */
export function nearbyText(elements: Element[], index: number): string {
  const page = elements[index]?.page;
  return [elements[index - 1], elements[index + 1]]
    .filter((n): n is Element => Boolean(n && n.page === page && n.type !== "Figure" && n.text?.trim()))
    .map((n) => (n.text ?? "").trim().slice(0, CONTEXT_EACH))
    .join("\n");
}

/** What goes into the alt text: the short text, then the longer description if kept. */
export function altFrom(alt: string, details: string, withDetails: boolean): string {
  const short = alt.trim();
  const more = details.trim();
  return withDetails && more ? `${short} ${more}`.trim() : short;
}

export function AltSuggestPanel({ index, docId }: { index: number; docId: string }) {
  const e = useReview((s) => s.reviewed?.elements[index]);
  const elements = useReview((s) => s.reviewed?.elements);
  const setAlt = useReview((s) => s.setAlt);
  const provider = activeProvider(useAi((s) => s.settings));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [suggestion, setSuggestion] = useState<AltSuggestion | null>(null);
  const [alt, setAltDraft] = useState("");
  const [details, setDetails] = useState("");
  const [withDetails, setWithDetails] = useState(true);
  if (!e || !provider || !elements) return null;

  const context = nearbyText(elements, index);
  const ask = async () => {
    setBusy(true);
    setError(null);
    try {
      const s = await api.suggestAltText(docId, e.page, e.bbox, context);
      setSuggestion(s);
      setAltDraft(s.alt);
      setDetails(s.details);
      setWithDetails(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };
  const close = () => setSuggestion(null);
  const sent = context ? "the crop of this figure and the text just before and after it" : "the crop of this figure";

  return (
    <div className="context-box formula-box">
      <p className="context-title">
        <Sparkles size={14} aria-hidden="true" /> Alt text suggestion
      </p>

      {suggestion ? (
        <>
          <div className="formula-compare">
            <figure>
              <img src={suggestion.image} alt="The figure as the model saw it" />
              <figcaption>Sent to {suggestion.model}</figcaption>
            </figure>
          </div>
          {suggestion.decorative ? (
            <p className="note decide small">
              {suggestion.model} thinks this figure is decorative: it conveys nothing. If you agree, remove it from
              the structure below so screen readers skip it. If it does convey something, write the alt text
              yourself.
            </p>
          ) : (
            <>
              <label className="field-label" htmlFor="alt-suggested">
                Suggested alt text
              </label>
              <textarea
                id="alt-suggested"
                rows={3}
                value={alt}
                aria-describedby="alt-suggested-hint"
                onChange={(ev) => setAltDraft(ev.target.value)}
              />
              {suggestion.details && (
                <>
                  <label className="choice small">
                    <input
                      type="checkbox"
                      checked={withDetails}
                      onChange={(ev) => setWithDetails(ev.target.checked)}
                    />
                    <span>
                      Add the longer description after it. A chart's data and trends have nowhere else to go: the
                      page itself is never changed.
                    </span>
                  </label>
                  <label className="field-label" htmlFor="alt-details">
                    Longer description
                  </label>
                  <textarea
                    id="alt-details"
                    rows={5}
                    value={details}
                    disabled={!withDetails}
                    onChange={(ev) => setDetails(ev.target.value)}
                  />
                </>
              )}
              <p className="hint small" id="alt-suggested-hint">
                Check it against the figure: models misread numbers and labels, and can't know why the figure is
                here. Using it doesn't mark the figure as checked.
              </p>
            </>
          )}
          <div className="btn-row">
            {!suggestion.decorative && (
              <button
                type="button"
                className="btn btn-dark btn-sm"
                disabled={!alt.trim()}
                onClick={() => {
                  setAlt(index, altFrom(alt, details, withDetails), suggestion.model);
                  close();
                }}
              >
                {e.alt?.trim() ? "Replace the alt text with this" : "Use this alt text"}
              </button>
            )}
            <button type="button" className="btn btn-light btn-sm" onClick={close}>
              Discard
            </button>
          </div>
        </>
      ) : (
        <>
          <div className="btn-row">
            <button
              type="button"
              className="btn btn-light btn-sm"
              disabled={busy}
              aria-describedby="alt-ai-hint"
              onClick={() => void ask()}
            >
              {busy ? "Describing the figure…" : `Suggest alt text with ${provider.model}`}
            </button>
          </div>
          <p className="hint small" id="alt-ai-hint">
            {provider.leaves_machine
              ? `Sends ${sent}, and nothing else, to ${providerPlace(provider)} (${provider.name}).`
              : `Asks ${provider.model} on this computer about ${sent}; nothing leaves it.`}
          </p>
        </>
      )}

      <p className="visually-hidden" role="status">
        {busy ? "Describing the figure" : suggestion ? "Suggestion ready: check it against the figure" : ""}
      </p>
      {error && (
        <p className="formula-problem" role="alert">
          Could not suggest alt text: {error}
        </p>
      )}
    </div>
  );
}
