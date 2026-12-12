// Reply breakdown in a popup (Inbox, and the side-by-side columns in the Test lab).
import { useEffect, useState } from "react";
import { api } from "../api";
import TraceView, { TraceData } from "./TraceView";

export default function TraceModal({ id, onClose }: { id: number; onClose: () => void }) {
  const [t, setT] = useState<TraceData | null>(null);
  const [err, setErr] = useState("");
  const [rate, setRate] = useState(126);
  useEffect(() => {
    api<TraceData>(`/api/admin/traces/${id}`).then(setT).catch((e) => setErr(e instanceof Error ? e.message : String(e)));
    api<{ usd_bdt: number }>("/api/admin/settings/llm").then((s) => setRate(s.usd_bdt)).catch(() => undefined);
  }, [id]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label="Reply breakdown" onClick={(e) => e.stopPropagation()}>
        <header className="lab-panel-head"><h2>Breakdown</h2><button className="ghost small" onClick={onClose} aria-label="Close">✕</button></header>
        {err ? <p className="error small">{err}</p> : t ? <TraceView trace={t} rate={rate} /> : <p className="muted small">Loading…</p>}
      </div>
    </div>
  );
}
