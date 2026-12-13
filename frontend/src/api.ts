// Small API client. In dev, Vite proxies /api and /media to the backend.
// In production set VITE_API_URL (e.g. https://api.example.com) at build time.
export const API_URL: string = import.meta.env.VITE_API_URL ?? "";

export const media = (path?: string | null) => (path ? `${API_URL}${path}` : "");

const tokenKey = "hsc_token";
export const auth = {
  get: () => localStorage.getItem(tokenKey),
  set: (t: string) => localStorage.setItem(tokenKey, t),
  clear: () => localStorage.removeItem(tokenKey),
};

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const t = auth.get();
  if (t) headers.set("Authorization", `Bearer ${t}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  const res = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (res.status === 401 && path.startsWith("/api/admin")) {
    auth.clear();
    window.location.href = "/login";
  }
  if (!res.ok) {
    let msg = res.statusText;
    try {
      msg = (await res.json()).detail ?? msg;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, msg);
  }
  return res.json() as Promise<T>;
}

export const post = <T,>(path: string, body: unknown) => api<T>(path, { method: "POST", body: JSON.stringify(body) });
export const patch = <T,>(path: string, body: unknown) => api<T>(path, { method: "PATCH", body: JSON.stringify(body) });
export const put = <T,>(path: string, body: unknown) => api<T>(path, { method: "PUT", body: JSON.stringify(body) });

// ---- types ----
export type Channel = "messenger" | "whatsapp" | "web";

export interface Msg {
  id: number;
  role: "customer" | "bot" | "agent" | "system";
  text: string | null;
  image: string | null;
  images?: string[]; // product photos the bot sent
  meta: Record<string, any>;
  created_at: string;
}

export interface ConvSummary {
  id: number;
  mode: "ai" | "human";
  status: "open" | "needs_human" | "closed";
  unread: number;
  handover_reason: string | null;
  last_message_at: string;
  last_message: string;
  customer: { id: number; name: string | null; channel: Channel; external_id: string; phone: string | null };
  cost_usd?: number; // Claude cost of this conversation so far
}

export interface ConvUsage { calls: number; replies: number; cost_usd: number; input: number; cache_read: number; cache_write: number; output: number }

export interface OrderItem { sku: string; name: string; variant?: string; color?: string; qty: number; unit_price: number }

export interface Order {
  id: number;
  code: string;
  status: string;
  items: OrderItem[];
  subtotal: number;
  delivery_charge: number;
  total: number;
  delivery_zone: string;
  customer_name: string;
  phone: string;
  address: string;
  payment_method: string;
  note: string | null;
  created_by: string;
  customer_id: number;
  created_at: string;
}

export interface ConvDetail extends ConvSummary {
  messages: Msg[];
  profile: { id: number; name: string | null; phone: string | null; address: string | null; district: string | null;
    notes: string | null; tags: string[]; channel: Channel };
  orders: Order[];
  usage?: ConvUsage;
}

export const ORDER_STATUSES = ["pending", "confirmed", "shipped", "delivered", "cancelled", "returned"];

// Claude costs are tiny per message: show enough decimals to be useful.
export const usd = (n: number | null | undefined) =>
  n == null ? "—" : n === 0 ? "$0" : n < 0.01 ? `$${n.toFixed(5)}` : n < 1 ? `$${n.toFixed(4)}` : `$${n.toFixed(2)}`;
export const tok = (n: number | null | undefined) =>
  n == null ? "—" : n >= 1e6 ? `${(n / 1e6).toFixed(2)}M` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : `${n}`;

export const taka = (n: number | null | undefined) => (n == null ? "—" : `৳${n.toLocaleString("en-IN")}`);

export function ago(iso: string) {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}
