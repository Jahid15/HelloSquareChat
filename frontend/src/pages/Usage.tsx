// API usage and cost: estimated balance, spend per day / source / model, cost per AI reply,
// most expensive conversations, and every recent Claude request.
import { FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { api, tok, usd } from "../api";
import { usePoll } from "../usePoll";

interface Sums { calls: number; cost_usd: number; input: number; cache_read: number; cache_write: number; output: number; cache_hit: number }
interface Summary {
  periods: Record<"today" | "7d" | "30d" | "all", Sums>;
  by_source: Record<string, Sums>;
  by_model: Record<string, Sums>;
  daily: ({ date: string; total: number } & Record<string, number | string>)[];
  per_reply: { replies: number; cost_usd: number; context_tokens: number; output_tokens: number; requests: number; cache_hit: number; max_cost_usd: number };
  balance: { credit_usd: number; set_at: string; spent_since: number; remaining_usd: number; replies_left: number | null } | null;
  memory: { process_mb?: number; system_used_mb?: number; system_total_mb?: number; system_percent?: number };
  models: { chat: string; advisor: string; media: string };
  chat_price_per_mtok: { input: number; output: number; cache_read: number; cache_write: number };
  official_configured: boolean;
  llm_mode: string;
}
interface Official { configured: boolean; total_usd?: number; by_model?: Record<string, number>; since?: string; refreshed_at?: string | null; note?: string }
interface TopConv extends Sums { conversation_id: number; customer: string; channel: string | null; replies: number }
interface Call { id: number; at: string; source: string; model: string; input: number; cache_read: number; cache_write: number; output: number; web_searches: number; cost_usd: number; ms: number; conversation_id: number | null; note: string | null }

const SOURCES: Record<string, string> = { chat: "Customer chats", advisor: "AI advisor", media: "Photo / video checks" };
const SOURCE_COLORS: Record<string, string> = { chat: "var(--brand)", advisor: "#7c5cff", media: "#e59f1a" };
const RATE_KEY = "gg_usd_bdt";

export default function Usage() {
  const { data: s, refresh } = usePoll(() => api<Summary>("/api/admin/usage"), 10000);
  const { data: top } = usePoll(() => api<TopConv[]>("/api/admin/usage/conversations"), 20000);
  const [source, setSource] = useState("");
  const { data: calls } = usePoll(() => api<Call[]>(`/api/admin/usage/recent?limit=60${source ? `&source=${source}` : ""}`), 10000, [source]);
  const [rate, setRate] = useState(() => Number(localStorage.getItem(RATE_KEY)) || 122);
  const bdt = (n: number) => `≈ ৳${(n * rate).toLocaleString("en-IN", { maximumFractionDigits: n * rate < 10 ? 2 : 0 })}`;

  if (!s) return <div className="page"><p className="muted">Loading…</p></div>;
  const r = s.per_reply;
  const maxDay = Math.max(...s.daily.map((d) => d.total), 0.000001);

  return (
    <div className="page usage-page">
      <header className="page-head">
        <div>
          <h1>API usage &amp; cost</h1>
          <p className="muted small">Every Claude request is logged with its tokens and cost (list prices). Updates every 10 s.</p>
        </div>
        <label className="rate small">1 USD =
          <input type="number" min={1} step={0.5} value={rate} onChange={(e) => { const v = Number(e.target.value) || 122; setRate(v); localStorage.setItem(RATE_KEY, String(v)); }} /> ৳
        </label>
      </header>
      {s.llm_mode === "mock" && <div className="banner warn">LLM_MODE=mock: replies don't call Claude, so nothing is spent.</div>}

      <div className="grid-2">
        <BalanceCard s={s} bdt={bdt} onSaved={refresh} />
        <OfficialCard configured={s.official_configured} />
      </div>

      <section className="stats">
        <Stat label="Today (BD time)" value={usd(s.periods.today.cost_usd)} sub={`${s.periods.today.calls} requests · ${bdt(s.periods.today.cost_usd)}`} />
        <Stat label="Last 7 days" value={usd(s.periods["7d"].cost_usd)} sub={`${s.periods["7d"].calls} requests · ${bdt(s.periods["7d"].cost_usd)}`} />
        <Stat label="Last 30 days" value={usd(s.periods["30d"].cost_usd)} sub={`${s.periods["30d"].calls} requests · ${bdt(s.periods["30d"].cost_usd)}`} />
        <Stat label="All time" value={usd(s.periods.all.cost_usd)} sub={`${tok(s.periods.all.input + s.periods.all.cache_read + s.periods.all.cache_write)} in · ${tok(s.periods.all.output)} out`} />
        <Stat label="Average AI reply" value={usd(r.cost_usd)} sub={r.replies ? `${r.replies} replies (30 days) · max ${usd(r.max_cost_usd)}` : "no replies yet"} />
        <Stat label="1,000 replies cost" value={usd(r.cost_usd * 1000)} sub={bdt(r.cost_usd * 1000)} />
      </section>

      <div className="grid-2">
        <section className="card">
          <h2>One AI reply, on average</h2>
          <dl className="usage-kv">
            <dt>Read by the AI (context)</dt><dd>{tok(r.context_tokens)} tokens <span className="muted small">instructions + catalogue + chat memory + found facts</span></dd>
            <dt>Served from cache</dt><dd>{Math.round(r.cache_hit * 100)}% <span className="muted small">cache reads cost a tenth of the normal input price</span></dd>
            <dt>Written by the AI</dt><dd>{tok(r.output_tokens)} tokens</dd>
            <dt>API requests per reply</dt><dd>{r.requests || "—"} <span className="muted small">more than 1 when it looks up facts, quotes or orders</span></dd>
            <dt>Chat model</dt><dd>{s.models.chat} <span className="muted small">${s.chat_price_per_mtok.input} in / ${s.chat_price_per_mtok.output} out / ${s.chat_price_per_mtok.cache_read} cached per 1M tokens</span></dd>
            <dt>Advisor / media models</dt><dd>{s.models.advisor} · {s.models.media}</dd>
          </dl>
        </section>
        <section className="card">
          <h2>Server memory</h2>
          {s.memory.process_mb != null ? (
            <>
              <dl className="usage-kv">
                <dt>This backend (RAM)</dt><dd>{s.memory.process_mb} MB</dd>
                <dt>Whole machine</dt><dd>{s.memory.system_used_mb} / {s.memory.system_total_mb} MB ({s.memory.system_percent}%)</dd>
              </dl>
              <div className="meter" role="meter" aria-valuenow={s.memory.system_percent} aria-valuemin={0} aria-valuemax={100} aria-label="Machine memory used">
                <span style={{ width: `${s.memory.system_percent}%` }} className={(s.memory.system_percent ?? 0) > 85 ? "hot" : ""} />
              </div>
              <p className="muted small">The 1 GB Alibaba server should run with EMBED_BACKEND=onnx to stay well under its RAM.</p>
            </>
          ) : <p className="muted">Install psutil on the server to see memory use.</p>}
        </section>
      </div>

      <section className="card">
        <div className="card-head">
          <h2>Last 14 days</h2>
          <span className="legend small">
            {Object.keys(SOURCES).map((k) => <span key={k}><i style={{ background: SOURCE_COLORS[k] }} />{SOURCES[k]}</span>)}
          </span>
        </div>
        <div className="bars" role="img" aria-label="Daily Claude cost for the last 14 days">
          {s.daily.map((d) => (
            <div key={d.date} className="bar-col" title={`${d.date}: ${usd(d.total)} ${bdt(d.total)}\n${Object.keys(SOURCES).filter((k) => d[k]).map((k) => `${SOURCES[k]}: ${usd(d[k] as number)}`).join("\n")}`}>
              <div className="bar-stack" style={{ height: `${(100 * d.total) / maxDay}%` }}>
                {Object.keys(SOURCES).map((k) => d[k] ? <span key={k} style={{ flexGrow: d[k] as number, background: SOURCE_COLORS[k] }} /> : null)}
              </div>
              <span className="bar-label">{d.date.slice(8)}</span>
            </div>
          ))}
        </div>
      </section>

      <div className="grid-2">
        <BreakdownTable title="By feature (30 days)" rows={s.by_source} label={(k) => SOURCES[k] ?? k} />
        <BreakdownTable title="By model (30 days)" rows={s.by_model} label={(k) => k} />
      </div>

      <section className="card">
        <h2>Most expensive conversations</h2>
        {!top?.length ? <p className="muted">No chat costs yet.</p> : (
          <div className="table-wrap flat">
            <table className="table">
              <thead><tr><th>Customer</th><th>AI replies</th><th>Tokens in / out</th><th>Cached</th><th>Total</th><th>Per reply</th></tr></thead>
              <tbody>
                {top.map((c) => (
                  <tr key={c.conversation_id}>
                    <td data-label="Customer"><Link to={`/inbox/${c.conversation_id}`}>{c.customer}</Link> {c.channel && <span className={`chip ${c.channel}`}>{c.channel}</span>}</td>
                    <td data-label="AI replies">{c.replies}</td>
                    <td data-label="Tokens">{tok(c.input + c.cache_read + c.cache_write)} / {tok(c.output)}</td>
                    <td data-label="Cached">{Math.round(c.cache_hit * 100)}%</td>
                    <td data-label="Total"><strong>{usd(c.cost_usd)}</strong></td>
                    <td data-label="Per reply">{usd(c.replies ? c.cost_usd / c.replies : 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Recent API requests</h2>
          <div className="filters">
            {[["", "All"], ...Object.entries(SOURCES)].map(([k, l]) => (
              <button key={k} className={`pill ${source === k ? "active" : ""}`} onClick={() => setSource(k)}>{l}</button>
            ))}
          </div>
        </div>
        <div className="table-wrap flat">
          <table className="table calls">
            <thead><tr><th>Time</th><th>Feature</th><th>Model</th><th>In</th><th>Cache read</th><th>Cache write</th><th>Out</th><th>Cost</th><th>Time taken</th><th>For</th></tr></thead>
            <tbody>
              {calls?.map((c) => (
                <tr key={c.id}>
                  <td data-label="Time">{new Date(c.at).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" })}</td>
                  <td data-label="Feature">{SOURCES[c.source] ?? c.source}</td>
                  <td data-label="Model" className="small">{c.model}</td>
                  <td data-label="In">{tok(c.input)}</td>
                  <td data-label="Cache read">{tok(c.cache_read)}</td>
                  <td data-label="Cache write">{tok(c.cache_write)}</td>
                  <td data-label="Out">{tok(c.output)}</td>
                  <td data-label="Cost"><strong>{usd(c.cost_usd)}</strong>{c.web_searches ? <span className="muted small"> · {c.web_searches} searches</span> : null}</td>
                  <td data-label="Time taken">{c.ms ? `${(c.ms / 1000).toFixed(1)} s` : "—"}</td>
                  <td data-label="For" className="small">
                    {c.conversation_id ? <Link to={`/inbox/${c.conversation_id}`}>chat #{c.conversation_id}</Link> : (c.note ?? "—")}
                  </td>
                </tr>
              ))}
              {calls?.length === 0 && <tr><td colSpan={10} className="muted">No requests yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="stat">
      <span className="stat-label">{label}</span>
      <span className="stat-value">{value}</span>
      {sub && <span className="muted small">{sub}</span>}
    </div>
  );
}

function BalanceCard({ s, bdt, onSaved }: { s: Summary; bdt: (n: number) => string; onSaved: () => void }) {
  const b = s.balance;
  const [credit, setCredit] = useState("");
  const [editing, setEditing] = useState(!b);

  async function save(e: FormEvent) {
    e.preventDefault();
    await api("/api/admin/usage/balance", { method: "PUT", body: JSON.stringify({ credit_usd: credit === "" ? null : Number(credit) }) });
    setEditing(false);
    setCredit("");
    onSaved();
  }

  const left = b ? Math.max(0, b.remaining_usd) / Math.max(b.credit_usd, 0.000001) : 0;
  return (
    <section className={`card balance ${b && left < 0.15 ? "low" : ""}`}>
      <h2>Estimated API balance</h2>
      {b && !editing ? (
        <>
          <p className="balance-value">{usd(Math.max(0, b.remaining_usd))} <span className="muted small">{bdt(Math.max(0, b.remaining_usd))}</span></p>
          <div className="meter" aria-label="Balance left"><span style={{ width: `${left * 100}%` }} className={left < 0.15 ? "hot" : ""} /></div>
          <p className="small muted">
            {usd(b.credit_usd)} on {new Date(b.set_at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })} − {usd(b.spent_since)} used since
            {b.replies_left != null && <> · about <strong>{b.replies_left.toLocaleString()}</strong> more AI replies at the current average</>}
          </p>
          <button className="ghost small" onClick={() => setEditing(true)}>Update balance</button>
        </>
      ) : (
        <form onSubmit={save} className="balance-form">
          <p className="small muted">
            Anthropic has no API that reports the remaining credit. Open the <a href="https://console.anthropic.com/settings/billing" target="_blank" rel="noreferrer">Console billing page</a>,
            type the balance shown there, and this page subtracts what the shop spends from now on.
          </p>
          <div className="row-actions">
            <label className="sr-only" htmlFor="credit">Current balance in USD</label>
            <input id="credit" type="number" min={0} step={0.01} placeholder="e.g. 18.40" value={credit} onChange={(e) => setCredit(e.target.value)} required />
            <button className="primary small">Save</button>
            {b && <button type="button" className="ghost small" onClick={() => setEditing(false)}>Cancel</button>}
          </div>
        </form>
      )}
      <p className="small muted">Other apps using the same API key also spend from this balance; they are not counted here.</p>
    </section>
  );
}

function OfficialCard({ configured }: { configured: boolean }) {
  const [data, setData] = useState<Official | null>(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    setBusy(true);
    setErr("");
    try { setData(await api<Official>("/api/admin/usage/official?days=30")); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  }

  return (
    <section className="card">
      <h2>Anthropic's own figure</h2>
      {!configured ? (
        <p className="small muted">
          Optional. Put an Admin API key (<code>sk-ant-admin…</code>, created by an organization admin in the Console) in <code>backend/.env</code> as
          <code> ANTHROPIC_ADMIN_KEY</code> and restart: this card then shows Anthropic's billed cost for the last 30 days, to check the estimate.
        </p>
      ) : !data ? (
        <>
          <p className="small muted">Reads the organization's cost report (last 30 days). It lags by a few hours.</p>
          <button className="ghost small" onClick={load} disabled={busy}>{busy ? "Loading…" : "Load official cost"}</button>
        </>
      ) : (
        <>
          <p className="balance-value">{usd(data.total_usd ?? 0)}</p>
          <ul className="list small">
            {Object.entries(data.by_model ?? {}).map(([m, v]) => <li key={m}>{m}: {usd(v)}</li>)}
          </ul>
          <p className="small muted">{data.note} {data.refreshed_at && `Data up to ${new Date(data.refreshed_at).toLocaleString("en-GB")}.`}</p>
        </>
      )}
      {err && <p className="error small">{err}</p>}
    </section>
  );
}

function BreakdownTable({ title, rows, label }: { title: string; rows: Record<string, Sums>; label: (k: string) => string }) {
  const entries = Object.entries(rows).sort((a, b) => b[1].cost_usd - a[1].cost_usd);
  return (
    <section className="card">
      <h2>{title}</h2>
      {!entries.length ? <p className="muted">Nothing yet.</p> : (
        <div className="table-wrap flat">
          <table className="table">
            <thead><tr><th></th><th>Requests</th><th>Tokens in / out</th><th>Cached</th><th>Cost</th></tr></thead>
            <tbody>
              {entries.map(([k, v]) => (
                <tr key={k}>
                  <td data-label="">{label(k)}</td>
                  <td data-label="Requests">{v.calls}</td>
                  <td data-label="Tokens">{tok(v.input + v.cache_read + v.cache_write)} / {tok(v.output)}</td>
                  <td data-label="Cached">{Math.round(v.cache_hit * 100)}%</td>
                  <td data-label="Cost"><strong>{usd(v.cost_usd)}</strong></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
