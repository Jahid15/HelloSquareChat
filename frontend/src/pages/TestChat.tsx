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
  let s = localStorage.getItem("gg_chat_session");
  if (!s) {
    s = `web-${crypto.randomUUID().slice(0, 8)}`;
    localStorage.setItem("gg_chat_session", s);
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
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  async function load() {
    const d = await api<{ messages: Msg[]; conversation_id?: number }>(`/api/chat/${sid}`);
    setMsgs(d.messages);
    // Costs are admin-only: shown when you are logged in to the dashboard in this browser.
    if (auth.get() && d.conversation_id) {
      api<SessionUsage>(`/api/admin/usage/conversation/${d.conversation_id}`).then(setUsage).catch(() => setUsage(null));
    } else setUsage(null);
  }

  useEffect(() => {
    load();
    const t = setInterval(load, 4000); // picks up human-agent replies
    return () => clearInterval(t);
  }, [sid]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [msgs.length, busy]);

  async function send(e?: FormEvent, preset?: string) {
    e?.preventDefault();
    const body = preset ?? text;
    if (!body.trim() && !file) return;
    const fd = new FormData();
    fd.append("session_id", sid);
    fd.append("text", body);
    if (file) fd.append("image", file);
    setMsgs((m) => [...m, { id: -Date.now(), role: "customer", text: body, image: file ? URL.createObjectURL(file) : null, meta: {}, created_at: new Date().toISOString() }]);
    setText("");
    setFile(null);
    if (fileRef.current) fileRef.current.value = "";
    setBusy(true);
    setError("");
    try {
      await api("/api/chat", { method: "POST", body: fd });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send");
    } finally {
      setBusy(false);
      load();
    }
  }

  function newChat() {
    localStorage.removeItem("gg_chat_session");
    setSid(sessionId());
    setMsgs([]);
    setUsage(null);
  }

  return (
    <div className="chat-page">
      <div className="chat-window">
        <header className="chat-head">
          <span className="logo">GG</span>
          <div>
            <strong>Gadget Ghor BD</strong>
            <small>
              {usage && usage.total.calls > 0
                ? `This chat: ${usd(usage.total.cost_usd)} · ${usage.total.replies} AI replies · ${tok(usage.total.input + usage.total.cache_read + usage.total.cache_write)} tokens in · ${tok(usage.total.output)} out`
                : "Typically replies instantly"}
            </small>
          </div>
          <button className="ghost small" onClick={newChat}>New chat</button>
        </header>
        <div className="chat-body">
          {msgs.length === 0 && (
            <div className="welcome">
              <p>Assalamu alaikum! Ask about any product, send a screenshot from our page, or place an order.</p>
              <div className="suggestions">
                {SUGGESTIONS.map((s) => <button key={s} className="pill" onClick={() => send(undefined, s)}>{s}</button>)}
              </div>
            </div>
          )}
          {msgs.map((m) => (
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
          {busy && <div className="bubble-row them"><div className="bubble them typing"><span /><span /><span /></div></div>}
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
          <button className="primary" disabled={busy || (!text.trim() && !file)}>Send</button>
        </form>
      </div>
    </div>
  );
}
