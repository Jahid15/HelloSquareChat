// Admin test lab: chat like a customer, pick the model per message, open the full breakdown of
// any reply, and re-run a customer message on several models side by side.
import { FormEvent, useEffect, useRef, useState } from "react";
import { api, media, Msg, tok, usd } from "../api";
import UsageLine from "../UsageLine";
import { bdtFmt, choiceKey, LlmSettings, loadLlm, ModelChoice, modelOptions } from "../lab/llm";
import ModelPicker from "../lab/ModelPicker";
import TraceView, { TraceData } from "../lab/TraceView";

interface LabMsg extends Msg { has_trace?: boolean }
interface History { messages: LabMsg[]; conversation_id: number | null; mode?: string; typing?: boolean;
  usage: { calls: number; replies: number; cost_usd: number; input: number; cache_read: number; cache_write: number; output: number } | null }
interface CompareResult { config: ModelChoice & { label?: string }; reply: string; images: string[]; error: string | null;
  usage: { cost_usd: number; input: number; cache_read: number; cache_write: number; output: number; calls: number }; trace: TraceData | null }
type Panel = { type: "trace"; id: number } | { type: "compare"; msgId: number } | null;

const SESSION_KEY = "gg_lab_session";
const MODEL_KEY = "gg_lab_model";
const newSession = () => `lab-${crypto.randomUUID().slice(0, 8)}`;
const SUGGESTIONS = ["earbuds er kalo ta r chobi dekhan", "ঢাকার বাইরে ডেলিভারি চার্জ কত?", "pink fan ta 2ta nibo, dhakar baire", "product pochondo na hole ferot dite parbo?"];

export default function Lab() {
  const [sid, setSid] = useState(() => localStorage.getItem(SESSION_KEY) ?? newSession());
  const [settings, setSettings] = useState<LlmSettings | null>(null);
  const [choice, setChoice] = useState<ModelChoice | null>(null);
  const [hist, setHist] = useState<History | null>(null);
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [pending, setPending] = useState<LabMsg[]>([]); // sent, not yet saved by the server
  const [inflight, setInflight] = useState(0);
  const [error, setError] = useState("");
  const [panel, setPanel] = useState<Panel>(null);
  const [gap, setGap] = useState<number | null>(null);   // seconds between 2 messages that count as one
  const [gapMsg, setGapMsg] = useState("");
  const lastBot = useRef<number | null>(null); // newest reply id seen; a newer one opens its breakdown
  const endRef = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const rate = settings?.usd_bdt ?? 126;

  useEffect(() => { localStorage.setItem(SESSION_KEY, sid); }, [sid]);
  useEffect(() => {
    loadLlm().then((s) => {
      setSettings(s);
      setGap(s.reply_wait?.quiet ?? 4);
      const saved = localStorage.getItem(MODEL_KEY);
      const opts = modelOptions(s);
      const parsed: ModelChoice | null = saved ? JSON.parse(saved) : null;
      setChoice(parsed && opts.some((o) => choiceKey(o) === choiceKey(parsed)) ? parsed : { ...s.chat });
    }).catch((e) => setError(String(e)));
  }, []);
  useEffect(() => { if (choice) localStorage.setItem(MODEL_KEY, JSON.stringify(choice)); }, [choice]);

  async function load(done?: number) {
    const h = await api<History>(`/api/admin/lab/${sid}`);
    const bots = h.messages.filter((m) => m.role === "bot");
    const newest = bots.length ? bots[bots.length - 1] : null;
    if (lastBot.current !== null && newest && newest.id > lastBot.current && newest.has_trace) {
      setPanel((p) => (p?.type === "compare" ? p : { type: "trace", id: newest.id }));
    }
    lastBot.current = newest?.id ?? 0;
    setHist(h);
    if (done) setPending((p) => p.filter((m) => m.id !== done));
  }
  const typing = !!hist?.typing;
  const live = inflight > 0 || typing;
  useEffect(() => { lastBot.current = null; setPending([]); load().catch(() => {}); }, [sid]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!live) return;
    const t = setInterval(() => load().catch(() => {}), 800);
    return () => clearInterval(t);
  }, [sid, live]); // eslint-disable-line react-hooks/exhaustive-deps

  async function send(e?: FormEvent, preset?: string) {
    e?.preventDefault();
    const body = preset ?? text;
    if ((!body.trim() && !file) || !choice) return;
    const fd = new FormData();
    fd.append("session_id", sid);
    fd.append("text", body);
    fd.append("provider", choice.provider);
    fd.append("model", choice.model);
    fd.append("effort", choice.effort);
    if (file) fd.append("image", file);
    fd.append("wait", "false"); // send as fast as you like: the server answers the whole burst once you pause
    const tmp = -Date.now() - Math.random();
    setPending((p) => [...p, { id: tmp, role: "customer", text: body,
      image: file ? URL.createObjectURL(file) : null, meta: {}, created_at: new Date().toISOString() }]);
    setText(""); setFile(null);
    if (fileRef.current) fileRef.current.value = "";
    setInflight((n) => n + 1); setError("");
    try {
      await api("/api/admin/lab/chat", { method: "POST", body: fd });
      await load(tmp);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send");
      setPending((p) => p.filter((m) => m.id !== tmp));
    } finally {
      setInflight((n) => n - 1);
    }
  }

  async function saveGap() {
    if (gap === null || gap === settings?.reply_wait?.quiet) return;
    try {
      const w = await api<{ quiet: number; max: number }>("/api/admin/settings/reply-wait", { method: "PUT", body: JSON.stringify({ quiet: gap }) });
      setSettings((s) => s && { ...s, reply_wait: w });
      setGapMsg(`Saved: messages within ${w.quiet} s get one reply (for all customers)`);
    } catch (e) {
      setGapMsg(e instanceof Error ? e.message : String(e));
    }
  }

  function newChat() {
    setSid(newSession());
    setPanel(null);
  }

  const msgs = [...(hist?.messages ?? []), ...pending];
  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [msgs.length, typing]);
  const customerBefore = (botIndex: number) => [...msgs.slice(0, botIndex)].reverse().find((m) => m.role === "customer");
  const u = hist?.usage;

  return (
    <div className={`lab ${panel ? "with-panel" : ""}`}>
      <section className="lab-chat">
        <header className="lab-head">
          <div>
            <h1>Test lab</h1>
            <p className="muted small">
              {u && u.calls > 0
                ? <>This session: <strong>{usd(u.cost_usd)}</strong> {bdtFmt(u.cost_usd, rate)} · {u.replies} {u.replies === 1 ? "reply" : "replies"} · {tok(u.input + u.cache_read + u.cache_write)} in · {tok(u.output)} out</>
                : "Chat as a customer. Every reply has a full breakdown."}
            </p>
          </div>
          <button className="ghost small" onClick={newChat}>New chat</button>
        </header>
        <div className="lab-model">
          <span className="small muted">Model for the next message</span>
          {settings && choice ? <ModelPicker settings={settings} value={choice} onChange={setChoice} /> : <span className="muted small">Loading…</span>}
          {settings && choice && choiceKey(choice) !== choiceKey(settings.chat) && (
            <span className="small muted">Customers get {settings.chat.model} (change in Settings)</span>
          )}
          {gap !== null && (
            <label className="gap-field small" title="If the customer sends the next message within this many seconds, all of them get one reply">
              Messages within
              <input type="number" min={0} max={30} step={0.5} value={gap} aria-label="Seconds between messages"
                onChange={(e) => { setGap(Number(e.target.value)); setGapMsg(""); }} onBlur={saveGap}
                onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); saveGap(); } }} />
              s = one reply
            </label>
          )}
          {gapMsg && <span className="small muted">{gapMsg}</span>}
        </div>
        {hist?.mode === "human" && <div className="banner warn">This test chat is in human mode (handed over), so the AI stays silent. Start a new chat.</div>}

        <div className="lab-messages">
          {msgs.length === 0 && (
            <div className="welcome">
              <p>Try a question. Afterwards click <strong>Breakdown</strong> on the reply to see every step.</p>
              <div className="suggestions">{SUGGESTIONS.map((s) => <button key={s} className="pill" onClick={() => send(undefined, s)}>{s}</button>)}</div>
            </div>
          )}
          {msgs.map((m, i) => {
            const selected = panel?.type === "trace" && panel.id === m.id;
            const q = m.role === "bot" ? customerBefore(i) : undefined;
            return (
              <div key={m.id} className={`bubble-row ${m.role}`}>
                <div className={`bubble ${m.role} ${selected ? "selected" : ""}`}>
                  {m.role === "bot" && <span className="who">{m.meta?.model ?? "AI"}</span>}
                  {m.image && <img src={m.image.startsWith("blob:") ? m.image : media(m.image)} alt="Sent photo" />}
                  {m.text && <p>{m.text}</p>}
                  {!!m.images?.length && <div className="photo-strip">{m.images.map((src) => <img key={src} src={media(src)} alt="Product photo" />)}</div>}
                  {m.role === "bot" && (m.meta?.answers?.length ?? 0) > 1 && (
                    <span className="batch-note small">Answered {m.meta.answers.length} messages together (customer sent them quickly){m.meta.redone ? ` · first draft thrown away: a message came while it was being written` : ""}</span>
                  )}
                  {m.role === "bot" && <UsageLine u={m.meta?.usage} />}
                  {m.role === "bot" && (
                    <div className="bubble-actions">
                      {m.has_trace
                        ? <button className={`link small ${selected ? "active" : ""}`} onClick={() => setPanel({ type: "trace", id: m.id })}>Breakdown</button>
                        : <span className="muted small">no breakdown</span>}
                      {q && q.id > 0 && <button className="link small" onClick={() => setPanel({ type: "compare", msgId: q.id })}>Compare models</button>}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
          {typing && <div className="bubble-row bot"><div className="bubble bot typing" title="Waiting for the customer to finish typing, then answering everything together"><span /><span /><span /></div></div>}
          {error && <p className="error small">{error}</p>}
          <div ref={endRef} />
        </div>
        <form className="chat-input" onSubmit={send}>
          <button type="button" className="ghost icon" title="Send a photo" onClick={() => fileRef.current?.click()}>📷</button>
          <input ref={fileRef} type="file" accept="image/*" hidden onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <div className="input-wrap">
            {file && <span className="file-chip">{file.name} <button type="button" onClick={() => setFile(null)}>✕</button></span>}
            <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Type as a customer…" aria-label="Message" />
          </div>
          <button className="primary" disabled={!text.trim() && !file}>Send</button>
        </form>
      </section>

      {panel && (
        <aside className="lab-panel">
          <header className="lab-panel-head">
            <h2>{panel.type === "trace" ? "Breakdown" : "Compare models"}</h2>
            <button className="ghost small" onClick={() => setPanel(null)} aria-label="Close panel">✕</button>
          </header>
          {panel.type === "trace" && <TracePanel id={panel.id} rate={rate} />}
          {panel.type === "compare" && settings && choice && (
            <ComparePanel key={panel.msgId} msgId={panel.msgId} settings={settings} first={choice} rate={rate} />
          )}
        </aside>
      )}
    </div>
  );
}

function TracePanel({ id, rate }: { id: number; rate: number }) {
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

function ComparePanel({ msgId, settings, first, rate }: { msgId: number; settings: LlmSettings; first: ModelChoice; rate: number }) {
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
