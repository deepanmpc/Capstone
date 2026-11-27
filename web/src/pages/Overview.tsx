import clsx from "clsx";
import { CheckCircle2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useNavigate } from "react-router-dom";
import { useApp } from "../App";
import { assistantStatus } from "../components/AskImage";
import { Card, Chip, ConfBar, Empty, Kpi, PageHeader, Plate, Segmented, Spinner, StatusChip } from "../components/ui";
import { api } from "../lib/api";
import { axis, seq, SERIES } from "../lib/chart";
import { fmtAgo, fmtTime, ms, REASON_META, STATUS_META } from "../lib/format";
import { useWs, useWsStatus } from "../lib/ws";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const STATUS_ORDER = ["accepted_fast", "fallback_resolved", "review_pending", "operator_corrected"] as const;
const SEVERITY: Record<string, { label: string; tone: string; rank: number }> = {
  critical: { label: "Critical", tone: "bad", rank: 0 }, warning: { label: "Warning", tone: "warn", rank: 1 }, info: { label: "Info", tone: "info", rank: 2 },
};

/* ------------------------------------------------------------------ small pieces */
function Spark({ values, label }: { values: number[]; label: string }) {
  if (values.length < 2) return null;
  const max = Math.max(1, ...values), w = 120, h = 32;
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * w},${h - (v / max) * (h - 4) - 2}`).join(" ");
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="w-full h-8" role="img" aria-label={label} preserveAspectRatio="none">
      <polyline points={pts} fill="none" stroke="rgb(var(--brand))" strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
    </svg>
  );
}

function Meter({ value, target, good = "low" }: { value: number; target?: number; good?: "low" | "high" }) {
  const v = Math.max(0, Math.min(100, value));
  const ok = target === undefined ? true : good === "low" ? v <= target : v >= target;
  return (
    <div className="relative h-2 rounded-full bg-surface/70 border border-line overflow-hidden" aria-hidden>
      <div className={clsx("h-full rounded-full", ok ? "bg-ok" : "bg-warn")} style={{ width: `${v}%` }} />
      {target !== undefined && <div className="absolute -top-px -bottom-px w-0.5 bg-ink" style={{ left: `${target}%` }} />}
    </div>
  );
}

function Heatmap({ data }: { data: number[][] }) {
  const max = Math.max(1, ...data.flat());
  const [hover, setHover] = useState<{ d: number; h: number } | null>(null);
  return (
    <div>
      <div className="grid gap-[3px]" style={{ gridTemplateColumns: "32px repeat(24, minmax(0,1fr))" }} onMouseLeave={() => setHover(null)}>
        {data.map((row, d) => (
          <div key={d} className="contents">
            <div className="text-xs text-muted self-center">{DAYS[d]}</div>
            {row.map((v, h) => (
              <div key={h} onMouseEnter={() => setHover({ d, h })} className={clsx("aspect-square rounded-[3px] border", hover?.d === d && hover?.h === h ? "border-ink" : "border-transparent")}
                style={{ background: v ? seq(v / max) : "rgb(var(--raised))" }} role="img" aria-label={`${DAYS[d]} ${h}:00, ${v} passes`} />
            ))}
          </div>
        ))}
        <div />
        {Array.from({ length: 24 }, (_, h) => <div key={h} className="text-[10px] text-muted text-center tnum">{h % 6 === 0 ? h : ""}</div>)}
      </div>
      <p className="mt-2 text-xs text-muted h-4">
        {hover ? <><b className="text-ink tnum">{data[hover.d][hover.h]}</b> passes on {DAYS[hover.d]} between {String(hover.h).padStart(2, "0")}:00 and {String(hover.h + 1).padStart(2, "0")}:00</> : `Darker is busier. Busiest hour: ${max} passes.`}
      </p>
    </div>
  );
}

function BarList({ items, total }: { items: { label: React.ReactNode; value: number; key: string }[]; total: number }) {
  return (
    <ul className="space-y-3">
      {items.map((i) => (
        <li key={i.key} className="text-sm">
          <div className="flex justify-between gap-3"><span className="truncate">{i.label}</span><span className="text-xs text-muted tnum">{i.value} ({total ? Math.round((100 * i.value) / total) : 0}%)</span></div>
          <div className="h-1.5 rounded-full bg-raised mt-1.5 overflow-hidden"><div className="h-full rounded-full" style={{ width: `${total ? (100 * i.value) / total : 0}%`, background: seq(0.85) }} /></div>
        </li>
      ))}
    </ul>
  );
}

interface Attention { key: string; severity: keyof typeof SEVERITY; title: React.ReactNode; meta: string; action: string; go: () => void }

/* ------------------------------------------------------------------ page */
export default function Overview() {
  const { openEvent, can } = useApp();
  const nav = useNavigate();
  const ws = useWsStatus();
  const [days, setDays] = useState("14");
  const [s, setS] = useState<any>(null);
  const [sys, setSys] = useState<any>(null);
  const [cams, setCams] = useState<any[]>([]);
  const [alerts, setAlerts] = useState<any[]>([]);
  const [oldest, setOldest] = useState<any>(null);
  const [assist, setAssist] = useState<any>(null);
  const [updated, setUpdated] = useState<Date | null>(null);
  const [err, setErr] = useState("");
  const last = useRef(0);

  const load = useCallback(() => {
    last.current = Date.now();
    api(`/reports/summary?days=${days}`).then((d) => { setS(d); setErr(""); setUpdated(new Date()); }).catch((e) => setErr(e.message));
    api("/system").then(setSys).catch(() => {});
    api<any[]>("/cameras").then((c) => setCams(c.filter((x) => x.kind !== "upload"))).catch(() => {});
    if (can("viewer")) api<any[]>("/alerts?unacked=true&limit=4").then(setAlerts).catch(() => {});
    if (can("operator")) api<any>("/review-queue?limit=1").then((r) => setOldest(r.items[0] ?? null)).catch(() => {});
  }, [days, can]);
  useEffect(load, [load]);
  useEffect(() => { assistantStatus().then(setAssist); }, []);
  useWs((m) => { if (["event", "review", "alert", "alert_ack", "deleted", "stream"].includes(m.type) && Date.now() - last.current > 4000) load(); });

  if (err) return <Card><Empty title="The overview could not be loaded">{err}. Check that the backend is running, then reload.</Empty></Card>;
  if (!s) return <div className="grid place-items-center h-80"><Spinner size={22} label="Loading overview" /></div>;

  const windowLabel = days === "1" ? "last 24 hours" : `last ${days} days`;
  const statusTotal = STATUS_ORDER.reduce((a, k) => a + (s.status[k] || 0), 0);
  const reasons = Object.entries(s.route_reasons as Record<string, number>).filter(([k]) => k !== "accept").sort((a, b) => b[1] - a[1]);
  const reasonTotal = reasons.reduce((a, [, v]) => a + v, 0);
  const daily = s.series.map((d: any) => STATUS_ORDER.reduce((a, k) => a + (d[k] || 0), 0));
  const fp = s.latency?.fast_path, fb = s.latency?.fallback;

  // ---- what needs a person, most severe first
  const attention: Attention[] = [];
  for (const a of alerts) {
    attention.push({ key: `a${a.id}`, severity: a.list_type === "deny" ? "critical" : a.list_type === "rule" ? "info" : "warning",
      title: <span className="inline-flex flex-wrap items-center gap-2">{a.list_type === "deny" ? "Deny-list vehicle" : a.list_type === "rule" ? "Watch rule matched" : "Watch-list vehicle"} <Plate display={a.plate_display} size="sm" /></span>,
      meta: `${a.camera_name} · ${a.note || "no note"} · ${fmtAgo(a.created_at)}`, action: "View evidence", go: () => openEvent(a.event_id) });
  }
  if (s.review_pending > 0) {
    attention.push({ key: "review", severity: s.review_pending > 20 ? "warning" : "info",
      title: `${s.review_pending} read${s.review_pending === 1 ? "" : "s"} waiting for review`,
      meta: oldest ? `Oldest: ${oldest.plate_display} at ${oldest.camera_name}, ${fmtAgo(oldest.first_seen)}` : "Uncertain or invalid reads are not trusted automatically",
      action: "Open review queue", go: () => nav("/review") });
  }
  if (sys && sys.fallback.breaker.state !== "closed") {
    attention.push({ key: "breaker", severity: "critical", title: "Fallback reader paused after repeated failures",
      meta: `${sys.fallback.label}: hard plates go straight to review until it recovers`, action: "Check settings", go: () => nav("/settings?tab=fallback") });
  }
  for (const c of cams.filter((c) => c.stream_error)) {
    attention.push({ key: `c${c.id}`, severity: "warning", title: `${c.name}: ${c.stream_error}`, meta: c.location || "Camera stream",
      action: "Open live camera", go: () => nav("/live") });
  }
  if (s.fallback_rate > 25 && s.events > 0) {
    attention.push({ key: "fbrate", severity: "info", title: `Fallback rate ${s.fallback_rate}% is above the 25% target`,
      meta: "More crops than planned need the slower reader; check thresholds against real data", action: "See evaluation", go: () => nav("/evaluation") });
  }
  attention.sort((a, b) => SEVERITY[a.severity].rank - SEVERITY[b.severity].rank);

  const health = [
    ...cams.map((c) => ({ name: c.name, detail: c.running ? `${c.fps ?? 0} frames/s${c.clip ? ` · ${c.clip}` : ""}` : c.kind === "folder" ? `${c.clips ?? 0} recorded clips` : c.location,
      state: c.stream_error ? "Error" : c.running ? "Streaming" : "Stopped", tone: c.stream_error ? "bad" : c.running ? "ok" : "muted" })),
    ...(sys ? [
      { name: "Primary OCR", detail: sys.versions.ocr, state: "Ready", tone: "ok" },
      { name: "Fallback reader", detail: sys.fallback.label, state: sys.fallback.breaker.state === "closed" ? (sys.fallback.provider === "none" ? "Disabled" : "Ready") : "Paused",
        tone: sys.fallback.breaker.state === "closed" ? (sys.fallback.provider === "none" ? "muted" : "ok") : "bad" },
    ] : []),
    ...(assist ? [{ name: "Assistant", detail: assist.provider === "openai_compatible" ? assist.model : "offline parser", state: assist.provider === "openai_compatible" ? "Model" : "Offline", tone: assist.provider === "openai_compatible" ? "ok" : "info" }] : []),
    { name: "Live updates", detail: "events and alerts to this browser", state: ws === "open" ? "Connected" : "Reconnecting", tone: ws === "open" ? "ok" : "warn" },
  ];
  const healthy = health.filter((h) => h.tone === "ok").length;

  return (
    <div className="space-y-6">
      <PageHeader title="Overview" subtitle="What needs attention at the gate, then how recognition is holding up."
        actions={<>
          {updated && <span className="chip text-muted bg-surface border-line">Updated {updated.toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false })} IST</span>}
          <Segmented label="Time window" value={days} onChange={setDays} options={[{ value: "1", label: "24 h" }, { value: "7", label: "7 days" }, { value: "14", label: "14 days" }, { value: "30", label: "30 days" }]} />
        </>} />

      {s.synthetic_events > 0 && (
        <p className="text-sm rounded border border-warn/30 bg-t-warn text-ink px-4 py-2.5">
          <b>{s.synthetic_events} of {s.events}</b> passes in this window are synthetic (demo seed or demo camera). They show how the system behaves, not how a real gate performs.
        </p>
      )}

      <div className="grid xl:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)] gap-6 items-start">
        <Card title={<span className="flex items-center gap-2">Needs attention <span className="chip text-muted bg-raised border-line">{attention.length}</span></span>}
          actions={can("operator") && <button className="btn-ghost !py-1 text-xs" onClick={() => nav("/watchlist")}>All alerts</button>} pad={false}>
          {attention.length === 0 ? (
            <div className="px-5 pb-6 pt-1 flex items-center gap-3 text-sm"><CheckCircle2 size={20} className="text-ok" aria-hidden />
              <span>Nothing needs attention. No open alerts, no reads waiting for review, and every component is running.</span></div>
          ) : (
            <ul className="px-3 pb-3 space-y-2">
              {attention.map((a) => (
                <li key={a.key} className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded border border-line bg-raised/60 px-3 py-2.5">
                  <Chip tone={SEVERITY[a.severity].tone} className="w-[72px] justify-center">{SEVERITY[a.severity].label}</Chip>
                  <div className="flex-1 min-w-[220px]">
                    <div className="text-sm font-semibold">{a.title}</div>
                    <div className="text-xs text-muted mt-0.5">{a.meta}</div>
                  </div>
                  <button className="btn-ghost !py-1 text-xs" onClick={a.go}>{a.action}</button>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card title="Gate health" actions={<span className="text-xs text-muted">{healthy} of {health.length} ready</span>} pad={false}>
          <ul className="px-3 pb-3 space-y-2">
            {health.map((h) => (
              <li key={h.name} className="flex items-center justify-between gap-3 rounded border border-line px-3 py-2.5">
                <div className="min-w-0">
                  <div className="text-sm font-semibold truncate">{h.name}</div>
                  <div className="text-xs text-muted truncate" title={h.detail}>{h.detail}</div>
                </div>
                <Chip tone={h.tone}>{h.state}</Chip>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <Kpi label={`Vehicle passes, ${windowLabel}`} value={s.events.toLocaleString()} hint={`${s.events_today} today · ${s.unique_plates} different plates`}
          tone="brand" extra={<Spark values={daily} label={`Passes per day over the ${windowLabel}`} />} />
        <Kpi label="Accepted without a person" value={`${s.auto_accept_rate}%`} hint="fast path or fallback resolved" tone="ok"
          extra={<Meter value={s.auto_accept_rate} />} />
        <Kpi label="Crops sent to the fallback" value={`${s.fallback_rate}%`} hint="target 25% or less (line)" tone="vlm"
          extra={<Meter value={s.fallback_rate} target={25} good="low" />} />
        <Kpi label="Reads waiting for review" value={s.review_pending} hint={`${s.alerts_unacked} open watchlist alerts`} tone="warn"
          extra={<Meter value={statusTotal ? (100 * (s.status.review_pending || 0)) / statusTotal : 0} />} />
      </div>

      <div className="grid xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] gap-6 items-start">
        <Card title="How was each day's traffic resolved?" subtitle={`Passes per day, ${windowLabel}, by decision`}>
          <div className="h-[260px]">
            <ResponsiveContainer>
              <BarChart data={s.series} barCategoryGap="28%" margin={{ left: -20, right: 4, top: 6 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="date" {...axis} tickFormatter={(d) => d.slice(8) + "/" + d.slice(5, 7)} />
                <YAxis {...axis} allowDecimals={false} axisLine={false} />
                <Tooltip cursor={{ fill: "rgb(var(--raised))" }} labelFormatter={(d) => new Date(d).toDateString()} formatter={(v: any, k: any) => [v, STATUS_META[k]?.label ?? k]} />
                <Legend formatter={(k) => <span className="text-xs text-muted">{STATUS_META[k]?.label ?? k}</span>} iconType="circle" iconSize={8} />
                {STATUS_ORDER.map((k, i) => <Bar key={k} dataKey={k} stackId="a" fill={SERIES[k]} stroke="rgb(var(--surface))" strokeWidth={1}
                  radius={i === STATUS_ORDER.length - 1 ? [4, 4, 0, 0] : 0} maxBarSize={28} />)}
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>
        <Card title="Why were reads escalated?" subtitle="First failing check, per pass">
          {reasons.length ? <BarList total={reasonTotal} items={reasons.map(([k, v]) => ({ key: k, label: REASON_META[k] ?? k, value: v }))} />
            : <p className="text-sm text-muted">Nothing was escalated in this window.</p>}
          <div className="mt-5 pt-4 border-t border-line grid grid-cols-2 gap-4 text-sm">
            <div><div className="text-xs text-muted">Fast path, p95</div><div className="font-semibold tnum mt-0.5">{fp ? ms(fp.p95) : "no data yet"}</div><div className="text-[11px] text-muted">target 150 ms on GPU edge</div></div>
            <div><div className="text-xs text-muted">Fallback, p95</div><div className="font-semibold tnum mt-0.5">{fb ? ms(fb.p95) : "no data yet"}</div><div className="text-[11px] text-muted">target 2.5 s</div></div>
          </div>
        </Card>
      </div>

      <div className="grid xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] gap-6 items-start">
        <Card title="Latest passes" subtitle="Plate first: that is what you are checking" pad={false}
          actions={<button className="btn-ghost !py-1 text-xs" onClick={() => nav("/events")}>Search all passes</button>}>
          {s.recent.length ? (
            <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Latest passes"><table className="table-base">
              <thead><tr><th>Plate</th><th>Seen (IST)</th><th className="hidden 2xl:table-cell">Camera</th><th className="hidden sm:table-cell">Confidence</th><th>Decision</th></tr></thead>
              <tbody>
                {s.recent.slice(0, 8).map((e: any) => (
                  <tr key={e.id} className="cursor-pointer" onClick={() => openEvent(e.id)} tabIndex={0} onKeyDown={(k) => k.key === "Enter" && openEvent(e.id)}>
                    <td><Plate display={e.plate_display} size="sm" valid={e.valid} /></td>
                    <td className="text-xs whitespace-nowrap"><span className="font-mono hidden sm:inline">{fmtTime(e.first_seen)}</span><div className="text-muted"><span className="capitalize">{e.direction}</span> · {fmtAgo(e.first_seen)}</div></td>
                    <td className="hidden 2xl:table-cell"><div className="whitespace-nowrap max-w-[180px] truncate" title={e.camera_name}>{e.camera_name}</div></td>
                    <td className="hidden sm:table-cell w-28"><ConfBar value={e.confidence} /></td>
                    <td className="whitespace-nowrap"><StatusChip status={e.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          ) : <Empty title="No passes in this window">Choose a longer window, or start a camera on the Live camera page.</Empty>}
        </Card>
        <Card title="Who comes most often?" subtitle="Most passes in the window">
          {s.top_plates.length ? (
            <ul className="divide-y divide-line -mx-1">{s.top_plates.slice(0, 7).map((p: any) => (
              <li key={p.plate}>
                <button onClick={() => nav(`/events?plate=${p.plate}`)} className="w-full flex items-center justify-between py-2 px-1 rounded hover:bg-raised" aria-label={`Search passes for ${p.plate_display}`}>
                  <Plate display={p.plate_display} size="sm" /><span className="text-sm tnum text-muted">{p.count} passes</span>
                </button>
              </li>))}</ul>
          ) : <p className="text-sm text-muted">No passes in this window.</p>}
        </Card>
      </div>

      <div className="grid xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] gap-6 items-start">
        <Card title="When do vehicles arrive?" subtitle="Passes per weekday and hour, IST"><Heatmap data={s.hourly} /></Card>
        <Card title="Where are vehicles registered?" subtitle="State code on the plate">
          {s.states.length ? <BarList total={s.events} items={s.states.slice(0, 7).map((x: any) => ({ key: x.code, label: <><b className="font-mono mr-2">{x.code}</b><span className="text-muted">{x.name}</span></>, value: x.count }))} />
            : <p className="text-sm text-muted">No passes in this window.</p>}
        </Card>
      </div>
    </div>
  );
}
