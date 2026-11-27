import clsx from "clsx";
import { useCallback, useEffect, useRef, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useNavigate } from "react-router-dom";
import { useApp } from "../App";
import { Card, ConfBar, Empty, FigureStrip, Kpi, PageHeader, Plate, Segmented, Spinner, StatusChip } from "../components/ui";
import { api } from "../lib/api";
import { axis, seq, SERIES } from "../lib/chart";
import { fmtAgo, fmtTime, ms, REASON_META, STATUS_META } from "../lib/format";
import { useWs } from "../lib/ws";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const STATUS_ORDER = ["accepted_fast", "fallback_resolved", "review_pending", "operator_corrected"] as const;

function Heatmap({ data }: { data: number[][] }) {
  const max = Math.max(1, ...data.flat());
  const [hover, setHover] = useState<{ d: number; h: number } | null>(null);
  return (
    <div>
      <div className="grid gap-[2px]" style={{ gridTemplateColumns: "32px repeat(24, minmax(0,1fr))" }} onMouseLeave={() => setHover(null)}>
        {data.map((row, d) => (
          <div key={d} className="contents">
            <div className="text-xs text-muted self-center">{DAYS[d]}</div>
            {row.map((v, h) => (
              <div key={h} onMouseEnter={() => setHover({ d, h })} className={clsx("aspect-square border", hover?.d === d && hover?.h === h ? "border-ink" : "border-transparent")}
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
    <ul className="space-y-2">
      {items.map((i) => (
        <li key={i.key} className="text-sm">
          <div className="flex justify-between gap-3"><span className="truncate">{i.label}</span><span className="text-xs text-muted tnum">{i.value} ({total ? Math.round((100 * i.value) / total) : 0}%)</span></div>
          <div className="h-1 bg-raised mt-1"><div className="h-full" style={{ width: `${total ? (100 * i.value) / total : 0}%`, background: seq(0.8) }} /></div>
        </li>
      ))}
    </ul>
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
    api(`/reports/summary?days=${days}`).then((d) => { setS(d); setErr(""); }).catch((e) => setErr(e.message));
    api("/system").then(setSys).catch(() => {});
  }, [days]);
  useEffect(load, [load]);
  useWs((m) => { if ((m.type === "event" || m.type === "review" || m.type === "alert") && Date.now() - last.current > 4000) load(); });

  if (err) return <Card><Empty title="The overview could not be loaded">{err}. Check that the backend is running, then reload.</Empty></Card>;
  if (!s) return <div className="grid place-items-center h-80"><Spinner size={22} label="Loading overview" /></div>;

  const statusTotal = STATUS_ORDER.reduce((a, k) => a + (s.status[k] || 0), 0);
  const reasons = Object.entries(s.route_reasons as Record<string, number>).filter(([k]) => k !== "accept").sort((a, b) => b[1] - a[1]);
  const reasonTotal = reasons.reduce((a, [, v]) => a + v, 0);
  const fp = s.latency?.fast_path, fb = s.latency?.fallback;
  const windowLabel = days === "1" ? "last 24 hours" : `last ${days} days`;

  return (
    <div className="space-y-6">
      <PageHeader title="Overview" subtitle="What needs a person at the gate right now, then how recognition has held up."
        actions={<Segmented label="Time window" value={days} onChange={setDays} options={[{ value: "1", label: "24 h" }, { value: "7", label: "7 days" }, { value: "14", label: "14 days" }, { value: "30", label: "30 days" }]} />} />

      {s.synthetic_events > 0 && (
        <p className="text-sm border border-line bg-surface rounded px-3 py-2">
          <b>{s.synthetic_events} of {s.events}</b> passes in this window are synthetic (demo seed or simulator camera).
          They show how the system behaves, not how a real gate performs.
        </p>
      )}

      {s.events === 0 && (
        <Card>
          <Empty title="No vehicle passes recorded yet" action={
            <div className="flex flex-wrap justify-center gap-2">
              <button className="btn-primary" onClick={() => nav("/live")}>Open the live camera</button>
              {can("operator") && <button className="btn-ghost" onClick={() => nav("/recognize")}>Read a single photo</button>}
            </div>}>
            Passes appear here once a camera stream is running or an image or video has been processed.
          </Empty>
        </Card>
      )}

      <div className="grid xl:grid-cols-[minmax(0,1fr)_340px] gap-6 items-start">
        <Card title="Latest passes" subtitle="Plate first: that is what you are checking" pad={false}
          actions={<button className="btn-ghost !py-1 text-xs" onClick={() => nav("/events")}>Search all passes</button>}>
          {s.recent.length ? (
            <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Scrollable table"><table className="table-base">
              <thead><tr><th>Plate</th><th>Seen (IST)</th><th className="hidden md:table-cell">Camera</th><th className="hidden sm:table-cell">Confidence</th><th>Decision</th></tr></thead>
              <tbody>
                {s.recent.slice(0, 8).map((e: any) => (
                  <tr key={e.id} className="cursor-pointer" onClick={() => openEvent(e.id)} tabIndex={0} onKeyDown={(k) => k.key === "Enter" && openEvent(e.id)}>
                    <td><Plate display={e.plate_display} size="sm" valid={e.valid} /></td>
                    <td className="text-xs whitespace-nowrap"><span className="font-mono hidden sm:inline">{fmtTime(e.first_seen)}</span><div className="text-muted">{fmtAgo(e.first_seen)}</div></td>
                    <td className="hidden md:table-cell">{e.camera_name}<div className="text-xs text-muted capitalize">{e.direction}</div></td>
                    <td className="hidden sm:table-cell w-36"><ConfBar value={e.confidence} /></td>
                    <td><StatusChip status={e.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table></div>
          ) : <Empty title="No passes in this window">Choose a longer window or start a camera.</Empty>}
        </Card>

        <div className="space-y-6">
          <section className={clsx("card p-4", (s.review_pending > 0 || s.alerts_unacked > 0) && "border-ink")} aria-labelledby="attention">
            <h2 id="attention" className="h-title">Needs a person</h2>
            <div className="mt-3 grid grid-cols-2 gap-4">
              <div>
                <div className={clsx("text-3xl font-semibold tnum", s.review_pending > 0 && "text-warn")}>{s.review_pending}</div>
                <div className="text-xs text-muted">reads waiting for review</div>
              </div>
              <div>
                <div className={clsx("text-3xl font-semibold tnum", s.alerts_unacked > 0 && "text-bad")}>{s.alerts_unacked}</div>
                <div className="text-xs text-muted">watchlist alerts not acknowledged</div>
              </div>
            </div>
            {can("operator") && (
              <div className="mt-4 flex flex-wrap gap-2">
                <button className={s.review_pending ? "btn-primary" : "btn-ghost"} onClick={() => nav("/review")}>Open review queue</button>
                <button className="btn-ghost" onClick={() => nav("/watchlist")}>See alerts</button>
              </div>
            )}
          </section>

          <section className="card p-4" aria-labelledby="health">
            <h2 id="health" className="h-title">Is recognition keeping up?</h2>
            {sys ? (
              <div className="mt-3 space-y-2.5 text-sm">
                {[{ l: "Fast path, p95 per crop", v: fp?.p95, t: 150, n: "target 150 ms on the GPU edge node" },
                  { l: "Fallback, p95 per call", v: fb?.p95, t: 2500, n: "target 2.5 s" }].map((x) => (
                  <div key={x.l}>
                    <div className="flex justify-between gap-3"><span className="text-muted">{x.l}</span>
                      <span className={clsx("tnum", x.v !== undefined && "font-mono", x.v !== undefined && x.v > x.t && "text-warn")}>{x.v !== undefined ? ms(x.v) : <span className="text-muted">no data yet</span>}</span></div>
                    <div className="text-xs text-muted">{x.n}</div>
                  </div>
                ))}
                <div className="flex justify-between gap-3"><span className="text-muted">Fallback reader</span>
                  <span className={clsx("text-right", sys.fallback.breaker.state !== "closed" && "text-bad")}>{sys.fallback.label}{sys.fallback.breaker.state !== "closed" && ", paused after failures"}</span></div>
                <div className="flex justify-between gap-3"><span className="text-muted">Cameras streaming</span><span className="tnum">{sys.streams}</span></div>
                <div className="pt-2 border-t border-line text-xs text-muted font-mono break-all">{sys.versions.ocr} · {sys.versions.detector}</div>
              </div>
            ) : <Spinner label="Loading system status" />}
          </section>
        </div>
      </div>

      <FigureStrip>
        <Kpi label={`Passes, ${windowLabel}`} value={s.events} hint={`${s.events_today} today`} />
        <Kpi label="Different plates" value={s.unique_plates} hint={s.unique_plates ? `${(s.events / s.unique_plates).toFixed(1)} passes per plate` : undefined} />
        <Kpi label="Accepted without a person" value={`${s.auto_accept_rate}%`} hint="fast path or fallback" />
        <Kpi label="Crops sent to fallback" value={`${s.fallback_rate}%`} hint="report target 25% or less" tone={s.fallback_rate > 25 ? "warn" : undefined} />
        <Kpi label="Average confidence" value={s.events ? `${Math.round(s.mean_confidence * 100)}%` : "no data"} />
        <Kpi label="Verified by operators" value={s.reviewed} />
      </FigureStrip>

      <div className="grid xl:grid-cols-[2fr_1fr] gap-6 items-start">
        <Card title="How was each day's traffic resolved?" subtitle={`Passes per day, ${windowLabel}, by decision`}>
          <div className="h-[250px]">
            <ResponsiveContainer>
              <BarChart data={s.series} barCategoryGap="25%" margin={{ left: -20, right: 4, top: 6 }}>
                <CartesianGrid vertical={false} />
                <XAxis dataKey="date" {...axis} tickFormatter={(d) => d.slice(8) + "/" + d.slice(5, 7)} />
                <YAxis {...axis} allowDecimals={false} axisLine={false} />
                <Tooltip cursor={{ fill: "rgb(var(--raised))" }} labelFormatter={(d) => new Date(d).toDateString()} formatter={(v: any, k: any) => [v, STATUS_META[k]?.label ?? k]} />
                <Legend formatter={(k) => <span className="text-xs text-muted">{STATUS_META[k]?.label ?? k}</span>} iconType="square" iconSize={9} />
                {STATUS_ORDER.map((k, i) => <Bar key={k} dataKey={k} stackId="a" fill={SERIES[k]} stroke="rgb(var(--surface))" strokeWidth={1}
                  radius={i === STATUS_ORDER.length - 1 ? [2, 2, 0, 0] : 0} maxBarSize={30} />)}
              </BarChart>
            </ResponsiveContainer>
          </div>
          <p className="text-xs text-muted mt-2">
            {statusTotal ? `${Math.round((100 * (s.status.accepted_fast || 0)) / statusTotal)}% of passes went through on the fast path; ${Math.round((100 * (s.status.review_pending || 0)) / statusTotal)}% still need a person.` : ""}
          </p>
        </Card>
        <Card title="Why were reads escalated?" subtitle="First failing check, per pass">
          {reasons.length ? <BarList total={reasonTotal} items={reasons.map(([k, v]) => ({ key: k, label: REASON_META[k] ?? k, value: v }))} />
            : <p className="text-sm text-muted">Nothing was escalated in this window.</p>}
        </Card>
      </div>

      <div className="grid xl:grid-cols-[1.5fr_1fr_1fr] gap-6 items-start">
        <Card title="When do vehicles arrive?" subtitle="Passes per weekday and hour, IST"><Heatmap data={s.hourly} /></Card>
        <Card title="Where are vehicles registered?" subtitle="State code on the plate">
          {s.states.length ? <BarList total={s.events} items={s.states.slice(0, 7).map((x: any) => ({ key: x.code, label: <><b className="font-mono mr-2">{x.code}</b><span className="text-muted">{x.name}</span></>, value: x.count }))} />
            : <p className="text-sm text-muted">No passes in this window.</p>}
        </Card>
        <Card title="Who comes most often?" subtitle="Most passes in the window">
          {s.top_plates.length ? (
            <ul className="divide-y divide-line">{s.top_plates.slice(0, 6).map((p: any) => (
              <li key={p.plate}>
                <button onClick={() => nav(`/events?plate=${p.plate}`)} className="w-full flex items-center justify-between py-1.5 hover:bg-raised px-1 rounded" aria-label={`Search passes for ${p.plate_display}`}>
                  <Plate display={p.plate_display} size="sm" /><span className="text-sm tnum">{p.count} passes</span>
                </button>
              </li>))}</ul>
          ) : <p className="text-sm text-muted">No passes in this window.</p>}
        </Card>
      </div>
    </div>
  );
}
