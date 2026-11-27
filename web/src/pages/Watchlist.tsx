import clsx from "clsx";
import { BellRing, Check, CheckCheck, Plus, ShieldAlert, ShieldCheck, Trash2 } from "lucide-react";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useApp } from "../App";
import { Card, Chip, Empty, Field, Modal, PageHeader, Plate, Segmented, Spinner, useToast } from "../components/ui";
import { api, qs } from "../lib/api";
import { plateFormat } from "../lib/plate";
import { fmtAgo, fmtTime } from "../lib/format";
import { useWs } from "../lib/ws";

const LIST_TONE: Record<string, string> = { deny: "bad", watch: "warn", allow: "ok", rule: "info" };
const LIST_LABEL: Record<string, string> = { deny: "Deny", watch: "Watch", allow: "Allow", rule: "Watch rule" };
// loose Indian plate shapes: standard, Delhi category, BH series

function norm(s: string) {
  return s.toUpperCase().replace(/[^A-Z0-9]/g, "");
}

export default function Watchlist() {
  const { can, openEvent, refreshCounts } = useApp();
  const toast = useToast();
  const isAdmin = can("admin");
  const [items, setItems] = useState<any[] | null>(null);
  const [alerts, setAlerts] = useState<any[] | null>(null);
  const [err, setErr] = useState("");
  const [filter, setFilter] = useState<"all" | "unacked">("unacked");
  const [plate, setPlate] = useState("");
  const [listType, setListType] = useState("deny");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState<any | null>(null);

  const loadList = useCallback(() => {
    api("/watchlist").then(setItems).catch((e) => setErr(e.message));
  }, []);
  const loadAlerts = useCallback(() => {
    api("/alerts" + qs({ unacked: filter === "unacked" ? "true" : undefined, limit: 200 }))
      .then(setAlerts).catch((e) => setErr(e.message));
  }, [filter]);

  useEffect(loadList, [loadList]);
  useEffect(loadAlerts, [loadAlerts]);
  useWs((m) => {
    if (m.type === "alert" || m.type === "alert_ack") { loadAlerts(); loadList(); }
  });

  const n = norm(plate);
  const plateOk = !!plateFormat(n);

  const add = async (e: FormEvent) => {
    e.preventDefault();
    if (!plateOk) return;
    setBusy(true);
    try {
      await api("/watchlist", { method: "POST", json: { plate: n, list_type: listType, note } });
      toast({ tone: "ok", title: "Added to watchlist", body: <Plate display={n} size="sm" /> });
      setPlate(""); setNote("");
      loadList();
    } catch (x: any) {
      toast({ tone: "bad", title: "Could not add", body: x.message });
    } finally { setBusy(false); }
  };

  const remove = async (w: any) => {
    try {
      await api(`/watchlist/${w.id}`, { method: "DELETE" });
      toast({ title: "Removed from watchlist", body: w.plate_display });
      loadList();
    } catch (x: any) { toast({ tone: "bad", title: "Remove failed", body: x.message }); }
    setConfirm(null);
  };

  const ack = async (a: any, e?: { stopPropagation: () => void }) => {
    e?.stopPropagation();
    try {
      await api(`/alerts/${a.id}/ack`, { method: "POST" });
      loadAlerts();
      refreshCounts();
    } catch (x: any) { toast({ tone: "bad", title: "Acknowledge failed", body: x.message }); }
  };

  const ackAll = async () => {
    const open = (alerts ?? []).filter((a) => !a.acknowledged_at);
    for (const a of open) { try { await api(`/alerts/${a.id}/ack`, { method: "POST" }); } catch { /* continue */ } }
    loadAlerts(); refreshCounts();
    if (open.length) toast({ tone: "ok", title: `Acknowledged ${open.length} alert${open.length > 1 ? "s" : ""}` });
  };

  const counts = useMemo(() => {
    const c: Record<string, number> = { deny: 0, watch: 0, allow: 0 };
    (items ?? []).forEach((w) => (c[w.list_type] = (c[w.list_type] ?? 0) + 1));
    return c;
  }, [items]);
  const unackedCount = (alerts ?? []).filter((a) => !a.acknowledged_at).length;

  return (
    <div>
      <PageHeader icon={ShieldAlert} title="Watchlist and alerts"
        subtitle="Deny- and watch-listed vehicles raise an on-screen alert within seconds of a fused read (REQ-F-17)." />
      {err && <div className="mb-4 rounded border border-bad/30 bg-bad/10 text-bad text-sm px-3 py-2" role="alert">{err}</div>}

      <div className="grid gap-6 xl:grid-cols-[1.25fr_1fr]">
        <div className="space-y-6 min-w-0">
          {isAdmin && (
            <Card title="Add a plate" subtitle="Matches are made on the normalised registration mark.">
              <form onSubmit={add} className="grid gap-3 sm:grid-cols-[1.2fr_0.8fr] items-start">
                <Field label="Registration number"
                  hint={plate ? (plateOk ? <span className="text-ok">Valid shape · stored as {n}</span>
                    : <span className="text-warn">Expected e.g. KL 07 AB 1234, DL 3C AB 1234 or 22 BH 1234 AA</span>)
                    : "Spaces and dashes are ignored."}>
                  <input className="input font-mono" value={plate} onChange={(e) => setPlate(e.target.value)}
                    placeholder="KL 07 AB 1234" aria-invalid={!!plate && !plateOk} maxLength={20} />
                </Field>
                <Field label="List">
                  <Segmented value={listType} onChange={setListType} options={[
                    { value: "deny", label: "Deny", title: "Alert: vehicle must not enter" },
                    { value: "watch", label: "Watch", title: "Alert: notify security" },
                    { value: "allow", label: "Allow", title: "Known vehicle, no alert" },
                  ]} />
                </Field>
                <div className="sm:col-span-2 flex flex-col sm:flex-row gap-3 sm:items-end">
                  <Field label="Note (shown in the alert)">
                    <input className="input" value={note} onChange={(e) => setNote(e.target.value)} maxLength={300}
                      placeholder="e.g. reported stolen, FIR #1234" />
                  </Field>
                  <button className="btn-primary shrink-0" disabled={!plateOk || busy}>
                    {busy ? <Spinner /> : <Plus size={16} />}Add
                  </button>
                </div>
              </form>
            </Card>
          )}

          <Card title="Active entries" pad={false}
            actions={<div className="flex gap-1.5">
              {(["deny", "watch", "allow"] as const).map((k) => <Chip key={k} tone={LIST_TONE[k]}>{LIST_LABEL[k]} · {counts[k]}</Chip>)}
            </div>}>
            {items === null ? (
              <div className="p-5 space-y-2">{[0, 1, 2].map((i) => <div key={i} className="skeleton h-12" />)}</div>
            ) : items.length === 0 ? (
              <Empty icon={ShieldCheck} title="Watchlist is empty">
                {isAdmin ? "Add a plate above to get alerted when it is seen at any gate." : "An administrator can add plates to watch."}
              </Empty>
            ) : (
              <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Scrollable table">
                <table className="table-base">
                  <thead><tr><th>Plate</th><th>List</th><th>Note</th><th className="text-right">Sightings</th><th>Last seen</th>{isAdmin && <th />}</tr></thead>
                  <tbody>
                    {items.map((w) => (
                      <tr key={w.id}>
                        <td><Plate display={w.plate_display} size="sm" /></td>
                        <td><Chip tone={LIST_TONE[w.list_type]}>{LIST_LABEL[w.list_type]}</Chip></td>
                        <td className="max-w-[220px]"><span className="text-muted text-xs line-clamp-2">{w.note || "No note"}</span>
                          <span className="block text-[11px] text-faint">by {w.created_by}</span></td>
                        <td className="text-right font-mono tabular-nums">{w.sightings}</td>
                        <td className="text-xs text-muted whitespace-nowrap">{w.last_seen ? <span title={fmtTime(w.last_seen)}>{fmtAgo(w.last_seen)}</span> : "Never"}</td>
                        {isAdmin && <td className="text-right">
                          <button className="btn-subtle !p-2 hover:!text-bad" onClick={() => setConfirm(w)} aria-label={`Remove ${w.plate}`}><Trash2 size={15} /></button>
                        </td>}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>

        <Card title={<span className="flex items-center gap-2"><BellRing size={15} className="text-bad" />Alerts</span>}
          subtitle={`${unackedCount} unacknowledged in view`} pad={false} className="min-w-0 self-start"
          actions={<div className="flex items-center gap-2">
            <Segmented size="sm" value={filter} onChange={setFilter} options={[{ value: "unacked", label: "Open" }, { value: "all", label: "All" }]} />
            {unackedCount > 0 && <button className="btn-ghost !py-1 !px-2 text-xs" onClick={ackAll}><CheckCheck size={14} aria-hidden />Acknowledge all</button>}
          </div>}>
          {alerts === null ? (
            <div className="p-5 space-y-2">{[0, 1, 2].map((i) => <div key={i} className="skeleton h-16" />)}</div>
          ) : alerts.length === 0 ? (
            <Empty icon={ShieldCheck} title={filter === "unacked" ? "No open alerts" : "No alerts yet"}>
              Alerts appear here in real time when a listed plate is recognised.
            </Empty>
          ) : (
            <ul className="divide-y divide-line max-h-[680px] overflow-y-auto">
              {alerts.map((a) => (
                <li key={a.id}>
                  <div className={clsx("flex items-start gap-3 px-5 py-3.5", !a.acknowledged_at && "bg-bad/[0.04]")}>
                    <span aria-hidden className={clsx("mt-1.5 h-2.5 w-2.5 rounded-full shrink-0", a.acknowledged_at ? "bg-line" : a.list_type === "deny" ? "bg-bad" : "bg-warn")} />
                    <div className="min-w-0 flex-1 space-y-1.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <Plate display={a.plate_display} size="sm" />
                        <Chip tone={LIST_TONE[a.list_type]}>{LIST_LABEL[a.list_type]}</Chip>
                      </div>
                      <div className="text-xs text-muted">{a.camera_name} · <span title={fmtTime(a.created_at)}>{fmtAgo(a.created_at)}</span></div>
                      {a.note && <div className="text-sm">{a.note}</div>}
                      {a.acknowledged_at && <div className="text-[11px] text-faint">Acknowledged by {a.acknowledged_by} · {fmtTime(a.acknowledged_at)}</div>}
                    </div>
                    <div className="flex flex-col gap-1.5 shrink-0">
                      <button className="btn-ghost !py-1 !px-2.5 text-xs" onClick={() => openEvent(a.event_id)}>View evidence</button>
                      {!a.acknowledged_at && can("operator") && (
                        <button className="btn-ghost !py-1 !px-2.5 text-xs" onClick={(e) => ack(a, e)}><Check size={14} aria-hidden />Acknowledge</button>
                      )}
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Modal open={!!confirm} onClose={() => setConfirm(null)} title="Remove from watchlist?"
        footer={<><button className="btn-ghost" onClick={() => setConfirm(null)}>Cancel</button>
          <button className="btn-danger" onClick={() => confirm && remove(confirm)}><Trash2 size={15} />Remove</button></>}>
        {confirm && <div className="space-y-3"><Plate display={confirm.plate_display} size="lg" />
          <p className="text-sm text-muted">Future sightings will no longer raise alerts. Past alerts and events are kept. The change is audit-logged.</p></div>}
      </Modal>
    </div>
  );
}
