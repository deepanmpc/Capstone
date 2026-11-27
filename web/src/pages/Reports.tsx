import { ArrowDownUp, Download, MapPin, Repeat, RefreshCw, TrendingUp } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useApp } from "../App";
import { Card, Chip, ConfBar, Drawer, Empty, Field, Kpi, PageHeader, Plate, Spinner, StatusChip, useToast } from "../components/ui";
import { api, download, qs } from "../lib/api";
import { fmtAgo, fmtTime } from "../lib/format";
import { axis, CAT } from "../lib/chart";

function PlateProfile({ plate, onClose }: { plate: string | null; onClose: () => void }) {
  const { openEvent } = useApp();
  const [data, setData] = useState<any | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    if (!plate) return;
    setData(null); setErr("");
    api(`/plates/${encodeURIComponent(plate)}`).then(setData).catch((e) => setErr(e.message));
  }, [plate]);

  const perDay = useMemo(() => {
    if (!data) return [];
    const m = new Map<string, number>();
    for (const e of data.events) {
      const d = new Date(e.first_seen).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
      m.set(d, (m.get(d) ?? 0) + 1);
    }
    return [...m.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([date, visits]) => ({ date: date.slice(5), visits }));
  }, [data]);

  const parse = data?.parse;
  return (
    <Drawer open={!!plate} onClose={onClose} width="max-w-2xl"
      title={<div className="flex items-center gap-3"><span className="text-sm text-muted">Plate profile</span>{parse && <Plate display={parse.display} size="md" valid={parse.valid} />}</div>}>
      {err ? <Empty title="Could not load profile">{err}</Empty> : !data ? (
        <div className="space-y-3"><div className="skeleton h-24" /><div className="skeleton h-48" /><div className="skeleton h-64" /></div>
      ) : (
        <div className="space-y-6">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <Kpi label="Sightings" value={data.count} icon={Repeat} />
            <div className="card p-4"><div className="text-xs text-muted mb-2">Format</div><Chip tone={parse.valid ? "ok" : "bad"}>{parse.fmt}</Chip></div>
            <div className="card p-4 col-span-2"><div className="text-xs text-muted mb-1.5">Registered state / series</div>
              <div className="flex items-center gap-2 font-medium"><MapPin size={15} className="text-brand" />{parse.state_name || "Unknown"}{parse.state && <span className="font-mono text-xs text-muted">({parse.state})</span>}</div></div>
          </div>
          <Card title="Visits per day" subtitle="IST calendar days">
            {perDay.length === 0 ? <Empty title="No visits" /> : (
              <div className="h-44">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={perDay} margin={{ top: 4, right: 4, left: -24, bottom: 0 }}>
                    <CartesianGrid vertical={false} strokeDasharray="3 3" />
                    <XAxis dataKey="date" {...axis} />
                    <YAxis allowDecimals={false} {...axis} />
                    <Tooltip cursor={{ fill: "rgb(var(--raised))" }} />
                    <Bar dataKey="visits" name="Visits" fill={CAT[0]} radius={[4, 4, 0, 0]} maxBarSize={36} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </Card>
          <Card title="Timeline" subtitle={`Most recent ${data.events.length} events`} pad={false}>
            <ol className="relative px-5 pb-4">
              {data.events.map((e: any) => (
                <li key={e.id} className="relative pl-6 py-2.5 border-l border-line ml-1.5">
                  <span className="absolute -left-[5px] top-4 h-2.5 w-2.5 rounded-full bg-brand ring-4 ring-surface" />
                  <button className="w-full text-left rounded-xl px-3 py-2 hover:bg-raised transition flex flex-wrap items-center gap-x-3 gap-y-1" onClick={() => openEvent(e.id)}>
                    <span className="font-mono text-sm tabular-nums">{fmtTime(e.first_seen)}</span>
                    <span className="text-sm text-muted">{e.camera_name}</span>
                    <Chip tone={e.direction === "entry" ? "ok" : e.direction === "exit" ? "info" : "muted"}>{e.direction}</Chip>
                    <StatusChip status={e.status} />
                    <span className="ml-auto w-28"><ConfBar value={e.confidence} /></span>
                  </button>
                </li>
              ))}
            </ol>
          </Card>
        </div>
      )}
    </Drawer>
  );
}

export default function Reports() {
  const { can } = useApp();
  const toast = useToast();
  const [minVisits, setMinVisits] = useState(3);
  const [days, setDays] = useState(7);
  const [data, setData] = useState<any | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const [asc, setAsc] = useState(false);
  const [profile, setProfile] = useState<string | null>(null);

  const load = useCallback(() => {
    setLoading(true); setErr("");
    api("/reports/repeat-visits" + qs({ min_visits: minVisits, days }))
      .then(setData).catch((e) => setErr(e.message)).finally(() => setLoading(false));
  }, [minVisits, days]);
  useEffect(() => { load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const rows = useMemo(() => {
    const it = [...(data?.items ?? [])];
    it.sort((a, b) => (asc ? a.visits - b.visits : b.visits - a.visits));
    return it;
  }, [data, asc]);

  const exportCsv = async () => {
    try {
      const from = new Date(Date.now() - days * 86400000).toISOString();
      await download("/export.csv" + qs({ from }), `lpr-events-last-${days}d.csv`);
    } catch (e: any) { toast({ tone: "bad", title: "Export failed", body: e.message }); }
  };

  const totalVisits = rows.reduce((s, r) => s + r.visits, 0);

  return (
    <div>
      <PageHeader icon={TrendingUp} title="Reports" subtitle="Repeated-visit analysis (REQ-F-18) and audited CSV export."
        actions={can("admin") && <button className="btn-ghost" onClick={exportCsv} title="Export all events in the window (audit-logged)"><Download size={16} />Export CSV</button>} />

      <Card className="mb-6">
        <form className="flex flex-wrap items-end gap-4" onSubmit={(e) => { e.preventDefault(); load(); }}>
          <div className="w-40"><Field label="Minimum visits"><input className="input" type="number" min={2} max={1000} value={minVisits} onChange={(e) => setMinVisits(Math.max(2, +e.target.value || 2))} /></Field></div>
          <div className="w-40"><Field label="Window (days)"><input className="input" type="number" min={1} max={365} value={days} onChange={(e) => setDays(Math.max(1, +e.target.value || 1))} /></Field></div>
          <button className="btn-primary" disabled={loading}>{loading ? <Spinner /> : <RefreshCw size={16} />}Run report</button>
          <p className="text-xs text-muted flex-1 min-w-[200px]">Vehicles seen at least <b>{data?.min_visits ?? minVisits}</b> times in the last <b>{data?.days ?? days}</b> days. Running a report is audit-logged.</p>
        </form>
      </Card>

      <div className="grid grid-cols-2 lg:grid-cols-3 gap-4 mb-6">
        <Kpi label="Repeat vehicles" value={data ? rows.length : "—"} icon={Repeat} />
        <Kpi label="Their visits" value={data ? totalVisits : "—"} icon={TrendingUp} tone="info" />
        <Kpi label="Most frequent" value={rows[0] ? <Plate display={rows[0].plate_display} size="sm" /> : "—"} hint={rows[0] ? `${rows[0].visits} visits` : undefined} tone="vlm" />
      </div>

      <Card title="Repeated visitors" pad={false}>
        {err ? <Empty title="Report failed">{err}</Empty> : !data ? (
          <div className="p-5 space-y-2">{[0, 1, 2, 3].map((i) => <div key={i} className="skeleton h-12" />)}</div>
        ) : rows.length === 0 ? (
          <Empty icon={Repeat} title="No repeat visitors in this window">Lower the minimum visits or widen the window.</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="table-base">
              <thead><tr>
                <th>Plate</th>
                <th><button className="inline-flex items-center gap-1 uppercase tracking-wider hover:text-ink" onClick={() => setAsc(!asc)} aria-label="Sort by visits">Visits<ArrowDownUp size={12} /></button></th>
                <th>First seen</th><th>Last seen</th><th>Cameras</th><th className="w-40">Avg confidence</th>
              </tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.plate} className="cursor-pointer" onClick={() => setProfile(r.plate)} tabIndex={0} onKeyDown={(e) => e.key === "Enter" && setProfile(r.plate)}>
                    <td><Plate display={r.plate_display} size="sm" /></td>
                    <td><span className="font-mono font-semibold tabular-nums text-base">{r.visits}</span></td>
                    <td className="text-xs text-muted whitespace-nowrap">{fmtTime(r.first_seen)}</td>
                    <td className="text-xs text-muted whitespace-nowrap" title={fmtTime(r.last_seen)}>{fmtAgo(r.last_seen)}</td>
                    <td><div className="flex flex-wrap gap-1">{Object.entries(r.cameras).map(([c, n]) => <Chip key={c}>{c} · {String(n)}</Chip>)}</div></td>
                    <td><ConfBar value={r.avg_confidence} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <PlateProfile plate={profile} onClose={() => setProfile(null)} />
    </div>
  );
}
