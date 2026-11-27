import clsx from "clsx";
import { ChevronLeft, ChevronRight, Download, RotateCcw, Search, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useApp } from "../App";
import { ConfBar, Empty, Modal, PageHeader, Plate, ReasonChip, SourceChip, Spinner, StatusChip, useToast } from "../components/ui";
import { api, download, EventItem, Paged, qs } from "../lib/api";
import { fmtTime, REASON_META, STATUS_META } from "../lib/format";
import { useWs } from "../lib/ws";

const PAGE = 25;
// filters beyond the visible controls; set by the description box, shown as removable chips
const EXTRA: Record<string, (v: string) => string> = {
  state: (v) => `state ${v.split(",").join(" or ")}`,
  reason: (v) => `escalated for ${v.split(",").map((x) => REASON_META[x] ?? x).join(" or ")}`,
  format: (v) => `format ${v.split(",").join(" or ")}`,
  conf_min: (v) => `confidence at least ${Math.round(+v * 100)}%`,
  conf_max: (v) => `confidence below ${Math.round(+v * 100)}%`,
  valid: (v) => (v === "true" ? "valid format" : "invalid format"),
  readings_min: (v) => `at least ${v} frames`,
  readings_max: (v) => `at most ${v} frames`,
  reviewed_by: (v) => `reviewed by ${v}`,
  hour_from: (v) => `from ${v.padStart(2, "0")}:00 IST`,
  hour_to: (v) => `until ${v.padStart(2, "0")}:00 IST`,
};

/** Date shown in a date box. A full timestamp ending at midnight is an exclusive end, so show the day before. */
function dateOnly(v: string, isEnd: boolean): string {
  if (!v || !v.includes("T")) return v;
  const d = new Date(v);
  if (isEnd && v.slice(11, 16) === "00:00") d.setTime(d.getTime() - 1);
  return d.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
}

export default function Events() {
  const { openEvent, can } = useApp();
  const toast = useToast();
  const [sp, setSp] = useSearchParams();
  const [cams, setCams] = useState<any[]>([]);
  const [data, setData] = useState<Paged<EventItem> | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const [plateInput, setPlateInput] = useState(sp.get("plate") ?? "");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirm, setConfirm] = useState<{ ids: string[]; label: string } | null>(null);
  const [reason, setReason] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const admin = can("admin");

  const f = useMemo(() => ({
    plate: sp.get("plate") ?? "", from: sp.get("from") ?? "", to: sp.get("to") ?? "", camera: sp.get("camera") ?? "",
    status: sp.get("status") ?? "", direction: sp.get("direction") ?? "", source: sp.get("source") ?? "",
    sort: sp.get("sort") ?? "-first_seen", page: Number(sp.get("page") ?? 0),
    extra: Object.fromEntries(Object.keys(EXTRA).filter((k) => sp.get(k)).map((k) => [k, sp.get(k)!])) as Record<string, string>,
  }), [sp]);
  const nav = useNavigate();
  const [describe, setDescribe] = useState("");
  const [understood, setUnderstood] = useState<{ chips: string[]; note?: string; redirect?: string } | null>(null);
  const [parsing, setParsing] = useState(false);
  const applyDescription = async (e?: React.FormEvent) => {
    e?.preventDefault();
    const text = describe.trim();
    if (text.length < 2) return;
    setParsing(true);
    try {
      const r = await api<any>("/assistant/parse", { method: "POST", json: { question: text } });
      if (r.intent === "stats" || r.intent === "summary" || r.intent === "repeat_visits" || r.intent === "alerts") {
        setUnderstood({ chips: r.understood, redirect: text });
        return;
      }
      const n = new URLSearchParams();
      if (sp.get("sort")) n.set("sort", sp.get("sort")!);
      Object.entries(r.params as Record<string, any>).forEach(([k, v]) => n.set(k, String(v)));
      setPlateInput(r.params.plate ?? "");
      setSp(n, { replace: true });
      setUnderstood({ chips: r.understood.length ? r.understood : ["no filters recognised: showing everything"], note: r.note });
    } catch (err: any) { toast({ tone: "bad", title: "Could not read that description", body: err.message }); }
    finally { setParsing(false); }
  };
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); v ? n.set(k, v) : n.delete(k); if (k !== "page") n.delete("page"); setSp(n, { replace: true }); };

  useEffect(() => { api<any[]>("/cameras").then(setCams).catch(() => {}); }, []);
  useEffect(() => { const t = setTimeout(() => plateInput !== f.plate && set("plate", plateInput), 350); return () => clearTimeout(t); }, [plateInput]);

  const iso = (v: string, endOfDay: boolean) => (!v ? "" : v.includes("T") ? v : new Date(v + (endOfDay ? "T23:59:59" : "T00:00:00")).toISOString());
  const query = () => qs({
    plate: f.plate, from: iso(f.from, false), to: iso(f.to, true),
    camera: f.camera, status: f.status, direction: f.direction, source: f.source, ...f.extra,
  });
  useEffect(() => {
    setLoading(true); setErr("");
    api<Paged<EventItem>>(`/events${query()}&limit=${PAGE}&offset=${f.page * PAGE}&sort=${f.sort}`.replace("/events&", "/events?"))
      .then((d) => { setData(d); setSelected(new Set()); }).catch((e) => setErr(e.message)).finally(() => setLoading(false));
  }, [f, reloadKey]);
  useWs((m) => { if (m.type === "deleted") setReloadKey((k) => k + 1); });

  const pageIds = data?.items.map((e) => e.id) ?? [];
  const allOnPage = pageIds.length > 0 && pageIds.every((id) => selected.has(id));
  const toggle = (id: string) => setSelected((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const togglePage = () => setSelected(allOnPage ? new Set() : new Set(pageIds));
  const askDelete = (ids: string[], label: string) => { setReason(""); setConfirm({ ids, label }); };
  const doDelete = async () => {
    if (!confirm) return;
    setDeleting(true);
    try {
      const r = await api<{ deleted: number }>("/events/delete", { method: "POST", json: { ids: confirm.ids, reason } });
      toast({ tone: "ok", title: `Deleted ${r.deleted} record${r.deleted === 1 ? "" : "s"}`, body: "The reason is in the audit log. Plate text is not kept there." });
      setConfirm(null);
      setReloadKey((k) => k + 1);
    } catch (e: any) { toast({ tone: "bad", title: "Delete failed", body: e.message }); }
    finally { setDeleting(false); }
  };

  const statuses = f.status ? f.status.split(",") : [];
  const toggleStatus = (s: string) => set("status", (statuses.includes(s) ? statuses.filter((x) => x !== s) : [...statuses, s]).join(","));
  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE)) : 1;
  const hasFilters = ["plate", "from", "to", "camera", "status", "direction", "source", ...Object.keys(EXTRA)].some((k) => sp.get(k));

  const exportCsv = async () => {
    try { await download(`/export.csv${query()}`, "lpr-events.csv"); toast({ tone: "ok", title: "Export started", body: "The export is recorded in the audit log." }); }
    catch (e: any) { toast({ tone: "bad", title: "Export failed", body: e.message }); }
  };
  const sortBy = (k: string) => set("sort", f.sort === `-${k}` ? k : `-${k}`);
  const SortH = ({ k, children }: { k: string; children: React.ReactNode }) => (
    <th><button className="hover:text-ink py-1" onClick={() => sortBy(k)}>{children}{f.sort.replace("-", "") === k ? (f.sort.startsWith("-") ? " ↓" : " ↑") : ""}</button></th>
  );

  return (
    <div className="space-y-5">
      <PageHeader icon={Search} title="Search passes" subtitle="Every vehicle pass with its evidence, route and confidence"
        actions={can("admin") && <button className="btn-ghost" onClick={exportCsv}><Download size={16} />Export CSV</button>} />

      <form onSubmit={applyDescription} className="card p-4 space-y-2" aria-label="Describe what you are looking for">
        <label htmlFor="describe" className="label !mb-0">Describe what you are looking for</label>
        <div className="flex gap-2">
          <input id="describe" className="input" value={describe} onChange={(e) => setDescribe(e.target.value)} maxLength={500}
            placeholder="e.g. Karnataka cars that left after 9 pm yesterday with confidence below 90%" />
          <button className="btn-primary shrink-0" disabled={parsing || describe.trim().length < 2}>{parsing && <Spinner />}Apply</button>
        </div>
        {understood && (
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-muted">Understood as</span>
            {understood.chips.map((c, i) => <span key={i} className="chip bg-surface text-muted border-line">{c}</span>)}
            {understood.redirect && <>
              <span className="text-muted">This is a question about the records rather than a filter.</span>
              <button type="button" className="btn-ghost !py-0.5 text-xs" onClick={() => nav(`/ask?q=${encodeURIComponent(understood.redirect!)}`)}>Ask it on Ask the records</button>
            </>}
            {understood.note && <span className="text-warn">{understood.note}</span>}
          </div>
        )}
      </form>

      <div className="card p-4 space-y-3">
        <div className="grid sm:grid-cols-2 lg:grid-cols-[1.4fr_1fr_1fr_1fr_1fr] gap-3">
          <label className="relative"><span className="sr-only">Plate</span>
            <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
            <input className="input pl-9 font-mono uppercase placeholder:normal-case placeholder:font-sans" placeholder="Plate, full or partial, for example KL07" aria-label="Plate" value={plateInput} onChange={(e) => setPlateInput(e.target.value)} /></label>
          <label><span className="sr-only">From</span><input type="date" className="input" value={dateOnly(f.from, false)} onChange={(e) => set("from", e.target.value)} aria-label="From date" /></label>
          <label><span className="sr-only">To</span><input type="date" className="input" value={dateOnly(f.to, true)} onChange={(e) => set("to", e.target.value)} aria-label="To date" /></label>
          <select className="input" value={f.camera} onChange={(e) => set("camera", e.target.value)} aria-label="Camera"><option value="">All cameras</option>{cams.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
          <select className="input" value={f.direction} onChange={(e) => set("direction", e.target.value)} aria-label="Direction"><option value="">Any direction</option><option value="entry">Entry</option><option value="exit">Exit</option><option value="unknown">Unknown</option></select>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {Object.keys(STATUS_META).map((s) => (
            <button key={s} onClick={() => toggleStatus(s)} aria-pressed={statuses.includes(s)} className={clsx("rounded-[3px] p-1 border", statuses.includes(s) ? "border-ink bg-raised" : "border-transparent hover:bg-raised")}><StatusChip status={s} /></button>
          ))}
          <select className="input !w-auto !py-1 text-xs" value={f.source} onChange={(e) => set("source", e.target.value)} aria-label="Source">
            <option value="">Any source</option><option value="ocr">Primary OCR</option><option value="fused">Fusion</option><option value="ensemble">Local re-reader</option><option value="vlm">VLM</option><option value="operator">Operator</option></select>
          {Object.entries(f.extra).filter(([k]) => !(k === "hour_to" && f.extra.hour_from)).map(([k, v]) => {
            const both = k === "hour_from" && f.extra.hour_to;
            const label = both ? `between ${v.padStart(2, "0")}:00 and ${f.extra.hour_to.padStart(2, "0")}:00 IST` : EXTRA[k](v);
            const clear = () => { const n = new URLSearchParams(sp); n.delete(k); if (both) n.delete("hour_to"); n.delete("page"); setSp(n, { replace: true }); };
            return (
              <span key={k} className="chip bg-surface text-ink border-line">{label}
                <button type="button" className="text-muted hover:text-ink -mr-0.5 p-0.5" onClick={clear} aria-label={`Remove filter: ${label}`}>×</button></span>
            );
          })}
          {hasFilters && <button className="btn-subtle !py-1 text-xs" onClick={() => { setPlateInput(""); setSp({}, { replace: true }); }}><RotateCcw size={13} />Reset</button>}
          <span className="ml-auto text-sm text-muted">{data ? `${data.total.toLocaleString()} pass${data.total === 1 ? "" : "es"}` : ""}</span>
        </div>
      </div>

      {admin && selected.size > 0 && (
        <div className="card px-4 py-2.5 flex flex-wrap items-center gap-3 border-ink" role="region" aria-label="Selected records">
          <span className="text-sm font-medium">{selected.size} selected</span>
          <button className="btn-danger !py-1" onClick={() => askDelete([...selected], `${selected.size} records`)}><Trash2 size={15} aria-hidden />Delete selected</button>
          <button className="btn-subtle !py-1" onClick={() => setSelected(new Set())}>Clear selection</button>
        </div>
      )}

      <div className="card overflow-hidden">
        <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Scrollable table">
          <table className="table-base">
            <thead><tr>{admin && <th className="w-10"><input type="checkbox" className="h-6 w-6 accent-[rgb(var(--brand))]" checked={allOnPage} onChange={togglePage} aria-label="Select every record on this page" /></th>}<SortH k="plate">Plate</SortH><SortH k="first_seen">Time (IST)</SortH><th>Camera</th><th>Dir.</th><th>Decision</th><th>Source</th><th className="hidden 2xl:table-cell">Route</th><SortH k="confidence">Confidence</SortH>{admin && <th aria-label="Delete" />}</tr></thead>
            <tbody>
              {loading && !data && Array.from({ length: 8 }, (_, i) => <tr key={i}><td colSpan={admin ? 10 : 8}><div className="skeleton h-6" /></td></tr>)}
              {data?.items.map((e) => (
                <tr key={e.id} className={clsx("cursor-pointer", selected.has(e.id) && "bg-brand/5")} onClick={() => openEvent(e.id)} tabIndex={0} onKeyDown={(k) => k.key === "Enter" && openEvent(e.id)}>
                  {admin && <td onClick={(ev) => ev.stopPropagation()}><input type="checkbox" className="h-6 w-6 accent-[rgb(var(--brand))]" checked={selected.has(e.id)} onChange={() => toggle(e.id)} aria-label={`Select ${e.plate_display}`} /></td>}
                  <td><Plate display={e.plate_display} size="sm" valid={e.valid} /></td>
                  <td className="font-mono text-xs whitespace-nowrap">{fmtTime(e.first_seen)}</td>
                  <td className="whitespace-nowrap">{e.camera_name}</td>
                  <td className="capitalize text-muted">{e.direction}</td>
                  <td><StatusChip status={e.status} /></td>
                  <td><SourceChip source={e.source} /></td>
                  <td className="hidden 2xl:table-cell"><ReasonChip reason={e.route_reason} /></td>
                  <td className="w-40"><ConfBar value={e.confidence} /></td>
                  {admin && <td onClick={(ev) => ev.stopPropagation()}>
                    <button className="btn-subtle !px-2 hover:!text-bad" onClick={() => askDelete([e.id], e.plate_display)} aria-label={`Delete record ${e.plate_display}`} title="Delete record"><Trash2 size={15} aria-hidden /></button>
                  </td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {err && <div className="p-6 text-bad text-sm">{err}</div>}
        {data && data.items.length === 0 && <Empty icon={Search} title="No passes match these filters">Remove a filter chip, use a partial plate such as “KL07”, or widen the date range.</Empty>}
        {data && data.total > PAGE && (
          <div className="flex items-center justify-between px-4 py-3 border-t border-line text-sm">
            <span className="text-muted">Page {f.page + 1} of {pages}</span>
            <div className="flex gap-2">{loading && <Spinner />}
              <button className="btn-ghost !py-1" disabled={f.page === 0} onClick={() => set("page", String(f.page - 1))}><ChevronLeft size={15} />Prev</button>
              <button className="btn-ghost !py-1" disabled={f.page + 1 >= pages} onClick={() => set("page", String(f.page + 1))}>Next<ChevronRight size={15} /></button>
            </div>
          </div>
        )}
      </div>
      <Modal open={!!confirm} onClose={() => setConfirm(null)} title={confirm && confirm.ids.length > 1 ? `Delete ${confirm.ids.length} records?` : "Delete this record?"}
        footer={<><button className="btn-subtle" onClick={() => setConfirm(null)}>Cancel</button>
          <button className="btn-danger" disabled={deleting || reason.trim().length < 3} onClick={doDelete}>{deleting && <Spinner />}Delete permanently</button></>}>
        <div className="space-y-3">
          {confirm && confirm.ids.length === 1 && <Plate display={confirm.label} size="lg" />}
          <p className="text-sm text-muted">This removes the {confirm && confirm.ids.length > 1 ? "records" : "record"}, the per-frame readings, any alerts raised by {confirm && confirm.ids.length > 1 ? "them" : "it"} and the evidence images. It cannot be undone. The audit log keeps who deleted what and why, but not the plate text (DPDP Act, 2023).</p>
          <label className="block"><span className="label">Reason (required, at least 3 characters)</span>
            <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} autoFocus placeholder="e.g. test data, erasure request #42" /></label>
        </div>
      </Modal>
    </div>
  );
}
