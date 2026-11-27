import clsx from "clsx";
import { AlertTriangle, ClipboardCopy, FileArchive, FlaskConical, Play, Upload } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { useApp } from "../App";
import { Card, Chip, Empty, Field, FigureStrip, Kpi, PageHeader, Plate, Segmented, Spinner, StatusChip, useToast } from "../components/ui";
import { api } from "../lib/api";
import { fmtTime, REASON_META } from "../lib/format";
import { useWs } from "../lib/ws";
import { axis, CAT } from "../lib/chart";

const COND_LABEL: Record<string, string> = {
  day: "Day", night: "Night", blur: "Motion blur", oblique: "Oblique", two_row: "Two-row", dirty: "Dirty", unknown: "Unlabelled",
};

function ablationMarkdown(r: any): string {
  const head = "| Config | Description | EM (%) | CA (%) | Fallback (%) | Review (%) | Silent err (%) | Mean latency (ms) | p95 (ms) |";
  const sep = "|---|---|---:|---:|---:|---:|---:|---:|---:|";
  const rows = r.results.map((x: any) =>
    `| ${x.config} | ${x.label} | ${x.exact_match} | ${x.char_accuracy} | ${x.fallback_rate} | ${x.review_rate} | ${x.silent_error_rate} | ${x.latency_mean_ms} | ${x.latency_p95_ms} |`);
  return [head, sep, ...rows, "", `n = ${r.n} (detected ${r.detected}); τ = ${r.tau}, τ_v = ${r.tau_v}; fallback = ${r.fallback_provider}`].join("\n");
}

function RunResult({ run }: { run: any }) {
  const toast = useToast();
  const r = run.result;
  const byCond = useMemo(() => {
    if (!r?.results) return [];
    const get = (c: string) => r.results.find((x: any) => x.config === c);
    const a1 = get("A1"), a3 = get("A3"), a4 = get("A4");
    const conds = Object.keys((a4 ?? a1)?.by_condition ?? {});
    return conds.map((c) => ({
      cond: COND_LABEL[c] ?? c, n: (a4 ?? a1).by_condition[c].n,
      A1: a1?.by_condition[c]?.em, A3: a3?.by_condition[c]?.em, A4: a4?.by_condition[c]?.em,
    }));
  }, [r]);

  if (!r?.results) return <Empty icon={FlaskConical} title={run.status === "running" ? "Run in progress…" : "No result"} />;
  const a1 = r.results.find((x: any) => x.config === "A1");
  const a4 = r.results.find((x: any) => x.config === "A4");
  const gain = a1 && a4 ? (a4.exact_match - a1.exact_match).toFixed(1) : null;
  const synthetic = String(run.dataset).startsWith("synthetic");

  const copy = async () => {
    try { await navigator.clipboard.writeText(ablationMarkdown(r)); toast({ tone: "ok", title: "Ablation table copied as Markdown" }); }
    catch { toast({ tone: "bad", title: "Clipboard unavailable" }); }
  };

  return (
    <div className="space-y-6">
      {synthetic && (
        <div className="flex gap-3 rounded-md border border-warn/30 bg-warn/10 p-4 text-sm">
          <AlertTriangle size={18} className="text-warn shrink-0 mt-0.5" />
          <div><b className="text-warn">Synthetic D3 smoke test.</b> <span className="text-muted">These plates are rendered by the project's own generator.
            They check that every stage works and show the <i>shape</i> of the ablation. They are <b>not</b> evidence for the report.
            Numbers in Chapter 7 must come from the frozen real held-out set: upload it as a ZIP with <code className="font-mono">labels.csv</code>.</span></div>
        </div>
      )}
      <FigureStrip>
        <Kpi label="Exact match, hybrid A4" value={a4 ? `${a4.exact_match}%` : "no run"} hint={gain ? `${+gain >= 0 ? "+" : ""}${gain} pp vs OCR-only` : undefined} />
        <Kpi label="Fallback rate" value={a4 ? `${a4.fallback_rate}%` : "no run"} hint="Target 25% or less (REQ-Q-04)" />
        <Kpi label="Silent errors (A4)" value={a4 ? `${a4.silent_error_rate}%` : "no run"} tone={a4 && a4.silent_error_rate > 2 ? "bad" : undefined} hint="Wrong and not flagged. Target 2% or less" />
        <Kpi label="Samples" value={r.n} hint={`${r.detected} detected · ${r.elapsed_s}s · τ=${r.tau}`} />
      </FigureStrip>

      <Card title="Ablation (report Table 7.3)" subtitle={`Same detected crop for every configuration · fallback: ${r.fallback_provider}`} pad={false}
        actions={<button className="btn-ghost !py-1.5 text-xs" onClick={copy}><ClipboardCopy size={14} />Copy as Markdown</button>}>
        <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Scrollable table">
          <table className="table-base [&_td]:px-3 [&_th]:px-3">
            <thead><tr><th>Config</th><th>Description</th><th className="text-right">EM %</th><th className="text-right">CA %</th><th className="text-right">Fallback %</th>
              <th className="text-right">Review %</th><th className="text-right">Silent %</th><th className="text-right">Mean</th><th className="text-right">p95</th></tr></thead>
            <tbody>
              {r.results.map((x: any) => (
                <tr key={x.config} className={clsx(x.config === "A4" && "!bg-brand/[0.07]")}>
                  <td><span className="font-mono font-semibold">{x.config}</span>{x.config === "A4" && <Chip tone="brand" className="ml-2">release</Chip>}</td>
                  <td className="text-muted text-xs min-w-[220px]">{x.label}</td>
                  <td className="text-right font-mono tabular-nums font-semibold">{x.exact_match}</td>
                  <td className="text-right font-mono tabular-nums">{x.char_accuracy}</td>
                  <td className="text-right font-mono tabular-nums">{x.fallback_rate}</td>
                  <td className="text-right font-mono tabular-nums">{x.review_rate}</td>
                  <td className={clsx("text-right font-mono tabular-nums", x.silent_error_rate > 2 && "text-bad")}>{x.silent_error_rate}</td>
                  <td className="text-right font-mono tabular-nums text-muted">{Math.round(x.latency_mean_ms)} ms</td>
                  <td className="text-right font-mono tabular-nums text-muted">{Math.round(x.latency_p95_ms)} ms</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card title="Which conditions does the fallback rescue?" subtitle="Exact match by capture condition (report Table 7.4)">
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={byCond} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
                <CartesianGrid vertical={false} strokeDasharray="3 3" />
                <XAxis dataKey="cond" {...axis} interval={0} />
                <YAxis domain={[0, 100]} {...axis} unit="%" />
                <Tooltip cursor={{ fill: "rgb(var(--raised))" }} formatter={(v: any) => `${v}%`} />
                <Legend wrapperStyle={{ fontSize: 12 }} />
                <Bar dataKey="A1" name="A1 OCR-only" fill={CAT[0]} radius={[4, 4, 0, 0]} />
                <Bar dataKey="A3" name="A3 +grammar" fill={CAT[1]} radius={[4, 4, 0, 0]} />
                <Bar dataKey="A4" name="A4 hybrid" fill={CAT[2]} radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>
        <Card title="How does τ trade accuracy for fallback load?" subtitle="Threshold sweep (Figure 7.4). Choose τ on the validation split, not the test split">
          {r.tau_sweep?.length ? (
            <div className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={r.tau_sweep} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="tau" {...axis} type="number" domain={["dataMin", "dataMax"]} />
                  <YAxis domain={[0, 100]} {...axis} unit="%" />
                  <Tooltip formatter={(v: any) => `${v}%`} labelFormatter={(l) => `τ = ${l}`} />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <ReferenceLine x={r.tau} stroke="rgb(var(--muted))" strokeDasharray="4 4" label={{ value: `current τ ${r.tau}`, position: "insideTopRight", fill: "rgb(var(--muted))", fontSize: 11 }} />
                  <Line type="monotone" dataKey="exact_match" name="Exact match" stroke={CAT[0]} strokeWidth={2} dot={{ r: 3 }} />
                  <Line type="monotone" dataKey="fallback_rate" name="Fallback rate" stroke={CAT[1]} strokeWidth={2} dot={{ r: 3 }} />
                  <Line type="monotone" dataKey="silent_error_rate" name="Silent errors" stroke={CAT[2]} strokeWidth={2} strokeDasharray="4 3" dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : <Empty title="No sweep (A4 not evaluated)" />}
        </Card>
      </div>

      <div className="grid gap-6 xl:grid-cols-[1fr_2fr]">
        <Card title="Why were crops escalated, and did the fallback fix them?" subtitle="First failing check (report Table 7.5)">
          {r.route_reasons?.length ? (
            <ul className="space-y-3">
              {r.route_reasons.map((x: any) => {
                const total = r.route_reasons.reduce((s: number, y: any) => s + y.count, 0) || 1;
                return (
                  <li key={x.reason}>
                    <div className="flex items-center justify-between text-sm mb-1">
                      <span className="font-medium">{REASON_META[x.reason] ?? x.reason}</span>
                      <span className="text-muted text-xs">{x.count} · {((100 * x.count) / total).toFixed(0)}% · resolved {x.resolved_pct}%</span>
                    </div>
                    <div className="h-2 rounded-full bg-raised overflow-hidden flex">
                      <div className="h-full" style={{ background: CAT[2], width: `${(x.count / total) * x.resolved_pct}%` }} title="resolved by fallback" />
                      <div className="h-full opacity-30" style={{ background: CAT[2], width: `${(x.count / total) * (100 - x.resolved_pct)}%` }} />
                    </div>
                  </li>
                );
              })}
              <li className="text-[11px] text-faint pt-1">Solid = share the fallback read correctly.</li>
            </ul>
          ) : <Empty title="Nothing escalated" />}
        </Card>
        <Card title="Hybrid (A4) errors" subtitle={`${r.errors?.length ?? 0} shown, for the error analysis (Table 7.6)`} pad={false}>
          {!r.errors?.length ? <Empty title="No errors" /> : (
            <div className="overflow-x-auto max-h-[420px]" tabIndex={0} role="region" aria-label="Scrollable table">
              <table className="table-base">
                <thead className="sticky top-0"><tr><th>Sample</th><th>Ground truth</th><th>Prediction</th><th>OCR / fallback</th><th>Status</th></tr></thead>
                <tbody>
                  {r.errors.map((e: any, i: number) => (
                    <tr key={i}>
                      <td><div className="font-mono text-xs">{e.name}</div><div className="text-[11px] text-muted">{COND_LABEL[e.condition] ?? e.condition}</div></td>
                      <td><Plate display={e.gt} size="sm" /></td>
                      <td>{e.pred ? <Plate display={e.pred} size="sm" valid={false} /> : <span className="text-xs text-muted">no read</span>}</td>
                      <td className="font-mono text-xs text-muted whitespace-nowrap">{e.ocr || "∅"} / {e.fallback || "∅"}</td>
                      <td><StatusChip status={e.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

export default function Evaluation() {
  const { can } = useApp();
  const toast = useToast();
  const [runs, setRuns] = useState<any[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [run, setRun] = useState<any | null>(null);
  const [src, setSrc] = useState<"synthetic" | "upload">("synthetic");
  const [perCond, setPerCond] = useState(10);
  const [seed, setSeed] = useState(42);
  const [file, setFile] = useState<File | null>(null);
  const [job, setJob] = useState<any | null>(null);
  const [starting, setStarting] = useState(false);

  const loadRuns = useCallback(() => {
    api("/evaluation/runs").then((r) => {
      setRuns(r);
      setSelected((s) => s ?? r.find((x: any) => x.status === "done")?.id ?? r[0]?.id ?? null);
    }).catch(() => setRuns([]));
  }, []);
  useEffect(loadRuns, [loadRuns]);
  useEffect(() => {
    if (!selected) { setRun(null); return; }
    setRun(null);
    api(`/evaluation/runs/${selected}`).then(setRun).catch(() => setRun({ status: "error" }));
  }, [selected]);

  useWs((m) => {
    if (m.type !== "job" || m.job.kind !== "evaluation") return;
    setJob(m.job);
    if (m.job.status === "done" || m.job.status === "failed") {
      loadRuns();
      if (m.job.status === "done") {
        setSelected(m.job.run_id);
        api(`/evaluation/runs/${m.job.run_id}`).then(setRun).catch(() => {});
        toast({ tone: "ok", title: "Evaluation finished", body: m.job.dataset });
      } else toast({ tone: "bad", title: "Evaluation failed", body: m.job.message });
    }
  });

  const start = async () => {
    const fd = new FormData();
    fd.set("per_condition", String(perCond));
    fd.set("seed", String(seed));
    if (src === "upload") {
      if (!file) return;
      fd.set("dataset", file);
    }
    setStarting(true);
    try {
      const r = await api("/evaluation/run", { method: "POST", body: fd });
      setJob({ ...r.job, status: "running", progress: 0 });
      loadRuns();
    } catch (e: any) { toast({ tone: "bad", title: "Could not start", body: e.message }); }
    finally { setStarting(false); }
  };

  const running = job && (job.status === "running" || job.status === "queued");
  const estimate = perCond * 6;

  return (
    <div>
      <PageHeader icon={FlaskConical} title="Model evaluation"
        subtitle="Reproduce the A1–A5 ablation, per-condition accuracy and τ sweep on any labelled set (REQ-A-01..03)." />

      <div className="grid gap-6 xl:grid-cols-[300px_minmax(0,1fr)]">
        <div className="space-y-6">
          {can("admin") ? (
            <Card title="New run">
              <div className="space-y-4">
                <Segmented value={src} onChange={setSrc} options={[{ value: "synthetic", label: "Synthetic D3" }, { value: "upload", label: "Upload ZIP" }]} />
                {src === "synthetic" ? (
                  <div className="grid grid-cols-2 gap-3">
                    <Field label="Per condition" hint={`${estimate} images · 6 conditions`}>
                      <input className="input" type="number" min={2} max={100} value={perCond} onChange={(e) => setPerCond(Math.max(2, Math.min(100, +e.target.value || 2)))} />
                    </Field>
                    <Field label="Seed" hint="Same seed = same set"><input className="input" type="number" value={seed} onChange={(e) => setSeed(+e.target.value || 0)} /></Field>
                  </div>
                ) : (
                  <div className="space-y-2">
                    <label className={clsx("flex flex-col items-center justify-center gap-2 rounded border-2 border-dashed p-5 text-center cursor-pointer transition",
                      file ? "border-brand/50 bg-brand/5" : "border-line hover:border-brand/40")}>
                      {file ? <FileArchive className="text-brand" /> : <Upload className="text-muted" />}
                      <span className="text-sm font-medium">{file ? file.name : "Choose a labelled ZIP"}</span>
                      <span className="text-xs text-muted">{file ? `${(file.size / 1e6).toFixed(1)} MB` : "images + labels.csv"}</span>
                      <input type="file" accept=".zip,application/zip" className="sr-only" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
                    </label>
                    <pre className="rounded bg-raised border border-line p-2.5 text-[11px] font-mono text-muted overflow-x-auto">{"labels.csv\nfilename,plate,condition\nimg_0001.jpg,KL07AB1234,night\nimg_0002.jpg,TN10CD4567,day"}</pre>
                  </div>
                )}
                <button className="btn-primary w-full" onClick={start} disabled={!!running || starting || (src === "upload" && !file)}>
                  {starting || running ? <Spinner /> : <Play size={16} />}{running ? "Running…" : "Start evaluation"}
                </button>
                {running && (
                  <div>
                    <div className="flex justify-between text-xs text-muted mb-1"><span>{job.dataset}</span><span>{Math.round((job.progress ?? 0) * 100)}%</span></div>
                    <div className="h-2 rounded-full bg-raised overflow-hidden"><div className="h-full bg-brand transition-all" style={{ width: `${(job.progress ?? 0) * 100}%` }} /></div>
                    <p className="text-[11px] text-faint mt-1.5">Each crop is read by A1–A3 and the fallback once; CPU runs take ~1–2 s per image.</p>
                  </div>
                )}
              </div>
            </Card>
          ) : (
            <Card><p className="text-sm text-muted">Only administrators can start evaluation runs. You can browse previous results.</p></Card>
          )}

          <Card title="Previous runs" pad={false}>
            {runs === null ? <div className="p-5 space-y-2">{[0, 1, 2].map((i) => <div key={i} className="skeleton h-14" />)}</div>
              : runs.length === 0 ? <Empty icon={FlaskConical} title="No runs yet">Start a synthetic smoke test to see the dashboard.</Empty> : (
                <ul className="divide-y divide-line max-h-[520px] overflow-y-auto">
                  {runs.map((x) => {
                    const a4 = x.summary.find((s: any) => s.config === "A4");
                    return (
                      <li key={x.id}>
                        <button onClick={() => setSelected(x.id)} className={clsx("w-full text-left px-5 py-3 transition hover:bg-raised/60", selected === x.id && "bg-brand/[0.08] border-l-2 border-brand")}>
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs text-muted">{fmtTime(x.created_at)} · {x.created_by}</span>
                            {x.status === "done" ? (a4 ? <Chip tone="ok">A4 {a4.exact_match}%</Chip> : <Chip>done</Chip>) : <Chip tone={x.status === "running" ? "warn" : "bad"}>{x.status}</Chip>}
                          </div>
                          <div className="text-sm mt-1 line-clamp-2">{x.dataset}</div>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
          </Card>
        </div>

        <div className="min-w-0">
          {!selected ? (
            <Card><Empty icon={FlaskConical} title="Select or start a run">Results show the ablation table, per-condition accuracy, τ sweep and error list.</Empty></Card>
          ) : !run ? (
            <div className="space-y-4"><div className="skeleton h-28" /><div className="skeleton h-64" /><div className="skeleton h-72" /></div>
          ) : (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
                <span className="font-medium text-ink">{run.dataset}</span>
                {run.created_at && <span>· {fmtTime(run.created_at)}</span>}
              </div>
              <RunResult run={run} />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
