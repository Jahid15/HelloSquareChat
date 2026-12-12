import { useState, type ReactNode } from "react";
import type { Answer, CheckItem, Finding, Question, Review, Scope } from "./types";
import { kbPost } from "./types";

const SEV_LABEL: Record<Finding["severity"], string> = {
  critical: "Critical", important: "Important", suggestion: "Suggestion", question: "Question",
};

function jump(field: string) {
  const el = document.getElementById(`f-${field.split(".").pop()}`);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "center" });
  el.classList.add("flash");
  setTimeout(() => el.classList.remove("flash"), 1600);
}

interface Props {
  target: Scope;
  checklist: CheckItem[];
  questions: Question[];
  answers: Answer[];
  review: Review;
  dirty: boolean;
  aiReady: boolean;
  webSearch: boolean;
  onChanged: (doc: any) => void;
  onReview: () => void;
  onClose?: () => void;
  controls?: boolean; // false: only show findings (whole-shop review on the dashboard)
}

/** Side panel: checklist gaps, the built-in question bank and the AI advisor's findings. */
export default function Advisor(p: Props) {
  const [err, setErr] = useState<string | null>(null);
  const [showAnswered, setShowAnswered] = useState(false);
  const findings = p.review.findings ?? [];
  const running = p.review.status === "running";
  const missing = p.checklist.filter((c) => c.level === "missing");
  const rec = p.checklist.filter((c) => c.level === "recommended");

  const call = async (path: string, body: object) => {
    setErr(null);
    try { p.onChanged(await kbPost(path, { ...p.target, ...body })); }
    catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };

  return (
    <aside className={`advisor ${p.controls === false ? "embedded" : ""}`} aria-label="Advisor">
      {p.controls !== false && <div className="advisor-head">
        <div>
          <strong>Advisor</strong>
          <small>Thinks like a Bangladeshi online shop owner with 10+ years of experience</small>
        </div>
        {p.onClose && <button className="ghost close-advisor" onClick={p.onClose} aria-label="Close advisor">×</button>}
      </div>}

      {err && <p className="error small">{err}</p>}

      {(missing.length > 0 || rec.length > 0) && (
        <section className="adv-block">
          <h4>Checklist <span className="count">{missing.length + rec.length}</span></h4>
          <ul className="gaps">
            {[...missing, ...rec].map((c, i) => (
              <li key={i}>
                <button className={`gap ${c.level}`} onClick={() => jump(c.field)}>
                  <span aria-hidden>{c.level === "missing" ? "!" : "•"}</span>{c.text}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {p.questions.length > 0 && (
        <section className="adv-block">
          <h4>Questions customers will ask <span className="count">{p.questions.length}</span></h4>
          {p.questions.map((q) => <QuestionCard key={q.id} q={q} onAnswer={(answer) =>
            call("/answer", { id: q.id, question: q.question, answer, field: q.field })} />)}
        </section>
      )}

      {p.answers.length > 0 && (
        <section className="adv-block">
          <button className="link small" onClick={() => setShowAnswered(!showAnswered)}>
            {showAnswered ? "Hide" : "Show"} {p.answers.length} answered question{p.answers.length > 1 ? "s" : ""}
          </button>
          {showAnswered && p.answers.map((a) => (
            <div className="answered" key={a.id}>
              <p className="small muted">{a.question}</p>
              <p className="small">{a.answer}</p>
              <button className="link small" onClick={() => call("/answer", { id: a.id, question: a.question, answer: "" })}>Change</button>
            </div>
          ))}
        </section>
      )}

      <section className="adv-block">
        <h4>AI review {findings.length > 0 && <span className="count">{findings.length}</span>}</h4>
        {p.controls !== false && !p.aiReady && <p className="small muted">The AI review needs Claude (LLM_MODE=claude and an API key).</p>}
        {p.controls !== false && p.aiReady && (
          <button className="primary small" disabled={running || p.dirty} onClick={p.onReview}
            title={p.dirty ? "Save first" : undefined}>
            {running ? <><span className="spinner" aria-hidden /> Reviewing…</> : findings.length ? "Review again" : "Ask the advisor"}
          </button>
        )}
        {p.dirty && p.aiReady && <p className="small muted">Save your changes first, then ask for a review.</p>}
        {running && <p className="small muted">Reading your data{p.webSearch ? " and checking current market practice" : ""}. This takes about a minute.</p>}
        {p.review.status === "error" && <p className="error small">Review failed: {p.review.error}</p>}
        {p.review.summary && (
          <div className="review-summary">
            {p.review.completeness != null && <span className="ready-pill">{p.review.completeness}% ready</span>}
            <p className="small">{p.review.summary}</p>
            <p className="tiny muted">{p.review.model} · {p.review.at && new Date(p.review.at).toLocaleString()}
              {p.review.usage?.cost_usd != null && ` · $${p.review.usage.cost_usd.toFixed(3)}`}
              {p.review.usage?.web_searches ? ` · ${p.review.usage.web_searches} web searches` : ""}</p>
          </div>
        )}
        {findings.map((f, i) => (
          <FindingCard key={`${f.title}-${i}`} f={f} dirty={p.dirty}
            onApply={(value) => call("/apply", { field_key: f.field_key, value })}
            onDismiss={() => call("/dismiss", { title: f.title })} />
        ))}
      </section>
    </aside>
  );
}

function QuestionCard({ q, onAnswer }: { q: Question; onAnswer: (a: string) => void }) {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  return (
    <div className="q-card">
      <p className="q-text">{q.question}</p>
      {q.why && <p className="tiny muted">{q.why}</p>}
      {q.options.length > 0 && (
        <div className="q-options">
          {q.options.map((o) => (
            <button key={o} className="pill" onClick={() => (open ? setText(o + ": ") : onAnswer(o))}>{o}</button>
          ))}
        </div>
      )}
      {open ? (
        <div className="q-answer">
          <textarea rows={2} value={text} autoFocus placeholder="Your answer. The bot will use it with customers."
            onChange={(e) => setText(e.target.value)} />
          <div className="row-actions">
            <button className="primary small" disabled={!text.trim()} onClick={() => onAnswer(text)}>Save answer</button>
            <button className="link small" onClick={() => setOpen(false)}>Cancel</button>
          </div>
        </div>
      ) : (
        <button className="link small" onClick={() => setOpen(true)}>Write an answer</button>
      )}
    </div>
  );
}

function FindingCard({ f, onApply, onDismiss, dirty }: { f: Finding; onApply: (v: string) => void; onDismiss: () => void; dirty: boolean }) {
  const [value, setValue] = useState(f.suggested_value);
  const [edit, setEdit] = useState(false);
  return (
    <div className={`finding ${f.severity}`}>
      <div className="finding-top">
        <span className={`sev ${f.severity}`}>{SEV_LABEL[f.severity]}</span>
        {f.field_key && <button className="link tiny" onClick={() => jump(f.field_key)}>{f.field_key}</button>}
      </div>
      <p className="finding-title">{f.title}</p>
      <p className="small">{f.message}</p>
      {f.best_practice && <p className="best small"><strong>Common practice: </strong>{f.best_practice}</p>}
      {f.sources.length > 0 && (
        <p className="tiny">{f.sources.map((s, i) => (
          <a key={s} href={s} target="_blank" rel="noreferrer">source {i + 1}</a>
        )).reduce<ReactNode[]>((acc, el, i) => (i ? [...acc, " · ", el] : [el]), [])}</p>
      )}
      {f.suggested_value && (
        <div className="suggest">
          {edit ? <textarea rows={3} value={value} onChange={(e) => setValue(e.target.value)} />
            : <p className="small suggest-text">{value}</p>}
          <div className="row-actions">
            <button className="primary small" disabled={dirty} title={dirty ? "Save first" : undefined} onClick={() => onApply(value)}>Apply</button>
            <button className="link small" onClick={() => setEdit(!edit)}>{edit ? "Done" : "Edit"}</button>
            <button className="link small" onClick={() => navigator.clipboard?.writeText(value)}>Copy</button>
          </div>
        </div>
      )}
      <button className="link small dismiss" onClick={onDismiss}>Dismiss</button>
    </div>
  );
}
