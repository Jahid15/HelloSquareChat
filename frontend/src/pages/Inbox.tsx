import { FormEvent, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ago, api, ConvDetail, ConvSummary, media, Msg, patch, post, taka, tok, usd } from "../api";
import UsageLine from "../UsageLine";
import TraceView, { TraceData } from "../lab/TraceView";
import { usePoll } from "../usePoll";

const FILTERS = [
  { key: "", label: "All" },
  { key: "needs_human", label: "Needs human" },
  { key: "open", label: "Open" },
  { key: "closed", label: "Closed" },
];

export default function Inbox() {
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const { data: list } = usePoll(
    () => api<ConvSummary[]>(`/api/admin/conversations${status ? `?status=${status}` : ""}`), 4000, [status]);

  return (
    <div className={`inbox ${id ? "has-selection" : ""}`}>
      <section className="conv-list">
        <header className="pane-head">
          <h1>Inbox</h1>
          <div className="filters">
            {FILTERS.map((f) => (
              <button key={f.key} className={`pill ${status === f.key ? "active" : ""}`}
                onClick={() => setParams(f.key ? { status: f.key } : {})}>{f.label}</button>
            ))}
          </div>
        </header>
        {!list?.length && <p className="muted pad">No conversations yet. Send a message from the test chat.</p>}
        <ul>
          {list?.map((c) => (
            <li key={c.id}>
              <Link to={`/inbox/${c.id}${status ? `?status=${status}` : ""}`} className={`conv ${String(c.id) === id ? "selected" : ""}`}>
                <div className="conv-top">
                  <strong className="ellipsis">{c.customer.name ?? `Customer #${c.customer.id}`}</strong>
                  <span className="muted small">{c.cost_usd ? `${usd(c.cost_usd)} · ` : ""}{ago(c.last_message_at)}</span>
                </div>
                <div className="conv-bottom">
                  <span className={`chip ${c.customer.channel}`}>{c.customer.channel}</span>
                  {c.status === "needs_human" && <span className="chip warn">needs human</span>}
                  {c.mode === "human" && c.status !== "needs_human" && <span className="chip">human</span>}
                  <span className="muted ellipsis">{c.last_message}</span>
                  {c.unread > 0 && <span className="badge">{c.unread}</span>}
                </div>
              </Link>
            </li>
          ))}
        </ul>
      </section>
      {id ? <Thread id={Number(id)} /> : <div className="thread empty-state muted">Select a conversation</div>}
    </div>
  );
}

function Thread({ id }: { id: number }) {
  const { data: c, refresh } = usePoll(() => api<ConvDetail>(`/api/admin/conversations/${id}`), 3000, [id]);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [showInfo, setShowInfo] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  const nav = useNavigate();
  const count = c?.messages.length ?? 0;

  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [count, id]);

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    setSending(true);
    try {
      await post(`/api/admin/conversations/${id}/reply`, { text });
      setText("");
      await refresh();
    } finally {
      setSending(false);
    }
  }

  async function setMode(mode: "ai" | "human", status?: string) {
    await post(`/api/admin/conversations/${id}/mode`, { mode, status });
    refresh();
  }

  if (!c) return <div className="thread empty-state muted">Loading…</div>;
  const name = c.profile.name ?? `Customer #${c.profile.id}`;

  return (
    <>
      <section className="thread">
        <header className="pane-head thread-head">
          <button className="ghost back" onClick={() => nav("/inbox")} aria-label="Back to list">←</button>
          <div className="thread-title">
            <strong>{name}</strong>
            <span className="muted small">
              <span className={`chip ${c.profile.channel}`}>{c.profile.channel}</span>{" "}
              {c.mode === "ai" ? "AI is replying" : "Human mode: AI paused"}
              {c.usage && c.usage.calls > 0 && (
                <span title={`${c.usage.replies} AI replies · ${tok(c.usage.input + c.usage.cache_read + c.usage.cache_write)} tokens read · ${tok(c.usage.output)} written`}>
                  {" "}· chat cost {usd(c.usage.cost_usd)}
                </span>
              )}
            </span>
          </div>
          <div className="row-actions">
            {c.mode === "ai"
              ? <button className="ghost" onClick={() => setMode("human")}>Take over</button>
              : <button className="primary small" onClick={() => setMode("ai")}>Hand back to AI</button>}
            <button className="ghost" onClick={() => setMode(c.mode, c.status === "closed" ? "open" : "closed")}>
              {c.status === "closed" ? "Reopen" : "Close"}
            </button>
            <button className="ghost info-btn" onClick={() => setShowInfo((v) => !v)}>Info</button>
          </div>
        </header>
        {c.status === "needs_human" && (
          <div className="banner warn">Handed over: {c.handover_reason ?? "customer needs a human"}</div>
        )}
        <div className="messages">
          {c.messages.map((m) => <Bubble key={m.id} m={m} />)}
          <div ref={endRef} />
        </div>
        <form className="composer" onSubmit={send}>
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={1}
            placeholder={c.mode === "ai" ? "Type to reply as a human (this pauses the AI)…" : "Reply to the customer…"}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(e); } }} />
          <button className="primary" disabled={sending || !text.trim()}>Send</button>
        </form>
      </section>
      <CustomerPanel c={c} open={showInfo} onClose={() => setShowInfo(false)} onSaved={refresh} />
    </>
  );
}

function Bubble({ m }: { m: Msg }) {
  const [open, setOpen] = useState(false);
  const [trace, setTrace] = useState(false);
  const r = m.meta?.retrieval;
  const tools: any[] = m.meta?.tools ?? [];
  return (
    <div className={`bubble-row ${m.role}`}>
      <div className={`bubble ${m.role}`}>
        {m.role !== "customer" && <span className="who">{m.role === "bot" ? "AI" : m.meta?.source === "business_suite" ? "Agent (Business Suite)" : "Agent"}</span>}
        {m.image && <a href={media(m.image)} target="_blank" rel="noreferrer"><img src={media(m.image)} alt="Customer photo" /></a>}
        {m.text && <p>{m.text}</p>}
        {!!m.images?.length && (
          <div className="photo-strip">
            {m.images.map((src) => <a key={src} href={media(src)} target="_blank" rel="noreferrer"><img src={media(src)} alt="Product photo sent" loading="lazy" /></a>)}
          </div>
        )}
        {m.role === "bot" && <UsageLine u={m.meta?.usage} />}
        <span className="time">{new Date(m.created_at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}</span>
        {(r?.image_matches?.length > 0 || tools.length > 0 || m.meta?.llm_ms != null) && (
          <button className="link small" onClick={() => setOpen((v) => !v)}>{open ? "hide details" : "details"}</button>
        )}
        {open && (
          <div className="details">
            {r?.image_matches?.map((im: any) => (
              <div key={im.sku}>Image match {im.sku}: {im.score.toFixed(2)}{r.confident_sku === im.sku ? " ✓" : ""}</div>
            ))}
            {r?.text_hits && <div>Context: {r.text_hits.map((h: any) => h.id).join(", ")}</div>}
            {tools.map((t, i) => <div key={i}>Tool {t.name} {t.ok ? "✓" : `✗ ${t.error}`}</div>)}
            {m.meta?.llm_ms != null && (
              <div>AI {m.meta.llm_ms} ms · retrieval {m.meta.retrieval_ms} ms · {m.meta.model}</div>
            )}
            {m.role === "bot" && <button className="link small" onClick={() => setTrace(true)}>Full breakdown (every step)</button>}
          </div>
        )}
      </div>
      {trace && <TraceModal id={m.id} onClose={() => setTrace(false)} />}
    </div>
  );
}

function TraceModal({ id, onClose }: { id: number; onClose: () => void }) {
  const [t, setT] = useState<TraceData | null>(null);
  const [err, setErr] = useState("");
  const [rate, setRate] = useState(122);
  useEffect(() => {
    api<TraceData>(`/api/admin/traces/${id}`).then(setT).catch((e) => setErr(e instanceof Error ? e.message : String(e)));
    api<{ usd_bdt: number }>("/api/admin/settings/llm").then((s) => setRate(s.usd_bdt)).catch(() => undefined);
  }, [id]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="Reply breakdown" onClick={(e) => e.stopPropagation()}>
        <header className="lab-panel-head"><h2>Breakdown</h2><button className="ghost small" onClick={onClose} aria-label="Close">✕</button></header>
        {err ? <p className="error small">{err}</p> : t ? <TraceView trace={t} rate={rate} /> : <p className="muted small">Loading…</p>}
      </div>
    </div>
  );
}

function CustomerPanel({ c, open, onClose, onSaved }: { c: ConvDetail; open: boolean; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState(c.profile);
  const [note, setNote] = useState("");
  const [hours, setHours] = useState(24);
  const [saved, setSaved] = useState("");
  useEffect(() => { setForm(c.profile); }, [c.profile.id]); // eslint-disable-line react-hooks/exhaustive-deps

  async function save(e: FormEvent) {
    e.preventDefault();
    await patch(`/api/admin/customers/${c.profile.id}`, {
      name: form.name ?? undefined, phone: form.phone ?? undefined, address: form.address ?? undefined,
      district: form.district ?? undefined, notes: form.notes ?? undefined,
    });
    setSaved("Saved");
    onSaved();
    setTimeout(() => setSaved(""), 1500);
  }

  async function addFollowUp(e: FormEvent) {
    e.preventDefault();
    if (!note.trim()) return;
    await post("/api/admin/followups", { customer_id: c.profile.id, note, due_in_hours: hours });
    setNote("");
    setSaved("Follow-up added");
    setTimeout(() => setSaved(""), 1500);
  }

  const field = (k: "name" | "phone" | "address" | "district" | "notes", label: string, area = false) => (
    <label>
      {label}
      {area
        ? <textarea rows={2} value={form[k] ?? ""} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />
        : <input value={form[k] ?? ""} onChange={(e) => setForm({ ...form, [k]: e.target.value })} />}
    </label>
  );

  return (
    <aside className={`side-panel ${open ? "open" : ""}`}>
      <header className="pane-head">
        <h2>Customer</h2>
        <button className="ghost close-panel" onClick={onClose}>✕</button>
      </header>
      <form className="stack" onSubmit={save}>
        {field("name", "Name")}
        {field("phone", "Phone")}
        {field("address", "Address", true)}
        {field("district", "District")}
        {field("notes", "Notes", true)}
        <button className="primary small">Save profile</button>
        {saved && <span className="ok small">{saved}</span>}
      </form>
      <h3>Orders</h3>
      {!c.orders.length && <p className="muted small">No orders yet.</p>}
      {c.orders.map((o) => (
        <div key={o.id} className="mini-order">
          <div><strong>{o.code}</strong> <span className={`chip st-${o.status}`}>{o.status}</span></div>
          <div className="small">{o.items.map((i) => `${i.qty}× ${i.name} (${i.variant ?? i.color})`).join(", ")}</div>
          <div className="small muted">{taka(o.total)} · {o.payment_method.toUpperCase()}</div>
        </div>
      ))}
      <h3>Add follow-up</h3>
      <form className="stack" onSubmit={addFollowUp}>
        <input placeholder="e.g. Call to confirm the outside-Dhaka advance" value={note} onChange={(e) => setNote(e.target.value)} />
        <label className="inline">
          Due in
          <select value={hours} onChange={(e) => setHours(Number(e.target.value))}>
            <option value={2}>2 hours</option>
            <option value={24}>1 day</option>
            <option value={72}>3 days</option>
            <option value={168}>1 week</option>
          </select>
        </label>
        <button className="ghost">Add follow-up</button>
      </form>
    </aside>
  );
}
