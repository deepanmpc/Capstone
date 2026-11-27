import clsx from "clsx";
import { AlertTriangle, CheckCircle2, Info, Loader2, ShieldCheck, ShieldAlert, Sparkles, UserCheck, X } from "lucide-react";
import { createContext, ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { authedImage } from "../lib/api";
import { REASON_META, STATUS_META, SOURCE_META, splitPlate } from "../lib/format";

/* ---------------------------------------------------------------- plate */
export function Plate({ display, size = "md", valid = true, commercial = false, className }: {
  display: string; size?: "sm" | "md" | "lg" | "xl"; valid?: boolean; commercial?: boolean; className?: string;
}) {
  const fs = { sm: 13, md: 17, lg: 26, xl: 40 }[size];
  const parts = splitPlate(display);
  return (
    <span className={clsx("plate", !valid && "invalid", commercial && "commercial", className)} style={{ fontSize: fs }}
      aria-label={`Plate ${display}`}>
      <span className="ind" style={{ fontSize: fs * 0.34, padding: `0 ${fs * 0.18}px` }}><i />I<br />N<br />D</span>
      <span style={{ padding: `${fs * 0.28}px ${fs * 0.5}px` }}>{parts.length ? parts.join(" ") : "— — —"}</span>
    </span>
  );
}

/* ---------------------------------------------------------------- chips */
const TONE: Record<string, string> = {
  ok: "text-ok border-ok/30 bg-ok/10", vlm: "text-vlm border-vlm/30 bg-vlm/10", warn: "text-warn border-warn/30 bg-warn/10",
  info: "text-info border-info/30 bg-info/10", bad: "text-bad border-bad/30 bg-bad/10", muted: "text-muted border-line bg-raised",
  brand: "text-brand border-brand/30 bg-brand/10",
};
const STATUS_ICON: Record<string, any> = { accepted_fast: CheckCircle2, fallback_resolved: Sparkles, review_pending: AlertTriangle, operator_corrected: UserCheck };

export function Chip({ tone = "muted", children, className, title }: { tone?: string; children: ReactNode; className?: string; title?: string }) {
  return <span title={title} className={clsx("chip", TONE[tone], className)}>{children}</span>;
}

export function StatusChip({ status, className }: { status: string; className?: string }) {
  const m = STATUS_META[status] ?? { label: status, tone: "muted", desc: "" };
  const Icon = STATUS_ICON[status] ?? Info;
  return <Chip tone={m.tone} className={className} title={m.desc}><Icon size={12} aria-hidden />{m.label}</Chip>;
}

export function ReasonChip({ reason }: { reason: string }) {
  if (!reason || reason === "accept") return <Chip tone="muted">Fast path</Chip>;
  return <Chip tone={reason === "grammar" || reason === "corrected" ? "bad" : reason === "disagree" ? "info" : "warn"}>{REASON_META[reason] ?? reason}</Chip>;
}

export function SourceChip({ source }: { source: string }) {
  const tone = source === "vlm" || source === "ensemble" ? "vlm" : source === "operator" ? "info" : source === "fused" ? "brand" : "muted";
  return <Chip tone={tone}>{SOURCE_META[source] ?? source}</Chip>;
}

/* ---------------------------------------------------------------- confidence */
export function ConfBar({ value, threshold, className, showLabel = true }: { value: number; threshold?: number; className?: string; showLabel?: boolean }) {
  const v = Math.max(0, Math.min(1, value || 0));
  const tone = threshold !== undefined ? (v >= threshold ? "bg-ok" : v >= threshold - 0.15 ? "bg-warn" : "bg-bad") : v >= 0.85 ? "bg-ok" : v >= 0.7 ? "bg-warn" : "bg-bad";
  return (
    <div className={clsx("flex items-center gap-2", className)}>
      <div className="relative h-1.5 flex-1 rounded-full bg-raised overflow-hidden min-w-[48px]" role="meter" aria-valuenow={Math.round(v * 100)} aria-valuemin={0} aria-valuemax={100} aria-label="Confidence">
        <div className={clsx("h-full rounded-full", tone)} style={{ width: `${v * 100}%` }} />
        {threshold !== undefined && <div className="absolute top-[-2px] bottom-[-2px] w-[2px] bg-ink/70" style={{ left: `${threshold * 100}%` }} title={`threshold ${threshold}`} />}
      </div>
      {showLabel && <span className="font-mono text-xs tabular-nums text-muted w-10 text-right">{(v * 100).toFixed(0)}%</span>}
    </div>
  );
}

/** per-character confidence strip */
export function CharConf({ text, conf, fixes = [] }: { text: string; conf?: number[]; fixes?: { pos: number; old: string; new: string }[] }) {
  const fixed = new Map(fixes.map((f) => [f.pos, f]));
  return (
    <div className="flex flex-wrap gap-1">
      {text.split("").map((ch, i) => {
        const c = conf && conf[i] !== undefined && conf[i] >= 0 ? conf[i] : undefined;
        const f = fixed.get(i);
        return (
          <div key={i} className={clsx("flex flex-col items-center rounded-lg border px-1.5 pt-1 pb-0.5 min-w-[28px]",
            f ? "border-brand/60 bg-brand/10" : "border-line bg-raised")} title={f ? `corrected ${f.old} → ${f.new}` : c !== undefined ? `p=${c.toFixed(3)}` : ""}>
            <span className="font-mono font-bold text-base leading-none">{ch}</span>
            {f && <span className="font-mono text-[10px] text-brand leading-none mt-0.5 line-through decoration-brand/80">{f.old}</span>}
            {c !== undefined && <div className="mt-1 h-1 w-full rounded bg-line overflow-hidden"><div className={clsx("h-full", c > 0.9 ? "bg-ok" : c > 0.7 ? "bg-warn" : "bg-bad")} style={{ width: `${c * 100}%` }} /></div>}
          </div>
        );
      })}
    </div>
  );
}

/* ---------------------------------------------------------------- layout bits */
export function PageHeader({ title, subtitle, actions, icon: Icon }: { title: string; subtitle?: ReactNode; actions?: ReactNode; icon?: any }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4 mb-6">
      <div className="flex items-center gap-3">
        {Icon && <div className="h-10 w-10 rounded-xl bg-brand/12 text-brand grid place-items-center border border-brand/25"><Icon size={20} /></div>}
        <div>
          <h1 className="text-[22px] font-semibold tracking-tight">{title}</h1>
          {subtitle && <p className="text-sm text-muted mt-0.5">{subtitle}</p>}
        </div>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Card({ title, subtitle, actions, children, className, pad = true }: {
  title?: ReactNode; subtitle?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; pad?: boolean;
}) {
  return (
    <section className={clsx("card", className)}>
      {(title || actions) && (
        <header className="flex items-start justify-between gap-3 px-5 pt-4 pb-3">
          <div>
            {title && <h2 className="text-sm font-semibold">{title}</h2>}
            {subtitle && <p className="text-xs text-muted mt-0.5">{subtitle}</p>}
          </div>
          {actions}
        </header>
      )}
      <div className={clsx(pad && "px-5 pb-5", !title && !actions && pad && "pt-5")}>{children}</div>
    </section>
  );
}

export function Kpi({ label, value, hint, icon: Icon, tone = "brand", trend }: { label: string; value: ReactNode; hint?: ReactNode; icon?: any; tone?: string; trend?: ReactNode }) {
  return (
    <div className="card p-4 flex flex-col gap-3 min-w-0 h-full">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-muted">{label}</span>
        {Icon && <span className={clsx("h-8 w-8 rounded-lg grid place-items-center border", TONE[tone])}><Icon size={16} /></span>}
      </div>
      <div className="text-[28px] leading-none font-semibold tracking-tight tabular-nums">{value}</div>
      {(hint || trend) && <div className="text-xs text-muted flex items-center gap-2">{trend}{hint}</div>}
    </div>
  );
}

export function Empty({ icon: Icon = Info, title, children }: { icon?: any; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-12 px-6">
      <div className="h-12 w-12 rounded-2xl bg-raised border border-line grid place-items-center text-muted mb-3"><Icon size={22} /></div>
      <p className="font-medium">{title}</p>
      {children && <div className="text-sm text-muted mt-1 max-w-md">{children}</div>}
    </div>
  );
}

export function Spinner({ className, size = 16 }: { className?: string; size?: number }) {
  return <Loader2 size={size} className={clsx("animate-spin", className)} aria-label="Loading" />;
}

export function Segmented<T extends string>({ value, onChange, options, size = "md" }: {
  value: T; onChange: (v: T) => void; options: { value: T; label: ReactNode; title?: string }[]; size?: "sm" | "md";
}) {
  return (
    <div className="inline-flex rounded-xl border border-line bg-raised p-0.5" role="tablist">
      {options.map((o) => (
        <button key={o.value} role="tab" aria-selected={value === o.value} title={o.title} onClick={() => onChange(o.value)}
          className={clsx("rounded-[10px] font-medium transition", size === "sm" ? "px-2.5 py-1 text-xs" : "px-3 py-1.5 text-sm",
            value === o.value ? "bg-surface text-ink shadow-sm border border-line" : "text-muted hover:text-ink border border-transparent")}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Switch({ checked, onChange, label, hint }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <label className="flex items-start justify-between gap-4 py-2 cursor-pointer">
      <span><span className="text-sm font-medium block">{label}</span>{hint && <span className="text-xs text-muted">{hint}</span>}</span>
      <button type="button" role="switch" aria-checked={checked} onClick={() => onChange(!checked)}
        className={clsx("relative h-6 w-11 shrink-0 rounded-full transition border", checked ? "bg-brand border-brand" : "bg-raised border-line")}>
        <span className={clsx("absolute top-0.5 h-[18px] w-[18px] rounded-full bg-white shadow transition", checked ? "left-[22px]" : "left-0.5")} />
      </button>
    </label>
  );
}

export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: ReactNode }) {
  return <label className="block"><span className="label">{label}</span>{children}{hint && <span className="text-[11px] text-faint mt-1 block">{hint}</span>}</label>;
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
  if (state.err) return <div className={clsx("grid place-items-center bg-raised text-xs text-muted rounded-xl p-4 text-center", className)}>{state.err}</div>;
  if (!state.url) return <div className={clsx("skeleton", className)} />;
  return (
    <div className="relative">
      <img src={state.url} alt={alt} className={clsx("rounded-xl border border-line object-contain bg-black/40", className)} />
      {showHash && state.sha && (
        <div className={clsx("absolute left-2 bottom-2 chip backdrop-blur", state.verified ? TONE.ok : TONE.bad)} title={`SHA-256 ${state.sha}`}>
          {state.verified ? <ShieldCheck size={12} /> : <ShieldAlert size={12} />}{state.verified ? "Hash verified" : "Hash mismatch"} · {state.sha.slice(0, 10)}…
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------- drawer & modal */
export function Drawer({ open, onClose, children, title, width = "max-w-3xl" }: { open: boolean; onClose: () => void; children: ReactNode; title?: ReactNode; width?: string }) {
  useEffect(() => {
    if (!open) return;
    const f = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-black/50 backdrop-blur-[2px]" onClick={onClose} />
      <div className={clsx("relative h-full w-full bg-bg border-l border-line shadow-2xl overflow-y-auto animate-slide-in", width)}>
        <div className="sticky top-0 z-10 flex items-center justify-between gap-3 px-6 py-4 bg-bg/90 backdrop-blur border-b border-line">
          <div className="min-w-0">{title}</div>
          <button className="btn-subtle !p-2" onClick={onClose} aria-label="Close"><X size={18} /></button>
        </div>
        <div className="p-6">{children}</div>
      </div>
    </div>
  );
}

export function Modal({ open, onClose, title, children, footer }: { open: boolean; onClose: () => void; title: string; children: ReactNode; footer?: ReactNode }) {
  useEffect(() => {
    if (!open) return;
    const f = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[60] grid place-items-center p-4" role="dialog" aria-modal="true" aria-label={title}>
      <div className="absolute inset-0 bg-black/55 backdrop-blur-[2px]" onClick={onClose} />
      <div className="relative card w-full max-w-lg animate-slide-in">
        <div className="flex items-center justify-between px-5 py-4 border-b border-line">
          <h3 className="font-semibold">{title}</h3>
          <button className="btn-subtle !p-1.5" onClick={onClose} aria-label="Close"><X size={16} /></button>
        </div>
        <div className="p-5">{children}</div>
        {footer && <div className="px-5 py-4 border-t border-line flex justify-end gap-2">{footer}</div>}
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
    setItems((x) => [...x.slice(-4), { ...t, id }]);
    setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), t.tone === "bad" ? 9000 : 4500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="fixed top-4 right-4 z-[70] flex flex-col gap-2 w-[360px] max-w-[calc(100vw-2rem)]" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={clsx("card p-3.5 animate-slide-in border-l-4", t.tone === "bad" ? "border-l-bad" : t.tone === "ok" ? "border-l-ok" : t.tone === "warn" ? "border-l-warn" : "border-l-brand")}>
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0"><p className="text-sm font-semibold">{t.title}</p>{t.body && <div className="text-sm text-muted mt-1">{t.body}</div>}</div>
              <button className="text-muted hover:text-ink" onClick={() => setItems((x) => x.filter((i) => i.id !== t.id))} aria-label="Dismiss"><X size={14} /></button>
            </div>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}
