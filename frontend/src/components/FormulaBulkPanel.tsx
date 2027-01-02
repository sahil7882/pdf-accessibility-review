import { Loader2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, api } from "../api";
import { activeProvider, hostOf, useAi } from "../aiSettings";
import { boxKey, MODEL_READ, pagesText, readableFormulas, unreadableFormulas } from "../review";
import { useReview } from "../store";
import type { AiProvider, FormulaPass, FormulaRead, FormulaReader, FormulasChoice } from "../types";
import { CollapsibleCard } from "./CollapsibleCard";

const SECONDS_EACH = 4; // TexTeller on a laptop CPU, until a pass has measured this computer
const SECONDS_EACH_AI = 0.5; // a few seconds a request, 4 in flight; replaced by the pass's own measure
const POLL_MS = 1500;

/** How long `n` formulas take, in words: "about 3 min", "about 4 h". */
function duration(seconds: number): string {
  if (seconds < 90) return `about ${Math.max(1, Math.round(seconds))} s`;
  if (seconds < 90 * 60) return `about ${Math.round(seconds / 60)} min`;
  return `about ${(seconds / 3600).toFixed(seconds < 10 * 3600 ? 1 : 0)} h`;
}

/** Where an AI provider's requests go, for the sentences that ask for or describe a pass. */
export function providerPlace(p: AiProvider): string {
  return p.id === "openai_compatible" ? hostOf(p.base_url) : p.destination;
}

/** For documents with formulas whose characters don't read as text: decide for all of them at
 * once. One by one (the inspector's Formula panel), read all with a model (the one on this
 * computer, or the AI provider turned on in Settings; applied as not checked, and reported so), or
 * leave them out as decoration. */
export function FormulaBulkPanel({ docId }: { docId: string }) {
  const elements = useReview((s) => s.reviewed?.elements);
  const choice = useReview((s) => s.reviewed?.formulas_choice ?? null);
  const leftOut = useReview((s) => s.reviewed?.formulas_left_out ?? 0);
  const setChoice = useReview((s) => s.setFormulasChoice);
  const leaveOut = useReview((s) => s.leaveOutFormulas);
  const apply = useReview((s) => s.applyFormulaReads);
  const open = useMemo(() => unreadableFormulas(elements ?? []), [elements]);
  const readable = useMemo(() => readableFormulas(elements ?? []), [elements]);
  const [withReadable, setWithReadable] = useState(false);
  // What a pass reads: the unreadable formulas, and the readable ones too if the reviewer asks.
  const toRead = useMemo(
    () => (withReadable ? [...open, ...readable].sort((a, b) => a - b) : open),
    [open, readable, withReadable],
  );
  const modelRead = useMemo(
    () => (elements ?? []).filter((e) => e.review?.some((f) => f.code === MODEL_READ) && !e.confirmed).length,
    [elements],
  );
  const pages = useMemo(() => [...new Set(open.map((i) => elements![i].page))], [open, elements]);

  const provider = activeProvider(useAi((s) => s.settings));
  const [reader, setReader] = useState<FormulaReader>(provider ? "ai" : "local");
  const useAiReader = reader === "ai" && provider !== null;
  const { pass, results, start, stop, error } = useFormulaPass(docId);
  const [applied, setApplied] = useState<string | null>(null);
  // Results that still have an unreadable formula to go to.
  const pending = useMemo(() => {
    const keys = new Set([...open, ...readable].map((i) => boxKey(elements![i].page, elements![i].bbox)));
    return results.filter((r) => r.latex && keys.has(boxKey(r.page, r.bbox)));
  }, [results, open, readable, elements]);
  const applyResults = useCallback(() => {
    const n = apply(pending, pass?.model ?? "the model");
    setApplied(n ? `${n} formula${n === 1 ? "" : "s"} updated. Undo takes them back.` : null);
  }, [apply, pending, pass?.model]);
  // A pass the reviewer started finishes on its own: apply it then, as one undoable step.
  const started = useRef(false);
  useEffect(() => {
    if (started.current && pass && pass.state === "done" && pending.length) {
      started.current = false;
      applyResults();
    }
  }, [pass, pending.length, applyResults]);

  if (!elements || (!open.length && !readable.length && !choice && !pass && !leftOut)) return null;

  const running = pass?.state === "running";
  const perFormula = pass?.seconds_per_formula ?? (useAiReader ? SECONDS_EACH_AI : SECONDS_EACH);
  const choose = async (next: FormulasChoice) => {
    setApplied(null);
    if (next === "leave_out") return leaveOut();
    setChoice(next);
    if (next === "model" && toRead.length && !running) {
      started.current = true;
      await start(
        toRead.map((i) => ({ page: elements[i].page, bbox: elements[i].bbox })),
        useAiReader ? "ai" : "local",
      );
    }
  };

  const options: { value: FormulasChoice; label: string; detail: string }[] = [
    {
      value: "manual",
      label: "One by one",
      detail:
        "Select each formula: change its tag to Formula, ask the model for LaTeX, compare it with the page and write the alt text.",
    },
    {
      value: "model",
      label: "Read them all with the model",
      detail: `${
        useAiReader
          ? `${provider.model} reads every one: the crop of each formula, and nothing else, is sent to ${providerPlace(provider)}${provider.leaves_machine ? ", which bills your key" : ""} (${duration(toRead.length * perFormula)} for ${toRead.length}).`
          : `The formula model reads every one on this computer (${duration(toRead.length * perFormula)} for ${toRead.length}).`
      } Each becomes a figure with the LaTeX as alt text, marked as not checked; the export reports how many nobody checked.`,
    },
    {
      value: "leave_out",
      label: "Leave them out",
      detail: "Mark them as decoration: screen readers skip them. The export reports how many were left out.",
    },
  ];

  return (
    <CollapsibleCard
      id="formulas"
      title={
        <>
          Unreadable formulas{" "}
          {open.length > 0 && (
            <span className="count-pill">
              {open.length}
              <span className="visually-hidden"> open</span>
            </span>
          )}
        </>
      }
    >
      <p className="small">
        {open.length
          ? `${open.length} formula${open.length === 1 ? "" : "s"} (${pagesText(pages)}) ${open.length === 1 ? "has" : "have"} characters that don't read as text: a screen reader would read out nonsense.`
          : "No unreadable formulas are left to decide on."}
        {leftOut > 0 && ` ${leftOut} left out as decoration.`}
        {modelRead > 0 && ` ${modelRead} read by the model and not checked yet.`}
      </p>
      {readable.length > 0 && (
        <label className="choice small">
          <input
            type="checkbox"
            checked={withReadable}
            disabled={running}
            onChange={(ev) => setWithReadable(ev.target.checked)}
          />
          <span>
            Also read the {readable.length} formula{readable.length === 1 ? "" : "s"} whose characters do read as
            text: they become figures with LaTeX alt text too. Display math often reads better that way than
            character by character.
          </span>
        </label>
      )}
      {provider && (
        <fieldset className="choice-group reader-choice" disabled={running}>
          <legend className="small strong">Which model reads them?</legend>
          <label className="choice">
            <input type="radio" name="formulas-reader" checked={!useAiReader} onChange={() => setReader("local")} />
            <span>The formula model on this computer</span>
          </label>
          <label className="choice">
            <input type="radio" name="formulas-reader" checked={useAiReader} onChange={() => setReader("ai")} />
            <span>
              {provider.model} ({provider.name}){provider.leaves_machine ? `: crops go to ${providerPlace(provider)}` : ""}
            </span>
          </label>
        </fieldset>
      )}
      <fieldset className="choice-group" disabled={running}>
        <legend className="small strong">How do you want to handle them?</legend>
        {options.map((o) => (
          <label key={o.value} className="choice">
            <input
              type="radio"
              name="formulas-choice"
              value={o.value}
              checked={choice === o.value}
              onChange={() => void choose(o.value)}
              disabled={o.value === "leave_out" ? !open.length : o.value === "model" ? !toRead.length : false}
              aria-describedby={`formulas-choice-${o.value}`}
            />
            <span>
              <span className="strong">{o.label}</span>
              <span id={`formulas-choice-${o.value}`} className="small muted choice-detail">
                {o.detail}
              </span>
            </span>
          </label>
        ))}
      </fieldset>

      {choice === "model" && !running && toRead.length > 0 && (
        <button
          type="button"
          className="btn btn-dark btn-sm"
          onClick={() => {
            started.current = true;
            void start(
              toRead.map((i) => ({ page: elements[i].page, bbox: elements[i].bbox })),
              useAiReader ? "ai" : "local",
            );
          }}
        >
          Read {toRead.length === 1 ? "it" : `these ${toRead.length}`} with the model
        </button>
      )}
      {pass && <PassProgress pass={pass} pending={pending.length} onStop={stop} onUse={applyResults} />}
      <p role="status" className="small">
        {applied}
      </p>
      {error && (
        <p className="alert alert-error" role="alert">
          {error}
        </p>
      )}
    </CollapsibleCard>
  );
}

function PassProgress(props: { pass: FormulaPass; pending: number; onStop: () => void; onUse: () => void }) {
  const { pass, pending, onStop, onUse } = props;
  const running = pass.state === "running";
  const left = pass.seconds_per_formula ? (pass.total - pass.done) * pass.seconds_per_formula : null;
  const state = {
    running: "Reading",
    done: "Read",
    cancelled: "Stopped after",
    stopped: "The server stopped after",
    failed: "Failed after",
  }[pass.state];
  return (
    <div className="result-box neutral">
      <p className="mono-small strong">
        {running && <Loader2 className="spin" aria-hidden="true" />} {state} {pass.done} of {pass.total}
        {pass.failed > 0 && ` (${pass.failed} could not be read)`}
        {running && left !== null && ` · ${duration(left)} left`}
      </p>
      <progress className="pass-progress" max={pass.total} value={pass.done} aria-label="Formulas read" />
      {pass.error && <p className="small">The model could not run: {pass.error}</p>}
      <div className="button-row">
        {running && (
          <button type="button" className="btn btn-light btn-sm" onClick={onStop}>
            Stop
          </button>
        )}
        {pending > 0 && (
          <button type="button" className="btn btn-dark btn-sm" onClick={onUse}>
            {running ? `Use the ${pending} read so far` : `Use the ${pending} result${pending === 1 ? "" : "s"}`}
          </button>
        )}
      </div>
      {running && <p className="small muted">You can keep reviewing; the formulas are read in the background.</p>}
    </div>
  );
}

/** The document's formula pass: its progress, every result so far, and start/stop. */
/** The results so far with those of an answer, which start at `since`; null for an answer that doesn't
 * follow on from them, because another one came first. */
export function addReads(held: FormulaRead[], answer: Pick<FormulaPass, "since" | "results">): FormulaRead[] | null {
  if (answer.since === 0) return answer.results;
  return answer.since === held.length ? [...held, ...answer.results] : null;
}

function useFormulaPass(docId: string) {
  const [pass, setPass] = useState<FormulaPass | null>(null);
  const [results, setResults] = useState<FormulaRead[]>([]);
  const [error, setError] = useState<string | null>(null);
  const held = useRef<FormulaRead[]>([]);

  const take = useCallback((p: FormulaPass) => {
    const all = addReads(held.current, p);
    // Not its state either: "done" would end the asking, and the results it came with are missing.
    if (!all) return;
    held.current = all;
    setResults(all);
    setPass(p);
  }, []);

  // An earlier pass (still running, or finished while the reviewer was away).
  useEffect(() => {
    let live = true;
    held.current = [];
    setPass(null);
    setResults([]);
    api.formulaPass(docId).then(
      (p) => live && take(p),
      () => undefined, // 404: none yet
    );
    return () => {
      live = false;
    };
  }, [docId, take]);

  const running = pass?.state === "running";
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => {
      api.formulaPass(docId, held.current.length).then(take, () => undefined);
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [docId, running, take]);

  const start = useCallback(
    async (boxes: { page: number; bbox: FormulaRead["bbox"] }[], reader: FormulaReader) => {
      setError(null);
      try {
        held.current = [];
        setResults([]);
        take(await api.readFormulas(docId, boxes, reader));
      } catch (e) {
        setError(`Could not start reading the formulas: ${e instanceof ApiError ? e.message : String(e)}`);
      }
    },
    [docId, take],
  );
  const stop = useCallback(() => {
    api.stopFormulaPass(docId).then(take, () => undefined);
  }, [docId, take]);
  return { pass, results, start, stop, error };
}
