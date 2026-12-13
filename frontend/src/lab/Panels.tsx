// Breakdown panel and "compare models" (re-answer one customer message with several models, dry run).
import { useEffect, useState } from "react";
import { api, media, tok, usd } from "../api";
import { bdtFmt, choiceKey, LlmSettings, ModelChoice, modelOptions } from "./llm";
import ModelPicker from "./ModelPicker";
import TimeStrip from "./TimeStrip";
import TraceView, { TraceData } from "./TraceView";

interface CompareResult { config: ModelChoice & { label?: string }; reply: string; images: string[]; error: string | null;
  usage: { cost_usd: number; input: number; cache_read: number; cache_write: number; output: number; calls: number }; trace: TraceData | null }

export function TracePanel({ id, rate }: { id: number; rate: number }) {
  const [t, setT] = useState<TraceData | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    setT(null); setErr("");
    api<TraceData>(`/api/admin/traces/${id}`).then(setT).catch((e) => setErr(e instanceof Error ? e.message : String(e)));
  }, [id]);
  if (err) return <p className="error small">{err}</p>;
  if (!t) return <p className="muted small">Loading…</p>;
  return <TraceView trace={t} rate={rate} />;
}

export function ComparePanel({ msgId, settings, first, rate }: { msgId: number; settings: LlmSettings; first: ModelChoice; rate: number }) {
  const opts = modelOptions(settings);
  const cheap = opts.find((o) => o.model === "claude-haiku-5-5");
  const [picks, setPicks] = useState<ModelChoice[]>(() => {
    const second = opts.find((o) => choiceKey(o) !== choiceKey(first) && o.model === "claude-sonnet-5-5") ?? cheap;
    return [first, ...(second && choiceKey(second) !== choiceKey(first) ? [{ provider: second.provider, model: second.model, effort: "low" }] : [])];
  });
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<{ message: { text: string | null; image: string | null }; results: CompareResult[] } | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [err, setErr] = useState("");

  async function run() {
    setBusy(true); setErr(""); setRes(null); setOpen(null);
    try {
      setRes(await api("/api/admin/lab/compare", { method: "POST", body: JSON.stringify({ message_id: msgId, configs: picks }) }));
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="compare">
      <p className="small muted">Answers the same customer message again with each model, using the same chat memory. Dry run: nothing is sent and orders or stock changes are undone. Each run costs real API money.</p>
      <ol className="compare-picks">
        {picks.map((p, i) => (
          <li key={i}>
            <ModelPicker compact settings={settings} value={p} onChange={(v) => setPicks((ps) => ps.map((x, j) => (j === i ? v : x)))} />
            {picks.length > 1 && <button className="ghost small" onClick={() => setPicks((ps) => ps.filter((_, j) => j !== i))} aria-label="Remove model">✕</button>}
          </li>
        ))}
      </ol>
      <div className="row-actions">
        {picks.length < 4 && <button className="ghost small" onClick={() => setPicks((ps) => [...ps, { provider: cheap?.provider ?? "anthropic", model: cheap?.model ?? first.model, effort: "low" }])}>+ Add model</button>}
        <button className="primary small" onClick={run} disabled={busy}>{busy ? "Running…" : `Run ${picks.length} model${picks.length > 1 ? "s" : ""}`}</button>
      </div>
      {err && <p className="error small">{err}</p>}
      {res && (
        <>
          <p className="small">Customer: <q>{res.message.text ?? "(photo)"}</q></p>
          <div className="compare-grid">
            {res.results.map((r, i) => {
              const t = r.trace?.totals;
              return (
                <article key={i} className={`compare-card ${open === i ? "open" : ""}`}>
                  <header><strong>{r.config.label ?? r.config.model}</strong>{r.config.effort && r.config.provider === "anthropic" && <span className="muted small"> · {r.config.effort}</span>}</header>
                  <TimeStrip t={t?.timing} />
                  {r.error ? <p className="error small">{r.error}</p> : <p className="compare-reply">{r.reply}</p>}
                  {r.images.length > 0 && <div className="photo-strip">{r.images.map((p) => <img key={p} src={media(p)} alt="Photo it would send" />)}</div>}
                  <dl className="mini-kv">
                    <dt>Time</dt><dd>{t ? `${(t.total_ms / 1000).toFixed(2)} s (AI ${(t.llm_ms / 1000).toFixed(2)} s, ${t.llm_calls} calls)` : "—"}</dd>
                    <dt>Cost</dt><dd><strong>{usd(r.usage.cost_usd)}</strong> {bdtFmt(r.usage.cost_usd, rate)}</dd>
                    <dt>Tokens</dt><dd>{tok(r.usage.input + r.usage.cache_read + r.usage.cache_write)} in · {tok(r.usage.output)} out</dd>
                    <dt>Tools</dt><dd>{r.trace?.steps.filter((s) => s.kind === "tool").map((s) => s.title.replace("Tool: ", "")).join(", ") || "none"}</dd>
                  </dl>
                  {r.trace && <button className="link small" onClick={() => setOpen(open === i ? null : i)}>{open === i ? "Hide breakdown" : "Breakdown"}</button>}
                </article>
              );
            })}
          </div>
          {open != null && res.results[open]?.trace && (
            <div className="compare-trace">
              <h3>{res.results[open].config.label ?? res.results[open].config.model}</h3>
              <TraceView trace={res.results[open].trace!} rate={rate} />
            </div>
          )}
        </>
      )}
    </div>
  );
}
