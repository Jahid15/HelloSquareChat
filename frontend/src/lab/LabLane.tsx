// One AI in the Test lab: its own chat (session), replies, typing indicator, time and cost.
// The page hands every customer message to all lanes; each lane posts it to its own session.
import { useEffect, useRef, useState } from "react";
import { api, media, Msg, tok, usd } from "../api";
import UsageLine from "../UsageLine";
import TimeStrip from "./TimeStrip";
import { bdtFmt, ModelChoice } from "./llm";

export interface LabMsg extends Msg { has_trace?: boolean }
export interface LaneHistory { messages: LabMsg[]; conversation_id: number | null; mode?: string; typing?: boolean;
  usage: { calls: number; replies: number; cost_usd: number; input: number; cache_read: number; cache_write: number; output: number } | null }
export interface Lane { choice: ModelChoice; sid: string }
/** A customer message typed once and sent to every lane. */
export interface Outgoing { id: number; text: string; file: File | null; preview: string | null }

const replySeconds = (m: LabMsg) => ((m.meta?.llm_ms ?? 0) + (m.meta?.retrieval_ms ?? 0)) / 1000;

export default function LabLane({ lane, outbox, multi, rate, selected, onTrace, onCompare, onUsage }: {
  lane: Lane; outbox: Outgoing[]; multi: boolean; rate: number; selected: number | null;
  onTrace: (id: number, auto: boolean) => void; onCompare?: (customerMsgId: number) => void;
  onUsage: (sid: string, cost: number, replies: number) => void;
}) {
  const [hist, setHist] = useState<LaneHistory | null>(null);
  const [pending, setPending] = useState<LabMsg[]>([]);
  const [inflight, setInflight] = useState(0);
  const [error, setError] = useState("");
  const posted = useRef(new Set<number>());
  const lastBot = useRef<number | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  async function load(done?: number) {
    const h = await api<LaneHistory>(`/api/admin/lab/${lane.sid}`);
    const bots = h.messages.filter((m) => m.role === "bot");
    const newest = bots.length ? bots[bots.length - 1] : null;
    if (lastBot.current !== null && newest && newest.id > lastBot.current && newest.has_trace) onTrace(newest.id, true);
    lastBot.current = newest?.id ?? 0;
    setHist(h);
    onUsage(lane.sid, h.usage?.cost_usd ?? 0, h.usage?.replies ?? 0);
    if (done) setPending((p) => p.filter((m) => m.id !== done));
  }

  useEffect(() => { load().catch((e) => setError(String(e))); }, [lane.sid]); // eslint-disable-line react-hooks/exhaustive-deps
  const typing = !!hist?.typing;
  const live = inflight > 0 || typing;
  useEffect(() => {
    if (!live) return;
    const t = setInterval(() => load().catch(() => {}), 800);
    return () => clearInterval(t);
  }, [lane.sid, live]); // eslint-disable-line react-hooks/exhaustive-deps

  // Send new customer messages to this lane's session (each lane = its own chat with its own model).
  useEffect(() => {
    for (const o of outbox) {
      if (posted.current.has(o.id)) continue;
      posted.current.add(o.id);
      const tmp = -o.id;
      setPending((p) => [...p, { id: tmp, role: "customer", text: o.text, image: o.preview, meta: {}, created_at: new Date().toISOString() }]);
      const fd = new FormData();
      fd.append("session_id", lane.sid);
      fd.append("text", o.text);
      fd.append("provider", lane.choice.provider);
      fd.append("model", lane.choice.model);
      fd.append("effort", lane.choice.effort);
      fd.append("wait", "false");
      if (o.file) fd.append("image", o.file);
      setInflight((n) => n + 1);
      setError("");
      api("/api/admin/lab/chat", { method: "POST", body: fd })
        .then(() => load(tmp))
        .catch((e) => { setError(e instanceof Error ? e.message : String(e)); setPending((p) => p.filter((m) => m.id !== tmp)); })
        .finally(() => setInflight((n) => n - 1));
    }
  }, [outbox]); // eslint-disable-line react-hooks/exhaustive-deps

  const msgs = [...(hist?.messages ?? []), ...pending];
  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [msgs.length, typing]);
  const bots = msgs.filter((m) => m.role === "bot" && m.meta?.llm_ms != null);
  const avg = bots.length ? bots.reduce((a, m) => a + replySeconds(m), 0) / bots.length : 0;
  const u = hist?.usage;
  const customerBefore = (i: number) => [...msgs.slice(0, i)].reverse().find((m) => m.role === "customer");

  return (
    <section className={`lab-lane ${multi ? "multi" : ""}`}>
      {multi && (
        <header className="lab-lane-head">
          <strong title={lane.choice.provider === "openrouter" ? "via OpenRouter" : lane.choice.provider}>{lane.choice.model}</strong>
          <span className="muted small">
            {lane.choice.provider === "anthropic" ? `Claude · effort ${lane.choice.effort}` : lane.choice.provider === "openrouter" ? "OpenRouter" : lane.choice.provider}
          </span>
          <span className="lane-stats small">
            {u && u.replies > 0
              ? <>{usd(u.cost_usd)} {bdtFmt(u.cost_usd, rate)} · {u.replies} {u.replies === 1 ? "reply" : "replies"} · avg {avg.toFixed(1)} s · {tok(u.input + u.cache_read + u.cache_write)} in</>
              : "no replies yet"}
          </span>
        </header>
      )}
      {hist?.mode === "human" && (
        <div className="banner warn small">This AI failed and the chat was handed to a human, so it stays silent now. See the error below; start a new chat to try again.</div>
      )}
      <div className="lab-messages">
        {msgs.map((m, i) => {
          const q = m.role === "bot" ? customerBefore(i) : undefined;
          return (
            <div key={m.id} className={`bubble-row ${m.role}`}>
              <div className={`bubble ${m.role} ${selected === m.id ? "selected" : ""}`}>
                {m.role === "bot" && !multi && <span className="who">{m.meta?.model ?? "AI"}</span>}
                {m.role === "bot" && <TimeStrip t={m.meta?.timing} tokensIn={m.meta?.usage?.context} />}
                {m.image && <img src={m.image.startsWith("blob:") ? m.image : media(m.image)} alt="Sent photo" />}
                {m.text && <p>{m.text}</p>}
                {!!m.images?.length && <div className="photo-strip">{m.images.map((src) => <img key={src} src={media(src)} alt="Product photo" />)}</div>}
                {m.role === "bot" && m.meta?.error && <span className="error small">AI error: {m.meta.error}</span>}
                {m.role === "bot" && (m.meta?.answers?.length ?? 0) > 1 && (
                  <span className="batch-note small">Answered {m.meta.answers.length} messages together{m.meta.redone ? " · first draft thrown away (a message came while it was being written)" : ""}</span>
                )}
                {m.role === "bot" && !m.meta?.timing && m.meta?.llm_ms != null && <span className="usage-line">⏱ {replySeconds(m).toFixed(1)} s to write</span>}
                {m.role === "bot" && <UsageLine u={m.meta?.usage} />}
                {m.role === "bot" && (
                  <div className="bubble-actions">
                    {m.has_trace
                      ? <button className={`link small ${selected === m.id ? "active" : ""}`} onClick={() => onTrace(m.id, false)}>Breakdown</button>
                      : <span className="muted small">no breakdown</span>}
                    {onCompare && q && q.id > 0 && <button className="link small" onClick={() => onCompare(q.id)}>Compare models</button>}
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
    </section>
  );
}
