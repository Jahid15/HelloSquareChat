import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, NavLink, useNavigate, useParams } from "react-router-dom";
import { api, media as mediaUrl, taka } from "../api";
import { usePoll } from "../usePoll";
import Advisor from "../kb/Advisor";
import { FieldGrid, Tags } from "../kb/Fields";
import MediaManager from "../kb/MediaManager";
import type { BuildStatus, OptionDim, Overview, ProductDoc, Review, Schema, Scope, SectionDoc, Variant } from "../kb/types";
import { KB, kbPost, scoreClass, variantLabel } from "../kb/types";

/** Knowledge base builder: checklist on the left, the form in the middle, the advisor on the right. */
export default function Knowledge() {
  const { key, id } = useParams();
  const [schema, setSchema] = useState<Schema | null>(null);
  const ov = usePoll(() => api<Overview>(`${KB}/overview`), 4000);
  useEffect(() => { api<Schema>(`${KB}/schema`).then(setSchema); }, []);

  if (!schema || !ov.data) return <div className="page"><p className="muted">Loading knowledge base…</p></div>;
  return (
    <div className="kb">
      <Checklist ov={ov.data} schema={schema} refresh={ov.refresh} />
      <div className="kb-main">
        {key ? <SectionEditor key={key} skey={key} schema={schema} ov={ov.data} refreshOv={ov.refresh} />
          : id ? <ProductEditor key={id} pid={Number(id)} schema={schema} ov={ov.data} refreshOv={ov.refresh} />
            : <Dashboard ov={ov.data} refresh={ov.refresh} />}
      </div>
    </div>
  );
}

// ---------------- left: checklist ----------------

function Ring({ value, size = 34 }: { value: number; size?: number }) {
  const r = (size - 6) / 2, c = 2 * Math.PI * r;
  return (
    <svg className={`ring ${scoreClass(value)}`} width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={`${value}% complete`}>
      <circle cx={size / 2} cy={size / 2} r={r} className="ring-bg" />
      <circle cx={size / 2} cy={size / 2} r={r} className="ring-fg" strokeDasharray={c} strokeDashoffset={c * (1 - value / 100)}
        transform={`rotate(-90 ${size / 2} ${size / 2})`} />
      <text x="50%" y="50%" dominantBaseline="central" textAnchor="middle">{value}</text>
    </svg>
  );
}

function Checklist({ ov, schema, refresh }: { ov: Overview; schema: Schema; refresh: () => void }) {
  const nav = useNavigate();
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const icons = Object.fromEntries(schema.sections.map((s) => [s.key, s.icon]));
  const add = async () => {
    setErr(null);
    try {
      const p = await kbPost<ProductDoc>("/products", { name, code: code || null });
      setAdding(false); setName(""); setCode(""); refresh(); nav(`/knowledge/p/${p.id}`);
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  return (
    <nav className="kb-nav" aria-label="Knowledge base checklist">
      <NavLink to="/knowledge" end className="kb-overall">
        <Ring value={ov.overall} size={44} />
        <div><strong>Knowledge base</strong><small>{ov.overall}% ready · {ov.queue ? `${ov.queue} files checking` : "all files checked"}</small></div>
      </NavLink>
      <p className="kb-nav-title">Shop policies</p>
      {ov.sections.map((s) => (
        <NavLink key={s.key} to={`/knowledge/s/${s.key}`} className="kb-item">
          <span className="kb-icon" aria-hidden>{icons[s.key]}</span>
          <span className="kb-name">{s.title}</span>
          <Badges missing={s.missing} questions={s.questions} findings={s.findings} running={s.review_status === "running"} />
          <span className={`kb-score ${scoreClass(s.score)}`}>{s.score}%</span>
        </NavLink>
      ))}
      <p className="kb-nav-title">Products <span className="muted">({ov.products.length})</span></p>
      {ov.products.map((p) => (
        <NavLink key={p.id} to={`/knowledge/p/${p.id}`} className={`kb-item ${p.status !== "active" ? "inactive" : ""}`}>
          <span className="kb-thumb">{p.thumb ? <img src={mediaUrl(p.thumb)} alt="" /> : "◫"}</span>
          <span className="kb-name">{p.name || p.code}{p.status !== "active" && <small> · {p.status}</small>}</span>
          <Badges missing={p.missing} questions={p.questions} findings={p.findings} running={p.review_status === "running" || p.processing > 0} />
          <span className={`kb-score ${scoreClass(p.score)}`}>{p.score}%</span>
        </NavLink>
      ))}
      {adding ? (
        <div className="kb-add">
          <input autoFocus placeholder="Product name" value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && name.trim() && add()} />
          <input placeholder="Code (optional, e.g. HS-PJ01)" value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} />
          {err && <p className="error tiny">{err}</p>}
          <div className="row-actions">
            <button className="primary small" disabled={!name.trim()} onClick={add}>Add product</button>
            <button className="link small" onClick={() => setAdding(false)}>Cancel</button>
          </div>
        </div>
      ) : <button className="ghost small kb-add-btn" onClick={() => setAdding(true)}>+ Add product</button>}
    </nav>
  );
}

function Badges({ missing, questions, findings, running }: { missing: number; questions: number; findings: number; running?: boolean }) {
  return (
    <span className="kb-badges">
      {running && <span className="spinner" aria-label="working" />}
      {missing > 0 && <span className="b missing" title={`${missing} missing`}>{missing}</span>}
      {questions > 0 && <span className="b q" title={`${questions} questions`}>?{questions}</span>}
      {findings > 0 && <span className="b f" title={`${findings} advisor findings`}>★{findings}</span>}
    </span>
  );
}

// ---------------- overview (no selection) ----------------

function BuildCard({ build, refresh, queue }: { build: BuildStatus; refresh: () => void; queue: number }) {
  const [err, setErr] = useState<string | null>(null);
  const start = async () => {
    setErr(null);
    try { await kbPost(`/build`, {}); refresh(); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  const running = build.running || build.status === "running";
  return (
    <div className={`card build ${build.stale ? "stale" : ""}`}>
      <div>
        <h2>Vector database</h2>
        {running ? <p className="small"><span className="spinner" aria-hidden /> {build.stage ?? "Building"}…</p>
          : build.status === "done" ? (
            <p className="small">{build.text_chunks} text chunks{build.passages ? ` (${build.passages} passages)` : ""} · {build.images} photos · {build.video_frames} video frames · {build.products} products
              <br /><span className="muted">Built {build.finished && new Date(build.finished).toLocaleString()}</span></p>
          ) : build.status === "error" ? <p className="error small">Last build failed: {build.error}</p>
            : <p className="small muted">Not built yet.</p>}
        {build.stale && !running && <p className="small warn-text">The knowledge changed since the last build. Rebuild so the bot uses it.</p>}
        {queue > 0 && <p className="tiny muted">{queue} file(s) are still being checked; they will be included once ready.</p>}
        {err && <p className="error small">{err}</p>}
      </div>
      <button className="primary" disabled={running} onClick={start}>{running ? "Building…" : build.stale ? "Rebuild now" : "Build vector database"}</button>
    </div>
  );
}

function Dashboard({ ov, refresh }: { ov: Overview; refresh: () => void }) {
  const [busy, setBusy] = useState(false);
  const sr = ov.shop_review;
  const scope: Scope = { scope: "shop", target: "" };
  return (
    <div className="page kb-dash">
      <header className="page-head">
        <div>
          <h1>Knowledge base</h1>
          <p className="muted small">Everything the AI assistant knows about your shop. Fill each item, answer the advisor's questions, then build the vector database.</p>
        </div>
      </header>
      <BuildCard build={ov.build} refresh={refresh} queue={ov.queue} />
      <div className="kb-cards">
        {ov.sections.map((s) => (
          <Link key={s.key} to={`/knowledge/s/${s.key}`} className="kb-card">
            <Ring value={s.score} />
            <div><strong>{s.title}</strong>
              <small className="muted">{s.missing ? `${s.missing} missing` : "complete"}{s.questions ? ` · ${s.questions} questions` : ""}</small></div>
          </Link>
        ))}
      </div>
      <div className="table-wrap">
        <table className="table">
          <thead><tr><th>Product</th><th>Status</th><th>Variants</th><th>Files</th><th>Ready</th></tr></thead>
          <tbody>
            {ov.products.map((p) => (
              <tr key={p.id}>
                <td data-label="Product"><Link to={`/knowledge/p/${p.id}`}>{p.name}</Link> <span className="muted tiny mono">{p.code}</span></td>
                <td data-label="Status"><span className={`chip ${p.status === "active" ? "okchip" : ""}`}>{p.status}</span></td>
                <td data-label="Variants">{p.variants}</td>
                <td data-label="Files" className="small">{p.media.image} photos · {p.media.video} videos · {p.media.audio} audio · {p.media.document} docs</td>
                <td data-label="Ready"><span className={`kb-score ${scoreClass(p.score)}`}>{p.score}%</span> {p.missing > 0 && <span className="tiny muted">{p.missing} missing</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="card">
        <div className="page-head">
          <div>
            <h2>Whole-shop review</h2>
            <p className="small muted">The advisor reads every section and product together and looks for contradictions and gaps.</p>
          </div>
          <button className="primary small" disabled={!ov.ai.advisor_ready || busy || sr.status === "running"}
            onClick={async () => { setBusy(true); try { await kbPost("/review", scope); } finally { setBusy(false); refresh(); } }}>
            {sr.status === "running" ? "Reviewing…" : "Review whole shop"}
          </button>
        </div>
        <ShopFindings review={sr} onChanged={refresh} />
      </div>
      <div className="card small">
        <h2>Processing tools</h2>
        <ul className="tools-list">
          <li className={ov.ai.media_ai ? "ok" : "muted"}>{ov.ai.media_ai ? "✓" : "–"} Photo labelling and fact checks with Claude ({ov.ai.media_model})</li>
          <li className={ov.ai.transcriber ? "ok" : "muted"}>{ov.ai.transcriber ? "✓" : "–"} Bangla speech-to-text for videos and voice notes (Whisper large-v3){!ov.ai.transcriber && ": not installed here, type transcripts by hand"}</li>
          <li className={ov.ai.ffmpeg ? "ok" : "muted"}>{ov.ai.ffmpeg ? "✓" : "–"} Video frames with ffmpeg</li>
          <li className={ov.ai.advisor_ready ? "ok" : "muted"}>{ov.ai.advisor_ready ? "✓" : "–"} Advisor ({ov.ai.advisor_model}{ov.ai.web_search ? ", with web search" : ""})</li>
        </ul>
      </div>
    </div>
  );
}

function ShopFindings({ review, onChanged }: { review: Review; onChanged: () => void }) {
  if (review.status === "error") return <p className="error small">{review.error}</p>;
  if (!review.findings) return null;
  return (
    <Advisor target={{ scope: "shop", target: "" }} checklist={[]} questions={[]} answers={[]} review={review}
      dirty={false} aiReady webSearch={false} onChanged={onChanged} onReview={() => undefined} controls={false} />
  );
}

// ---------------- editing a section or product ----------------

function useDoc<T extends { data: Record<string, any>; media: any[]; review: Review }>(url: string, refreshOv: () => void) {
  const [doc, setDoc] = useState<T | null>(null);
  const [draft, setDraft] = useState<Record<string, any> | null>(null);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const dirty = !!doc && !!draft && JSON.stringify(doc.data) !== JSON.stringify(draft);

  const load = useCallback(async (keepDraft = true) => {
    const d = await api<T>(url);
    setDoc(d);
    setDraft((cur) => (keepDraft && cur ? cur : d.data));
  }, [url]);

  useEffect(() => { setDoc(null); setDraft(null); load(false).catch((e) => setErr(String(e))); }, [load]);

  // poll while files are being checked or the advisor is working
  const busy = !!doc && (doc.review?.status === "running" || doc.media.some((m: any) => m.status === "queued" || m.status === "processing"));
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(() => { load(true); refreshOv(); }, 2500);
    return () => clearInterval(t);
  }, [busy, load, refreshOv]);

  const replace = (d: T) => { setDoc(d); setDraft(d.data); refreshOv(); };
  const save = async () => {
    if (!draft) return null;
    setSaving(true); setErr(null);
    try {
      const d = await api<T>(url, { method: "PUT", body: JSON.stringify({ data: draft }) });
      replace(d);
      return d;
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); return null; }
    finally { setSaving(false); }
  };
  // Ctrl+S saves
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); if (dirty) save(); } };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  });
  // warn before leaving with unsaved changes
  useEffect(() => {
    if (!dirty) return;
    const h = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", h);
    return () => window.removeEventListener("beforeunload", h);
  }, [dirty]);

  return { doc, draft, setDraft, dirty, saving, err, setErr, save, load, replace };
}

function SaveBar({ dirty, saving, err, onSave, autoReview, setAutoReview, aiReady }: {
  dirty: boolean; saving: boolean; err: string | null; onSave: () => void; autoReview: boolean;
  setAutoReview: (v: boolean) => void; aiReady: boolean;
}) {
  return (
    <div className={`savebar ${dirty ? "dirty" : ""}`}>
      <span className="small">{err ? <span className="error">{err}</span> : dirty ? "Unsaved changes" : "All changes saved"}</span>
      {aiReady && (
        <label className="inline tiny"><input type="checkbox" checked={autoReview} onChange={(e) => setAutoReview(e.target.checked)} /> Advisor reviews after saving</label>
      )}
      <button className="primary" disabled={!dirty || saving} onClick={onSave}>{saving ? "Saving…" : "Save"} <kbd>Ctrl S</kbd></button>
    </div>
  );
}

function useAutoReview() {
  const [v, setV] = useState(() => localStorage.getItem("kb_auto_review") === "1");
  return [v, (x: boolean) => { localStorage.setItem("kb_auto_review", x ? "1" : "0"); setV(x); }] as const;
}

function useAdvisorDrawer() {
  const [open, setOpen] = useState(false);
  return { open, toggle: () => setOpen(!open), close: () => setOpen(false) };
}

function SectionEditor({ skey, schema, ov, refreshOv }: { skey: string; schema: Schema; ov: Overview; refreshOv: () => void }) {
  const def = schema.sections.find((s) => s.key === skey);
  const d = useDoc<SectionDoc>(`${KB}/sections/${skey}`, refreshOv);
  const [autoReview, setAutoReview] = useAutoReview();
  const drawer = useAdvisorDrawer();
  if (!def) return <div className="page"><p>Unknown section.</p></div>;
  if (!d.doc || !d.draft) return <div className="page"><p className="muted">Loading…</p></div>;
  const target: Scope = { scope: "section", target: skey };
  const review = async () => { await kbPost("/review", target); d.load(true); refreshOv(); };
  const onSave = async () => { const r = await d.save(); if (r && autoReview && ov.ai.advisor_ready) review(); };
  const pending = d.doc.questions.length + (d.doc.review.findings?.length ?? 0);
  return (
    <div className="kb-edit">
      <div className="page kb-form">
        <header className="kb-form-head">
          <div>
            <h1><span aria-hidden>{def.icon}</span> {def.title}</h1>
            <p className="muted small">{def.description}</p>
          </div>
          <div className="row-actions">
            <Ring value={d.doc.score} />
            <button className="ghost advisor-toggle" onClick={drawer.toggle}>Advisor {pending > 0 && <span className="badge">{pending}</span>}</button>
          </div>
        </header>
        <FieldGrid fields={def.fields} data={d.draft} setData={d.setDraft} checklist={d.doc.checklist} />
        <details className="card extra" open={!!(d.draft.custom_fields?.length || d.draft.notes)}>
          <summary><strong>Custom fields and notes</strong> <span className="muted small">anything the form doesn't cover</span></summary>
          <FieldGrid fields={schema.common_fields} data={d.draft} setData={d.setDraft} checklist={[]} />
        </details>
        <SaveBar dirty={d.dirty} saving={d.saving} err={d.err} onSave={onSave} autoReview={autoReview} setAutoReview={setAutoReview} aiReady={ov.ai.advisor_ready} />
      </div>
      <div className={`advisor-wrap ${drawer.open ? "open" : ""}`}>
        <Advisor target={target} checklist={d.doc.checklist} questions={d.doc.questions} answers={d.doc.answers}
          review={d.doc.review} dirty={d.dirty} aiReady={ov.ai.advisor_ready} webSearch={ov.ai.web_search}
          onChanged={(x) => d.replace(x)} onReview={review} onClose={drawer.close} />
      </div>
    </div>
  );
}

function ProductEditor({ pid, schema, ov, refreshOv }: { pid: number; schema: Schema; ov: Overview; refreshOv: () => void }) {
  const nav = useNavigate();
  const d = useDoc<ProductDoc>(`${KB}/products/${pid}`, refreshOv);
  const [autoReview, setAutoReview] = useAutoReview();
  const drawer = useAdvisorDrawer();
  const [tab, setTab] = useState<"details" | "variants" | "media">("details");
  const basics = useMemo(() => schema.product_fields, [schema]);
  if (!d.doc || !d.draft) return <div className="page"><p className="muted">Loading…</p></div>;
  const target: Scope = { scope: "product", target: String(pid) };
  const review = async () => { await kbPost("/review", target); d.load(true); refreshOv(); };
  const onSave = async () => { const r = await d.save(); if (r && autoReview && ov.ai.advisor_ready) review(); };
  const variants: Variant[] = d.draft.variants ?? [];
  const pending = d.doc.questions.length + (d.doc.review.findings?.length ?? 0);
  const mediaIssues = d.doc.checklist.filter((c) => c.field === "media").length;
  const variantIssues = d.doc.checklist.filter((c) => c.field === "variants").length;
  return (
    <div className="kb-edit">
      <div className="page kb-form">
        <header className="kb-form-head">
          <div>
            <p className="muted tiny mono">{d.doc.code}</p>
            <h1>{d.draft.name || "New product"}</h1>
            {d.draft.name_bn && <p className="muted small bn">{d.draft.name_bn}</p>}
          </div>
          <div className="row-actions">
            <Ring value={d.doc.score} />
            <button className="ghost advisor-toggle" onClick={drawer.toggle}>Advisor {pending > 0 && <span className="badge">{pending}</span>}</button>
          </div>
        </header>
        <div className="tabs" role="tablist">
          {([["details", "Details", d.doc.checklist.filter((c) => !["media", "variants"].includes(c.field)).length],
            ["variants", `Variants (${variants.length})`, variantIssues],
            ["media", `Photos & files (${d.doc.media.length})`, mediaIssues]] as const).map(([k, l, n]) => (
            <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>
              {l} {n > 0 && <span className="b missing">{n}</span>}
            </button>
          ))}
        </div>

        {tab === "details" && (
          <>
            <FieldGrid fields={basics} data={d.draft} setData={d.setDraft} checklist={d.doc.checklist} />
            <details className="card extra" open={!!(d.draft.custom_fields?.length || d.draft.notes)}>
              <summary><strong>Custom fields and notes</strong> <span className="muted small">material, origin, compatibility, anything else</span></summary>
              <FieldGrid fields={schema.common_fields} data={d.draft} setData={d.setDraft} checklist={[]} />
            </details>
            <div className="danger-zone">
              <button className="ghost small danger" onClick={async () => {
                if (!confirm(`Delete ${d.draft!.name} with all its files? This can't be undone.`)) return;
                await api(`${KB}/products/${pid}`, { method: "DELETE" }); refreshOv(); nav("/knowledge");
              }}>Delete product</button>
            </div>
          </>
        )}

        {tab === "variants" && (
          <VariantsEditor pid={pid} draft={d.draft} setDraft={d.setDraft} dirty={d.dirty} save={d.save}
            onGenerated={(x) => d.replace(x)} checklist={d.doc.checklist.filter((c) => c.field === "variants")}
            media={d.doc.media} />
        )}

        {tab === "media" && (
          <>
            {d.dirty && <p className="banner warn">Save your changes before uploading, so new variants get their folders.</p>}
            {d.doc.checklist.filter((c) => c.field === "media").map((c, i) => <p key={i} className={`issue ${c.level}`}>{c.text}</p>)}
            <MediaManager productId={pid} variants={d.doc.data.variants ?? []} items={d.doc.media}
              minImages={schema.media_rules.min_images_per_variant} accept={schema.accept} onChanged={() => { d.load(true); refreshOv(); }} />
            <p className="tiny muted">Files are checked, labelled and sorted into <span className="mono">data/catalog/products/{d.doc.code}-…/&lt;variant&gt;/</span>. Videos and voice notes are transcribed and fact-checked against this product.</p>
          </>
        )}
        <SaveBar dirty={d.dirty} saving={d.saving} err={d.err} onSave={onSave} autoReview={autoReview} setAutoReview={setAutoReview} aiReady={ov.ai.advisor_ready} />
      </div>
      <div className={`advisor-wrap ${drawer.open ? "open" : ""}`}>
        <Advisor target={target} checklist={d.doc.checklist} questions={d.doc.questions} answers={d.doc.answers}
          review={d.doc.review} dirty={d.dirty} aiReady={ov.ai.advisor_ready} webSearch={ov.ai.web_search}
          onChanged={(x) => d.replace(x)} onReview={review} onClose={drawer.close} />
      </div>
    </div>
  );
}

function VariantsEditor({ pid, draft, setDraft, dirty, save, onGenerated, checklist, media }: {
  pid: number; draft: Record<string, any>; setDraft: (d: Record<string, any>) => void; dirty: boolean;
  save: () => Promise<ProductDoc | null>; onGenerated: (d: ProductDoc) => void; checklist: { text: string; level: string }[];
  media: { variant_id: string | null; kind: string }[];
}) {
  const options: OptionDim[] = draft.options ?? [];
  const variants: Variant[] = draft.variants ?? [];
  const [err, setErr] = useState<string | null>(null);
  const setOptions = (o: OptionDim[]) => setDraft({ ...draft, options: o });
  const setVariant = (i: number, patch: Partial<Variant>) =>
    setDraft({ ...draft, variants: variants.map((v, j) => (j === i ? { ...v, ...patch } : v)) });
  const generate = async () => {
    setErr(null);
    try {
      if (dirty && !(await save())) return;
      onGenerated(await kbPost<ProductDoc>(`/products/${pid}/variants`, { options }));
    } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  const combos = options.filter((o) => o.name && o.values.length).reduce((n, o) => n * o.values.length, 1);
  const fillAll = (k: "price" | "regular_price" | "stock") => {
    const v = prompt(`Set ${k.replace("_", " ")} for every variant:`);
    if (v == null || v === "") return;
    setDraft({ ...draft, variants: variants.map((x) => ({ ...x, [k]: Number(v) })) });
  };
  const files = (id: string) => media.filter((m) => m.variant_id === id).length;
  return (
    <div className="variants">
      <div className="card">
        <h2>Options</h2>
        <p className="small muted">Colour, size, storage, pack size… Every combination becomes a variant with its own SKU, price, stock and photos.</p>
        {options.map((o, i) => (
          <div className="opt-row" key={i}>
            <input aria-label="Option name" placeholder="Option (e.g. Color)" value={o.name}
              onChange={(e) => setOptions(options.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
            <Tags value={o.values} placeholder="Values: Black, White…" onChange={(v) => setOptions(options.map((x, j) => (j === i ? { ...x, values: v } : x)))} />
            <button className="icon-btn" aria-label="Remove option" onClick={() => setOptions(options.filter((_, j) => j !== i))}>×</button>
          </div>
        ))}
        <div className="row-actions">
          <button className="ghost small" onClick={() => setOptions([...options, { name: options.length ? "Size" : "Color", values: [] }])}>+ Add option</button>
          <button className="primary small" onClick={generate}>Generate {combos} variant{combos > 1 ? "s" : ""}</button>
        </div>
        <p className="tiny muted">Existing variants keep their price, stock and photos.</p>
        {err && <p className="error small">{err}</p>}
      </div>
      {checklist.map((c, i) => <p key={i} className={`issue ${c.level}`}>{c.text}</p>)}
      <div className="table-wrap" id="f-variants">
        <table className="table variants-table">
          <thead><tr>
            <th>Variant</th><th>SKU</th>
            <th><button className="link" onClick={() => fillAll("price")} title="Set for all">Price ৳</button></th>
            <th><button className="link" onClick={() => fillAll("regular_price")} title="Set for all">Regular ৳</button></th>
            <th><button className="link" onClick={() => fillAll("stock")} title="Set for all">Stock</button></th>
            <th>Files</th><th>Sell</th>
          </tr></thead>
          <tbody>
            {variants.map((v, i) => (
              <tr key={v.id} className={v.active ? "" : "inactive"}>
                <td data-label="Variant"><strong>{variantLabel(v)}</strong></td>
                <td data-label="SKU"><input className="mono" value={v.sku} onChange={(e) => setVariant(i, { sku: e.target.value.toUpperCase() })} /></td>
                <td data-label="Price"><input type="number" value={v.price ?? ""} className={v.price ? "" : "need"}
                  onChange={(e) => setVariant(i, { price: e.target.value === "" ? null : Number(e.target.value) })} /></td>
                <td data-label="Regular"><input type="number" value={v.regular_price ?? ""}
                  onChange={(e) => setVariant(i, { regular_price: e.target.value === "" ? null : Number(e.target.value) })} /></td>
                <td data-label="Stock"><input type="number" value={v.stock ?? ""} className={v.stock == null ? "need" : v.stock === 0 ? "zero" : ""}
                  onChange={(e) => setVariant(i, { stock: e.target.value === "" ? null : Number(e.target.value) })} /></td>
                <td data-label="Files">{files(v.id)}</td>
                <td data-label="Sell"><input type="checkbox" aria-label="Active" checked={v.active} onChange={(e) => setVariant(i, { active: e.target.checked })} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {variants.some((v) => v.price && v.regular_price && v.regular_price <= v.price) &&
        <p className="issue recommended">Regular price should be higher than the selling price (it is shown as the crossed-out price).</p>}
      {variants.some((v) => v.price) && (
        <p className="tiny muted">Price range: {taka(Math.min(...variants.filter((v) => v.price).map((v) => v.price!)))} – {taka(Math.max(...variants.map((v) => v.price ?? 0)))}</p>
      )}
    </div>
  );
}
