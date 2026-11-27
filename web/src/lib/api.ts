export type Role = "admin" | "operator" | "viewer";
export type Status = "accepted_fast" | "fallback_resolved" | "review_pending" | "operator_corrected";

export interface User { username: string; role: Role; full_name: string }

export interface EventItem {
  id: string; plate: string; plate_display: string; plate_format: string; state_code: string | null; valid: boolean;
  confidence: number; status: Status; source: string; route_reason: string; camera_id: string; camera_name: string;
  direction: string; first_seen: string; last_seen: string; n_readings: number; has_crop: boolean;
  crop_sha256: string | null; latency_ms: number; corrections: { pos: number; old: string; new: string }[];
  job_id: string | null; thumb?: string; watch?: string[];
}

export interface EventDetail extends EventItem {
  fusion: any; trace: any; pipeline_version: string; model_versions: Record<string, string>;
  thresholds: Record<string, any>; crop_purged_at: string | null; readings: any[]; reviews: any[];
  has_trace_images: boolean; history: EventItem[]; history_count: number;
}

export interface Paged<T> { total: number; items: T[]; limit?: number; offset?: number }

const TOKEN_KEY = "lpr.tokens";

interface Tokens { access_token: string; refresh_token: string; user?: User }

export function getTokens(): Tokens | null {
  try { const t = localStorage.getItem(TOKEN_KEY); return t ? JSON.parse(t) : null; } catch { return null; }
}
export function setTokens(t: Tokens | null) {
  try { t ? localStorage.setItem(TOKEN_KEY, JSON.stringify(t)) : localStorage.removeItem(TOKEN_KEY); } catch { /* private mode */ }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}

let refreshing: Promise<boolean> | null = null;
async function refresh(): Promise<boolean> {
  const t = getTokens();
  if (!t?.refresh_token) return false;
  refreshing ??= fetch("/api/v1/auth/refresh", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: t.refresh_token }),
  }).then(async (r) => {
    if (!r.ok) return false;
    const n = await r.json();
    setTokens({ ...t, ...n });
    return true;
  }).catch(() => false).finally(() => { setTimeout(() => (refreshing = null), 0); });
  return refreshing;
}

export const onAuthLost: { cb: () => void } = { cb: () => {} };

export async function api<T = any>(path: string, opts: RequestInit & { json?: any; raw?: boolean } = {}, retry = true): Promise<T> {
  const t = getTokens();
  const headers = new Headers(opts.headers);
  if (t?.access_token) headers.set("Authorization", `Bearer ${t.access_token}`);
  let body = opts.body;
  if (opts.json !== undefined) { headers.set("Content-Type", "application/json"); body = JSON.stringify(opts.json); }
  const res = await fetch(`/api/v1${path}`, { ...opts, headers, body });
  if (res.status === 401 && retry && path !== "/auth/token") {
    if (await refresh()) return api<T>(path, opts, false);
    setTokens(null);
    onAuthLost.cb();
  }
  if (!res.ok) {
    let msg = res.statusText;
    try { const p = await res.json(); msg = typeof p.detail === "string" ? p.detail : JSON.stringify(p.detail ?? p); } catch { /* not json */ }
    throw new ApiError(res.status, msg);
  }
  if (opts.raw) return res as any;
  if (res.status === 204) return undefined as T;
  const ct = res.headers.get("content-type") || "";
  return (ct.includes("json") ? res.json() : res.text()) as Promise<T>;
}

export async function login(username: string, password: string): Promise<User> {
  const fd = new URLSearchParams({ username, password });
  const res = await fetch("/api/v1/auth/token", { method: "POST", body: fd });
  if (!res.ok) {
    let msg = "Login failed";
    try { msg = (await res.json()).detail; } catch { /* */ }
    throw new ApiError(res.status, msg);
  }
  const data = await res.json();
  setTokens(data);
  return data.user;
}

/** Fetch an authenticated image and return an object URL. */
const imgCache = new Map<string, string>();
export async function authedImage(path: string): Promise<{ url: string; sha?: string; verified?: boolean }> {
  const res: Response = await api(path, { raw: true });
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  imgCache.set(path, url);
  return { url, sha: res.headers.get("x-content-sha256") ?? undefined, verified: res.headers.get("x-evidence-verified") === "true" };
}

export async function download(path: string, filename: string) {
  const res: Response = await api(path, { raw: true });
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

export function qs(params: Record<string, any>): string {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") p.set(k, String(v)); });
  const s = p.toString();
  return s ? `?${s}` : "";
}
