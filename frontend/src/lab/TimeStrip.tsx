// Where the time of one reply went, shown on top of each AI reply in the test lab:
// system wait → question to vector → search → each AI call → tools → other, as text and as a bar.
export interface Timing {
  wait_ms: number; queue_ms: number; redo_ms: number; vector_ms: number; search_ms: number;
  ai_ms: number[]; tools_ms: number; other_ms: number; work_ms: number; total_ms: number; history: number | null;
}

const fmt = (ms: number) => (ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);

export default function TimeStrip({ t, tokensIn }: { t?: Timing | null; tokensIn?: number }) {
  if (!t) return null;
  const ai = t.ai_ms.reduce((a, b) => a + b, 0);
  const parts: { key: string; label: string; ms: number; tip: string }[] = [
    { key: "wait", label: "waited", ms: t.wait_ms, tip: "System delay: waiting for the customer to finish typing before answering" },
    { key: "queue", label: "queue", ms: t.queue_ms, tip: "Waiting for a free reply slot (other customers' replies were being written)" },
    { key: "vector", label: "vector", ms: t.vector_ms, tip: "Turning the customer's text / photo into a vector (embedding)" },
    { key: "search", label: "search", ms: t.search_ms, tip: "Searching the knowledge base (FAISS vector search + keyword matches)" },
    { key: "ai", label: t.ai_ms.length > 1 ? `AI (${t.ai_ms.length} calls: ${t.ai_ms.map(fmt).join(" + ")})` : "AI", ms: ai,
      tip: "Time the AI model took to answer (each call is one round trip to the model)" },
    { key: "tools", label: "tools", ms: t.tools_ms, tip: "Running tools: order quote, create order, product photos, handover…" },
    { key: "other", label: "other", ms: t.other_ms, tip: "Building the prompt, reading chat memory, saving to the database" },
  ];
  const shown = parts.filter((p) => p.ms > 0 || p.key === "ai" || p.key === "vector" || p.key === "search");
  const total = Math.max(t.total_ms, 1);

  return (
    <div className="time-strip" aria-label="Time breakdown of this reply">
      <div className="ts-bar" aria-hidden>
        {shown.filter((p) => p.ms > 0).map((p) => (
          <i key={p.key} className={`ts-${p.key}`} style={{ width: `${Math.max(1.5, (100 * p.ms) / total)}%` }} title={`${p.label}: ${fmt(p.ms)}`} />
        ))}
      </div>
      <div className="ts-text">
        <strong>⏱ {fmt(t.total_ms)}</strong>
        {shown.map((p) => (
          <span key={p.key} title={p.tip}><i className={`ts-dot ts-${p.key}`} />{p.label} {fmt(p.ms)}</span>
        ))}
        {t.redo_ms > 0 && <span title="Drafts thrown away because the customer kept typing (already inside the wait)">redone {fmt(t.redo_ms)}</span>}
        {t.history != null && (
          <span title="Earlier messages of this chat sent to the AI as memory, and the prompt size: bigger chats make the AI slower and dearer">
            memory {t.history} msg{t.history === 1 ? "" : "s"}{tokensIn ? ` · ${tokensIn.toLocaleString()} tokens in` : ""}
          </span>
        )}
      </div>
    </div>
  );
}
