import { API_URL, auth, post } from "../api";

export type FieldType =
  | "text" | "textarea" | "number" | "money" | "bool" | "select" | "multiselect" | "tags" | "table" | "qa_list" | "keyvalue";

export interface Column { key: string; label: string; type: FieldType; placeholder?: string }
export interface FieldDef {
  key: string; label: string; type: FieldType; required?: boolean; recommended?: boolean; help?: string;
  placeholder?: string; options?: string[]; columns?: Column[]; unit?: string;
}
export interface SectionDef { key: string; title: string; icon?: string; description?: string; fields: FieldDef[] }
export interface Schema {
  sections: SectionDef[]; common_fields: FieldDef[]; product_fields: FieldDef[];
  media_rules: { min_images_per_variant: number; good_images_per_variant: number };
  accept: string[]; max_mb: Record<string, number>;
}

export interface CheckItem { level: "missing" | "recommended"; field: string; text: string }
export interface Question { id: string; question: string; why: string; field: string | null; options: string[] }
export interface Answer { id: string; question: string; answer: string; at: string }
export interface Finding {
  severity: "critical" | "important" | "suggestion" | "question"; field_key: string; title: string; message: string;
  suggested_value: string; best_practice: string; sources: string[];
}
export interface Review {
  status?: "running" | "done" | "error"; error?: string; at?: string; model?: string; summary?: string;
  completeness?: number; findings?: Finding[]; usage?: { cost_usd?: number; web_searches?: number };
}

export interface Media {
  id: number; kind: "image" | "video" | "audio" | "document"; product_id: number | null; variant_id: string | null;
  section_key: string | null; original_name: string; url: string; path: string; size: number;
  status: "queued" | "processing" | "ready" | "needs_attention" | "error"; stage: string | null;
  label: string | null; caption: string | null; warnings: string[]; error: string | null; ai: any;
  info: Record<string, any>; transcript: string | null; transcript_clean: string | null; frames: string[];
}

export interface Variant {
  id: string; sku: string; options: Record<string, string>; price: number | null; regular_price: number | null;
  stock: number | null; active: boolean;
}
export interface OptionDim { name: string; values: string[] }

interface Doc {
  data: Record<string, any>; checklist: CheckItem[]; score: number; questions: Question[]; answers: Answer[];
  review: Review; dismissed: string[]; media: Media[]; updated_at: string | null;
}
export interface SectionDoc extends Doc { key: string; title: string }
export interface ProductDoc extends Doc { id: number; code: string }

export interface SectionSummary {
  key: string; title: string; icon?: string; score: number; missing: number; recommended: number;
  questions: number; findings: number; review_status?: string;
}
export interface ProductSummary {
  id: number; code: string; name: string; status: string; variants: number; score: number; missing: number;
  recommended: number; questions: number; findings: number; review_status?: string;
  media: Record<string, number>; processing: number; thumb: string | null;
}
export interface BuildStatus {
  status?: "running" | "done" | "error"; stage?: string | null; error?: string | null; started?: string; finished?: string;
  text_chunks?: number; passages?: number; images?: number; video_frames?: number; products?: number;
  stale: boolean; running: boolean; current_version: number; version?: number; skipped?: string[];
}
export interface Overview {
  sections: SectionSummary[]; products: ProductSummary[]; overall: number; build: BuildStatus;
  shop_review: Review; queue: number;
  ai: { media_ai: boolean; media_model: string; advisor_model: string; advisor_ready: boolean; web_search: boolean;
    transcriber: boolean; ffmpeg: boolean };
}

export type Scope = { scope: "section" | "product" | "shop"; target: string };

export const KB = "/api/admin/kb";

export const kbPost = <T,>(path: string, body: unknown) => post<T>(`${KB}${path}`, body);

/** Multipart upload with progress (fetch has no upload progress). */
export function upload<T>(path: string, files: File[], fields: Record<string, string>, onProgress: (p: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    Object.entries(fields).forEach(([k, v]) => fd.append(k, v));
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_URL}${KB}${path}`);
    const t = auth.get();
    if (t) xhr.setRequestHeader("Authorization", `Bearer ${t}`);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let body: any = null;
      try { body = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body as T);
      else reject(new Error(body?.detail ?? `Upload failed (${xhr.status})`));
    };
    xhr.onerror = () => reject(new Error("Network error during upload"));
    xhr.send(fd);
  });
}

export const variantLabel = (v: Variant) =>
  Object.values(v.options || {}).join(" / ") || "Standard";

export const scoreClass = (s: number) => (s >= 85 ? "good" : s >= 60 ? "mid" : "low");

export function filled(v: unknown) {
  if (v == null) return false;
  if (typeof v === "string") return v.trim() !== "";
  if (Array.isArray(v)) return v.length > 0;
  if (typeof v === "object") return Object.keys(v as object).length > 0;
  return true;
}
