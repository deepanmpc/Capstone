import clsx from "clsx";
import { Check, ClipboardCheck, Keyboard, PartyPopper, Pencil, SkipForward } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useApp } from "../App";
import { DecisionFlow } from "../components/EventDrawer";
import { AuthImg, CharConf, Chip, ConfBar, Empty, PageHeader, Plate, ReasonChip, Spinner, useToast } from "../components/ui";
import { api, EventDetail, EventItem } from "../lib/api";
import { fmtAgo, fmtTime } from "../lib/format";
import { plateFormat } from "../lib/plate";
import { useWs } from "../lib/ws";


export default function Review() {
  const { refreshCounts, openEvent } = useApp();
  const toast = useToast();
  const [queue, setQueue] = useState<EventItem[] | null>(null);
  const [idx, setIdx] = useState(0);
  const [ev, setEv] = useState<EventDetail | null>(null);
  const [plate, setPlate] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const loadQueue = useCallback(() => api<any>("/review-queue?limit=200").then((r) => setQueue(r.items)), []);
  useEffect(() => { loadQueue(); }, [loadQueue]);
  useWs((m) => {
    if (m.type === "event" && m.event.status === "review_pending") setQueue((q) => (q ? [...q, m.event] : q));
    if (m.type === "review") setQueue((q) => q?.filter((e) => e.id !== m.event.id) ?? q);
  });

  const current = queue?.[Math.min(idx, (queue?.length ?? 1) - 1)];
  useEffect(() => {
    if (!current) { setEv(null); return; }
    setEv(null);
    api<EventDetail>(`/events/${current.id}`).then((d) => {
      setEv(d);
      const fb = d.trace?.best?.fallback;
      setPlate(d.valid ? d.plate : fb?.valid ? fb.text : d.plate);
      setReason("");
    });
  }, [current?.id]);

  const act = async (action: "confirm" | "correct") => {
    if (!current || busy) return;
    setBusy(true);
    try {
      await api(`/events/${current.id}/review`, { method: "POST", json: { action, plate: action === "correct" ? plate : undefined, reason } });
      setQueue((q) => q?.filter((e) => e.id !== current.id) ?? q);
      setDone((d) => d + 1);
      refreshCounts();
    } catch (e: any) {
      toast({ tone: e.status === 409 ? "warn" : "bad", title: e.status === 409 ? "Already resolved by someone else" : "Could not save", body: e.message });
      if (e.status === 409) setQueue((q) => q?.filter((x) => x.id !== current.id) ?? q);
    } finally { setBusy(false); }
  };

  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const typing = (e.target as HTMLElement)?.tagName === "INPUT";
      if (typing) {
        if (e.key === "Enter") { e.preventDefault(); act(plate === ev?.plate ? "confirm" : "correct"); }
        if (e.key === "Escape") (e.target as HTMLElement).blur();
        return;
      }
      if (e.key === "a" || e.key === "A") { e.preventDefault(); if (ev?.valid) act("confirm"); }
      if (e.key === "c" || e.key === "C") { e.preventDefault(); inputRef.current?.focus(); inputRef.current?.select(); }
      if (e.key === "j" || e.key === "ArrowDown") setIdx((i) => Math.min(i + 1, (queue?.length ?? 1) - 1));
      if (e.key === "k" || e.key === "ArrowUp") setIdx((i) => Math.max(0, i - 1));
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  });

  const fmt = plateFormat(plate);
  const valid = !!fmt;
  const best = ev?.trace?.best;

  return (
    <div className="space-y-6">
      <PageHeader icon={ClipboardCheck} title="Review queue" subtitle="Low-confidence, invalid or disputed reads wait here for a human decision"
        actions={<div className="hidden md:flex items-center gap-3 text-xs text-muted"><Keyboard size={14} /><span><span className="kbd">A</span> confirm</span><span><span className="kbd">C</span> correct</span><span><span className="kbd">↵</span> save</span><span><span className="kbd">J</span>/<span className="kbd">K</span> next/prev</span></div>} />

      {queue === null ? <div className="grid place-items-center h-64"><Spinner size={22} /></div> : queue.length === 0 ? (
        <div className="card"><Empty icon={PartyPopper} title="All caught up">{done ? `You resolved ${done} item${done > 1 ? "s" : ""} this session. ` : ""}New uncertain reads will appear here automatically.</Empty></div>
      ) : (
        <div className="grid xl:grid-cols-[320px_1fr] gap-6">
          <div className="card overflow-hidden xl:max-h-[calc(100vh-200px)] flex flex-col">
            <div className="px-4 py-3 border-b border-line text-sm flex justify-between"><b>{queue.length} pending</b>{done > 0 && <span className="text-ok text-xs">{done} resolved</span>}</div>
            <div className="overflow-y-auto divide-y divide-line">
              {queue.map((e, i) => (
                <button key={e.id} onClick={() => setIdx(i)} className={clsx("w-full text-left px-4 py-3 flex items-center gap-3", i === idx ? "bg-brand/10 border-l-2 border-brand" : "hover:bg-raised border-l-2 border-transparent")}>
                  <div className="flex-1 min-w-0"><Plate display={e.plate_display} size="sm" valid={e.valid} /><div className="text-[11px] text-muted mt-1 truncate" title={e.camera_name}>{e.camera_name} · {fmtAgo(e.first_seen)}</div></div>
                  <ReasonChip reason={e.route_reason} />
                </button>
              ))}
            </div>
          </div>

          {!ev ? <div className="card grid place-items-center h-96"><Spinner size={22} /></div> : (
            <div className="space-y-5">
              <div className="card p-5">
                <div className="grid lg:grid-cols-[1.4fr_1fr] gap-5">
                  <div className="space-y-3">
                    {ev.has_crop ? <AuthImg path={`/events/${ev.id}/crop`} alt="Plate evidence" className="w-full max-h-[300px]" showHash /> : <div className="rounded border border-dashed border-line p-10 text-center text-sm text-muted">Evidence purged</div>}
                    {ev.has_trace_images && <AuthImg path={`/events/${ev.id}/crop?kind=enhanced`} alt="Enhanced plate" className="w-full max-h-28" />}
                  </div>
                  <div className="space-y-4">
                    <div className="flex flex-wrap gap-2"><ReasonChip reason={ev.route_reason} /><Chip>{ev.camera_name}</Chip><Chip>{fmtTime(ev.first_seen)}</Chip></div>
                    <div><div className="label">System reading</div><Plate display={ev.plate_display} size="lg" valid={ev.valid} /><ConfBar value={ev.confidence} threshold={ev.thresholds?.tau} className="mt-2" /></div>
                    {best?.ocr?.text && <div><div className="label">Primary OCR per character</div><CharConf text={best.ocr.text} conf={best.ocr.char_conf} /></div>}
                    {best?.fallback && <div className="text-sm"><span className="label">Fallback suggested</span><span className="font-mono font-bold">{best.fallback.text || "∅"}</span> <span className="text-muted text-xs">({(best.fallback.conf * 100).toFixed(0)}%{best.fallback.valid ? "" : ", invalid"})</span></div>}
                    {ev.history_count > 1 && <div className="text-xs text-muted">This plate has been seen {ev.history_count - 1} other time(s).</div>}
                  </div>
                </div>
              </div>

              <div className="card p-5">
                <div className="grid md:grid-cols-[1fr_1.3fr] gap-4 items-end">
                  <label><span className="label">Plate as you read it</span>
                    <input ref={inputRef} className={clsx("input font-mono uppercase text-xl !py-2.5", plate && !valid && "!ring-2 !ring-warn/60")} value={plate}
                      onChange={(e) => setPlate(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ""))} aria-describedby="plate-hint" />
                    <span id="plate-hint" className={clsx("text-[11px] mt-1 block", valid ? "text-ok" : "text-warn")}>{valid ? `Valid ${fmt === "bh" ? "Bharat-series" : fmt === "delhi" ? "Delhi" : "standard"} format` : "Not a valid Indian mark (state code, 2-digit RTO, 4-digit number). Add a reason to save it anyway."}</span></label>
                  <label><span className="label">Reason (optional, stored in the audit log)</span><input className="input !py-2.5" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. last digit hidden by tow hook" /></label>
                </div>
                <div className="flex flex-wrap gap-2 mt-4">
                  <button className="btn-primary" disabled={busy || !ev.valid || plate !== ev.plate} onClick={() => act("confirm")}><Check size={16} />Confirm reading <span className="kbd !bg-transparent !border-brand-ink/30 !text-brand-ink">A</span></button>
                  <button className="btn-ghost" disabled={busy || !plate || plate === ev.plate || (!valid && !reason)} onClick={() => act("correct")}><Pencil size={15} />Save correction <span className="kbd">↵</span></button>
                  <button className="btn-subtle" onClick={() => setIdx((i) => Math.min(i + 1, queue.length - 1))}><SkipForward size={15} />Skip <span className="kbd">J</span></button>
                  <button className="btn-subtle ml-auto" onClick={() => openEvent(ev.id)}>Full evidence</button>
                </div>
              </div>
              <div className="card p-5"><div className="h-title mb-3">How the system got here</div><DecisionFlow best={best} thresholds={ev.thresholds} /></div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
