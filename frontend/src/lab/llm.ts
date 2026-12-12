// LLM settings shared by the Settings page, the test lab and the breakdown view.
import { api } from "../api";

export interface Provider {
  id: string; name: string; base_url: string; models: string[];
  price_in: number; price_out: number; price_cached: number | null;
  has_key?: boolean; key_hint?: string; api_key?: string;
}
export interface LlmSettings {
  chat: { provider: string; model: string; effort: string };
  usd_bdt: number;
  reply_wait: { quiet: number; max: number };
  anthropic: { has_key: boolean; models: { id: string; price_in: number; price_out: number; price_cached: number }[]; llm_mode: string };
  providers: Provider[];
  efforts: string[];
  openrouter: { has_key: boolean; key_hint: string; models: OrModel[] };
}
/** An OpenRouter model; prices in USD per 1M tokens. */
export interface OrModel { id: string; name: string; price_in: number; price_out: number; price_cached: number | null;
  context: number; vision: boolean; tools: boolean }
export interface ModelChoice { provider: string; model: string; effort: string }
export interface ModelOption { provider: string; model: string; label: string; group: string; price: string; note?: string }

export const loadLlm = () => api<LlmSettings>("/api/admin/settings/llm");

export function modelOptions(s: LlmSettings): ModelOption[] {
  const out: ModelOption[] = s.anthropic.models.map((m) => ({
    provider: "anthropic", model: m.id, label: m.id, group: "Anthropic (Claude)",
    price: `$${m.price_in} / $${m.price_out} per 1M`,
  }));
  for (const m of s.openrouter?.models ?? []) {
    out.push({ provider: "openrouter", model: m.id, label: `OpenRouter / ${m.id}`, group: "OpenRouter", price: priceText(m),
      note: [!m.tools && "no tools", !m.vision && "no photos"].filter(Boolean).join(", ") || undefined });
  }
  for (const p of s.providers) {
    for (const m of p.models.map((x) => x.trim()).filter(Boolean)) {
      out.push({ provider: p.id, model: m, label: `${p.name} / ${m}`, group: p.name,
        price: p.price_in || p.price_out ? `$${p.price_in} / $${p.price_out} per 1M` : "no price set" });
    }
  }
  return out;
}

export const priceText = (m: { price_in: number; price_out: number }) =>
  m.price_in || m.price_out ? `$${+m.price_in.toFixed(3)} / $${+m.price_out.toFixed(3)} per 1M` : "free";

export const choiceKey = (c: { provider: string; model: string }) => `${c.provider}::${c.model}`;

export function bdtFmt(usdValue: number, rate: number) {
  const v = usdValue * rate;
  return `৳${v.toLocaleString("en-IN", { maximumFractionDigits: v < 1 ? 3 : v < 100 ? 2 : 0 })}`;
}
