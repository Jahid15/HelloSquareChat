// Settings: which AI answers customers, extra AI providers, and the dollar-to-taka rate.
import { FormEvent, useEffect, useState } from "react";
import { api, put } from "../api";
import { LlmSettings, loadLlm, ModelChoice, priceText, Provider } from "../lab/llm";
import ModelPicker from "../lab/ModelPicker";
import OrSearch, { OrTags } from "../lab/OrSearch";

interface KeyInfo { ok: boolean; error?: string; usage_usd?: number; limit_usd?: number | null; remaining_usd?: number | null }

/** OpenRouter: key from backend/.env, the models shown in pickers, search to add more. */
function OpenRouterCard({ s, onChanged, ping, pings }: {
  s: LlmSettings; onChanged: () => void; ping: (provider: string, model: string) => void;
  pings: Record<string, Ping | "busy">;
}) {
  const or = s.openrouter;
  const [key, setKey] = useState<KeyInfo | "busy" | null>(null);
  const [err, setErr] = useState("");
  async function setModels(ids: string[]) {
    setErr("");
    try { await put("/api/admin/settings/openrouter", { models: ids }); onChanged(); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  }
  async function checkKey() {
    setKey("busy");
    try { setKey(await api<KeyInfo>("/api/admin/settings/openrouter/key")); }
    catch (e) { setKey({ ok: false, error: e instanceof Error ? e.message : String(e) }); }
  }
  const ids = or.models.map((m) => m.id);
  return (
    <section className="card">
      <h2>OpenRouter</h2>
      <p className="small muted">One key for hundreds of models (GPT, Gemini, DeepSeek, Qwen, Llama, Claude…). Prices and abilities come from OpenRouter; each reply's cost is what OpenRouter charged.</p>
      <div className="row-actions">
        {or.has_key
          ? <span className="small ok">Key set in backend/.env ({or.key_hint})</span>
          : <span className="small error">No key. Add <code>OPENROUTER_API_KEY=sk-or-…</code> to <code>backend/.env</code> and restart the backend.</span>}
        {or.has_key && <button type="button" className="ghost small" onClick={checkKey} disabled={key === "busy"}>{key === "busy" ? "Checking…" : "Check key and credit"}</button>}
        {key && key !== "busy" && (key.ok
          ? <span className="small ok">Key works · used ${(key.usage_usd ?? 0).toFixed(4)}{key.remaining_usd != null ? ` · $${key.remaining_usd.toFixed(2)} left of $${key.limit_usd}` : " · no spending limit on this key"}</span>
          : <span className="small error">{key.error}</span>)}
      </div>
      <h3 className="small">Models in the pickers ({or.models.length})</h3>
      {or.models.length === 0 && <p className="small muted">None yet: search below and add the ones you want to use or compare.</p>}
      <ul className="pick-list">
        {or.models.map((m) => (
          <li key={m.id}>
            <span><strong>{m.name}</strong> <code className="small">{m.id}</code> <span className="small muted">{priceText(m)}</span> <OrTags m={m} /></span>
            <span className="row-actions">
              {or.has_key && <button type="button" className="ghost small" onClick={() => ping("openrouter", m.id)}>Test</button>}
              <PingResult r={pings[`openrouter::${m.id}`]} />
              <button type="button" className="ghost small danger" onClick={() => setModels(ids.filter((x) => x !== m.id))}>Remove</button>
            </span>
          </li>
        ))}
      </ul>
      <details className="or-add">
        <summary>Add a model</summary>
        <OrSearch picked={ids} onPick={(m) => setModels([...ids, m.id])} />
      </details>
      {err && <p className="error small">{err}</p>}
    </section>
  );
}

// Base URLs of popular OpenAI-compatible APIs. Model names and prices change often: copy them from the provider.
const PRESETS: { name: string; base_url: string; hint: string }[] = [
  { name: "OpenAI", base_url: "https://api.openai.com/v1", hint: "platform.openai.com → API keys" },
  { name: "Google Gemini", base_url: "https://generativelanguage.googleapis.com/v1beta/openai", hint: "aistudio.google.com → Get API key" },
  { name: "Groq", base_url: "https://api.groq.com/openai/v1", hint: "console.groq.com → API keys" },
  { name: "DeepSeek", base_url: "https://api.deepseek.com/v1", hint: "platform.deepseek.com → API keys" },
  { name: "Ollama (this PC)", base_url: "http://localhost:11434/v1", hint: "Free, runs locally. No key needed" },
];

interface Ping { ok: boolean; ms?: number; reply?: string; error?: string }

export default function Settings() {
  const [s, setS] = useState<LlmSettings | null>(null);
  const [chat, setChat] = useState<ModelChoice | null>(null);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [rate, setRate] = useState(126);
  const [wait, setWait] = useState({ quiet: 4, max: 15 });
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [pings, setPings] = useState<Record<string, Ping | "busy">>({});

  function apply(d: LlmSettings) {
    setS(d);
    setChat(d.chat);
    setProviders(d.providers.map((p) => ({ ...p, api_key: "" })));
    setRate(d.usd_bdt);
    if (d.reply_wait) setWait(d.reply_wait);
  }
  useEffect(() => { loadLlm().then(apply).catch((e) => setErr(String(e))); }, []);

  async function save(e?: FormEvent) {
    e?.preventDefault();
    setErr(""); setMsg("");
    try {
      apply(await api<LlmSettings>("/api/admin/settings/llm", { method: "PUT", body: JSON.stringify({ chat, providers, usd_bdt: rate, reply_wait: wait }) }));
      setMsg("Saved. New customer messages use this setting now.");
    } catch (e2) {
      setErr(e2 instanceof Error ? e2.message : String(e2));
    }
  }

  async function ping(provider: string, model: string) {
    const k = `${provider}::${model}`;
    setPings((p) => ({ ...p, [k]: "busy" }));
    try {
      const r = await api<Ping>("/api/admin/settings/llm/test", { method: "POST", body: JSON.stringify({ provider, model }) });
      setPings((p) => ({ ...p, [k]: r }));
    } catch (e) {
      setPings((p) => ({ ...p, [k]: { ok: false, error: e instanceof Error ? e.message : String(e) } }));
    }
  }

  const upd = (i: number, patch: Partial<Provider>) => setProviders((ps) => ps.map((p, j) => (j === i ? { ...p, ...patch } : p)));
  const addProvider = (preset?: (typeof PRESETS)[number]) => setProviders((ps) => [...ps, {
    id: "", name: preset?.name ?? "New provider", base_url: preset?.base_url ?? "https://", models: [],
    price_in: 0, price_out: 0, price_cached: null, api_key: "",
  }]);

  if (!s || !chat) return <div className="page"><p className="muted">{err || "Loading…"}</p></div>;
  const dirtyProviders = JSON.stringify(providers.map(({ api_key, has_key, key_hint, ...p }) => p)) !==
    JSON.stringify(s.providers.map(({ api_key, has_key, key_hint, ...p }) => p)) || providers.some((p) => p.api_key);

  return (
    <div className="page settings-page">
      <header className="page-head"><h1>Settings</h1></header>

      <section className="card">
        <h2>AI that answers customers</h2>
        <p className="small muted">Used for Messenger, WhatsApp and the website chat. Try models in the Test lab first: it shows each one's answers, time and cost.</p>
        <ModelPicker settings={{ ...s, providers }} value={chat} onChange={setChat} />
        <div className="row-actions">
          <button className="primary small" onClick={() => save()}>Save</button>
          <button className="ghost small" onClick={() => ping(chat.provider, chat.model)}>Test this model</button>
          <PingResult r={pings[`${chat.provider}::${chat.model}`]} />
        </div>
        {s.anthropic.llm_mode === "mock" && <p className="small error">LLM_MODE=mock in backend/.env: customers get echo replies, no AI is called.</p>}
      </section>

      <form className="card" onSubmit={save}>
        <h2>Customers who send many messages quickly</h2>
        <p className="small muted">
          People often type one question in 3 or 4 short messages. The AI waits until the customer pauses, then answers
          all of them in one reply (one AI call instead of several overlapping ones). The breakdown shows which messages were answered together.
        </p>
        <div className="wait-fields">
          <label>Seconds between 2 messages that still count as one:
            <input type="number" min={0} max={30} step={0.5} value={wait.quiet}
              onChange={(e) => setWait((w) => ({ ...w, quiet: Number(e.target.value) }))} /> s
            <span className="muted small">(the reply starts when the customer has sent nothing for this long)</span></label>
          <label>but never wait more than
            <input type="number" min={0} max={60} step={1} value={wait.max}
              onChange={(e) => setWait((w) => ({ ...w, max: Number(e.target.value) }))} /> seconds after the first message</label>
        </div>
        <p className="small muted">0 = answer every message on its own right away. Default: 4 s between messages, 15 s at most. If the customer sends more while the reply is still being written, that draft is thrown away and everything is answered together.</p>
        <div className="row-actions"><button className="primary small">Save</button></div>
      </form>

      <section className="card">
        <h2>Anthropic (Claude)</h2>
        <p className="small">API key: {s.anthropic.has_key ? <strong>set in backend/.env</strong> : <span className="error">missing: add ANTHROPIC_API_KEY to backend/.env</span>}</p>
        <div className="table-wrap flat">
          <table className="table">
            <thead><tr><th>Model</th><th>Input</th><th>Output</th><th>Cached input</th><th></th></tr></thead>
            <tbody>
              {s.anthropic.models.map((m) => (
                <tr key={m.id}>
                  <td data-label="Model" className="mono">{m.id}</td>
                  <td data-label="Input">${m.price_in}</td><td data-label="Output">${m.price_out}</td><td data-label="Cached">${m.price_cached}</td>
                  <td><button className="link small" onClick={() => ping("anthropic", m.id)}>Test</button> <PingResult r={pings[`anthropic::${m.id}`]} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="small muted">Prices in USD per 1 million tokens (list prices). Your key may not have access to every model.</p>
      </section>

      <OpenRouterCard s={s} onChanged={() => loadLlm().then(apply)} ping={ping} pings={pings} />

      <form className="card" onSubmit={save}>
        <h2>Other AI providers</h2>
        <p className="small muted">
          Any service with an OpenAI-compatible API works. Enter the model names and prices exactly as the provider lists them
          (prices are only used for the cost estimates). Keys are stored in the shop database and never shown again.
        </p>
        <div className="presets">
          <span className="small muted">Add:</span>
          {PRESETS.map((p) => <button type="button" key={p.name} className="pill" title={p.hint} onClick={() => addProvider(p)}>{p.name}</button>)}
          <button type="button" className="pill" onClick={() => addProvider()}>Custom</button>
        </div>
        {providers.length === 0 && <p className="muted small">No other providers yet.</p>}
        {providers.map((p, i) => (
          <fieldset key={i} className="provider">
            <legend>{p.name || "Provider"}</legend>
            <div className="provider-grid">
              <label>Name<input value={p.name} onChange={(e) => upd(i, { name: e.target.value })} required /></label>
              <label>Base URL<input value={p.base_url} onChange={(e) => upd(i, { base_url: e.target.value })} required /></label>
              <label>API key
                <input type="password" autoComplete="off" value={p.api_key ?? ""} onChange={(e) => upd(i, { api_key: e.target.value })}
                  placeholder={p.has_key ? `saved (${p.key_hint}); type to replace` : "paste key"} />
              </label>
              <label className="wide">Models (one per line)
                <textarea rows={2} value={p.models.join("\n")} onChange={(e) => upd(i, { models: e.target.value.split("\n") })}
                  placeholder="model name exactly as the provider lists it" />
              </label>
              <label>Input $/1M<input type="number" min={0} step="any" value={p.price_in} onChange={(e) => upd(i, { price_in: Number(e.target.value) })} /></label>
              <label>Output $/1M<input type="number" min={0} step="any" value={p.price_out} onChange={(e) => upd(i, { price_out: Number(e.target.value) })} /></label>
              <label>Cached input $/1M<input type="number" min={0} step="any" value={p.price_cached ?? ""} placeholder="same as input"
                onChange={(e) => upd(i, { price_cached: e.target.value === "" ? null : Number(e.target.value) })} /></label>
            </div>
            <div className="row-actions">
              {p.id && p.models.filter(Boolean).map((m) => (
                <span key={m}>
                  <button type="button" className="ghost small" onClick={() => ping(p.id, m.trim())} disabled={dirtyProviders}>Test {m}</button>{" "}
                  <PingResult r={pings[`${p.id}::${m.trim()}`]} />
                </span>
              ))}
              <button type="button" className="ghost small danger" onClick={() => setProviders((ps) => ps.filter((_, j) => j !== i))}>Remove</button>
            </div>
          </fieldset>
        ))}
        <label className="rate-field">1 USD = <input type="number" min={1} step={0.5} value={rate} onChange={(e) => setRate(Number(e.target.value) || 126)} /> ৳ <span className="muted small">used to show costs in taka</span></label>
        <div className="row-actions">
          <button className="primary">Save providers</button>
          {dirtyProviders && <span className="small muted">Save before testing new providers.</span>}
        </div>
      </form>
      {msg && <p className="small ok">{msg}</p>}
      {err && <p className="error small">{err}</p>}
    </div>
  );
}

function PingResult({ r }: { r?: Ping | "busy" }) {
  if (!r) return null;
  if (r === "busy") return <span className="small muted">testing…</span>;
  return r.ok
    ? <span className="small ok">✓ works · {r.ms} ms · "{r.reply}"</span>
    : <span className="small error">✗ {r.error}</span>;
}
