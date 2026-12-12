// Search OpenRouter's model list (hundreds of models) and pick one. Prices come from OpenRouter.
import { useEffect, useState } from "react";
import { api } from "../api";
import { OrModel, priceText } from "./llm";

const ctx = (n: number) => (n >= 1e6 ? `${+(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : `${n}`);

export function OrTags({ m }: { m: OrModel }) {
  return (
    <span className="or-tags">
      {!m.tools && <span className="tag warn" title="Cannot call tools: no photos sent, no orders placed">no tools</span>}
      {m.vision && <span className="tag" title="Can read customer photos">photos</span>}
      {m.context > 0 && <span className="tag" title="Context window">{ctx(m.context)}</span>}
    </span>
  );
}

export default function OrSearch({ onPick, picked, max }: { onPick: (m: OrModel) => void; picked: string[]; max?: boolean }) {
  const [q, setQ] = useState("");
  const [toolsOnly, setToolsOnly] = useState(true);
  const [res, setRes] = useState<{ models: OrModel[]; total: number } | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    const t = setTimeout(() => {
      api<{ models: OrModel[]; total: number }>(`/api/admin/settings/openrouter/models?limit=40&tools_only=${toolsOnly}&q=${encodeURIComponent(q)}`)
        .then((r) => { setRes(r); setErr(r.total ? "" : "OpenRouter's model list could not be loaded (offline?)"); })
        .catch((e) => setErr(e instanceof Error ? e.message : String(e)));
    }, 250);
    return () => clearTimeout(t);
  }, [q, toolsOnly]);

  return (
    <div className="or-search">
      <div className="or-search-bar">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search OpenRouter: gpt, gemini, deepseek, qwen, llama…" aria-label="Search OpenRouter models" />
        <label className="pick-check small"><input type="checkbox" checked={toolsOnly} onChange={(e) => setToolsOnly(e.target.checked)} /> only models that can use tools</label>
      </div>
      {err && <p className="error small">{err}</p>}
      {res && <p className="muted small">{res.models.length} of {res.total} models, newest first. Prices per 1M tokens (in / out).</p>}
      <ul className="or-results">
        {res?.models.map((m) => {
          const on = picked.includes(m.id);
          return (
            <li key={m.id}>
              <div>
                <strong>{m.name}</strong> <code className="small">{m.id}</code>
                <div className="small muted">{priceText(m)} <OrTags m={m} /></div>
              </div>
              <button type="button" className={on ? "ghost small" : "primary small"} disabled={on || max} onClick={() => onPick(m)}>
                {on ? "Added" : "Add"}
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
