import clsx from "clsx";
import { ArrowRight, Check, Cpu, History, Pencil, Trash2 } from "lucide-react";
import { Fragment, useEffect, useState } from "react";
import { useApp } from "../App";
import { api, EventDetail } from "../lib/api";
import { fmtTime, ms, REASON_META, SOURCE_META, STATUS_META } from "../lib/format";
import { useWs } from "../lib/ws";
import { AuthImg, CharConf, Chip, ConfBar, Drawer, Modal, Plate, ReasonChip, SourceChip, Spinner, StatusChip, useToast } from "./ui";
import AskImage from "./AskImage";

export function DecisionFlow({ best, thresholds }: { best: any; thresholds?: any }) {
  if (!best) return null;
  const tau = thresholds?.tau ?? 0.85;
  const steps = [
    { k: "OCR", v: best.ocr?.text || "∅", sub: `${(best.ocr?.conf * 100).toFixed(0)}% · ${best.ocr?.engine ?? ""}`, tone: best.ocr?.conf >= tau ? "ok" : "warn" },
    { k: "Grammar", v: best.grammar?.valid ? best.grammar.display : "invalid", sub: best.grammar?.fixes?.length ? `${best.grammar.fixes.length} correction(s)` : best.grammar?.fmt, tone: best.grammar?.valid ? (best.grammar?.fixes?.length ? "brand" : "ok") : "bad" },
    { k: "Router", v: best.route === "fast" ? "Fast path" : "Fallback", sub: REASON_META[best.route_reason] ?? best.route_reason, tone: best.route === "fast" ? "ok" : "vlm" },
  ];
  if (best.route !== "fast") {
    steps.push(best.fallback
      ? { k: "Fallback", v: best.fallback.text || "∅", sub: `${(best.fallback.conf * 100).toFixed(0)}% · ${best.fallback.provider === "openai_compatible" ? best.fallback.model : "local re-reader"}`, tone: best.fallback.valid ? "vlm" : "bad" }
      : { k: "Fallback", v: "unavailable", sub: best.fallback_error ?? "", tone: "bad" });
  }
  steps.push({ k: "Decision", v: best.display || best.text || "not read", sub: STATUS_META[best.status]?.label ?? best.status, tone: best.status === "review_pending" ? "warn" : "ok" });
  const toneCls: Record<string, string> = { ok: "border-ok/40", warn: "border-warn/50", bad: "border-bad/50", vlm: "border-vlm/50", brand: "border-brand/50" };
  return (
    <div className="flex flex-wrap items-stretch gap-2">
      {steps.map((s, i) => (
        <div key={s.k} className="flex items-center gap-2">
          <div className={clsx("rounded border-2 bg-raised px-3 py-2 min-w-[120px]", toneCls[s.tone])}>
            <div className="text-[11px] text-muted font-medium">{s.k}</div>
            <div className="font-mono font-bold text-sm mt-0.5">{s.v}</div>
            <div className="text-[11px] text-muted">{s.sub}</div>
          </div>
          {i < steps.length - 1 && <ArrowRight size={16} className="text-faint shrink-0" />}
        </div>
      ))}
    </div>
  );
}

export default function EventDrawer({ id, onClose }: { id: string | null; onClose: () => void }) {
  const { can, refreshCounts, openEvent } = useApp();
  const toast = useToast();
  const [ev, setEv] = useState<EventDetail | null>(null);
  const [err, setErr] = useState("");
  const [correcting, setCorrecting] = useState(false);
  const [erasing, setErasing] = useState(false);
  const [plate, setPlate] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () => {
    if (!id) return;
    setErr("");
    api<EventDetail>(`/events/${id}`).then((d) => { setEv(d); setPlate(d.plate); }).catch((e) => setErr(e.message));
  };
  useEffect(() => { setEv(null); load(); }, [id]);
  useWs((m) => { if (m.type === "review" && m.event.id === id) load(); });

  const review = async (action: "confirm" | "correct") => {
    setBusy(true);
    try {
      await api(`/events/${id}/review`, { method: "POST", json: { action, plate: action === "correct" ? plate : undefined, reason } });
      toast({ tone: "ok", title: action === "confirm" ? "Reading confirmed" : "Correction saved" });
      setCorrecting(false); setReason(""); load(); refreshCounts();
    } catch (e: any) { toast({ tone: "bad", title: "Review failed", body: e.message }); }
    finally { setBusy(false); }
  };
  const erase = async () => {
    setBusy(true);
    try {
      await api(`/events/${id}?reason=${encodeURIComponent(reason || "erasure request")}`, { method: "DELETE" });
      toast({ tone: "ok", title: "Event and evidence erased" }); setErasing(false); onClose();
    } catch (e: any) { toast({ tone: "bad", title: "Erase failed", body: e.message }); }
    finally { setBusy(false); }
  };

  const best = ev?.trace?.best;
  const tau = ev?.thresholds?.tau ?? 0.85;

  return (
    <Drawer open={!!id} onClose={onClose} width="max-w-4xl" title={ev ? (
      <div className="flex flex-wrap items-center gap-3"><Plate display={ev.plate_display} size="lg" valid={ev.valid} /><StatusChip status={ev.status} /></div>
    ) : <span className="text-muted">Event</span>}>
      {err && <div className="text-bad">{err}</div>}
      {!ev && !err && <div className="grid place-items-center h-64"><Spinner size={22} /></div>}
      {ev && (
        <div className="space-y-6">
          <dl className="card grid grid-cols-2 sm:grid-cols-4 text-sm [&>div]:px-4 [&>div]:py-2.5 [&>div+div]:border-l [&>div]:border-line">
            {[{ l: "First seen (IST)", v: fmtTime(ev.first_seen) }, { l: "Camera", v: ev.camera_name }, { l: "Direction", v: ev.direction },
              { l: "Readings fused", v: `${ev.n_readings}` }].map((x) => (
              <div key={x.l}><dt className="text-xs text-muted">{x.l}</dt><dd className={clsx("font-medium mt-0.5 truncate", x.l === "Direction" && "capitalize")}>{x.v}</dd></div>
            ))}
          </dl>

          {can("operator") && (
            <div className={clsx("rounded-md border p-4", ev.status === "review_pending" ? "border-warn/40 bg-warn/5" : "border-line bg-surface")}>
              {!correcting ? (
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="text-sm">{ev.status === "review_pending" ? <><b>Needs a human decision.</b> <span className="text-muted">Confirm the reading or correct it.</span></>
                    : ev.status === "operator_corrected" ? <span className="text-muted">Verified by {ev.reviews.at(-1)?.username}.</span>
                    : <span className="text-muted">Auto-accepted. You can still verify or correct it.</span>}</div>
                  {ev.status !== "operator_corrected" && (
                    <div className="flex gap-2">
                      <button className="btn-primary" disabled={busy || !ev.valid} onClick={() => review("confirm")} title={!ev.valid ? "Invalid format, use Correct instead" : ""}><Check size={15} />Confirm</button>
                      <button className="btn-ghost" onClick={() => setCorrecting(true)}><Pencil size={15} />Correct</button>
                    </div>
                  )}
                </div>
              ) : (
                <div className="grid sm:grid-cols-[1fr_1.4fr_auto] gap-3 items-end">
                  <label><span className="label">Correct plate</span><input className="input font-mono uppercase text-base" value={plate} onChange={(e) => setPlate(e.target.value.toUpperCase())} autoFocus /></label>
                  <label><span className="label">Reason (logged)</span><input className="input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. last digit occluded, verified from crop" /></label>
                  <div className="flex gap-2"><button className="btn-primary" disabled={busy || !plate} onClick={() => review("correct")}>Save</button><button className="btn-subtle" onClick={() => setCorrecting(false)}>Cancel</button></div>
                </div>
              )}
            </div>
          )}

          <section>
            <h3 className="h-title mb-3">Evidence</h3>
            {ev.has_crop ? (
              <div className="grid sm:grid-cols-[1.3fr_1fr] gap-3">
                <AuthImg path={`/events/${ev.id}/crop`} alt="Plate evidence crop" className="w-full max-h-64" showHash />
                <div className="grid gap-3">
                  {ev.has_trace_images && <>
                    <div><div className="text-[11px] text-muted mb-1">Rectified (4-point warp)</div><AuthImg path={`/events/${ev.id}/crop?kind=rectified`} alt="Rectified plate" className="w-full" /></div>
                    <div><div className="text-[11px] text-muted mb-1">Enhanced (CLAHE · unsharp · bilateral)</div><AuthImg path={`/events/${ev.id}/crop?kind=enhanced`} alt="Enhanced plate" className="w-full" /></div>
                  </>}
                </div>
              </div>
            ) : <div className="rounded border border-dashed border-line p-6 text-sm text-muted text-center">Evidence purged {ev.crop_purged_at ? `on ${fmtTime(ev.crop_purged_at)}` : ""} under the retention policy. Text record retained.</div>}
          </section>

          {ev.has_crop && (
            <section>
              <h3 className="h-title mb-3">Ask about this image</h3>
              <AskImage eventId={ev.id} />
            </section>
          )}

          <section>
            <h3 className="h-title mb-3">Why this result</h3>
            <DecisionFlow best={best} thresholds={ev.thresholds} />
            <div className="grid sm:grid-cols-2 gap-4 mt-4">
              <div className="card p-4">
                <div className="text-xs text-muted mb-2">Primary OCR characters {best?.grammar?.fixes?.length ? "· corrections highlighted" : ""}</div>
                {best?.ocr?.text ? <CharConf text={best.grammar?.valid ? best.grammar.text : best.ocr.text} conf={best.ocr.char_conf} fixes={best.grammar?.fixes} /> : <span className="text-sm text-muted">No characters read</span>}
                <div className="mt-3 text-xs text-muted">Raw: <span className="font-mono text-ink">{best?.ocr?.raw || "nothing read"}</span></div>
              </div>
              <div className="card p-4 space-y-2.5 text-sm">
                <div className="flex justify-between"><span className="text-muted">Final confidence</span><ConfBar value={ev.confidence} threshold={tau} className="w-40" /></div>
                <div className="flex justify-between items-center"><span className="text-muted">Source</span><SourceChip source={ev.source} /></div>
                <div className="flex justify-between items-center"><span className="text-muted">Route of winning reading</span><ReasonChip reason={ev.route_reason} /></div>
                {ev.fusion?.escalations && Object.keys(ev.fusion.escalations).length > 0 && <div className="flex justify-between items-center"><span className="text-muted">Frames escalated</span><span className="text-xs font-mono">{Object.entries(ev.fusion.escalations).map(([k, v]) => `${REASON_META[k] ?? k} ×${v}`).join(", ")}</span></div>}
                <div className="flex justify-between"><span className="text-muted">Format</span><span className="capitalize">{ev.plate_format}{ev.state_code ? ` · ${ev.state_code}` : ""}</span></div>
                <div className="flex justify-between"><span className="text-muted">Pipeline latency</span><span className="font-mono">{ms(ev.latency_ms)}</span></div>
                {best?.fallback?.detail?.reads && <div className="text-xs text-muted pt-1">Fallback views agreeing: {best.fallback.detail.support}/{best.fallback.detail.n}</div>}
              </div>
            </div>
          </section>

          {ev.fusion?.position_shares?.length > 1 && (
            <section>
              <h3 className="h-title mb-3">Multi-frame fusion</h3>
              <div className="card p-4">
                <div className="flex flex-wrap gap-1.5">
                  {ev.plate.split("").map((c, i) => {
                    const s = ev.fusion.position_shares[i] ?? 1;
                    return <div key={i} className="flex flex-col items-center gap-1"><span className="font-mono font-bold">{c}</span>
                      <div className="h-10 w-5 rounded bg-raised overflow-hidden flex items-end"><div className={clsx("w-full", s > 0.9 ? "bg-ok" : s > 0.7 ? "bg-warn" : "bg-bad")} style={{ height: `${s * 100}%` }} /></div>
                      <span className="text-[10px] font-mono text-muted">{Math.round(s * 100)}</span></div>;
                  })}
                </div>
                <p className="text-xs text-muted mt-3">Per-position share of confidence-weighted votes across {ev.fusion.n_used} of {ev.fusion.n_total} readings.
                  {ev.fusion.alternatives?.length > 1 && <> Alternatives: {ev.fusion.alternatives.slice(1).map((a: any) => `${a[0]} (×${a[1]})`).join(", ")}</>}</p>
              </div>
            </section>
          )}

          <section>
            <h3 className="h-title mb-3">Per-frame readings ({ev.readings.length})</h3>
            <div className="card overflow-x-auto" tabIndex={0} role="region" aria-label="Scrollable table">
              <table className="table-base">
                <thead><tr><th>Frame</th><th>OCR</th><th>Conf</th><th>Corrected</th><th>Route</th><th>Fallback</th><th>Final</th></tr></thead>
                <tbody>
                  {ev.readings.map((r, i) => (
                    <tr key={i}>
                      <td className="font-mono text-muted">{r.frame_idx}</td>
                      <td className="font-mono">{r.ocr_text || "∅"}</td>
                      <td className="font-mono text-xs">{(r.ocr_conf * 100).toFixed(0)}%</td>
                      <td className="font-mono">{r.corrected}{!r.valid && <Chip tone="bad" className="ml-1.5">invalid</Chip>}</td>
                      <td><ReasonChip reason={r.route_reason} /></td>
                      <td className="font-mono text-xs">{r.fallback_text ? `${r.fallback_text} · ${(r.fallback_conf * 100).toFixed(0)}%` : "not called"}</td>
                      <td className="font-mono font-semibold">{r.final_text}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {ev.reviews.length > 0 && (
            <section>
              <h3 className="h-title mb-3">Review history</h3>
              <div className="space-y-2">{ev.reviews.map((r, i) => (
                <div key={i} className="card px-4 py-3 text-sm flex flex-wrap items-center gap-2">
                  <b>{r.username}</b><span className="text-muted">{r.action === "confirm" ? "confirmed" : "corrected"}</span>
                  <span className="font-mono">{r.old_value}</span>{r.action !== "confirm" && <><ArrowRight size={13} /><span className="font-mono">{r.new_value}</span></>}
                  {r.reason && <span className="text-muted">Reason: {r.reason}</span>}<span className="ml-auto text-xs text-muted">{fmtTime(r.created_at)}</span>
                </div>))}
              </div>
            </section>
          )}

          <section>
            <h3 className="h-title mb-3 flex items-center gap-2"><History size={14} />Plate history · seen {ev.history_count}×</h3>
            {ev.history.length ? (
              <div className="card divide-y divide-line">{ev.history.map((h) => (
                <button key={h.id} onClick={() => openEvent(h.id)} className="w-full flex items-center gap-3 px-4 py-2.5 text-sm hover:bg-raised text-left">
                  <span className="font-mono text-muted w-36">{fmtTime(h.first_seen)}</span><span className="flex-1 truncate">{h.camera_name}</span>
                  <span className="capitalize text-muted w-14">{h.direction}</span><StatusChip status={h.status} />
                </button>))}</div>
            ) : <p className="text-sm text-muted">First sighting of this plate.</p>}
          </section>

          <section>
            <h3 className="h-title mb-3 flex items-center gap-2"><Cpu size={14} />Lineage</h3>
            <div className="card p-4 grid sm:grid-cols-2 gap-x-6 gap-y-1.5 text-xs font-mono">
              <div className="text-muted">pipeline</div><div>{ev.pipeline_version}</div>
              {Object.entries(ev.model_versions || {}).map(([k, v]) => <Fragment key={k}><div className="text-muted">{k}</div><div className="break-all">{v}</div></Fragment>)}
              {Object.entries(ev.thresholds || {}).map(([k, v]) => <Fragment key={k}><div className="text-muted">{k}</div><div>{String(v)}</div></Fragment>)}
              <div className="text-muted">crop sha256</div><div className="break-all">{ev.crop_sha256}</div>
              <div className="text-muted">event id</div><div className="break-all">{ev.id}</div>
            </div>
          </section>

          {can("admin") && (
            <div className="flex justify-end"><button className="btn-danger" onClick={() => setErasing(true)}><Trash2 size={15} />Erase event (data-subject request)</button></div>
          )}
        </div>
      )}
      <Modal open={erasing} onClose={() => setErasing(false)} title="Erase event and evidence?"
        footer={<><button className="btn-subtle" onClick={() => setErasing(false)}>Cancel</button><button className="btn-danger" disabled={busy || reason.length < 3} onClick={erase}>Erase permanently</button></>}>
        <p className="text-sm text-muted mb-3">Deletes the event, readings and crop. The audit log records the erasure and reason but not the plate text (DPDP Act, 2023).</p>
        <label><span className="label">Reason</span><input className="input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. erasure request #42" /></label>
      </Modal>
    </Drawer>
  );
}

