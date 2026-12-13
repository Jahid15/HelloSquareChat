// Customer-side test chat: works like a Messenger conversation with the shop.
// Used for local testing before Meta is connected, and for the demo.
import { FormEvent, useEffect, useRef, useState } from "react";
import { api, auth, media, Msg, tok, usd } from "../api";
import UsageLine, { ReplyUsage } from "../UsageLine";

interface SessionUsage {
  total: { calls: number; replies: number; cost_usd: number; input: number; cache_read: number; cache_write: number; output: number };
  messages: Record<string, ReplyUsage>;
}

function sessionId() {
  let s = localStorage.getItem("hsc_chat_session");
  if (!s) {
    s = `web-${crypto.randomUUID().slice(0, 8)}`;
    localStorage.setItem("hsc_chat_session", s);
  }
  return s;
}

const SUGGESTIONS = ["earbuds er dam koto?", "ঢাকার বাইরে ডেলিভারি চার্জ কত?", "Does the watch support calling?", "ami fan ta order korte chai"];

export default function TestChat() {
  const [sid, setSid] = useState(sessionId);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [usage, setUsage] = useState<SessionUsage | null>(null);
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [pending, setPending] = useState<Msg[]>([]); // sent from this browser, not yet saved by the server
  const [inflight, setInflight] = useState(0);
  const [typing, setTyping] = useState(false);
  const [error, setError] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  async function load(done?: number) {
    const d = await api<{ messages: Msg[]; conversation_id?: number; typing?: boolean }>(`/api/chat/${sid}`);
    setMsgs(d.messages);
    setTyping(!!d.typing);
    if (done) setPending((p) => p.filter((m) => m.id !== done)); // same render as the saved copy: no flicker
    // Costs are admin-only: shown when you are logged in to the dashboard in this browser.
    if (auth.get() && d.conversation_id) {
      api<SessionUsage>(`/api/admin/usage/conversation/${d.conversation_id}`).then(setUsage).catch(() => setUsage(null));
    } else setUsage(null);
  }

  // While a reply is on its way, check often; otherwise every 4 s (picks up human-agent replies).
  const live = inflight > 0 || typing;
  useEffect(() => {
    load().catch(() => {});
    const t = setInterval(() => load().catch(() => {}), live ? 800 : 4000);
    return () => clearInterval(t);
  }, [sid, live]); // eslint-disable-line react-hooks/exhaustive-deps

  const shown = [...msgs, ...pending];
  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [shown.length, typing]);

  async function send(e?: FormEvent, preset?: string) {
    e?.preventDefault();
    const body = preset ?? text;
    if (!body.trim() && !file) return;
    const fd = new FormData();
    fd.append("session_id", sid);
    fd.append("text", body);
    if (file) fd.append("image", file);
    // Like Messenger: the customer can keep typing. The shop waits until they pause, then answers
    // everything they sent in one reply (the server decides; we only poll for it).
    fd.append("wait", "false");
    const tmp = -Date.now() - Math.random();
    setPending((p) => [...p, { id: tmp, role: "customer", text: body, image: file ? URL.createObjectURL(file) : null, meta: {}, created_at: new Date().toISOString() }]);
    setText("");
    setFile(null);
    if (fileRef.current) fileRef.current.value = "";
    setInflight((n) => n + 1);
    setError("");
    try {
      await api("/api/chat", { method: "POST", body: fd });
      await load(tmp);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send");
      setPending((p) => p.filter((m) => m.id !== tmp));
    } finally {
      setInflight((n) => n - 1);
    }
  }

  function newChat() {
    localStorage.removeItem("hsc_chat_session");
    setSid(sessionId());
    setMsgs([]);
    setPending([]);
    setUsage(null);
  }

  return (
    <div className="chat-page">
      <div className="chat-window">
        <header className="chat-head">
          <span className="logo">HS</span>
          <div>
            <strong>HelloSquareChat</strong>
            <small>
              {usage && usage.total.calls > 0
                ? `This chat: ${usd(usage.total.cost_usd)} · ${usage.total.replies} AI replies · ${tok(usage.total.input + usage.total.cache_read + usage.total.cache_write)} tokens in · ${tok(usage.total.output)} out`
                : "Typically replies instantly"}
            </small>
          </div>
          <button className="ghost small" onClick={newChat}>New chat</button>
        </header>
        <div className="chat-body">
          {shown.length === 0 && (
            <div className="welcome">
              <p>Assalamu alaikum! Ask about any product, send a screenshot from our page, or place an order.</p>
              <div className="suggestions">
                {SUGGESTIONS.map((s) => <button key={s} className="pill" onClick={() => send(undefined, s)}>{s}</button>)}
              </div>
            </div>
          )}
          {shown.map((m) => (
            <div key={m.id} className={`bubble-row ${m.role === "customer" ? "me" : "them"}`}>
              <div className={`bubble ${m.role === "customer" ? "me" : "them"}`}>
                {m.role === "agent" && <span className="who">Team member</span>}
                {m.image && <img src={m.image.startsWith("blob:") ? m.image : media(m.image)} alt="Sent photo" />}
                {m.text && <p>{m.text}</p>}
                {m.role === "bot" && usage && <UsageLine u={usage.messages[String(m.id)]} />}
                {!!m.images?.length && (
                  <div className="photo-strip">
                    {m.images.map((src) => <a key={src} href={media(src)} target="_blank" rel="noreferrer"><img src={media(src)} alt="Product photo" loading="lazy" /></a>)}
                  </div>
                )}
              </div>
            </div>
          ))}
          {typing && <div className="bubble-row them"><div className="bubble them typing"><span /><span /><span /></div></div>}
          {error && <p className="error small">{error}</p>}
          <div ref={endRef} />
        </div>
        <form className="chat-input" onSubmit={send}>
          <button type="button" className="ghost icon" title="Send a photo" onClick={() => fileRef.current?.click()}>📷</button>
          <input ref={fileRef} type="file" accept="image/*" hidden onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <div className="input-wrap">
            {file && <span className="file-chip">{file.name} <button type="button" onClick={() => setFile(null)}>✕</button></span>}
            <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Aa" />
          </div>
          <button className="primary" disabled={!text.trim() && !file}>Send</button>
        </form>
      </div>
    </div>
  );
}
