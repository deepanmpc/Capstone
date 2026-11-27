import clsx from "clsx";
import {
  Check, CloudMoon, Crop, Eye, FileVideo, Filter, ImageUp, MoveDiagonal, ScanLine, ScanSearch, ScanText, SplitSquareVertical,
  Sun, Upload, Waves, X, Droplets, GitFork, Gavel, Film,
} from "lucide-react";
import { DragEvent, useEffect, useRef, useState } from "react";
import { useApp } from "../App";
import { DecisionFlow } from "../components/EventDrawer";
import { PhotoLibrary, VideoLibrary } from "../components/SampleLibrary";
import AskImage from "../components/AskImage";
import { Card, CharConf, Chip, ConfBar, Empty, PageHeader, Plate, ReasonChip, Segmented, SourceChip, Spinner, StatusChip, Switch, useToast } from "../components/ui";
import { api, EventItem } from "../lib/api";
import { fmtTime, ms, REASON_META } from "../lib/format";
import { useWs } from "../lib/ws";

const SAMPLES = [
  { c: "day", l: "Daylight", i: Sun }, { c: "night", l: "Night / IR", i: CloudMoon }, { c: "blur", l: "Motion blur", i: Waves },
  { c: "oblique", l: "Oblique 30°+", i: MoveDiagonal }, { c: "two_row", l: "Two-row", i: SplitSquareVertical }, { c: "dirty", l: "Dirty plate", i: Droplets },
];
type Mode = "hybrid" | "ocr_only" | "vlm_only";

function Step({ n, icon: Icon, title, time, tone = "muted", children, last }: { n: number; icon: any; title: string; time?: number; tone?: string; children: React.ReactNode; last?: boolean }) {
  const ring: Record<string, string> = { ok: "border-ok text-ok", warn: "border-warn text-warn", bad: "border-bad text-bad", vlm: "border-vlm text-vlm", muted: "border-line text-muted", brand: "border-brand text-brand" };
  return (
    <div className="relative flex gap-4">
      {!last && <div className="absolute left-[17px] top-10 bottom-0 w-px bg-line" />}
      <div className={clsx("relative z-[1] h-9 w-9 shrink-0 rounded-full border-2 bg-surface grid place-items-center", ring[tone])}><Icon size={16} /></div>
      <div className="flex-1 min-w-0 pb-6">
        <div className="flex items-center justify-between gap-2 mb-2"><div className="text-sm font-semibold"><span className="text-faint mr-1.5">{n}.</span>{title}</div>
          {time !== undefined && <span className="font-mono text-xs text-muted">{ms(time)}</span>}</div>
        <div className="text-sm">{children}</div>
      </div>
    </div>
  );
}

function ImageResult({ r }: { r: any }) {
  const { openEvent } = useApp();
  if (!r.found) return <Card><Empty icon={ScanLine} title="No plate found">The detector returned no plate-like regions. Try a closer or sharper image. Detection took {ms(r.detect_ms)}.</Empty></Card>;
  const b = r.best, t = b.timings, img = r.images;
  const correct = r.ground_truth ? b.text === r.ground_truth : null;
  return (
    <div className="grid 2xl:grid-cols-[1.15fr_1fr] gap-6">
      <div className="space-y-6">
        <Card pad={false}>
          <div className="bg-black rounded-t-2xl"><img src={`data:image/jpeg;base64,${img.frame}`} alt="Input with detections" className="w-full max-h-[380px] object-contain rounded-t-2xl" /></div>
          <div className="p-5 flex flex-wrap items-center gap-5">
            <div><div className="h-title mb-2">Result</div><Plate display={b.display || b.text || ""} size="xl" valid={b.valid} /></div>
            <div className="space-y-2 flex-1 min-w-[220px]">
              <div className="flex flex-wrap gap-2"><StatusChip status={b.status} /><SourceChip source={b.source} /><ReasonChip reason={b.route_reason} /></div>
              <ConfBar value={b.conf} className="max-w-xs" />
              <div className="text-xs text-muted">End-to-end {ms(r.total_ms)} · detection {ms(r.detect_ms)}</div>
            </div>
            {r.ground_truth && (
              <div className={clsx("rounded border px-4 py-3", correct ? "border-ok/40 bg-ok/10" : "border-bad/40 bg-bad/10")}>
                <div className="text-xs text-muted">{r.sample ? "True plate (from manifest)" : "Ground truth (synthetic)"}</div>
                <div className="font-mono font-bold flex items-center gap-2">{r.ground_truth}{correct ? <Check size={16} className="text-ok" /> : <X size={16} className="text-bad" />}</div>
              </div>
            )}
          </div>
          {r.event && <div className="px-5 pb-5 -mt-1"><button className="btn-ghost text-xs !py-1.5" onClick={() => openEvent(r.event.id)}>Open the stored event</button></div>}
        </Card>
        <Card title="Decision path"><DecisionFlow best={b} /></Card>
        {(r.event || r.sample) && <Card title="Ask about this image" subtitle={r.event ? "Uses the stored evidence crop" : "Uses the sample photo"}><AskImage eventId={r.event?.id} sample={r.event ? undefined : r.sample?.name} /></Card>}
        {r.candidates.length > 1 && (
          <Card title="Detector candidates" subtitle="Each region is read; the best valid, most confident one wins" pad={false}>
            <table className="table-base"><thead><tr><th>#</th><th>Source</th><th>Score</th><th>Read</th><th>Valid</th><th>OCR conf</th></tr></thead>
              <tbody>{r.candidates.map((c: any, i: number) => (
                <tr key={i} className={i === 0 ? "bg-brand/5" : ""}><td className="font-mono">{i + 1}</td><td className="text-xs">{c.source}</td><td className="font-mono text-xs">{c.score.toFixed(2)}</td>
                  <td className="font-mono">{c.text || "∅"}</td><td>{c.valid ? <Chip tone="ok">valid</Chip> : <Chip tone="bad">invalid</Chip>}</td><td className="font-mono text-xs">{(c.conf * 100).toFixed(0)}%</td></tr>))}</tbody></table>
          </Card>
        )}
      </div>

      <Card title="Pipeline trace" subtitle="Every stage, with its output and time">
        <div className="pt-1">
          <Step n={1} icon={ScanLine} title="Detect plate" time={r.detect_ms} tone="ok">
            {r.candidates.length} candidate region{r.candidates.length > 1 ? "s" : ""} · chosen via <span className="font-mono text-xs">{b.detection.source}</span> (score {b.detection.score.toFixed(2)})
          </Step>
          <Step n={2} icon={Crop} title="Crop · rectify · enhance" time={t.prep_ms} tone={b.prep.corners_found ? "ok" : "brand"}>
            <div className="grid grid-cols-3 gap-2 mb-2">
              {[["Crop", img.crop], ["Rectified", img.rectified], ["Enhanced", img.enhanced]].map(([l, s]) => (
                <figure key={l}><img src={`data:image/jpeg;base64,${s}`} alt={l} className="rounded border border-line w-full bg-black/40 object-contain h-20" /><figcaption className="text-[11px] text-muted mt-1">{l}</figcaption></figure>))}
            </div>
            <div className="text-xs text-muted">{b.prep.corners_found ? "Plate corners found, so the crop was straightened with a four-point warp" : "No reliable corners found, so the crop was only resized"}{b.prep.two_row && " · two-row plate split into rows"}</div>
            {img.rows?.length > 0 && <div className="flex gap-2 mt-2">{img.rows.map((s: string, i: number) => <img key={i} src={`data:image/jpeg;base64,${s}`} alt={`Row ${i + 1}`} className="h-10 rounded border border-line" />)}</div>}
          </Step>
          <Step n={3} icon={ScanText} title="Primary OCR" time={t.ocr_ms} tone={b.ocr.conf >= 0.85 ? "ok" : "warn"}>
            <div className="mb-2">{b.ocr.text ? <CharConf text={b.ocr.text} conf={b.ocr.char_conf} /> : <span className="text-muted">No text read</span>}</div>
            <div className="text-xs text-muted">Raw “<span className="font-mono text-ink">{b.ocr.raw}</span>” · string confidence <b className="text-ink">{(b.ocr.conf * 100).toFixed(1)}%</b> · {b.ocr.engine}</div>
          </Step>
          <Step n={4} icon={Gavel} title="Validate & correct (Indian grammar)" tone={b.grammar.valid ? (b.grammar.fixes.length ? "brand" : "ok") : "bad"}>
            {b.grammar.valid ? (<>
              <div className="flex items-center gap-2 mb-2"><Plate display={b.grammar.display} size="sm" /><Chip tone="ok">{b.grammar.fmt}</Chip>{b.grammar.state_name && <span className="text-xs text-muted">{b.grammar.state_name}</span>}</div>
              {b.grammar.fixes.length > 0 ? <div className="text-xs">Position-aware corrections: {b.grammar.fixes.map((f: any) => <span key={f.pos} className="font-mono bg-brand/10 text-brand rounded px-1.5 py-0.5 mr-1">#{f.pos + 1} {f.old}→{f.new}</span>)}</div>
                : <div className="text-xs text-muted">Valid as read. No substitutions were needed.</div>}
            </>) : <div className="text-bad text-sm">“{b.grammar.text}” is not a valid Indian registration mark and no safe look-alike correction exists.</div>}
          </Step>
          <Step n={5} icon={GitFork} title="Route" time={t.route_ms} tone={b.route === "fast" ? "ok" : "vlm"}>
            {b.route === "fast" ? <span>All three checks passed (valid format, confidence at or above τ, consistent with other reads), so it took the <b>fast path</b>.</span>
              : <span>Escalated to fallback: <b>{REASON_META[b.route_reason] ?? b.route_reason}</b>.</span>}
          </Step>
          <Step n={6} icon={ScanSearch} title="Fallback reader" time={t.fallback_ms} tone={!b.fallback && !b.fallback_error ? "muted" : b.fallback?.valid ? "vlm" : "bad"}>
            {b.route === "fast" ? <span className="text-muted">Not called. The fallback costs about a second per crop, so it only runs when the router asks for it.</span>
              : b.fallback_error ? <span className="text-bad">Unavailable ({b.fallback_error}), so the event was marked for review instead of guessing.</span>
              : b.fallback && (<>
                <div className="flex items-center gap-2 mb-1.5"><span className="font-mono font-bold">{b.fallback.text || "∅"}</span>{b.fallback.valid ? <Chip tone="ok">valid</Chip> : <Chip tone="bad">invalid</Chip>}</div>
                <ConfBar value={b.fallback.conf} className="max-w-xs mb-1.5" />
                <div className="text-xs text-muted">{b.fallback.provider === "openai_compatible" ? `VLM ${b.fallback.model}` : "Local multi-view re-reader (no VLM configured)"} · confidence from {b.fallback.conf_source}
                  {b.fallback.detail?.n ? ` · ${b.fallback.detail.support}/${b.fallback.detail.n} views agree` : ""}</div>
              </>)}
          </Step>
          <Step n={7} icon={Check} title="Decision" tone={b.status === "review_pending" ? "warn" : "ok"} last>
            <div className="flex items-center gap-2"><StatusChip status={b.status} /><span className="text-muted text-xs">{b.status === "review_pending" ? "Stored for a human to confirm or correct." : "Stored automatically with evidence."}</span></div>
          </Step>
        </div>
      </Card>
    </div>
  );
}

function ImageLab() {
  const toast = useToast();
  const [mode, setMode] = useState<Mode>("hybrid");
  const [store, setStore] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [res, setRes] = useState<any>(null);
  const [drag, setDrag] = useState(false);
  const [source, setSource] = useState<"real" | "upload" | "synthetic">("real");
  const input = useRef<HTMLInputElement>(null);

  const upload = async (f: File) => {
    setBusy("upload");
    const fd = new FormData();
    fd.append("file", f); fd.append("mode", mode); fd.append("store", String(store));
    try { setRes(await api("/recognize", { method: "POST", body: fd })); }
    catch (e: any) { toast({ tone: "bad", title: "Recognition failed", body: e.message }); }
    finally { setBusy(null); }
  };
  const sample = async (c: string) => {
    setBusy(c);
    try { setRes(await api(`/recognize/sample?condition=${c}&mode=${mode}&store=${store}`, { method: "POST" })); }
    catch (e: any) { toast({ tone: "bad", title: "Recognition failed", body: e.message }); }
    finally { setBusy(null); }
  };
  const onDrop = (e: DragEvent) => { e.preventDefault(); setDrag(false); const f = e.dataTransfer.files[0]; if (f) upload(f); };

  const config = (
    <div className="flex flex-wrap items-center gap-4">
      <span className="text-sm text-muted">Configuration</span>
      <Segmented label="Pipeline configuration" value={mode} onChange={setMode} options={[
        { value: "hybrid", label: "Hybrid (A4)", title: "Router decides fast path vs fallback" },
        { value: "ocr_only", label: "OCR only (A3)", title: "Never call the fallback" },
        { value: "vlm_only", label: "Fallback only (A5)", title: "Fallback reads every crop" }]} />
      <div className="w-56"><Switch checked={store} onChange={setStore} label="Store as event" /></div>
    </div>
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-sm text-muted">Photo source</span>
        <Segmented label="Photo source" value={source} onChange={(v) => { setSource(v); }} options={[
          { value: "real", label: "Real photos (samples folder)" }, { value: "upload", label: "Upload a photo" },
          { value: "synthetic", label: "Synthetic demo" }]} />
      </div>
      {config}
      {source === "real" && <PhotoLibrary mode={mode} store={store} onResult={(r) => { setRes(r); setTimeout(() => document.getElementById("lab-result")?.scrollIntoView({ behavior: "smooth" }), 50); }} />}
      {source !== "real" && <div className="grid lg:grid-cols-[1.2fr_1fr] gap-6">
        {source === "upload" && <div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={onDrop}
          className={clsx("card border-2 border-dashed p-8 grid place-items-center text-center transition cursor-pointer", drag ? "border-brand bg-brand/5" : "border-line hover:border-brand/50")}
          onClick={() => input.current?.click()} role="button" tabIndex={0} onKeyDown={(e) => e.key === "Enter" && input.current?.click()} aria-label="Upload an image">
          <input ref={input} type="file" accept="image/*" hidden onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
          {busy === "upload" ? <Spinner size={28} /> : <ImageUp size={32} className="text-brand" />}
          <p className="font-medium mt-3">Drop a vehicle photo or a plate crop</p>
          <p className="text-sm text-muted mt-1">JPG / PNG up to 15 MB · processed on this server, never sent outside</p>
        </div>}
        {source === "synthetic" && <Card title="Synthetic demo plates" subtitle="Generated HSRP-style scenes (dataset D3). Useful to see each stage; not real photos.">
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            {SAMPLES.map((s) => (
              <button key={s.c} className="btn-ghost justify-start !py-2.5" disabled={!!busy} onClick={() => sample(s.c)}>
                {busy === s.c ? <Spinner /> : <s.i size={16} className="text-brand" />}{s.l}
              </button>
            ))}
          </div>
        </Card>}
      </div>}
      <div id="lab-result" />
      {res ? <ImageResult r={res} /> : !busy && (
        <Card><Empty title="Run a recognition to see the full pipeline trace">Each stage (detection, rectification, OCR, grammar, routing and fallback) is shown with its output, confidence and time.</Empty></Card>
      )}
      {busy && !res && <div className="grid place-items-center h-40"><Spinner size={24} /></div>}
    </div>
  );
}

function VideoLab() {
  const toast = useToast();
  const { openEvent } = useApp();
  const [jobs, setJobs] = useState<any[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [frame, setFrame] = useState<string | null>(null);
  const [events, setEvents] = useState<Record<string, EventItem[]>>({});
  const [uploading, setUploading] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => { api<any[]>("/jobs").then((j) => setJobs(j.filter((x) => x.kind === "video"))); }, []);
  useWs((m) => {
    if (m.type === "job" && m.job.kind === "video") setJobs((js) => [m.job, ...js.filter((j) => j.id !== m.job.id)]);
    if (m.type === "frame" && m.kind === "job" && m.source === active) setFrame(m.jpeg);
    if (m.type === "event" && m.event.job_id) setEvents((e) => ({ ...e, [m.event.job_id]: [m.event, ...(e[m.event.job_id] || [])] }));
  });

  const upload = async (f: File) => {
    setUploading(true);
    const fd = new FormData(); fd.append("file", f); fd.append("target_fps", "6");
    try { const j = await api("/jobs/video", { method: "POST", body: fd }); setJobs((js) => [j, ...js]); setActive(j.id); setFrame(null); }
    catch (e: any) { toast({ tone: "bad", title: "Upload failed", body: e.message }); }
    finally { setUploading(false); }
  };
  const job = jobs.find((j) => j.id === active);

  return (
    <div className="grid xl:grid-cols-[1.4fr_1fr] gap-6">
      <div className="space-y-6">
        <div className="card border-2 border-dashed border-line hover:border-brand/50 p-8 text-center cursor-pointer" onClick={() => input.current?.click()} role="button" tabIndex={0}>
          <input ref={input} type="file" accept="video/*" hidden onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
          {uploading ? <Spinner size={26} /> : <FileVideo size={30} className="text-brand mx-auto" />}
          <p className="font-medium mt-3">Upload recorded gate video</p>
          <p className="text-sm text-muted mt-1">MP4 / AVI / MOV · vehicles are tracked, each pass is fused into one event · the video is deleted after processing</p>
        </div>
        <div className="card overflow-hidden">
          <div className="px-4 py-3 border-b border-line text-sm font-medium flex justify-between items-center"><span className="flex items-center gap-2"><Film size={15} className="text-muted" />{job ? job.filename : "Processing preview"}</span>
            {job && <Chip tone={job.status === "done" ? "ok" : job.status === "failed" ? "bad" : "brand"}>{job.status}</Chip>}</div>
          <div className="aspect-video bg-black grid place-items-center">
            {frame ? <img src={`data:image/jpeg;base64,${frame}`} alt="Processing preview" className="w-full h-full object-contain" />
              : <span className="text-white/50 text-sm">{job?.status === "running" ? "Waiting for frames…" : "Select or upload a video"}</span>}
          </div>
          {job && <div className="h-1.5 bg-raised"><div className="h-full bg-brand transition-all" style={{ width: `${(job.progress || 0) * 100}%` }} /></div>}
        </div>
      </div>
      <div className="space-y-6">
        <VideoLibrary onStarted={(j) => { setJobs((js) => [j, ...js]); setActive(j.id); setFrame(null); }} />
        <Card title="Jobs" pad={false}>
          {jobs.length === 0 ? <Empty icon={Upload} title="No video jobs yet" /> : (
            <div className="divide-y divide-line">{jobs.map((j) => (
              <button key={j.id} onClick={() => { setActive(j.id); setFrame(null); }} className={clsx("w-full text-left px-5 py-3 hover:bg-raised", active === j.id && "bg-raised")}>
                <div className="flex justify-between text-sm"><span className="truncate font-medium">{j.filename}</span><span className="text-xs text-muted">{fmtTime(j.created_at)}</span></div>
                <div className="flex items-center gap-3 mt-1.5"><div className="flex-1 h-1.5 rounded-full bg-raised overflow-hidden"><div className={clsx("h-full", j.status === "failed" ? "bg-bad" : "bg-brand")} style={{ width: `${(j.progress || 0) * 100}%` }} /></div>
                  <span className="text-xs font-mono text-muted">{j.events} events</span></div>
                {j.stats && <div className="text-[11px] text-muted mt-1 font-mono">{j.stats.frames} frames · {j.stats.readings} readings · {Object.entries(j.stats).filter(([k]) => k.startsWith("route_") && k !== "route_accept").map(([k, v]) => `${k.slice(6)} ${v}`).join(" · ")}</div>}
              </button>))}</div>
          )}
        </Card>
        {active && (events[active]?.length ?? 0) > 0 && (
          <Card title="Vehicle passes found" pad={false}>
            <div className="divide-y divide-line">{events[active].map((e) => (
              <button key={e.id} onClick={() => openEvent(e.id)} className="w-full flex items-center justify-between gap-3 px-5 py-3 hover:bg-raised">
                <Plate display={e.plate_display} size="sm" valid={e.valid} /><span className="text-xs text-muted">{e.n_readings} frames</span><StatusChip status={e.status} />
              </button>))}</div>
          </Card>
        )}
      </div>
    </div>
  );
}

export default function Recognize() {
  const [tab, setTab] = useState<"image" | "video">("image");
  return (
    <div>
      <PageHeader icon={Eye} title="Recognition lab" subtitle="Run the hybrid pipeline on an image or recorded video and inspect every decision"
        actions={<Segmented value={tab} onChange={setTab} label="Input type" options={[{ value: "image", label: "Image" }, { value: "video", label: "Video" }]} />} />
      {tab === "image" ? <ImageLab /> : <VideoLab />}
    </div>
  );
}

