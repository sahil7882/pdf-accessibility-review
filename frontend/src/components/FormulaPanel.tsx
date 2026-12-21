// LaTeX for a formula: a model on this computer (or the AI provider turned on in Settings) suggests
// it, the reviewer checks it against the page and accepts, edits or discards it. Nothing is stored until accepted.

import { Sigma } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import { activeProvider, useAi } from "../aiSettings";
import { FORMULA_FLAGS, useReview } from "../store";
import type { Element, FormulaReader, FormulaSuggestion } from "../types";
import { providerPlace } from "./FormulaBulkPanel";

type Katex = typeof import("katex").default;
let katexLoad: Promise<Katex> | null = null;

/** KaTeX is loaded only when a formula is shown, so the rest of the UI stays light. */
function loadKatex(): Promise<Katex> {
  katexLoad ??= Promise.all([import("katex"), import("katex/dist/katex.min.css")]).then(([m]) => m.default);
  return katexLoad;
}

/** Whether the inspector offers formula help for this element. */
export function isFormulaCandidate(e: Element): boolean {
  return Boolean(e.latex) || e.type === "Figure" || Boolean(e.review?.some((f) => FORMULA_FLAGS.has(f.code)));
}

/** Rendered LaTeX. KaTeX writes MathML next to the visual layout, so screen readers here read it too. */
function MathView({ latex, label }: { latex: string; label: string }) {
  const [html, setHtml] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    void loadKatex().then((katex) => {
      if (!live) return;
      try {
        // trust: false (the default) keeps \href, \url and similar commands inert.
        setHtml(katex.renderToString(latex, { displayMode: true, throwOnError: true, output: "htmlAndMathml" }));
        setProblem(null);
      } catch (err) {
        setHtml(null);
        setProblem(err instanceof Error ? err.message.replace(/^KaTeX parse error: /, "") : String(err));
      }
    });
    return () => {
      live = false;
    };
  }, [latex]);
  if (problem) {
    return (
      <p className="formula-problem" data-testid="formula-problem">
        This LaTeX does not render: {problem}
      </p>
    );
  }
  return (
    <div
      className="formula-render"
      role="group"
      aria-label={label}
      // KaTeX output from LaTeX with trust off: markup only, no script or links.
      dangerouslySetInnerHTML={html === null ? undefined : { __html: html }}
    />
  );
}

export function FormulaPanel({ index, docId }: { index: number; docId: string }) {
  const e = useReview((s) => s.reviewed?.elements[index]);
  const setLatex = useReview((s) => s.setLatex);
  const setAlt = useReview((s) => s.setAlt);
  const provider = activeProvider(useAi((s) => s.settings));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [suggestion, setSuggestion] = useState<FormulaSuggestion | null>(null);
  const [draft, setDraft] = useState<string | null>(null);
  if (!e) return null;

  const suggest = async (reader: FormulaReader = "local") => {
    setBusy(true);
    setError(null);
    try {
      const s = await api.suggestFormula(docId, e.page, e.bbox, reader);
      setSuggestion(s);
      setDraft(s.latex);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };
  const close = () => {
    setSuggestion(null);
    setDraft(null);
  };
  const editing = draft !== null;

  return (
    <div className="context-box formula-box">
      <p className="context-title">
        <Sigma size={14} aria-hidden="true" /> Formula
        {e.latex && !editing && <span className="pill pill-ok">LaTeX accepted</span>}
      </p>

      {e.latex && !editing && (
        <>
          <MathView latex={e.latex} label="Accepted formula, rendered" />
          <code className="formula-source">{e.latex}</code>
          <div className="btn-row">
            <button type="button" className="btn btn-light btn-sm" onClick={() => setDraft(e.latex ?? "")}>
              Edit LaTeX
            </button>
            {e.type === "Figure" && (
              <button
                type="button"
                className="btn btn-light btn-sm"
                aria-describedby="formula-alt-hint"
                onClick={() => setAlt(index, e.latex ?? "")}
              >
                Use as alt text
              </button>
            )}
            <button type="button" className="btn btn-light btn-sm" onClick={() => setLatex(index, "")}>
              Remove LaTeX
            </button>
          </div>
          {e.type === "Figure" && (
            <p className="hint small" id="formula-alt-hint">
              Screen readers would read the LaTeX source aloud. A spoken wording (for example "E equals m c
              squared") is often clearer; edit the alt text after copying.
            </p>
          )}
        </>
      )}

      {editing && (
        <>
          <div className="formula-compare">
            {suggestion && (
              <figure>
                <img src={suggestion.image} alt="The formula as printed on the page" />
                <figcaption>On the page</figcaption>
              </figure>
            )}
            <figure>
              {draft.trim() ? <MathView latex={draft} label="Your LaTeX, rendered" /> : <p className="hint small">Empty</p>}
              <figcaption>
                {suggestion ? `Suggested by ${suggestion.model}, rendered` : "Rendered"}
              </figcaption>
            </figure>
          </div>
          <label className="field-label" htmlFor="formula-latex">
            LaTeX
          </label>
          <textarea
            id="formula-latex"
            className="formula-input"
            rows={3}
            spellCheck={false}
            value={draft}
            aria-describedby="formula-check-hint"
            onChange={(ev) => setDraft(ev.target.value)}
          />
          <p className="hint small" id="formula-check-hint">
            Compare symbol by symbol with the page: models misread similar symbols (ψ and μ, α and a).
          </p>
          <div className="btn-row">
            <button
              type="button"
              className="btn btn-dark btn-sm"
              disabled={!draft.trim()}
              onClick={() => {
                setLatex(index, draft);
                close();
              }}
            >
              Accept LaTeX
            </button>
            <button type="button" className="btn btn-light btn-sm" onClick={close}>
              Discard
            </button>
          </div>
        </>
      )}

      {!editing && (
        <>
          <div className="btn-row">
            <button
              type="button"
              className="btn btn-light btn-sm"
              disabled={busy}
              aria-describedby="formula-suggest-hint"
              onClick={() => void suggest()}
            >
              {busy ? "Reading the formula…" : e.latex ? "Suggest again" : "Suggest LaTeX"}
            </button>
            {provider && (
              <button
                type="button"
                className="btn btn-light btn-sm"
                disabled={busy}
                aria-describedby="formula-ai-hint"
                onClick={() => void suggest("ai")}
              >
                Ask {provider.model}
              </button>
            )}
            {!e.latex && (
              <button type="button" className="btn btn-light btn-sm" disabled={busy} onClick={() => setDraft("")}>
                Type LaTeX
              </button>
            )}
          </div>
          <p className={e.latex ? "visually-hidden" : "hint small"} id="formula-suggest-hint">
            Read by a model on this computer; nothing is sent anywhere. The first time, it downloads the model
            (about 1.2 GB), which can take a few minutes. After that a formula takes a few seconds.
          </p>
          {provider && (
            <p className={e.latex ? "visually-hidden" : "hint small"} id="formula-ai-hint">
              {provider.leaves_machine
                ? `Sends the crop of this box, and nothing else, to ${providerPlace(provider)} (${provider.name}).`
                : `Asks ${provider.model} on this computer; nothing leaves it.`}
            </p>
          )}
        </>
      )}

      <p className="visually-hidden" role="status">
        {busy ? "Reading the formula" : suggestion && editing ? "Suggestion ready: compare it with the page" : ""}
      </p>
      {error && (
        <p className="formula-problem" role="alert">
          Could not suggest LaTeX: {error}
        </p>
      )}
      {e.type !== "Figure" && (e.latex || editing) && (
        <p className="hint small">
          LaTeX is kept as a record. For a screen reader to read the formula, make this a Figure and write its alt
          text.
        </p>
      )}
    </div>
  );
}
