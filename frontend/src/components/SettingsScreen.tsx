import { AlertCircle, AlertTriangle, CheckCircle2, KeyRound, Loader2, PlugZap } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { ApiError, api } from "../api";
import { hostOf, useAi } from "../aiSettings";
import { toast } from "../toasts";
import type { AiModel, AiModels, AiProvider, AiProviderId, AiSettings, ModelPreset } from "../types";
import { TopNav } from "./Shell";

/** The usual addresses of servers people run models with, on this computer. */
const SERVERS = [
  { name: "Ollama", url: "http://localhost:11434/v1" },
  { name: "LM Studio", url: "http://localhost:1234/v1" },
  { name: "llama.cpp", url: "http://localhost:8080/v1" },
  { name: "vLLM", url: "http://localhost:8000/v1" },
] as const;
const MAX_PARALLEL = 16;

function problemText(e: unknown): string {
  return e instanceof ApiError ? e.message : "The server could not be reached.";
}

/** Where the selected provider would send crops, in one sentence for the consent notice. */
function destinationSentence(p: AiProvider): string {
  if (p.id === "openai_compatible") {
    if (!p.base_url) return "Requests go to the endpoint address you enter.";
    return p.leaves_machine
      ? `Page crops and the text near them are sent to ${hostOf(p.base_url)}, another computer.`
      : `Requests go to ${hostOf(p.base_url)} on this computer; nothing leaves it.`;
  }
  return `Page crops (formulas, figures, charts) and the text near them are sent to ${p.destination} for every document. Their terms and data retention apply.`;
}

export function SettingsScreen() {
  const settings = useAi((s) => s.settings);
  const load = useAi((s) => s.load);
  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="screen screen-settings">
      <TopNav view="settings" />
      <main id="main" tabIndex={-1} className="settings page-width">
        <h1 className="display">Settings</h1>
        {settings ? <AiSection settings={settings} /> : <p className="hint">Loading settings…</p>}
      </main>
    </div>
  );
}

function AiSection({ settings }: { settings: AiSettings }) {
  const [chosen, setChosen] = useState<AiProviderId>(settings.provider ?? "anthropic");
  const provider = settings.providers.find((p) => p.id === chosen) ?? settings.providers[0];
  const active = settings.enabled ? settings.providers.find((p) => p.id === settings.provider) : undefined;

  return (
    <section className="card settings-card" aria-labelledby="ai-title">
      <div className="card-head">
        <h2 id="ai-title" className="card-title">
          AI assistance
        </h2>
        <span className={`pill ${active ? (active.leaves_machine ? "pill-warn" : "pill-ok") : "pill-light"}`}>
          {active ? `On · ${active.name}` : "Off"}
        </span>
      </div>
      <div className="card-body settings-body">
        <p className="hint">
          {active
            ? `${active.name} with ${active.model}. ${destinationSentence(active)}`
            : "Off: nothing is sent anywhere. Everything runs on this computer."}{" "}
          What a model returns is always a suggestion for you to check, never applied as checked.
        </p>
        {!settings.keychain.available && (
          <p className="notice" role="note">
            <AlertTriangle size={14} aria-hidden="true" /> This computer has no keychain to keep API keys in. An
            OpenAI-compatible endpoint that takes no key still works.
          </p>
        )}

        <fieldset className="provider-choice">
          <legend className="field-label">Provider</legend>
          {settings.providers.map((p) => (
            <label key={p.id} className="provider-option">
              <input
                type="radio"
                name="ai-provider"
                value={p.id}
                checked={chosen === p.id}
                onChange={() => setChosen(p.id)}
              />
              <span>
                {p.name}
                {p.has_key && <span className="provider-note"> · key stored</span>}
                {settings.enabled && settings.provider === p.id && <span className="provider-note"> · in use</span>}
              </span>
            </label>
          ))}
        </fieldset>

        <ProviderForm key={provider.id} provider={provider} settings={settings} />
      </div>
    </section>
  );
}

function ProviderForm({ provider, settings }: { provider: AiProvider; settings: AiSettings }) {
  const setSettings = useAi((s) => s.set);
  const ids = useId();
  const [baseUrl, setBaseUrl] = useState(provider.base_url);
  const [model, setModel] = useState(provider.model);
  const [parallel, setParallel] = useState(String(provider.parallel));
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [models, setModels] = useState<AiModels | null>(null);
  const inUse = settings.enabled && settings.provider === provider.id;
  const parallelValue = Number(parallel);
  const parallelOk = Number.isInteger(parallelValue) && parallelValue >= 1 && parallelValue <= MAX_PARALLEL;
  const dirty =
    model.trim() !== provider.model ||
    baseUrl.trim().replace(/\/+$/, "") !== provider.base_url ||
    (provider.needs_base_url && parallelOk && parallelValue !== provider.parallel);

  async function run(label: string, action: () => Promise<AiSettings>, done: string) {
    setBusy(label);
    setError(null);
    try {
      setSettings(await action());
      toast(done);
      return true;
    } catch (e) {
      setError(problemText(e));
      return false;
    } finally {
      setBusy(null);
    }
  }

  const saveChoices = () =>
    run(
      "save",
      () =>
        api.changeAiSettings({
          providers: {
            [provider.id]: provider.needs_base_url
              ? { model: model.trim(), base_url: baseUrl.trim(), ...(parallelOk ? { parallel: parallelValue } : {}) }
              : { model: model.trim() },
          },
        }),
      `${provider.name} settings saved.`,
    );

  async function saveKey() {
    if (await run("key", () => api.saveAiKey(provider.id, key), `Key saved in ${settings.keychain.name}.`)) setKey("");
  }

  async function test() {
    if (dirty && !(await saveChoices())) return;
    setBusy("test");
    setError(null);
    setModels(null);
    try {
      setModels(await api.aiModels(provider.id));
    } catch (e) {
      setError(problemText(e));
    } finally {
      setBusy(null);
    }
  }

  async function toggle(on: boolean) {
    if (on && dirty && !(await saveChoices())) return;
    await run(
      "toggle",
      () => api.changeAiSettings(on ? { enabled: true, provider: provider.id } : { enabled: false }),
      on ? `AI is on: ${provider.name}.` : "AI is off.",
    );
  }

  const listed: AiModel[] = models?.ok ? models.models : [];
  const chosenModel = listed.find((m) => m.id === model.trim());

  return (
    <div className="provider-form" aria-busy={busy !== null}>
      <h3 className="card-title">{provider.name}</h3>

      {provider.needs_base_url && (
        <div className="settings-field">
          <label className="field-label" htmlFor={`${ids}-url`}>
            Endpoint address
          </label>
          <input
            id={`${ids}-url`}
            type="url"
            value={baseUrl}
            onChange={(e) => setBaseUrl(e.target.value)}
            placeholder="http://localhost:11434/v1"
            aria-describedby={`${ids}-url-hint`}
            spellCheck={false}
          />
          <div className="btn-row server-picks" role="group" aria-label="Fill in the usual address of a server on this computer">
            {SERVERS.map((s) => (
              <button
                key={s.name}
                type="button"
                className="btn btn-light btn-sm"
                aria-pressed={baseUrl.trim().replace(/\/+$/, "") === s.url}
                onClick={() => setBaseUrl(s.url)}
              >
                {s.name}
              </button>
            ))}
          </div>
          <p id={`${ids}-url-hint`} className="hint">
            Any server with the OpenAI API, usually ending in /v1. The buttons fill in each server&apos;s usual
            address on this computer; use the port your server prints if it differs, or another computer&apos;s address for a GPU
            server.
          </p>
          {provider.unencrypted && (
            <p className="notice" role="note">
              <AlertTriangle size={14} aria-hidden="true" /> This address uses plain http to another computer: the key
              and page crops would cross the network unencrypted.
            </p>
          )}
        </div>
      )}

      <div className="settings-field">
        <span className="field-label" id={`${ids}-key-label`}>
          <KeyRound size={12} aria-hidden="true" /> API key{provider.key_optional ? " (if the endpoint needs one)" : ""}
        </span>
        {provider.has_key ? (
          <div className="settings-row">
            <span className="pill pill-ok">
              <CheckCircle2 size={11} aria-hidden="true" /> Stored in {settings.keychain.name}
            </span>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              disabled={busy !== null}
              onClick={() =>
                run("remove", () => api.removeAiKey(provider.id), `${provider.name} key removed.`)
              }
            >
              Remove key
            </button>
          </div>
        ) : (
          <form
            className="settings-row"
            onSubmit={(e) => {
              e.preventDefault();
              void saveKey();
            }}
          >
            <input
              type="password"
              aria-labelledby={`${ids}-key-label`}
              value={key}
              onChange={(e) => setKey(e.target.value)}
              autoComplete="off"
              spellCheck={false}
              disabled={!settings.keychain.available}
            />
            <button
              type="submit"
              className="btn btn-dark btn-sm"
              disabled={!key.trim() || busy !== null || !settings.keychain.available}
            >
              {busy === "key" && <Loader2 size={12} className="spin" aria-hidden="true" />}
              Save key
            </button>
          </form>
        )}
        <p className="hint">Kept in your operating system&apos;s keychain. It is never shown again or sent to this page.</p>
      </div>

      <div className="settings-field">
        <label className="field-label" htmlFor={`${ids}-model`}>
          Model
        </label>
        <div className="settings-row">
          <input
            id={`${ids}-model`}
            value={model}
            onChange={(e) => setModel(e.target.value)}
            list={listed.length ? `${ids}-models` : undefined}
            placeholder={provider.default_model || "List the models, then pick one"}
            spellCheck={false}
          />
          {listed.length > 0 && (
            <datalist id={`${ids}-models`}>
              {listed.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}
                </option>
              ))}
            </datalist>
          )}
          <button type="button" className="btn btn-ghost btn-sm" disabled={busy !== null} onClick={() => void test()}>
            {busy === "test" ? <Loader2 size={12} className="spin" aria-hidden="true" /> : <PlugZap size={12} aria-hidden="true" />}
            Test connection and list models
          </button>
        </div>
        {chosenModel?.preset && <ModelFacts preset={chosenModel.preset} />}
        {chosenModel?.images === false && (
          <p className="notice" role="note">
            <AlertTriangle size={14} aria-hidden="true" /> {provider.name} says this model does not read images; formulas
            and figures need one that does.
          </p>
        )}
        <div role="status" className="settings-status">
          {models?.ok === true && (
            <p className="hint">
              <CheckCircle2 size={12} aria-hidden="true" /> Connected: {models.models.length} model
              {models.models.length === 1 ? "" : "s"} available. Type or pick one above.
            </p>
          )}
          {models?.ok === false && (
            <p className="alert alert-error">
              <AlertCircle size={14} aria-hidden="true" /> {models.message}
            </p>
          )}
        </div>
        {provider.needs_base_url && (
          <div className="settings-field">
            <label className="field-label" htmlFor={`${ids}-parallel`}>
              Requests at a time
            </label>
            <input
              id={`${ids}-parallel`}
              className="input-narrow"
              type="number"
              inputMode="numeric"
              min={1}
              max={MAX_PARALLEL}
              step={1}
              value={parallel}
              aria-invalid={!parallelOk}
              aria-describedby={`${ids}-parallel-hint`}
              onChange={(e) => setParallel(e.target.value)}
            />
            <p id={`${ids}-parallel-hint`} className="hint">
              How many images a formula pass sends at once. 1 for a model on a laptop or Mac: more only makes each
              answer slower. 2 to 4 for a graphics card whose server runs that many at once (Ollama&apos;s
              OLLAMA_NUM_PARALLEL, llama.cpp&apos;s --parallel); up to {MAX_PARALLEL} for vLLM.
            </p>
            {!parallelOk && <p className="note decide small">A whole number from 1 to {MAX_PARALLEL}.</p>}
          </div>
        )}
        {dirty && (
          <button type="button" className="btn btn-dark btn-sm" disabled={busy !== null} onClick={() => void saveChoices()}>
            Save {provider.needs_base_url ? "endpoint settings" : "model"}
          </button>
        )}
      </div>

      <div className="settings-field consent">
        <label className="consent-toggle">
          <input
            type="checkbox"
            checked={inUse}
            disabled={busy !== null}
            onChange={(e) => void toggle(e.target.checked)}
            aria-describedby={`${ids}-consent`}
          />
          <span>Use {provider.name} for AI suggestions</span>
        </label>
        <p id={`${ids}-consent`} className={provider.leaves_machine ? "notice" : "hint"}>
          {destinationSentence(provider)}
          {settings.enabled && settings.provider !== provider.id && settings.provider
            ? ` Turning this on replaces ${settings.providers.find((p) => p.id === settings.provider)?.name}.`
            : ""}
        </p>
      </div>

      {error && (
        <p className="alert alert-error" role="alert">
          <AlertCircle size={14} aria-hidden="true" /> {error}
        </p>
      )}
    </div>
  );
}

/** The licence of an open model's weights, and what it can't do, from the tool's presets. */
function ModelFacts({ preset }: { preset: ModelPreset }) {
  return (
    <div className="stack-xs">
      <p className="hint">
        {preset.family}: weights under {preset.licence}.
      </p>
      {preset.warning && (
        <p className="notice" role="note">
          <AlertTriangle size={14} aria-hidden="true" /> Licence: {preset.warning}
        </p>
      )}
      {!preset.figures && (
        <p className="notice" role="note">
          <AlertTriangle size={14} aria-hidden="true" /> {preset.family} reads formulas and text only: it can&apos;t
          suggest alt text for figures.
        </p>
      )}
    </div>
  );
}
