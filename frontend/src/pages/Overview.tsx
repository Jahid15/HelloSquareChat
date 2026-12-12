import { Link } from "react-router-dom";
import { api, ConvSummary, taka } from "../api";
import { usePoll } from "../usePoll";

interface Stats {
  conversations: number;
  needs_human: number;
  customers: number;
  orders: number;
  pending_orders: number;
  revenue: number;
  messages_today: number;
  bot_replies: number;
  agent_replies: number;
  median_reply_ms: number | null;
  by_channel: Record<string, number>;
}

interface FollowUp { id: number; note: string; due_at: string; customer_name: string | null; conversation_id: number | null }

export default function Overview() {
  const { data: s } = usePoll(() => api<Stats>("/api/admin/stats"), 8000);
  const { data: waiting } = usePoll(() => api<ConvSummary[]>("/api/admin/conversations?status=needs_human"), 8000);
  const { data: fups, refresh } = usePoll(() => api<FollowUp[]>("/api/admin/followups"), 15000);

  const automation = s && s.bot_replies + s.agent_replies > 0
    ? Math.round((100 * s.bot_replies) / (s.bot_replies + s.agent_replies)) : null;

  return (
    <div className="page">
      <header className="page-head">
        <h1>Overview</h1>
      </header>
      <section className="stats">
        <Stat label="Need a human" value={s?.needs_human} tone={s && s.needs_human > 0 ? "warn" : undefined} to="/inbox?status=needs_human" />
        <Stat label="Pending orders" value={s?.pending_orders} to="/orders" />
        <Stat label="Revenue (confirmed+)" value={s ? taka(s.revenue) : undefined} />
        <Stat label="Messages today" value={s?.messages_today} />
        <Stat label="Answered by AI" value={automation == null ? "—" : `${automation}%`} />
        <Stat label="Median AI reply" value={s?.median_reply_ms ? `${(s.median_reply_ms / 1000).toFixed(1)} s` : "—"} />
        <Stat label="Customers" value={s?.customers} to="/customers" />
        <Stat label="Orders" value={s?.orders} to="/orders" />
      </section>

      <div className="grid-2">
        <section className="card">
          <h2>Waiting for a human</h2>
          {!waiting?.length && <p className="muted">Nobody is waiting. The AI is handling every chat.</p>}
          <ul className="list">
            {waiting?.map((c) => (
              <li key={c.id}>
                <Link to={`/inbox/${c.id}`} className="row-link">
                  <span className={`chip ${c.customer.channel}`}>{c.customer.channel}</span>
                  <strong>{c.customer.name ?? `Customer #${c.customer.id}`}</strong>
                  <span className="muted ellipsis">{c.handover_reason}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
        <section className="card">
          <h2>Follow-ups</h2>
          {!fups?.length && <p className="muted">No follow-ups due. Add one from a customer's chat.</p>}
          <ul className="list">
            {fups?.map((f) => (
              <li key={f.id} className="fup">
                <div>
                  <strong>{f.customer_name ?? "Customer"}</strong>
                  <span className="muted small"> · due {new Date(f.due_at).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })}</span>
                  <p>{f.note}</p>
                </div>
                <div className="row-actions">
                  {f.conversation_id && <Link className="ghost" to={`/inbox/${f.conversation_id}`}>Open</Link>}
                  <button className="ghost" onClick={async () => { await api(`/api/admin/followups/${f.id}/done`, { method: "POST" }); refresh(); }}>Done</button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      </div>
      {s && (
        <section className="card">
          <h2>Customers by channel</h2>
          <div className="channels">
            {Object.entries(s.by_channel).map(([ch, n]) => (
              <span key={ch} className={`chip ${ch}`}>{ch}: {n}</span>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

function Stat({ label, value, tone, to }: { label: string; value?: string | number; tone?: "warn"; to?: string }) {
  const body = (
    <>
      <span className="stat-label">{label}</span>
      <span className="stat-value">{value ?? "…"}</span>
    </>
  );
  return to ? <Link to={to} className={`stat ${tone ?? ""}`}>{body}</Link> : <div className={`stat ${tone ?? ""}`}>{body}</div>;
}
