import { useRef, useState } from "react";
import { api, media as mediaUrl, patch } from "../api";
import type { Media, Variant } from "./types";
import { KB, upload, variantLabel } from "./types";

const KIND_ICON: Record<Media["kind"], string> = { image: "🖼", video: "🎬", audio: "🎙", document: "📄" };
const STATUS_TEXT: Record<Media["status"], string> = {
  queued: "Waiting", processing: "Checking", ready: "Ready", needs_attention: "Check this", error: "Error",
};

interface Group { id: string | null; title: string; hint: string; sku?: string }

/** Upload zones for shared files and for every variant, plus the processed file cards. */
export default function MediaManager({ productId, variants, items, minImages, accept, onChanged }: {
  productId: number; variants: Variant[]; items: Media[]; minImages: number; accept: string[];
  onChanged: () => void;
}) {
  const groups: Group[] = [
    { id: null, title: "Shared files", hint: "Photos/videos that show every variant: box, specs, demo video, voice note" },
    ...variants.filter((v) => v.active).map((v) => ({ id: v.id, title: variantLabel(v), sku: v.sku,
      hint: "Photos of exactly this colour / size (front, back, side, in hand)" })),
  ];
  const shared = items.filter((m) => !m.variant_id && m.kind === "image").length;
  return (
    <div className="media-groups">
      {groups.map((g) => {
        const own = items.filter((m) => (m.variant_id ?? null) === g.id);
        const imgs = own.filter((m) => m.kind === "image").length + (g.id ? shared : 0);
        return (
          <MediaGroup key={g.id ?? "shared"} group={g} productId={productId} items={own} variants={variants}
            imageCount={imgs} minImages={g.id ? minImages : 0} accept={accept} onChanged={onChanged} />
        );
      })}
    </div>
  );
}

function MediaGroup({ group, productId, items, variants, imageCount, minImages, accept, onChanged }: {
  group: Group; productId: number; items: Media[]; variants: Variant[]; imageCount: number; minImages: number;
  accept: string[]; onChanged: () => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [drag, setDrag] = useState(false);
  const [notes, setNotes] = useState<string[]>([]);

  const send = async (files: File[]) => {
    if (!files.length) return;
    setNotes([]);
    setProgress(0);
    try {
      const r = await upload<{ results: { name: string; ok: boolean; error?: string }[] }>(
        `/products/${productId}/media`, files, { variant_id: group.id ?? "" }, setProgress);
      setNotes(r.results.filter((x) => !x.ok).map((x) => `${x.name}: ${x.error}`));
    } catch (e) {
      setNotes([e instanceof Error ? e.message : String(e)]);
    } finally {
      setProgress(null);
      onChanged();
    }
  };

  const short = minImages > 0 && imageCount < minImages;
  return (
    <section className={`media-group ${drag ? "drag" : ""}`}
      onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
      onDrop={(e) => { e.preventDefault(); setDrag(false); send([...e.dataTransfer.files]); }}>
      <div className="media-group-head">
        <div>
          <strong>{group.title}</strong> {group.sku && <span className="muted tiny mono">{group.sku}</span>}
          <p className="tiny muted">{group.hint}</p>
        </div>
        <div className="row-actions">
          {minImages > 0 && <span className={`chip ${short ? "warn" : "okchip"}`}>{imageCount}/{minImages}+ photos</span>}
          <button className="ghost small" onClick={() => input.current?.click()} disabled={progress != null}>
            {progress != null ? `Uploading ${Math.round(progress * 100)}%` : "+ Upload"}
          </button>
          <input ref={input} type="file" multiple hidden accept={accept.join(",")}
            onChange={(e) => { send([...(e.target.files ?? [])]); e.target.value = ""; }} />
        </div>
      </div>
      {progress != null && <div className="progress"><span style={{ width: `${progress * 100}%` }} /></div>}
      {notes.map((n) => <p key={n} className="error tiny">{n}</p>)}
      {items.length === 0 ? (
        <button className="dropzone" onClick={() => input.current?.click()}>
          Drop photos, videos, voice notes or documents here
        </button>
      ) : (
        <div className="media-cards">
          {items.map((m) => <MediaCard key={m.id} m={m} variants={variants} onChanged={onChanged} />)}
        </div>
      )}
    </section>
  );
}

function MediaCard({ m, variants, onChanged }: { m: Media; variants: Variant[]; onChanged: () => void }) {
  const [open, setOpen] = useState(false);
  const [transcript, setTranscript] = useState(m.transcript_clean ?? m.transcript ?? "");
  const [busy, setBusy] = useState(false);
  const busyStatus = m.status === "queued" || m.status === "processing";

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try { await fn(); } finally { setBusy(false); onChanged(); }
  };

  const thumb = m.kind === "image" ? mediaUrl(m.url) : m.frames[0] ? mediaUrl(m.frames[Math.floor(m.frames.length / 2)]) : null;
  return (
    <article className={`media-card st-${m.status}`}>
      <a className="media-thumb" href={mediaUrl(m.url)} target="_blank" rel="noreferrer" aria-label={`Open ${m.original_name}`}>
        {thumb ? <img src={thumb} alt={m.caption ?? m.original_name} loading="lazy" /> : <span className="kind-icon" aria-hidden>{KIND_ICON[m.kind]}</span>}
        {m.kind === "video" && <span className="play" aria-hidden>▶</span>}
      </a>
      <div className="media-meta">
        <div className="media-top">
          <span className={`status ${m.status}`}>{busyStatus && <span className="spinner" aria-hidden />}{STATUS_TEXT[m.status]}</span>
          {m.label && <span className="chip">{m.label}</span>}
        </div>
        <p className="tiny ellipsis" title={m.original_name}>{m.original_name}</p>
        {busyStatus && m.stage && <p className="tiny muted">{m.stage}…</p>}
        {m.caption && <p className="tiny muted clamp">{m.caption}</p>}
        {m.warnings.slice(0, open ? 10 : 2).map((w) => <p key={w} className="tiny warn-text">⚠ {w}</p>)}
        {m.status === "error" && <p className="tiny error">{m.error}</p>}
        <button className="link tiny" onClick={() => setOpen(!open)}>{open ? "Less" : "More"}</button>
      </div>
      {open && (
        <div className="media-more">
          <label className="tiny">Belongs to
            <select value={m.variant_id ?? ""} disabled={busy}
              onChange={(e) => act(() => patch(`${KB}/media/${m.id}`, e.target.value ? { variant_id: e.target.value } : { move_to_shared: true }))}>
              <option value="">Shared (all variants)</option>
              {variants.map((v) => <option key={v.id} value={v.id}>{variantLabel(v)} ({v.sku})</option>)}
            </select>
          </label>
          {m.kind === "image" && (
            <label className="tiny">Label
              <select value={m.label ?? ""} disabled={busy} onChange={(e) => act(() => patch(`${KB}/media/${m.id}`, { label: e.target.value }))}>
                <option value="">—</option>
                {["front", "back", "side", "top", "in-hand", "worn", "detail", "packaging", "box-contents", "size-chart", "lifestyle", "screenshot", "other"]
                  .map((l) => <option key={l}>{l}</option>)}
              </select>
            </label>
          )}
          {(m.kind === "video" || m.kind === "audio" || m.kind === "document") && (
            <label className="tiny">{m.kind === "document" ? "Text" : "Transcript"} (the bot learns from this)
              <textarea rows={5} value={transcript} onChange={(e) => setTranscript(e.target.value)}
                placeholder={m.kind === "document" ? "Paste the text" : "What is said in this file (Bangla, Banglish or English)"} />
              <button className="ghost small" disabled={busy || transcript === (m.transcript_clean ?? m.transcript ?? "")}
                onClick={() => act(() => patch(`${KB}/media/${m.id}`, { transcript }))}>Save & re-check</button>
            </label>
          )}
          {m.transcript_clean && m.transcript && m.transcript_clean !== m.transcript && (
            <details className="tiny"><summary>Raw speech-to-text</summary><p className="pre">{m.transcript}</p></details>
          )}
          {m.ai?.facts?.length > 0 && <p className="tiny muted">Facts found: {m.ai.facts.join("; ")}</p>}
          {m.frames.length > 0 && (
            <div className="frames">{m.frames.map((f) => <img key={f} src={mediaUrl(f)} alt="" loading="lazy" />)}</div>
          )}
          {m.info.width && <p className="tiny muted">{m.info.width}×{m.info.height}px · sharpness {m.info.sharpness}</p>}
          {m.info.video && <p className="tiny muted">{m.info.video.duration}s · {m.info.video.has_audio ? "with sound" : "no sound"}</p>}
          <p className="tiny muted mono">{m.path}</p>
          <div className="row-actions">
            {m.status === "needs_attention" && <button className="ghost small" disabled={busy} onClick={() => act(() => api(`${KB}/media/${m.id}/accept`, { method: "POST" }))}>Keep as is</button>}
            <button className="ghost small" disabled={busy || busyStatus} onClick={() => act(() => api(`${KB}/media/${m.id}/reprocess`, { method: "POST" }))}>Check again</button>
            <button className="ghost small danger" disabled={busy}
              onClick={() => confirm(`Delete ${m.original_name}?`) && act(() => api(`${KB}/media/${m.id}`, { method: "DELETE" }))}>Delete</button>
          </div>
        </div>
      )}
    </article>
  );
}
