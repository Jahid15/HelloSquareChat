// One line under a bot reply: what it cost and how many tokens it used. Hover for the breakdown.
import { tok, usd } from "./api";

export interface ReplyUsage {
  cost_usd?: number; input?: number; output?: number; cache_read?: number; cache_write?: number;
  calls?: number; context?: number; cache_hit?: number; model?: string;
}

export default function UsageLine({ u }: { u?: ReplyUsage | null }) {
  if (!u || u.cost_usd == null) return null;
  const prompt = (u.input ?? 0) + (u.cache_read ?? 0) + (u.cache_write ?? 0);
  const title = [
    `Model: ${u.model ?? "?"}`,
    `API requests: ${u.calls ?? 1} (more than 1 when the AI used tools)`,
    `Read by the AI: ${prompt.toLocaleString()} tokens in total`,
    `  from cache (cheap): ${(u.cache_read ?? 0).toLocaleString()}`,
    `  written to cache: ${(u.cache_write ?? 0).toLocaleString()}`,
    `  uncached: ${(u.input ?? 0).toLocaleString()}`,
    `Largest single prompt (instructions + chat memory + facts): ${(u.context ?? prompt).toLocaleString()} tokens`,
    `Written by the AI: ${(u.output ?? 0).toLocaleString()} tokens`,
  ].join("\n");
  const cached = u.cache_read ? Math.round((100 * u.cache_read) / Math.max(1, prompt)) : 0;
  return (
    <span className="usage-line" title={title}>
      {usd(u.cost_usd)} · {tok(prompt)} in{cached ? ` (${cached}% cached)` : ""} · {tok(u.output)} out
      {(u.calls ?? 1) > 1 ? ` · ${u.calls} calls` : ""}
    </span>
  );
}
