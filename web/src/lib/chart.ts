/** Chart colours - CSS variables so light/dark each use their own validated steps. */
export const SERIES = {
  accepted_fast: "var(--c-ok)",
  fallback_resolved: "var(--c-vlm)",
  review_pending: "var(--c-warn)",
  operator_corrected: "var(--c-info)",
} as const;
export const CAT = ["var(--c-info)", "var(--c-warn)", "var(--c-vlm)", "var(--c-ok)"]; // fixed order, never cycled
export const NEUTRAL = "var(--c-neutral)";
export const seq = (t: number) => `rgb(var(--c-seq) / ${0.08 + 0.92 * Math.max(0, Math.min(1, t))})`;
export const axis = { stroke: "rgb(var(--line))", tick: { fill: "rgb(var(--muted))", fontSize: 11 }, tickLine: false };
