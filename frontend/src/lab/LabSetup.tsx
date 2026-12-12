// First step of the Test lab: choose which AIs answer. Pick 1 for a normal test, or up to 4 to see
// their replies side by side, each in its own column, for the same customer messages.
import { useState } from "react";
import { put } from "../api";
import { choiceKey, LlmSettings, ModelChoice, modelOptions, OrModel } from "./llm";
import OrSearch, { OrTags } from "./OrSearch";

export const MAX_LANES = 4;

export default function LabSetup({ settings, initial, onStart, onCancel }: {
  settings: LlmSettings; initial: ModelChoice[]; onStart: (picks: ModelChoice[], s: LlmSettings) => void; onCancel?: () => void;
}) {
  const [picks, setPicks] = useState<ModelChoice[]>(initial);
  const [orExtra, setOrExtra] = useState<OrModel[]>([]); // found by search, not yet in the saved list
  const [err, setErr] = useState("");
  const opts = modelOptions(settings);
  const or = settings.openrouter;
  const orModels = [...or.models, ...orExtra.filter((m) => !or.models.some((x) => x.id === m.id))];
  const full = picks.length >= MAX_LANES;

  const on = (c: { provider: string; model: string }) => picks.some((p) => choiceKey(p) === choiceKey(c));
  const toggle = (c: { provider: string; model: string }) =>
    setPicks((ps) => (on(c) ? ps.filter((p) => choiceKey(p) !== choiceKey(c))
      : ps.length >= MAX_LANES ? ps : [...ps, { provider: c.provider, model: c.model, effort: "low" }]));
  const setEffort = (c: ModelChoice, effort: string) =>
    setPicks((ps) => ps.map((p) => (choiceKey(p) === choiceKey(c) ? { ...p, effort } : p)));

  async function start() {
    setErr("");
    let s = settings;
    // OpenRouter models picked from the search are remembered, so they show up next time and in Settings.
    const orIds = picks.filter((p) => p.provider === "openrouter").map((p) => p.model);
    const missing = orIds.filter((id) => !or.models.some((m) => m.id === id));
    if (missing.length) {
      try {
        await put("/api/admin/settings/openrouter", { models: [...or.models.map((m) => m.id), ...missing] });
        s = { ...settings, openrouter: { ...or, models: [...or.models, ...orExtra.filter((m) => missing.includes(m.id))] } };
      } catch (e) {
        setErr(e instanceof Error ? e.message : String(e));
        return;
      }
    }
    onStart(picks, s);
  }

  const row = (c: { provider: string; model: string }, label: React.ReactNode, extra?: React.ReactNode, disabled?: boolean) => {
    const pick = picks.find((p) => choiceKey(p) === choiceKey(c));
    return (
      <li key={choiceKey(c)} className={pick ? "on" : ""}>
        <label className="pick-check">
          <input type="checkbox" checked={!!pick} disabled={disabled || (!pick && full)} onChange={() => toggle(c)} />
          <span>{label}</span>
        </label>
        {extra}
        {pick && c.provider === "anthropic" && (
          <select className="small" value={pick.effort} onChange={(e) => setEffort(pick, e.target.value)} aria-label="Effort">
            {settings.efforts.map((x) => <option key={x} value={x}>effort: {x}</option>)}
          </select>
        )}
      </li>
    );
  };

  return (
    <div className="lab-setup">
      <h2>Which AI should answer?</h2>
      <p className="muted small">
        Pick one to test it, or up to {MAX_LANES} to compare: every message you send as the customer goes to all of them,
        and each one's replies appear in its own column with time and cost. Each column is a separate chat with its own memory.
      </p>

      <section>
        <h3>Anthropic (Claude)</h3>
        <ul className="pick-list">
          {opts.filter((o) => o.provider === "anthropic").map((o) => row(o, <><strong>{o.model}</strong> <span className="muted small">{o.price}</span></>))}
        </ul>
      </section>

      <section>
        <h3>OpenRouter <span className="muted small">GPT, Gemini, DeepSeek, Qwen, Llama and more with one key</span></h3>
        {!or.has_key && (
          <p className="banner warn small">
            No OpenRouter key yet. Put it in <code>backend/.env</code> as <code>OPENROUTER_API_KEY=sk-or-…</code> and restart the
            backend. You can already browse the models below.
          </p>
        )}
        {orModels.length > 0 && (
          <ul className="pick-list">
            {orModels.map((m) => row({ provider: "openrouter", model: m.id },
              <><strong>{m.name}</strong> <code className="small">{m.id}</code></>,
              <span className="small muted">${+m.price_in.toFixed(3)} / ${+m.price_out.toFixed(3)} <OrTags m={m} /></span>,
              !or.has_key))}
          </ul>
        )}
        <details className="or-add" open={orModels.length === 0}>
          <summary>Find another OpenRouter model</summary>
          <OrSearch picked={orModels.map((m) => m.id)} onPick={(m) => {
            setOrExtra((x) => [...x, m]);
            if (or.has_key && !full) setPicks((ps) => [...ps, { provider: "openrouter", model: m.id, effort: "low" }]);
          }} />
        </details>
      </section>

      {settings.providers.length > 0 && (
        <section>
          <h3>Other providers</h3>
          <ul className="pick-list">
            {opts.filter((o) => o.provider !== "anthropic" && o.provider !== "openrouter").map((o) =>
              row(o, <><strong>{o.label}</strong> <span className="muted small">{o.price}</span></>))}
          </ul>
        </section>
      )}

      <footer className="lab-setup-foot">
        <span className="small">{picks.length ? `${picks.length} selected${full ? " (maximum)" : ""}: ${picks.map((p) => p.model).join(" · ")}` : "Select at least one"}</span>
        {err && <span className="error small">{err}</span>}
        {onCancel && <button className="ghost" onClick={onCancel}>Cancel</button>}
        <button className="primary" disabled={!picks.length} onClick={start}>
          {picks.length > 1 ? `Start: ${picks.length} AIs side by side` : "Start chat"}
        </button>
      </footer>
    </div>
  );
}
