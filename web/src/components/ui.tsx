import clsx from "clsx";
import { Loader2, ShieldAlert, ShieldCheck, X } from "lucide-react";
import { createContext, ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";
import { authedImage } from "../lib/api";
import { REASON_META, SOURCE_META, STATUS_META, splitPlate } from "../lib/format";

/* ---------------------------------------------------------------- plate (identity motif) */
export function Plate({ display, size = "md", valid = true, commercial = false, className }: {
  display: string; size?: "sm" | "md" | "lg" | "xl"; valid?: boolean; commercial?: boolean; className?: string;
}) {
  const fs = { sm: 13, md: 16, lg: 24, xl: 38 }[size];
  const parts = splitPlate(display);
  return (
    <span className={clsx("plate", !valid && "invalid", commercial && "commercial", className)} style={{ fontSize: fs }}
      aria-label={`Plate ${display || "not read"}${valid ? "" : ", invalid format"}`}>
      <span className="ind" style={{ fontSize: fs * 0.32, padding: `0 ${fs * 0.16}px` }} aria-hidden>I<br />N<br />D</span>
      <span style={{ padding: `${fs * 0.26}px ${fs * 0.45}px` }}>{parts.length ? parts.join(" ") : "not read"}</span>
    </span>
  );
}

/* ---------------------------------------------------------------- tags */
const TONE: Record<string, string> = {
  ok: "text-ok bg-t-ok border-ok/25", vlm: "text-vlm bg-t-vlm border-vlm/25", warn: "text-warn bg-t-warn border-warn/30",
  info: "text-info bg-t-info border-info/25", bad: "text-bad bg-t-bad border-bad/30", muted: "text-muted bg-raised border-line",
  brand: "text-brand bg-t-brand border-brand/25",
};
const TINT: Record<string, string> = { ok: "bg-t-ok", vlm: "bg-t-vlm", warn: "bg-t-warn", info: "bg-t-info", bad: "bg-t-bad", brand: "bg-t-brand" };
// status = colour + shape + text, so it never relies on colour alone
const STATUS_GLYPH: Record<string, string> = { accepted_fast: "●", fallback_resolved: "◆", review_pending: "▲", operator_corrected: "■" };

export function Chip({ tone = "muted", children, className, title }: { tone?: string; children: ReactNode; className?: string; title?: string }) {
  return <span title={title} className={clsx("chip", TONE[tone], className)}>{children}</span>;
}

export function StatusChip({ status, className }: { status: string; className?: string }) {
  const m = STATUS_META[status] ?? { label: status, tone: "muted", desc: "" };
  return <Chip tone={m.tone} className={className} title={m.desc}><span aria-hidden className="text-[8px] leading-none">{STATUS_GLYPH[status] ?? "○"}</span>{m.label}</Chip>;
}

export function ReasonChip({ reason }: { reason: string }) {
  if (!reason || reason === "accept") return <span className="text-xs text-muted">Not escalated</span>;
  return <Chip tone={reason === "grammar" || reason === "corrected" ? "bad" : "warn"}>{REASON_META[reason] ?? reason}</Chip>;
}

export function SourceChip({ source }: { source: string }) {
  return <span className="text-xs text-muted whitespace-nowrap">{SOURCE_META[source] ?? source}</span>;
}

/* ---------------------------------------------------------------- confidence */
export function ConfBar({ value, threshold, className, showLabel = true }: { value: number; threshold?: number; className?: string; showLabel?: boolean }) {
  const v = Math.max(0, Math.min(1, value || 0));
  const t = threshold ?? 0.85;
  const tone = v >= t ? "bg-ok" : v >= t - 0.15 ? "bg-warn" : "bg-bad";
  return (
    <div className={clsx("flex items-center gap-2", className)}>
      <div className="relative h-1 flex-1 bg-raised min-w-[48px]" role="meter" aria-valuenow={Math.round(v * 100)} aria-valuemin={0} aria-valuemax={100} aria-label="Confidence">
        <div className={clsx("h-full", tone)} style={{ width: `${v * 100}%` }} />
        {threshold !== undefined && <div className="absolute -top-1 -bottom-1 w-px bg-ink" style={{ left: `${threshold * 100}%` }} title={`Threshold ${threshold}`} />}
      </div>
      {showLabel && <span className="font-mono text-xs tnum text-muted w-9 text-right">{(v * 100).toFixed(0)}%</span>}
    </div>
  );
}

/** Per-character confidence. Corrected positions show the original character struck through. */
export function CharConf({ text, conf, fixes = [] }: { text: string; conf?: number[]; fixes?: { pos: number; old: string; new: string }[] }) {
  const fixed = new Map(fixes.map((f) => [f.pos, f]));
  return (
    <div className="flex flex-wrap gap-1">
      {text.split("").map((ch, i) => {
        const c = conf && conf[i] !== undefined && conf[i] >= 0 ? conf[i] : undefined;
        const f = fixed.get(i);
        return (
          <div key={i} className={clsx("flex flex-col items-center border px-1.5 pt-1 pb-0.5 min-w-[26px] rounded-[3px]",
            f ? "border-brand bg-brand/5" : "border-line bg-surface")} title={f ? `Corrected ${f.old} to ${f.new}` : c !== undefined ? `p = ${c.toFixed(3)}` : ""}>
            <span className="font-mono font-semibold text-base leading-none">{ch}</span>
            {f && <span className="font-mono text-[10px] text-brand leading-none mt-0.5 line-through">{f.old}</span>}
            {c !== undefined && <div className="mt-1 h-[3px] w-full bg-line"><div className={clsx("h-full", c > 0.9 ? "bg-ok" : c > 0.7 ? "bg-warn" : "bg-bad")} style={{ width: `${c * 100}%` }} /></div>}
          </div>
        );
      })}
    </div>
  );
}

/* ---------------------------------------------------------------- layout bits */
export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode; icon?: unknown }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3 mb-6">
      <div className="min-w-0">
        <h1 className="text-[28px] font-bold leading-tight tracking-[-0.01em]">{title}</h1>
        {subtitle && <p className="text-sm text-muted mt-1 max-w-2xl">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2 max-w-full min-w-0">{actions}</div>}
    </div>
  );
}

export function Card({ title, subtitle, actions, children, className, pad = true }: {
  title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean;
}) {
  return (
    <section className={clsx("card", className)}>
      {(title || actions) && (
        <header className="flex flex-wrap items-start justify-between gap-3 px-5 pt-4 pb-3">
          <div className="min-w-0">
            {title && <h2 className="text-[15px] font-semibold">{title}</h2>}
            {subtitle && <p className="text-xs text-muted mt-0.5">{subtitle}</p>}
          </div>
          {actions}
        </header>
      )}
      <div className={clsx(pad && "px-5 pb-5", !title && !actions && pad && "pt-5")}>{children}</div>
    </section>
  );
}

/** One labelled figure, shown as a tile. A tone tints the tile only when the figure is about that status. */
export function Kpi({ label, value, hint, tone, extra }: { label: string; value: ReactNode; hint?: ReactNode; icon?: unknown; tone?: string; trend?: ReactNode; extra?: ReactNode }) {
  return (
    <div className={clsx("min-w-0 rounded-md border border-line p-4 flex flex-col", tone && TINT[tone] ? TINT[tone] : "bg-surface")} style={{ boxShadow: "var(--shadow)" }}>
      <div className="text-[13px] font-medium text-muted">{label}</div>
      <div className={clsx("text-[26px] font-bold tnum leading-tight mt-1", tone === "bad" && "text-bad", tone === "warn" && "text-warn")}>{value}</div>
      {hint && <div className="text-xs text-muted mt-1">{hint}</div>}
      {extra && <div className="mt-3">{extra}</div>}
    </div>
  );
}

/** A row of figure tiles. */
export function FigureStrip({ children }: { children: ReactNode }) {
  return <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3">{children}</div>;
}

export function Empty({ title, children, action }: { icon?: unknown; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="py-10 px-6 text-center">
      <p className="font-medium">{title}</p>
      {children && <div className="text-sm text-muted mt-1 max-w-md mx-auto">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Spinner({ className, size = 16, label = "Loading" }: { className?: string; size?: number; label?: string }) {
  return <Loader2 size={size} className={clsx("animate-spin", className)} aria-label={label} role="status" />;
}

export function Segmented<T extends string>({ value, onChange, options, size = "md", label }: {
  value: T; onChange: (v: T) => void; options: { value: T; label: ReactNode; title?: string }[]; size?: "sm" | "md"; label?: string;
}) {
  return (
    <div className="inline-flex max-w-full overflow-x-auto border border-line rounded bg-surface p-0.5 gap-0.5" role="group" aria-label={label}>
      {options.map((o, i) => (
        <button key={o.value} type="button" aria-pressed={value === o.value} title={o.title} onClick={() => onChange(o.value)}
          className={clsx("shrink-0 whitespace-nowrap font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand focus-visible:z-10",
            "rounded-[6px]", size === "sm" ? "px-2.5 py-1 text-xs" : "px-3 py-1 text-sm",
            value === o.value ? "bg-brand text-brand-ink" : "text-muted hover:text-ink hover:bg-raised")}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Switch({ checked, onChange, label, hint }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <div className="flex items-start justify-between gap-4 py-2">
      <span><span className="text-sm font-medium block">{label}</span>{hint && <span className="text-xs text-muted">{hint}</span>}</span>
      <button type="button" role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)}
        className={clsx("relative h-6 w-10 shrink-0 rounded-full border transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand",
          checked ? "bg-brand border-brand" : "bg-raised border-line")}>
        <span className={clsx("absolute top-[3px] h-4 w-4 rounded-full bg-white border border-black/10 transition-[left]", checked ? "left-[19px]" : "left-[3px]")} />
      </button>
    </div>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: ReactNode }) {
  return <label className="block"><span className="label">{label}</span>{children}{hint && <span className="text-xs text-muted mt-1 block">{hint}</span>}</label>;
}

/* ---------------------------------------------------------------- evidence image */
export function AuthImg({ path, alt, className, showHash = false }: { path: string; alt: string; className?: string; showHash?: boolean }) {
  const [state, setState] = useState<{ url?: string; sha?: string; verified?: boolean; err?: string }>({});
  useEffect(() => {
    let alive = true, url: string | undefined;
    setState({});
    authedImage(path).then((r) => { url = r.url; alive && setState(r); }).catch((e) => alive && setState({ err: e.message }));
    return () => { alive = false; if (url) URL.revokeObjectURL(url); };
  }, [path]);
  if (state.err) return <div className={clsx("grid place-items-center bg-raised text-xs text-muted rounded p-4 text-center", className)}>Image not available: {state.err}</div>;
  if (!state.url) return <div className={clsx("skeleton", className)} aria-label="Loading image" />;
  return (
    <figure>
      <img src={state.url} alt={alt} className={clsx("rounded border border-line object-contain bg-black/80", className)} />
      {showHash && state.sha && (
        <figcaption className={clsx("mt-1.5 flex items-center gap-1.5 text-xs", state.verified ? "text-ok" : "text-bad")} title={`SHA-256 ${state.sha}`}>
          {state.verified ? <ShieldCheck size={13} aria-hidden /> : <ShieldAlert size={13} aria-hidden />}
          {state.verified ? "Matches stored SHA-256" : "Does not match stored SHA-256"}
          <span className="font-mono text-muted">{state.sha.slice(0, 12)}</span>
        </figcaption>
      )}
    </figure>
  );
}

/* ---------------------------------------------------------------- drawer & modal (Escape closes, focus returns) */
function useDialog(open: boolean, onClose: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const prev = document.activeElement as HTMLElement | null;
    ref.current?.focus();
    const f = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", f);
    return () => { window.removeEventListener("keydown", f); prev?.focus?.(); };
  }, [open, onClose]);
  return ref;
}

export function Drawer({ open, onClose, children, title, width = "max-w-3xl" }: { open: boolean; onClose: () => void; children: ReactNode; title?: ReactNode; width?: string }) {
  const ref = useDialog(open, onClose);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-black/40" onClick={onClose} />
      <div ref={ref} tabIndex={-1} className={clsx("relative h-full w-full bg-bg border-l border-line shadow-xl overflow-y-auto outline-none", width)}>
        <div className="sticky top-0 z-10 flex items-center justify-between gap-3 px-6 py-3 bg-bg border-b border-line">
          <div className="min-w-0">{title}</div>
          <button className="btn-subtle !px-2" onClick={onClose} aria-label="Close"><X size={18} aria-hidden /></button>
        </div>
        <div className="p-6">{children}</div>
      </div>
    </div>
  );
}

export function Modal({ open, onClose, title, children, footer }: { open: boolean; onClose: () => void; title: string; children: ReactNode; footer?: ReactNode }) {
  const ref = useDialog(open, onClose);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[60] grid place-items-center p-4" role="dialog" aria-modal="true" aria-label={title}>
      <div className="absolute inset-0 bg-black/45" onClick={onClose} />
      <div ref={ref} tabIndex={-1} className="relative card w-full max-w-lg shadow-xl outline-none">
        <div className="flex items-center justify-between px-5 py-3 border-b border-line">
          <h3 className="font-semibold">{title}</h3>
          <button className="btn-subtle !px-1.5" onClick={onClose} aria-label="Close"><X size={16} aria-hidden /></button>
        </div>
        <div className="p-5">{children}</div>
        {footer && <div className="px-5 py-3 border-t border-line flex justify-end gap-2">{footer}</div>}
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------- toasts */
type Toast = { id: number; title: string; body?: ReactNode; tone?: string };
const ToastCtx = createContext<(t: Omit<Toast, "id">) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((t: Omit<Toast, "id">) => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x.slice(-3), { ...t, id }]);
    setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), t.tone === "bad" ? 10000 : 4500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="fixed bottom-4 right-4 z-[70] flex flex-col gap-2 w-[360px] max-w-[calc(100vw-2rem)]" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} role={t.tone === "bad" ? "alert" : "status"}
            className={clsx("card shadow-lg p-3", t.tone === "bad" && "border-bad")}>
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0"><p className={clsx("text-sm font-semibold", t.tone === "bad" && "text-bad")}>{t.title}</p>{t.body && <div className="text-sm text-muted mt-1">{t.body}</div>}</div>
              <button className="text-muted hover:text-ink p-1.5 -m-1" onClick={() => setItems((x) => x.filter((i) => i.id !== t.id))} aria-label="Dismiss notification"><X size={14} aria-hidden /></button>
            </div>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}
