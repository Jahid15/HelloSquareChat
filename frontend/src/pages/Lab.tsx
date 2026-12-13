// Admin test lab. First choose which AI answers (Claude, OpenRouter models, other providers).
// One AI: a normal chat with the full breakdown beside it. Several (up to 4): type once as the
// customer and see each AI's replies side by side, each in its own column with its own chat memory.
import { FormEvent, useEffect, useRef, useState } from "react";
import { api, usd } from "../api";
import LabLane, { Lane, Outgoing } from "../lab/LabLane";
import LabSetup from "../lab/LabSetup";
import { bdtFmt, LlmSettings, loadLlm, ModelChoice } from "../lab/llm";
import { ComparePanel, TracePanel } from "../lab/Panels";
import TraceModal from "../lab/TraceModal";

type Panel = { type: "trace"; id: number } | { type: "compare"; msgId: number } | null;
interface Saved { base: string; lanes: Lane[] }

const LANES_KEY = "hsc_lab_lanes";
const newBase = () => `lab-${crypto.randomUUID().slice(0, 8)}`;
const makeLanes = (picks: ModelChoice[], base = newBase()): Saved =>
  ({ base, lanes: picks.map((choice, i) => ({ choice, sid: picks.length === 1 ? base : `${base}-${i + 1}` })) });
const SUGGESTIONS = ["earbuds er kalo ta r chobi dekhan", "ঢাকার বাইরে ডেলিভারি চার্জ কত?", "pink fan ta 2ta nibo, dhakar baire", "product pochondo na hole ferot dite parbo?"];

function savedLanes(): Saved | null {
  try {
    const s = localStorage.getItem(LANES_KEY);
    if (s) return JSON.parse(s);
    // older version: one session + one model
    const sid = localStorage.getItem("hsc_lab_session"), model = localStorage.getItem("hsc_lab_model");
    if (sid && model) return { base: sid, lanes: [{ sid, choice: JSON.parse(model) }] };
  } catch { /* ignore broken storage */ }
  return null;
}

export default function Lab() {
  const [settings, setSettings] = useState<LlmSettings | null>(null);
  const [saved, setSaved] = useState<Saved | null>(savedLanes);
  const [setup, setSetup] = useState(false);
  const [outbox, setOutbox] = useState<Outgoing[]>([]);
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [panel, setPanel] = useState<Panel>(null);
  const [modal, setModal] = useState<number | null>(null);
  const [costs, setCosts] = useState<Record<string, { cost: number; replies: number }>>({});
  const [gap, setGap] = useState<number | null>(null);
  const [gapMsg, setGapMsg] = useState("");
  const [error, setError] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const rate = settings?.usd_bdt ?? 126;
  const lanes = saved?.lanes ?? [];
  const multi = lanes.length > 1;

  useEffect(() => {
    loadLlm().then((s) => { setSettings(s); setGap(s.reply_wait?.quiet ?? 4); }).catch((e) => setError(String(e)));
  }, []);
  useEffect(() => { if (saved) localStorage.setItem(LANES_KEY, JSON.stringify(saved)); }, [saved]);
  const showSetup = setup || !saved || lanes.length === 0;

  function start(picks: ModelChoice[], s: LlmSettings) {
    setSettings(s);
    setSaved(makeLanes(picks));
    setOutbox([]); setCosts({}); setPanel(null); setModal(null); setSetup(false);
  }
  function newChat() {
    if (!saved) return;
    setSaved(makeLanes(saved.lanes.map((l) => l.choice)));
    setOutbox([]); setCosts({}); setPanel(null); setModal(null);
  }

  function send(e?: FormEvent, preset?: string) {
    e?.preventDefault();
    const body = preset ?? text;
    if (!body.trim() && !file) return;
    // typed once, sent to every column; each column posts it to its own chat
    setOutbox((o) => [...o, { id: Date.now() + Math.random(), text: body, file, preview: file ? URL.createObjectURL(file) : null }]);
    setText(""); setFile(null);
    if (fileRef.current) fileRef.current.value = "";
  }

  async function saveGap() {
    if (gap === null || gap === settings?.reply_wait?.quiet) return;
    try {
      const w = await api<{ quiet: number; max: number }>("/api/admin/settings/reply-wait", { method: "PUT", body: JSON.stringify({ quiet: gap }) });
      setSettings((s) => s && { ...s, reply_wait: w });
      setGapMsg(`Saved: messages within ${w.quiet} s get one reply (for all customers)`);
    } catch (err) {
      setGapMsg(err instanceof Error ? err.message : String(err));
    }
  }

  const total = Object.values(costs).reduce((a, c) => ({ cost: a.cost + c.cost, replies: a.replies + c.replies }), { cost: 0, replies: 0 });
  const onTrace = (id: number, auto: boolean) => {
    if (multi) { if (!auto) setModal(id); return; }               // columns: open on click, in a popup
    setPanel((p) => (auto && p?.type === "compare" ? p : { type: "trace", id }));
  };

  if (showSetup) {
    return (
      <div className="lab-page setup-mode">
        {settings
          ? <LabSetup settings={settings} initial={lanes.length ? lanes.map((l) => l.choice) : [{ ...settings.chat }]}
              onStart={start} onCancel={saved && lanes.length ? () => setSetup(false) : undefined} />
          : <p className="muted small lab-setup">{error || "Loading…"}</p>}
      </div>
    );
  }

  return (
    <div className={`lab-page ${panel && !multi ? "with-panel" : ""}`}>
      <section className="lab-chat">
        <header className="lab-head">
          <div>
            <h1>Test lab</h1>
            <p className="muted small">
              {total.replies > 0
                ? <>This test: <strong>{usd(total.cost)}</strong> {bdtFmt(total.cost, rate)} · {total.replies} {total.replies === 1 ? "reply" : "replies"}{multi ? ` from ${lanes.length} AIs` : ""}</>
                : multi ? "Type once as the customer: every AI answers in its own column." : "Chat as a customer. Every reply has a full breakdown."}
            </p>
          </div>
          <div className="row-actions">
            <button className="ghost small" onClick={() => setSetup(true)}>Change AI</button>
            <button className="ghost small" onClick={newChat}>New chat</button>
          </div>
        </header>
        <div className="lab-model">
          <span className="small muted">{multi ? "Comparing" : "Answering"}:</span>
          {lanes.map((l) => (
            <span key={l.sid} className={`chip ${l.choice.provider === "openrouter" ? "or" : "lab"}`}>
              {l.choice.model}{l.choice.provider === "anthropic" ? ` · ${l.choice.effort}` : ""}
            </span>
          ))}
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

        {outbox.length === 0 && total.replies === 0 && (
          <div className="welcome lab-welcome">
            <p>Try a question{multi ? ": all AIs get it at the same time" : ""}. Click <strong>Breakdown</strong> on any reply to see every step.</p>
            <div className="suggestions">{SUGGESTIONS.map((s) => <button key={s} className="pill" onClick={() => send(undefined, s)}>{s}</button>)}</div>
          </div>
        )}
        <div className={`lab-lanes n${lanes.length}`}>
          {lanes.map((l) => (
            <LabLane key={l.sid} lane={l} outbox={outbox} multi={multi} rate={rate}
              selected={multi ? modal : panel?.type === "trace" ? panel.id : null}
              onTrace={onTrace} onCompare={multi ? undefined : (id) => setPanel({ type: "compare", msgId: id })}
              onUsage={(sid, cost, replies) => setCosts((c) => (c[sid]?.cost === cost && c[sid]?.replies === replies ? c : { ...c, [sid]: { cost, replies } }))} />
          ))}
        </div>
        {error && <p className="error small">{error}</p>}
        <form className="chat-input" onSubmit={send}>
          <button type="button" className="ghost icon" title="Send a photo" onClick={() => fileRef.current?.click()}>📷</button>
          <input ref={fileRef} type="file" accept="image/*" hidden onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <div className="input-wrap">
            {file && <span className="file-chip">{file.name} <button type="button" onClick={() => setFile(null)}>✕</button></span>}
            <input value={text} onChange={(e) => setText(e.target.value)} placeholder={multi ? `Type as a customer (goes to all ${lanes.length} AIs)…` : "Type as a customer…"} aria-label="Message" />
          </div>
          <button className="primary" disabled={!text.trim() && !file}>Send</button>
        </form>
      </section>

      {panel && !multi && (
        <aside className="lab-panel">
          <header className="lab-panel-head">
            <h2>{panel.type === "trace" ? "Breakdown" : "Compare models"}</h2>
            <button className="ghost small" onClick={() => setPanel(null)} aria-label="Close panel">✕</button>
          </header>
          {panel.type === "trace" && <TracePanel id={panel.id} rate={rate} />}
          {panel.type === "compare" && settings && (
            <ComparePanel key={panel.msgId} msgId={panel.msgId} settings={settings} first={lanes[0].choice} rate={rate} />
          )}
        </aside>
      )}
      {modal !== null && <TraceModal id={modal} onClose={() => setModal(null)} />}
    </div>
  );
}
