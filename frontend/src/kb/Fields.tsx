import { useState } from "react";
import type { CheckItem, Column, FieldDef } from "./types";
import { filled } from "./types";

type Change = (v: any) => void;

/** One form field, rendered from its schema definition. */
export function Field({ def, value, onChange, issue }: { def: FieldDef; value: any; onChange: Change; issue?: CheckItem }) {
  const wide = ["textarea", "table", "qa_list", "keyvalue", "multiselect", "tags"].includes(def.type);
  const state = issue ? issue.level : filled(value) ? "done" : "";
  return (
    <div className={`field ${wide ? "wide" : ""} ${state}`} id={`f-${def.key}`}>
      <div className="field-label">
        <span className="tick" aria-hidden>{state === "done" ? "✓" : state === "missing" ? "!" : state === "recommended" ? "•" : ""}</span>
        <span>{def.label}</span>
        {def.required && <span className="req" title="Required">required</span>}
        {!def.required && def.recommended && <span className="rec" title="Recommended">recommended</span>}
      </div>
      <Input def={def} value={value} onChange={onChange} />
      {def.help && <p className="help">{def.help}</p>}
      {issue && <p className={`issue ${issue.level}`}>{issue.text}</p>}
    </div>
  );
}

function Input({ def, value, onChange }: { def: FieldDef; value: any; onChange: Change }) {
  const id = `in-${def.key}`;
  switch (def.type) {
    case "textarea":
      return <textarea id={id} rows={3} value={value ?? ""} placeholder={def.placeholder} onChange={(e) => onChange(e.target.value)} />;
    case "number":
    case "money":
      return (
        <div className="unit-input">
          <input id={id} type="number" inputMode="decimal" value={value ?? ""} placeholder={def.placeholder}
            onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} />
          {def.unit && <span className="unit">{def.unit}</span>}
        </div>
      );
    case "bool":
      return (
        <div className="seg" role="radiogroup" aria-label={def.label}>
          {[["Yes", true], ["No", false]].map(([l, v]) => (
            <button key={String(l)} type="button" role="radio" aria-checked={value === v}
              className={value === v ? "on" : ""} onClick={() => onChange(value === v ? null : v)}>{l as string}</button>
          ))}
        </div>
      );
    case "select":
      return (
        <select id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value || null)}>
          <option value="">Choose…</option>
          {def.options?.map((o) => <option key={o}>{o}</option>)}
          {value && !def.options?.includes(value) && <option>{value}</option>}
        </select>
      );
    case "multiselect":
      return <Checks options={def.options ?? []} value={value ?? []} onChange={onChange} />;
    case "tags":
      return <Tags value={value ?? []} onChange={onChange} placeholder={def.placeholder} />;
    case "keyvalue":
      return <KeyValue value={value ?? []} onChange={onChange} />;
    case "table":
      return <Table columns={def.columns ?? []} value={value ?? []} onChange={onChange} />;
    case "qa_list":
      return <QaList value={value ?? []} onChange={onChange} />;
    default:
      return <input id={id} value={value ?? ""} placeholder={def.placeholder} onChange={(e) => onChange(e.target.value)} />;
  }
}

function Checks({ options, value, onChange }: { options: string[]; value: string[]; onChange: Change }) {
  const extra = value.filter((v) => !options.includes(v));
  return (
    <div className="checks">
      {[...options, ...extra].map((o) => {
        const on = value.includes(o);
        return (
          <button type="button" key={o} className={`check ${on ? "on" : ""}`} aria-pressed={on}
            onClick={() => onChange(on ? value.filter((x) => x !== o) : [...value, o])}>
            <span aria-hidden>{on ? "✓" : "+"}</span>{o}
          </button>
        );
      })}
    </div>
  );
}

export function Tags({ value, onChange, placeholder }: { value: string[]; onChange: Change; placeholder?: string }) {
  const [text, setText] = useState("");
  const add = (raw: string) => {
    const items = raw.split(/[,\n]/).map((s) => s.trim()).filter(Boolean).filter((s) => !value.includes(s));
    if (items.length) onChange([...value, ...items]);
    setText("");
  };
  return (
    <div className="tags">
      {value.map((t) => (
        <span className="tag" key={t}>{t}
          <button type="button" aria-label={`Remove ${t}`} onClick={() => onChange(value.filter((x) => x !== t))}>×</button>
        </span>
      ))}
      <input value={text} placeholder={value.length ? "Add…" : placeholder ?? "Type and press Enter"}
        onChange={(e) => (e.target.value.includes(",") ? add(e.target.value) : setText(e.target.value))}
        onKeyDown={(e) => {
          if (e.key === "Enter") { e.preventDefault(); add(text); }
          if (e.key === "Backspace" && !text && value.length) onChange(value.slice(0, -1));
        }}
        onBlur={() => text && add(text)} />
    </div>
  );
}

function KeyValue({ value, onChange }: { value: { label: string; value: string }[]; onChange: Change }) {
  const set = (i: number, k: "label" | "value", v: string) => onChange(value.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <div className="kv">
      {value.map((r, i) => (
        <div className="kv-row" key={i}>
          <input aria-label="Label" placeholder="Label (e.g. Fabric)" value={r.label} onChange={(e) => set(i, "label", e.target.value)} />
          <input aria-label="Value" placeholder="Value (e.g. 100% cotton)" value={r.value} onChange={(e) => set(i, "value", e.target.value)} />
          <button type="button" className="icon-btn" aria-label="Remove row" onClick={() => onChange(value.filter((_, j) => j !== i))}>×</button>
        </div>
      ))}
      <button type="button" className="ghost small" onClick={() => onChange([...value, { label: "", value: "" }])}>+ Add field</button>
    </div>
  );
}

function Cell({ col, value, onChange }: { col: Column; value: any; onChange: Change }) {
  if (col.type === "bool")
    return <input type="checkbox" aria-label={col.label} checked={value ?? true} onChange={(e) => onChange(e.target.checked)} />;
  if (col.type === "money" || col.type === "number")
    return <input type="number" aria-label={col.label} value={value ?? ""} onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} />;
  return <input aria-label={col.label} value={value ?? ""} placeholder={col.placeholder} onChange={(e) => onChange(e.target.value)} />;
}

function Table({ columns, value, onChange }: { columns: Column[]; value: Record<string, any>[]; onChange: Change }) {
  const set = (i: number, k: string, v: any) => onChange(value.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const blank = Object.fromEntries(columns.map((c) => [c.key, c.type === "bool" ? true : null]));
  return (
    <div className="mini-table-wrap">
      <table className="mini-table">
        <thead><tr>{columns.map((c) => <th key={c.key}>{c.label}</th>)}<th aria-label="Remove" /></tr></thead>
        <tbody>
          {value.map((r, i) => (
            <tr key={i}>
              {columns.map((c) => <td key={c.key} data-label={c.label}><Cell col={c} value={r[c.key]} onChange={(v) => set(i, c.key, v)} /></td>)}
              <td><button type="button" className="icon-btn" aria-label="Remove row" onClick={() => onChange(value.filter((_, j) => j !== i))}>×</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <button type="button" className="ghost small" onClick={() => onChange([...value, blank])}>+ Add row</button>
    </div>
  );
}

function QaList({ value, onChange }: { value: { q: string; a: string }[]; onChange: Change }) {
  const [filter, setFilter] = useState("");
  const set = (i: number, k: "q" | "a", v: string) => onChange(value.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const shown = value.map((r, i) => [r, i] as const).filter(([r]) => !filter || `${r.q} ${r.a}`.toLowerCase().includes(filter.toLowerCase()));
  return (
    <div className="qa">
      <div className="row-actions">
        <input className="search" placeholder={`Search ${value.length} questions…`} value={filter} onChange={(e) => setFilter(e.target.value)} />
        <button type="button" className="ghost small" onClick={() => { onChange([{ q: "", a: "" }, ...value]); setFilter(""); }}>+ Add question</button>
      </div>
      {shown.map(([r, i]) => (
        <div className={`qa-item ${!r.q || !r.a ? "incomplete" : ""}`} key={i}>
          <div className="qa-num">{i + 1}</div>
          <div className="qa-body">
            <input aria-label="Question" placeholder="Question, the way customers write it (e.g. dam koto?)" value={r.q} onChange={(e) => set(i, "q", e.target.value)} />
            <textarea aria-label="Answer" rows={2} placeholder="Your answer" value={r.a} onChange={(e) => set(i, "a", e.target.value)} />
          </div>
          <button type="button" className="icon-btn" aria-label="Remove question" onClick={() => onChange(value.filter((_, j) => j !== i))}>×</button>
        </div>
      ))}
    </div>
  );
}

/** Lets the owner add their own fields on any section or product (stored in custom_fields). */
export function FieldGrid({ fields, data, setData, checklist }: {
  fields: FieldDef[]; data: Record<string, any>; setData: (d: Record<string, any>) => void; checklist: CheckItem[];
}) {
  return (
    <div className="field-grid">
      {fields.map((f) => (
        <Field key={f.key} def={f} value={data[f.key]} issue={checklist.find((c) => c.field === f.key)}
          onChange={(v) => setData({ ...data, [f.key]: v })} />
      ))}
    </div>
  );
}
