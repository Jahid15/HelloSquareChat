// Full breakdown of one reply: every step from the customer's words to the reply that was sent,
// with timings, tokens and cost. Each step opens to show its details.
import { ReactNode, useState } from "react";
import { media, tok, usd } from "../api";
import { bdtFmt } from "./llm";
import TimeStrip, { Timing } from "./TimeStrip";

export interface Step {
  kind: "input" | "embed" | "search" | "decision" | "prompt" | "llm" | "tool" | "output";
  title: string; summary: string; at_ms: number; ms: number | null; data: Record<string, any>;
}
export interface TraceData {
  steps: Step[];
  totals: { total_ms: number; retrieval_ms: number; llm_ms: number; tools_ms: number; llm_calls: number;
    cost_usd: number; input: number; cache_read: number; cache_write: number; output: number; model: string;
    timing?: Timing };
}

const KIND_LABEL: Record<Step["kind"], string> = {
  input: "Input", embed: "Vector", search: "Search", decision: "Decision", prompt: "Prompt",
  llm: "AI call", tool: "Tool", output: "Output",
};

const secs = (ms?: number | null) => (ms == null ? "" : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(2)} s`);

export default function TraceView({ trace, rate }: { trace: TraceData; rate: number }) {
  const t = trace.totals;
  const [open, setOpen] = useState<Set<number>>(() => new Set());
  const all = open.size === trace.steps.length;
  const toggle = (i: number) => setOpen((s) => { const n = new Set(s); if (n.has(i)) n.delete(i); else n.add(i); return n; });
  const total = Math.max(t.total_ms, 1);
  const prompt = t.input + t.cache_read + t.cache_write;

  return (
    <div className="trace">
      <TimeStrip t={t.timing} />
      <dl className="trace-totals">
        <div><dt>Total time</dt><dd>{secs(t.total_ms)}</dd></div>
        <div><dt>Search</dt><dd>{secs(t.retrieval_ms)}</dd></div>
        <div><dt>AI ({t.llm_calls} call{t.llm_calls === 1 ? "" : "s"})</dt><dd>{secs(t.llm_ms)}</dd></div>
        <div><dt>Tools</dt><dd>{secs(t.tools_ms)}</dd></div>
        <div><dt>Cost</dt><dd>{usd(t.cost_usd)} <span className="muted">{bdtFmt(t.cost_usd, rate)}</span></dd></div>
        <div className="span2"><dt>Tokens</dt><dd>{tok(prompt)} in{t.cache_read ? ` (${Math.round((100 * t.cache_read) / Math.max(prompt, 1))}% cached)` : ""} · {tok(t.output)} out</dd></div>
        <div className="wide"><dt>Model</dt><dd>{t.model || "—"}</dd></div>
      </dl>

      <div className="trace-tools">
        <span className="muted small">{trace.steps.length} steps · bars show when each step ran</span>
        <button className="link small" onClick={() => setOpen(all ? new Set() : new Set(trace.steps.map((_, i) => i)))}>
          {all ? "Collapse all" : "Expand all"}
        </button>
      </div>

      <ol className="steps">
        {trace.steps.map((s, i) => (
          <li key={i} className={`step k-${s.kind} ${open.has(i) ? "open" : ""}`}>
            <button className="step-head" onClick={() => toggle(i)} aria-expanded={open.has(i)}>
              <span className="step-no">{i + 1}</span>
              <span className="step-kind">{KIND_LABEL[s.kind] ?? s.kind}</span>
              <span className="step-main">
                <strong>{s.title}</strong>
                <span className="step-summary">{s.summary}</span>
              </span>
              <span className="step-time">{secs(s.ms)}</span>
              <span className="step-bar" aria-hidden>
                <i style={{ left: `${(100 * s.at_ms) / total}%`, width: `${Math.max(0.8, (100 * (s.ms ?? 0)) / total)}%` }} />
              </span>
            </button>
            {open.has(i) && <div className="step-body"><StepBody s={s} rate={rate} /></div>}
          </li>
        ))}
      </ol>
    </div>
  );
}

function Json({ v }: { v: unknown }) {
  return <pre className="code">{typeof v === "string" ? v : JSON.stringify(v, null, 2)}</pre>;
}

function Fold({ title, children, defaultOpen }: { title: string; children: ReactNode; defaultOpen?: boolean }) {
  return <details className="fold" open={defaultOpen}><summary>{title}</summary>{children}</details>;
}

function StepBody({ s, rate }: { s: Step; rate: number }) {
  const d = s.data;
  switch (s.kind) {
    case "input":
      return (
        <>
          <p className="quote">{d.text ?? <em>(no text)</em>}</p>
          {d.image && <img className="thumb" src={media(d.image)} alt="Photo the customer sent" />}
          <p className="muted small">Channel: {d.channel}</p>
        </>
      );
    case "embed":
      return (
        <>
          <p>{d.text ? <>The text <q>{d.text}</q> is turned into a list of {d.dim} numbers that captures its meaning.</> :
            <>The photo ({d.size}) is turned into a list of {d.dim} numbers that captures what it shows.</>}</p>
          <dl className="mini-kv">
            <dt>Model</dt><dd>{d.model}</dd>
            <dt>Runs on</dt><dd>{d.backend === "onnx" ? "ONNX int8 (small, for the 1 GB server)" : "PyTorch (full model)"}</dd>
            <dt>Vector</dt><dd>{d.dim} numbers, length {d.norm} (normalised)</dd>
            <dt>First 8 numbers</dt><dd className="mono">[{(d.first_values ?? []).join(", ")}, …]</dd>
          </dl>
          {d.note && <p className="muted small">{d.note}</p>}
        </>
      );
    case "search":
      if (d.passages) {
        return (
          <>
            {d.rule && <p className="muted small">{d.rule}</p>}
            <table className="mini-table">
              <thead><tr><th>Score</th><th>Chunk</th><th>Matched passage</th><th></th></tr></thead>
              <tbody>
                {d.passages.map((p: any, i: number) => (
                  <tr key={i} className={p.kept ? "kept" : ""}>
                    <td className="mono">{p.score.toFixed(3)}</td><td className="mono">{p.chunk}</td><td>{p.passage}</td>
                    <td>{p.kept ? "✓ used" : p.why ?? "skipped"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="muted small">The {d.top_k} best different chunks are kept and their full text goes to the AI.</p>
          </>
        );
      }
      if (d.nearest_photos) {
        return (
          <>
            <p>Closest product photos (cosine similarity, 1 = identical):</p>
            <div className="photo-grid">
              {d.nearest_photos.map((p: any, i: number) => (
                <figure key={i}>
                  <img src={media(`/media/${p.photo}`)} alt={p.sku} loading="lazy" />
                  <figcaption><strong>{p.score.toFixed(3)}</strong> {p.sku}{p.variant ? ` · ${p.variant}` : ""}</figcaption>
                </figure>
              ))}
            </div>
            <p className="small">Best per product: {d.products.map((p: any) => `${p.sku} ${p.score.toFixed(2)}`).join(" · ")}</p>
          </>
        );
      }
      if (d.product_words) {
        return (
          <>
            <p className="muted small">{d.rule}</p>
            <dl className="mini-kv">
              <dt>Product words</dt><dd>{Object.entries(d.product_words).map(([k, w]: any) => `${k}: "${w.join('", "')}"`).join(" · ") || "none"}</dd>
              <dt>Policy words</dt><dd>{Object.entries(d.policy_words).map(([k, w]: any) => `${k.replace("section-", "")}: "${w.join('", "')}"`).join(" · ") || "none"}</dd>
              <dt>Added to context</dt><dd>{d.added.join(", ") || "nothing new (already found by the vector search)"}</dd>
            </dl>
          </>
        );
      }
      return <Json v={d} />;
    case "decision":
      return (
        <>
          {d.rule && <p>{d.rule}</p>}
          {d.chunks && (
            <>
              {d.chunks.map((c: any) => (
                <Fold key={c.id} title={`${c.id}${c.score != null ? ` · score ${c.score.toFixed(3)}` : " · keyword / photo match"}`}>
                  <pre className="code">{c.text}</pre>
                </Fold>
              ))}
              <Fold title="Exact context text the AI receives"><pre className="code">{d.context}</pre></Fold>
            </>
          )}
          {!d.rule && !d.chunks && <p className="muted small">{s.summary}</p>}
        </>
      );
    case "prompt":
      return (
        <>
          <dl className="mini-kv">
            <dt>Model</dt><dd>{d.model}</dd>
            <dt>Settings</dt><dd className="mono">{JSON.stringify(d.params)}</dd>
            <dt>Shop context</dt><dd>{d.context_placement}</dd>
          </dl>
          <Fold title={`1. Instructions (system prompt) · ${(d.system ?? "").length.toLocaleString()} characters`}>
            <p className="muted small">Built from the knowledge base: products with prices and stock, delivery zones, tone, rules. Same for every customer, so it is served from the prompt cache.</p>
            <pre className="code">{d.system}</pre>
          </Fold>
          <Fold title={`2. Chat memory · ${d.history?.length ?? 0} earlier messages`}>
            {d.history?.length ? d.history.map((m: any, i: number) => (
              <p key={i} className={`hist ${m.role}`}><strong>{m.role === "user" ? "Customer" : "Shop"}:</strong> {m.content}</p>
            )) : <p className="muted small">First message of this chat.</p>}
          </Fold>
          <Fold title="3. Customer's message" defaultOpen>
            <p className="quote">{d.user?.text}</p>
            {d.user?.image && <p className="muted small">+ {d.user.image}</p>}
          </Fold>
          <Fold title="4. Shop context (profile + found facts)"><pre className="code">{d.context}</pre></Fold>
          <Fold title={`5. Tools the AI may call · ${d.tools?.length ?? 0}`}>
            <ul className="small">{d.tools?.map((t: any) => <li key={t.name}><strong>{t.name}</strong>: {t.description}</li>)}</ul>
          </Fold>
        </>
      );
    case "llm":
      return (
        <>
          {(d.output ?? []).map((b: any, i: number) => (
            <div key={i} className={`block b-${b.type}`}>
              <span className="block-type">{b.type === "thinking" ? "Reasoning (summary)" : b.type === "tool_use" ? `Wants tool: ${b.name}` : "Text"}</span>
              {b.type === "tool_use" ? <Json v={b.input} /> : <p>{b.text}</p>}
            </div>
          ))}
          <table className="mini-table usage">
            <tbody>
              <tr><td>Uncached input</td><td className="mono">{d.usage.input.toLocaleString()}</td>
                <td>Cache read</td><td className="mono">{d.usage.cache_read.toLocaleString()}</td></tr>
              <tr><td>Cache write</td><td className="mono">{d.usage.cache_write.toLocaleString()}</td>
                <td>Output</td><td className="mono">{d.usage.output.toLocaleString()}</td></tr>
              <tr><td>Cost</td><td colSpan={3}><strong>{usd(d.usage.cost_usd)}</strong> {bdtFmt(d.usage.cost_usd, rate)} · {d.model} · stop: {d.stop_reason}</td></tr>
            </tbody>
          </table>
          {d.price_note && <p className="muted small">{d.price_note}</p>}
          <p className="muted small">
            {d.stop_reason === "tool_use" || d.stop_reason === "tool_calls"
              ? "The AI asked for a tool. The code runs it and sends the result back in the next AI call."
              : "The AI finished: its text becomes the reply."}
          </p>
        </>
      );
    case "tool":
      return (
        <>
          <Fold title="Input from the AI" defaultOpen><Json v={d.input} /></Fold>
          {d.error ? <p className="error small">Error sent back to the AI: {d.error}</p> : <Fold title="Result sent back to the AI"><Json v={d.output} /></Fold>}
          {d.how_chosen && (
            <Fold title="How the photos were chosen" defaultOpen>
              <p className="small">{d.how_chosen.rule}</p>
              <table className="mini-table">
                <thead><tr><th>Photo</th><th>Label</th><th>For</th><th></th></tr></thead>
                <tbody>
                  {d.how_chosen.candidates.map((c: any) => (
                    <tr key={c.file} className={c.chosen ? "kept" : ""}><td className="mono">{c.file}</td><td>{c.label}</td><td>{c.for}</td><td>{c.chosen ? "✓ sent" : `not sent (max ${d.how_chosen.max})`}</td></tr>
                  ))}
                  {d.how_chosen.skipped.map((c: any) => (
                    <tr key={c.file} className="skipped"><td className="mono">{c.file}</td><td>{c.label}</td><td></td><td>skipped: {c.why}</td></tr>
                  ))}
                </tbody>
              </table>
            </Fold>
          )}
          {d.photos_sent && (
            <div className="photo-strip">{d.photos_sent.map((p: string) => <img key={p} src={media(`/media/${p}`)} alt="Photo sent" />)}</div>
          )}
        </>
      );
    case "output":
      return (
        <>
          <p className="quote">{d.text}</p>
          {d.photos?.length > 0 && <div className="photo-strip">{d.photos.map((p: string) => <img key={p} src={media(p)} alt="Photo sent" />)}</div>}
          {d.delivery && <p className="muted small">How it is delivered: {d.delivery}</p>}
          {d.handed_over && <p className="small"><strong>The chat is now waiting for a human.</strong></p>}
        </>
      );
    default:
      return <Json v={d} />;
  }
}
