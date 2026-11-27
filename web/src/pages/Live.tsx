import clsx from "clsx";
import { Camera, CircleDot, Maximize2, Play, Radio, ShieldAlert, Square, Type, VideoOff } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useApp } from "../App";
import { Chip, ConfBar, Empty, PageHeader, Plate, ReasonChip, SourceChip, Spinner, StatusChip, useToast } from "../components/ui";
import { api, EventItem } from "../lib/api";
import { fmtTime } from "../lib/format";
import { useWs } from "../lib/ws";

export default function Live() {
  const { openEvent, can } = useApp();
  const toast = useToast();
  const [cams, setCams] = useState<any[]>([]);
  const [cam, setCam] = useState<string>("");
  const [frame, setFrame] = useState<string | null>(null);
  const [lastFrameAt, setLastFrameAt] = useState(0);
  const [feed, setFeed] = useState<EventItem[]>([]);
  const [big, setBig] = useState(() => { try { return localStorage.getItem("lpr.bigplates") === "1"; } catch { return false; } });
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(Date.now());
  const imgWrap = useRef<HTMLDivElement>(null);

  const loadCams = () => api<any[]>("/cameras").then((c) => {
    const live = c.filter((x) => x.kind !== "upload");
    setCams(live);
    // prefer a running camera, then real recorded clips, then any real camera; the synthetic demo comes last
    setCam((cur) => cur || live.find((x) => x.running)?.id || live.find((x) => x.kind === "folder" && x.clips)?.id
      || live.find((x) => x.kind !== "simulator")?.id || live[0]?.id || "");
  });
  useEffect(() => { loadCams(); const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  // refresh processing rate and current clip while a stream runs
  const anyRunning = cams.some((c) => c.running);
  useEffect(() => {
    if (!anyRunning) return;
    const t = setInterval(() => { api<any[]>("/cameras").then((c) => setCams(c.filter((x) => x.kind !== "upload"))).catch(() => {}); }, 4000);
    return () => clearInterval(t);
  }, [anyRunning]);
  useEffect(() => {
    if (!cam) return;
    setFrame(null);
    api<any>(`/events?camera=${cam}&limit=24`).then((r) => setFeed(r.items));
  }, [cam]);

  useWs((m) => {
    if (m.type === "frame" && m.kind === "camera" && m.source === cam) { setFrame(m.jpeg); setLastFrameAt(Date.now()); }
    if (m.type === "event" && m.event.camera_id === cam) setFeed((f) => [m.event, ...f].slice(0, 60));
    if (m.type === "review") setFeed((f) => f.map((e) => (e.id === m.event.id ? { ...e, ...m.event } : e)));
    if (m.type === "stream") loadCams();
  });

  const current = cams.find((c) => c.id === cam);
  const running = !!current?.running;
  const stale = running && lastFrameAt && now - lastFrameAt > 5000;

  const toggle = async () => {
    setBusy(true);
    try {
      await api(`/cameras/${cam}/${running ? "stop" : "start"}`, { method: "POST" });
      await loadCams();
      if (!running) toast({ title: "Stream starting", body: current?.kind === "simulator" ? "Synthetic demo traffic. The first vehicle appears within a few seconds."
        : current?.kind === "folder" ? "Playing the recorded clips at real speed." : "Connecting to the camera." });
    } catch (e: any) { toast({ tone: "bad", title: "Could not change stream", body: e.message }); }
    finally { setBusy(false); }
  };
  const setBigP = (v: boolean) => { setBig(v); try { localStorage.setItem("lpr.bigplates", v ? "1" : "0"); } catch { /* */ } };

  const session = feed.filter((e) => e.first_seen > new Date(Date.now() - 3600e3).toISOString());
  const latest = feed[0];

  return (
    <div className="space-y-6">
      <PageHeader icon={Radio} title="Live camera" subtitle="One lane, processed as it streams. Each vehicle becomes one record when it leaves the frame."
        actions={<>
          <select className="input !w-auto" value={cam} onChange={(e) => setCam(e.target.value)} aria-label="Camera">
            {cams.map((c) => <option key={c.id} value={c.id}>{c.name}{c.kind === "folder" ? ` (${c.clips ?? 0} clips)` : ""}{c.running ? ", streaming" : ""}</option>)}
          </select>
          <button className={clsx("btn-ghost", big && "!border-brand/50 !text-brand")} onClick={() => setBigP(!big)} title="Large plate text"><Type size={16} />Large text</button>
          {can("operator") && cam && (
            <button className={running ? "btn-danger" : "btn-primary"} onClick={toggle} disabled={busy || (!running && current?.kind === "folder" && !current?.clips)}>
              {busy ? <Spinner /> : running ? <Square size={15} /> : <Play size={15} />}{running ? "Stop stream" : "Start stream"}
            </button>
          )}
        </>} />

      <div className="grid xl:grid-cols-[1.55fr_1fr] gap-6">
        <div className="space-y-6">
          <div className="card overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5 px-4 py-3 border-b border-line">
              <div className="flex items-center gap-2 text-sm font-medium"><Camera size={15} className="text-muted" />{current?.name ?? "No camera selected"}
                <span className="text-xs text-muted font-normal">{current?.location}</span></div>
              <div className="flex items-center gap-2">
                {running ? <Chip tone={stale ? "warn" : "bad"}><CircleDot size={11} className={!stale ? "" : ""} />{stale ? "Waiting for frames" : "REC"}</Chip> : <Chip>Offline</Chip>}
                {current?.kind === "simulator" && <Chip tone="warn">Demo, synthetic</Chip>}
                {running && current?.clip && <span className="text-xs text-muted max-w-[200px] truncate" title={current.clip}>Clip: <span className="font-mono">{current.clip}</span></span>}
                {running && <span className="text-xs font-mono text-muted">{current?.fps ?? 0} fps processed</span>}
                {frame && <button className="btn-subtle !p-1.5" onClick={() => imgWrap.current?.requestFullscreen?.()} aria-label="Fullscreen"><Maximize2 size={15} /></button>}
              </div>
            </div>
            <div ref={imgWrap} className="relative aspect-video bg-black grid place-items-center">
              {frame ? <img src={`data:image/jpeg;base64,${frame}`} alt="Live camera frame with detections" className="w-full h-full object-contain" />
                : running ? <div className="text-white/70 flex flex-col items-center gap-3"><Spinner size={26} /><span className="text-sm">{current?.stream_error || "Warming up models and connecting…"}</span></div>
                : <div className="text-white/60 flex flex-col items-center gap-2 text-center px-6"><VideoOff size={30} /><span className="text-sm">Stream stopped.</span>
                  <span className="text-xs text-white/60 max-w-md">{current?.kind === "simulator" ? "Demo only. This camera renders synthetic Indian plates under day, night, blur, oblique and two-row conditions. It is not real footage."
                    : current?.kind === "folder" && !current?.clips ? <>No recorded clips yet. Put real gate videos in <code className="font-mono">samples/videos</code>, or run <code className="font-mono">python scripts/fetch_samples.py commons</code>, then reload.</>
                    : current?.kind === "folder" ? `Plays the ${current.clips} clip${current.clips === 1 ? "" : "s"} in samples/videos at real speed, in a loop. Frames are dropped when processing falls behind, as with a live camera.`
                    : "Start the stream to begin processing."}</span></div>}
              {frame && <div className="absolute bottom-3 left-3 flex gap-2 text-[11px]">
                {[["accepted_fast", "Fast path"], ["fallback_resolved", "Fallback"], ["review_pending", "Review"]].map(([k, l]) => (
                  <span key={k} className="rounded-md bg-black/60 text-white px-2 py-1 flex items-center gap-1.5"><span className={clsx("h-2 w-2 rounded-full", k === "accepted_fast" ? "bg-emerald-400" : k === "fallback_resolved" ? "bg-sky-400" : "bg-amber-400")} />{l}</span>))}
                <span className="rounded-md bg-black/60 text-white px-2 py-1 flex items-center gap-1.5"><span className="h-0.5 w-3 bg-amber-400" />Entry/exit line</span>
              </div>}
            </div>
          </div>

          {latest && (
            <button onClick={() => openEvent(latest.id)} className={clsx("card w-full p-5 text-left flex flex-wrap items-center gap-6 hover:border-brand/40 transition",
              latest.watch?.some((w) => w !== "allow") && "!border-bad/60 bg-bad/5")}>
              <div>
                <div className="h-title mb-2">Last vehicle</div>
                <Plate display={latest.plate_display} size={big ? "xl" : "lg"} valid={latest.valid} />
              </div>
              <div className="flex-1 min-w-[200px] space-y-2 text-sm">
                <div className="flex flex-wrap gap-2"><StatusChip status={latest.status} /><SourceChip source={latest.source} /><ReasonChip reason={latest.route_reason} />
                  {latest.watch?.filter((w) => w !== "allow").map((w) => <Chip key={w} tone="bad"><ShieldAlert size={12} />{w}-list</Chip>)}</div>
                <ConfBar value={latest.confidence} className="max-w-xs" />
                <div className="text-muted capitalize">{latest.direction} · {fmtTime(latest.first_seen)} · {latest.n_readings} frames fused</div>
              </div>
              {latest.thumb && <img src={`data:image/jpeg;base64,${latest.thumb}`} alt="Rectified plate" className="h-20 rounded border border-line" />}
            </button>
          )}
        </div>

        <div className="card flex flex-col min-h-[520px] max-h-[calc(100vh-180px)]">
          <div className="flex items-center justify-between px-4 py-3 border-b border-line">
            <div className="text-sm font-semibold">Event feed</div>
            <div className="flex gap-1.5 text-xs">
              <Chip>{session.length} last hour</Chip>
              <Chip tone="warn">{session.filter((e) => e.status === "review_pending").length} review</Chip>
            </div>
          </div>
          <div className="flex-1 overflow-y-auto divide-y divide-line">
            {feed.length === 0 && <Empty icon={Radio} title="No vehicles yet">Events appear here within seconds of a vehicle leaving the frame.</Empty>}
            {feed.map((e, i) => (
              <button key={e.id} onClick={() => openEvent(e.id)} className={clsx("w-full text-left px-4 py-3 hover:bg-raised flex gap-3 items-center", i === 0 && "",
                e.watch?.some((w) => w !== "allow") && "bg-bad/5")}>
                <div className="flex-1 min-w-0 space-y-1.5">
                  <div className="flex items-center gap-2 flex-wrap"><Plate display={e.plate_display} size={big ? "lg" : "md"} valid={e.valid} />
                    {e.watch?.filter((w) => w !== "allow").map((w) => <Chip key={w} tone="bad">{w}</Chip>)}</div>
                  <div className="flex items-center gap-2 text-xs text-muted"><span className="font-mono">{fmtTime(e.first_seen, false)}</span><span className="capitalize">· {e.direction}</span><span>· {(e.confidence * 100).toFixed(0)}%</span></div>
                </div>
                <StatusChip status={e.status} />
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
