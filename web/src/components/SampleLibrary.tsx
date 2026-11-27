import clsx from "clsx";
import { Check, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { useApp } from "../App";
import { api } from "../lib/api";
import { ms } from "../lib/format";
import { plateFormat } from "../lib/plate";
import { useWs } from "../lib/ws";
import { AuthImg, Card, Chip, ConfBar, Empty, FigureStrip, Kpi, Plate, Spinner, StatusChip, useToast } from "./ui";

export interface SampleFile {
  name: string; plate: string | null; condition: string | null; source_url: string | null; author: string | null;
  licence: string | null; bytes: number; seconds?: number | null; width?: number; height?: number;
}
interface Library { dir: string; photos: SampleFile[]; videos: SampleFile[]; labelled_photos: number }

const enc = encodeURIComponent;

function useLibrary() {
  const [lib, setLib] = useState<Library | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(() => api<Library>("/samples").then((l) => { setLib(l); setErr(""); }).catch((e) => setErr(e.message)), []);
  useEffect(() => { load(); }, [load]);
  return { lib, err, reload: load, setLib };
}

function Attribution({ f }: { f: SampleFile }) {
  if (!f.licence && !f.source_url) return <span className="text-xs text-muted">No source recorded</span>;
  return (
    <span className="text-xs text-muted">
      {f.licence || "Licence not recorded"}{f.author ? `, ${f.author}` : ""}
      {f.source_url?.startsWith("http") && <> · <a className="underline hover:text-ink" href={f.source_url} target="_blank" rel="noopener noreferrer">source</a></>}
    </span>
  );
}

export const EMPTY_HELP = (
  <>
    Put real photos in <code className="font-mono text-ink">samples/photos</code> and recorded gate clips in{" "}
    <code className="font-mono text-ink">samples/videos</code>. To download openly licensed ones from Wikimedia Commons, run{" "}
    <code className="font-mono text-ink">python scripts/fetch_samples.py commons</code>. To copy your own in, run{" "}
    <code className="font-mono text-ink">python scripts/fetch_samples.py import ~/your-folder</code>. Then reload this page.
  </>
);

function TruthEditor({ f, onSaved }: { f: SampleFile; onSaved: (f: SampleFile) => void }) {
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [plate, setPlate] = useState(f.plate ?? "");
  const [busy, setBusy] = useState(false);
  const valid = !plate || !!plateFormat(plate);
  const save = async () => {
    setBusy(true);
    try {
      const r = await api<SampleFile>("/samples/label", { method: "PUT", json: { name: f.name, plate, condition: f.condition ?? "" } });
      onSaved({ ...f, plate: r.plate });
      setOpen(false);
    } catch (e: any) { toast({ tone: "bad", title: "Could not save the true plate", body: e.message }); }
    finally { setBusy(false); }
  };
  if (!open) {
    return <button className="btn-subtle !px-1.5 !py-0.5 text-xs" onClick={() => setOpen(true)}>{f.plate ? "Edit true plate" : "Set true plate"}</button>;
  }
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <label className="sr-only" htmlFor={`truth-${f.name}`}>True plate for {f.name}</label>
      <input id={`truth-${f.name}`} className={clsx("input !w-36 !py-1 font-mono uppercase text-xs", !valid && "!border-warn")} value={plate} autoFocus
        onChange={(e) => setPlate(e.target.value.toUpperCase().replace(/[^A-Z0-9 ]/g, ""))} onKeyDown={(e) => { if (e.key === "Enter") save(); if (e.key === "Escape") setOpen(false); }}
        placeholder="as written on the plate" />
      <button className="btn-primary !py-1 text-xs" disabled={busy} onClick={save}>Save</button>
      <button className="btn-subtle !py-1 text-xs" onClick={() => setOpen(false)}>Cancel</button>
      {!valid && <span className="text-xs text-warn w-full">Not a standard Indian format. It will still be used as the answer.</span>}
    </div>
  );
}

/* ------------------------------------------------------------------ photos */
export function PhotoLibrary({ mode, store, onResult }: { mode: string; store: boolean; onResult: (r: any) => void }) {
  const { can } = useApp();
  const toast = useToast();
  const { lib, err, setLib } = useLibrary();
  const [busy, setBusy] = useState<string | null>(null);
  const [job, setJob] = useState<any>(null);
  const [batch, setBatch] = useState<any>(null);

  useWs((m) => {
    if (m.type === "job" && job && m.job.id === job.id) {
      setJob(m.job);
      if (m.job.status === "done") api(`/samples/jobs/${job.id}`).then((j) => setBatch(j.result));
      if (m.job.status === "failed") toast({ tone: "bad", title: "Batch test failed", body: m.job.message });
    }
  });

  const read = async (f: SampleFile) => {
    setBusy(f.name);
    try { onResult(await api(`/samples/photos/${enc(f.name)}/recognize?mode=${mode}&store=${store}`, { method: "POST" })); }
    catch (e: any) { toast({ tone: "bad", title: "Recognition failed", body: e.message }); }
    finally { setBusy(null); }
  };
  const runBatch = async () => {
    setBatch(null);
    try { setJob(await api(`/samples/photos/batch?mode=${mode}`, { method: "POST" })); }
    catch (e: any) { toast({ tone: "bad", title: "Could not start the batch test", body: e.message }); }
  };
  const saved = (f: SampleFile) => setLib((l) => l && { ...l, photos: l.photos.map((x) => (x.name === f.name ? f : x)),
    labelled_photos: l.photos.filter((x) => (x.name === f.name ? f.plate : x.plate)).length });

  if (err) return <Card><Empty title="The sample library could not be loaded">{err}</Empty></Card>;
  if (!lib) return <div className="grid place-items-center h-40"><Spinner label="Loading sample photos" /></div>;
  if (!lib.photos.length) return <Card><Empty title="No real photos in the library yet">{EMPTY_HELP}</Empty></Card>;

  const running = job && (job.status === "running" || job.status === "queued");
  return (
    <div className="space-y-6">
      <Card title={`Real photos (${lib.photos.length})`}
        subtitle={`From samples/photos. ${lib.labelled_photos} have a true plate recorded, so their reads can be scored.`}
        actions={can("operator") && (
          <button className="btn-primary" onClick={runBatch} disabled={running}>
            {running ? <><Spinner label="Testing" />Testing {Math.round((job.progress || 0) * 100)}%</> : `Test all ${lib.photos.length} photos`}
          </button>)}>
        <ul className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          {lib.photos.map((f) => {
            const r = batch?.rows?.find((x: any) => x.name === f.name);
            return (
              <li key={f.name} className="border border-line rounded-md overflow-hidden bg-surface flex flex-col">
                <AuthImg path={`/samples/photos/${enc(f.name)}?w=480`} alt={`Sample photo ${f.name}`} className="w-full h-40 !object-cover !rounded-none !border-0" />
                <div className="p-3 flex-1 flex flex-col gap-2">
                  <div className="text-xs font-mono truncate" title={f.name}>{f.name}</div>
                  <div className="min-h-[24px] flex items-center gap-2">
                    {f.plate ? <><span className="text-xs text-muted">True plate</span><Plate display={f.plate} size="sm" valid={!!plateFormat(f.plate)} /></>
                      : <span className="text-xs text-muted">No true plate recorded</span>}
                  </div>
                  {r && (
                    <div className="text-xs flex items-center gap-1.5">
                      {r.truth ? (r.correct ? <Check size={14} className="text-ok" aria-label="Correct" /> : <X size={14} className="text-bad" aria-label="Wrong" />) : null}
                      Read <span className="font-mono font-semibold">{r.text || "nothing"}</span>
                    </div>
                  )}
                  <Attribution f={f} />
                  <div className="mt-auto flex flex-wrap items-center gap-1.5 pt-1">
                    {can("operator") && <button className="btn-ghost !py-1 text-xs" disabled={!!busy} onClick={() => read(f)}>{busy === f.name && <Spinner />}Read this photo</button>}
                    {can("operator") && <TruthEditor f={f} onSaved={saved} />}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      </Card>
      {batch && <BatchResult b={batch} />}
    </div>
  );
}

function BatchResult({ b }: { b: any }) {
  return (
    <Card title="Batch test on the real photos" subtitle={b.labelled ? `Scored against the ${b.labelled} photos that have a true plate. Results are not stored as events.`
      : "No photo has a true plate yet, so nothing can be scored. Use Set true plate on a few photos, then test again."} pad={false}>
      <div className="px-4 pb-4">
        <FigureStrip>
          <Kpi label="Photos read" value={`${b.found} of ${b.n}`} hint="a plate region was found" />
          <Kpi label="Exact match" value={b.exact_match !== null ? `${b.exact_match}%` : "not scored"} hint={b.labelled ? `on ${b.labelled} labelled photos` : "needs true plates"} />
          <Kpi label="Character accuracy" value={b.char_accuracy !== null ? `${b.char_accuracy}%` : "not scored"} />
          <Kpi label="Wrong but accepted" value={b.labelled ? b.silent_errors : "not scored"} tone={b.silent_errors ? "bad" : undefined} hint="silent errors" />
          <Kpi label="Sent to review" value={b.review} />
          <Kpi label="Time per photo, p50" value={b.latency_p50_ms !== null ? ms(b.latency_p50_ms) : "n/a"} hint={b.latency_p95_ms !== null ? `p95 ${ms(b.latency_p95_ms)}` : undefined} />
        </FigureStrip>
      </div>
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Batch results">
        <table className="table-base">
          <thead><tr><th>Photo</th><th>True plate</th><th>Read</th><th>Result</th><th>Decision</th><th>Confidence</th><th>Time</th></tr></thead>
          <tbody>
            {b.rows.map((r: any) => (
              <tr key={r.name}>
                <td className="font-mono text-xs max-w-[220px] truncate" title={r.name}>{r.name}</td>
                <td>{r.truth ? <Plate display={r.truth} size="sm" /> : <span className="text-xs text-muted">not recorded</span>}</td>
                <td>{r.text ? <Plate display={r.display || r.text} size="sm" valid={r.valid} /> : <span className="text-xs text-muted">{r.error ? `error: ${r.error}` : "no plate found"}</span>}</td>
                <td>{r.truth ? (r.correct ? <Chip tone="ok">correct</Chip> : <Chip tone="bad">wrong, {Math.round((r.char_accuracy || 0) * 100)}% chars</Chip>) : <span className="text-xs text-muted">not scored</span>}</td>
                <td>{r.status === "error" ? <Chip tone="bad">error</Chip> : <StatusChip status={r.status} />}</td>
                <td className="w-32">{r.found ? <ConfBar value={r.conf} /> : null}</td>
                <td className="font-mono text-xs">{ms(r.ms)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="px-4 py-3 text-xs text-muted border-t border-line">
        A small photo set says how the system behaves on these pictures, not how it performs at a gate. For report numbers,
        use a frozen held-out set on the Model evaluation page.
      </p>
    </Card>
  );
}

/* ------------------------------------------------------------------ videos */
export function VideoLibrary({ onStarted }: { onStarted: (job: any) => void }) {
  const { can } = useApp();
  const toast = useToast();
  const { lib, err } = useLibrary();
  const [busy, setBusy] = useState<string | null>(null);
  const start = async (f: SampleFile) => {
    setBusy(f.name);
    try { onStarted(await api(`/samples/videos/${enc(f.name)}/process`, { method: "POST" })); }
    catch (e: any) { toast({ tone: "bad", title: "Could not process the clip", body: e.message }); }
    finally { setBusy(null); }
  };
  if (err) return <Card><Empty title="The sample library could not be loaded">{err}</Empty></Card>;
  if (!lib) return <Spinner label="Loading sample clips" />;
  return (
    <Card title={`Recorded clips (${lib.videos.length})`} subtitle="From samples/videos. Processing reads every sampled frame and stores one event per vehicle." pad={false}>
      {!lib.videos.length ? <Empty title="No recorded clips yet">{EMPTY_HELP}</Empty> : (
        <ul className="divide-y divide-line">
          {lib.videos.map((f) => (
            <li key={f.name} className="flex items-center gap-3 px-4 py-3">
              <AuthImg path={`/samples/videos/${enc(f.name)}/poster`} alt={`Frame from ${f.name}`} className="w-28 h-16 !object-cover" />
              <div className="min-w-0 flex-1">
                <div className="text-sm font-mono truncate" title={f.name}>{f.name}</div>
                <div className="text-xs text-muted">{f.seconds ? `${f.seconds} s` : ""}{f.width ? ` · ${f.width}×${f.height}` : ""}</div>
                <Attribution f={f} />
              </div>
              {can("operator") && <button className="btn-ghost !py-1 text-xs shrink-0" disabled={!!busy} onClick={() => start(f)}>{busy === f.name && <Spinner />}Process clip</button>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
