export const STATUS_META: Record<string, { label: string; tone: string; desc: string }> = {
  accepted_fast: { label: "Fast path", tone: "ok", desc: "Read by the primary OCR: valid format and confidence at or above the threshold" },
  fallback_resolved: { label: "Fallback resolved", tone: "vlm", desc: "Escalated, then read by the fallback reader" },
  review_pending: { label: "Needs review", tone: "warn", desc: "Not trusted automatically. Waiting for an operator" },
  operator_corrected: { label: "Operator verified", tone: "info", desc: "Confirmed or corrected by an operator" },
};

export const REASON_META: Record<string, string> = {
  accept: "Not escalated",
  low_conf: "Low confidence",
  grammar: "Format violation",
  disagree: "Reads disagree",
  corrected: "Heavy correction",
  forced: "Forced (fallback only)",
};

export const SOURCE_META: Record<string, string> = {
  ocr: "Primary OCR", vlm: "VLM fallback", ensemble: "Local re-reader", fused: "Fused frames", operator: "Operator",
};

const IST = "Asia/Kolkata";

export function fmtTime(iso: string, withDate = true): string {
  const d = new Date(iso);
  return d.toLocaleString("en-IN", {
    timeZone: IST, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
    ...(withDate ? { day: "2-digit", month: "short" } : {}),
  });
}

export function fmtAgo(iso: string): string {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return `${Math.floor(s)} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

export const pct = (v: number, d = 1) => `${(v * 100).toFixed(d)}%`;
export const ms = (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v)} ms`);

export function splitPlate(display: string): string[] {
  return (display || "").split(" ").filter(Boolean);
}
