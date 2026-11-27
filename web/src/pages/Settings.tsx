import clsx from "clsx";
import {
  BookOpen, Camera, Cpu, Database, ExternalLink, Pencil, Play, PlugZap, Plus, Save, Settings as SettingsIcon, Sliders,
  ScanSearch, Square, Trash2, UserPlus, Users,
} from "lucide-react";
import { ReactNode, useCallback, useEffect, useState } from "react";
import { useApp } from "../App";
import { Card, Chip, Empty, Field, Modal, PageHeader, Segmented, Spinner, Switch, useToast } from "../components/ui";
import { api } from "../lib/api";
import { resetAssistantStatus } from "../components/AskImage";
import { fmtTime, ms } from "../lib/format";
import { useWs } from "../lib/ws";

type Tab = "pipeline" | "fallback" | "assistant" | "cameras" | "users" | "data";

function Slider({ label, value, onChange, min = 0.5, max = 0.99, step = 0.01, hint }: {
  label: string; value: number; onChange: (v: number) => void; min?: number; max?: number; step?: number; hint?: ReactNode;
}) {
  return (
    <div className="py-2">
      <div className="flex items-center justify-between mb-1.5">
        <label className="text-sm font-medium">{label}</label>
        <span className="font-mono text-sm tabular-nums rounded-md bg-raised border border-line px-2 py-0.5">{value.toFixed(2)}</span>
      </div>
      <input type="range" min={min} max={max} step={step} value={value} onChange={(e) => onChange(+e.target.value)}
        className="w-full h-6 accent-[rgb(var(--brand))]" aria-label={label} />
      {hint && <p className="text-xs text-muted mt-1">{hint}</p>}
    </div>
  );
}

function NumberField({ label, value, onChange, min, max, hint, step = 1 }: { label: string; value: number; onChange: (v: number) => void; min?: number; max?: number; hint?: ReactNode; step?: number }) {
  return (
    <Field label={label} hint={hint}>
      <input className="input" type="number" min={min} max={max} step={step} value={value} onChange={(e) => onChange(+e.target.value)} />
    </Field>
  );
}

/* ------------------------------------------------------------------------------- pipeline */
function PipelineTab({ s, set, save, saving }: { s: any; set: (f: (d: any) => any) => void; save: (part: any) => void; saving: boolean }) {
  const t = s.thresholds;
  const setT = (k: string, v: number) => set((d) => ({ ...d, thresholds: { ...d.thresholds, [k]: v } }));
  const setB = (k: string) => (v: any) => set((d) => ({ ...d, [k]: v }));
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <Card title="Routing thresholds" subtitle="Changes apply to new frames immediately and are snapshotted in every event's lineage.">
        <Slider label="τ, primary OCR acceptance" value={t.tau} onChange={(v) => setT("tau", v)}
          hint={<>Below τ a crop is escalated to the fallback. The report chose <b>0.85</b> as the knee of the curve: raising it further doubles the fallback rate for &lt; 0.5 pp accuracy. Tune on the validation split (see the τ sweep on the Model evaluation page).</>} />
        <Slider label="τ_v, fallback acceptance" value={t.tau_v} onChange={(v) => setT("tau_v", v)}
          hint="Fallback readings below τ_v are never auto-accepted; they go to the review queue (REQ-A-04)." />
        <Slider label="Fusion minimum confidence" value={t.fusion_min_conf} onChange={(v) => setT("fusion_min_conf", v)}
          hint="Per-character weighted-vote agreement required to auto-accept a vehicle pass (report §4.3.2: 0.90)." />
        <div className="grid grid-cols-2 gap-3 pt-2">
          <NumberField label="Fusion minimum readings" value={t.fusion_min_readings} min={1} max={10} onChange={(v) => setT("fusion_min_readings", v)} hint="Tracks with fewer reads go to review" />
          <NumberField label="Crop margin" value={t.crop_margin} min={0} max={0.3} step={0.01} onChange={(v) => setT("crop_margin", v)} hint="Fraction added around the plate box" />
        </div>
      </Card>
      <div className="space-y-6">
        <Card title="Pipeline stages" subtitle="Turning stages off reproduces the A1–A3 ablation configurations.">
          <div className="divide-y divide-line">
            <Switch checked={s.enhance} onChange={setB("enhance")} label="Rectification & enhancement" hint="Four-point warp, CLAHE, unsharp mask, bilateral filter (A2)" />
            <Switch checked={s.grammar} onChange={setB("grammar")} label="Indian grammar validation & correction" hint="Position-aware look-alike substitution (A3)" />
            <Switch checked={s.strict_hsrp} onChange={setB("strict_hsrp")} label="Strict HSRP format" hint="Require a 2-digit RTO code and 4-digit number; turn off to accept legacy plates" />
            <Switch checked={s.route_on_grammar} onChange={setB("route_on_grammar")} label="Escalate on format violation" hint="Independent of confidence. Catches confidently wrong reads such as TN10CD4S67" />
            <Switch checked={s.route_on_disagreement} onChange={setB("route_on_disagreement")} label="Escalate on frame disagreement" hint="When a read disagrees with the track consensus" />
            <Switch checked={!!s.dual_read_check} onChange={setB("dual_read_check")} label="Dual-read consistency check" hint="A second, segmented OCR read must agree before the fast path accepts. Catches confidently dropped characters (for example JJ read as J), at the cost of more fallback calls" />
          </div>
        </Card>
        <Card title="Retention & reports" subtitle="DPDP Act 2023 purpose limitation (REQ-D-05).">
          <div className="grid grid-cols-2 gap-3">
            <NumberField label="Keep crops (days)" value={s.retention_crop_days} min={1} max={365} onChange={setB("retention_crop_days")} />
            <NumberField label="Keep events (days)" value={s.retention_event_days} min={1} max={3650} onChange={setB("retention_event_days")} />
            <NumberField label="Repeat-visit threshold" value={s.repeat_visit_threshold} min={2} max={100} onChange={setB("repeat_visit_threshold")} />
            <NumberField label="Repeat-visit window (days)" value={s.repeat_visit_window_days} min={1} max={365} onChange={setB("repeat_visit_window_days")} />
          </div>
        </Card>
        <div className="flex justify-end">
          <button className="btn-primary" disabled={saving} onClick={() => save({
            thresholds: s.thresholds, enhance: s.enhance, grammar: s.grammar, strict_hsrp: s.strict_hsrp,
            route_on_grammar: s.route_on_grammar, route_on_disagreement: s.route_on_disagreement, dual_read_check: s.dual_read_check,
            retention_crop_days: s.retention_crop_days, retention_event_days: s.retention_event_days,
            repeat_visit_threshold: s.repeat_visit_threshold, repeat_visit_window_days: s.repeat_visit_window_days,
          })}>{saving ? <Spinner /> : <Save size={16} />}Save pipeline settings</button>
        </div>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------------------- fallback */
const PROVIDERS = [
  { id: "openai_compatible", title: "Vision-language model (OpenAI-compatible)", icon: ScanSearch,
    desc: "The report's deployment: vLLM serving baidu/Unlimited-OCR on the campus GPU node. On a laptop, point it at Ollama (http://localhost:11434/v1) or LM Studio with a small vision model." },
  { id: "local_ensemble", title: "Local multi-view re-reader", icon: Cpu,
    desc: "No GPU needed. Re-reads the crop under several image transforms with the primary OCR and votes over grammar-valid reads. A stand-in so the hybrid pipeline runs anywhere. It is not a VLM." },
  { id: "none", title: "Disabled", icon: Square,
    desc: "Hard crops go straight to the review queue (graceful degradation, REQ-F-10)." },
];

function FallbackTab({ s, set, save, saving }: { s: any; set: (f: (d: any) => any) => void; save: (part: any) => void; saving: boolean }) {
  const toast = useToast();
  const f = s.fallback;
  const setF = (k: string, v: any) => set((d) => ({ ...d, fallback: { ...d.fallback, [k]: v } }));
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<any | null>(null);
  const test = async () => {
    setTesting(true); setResult(null);
    try { setResult(await api("/settings/fallback/test", { method: "POST" })); }
    catch (e: any) { toast({ tone: "bad", title: "Test failed", body: e.message }); }
    finally { setTesting(false); }
  };
  return (
    <div className="grid gap-6 xl:grid-cols-[1.2fr_1fr]">
      <Card title="Fallback provider" subtitle="Only frames that fail confidence, grammar or agreement checks reach this reader.">
        <div className="grid gap-3" role="radiogroup" aria-label="Fallback provider">
          {PROVIDERS.map((p) => (
            <button key={p.id} type="button" role="radio" aria-checked={f.provider === p.id} onClick={() => setF("provider", p.id)}
              className={clsx("text-left rounded border p-4 flex gap-3 transition", f.provider === p.id ? "border-brand bg-brand/5" : "border-line hover:bg-raised")}>
              <span><span className="font-medium text-sm block">{p.title}</span><span className="text-xs text-muted">{p.desc}</span></span>
            </button>
          ))}
        </div>
        {f.provider === "openai_compatible" && (
          <div className="grid sm:grid-cols-2 gap-3 mt-5">
            <div className="sm:col-span-2"><Field label="Base URL" hint="vLLM: https://gpu-node:8443/v1 · Ollama: http://localhost:11434/v1">
              <input className="input font-mono" value={f.base_url} onChange={(e) => setF("base_url", e.target.value)} /></Field></div>
            <Field label="Model" hint="e.g. baidu/Unlimited-OCR · qwen2.5vl:3b"><input className="input font-mono" value={f.model} onChange={(e) => setF("model", e.target.value)} /></Field>
            <Field label="API key" hint="******** = unchanged; stored server-side only">
              <input className="input font-mono" type="password" autoComplete="off" value={f.api_key} onChange={(e) => setF("api_key", e.target.value)} placeholder="optional" /></Field>
            <div className="sm:col-span-2"><Field label="Prompt"><textarea className="input font-mono text-xs min-h-[72px]" value={f.prompt} onChange={(e) => setF("prompt", e.target.value)} /></Field></div>
          </div>
        )}
      </Card>
      <div className="space-y-6">
        <Card title="Resilience" subtitle="Timeout, retry and circuit breaker (report Table 4.4).">
          <div className="grid grid-cols-2 gap-3">
            <NumberField label="Timeout (s)" value={f.timeout_s} min={0.5} max={60} step={0.5} onChange={(v) => setF("timeout_s", v)} />
            <NumberField label="Retries" value={f.retries} min={0} max={5} onChange={(v) => setF("retries", v)} />
            <NumberField label="Breaker: failures to open" value={f.breaker_failures} min={1} max={50} onChange={(v) => setF("breaker_failures", v)} />
            <NumberField label="Breaker: cool-down (s)" value={f.breaker_cooldown_s} min={1} max={600} onChange={(v) => setF("breaker_cooldown_s", v)} />
          </div>
        </Card>
        <Card title="Connection test" subtitle="Saves first, then reads a rendered KL 07 AB 1234 plate.">
          <div className="flex flex-wrap gap-2">
            <button className="btn-primary" disabled={saving} onClick={() => save({ fallback: f })}>{saving ? <Spinner /> : <Save size={16} />}Save</button>
            <button className="btn-ghost" disabled={testing || saving} onClick={async () => { await save({ fallback: f }); test(); }}>
              {testing ? <Spinner /> : <PlugZap size={16} />}Save & test</button>
          </div>
          {result && (
            <div className={clsx("mt-4 rounded border p-3 text-sm space-y-1", result.ok ? "border-ok/30 bg-ok/10" : "border-bad/30 bg-bad/10")} role="status">
              {result.ok ? (<>
                <div className="font-medium text-ok">Fallback responded in {ms(result.latency_ms)}</div>
                <div className="font-mono text-xs">read “{result.text || "∅"}” (expected {result.expected}) · conf {result.conf} via {result.conf_source}</div>
                <div className="text-xs text-muted">{result.provider} · {result.model}</div>
                {result.text !== result.expected && <div className="text-xs text-warn">The reading differs from the expected plate. Check the model and the prompt.</div>}
              </>) : (<>
                <div className="font-medium text-bad">Fallback unavailable</div>
                <div className="font-mono text-xs break-all">{result.error}</div>
              </>)}
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------------------- cameras */
const EMPTY_CAM = { id: "", name: "", location: "", kind: "rtsp", source: "", line_frac: 0.55, enabled: true };

function AssistantTab({ s, save, saving }: { s: any; save: (part: any) => Promise<void>; saving: boolean }) {
  const [f, setF] = useState<any>(s.assistant);
  const [result, setResult] = useState<any>(null);
  const [testing, setTesting] = useState(false);
  const set = (k: string, v: any) => setF((d: any) => ({ ...d, [k]: v }));
  const saveTest = async () => {
    await save({ assistant: f });
    resetAssistantStatus();
    setTesting(true); setResult(null);
    try { setResult(await api("/assistant/test", { method: "POST" })); } catch (e: any) { setResult({ ok: false, error: e.message }); }
    finally { setTesting(false); }
  };
  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_380px] items-start">
      <Card title="Natural-language assistant" subtitle="Used by Ask the records and by Ask about this image.">
        <div className="space-y-4">
          <fieldset className="space-y-2">
            <legend className="label">How questions are understood</legend>
            {[{ id: "rules", t: "Offline parser", d: "Works without any model. Understands plates, states, entering or leaving, cameras, dates, times of day, review status and visit counts. Cannot answer questions about images." },
              { id: "openai_compatible", t: "Vision-language model (OpenAI-compatible)", d: "A chat model turns questions into a search and answers questions about evidence images. Its output is validated before use, and the offline parser takes over if it fails." }].map((o) => (
              <label key={o.id} className={clsx("flex gap-3 border rounded p-3", f.provider === o.id ? "border-brand bg-brand/5" : "border-line hover:bg-raised")}>
                <input type="radio" name="assistant-provider" className="mt-1 accent-[rgb(var(--brand))]" checked={f.provider === o.id} onChange={() => set("provider", o.id)} />
                <span><span className="text-sm font-medium block">{o.t}</span><span className="text-xs text-muted">{o.d}</span></span>
              </label>
            ))}
          </fieldset>
          {f.provider === "openai_compatible" && (
            <div className="grid sm:grid-cols-2 gap-3">
              <Field label="Base URL" hint="vLLM on the GPU node: http://gpu-node:8000/v1. Ollama on a laptop: http://localhost:11434/v1"><input className="input font-mono text-xs" value={f.base_url} onChange={(e) => set("base_url", e.target.value)} /></Field>
              <Field label="Model" hint="A general vision-language model, e.g. qwen2.5vl:3b (Ollama) or Qwen/Qwen2.5-VL-3B-Instruct (vLLM)"><input className="input font-mono text-xs" value={f.model} onChange={(e) => set("model", e.target.value)} /></Field>
              <Field label="API key" hint="Leave as shown to keep the saved key"><input type="password" className="input font-mono text-xs" value={f.api_key} onChange={(e) => set("api_key", e.target.value)} autoComplete="off" /></Field>
              <NumberField label="Timeout (seconds)" value={f.timeout_s} min={2} max={120} step={1} onChange={(v) => set("timeout_s", v)} />
            </div>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <button className="btn-primary" disabled={saving || testing} onClick={saveTest}>{(saving || testing) && <Spinner />}Save and test</button>
            {result && (result.ok
              ? <span className="text-sm text-ok">{result.parser === "model" ? `Model answered in ${Math.round(result.latency_ms)} ms: ${result.understood.join(", ")}` : result.detail}</span>
              : <span className="text-sm text-bad">{result.error}</span>)}
          </div>
        </div>
      </Card>
      <Card title="Which model?">
        <div className="text-sm text-muted space-y-2">
          <p>Unlimited-OCR, the fallback reader in the report, is trained to transcribe text. It is the right tool for reading a hard plate, but it is not built for conversation.</p>
          <p>For questions in plain language use a general vision-language model on the same server. Any model behind an OpenAI-compatible <span className="font-mono">/chat/completions</span> endpoint works.</p>
          <p>Images and questions go only to the URL set here. Keep it on the campus network, as the report requires for plate data.</p>
        </div>
      </Card>
    </div>
  );
}

function CamerasTab() {
  const toast = useToast();
  const [cams, setCams] = useState<any[] | null>(null);
  const [edit, setEdit] = useState<any | null>(null);
  const [isNew, setIsNew] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const load = useCallback(() => { api("/cameras").then(setCams).catch((e) => toast({ tone: "bad", title: "Cameras", body: e.message })); }, [toast]);
  useEffect(load, [load]);
  useWs((m) => { if (m.type === "stream") load(); });

  const saveCam = async () => {
    try {
      await api("/cameras", { method: "POST", json: { ...edit, line_frac: +edit.line_frac } });
      toast({ tone: "ok", title: `Camera ${edit.id} saved` });
      setEdit(null); load();
    } catch (e: any) { toast({ tone: "bad", title: "Save failed", body: e.message }); }
  };
  const act = async (c: any, what: "start" | "stop" | "delete") => {
    setBusy(c.id + what);
    try {
      if (what === "delete") await api(`/cameras/${c.id}`, { method: "DELETE" });
      else await api(`/cameras/${c.id}/${what}`, { method: "POST" });
      load();
    } catch (e: any) { toast({ tone: "bad", title: `${what} failed`, body: e.message }); }
    finally { setBusy(null); }
  };

  return (
    <Card title="Cameras" subtitle="RTSP sources reconnect automatically with back-off; credentials in URLs are never echoed back."
      actions={<button className="btn-primary !py-1.5" onClick={() => { setEdit({ ...EMPTY_CAM }); setIsNew(true); }}><Plus size={15} />Add camera</button>} pad={false}>
      {cams === null ? <div className="p-5 space-y-2">{[0, 1].map((i) => <div key={i} className="skeleton h-14" />)}</div>
        : cams.length === 0 ? <Empty title="No cameras yet">Add one with the form on this tab: an RTSP address, a recorded video file, or the built-in simulator.</Empty> : (
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Scrollable table">
            <table className="table-base">
              <thead><tr><th>Camera</th><th>Kind</th><th>Source</th><th>Status</th><th className="text-right">Events</th><th /></tr></thead>
              <tbody>
                {cams.map((c) => (
                  <tr key={c.id}>
                    <td><div className="font-medium">{c.name}</div><div className="text-xs text-muted font-mono">{c.id}{c.location && <span className="font-sans"> · {c.location}</span>}</div></td>
                    <td><Chip tone={c.kind === "simulator" ? "vlm" : c.kind === "rtsp" ? "info" : "muted"}>{c.kind}</Chip></td>
                    <td className="font-mono text-xs text-muted max-w-[220px] truncate" title={c.source}>{c.source || "Not set"}</td>
                    <td>
                      {!c.enabled ? <Chip>disabled</Chip> : c.running ? <Chip tone="ok"><span className="h-1.5 w-1.5 rounded-full bg-ok" />running · {c.fps} fps</Chip>
                        : c.stream_error ? <Chip tone="bad" title={c.stream_error}>error</Chip> : <Chip>idle</Chip>}
                    </td>
                    <td className="text-right font-mono tabular-nums">{c.events_total}</td>
                    <td>
                      <div className="flex justify-end gap-1">
                        {c.kind !== "upload" && c.enabled && (c.running
                          ? <button className="btn-ghost !py-1 !px-2 text-xs" disabled={!!busy} onClick={() => act(c, "stop")}>{busy === c.id + "stop" ? <Spinner size={13} /> : <Square size={13} />}Stop</button>
                          : <button className="btn-ghost !py-1 !px-2 text-xs" disabled={!!busy} onClick={() => act(c, "start")}>{busy === c.id + "start" ? <Spinner size={13} /> : <Play size={13} />}Start</button>)}
                        <button className="btn-subtle !p-1.5" onClick={() => { setEdit({ ...c }); setIsNew(false); }} aria-label={`Edit ${c.name}`}><Pencil size={14} /></button>
                        {c.kind !== "upload" && <button className="btn-subtle !p-1.5 hover:!text-bad" onClick={() => act(c, "delete")} aria-label={`Delete ${c.name}`} title="Deletes, or disables if it has events"><Trash2 size={14} /></button>}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      <Modal open={!!edit} onClose={() => setEdit(null)} title={isNew ? "Add camera" : `Edit ${edit?.name ?? ""}`}
        footer={<><button className="btn-ghost" onClick={() => setEdit(null)}>Cancel</button>
          <button className="btn-primary" onClick={saveCam} disabled={!edit?.id || !edit?.name}><Save size={15} />Save</button></>}>
        {edit && (
          <div className="grid grid-cols-2 gap-3">
            <Field label="ID" hint="lower-case, digits, dashes"><input className="input font-mono" value={edit.id} disabled={!isNew}
              onChange={(e) => setEdit({ ...edit, id: e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, "") })} placeholder="gate-3" /></Field>
            <Field label="Kind"><select className="input" value={edit.kind} onChange={(e) => setEdit({ ...edit, kind: e.target.value })}>
              <option value="rtsp">RTSP camera</option><option value="file">Recorded file (loops at real speed)</option><option value="folder">Folder of recorded clips (e.g. samples/videos)</option><option value="simulator">Demo simulator (synthetic plates)</option><option value="upload">Manual upload</option></select></Field>
            <div className="col-span-2"><Field label="Name"><input className="input" value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} placeholder="East Gate – Entry" /></Field></div>
            <div className="col-span-2"><Field label="Location"><input className="input" value={edit.location} onChange={(e) => setEdit({ ...edit, location: e.target.value })} /></Field></div>
            {(edit.kind === "rtsp" || edit.kind === "file") && <div className="col-span-2"><Field label="Source" hint={edit.kind === "rtsp" ? "rtsp://user:pass@10.0.0.20:554/Streaming/Channels/101" : "Absolute path on the edge node"}>
              <input className="input font-mono text-xs" value={edit.source} onChange={(e) => setEdit({ ...edit, source: e.target.value })} /></Field></div>}
            <Field label="Virtual line (fraction of height)" hint="Entry = crossing downwards"><input className="input" type="number" min={0.05} max={0.95} step={0.05} value={edit.line_frac} onChange={(e) => setEdit({ ...edit, line_frac: e.target.value })} /></Field>
            <div className="self-end"><Switch checked={edit.enabled} onChange={(v) => setEdit({ ...edit, enabled: v })} label="Enabled" /></div>
          </div>
        )}
      </Modal>
    </Card>
  );
}

/* ------------------------------------------------------------------------------- users */
function UsersTab() {
  const { user } = useApp();
  const toast = useToast();
  const [users, setUsers] = useState<any[] | null>(null);
  const [edit, setEdit] = useState<any | null>(null);
  const [isNew, setIsNew] = useState(false);
  const load = useCallback(() => { api("/users").then(setUsers).catch(() => setUsers([])); }, []);
  useEffect(load, [load]);
  const saveUser = async () => {
    const body: any = { username: edit.username, full_name: edit.full_name, role: edit.role, active: edit.active };
    if (edit.password) body.password = edit.password;
    try {
      await api("/users", { method: "POST", json: body });
      toast({ tone: "ok", title: `User ${edit.username} saved` });
      setEdit(null); load();
    } catch (e: any) { toast({ tone: "bad", title: "Save failed", body: e.message }); }
  };
  const ROLE_TONE: Record<string, string> = { admin: "brand", operator: "info", viewer: "muted" };
  return (
    <Card title="Users & roles" subtitle="admin: configuration, export, erasure · operator: review, watchlist alerts, uploads · viewer: read-only audit"
      actions={<button className="btn-primary !py-1.5" onClick={() => { setEdit({ username: "", full_name: "", role: "operator", password: "", active: true }); setIsNew(true); }}><UserPlus size={15} />Add user</button>} pad={false}>
      {users === null ? <div className="p-5 space-y-2">{[0, 1, 2].map((i) => <div key={i} className="skeleton h-12" />)}</div> : (
        <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Scrollable table">
          <table className="table-base">
            <thead><tr><th>User</th><th>Role</th><th>Status</th><th>Created</th><th /></tr></thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.username}>
                  <td><div className="font-medium">{u.full_name || u.username}</div><div className="text-xs text-muted font-mono">{u.username}{u.username === user.username && " (you)"}</div></td>
                  <td><Chip tone={ROLE_TONE[u.role]}>{u.role}</Chip></td>
                  <td>{u.active ? <Chip tone="ok">active</Chip> : <Chip tone="bad">disabled</Chip>}</td>
                  <td className="text-xs text-muted">{fmtTime(u.created_at)}</td>
                  <td className="text-right"><button className="btn-subtle !p-1.5" onClick={() => { setEdit({ ...u, password: "" }); setIsNew(false); }} aria-label={`Edit ${u.username}`}><Pencil size={14} /></button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Modal open={!!edit} onClose={() => setEdit(null)} title={isNew ? "Add user" : `Edit ${edit?.username ?? ""}`}
        footer={<><button className="btn-ghost" onClick={() => setEdit(null)}>Cancel</button>
          <button className="btn-primary" onClick={saveUser} disabled={!edit?.username || (isNew && (edit?.password ?? "").length < 8)}><Save size={15} />Save</button></>}>
        {edit && (
          <div className="grid grid-cols-2 gap-3">
            <Field label="Username"><input className="input font-mono" disabled={!isNew} value={edit.username} onChange={(e) => setEdit({ ...edit, username: e.target.value.toLowerCase() })} /></Field>
            <Field label="Role"><select className="input" value={edit.role} onChange={(e) => setEdit({ ...edit, role: e.target.value })}>
              <option value="admin">Administrator</option><option value="operator">Operator</option><option value="viewer">Viewer</option></select></Field>
            <div className="col-span-2"><Field label="Full name"><input className="input" value={edit.full_name} onChange={(e) => setEdit({ ...edit, full_name: e.target.value })} /></Field></div>
            <div className="col-span-2"><Field label={isNew ? "Password" : "New password"} hint={isNew ? "At least 8 characters (argon2id hashed)" : "Leave blank to keep the current password"}>
              <input className="input" type="password" autoComplete="new-password" value={edit.password} onChange={(e) => setEdit({ ...edit, password: e.target.value })} /></Field></div>
            <div className="col-span-2"><Switch checked={edit.active} onChange={(v) => setEdit({ ...edit, active: v })} label="Active" hint="Disabled users cannot sign in" /></div>
          </div>
        )}
      </Modal>
    </Card>
  );
}

/* ------------------------------------------------------------------------------- data & system */
function DataTab() {
  const toast = useToast();
  const [sys, setSys] = useState<any | null>(null);
  const [n, setN] = useState(120);
  const [days, setDays] = useState(14);
  const [job, setJob] = useState<any | null>(null);
  const [confirmPurge, setConfirmPurge] = useState(false);
  const [retention, setRetention] = useState<any | null>(null);
  const load = useCallback(() => { api("/system").then(setSys).catch(() => {}); }, []);
  useEffect(load, [load]);
  useWs((m) => {
    if (m.type === "job" && m.job.kind === "seed") {
      setJob(m.job);
      if (m.job.status === "done") { toast({ tone: "ok", title: "Demo data ready", body: `${m.job.events} events created` }); load(); }
    }
  });
  const seed = async () => {
    try { setJob(await api("/admin/seed-demo", { method: "POST", json: { n, days } })); }
    catch (e: any) { toast({ tone: "bad", title: "Seed failed", body: e.message }); }
  };
  const purge = async () => {
    setConfirmPurge(false);
    try { const r = await api("/admin/demo-data", { method: "DELETE" }); toast({ tone: "ok", title: `Deleted ${r.deleted} demo events` }); load(); }
    catch (e: any) { toast({ tone: "bad", title: "Purge failed", body: e.message }); }
  };
  const runRetention = async () => {
    try { setRetention(await api("/admin/retention/run", { method: "POST" })); }
    catch (e: any) { toast({ tone: "bad", title: "Retention failed", body: e.message }); }
  };
  const running = job && (job.status === "running" || job.status === "queued");
  const breaker = sys?.fallback?.breaker;

  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <Card title="System" subtitle="Versions recorded in every event (REQ-A-07)." actions={<button className="btn-subtle !py-1 text-xs" onClick={load}>Refresh</button>}>
        {!sys ? <div className="space-y-2">{[0, 1, 2, 3].map((i) => <div key={i} className="skeleton h-8" />)}</div> : (
          <dl className="divide-y divide-line text-sm">
            {Object.entries(sys.versions).map(([k, v]) => (
              <div key={k} className="flex justify-between gap-4 py-2"><dt className="text-muted capitalize">{k}</dt><dd className="font-mono text-xs text-right break-all">{String(v)}</dd></div>
            ))}
            <div className="flex justify-between gap-4 py-2"><dt className="text-muted">OCR engines installed</dt><dd className="flex gap-1">{sys.ocr_engines_available.map((e: string) => <Chip key={e} tone={e === sys.ocr_engine ? "ok" : "muted"}>{e}</Chip>)}</dd></div>
            <div className="flex justify-between gap-4 py-2"><dt className="text-muted">Fallback circuit breaker</dt>
              <dd><Chip tone={breaker?.state === "closed" ? "ok" : breaker?.state === "open" ? "bad" : "warn"}>{breaker?.state}</Chip>
                <span className="text-xs text-muted ml-2">{breaker?.calls} calls · {breaker?.failures} failures</span></dd></div>
            <div className="flex justify-between gap-4 py-2"><dt className="text-muted">Streams · WS clients · events</dt><dd className="font-mono text-xs">{sys.streams} · {sys.ws_clients} · {sys.events}</dd></div>
            {Object.entries(sys.latency ?? {}).map(([k, v]: any) => (
              <div key={k} className="flex justify-between gap-4 py-2"><dt className="text-muted">Latency · {k.replace("_", " ")}</dt><dd className="font-mono text-xs">p50 {ms(v.p50)} · p95 {ms(v.p95)} · n={v.n}</dd></div>
            ))}
          </dl>
        )}
        <div className="flex flex-wrap gap-2 mt-4">
          <a className="btn-ghost" href="/api/docs" target="_blank" rel="noreferrer"><BookOpen size={15} />OpenAPI docs<ExternalLink size={12} /></a>
          <a className="btn-ghost" href="/metrics" target="_blank" rel="noreferrer"><Cpu size={15} />Prometheus metrics<ExternalLink size={12} /></a>
        </div>
      </Card>
      <div className="space-y-6">
        <Card title="Demo data" subtitle="Runs the real pipeline on synthetic plates with back-dated timestamps, tagged so it can be purged. Never mix with pilot data.">
          <div className="grid grid-cols-2 gap-3">
            <NumberField label="Vehicles" value={n} min={10} max={600} onChange={setN} hint="~1 s per image on CPU" />
            <NumberField label="Spread over (days)" value={days} min={1} max={60} onChange={setDays} />
          </div>
          {running && (
            <div className="mt-4">
              <div className="flex justify-between text-xs text-muted mb-1"><span>{job.events} events</span><span>{Math.round((job.progress ?? 0) * 100)}%</span></div>
              <div className="h-2 rounded-full bg-raised overflow-hidden"><div className="h-full bg-brand transition-all" style={{ width: `${(job.progress ?? 0) * 100}%` }} /></div>
            </div>
          )}
          <div className="flex flex-wrap gap-2 mt-4">
            <button className="btn-primary" onClick={seed} disabled={!!running}>{running ? <Spinner /> : <Database size={15} />}Seed demo data</button>
            <button className="btn-danger" onClick={() => setConfirmPurge(true)}><Trash2 size={15} />Purge demo data</button>
          </div>
        </Card>
        <Card title="Retention" subtitle="Runs automatically every 6 hours (UC-14). Purges crops, then events, past their retention period.">
          <button className="btn-ghost" onClick={runRetention}><Trash2 size={15} />Run retention now</button>
          {retention && <p className="text-sm text-muted mt-3" role="status">Purged {retention.crops_purged} crops and {retention.events_purged} events.</p>}
        </Card>
      </div>
      <Modal open={confirmPurge} onClose={() => setConfirmPurge(false)} title="Purge demo data?"
        footer={<><button className="btn-ghost" onClick={() => setConfirmPurge(false)}>Cancel</button><button className="btn-danger" onClick={purge}><Trash2 size={15} />Purge</button></>}>
        <p className="text-sm text-muted">Deletes every event created by “Seed demo data” (job tag <code className="font-mono">demo-seed</code>). Live, uploaded and video events are not touched. The action is audit-logged.</p>
      </Modal>
    </div>
  );
}

/* ------------------------------------------------------------------------------- page */
export default function Settings() {
  const toast = useToast();
  const [tab, setTab] = useState<Tab>(() => {
    const t = new URLSearchParams(location.search).get("tab");
    return (["pipeline", "fallback", "assistant", "cameras", "users", "data"].includes(t || "") ? t : "pipeline") as Tab;
  });
  const [s, setS] = useState<any | null>(null);
  const [err, setErr] = useState("");
  const [saving, setSaving] = useState(false);
  useEffect(() => { api("/settings").then(setS).catch((e) => setErr(e.message)); }, []);

  const save = async (part: any) => {
    setSaving(true);
    try { setS(await api("/settings", { method: "PUT", json: part })); toast({ tone: "ok", title: "Settings saved", body: "Applied to new frames immediately." }); }
    catch (e: any) { toast({ tone: "bad", title: "Save failed", body: e.message }); throw e; }
    finally { setSaving(false); }
  };
  const safeSave = (part: any) => { save(part).catch(() => {}); };
  const saveThenReturn = async (part: any) => { try { await save(part); } catch { /* toast shown */ } };

  return (
    <div>
      <PageHeader icon={SettingsIcon} title="Settings" subtitle="Every change is written to the hash-chained audit log."
        actions={<Segmented label="Settings section" value={tab} onChange={setTab} options={[
          { value: "pipeline", label: "Pipeline" },
          { value: "fallback", label: "Fallback" },
          { value: "assistant", label: "Assistant" },
          { value: "cameras", label: "Cameras" },
          { value: "users", label: "Users" },
          { value: "data", label: "Data and system" },
        ]} />} />
      {err && <div className="mb-4 rounded border border-bad/30 bg-bad/10 text-bad text-sm px-3 py-2" role="alert">{err}</div>}
      {(tab === "pipeline" || tab === "fallback" || tab === "assistant") && !s ? (
        <div className="grid gap-6 xl:grid-cols-2"><div className="skeleton h-96" /><div className="skeleton h-96" /></div>
      ) : tab === "pipeline" ? <PipelineTab s={s} set={(f) => setS((d: any) => f(d))} save={safeSave} saving={saving} />
        : tab === "fallback" ? <FallbackTab s={s} set={(f) => setS((d: any) => f(d))} save={saveThenReturn} saving={saving} />
          : tab === "assistant" ? <AssistantTab s={s} save={saveThenReturn} saving={saving} />
          : tab === "cameras" ? <CamerasTab />
            : tab === "users" ? <UsersTab />
              : <DataTab />}
    </div>
  );
}
