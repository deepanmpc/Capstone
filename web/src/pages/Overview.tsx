import clsx from "clsx";
import { AlertTriangle, Car, CheckCircle2, Cpu, Fingerprint, Gauge, ShieldAlert, Sparkles } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useNavigate } from "react-router-dom";
import { useApp } from "../App";
import { Card, ConfBar, Empty, Kpi, PageHeader, Plate, Segmented, Spinner, StatusChip } from "../components/ui";
import { api } from "../lib/api";
import { axis, seq, SERIES } from "../lib/chart";
import { fmtAgo, ms, REASON_META, STATUS_META } from "../lib/format";
import { useWs } from "../lib/ws";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const STATUS_ORDER = ["accepted_fast", "fallback_resolved", "review_pending", "operator_corrected"] as const;

function Heatmap({ data }: { data: number[][] }) {
  const max = Math.max(1, ...data.flat());
  const [hover, setHover] = useState<{ d: number; h: number } | null>(null);
  return (
    <div>
      <div className="grid gap-[3px]" style={{ gridTemplateColumns: "34px repeat(24, minmax(0,1fr))" }} onMouseLeave={() => setHover(null)}>
        {data.map((row, d) => (
          <div key={d} className="contents">
            <div className="text-[11px] text-muted self-center">{DAYS[d]}</div>
            {row.map((v, h) => (
              <div key={h} onMouseEnter={() => setHover({ d, h })} className={clsx("aspect-square rounded-[4px] border", hover?.d === d && hover?.h === h ? "border-ink" : "border-transparent")}
                style={{ background: v ? seq(v / max) : "rgb(var(--raised))" }} aria-label={`${DAYS[d]} ${h}:00 — ${v} passes`} />
            ))}
          </div>
        ))}
        <div />
        {Array.from({ length: 24 }, (_, h) => <div key={h} className="text-[10px] text-faint text-center">{h % 3 === 0 ? h : ""}</div>)}
      </div>
      <div className="flex items-center justify-between mt-3 text-xs text-muted">
        <span>{hover ? <><b className="text-ink">{data[hover.d][hover.h]}</b> passes · {DAYS[hover.d]} {String(hover.h).padStart(2, "0")}:00–{String(hover.h + 1).padStart(2, "0")}:00 IST</> : "Hover a cell · hours in IST"}</span>
        <span className="flex items-center gap-1.5">0<span className="h-2 w-16 rounded" style={{ background: `linear-gradient(90deg, ${seq(0)}, ${seq(1)})` }} />{max}</span>
      </div>
    </div>
  );
}

function BarList({ items, total }: { items: { label: React.ReactNode; value: number; key: string }[]; total: number }) {
  return (
    <div className="space-y-2.5">
      {items.map((i) => (
        <div key={i.key} className="text-sm">
          <div className="flex justify-between mb-1"><span className="truncate">{i.label}</span><span className="font-mono text-xs text-muted tabular-nums">{i.value} · {total ? Math.round((100 * i.value) / total) : 0}%</span></div>
          <div className="h-1.5 rounded-full bg-raised overflow-hidden"><div className="h-full rounded-full" style={{ width: `${total ? (100 * i.value) / total : 0}%`, background: seq(0.85) }} /></div>
        </div>
      ))}
    </div>
  );
}

export default function Overview() {
  const { openEvent, can } = useApp();
  const nav = useNavigate();
  const [days, setDays] = useState("14");
  const [s, setS] = useState<any>(null);
  const [sys, setSys] = useState<any>(null);
  const [err, setErr] = useState("");
  const last = useRef(0);

  const load = useCallback(() => {
    last.current = Date.now();
    api(`/reports/summary?days=${days}`).then(setS).catch((e) => setErr(e.message));
    api("/system").then(setSys).catch(() => {});
  }, [days]);
  useEffect(load, [load]);
  useWs((m) => { if ((m.type === "event" || m.type === "review") && Date.now() - last.current > 4000) load(); });

  if (err) return <Empty icon={AlertTriangle} title="Could not load overview">{err}</Empty>;
  if (!s) return <div className="grid place-items-center h-80"><Spinner size={22} /></div>;

  const statusTotal = STATUS_ORDER.reduce((a, k) => a + (s.status[k] || 0), 0);
  const reasons = Object.entries(s.route_reasons as Record<string, number>).filter(([k]) => k !== "accept").sort((a, b) => b[1] - a[1]);
  const reasonTotal = reasons.reduce((a, [, v]) => a + v, 0);
  const fp = s.latency?.fast_path, fb = s.latency?.fallback;

  return (
    <div className="space-y-6">
      <PageHeader icon={Gauge} title="Gate overview" subtitle="Vehicle passes, recognition quality and system health"
        actions={<Segmented value={days} onChange={setDays} options={[{ value: "1", label: "24 h" }, { value: "7", label: "7 days" }, { value: "14", label: "14 days" }, { value: "30", label: "30 days" }]} />} />

      {s.events === 0 && (
        <div className="card p-5 flex flex-wrap items-center justify-between gap-4 border-brand/30 bg-brand/5">
          <div><p className="font-semibold">No vehicle passes recorded yet</p><p className="text-sm text-muted">Start the simulated gate camera, upload an image or video, or seed demo history from Settings.</p></div>
          <div className="flex gap-2">
            <button className="btn-primary" onClick={() => nav("/live")}>Open live gate</button>
            {can("operator") && <button className="btn-ghost" onClick={() => nav("/recognize")}>Recognition lab</button>}
          </div>
        </div>
      )}

      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-4">
        <Kpi label="Vehicle passes" value={s.events} icon={Car} hint={`${s.events_today} today`} />
        <Kpi label="Unique plates" value={s.unique_plates} icon={Fingerprint} tone="info" hint={`${s.events ? (s.events / Math.max(1, s.unique_plates)).toFixed(1) : 0} passes / plate`} />
        <Kpi label="Auto-accepted" value={`${s.auto_accept_rate}%`} icon={CheckCircle2} tone="ok" hint="fast path + fallback resolved" />
        <Kpi label="Fallback rate" value={`${s.fallback_rate}%`} icon={Sparkles} tone={s.fallback_rate <= 25 ? "vlm" : "warn"} hint="of crops · target ≤ 25%" />
        <button className="text-left grid rounded-2xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/70" onClick={() => can("operator") && nav("/review")}><Kpi label="Awaiting review" value={s.review_pending} icon={AlertTriangle} tone="warn" hint="all time · open queue →" /></button>
        <button className="text-left grid rounded-2xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/70" onClick={() => can("operator") && nav("/watchlist")}><Kpi label="Open alerts" value={s.alerts_unacked} icon={ShieldAlert} tone={s.alerts_unacked ? "bad" : "muted"} hint="watch / deny list hits" /></button>
      </div>

      <div className="grid xl:grid-cols-[2fr_1fr] gap-6">
        <Card title="Daily passes by decision" subtitle="How each pass was resolved — fast path, fallback, human review">
          <div className="h-[260px]">
            <ResponsiveContainer>
              <BarChart data={s.series} barCategoryGap="22%" margin={{ left: -18, right: 4, top: 8 }}>
                <CartesianGrid vertical={false} strokeDasharray="3 3" />
                <XAxis dataKey="date" {...axis} tickFormatter={(d) => d.slice(5)} />
                <YAxis {...axis} allowDecimals={false} axisLine={false} />
                <Tooltip cursor={{ fill: "rgb(var(--raised))" }} labelFormatter={(d) => new Date(d).toDateString()} formatter={(v: any, k: any) => [v, STATUS_META[k]?.label ?? k]} />
                <Legend formatter={(k) => <span className="text-xs text-muted">{STATUS_META[k]?.label ?? k}</span>} iconType="circle" iconSize={8} />
                {STATUS_ORDER.map((k, i) => <Bar key={k} dataKey={k} stackId="a" fill={SERIES[k]} stroke="rgb(var(--surface))" strokeWidth={1}
                  radius={i === STATUS_ORDER.length - 1 ? [4, 4, 0, 0] : 0} maxBarSize={34} />)}
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>
        <Card title="Decision mix" subtitle={`${statusTotal} passes in window`}>
          <div className="flex h-3 rounded-full overflow-hidden gap-[2px] mb-5">
            {STATUS_ORDER.map((k) => s.status[k] ? <div key={k} style={{ width: `${(100 * s.status[k]) / statusTotal}%`, background: SERIES[k] }} title={`${STATUS_META[k].label}: ${s.status[k]}`} /> : null)}
          </div>
          <div className="space-y-3">
            {STATUS_ORDER.map((k) => (
              <div key={k} className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2.5"><span className="h-2.5 w-2.5 rounded-full" style={{ background: SERIES[k] }} /><StatusChip status={k} /></div>
                <span className="font-mono text-sm tabular-nums">{s.status[k] || 0} <span className="text-muted text-xs">({statusTotal ? Math.round((100 * (s.status[k] || 0)) / statusTotal) : 0}%)</span></span>
              </div>
            ))}
          </div>
          <div className="mt-5 pt-4 border-t border-line">
            <div className="h-title mb-3">Why frames escalated</div>
            {reasons.length ? <BarList total={reasonTotal} items={reasons.map(([k, v]) => ({ key: k, label: REASON_META[k] ?? k, value: v }))} /> : <p className="text-sm text-muted">No escalations in this window.</p>}
          </div>
        </Card>
      </div>

      <div className="grid xl:grid-cols-[1.6fr_1fr_1fr] gap-6">
        <Card title="Traffic by hour" subtitle="Passes per weekday × hour"><Heatmap data={s.hourly} /></Card>
        <Card title="Registration states" subtitle="From the plate's state code">
          {s.states.length ? <BarList total={s.events} items={s.states.slice(0, 7).map((x: any) => ({ key: x.code, label: <><b className="font-mono mr-2">{x.code}</b><span className="text-muted">{x.name}</span></>, value: x.count }))} /> : <p className="text-sm text-muted">No data</p>}
        </Card>
        <Card title="Frequent vehicles" subtitle="Most passes in window">
          {s.top_plates.length ? (
            <div className="space-y-2">{s.top_plates.slice(0, 6).map((p: any) => (
              <button key={p.plate} onClick={() => nav(`/events?plate=${p.plate}`)} className="w-full flex items-center justify-between rounded-xl px-2 py-1.5 hover:bg-raised">
                <Plate display={p.plate_display} size="sm" /><span className="font-mono text-sm">{p.count}×</span>
              </button>))}</div>
          ) : <p className="text-sm text-muted">No data</p>}
        </Card>
      </div>

      <div className="grid xl:grid-cols-[2fr_1fr] gap-6">
        <Card title="Latest passes" actions={<button className="btn-subtle !py-1 text-xs" onClick={() => nav("/events")}>All events →</button>} pad={false}>
          {s.recent.length ? (
            <div className="divide-y divide-line">
              {s.recent.slice(0, 8).map((e: any) => (
                <button key={e.id} onClick={() => openEvent(e.id)} className="w-full grid grid-cols-[auto_1fr_auto] sm:grid-cols-[auto_1fr_120px_auto] items-center gap-4 px-5 py-3 hover:bg-raised text-left">
                  <Plate display={e.plate_display} size="sm" valid={e.valid} />
                  <div className="min-w-0 text-sm"><div className="truncate">{e.camera_name}</div><div className="text-xs text-muted capitalize">{e.direction} · {fmtAgo(e.first_seen)}</div></div>
                  <ConfBar value={e.confidence} className="hidden sm:flex" />
                  <StatusChip status={e.status} />
                </button>
              ))}
            </div>
          ) : <Empty title="No passes yet" />}
        </Card>
        <Card title="System health" subtitle={sys ? `${sys.ocr_engine} · ${sys.detector}` : ""}>
          {sys ? (
            <div className="space-y-4 text-sm">
              {[{ l: "Fast-path latency (p95)", v: fp?.p95, t: 150, n: "per crop · target ≤ 150 ms on GPU edge" }, { l: "Fallback latency (p95)", v: fb?.p95, t: 2500, n: "per call · target ≤ 2.5 s" }].map((x) => (
                <div key={x.l}>
                  <div className="flex justify-between"><span className="text-muted">{x.l}</span><span className={clsx("font-mono", x.v !== undefined && (x.v <= x.t ? "text-ok" : "text-warn"))}>{x.v !== undefined ? ms(x.v) : "—"}</span></div>
                  <div className="text-[11px] text-faint">{x.n}</div>
                </div>
              ))}
              <div className="flex justify-between items-center"><span className="text-muted">Fallback reader</span>
                <span className={clsx("chip", sys.fallback.breaker.state === "closed" ? "text-ok border-ok/30 bg-ok/10" : "text-bad border-bad/30 bg-bad/10")}>
                  <Cpu size={12} />{sys.fallback.label} · {sys.fallback.breaker.state}</span></div>
              <div className="flex justify-between"><span className="text-muted">Active streams</span><span className="font-mono">{sys.streams}</span></div>
              <div className="rounded-xl bg-raised border border-line p-3 font-mono text-[11px] text-muted space-y-0.5 break-all">
                {Object.entries(sys.versions).map(([k, v]) => <div key={k}><span className="text-faint">{k}:</span> {String(v)}</div>)}
              </div>
            </div>
          ) : <Spinner />}
        </Card>
      </div>
    </div>
  );
}
