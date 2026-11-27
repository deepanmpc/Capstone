import { FormEvent, useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { useApp } from "../App";
import { assistantStatus } from "../components/AskImage";
import { Card, Chip, ConfBar, Empty, PageHeader, Plate, Spinner, StatusChip, useToast } from "../components/ui";
import { api } from "../lib/api";
import { fmtAgo, fmtTime } from "../lib/format";

const EXAMPLES = [
  "Which vehicles entered after 10 pm yesterday?",
  "Any TN or MP vehicles today?",
  "Which state comes most this week?",
  "Busiest hour today",
  "Average confidence by source",
  "Passes with confidence below 80% that need review",
  "Plates read by the VLM this week",
  "Top 5 plates this month",
  "Summarise today",
  "Vehicles seen more than 3 times in the last 7 days",
  "Alert me when a Delhi vehicle enters after 10 pm",
];

interface Turn { question: string; res?: any; err?: string }

function Results({ r, onSaveRule, saving }: { r: any; onSaveRule: (rule: any) => void; saving: boolean }) {
  const { openEvent } = useApp();
  const passes = (items: any[]) => (
    <div className="overflow-x-auto border border-line rounded" tabIndex={0} role="region" aria-label="Matching passes">
      <table className="table-base">
        <thead><tr><th>Plate</th><th>Seen (IST)</th><th>Camera</th><th>Direction</th><th>Decision</th><th>Confidence</th></tr></thead>
        <tbody>{items.map((e: any) => (
          <tr key={e.id} className="cursor-pointer" tabIndex={0} onClick={() => openEvent(e.id)} onKeyDown={(k) => k.key === "Enter" && openEvent(e.id)}>
            <td><Plate display={e.plate_display} size="sm" valid={e.valid} /></td>
            <td className="font-mono text-xs whitespace-nowrap">{fmtTime(e.first_seen)}</td>
            <td className="whitespace-nowrap">{e.camera_name}</td>
            <td className="capitalize text-muted">{e.direction}</td>
            <td><StatusChip status={e.status} /></td>
            <td className="w-32"><ConfBar value={e.confidence} /></td>
          </tr>))}</tbody>
      </table>
    </div>
  );
  if (r.kind === "repeat_visits") {
    return r.items.length ? (
      <div className="overflow-x-auto border border-line rounded" tabIndex={0} role="region" aria-label="Repeat visitors">
        <table className="table-base">
          <thead><tr><th>Plate</th><th>Visits</th><th>Last seen</th><th /></tr></thead>
          <tbody>{r.items.map((x: any) => (
            <tr key={x.plate}><td><Plate display={x.plate_display} size="sm" /></td><td className="tnum">{x.visits}</td>
              <td className="text-xs">{fmtTime(x.last_seen)}</td>
              <td><button className="btn-ghost !py-1 text-xs" onClick={() => openEvent(x.last_event_id)}>Last pass</button></td></tr>))}</tbody>
        </table>
      </div>) : null;
  }
  if (r.kind === "alerts") {
    return r.items.length ? (
      <ul className="divide-y divide-line border border-line rounded">
        {r.items.map((a: any) => (
          <li key={a.id} className="flex flex-wrap items-center gap-3 px-3 py-2 text-sm">
            <Plate display={a.plate_display} size="sm" /><Chip tone={a.list_type === "deny" ? "bad" : "warn"}>{a.list_type === "rule" ? "Watch rule" : a.list_type}</Chip>
            <span className="text-muted flex-1 min-w-[120px]">{a.note}</span>
            <span className="text-xs text-muted">{fmtAgo(a.created_at)}{a.acknowledged ? ", acknowledged" : ""}</span>
            <button className="btn-ghost !py-1 text-xs" onClick={() => openEvent(a.event_id)}>Evidence</button>
          </li>))}
      </ul>) : null;
  }
  if (r.kind === "count") {
    return (
      <div className="space-y-3">
        <div className="flex flex-wrap gap-6 text-sm">
          <div><div className="text-2xl font-semibold tnum">{r.total}</div><div className="text-xs text-muted">passes</div></div>
          {Object.entries(r.by_direction || {}).map(([k, v]) => <div key={k}><div className="text-2xl font-semibold tnum">{String(v)}</div><div className="text-xs text-muted capitalize">{k}</div></div>)}
        </div>
        {r.items?.length > 0 && <><p className="text-xs text-muted">Latest matches</p>{passes(r.items)}</>}
      </div>
    );
  }
  if (r.kind === "stats") {
    if (!r.groups?.length) return null;
    const max = Math.max(...r.groups.map((g: any) => (r.metric === "avg_conf" ? g.avg_conf : g.count)));
    return (
      <div className="overflow-x-auto border border-line rounded" tabIndex={0} role="region" aria-label="Breakdown">
        <table className="table-base">
          <thead><tr><th className="capitalize">{r.group_by}</th><th>Passes</th><th className="w-1/3"><span className="sr-only">Share</span></th><th>Avg confidence</th><th>Need review</th></tr></thead>
          <tbody>{r.groups.map((g: any) => (
            <tr key={g.key}>
              <td className="whitespace-nowrap">{r.group_by === "plate" ? <Plate display={g.label} size="sm" /> : g.label}</td>
              <td className="tnum">{g.count} <span className="text-xs text-muted">({Math.round(g.share * 100)}%)</span></td>
              <td><div className="h-2 bg-raised" aria-hidden><div className="h-full bg-brand" style={{ width: `${(100 * (r.metric === "avg_conf" ? g.avg_conf : g.count)) / (max || 1)}%` }} /></div></td>
              <td className="tnum">{Math.round(g.avg_conf * 100)}%</td>
              <td className="tnum">{g.review}</td>
            </tr>))}</tbody>
        </table>
      </div>
    );
  }
  if (r.kind === "summary") {
    const f = r.facts;
    return (
      <details className="border border-line rounded px-3 py-2 text-sm">
        <summary className="text-xs text-muted">{r.answered_by === "model" ? "Facts the model was given (from the database)" : "Facts from the database"}</summary>
        <div className="mt-2 grid sm:grid-cols-2 gap-x-6 gap-y-1 text-xs">
          <div>Passes: <b className="tnum">{f.passes}</b>, different plates <b className="tnum">{f.different_plates}</b></div>
          <div>Need review: <b className="tnum">{f.needs_review}</b>, invalid format <b className="tnum">{f.invalid_format}</b></div>
          {[["By decision", f.by_decision], ["By direction", f.by_direction], ["By state", f.by_state], ["By camera", f.by_camera],
            ["By source", f.by_source], ["By escalation", f.by_escalation_reason]].map(([l, xs]: any) => xs?.length ? (
            <div key={l}>{l}: {xs.map((x: any) => `${x.value} ${x.passes}`).join(", ")}</div>) : null)}
          {f.busiest_hours_ist?.length > 0 && <div>Busiest hours: {f.busiest_hours_ist.map((x: any) => `${x.hour} (${x.passes})`).join(", ")}</div>}
          {f.most_frequent_vehicles?.length > 0 && <div>Frequent: {f.most_frequent_vehicles.map((x: any) => `${x.plate} (${x.passes})`).join(", ")}</div>}
        </div>
      </details>
    );
  }
  if (r.kind === "monitor") {
    return (
      <div className="space-y-3">
        {r.rule && <button className="btn-primary" disabled={saving} onClick={() => onSaveRule(r.rule)}>{saving && <Spinner />}Save as watch rule</button>}
        {r.items?.length > 0 && <><p className="text-xs text-muted">Recent passes it would have matched</p>{passes(r.items)}</>}
      </div>
    );
  }
  return r.items?.length ? passes(r.items) : null;
}

export default function Ask() {
  const { can } = useApp();
  const toast = useToast();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState<any>(null);
  const [rules, setRules] = useState<any[] | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);

  const loadRules = () => api<any[]>("/assistant/rules").then(setRules).catch(() => setRules([]));
  const loc = useLocation();
  useEffect(() => { assistantStatus().then(setStatus); loadRules(); }, []);
  useEffect(() => {   // questions handed over from the top search box or from Search passes
    const q = new URLSearchParams(loc.search).get("q");
    if (q) ask(q);
  }, [loc.search]);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [turns]);

  const ask = async (q: string, e?: FormEvent) => {
    e?.preventDefault();
    const question = q.trim();
    if (!question || busy) return;
    setBusy(true); setText("");
    setTurns((t) => [...t, { question }]);
    try {
      const res = await api("/assistant/ask", { method: "POST", json: { question } });
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, res } : x)));
    } catch (err: any) {
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, err: err.message } : x)));
    } finally { setBusy(false); input.current?.focus(); }
  };
  const saveRule = async (rule: any) => {
    setSaving(true);
    try { await api("/assistant/rules", { method: "POST", json: rule }); toast({ tone: "ok", title: "Watch rule saved", body: "New passes that match will raise an alert." }); loadRules(); }
    catch (err: any) { toast({ tone: "bad", title: "Could not save the rule", body: err.message }); }
    finally { setSaving(false); }
  };
  const removeRule = async (id: number) => {
    try { await api(`/assistant/rules/${id}`, { method: "DELETE" }); loadRules(); }
    catch (err: any) { toast({ tone: "bad", title: "Could not remove the rule", body: err.message }); }
  };

  return (
    <div>
      <PageHeader title="Ask the records" subtitle="Ask in plain English. Your question becomes a search over the stored passes, and the answer is written from what that search returns."
        actions={status && <span className="text-xs text-muted">Questions understood by {status.provider === "openai_compatible" ? <span className="font-mono">{status.model}</span> : "the offline parser"}</span>} />
      <div className="grid xl:grid-cols-[minmax(0,1fr)_320px] gap-6 items-start">
        <div className="space-y-4">
          {turns.length === 0 && (
            <Card title="Try one of these">
              <div className="flex flex-wrap gap-2">
                {EXAMPLES.map((x) => <button key={x} className="btn-ghost !py-1.5 text-sm text-left" onClick={() => ask(x)}>{x}</button>)}
              </div>
              <p className="text-xs text-muted mt-3">Every column can be used: plate (full or partial), state, date and time of day, camera, entering or leaving, decision, source (OCR, VLM, fused, operator), confidence, escalation reason, valid or invalid format, frames fused and reviewer. Ask for a breakdown ("by camera", "busiest hour", "top 5 plates") or a summary ("summarise this week").</p>
            </Card>
          )}
          {turns.map((t, i) => (
            <section key={i} className="card p-4 space-y-3" aria-label={`Question ${i + 1}`}>
              <p className="font-medium">{t.question}</p>
              {!t.res && !t.err && <p className="text-sm text-muted flex items-center gap-2"><Spinner label="Searching" />Searching the records</p>}
              {t.err && <p className="text-sm text-bad">{t.err}</p>}
              {t.res && (<>
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <span className="text-muted">Understood as</span>
                  {t.res.understood.map((u: string, k: number) => <Chip key={k}>{u}</Chip>)}
                  <span className="text-muted">({t.res.parser === "model" ? "model" : "offline parser"}, {Math.round(t.res.ms)} ms)</span>
                </div>
                {t.res.note && <p className="text-xs text-warn">{t.res.note}</p>}
                <p>{t.res.answer}</p>
                <Results r={t.res} onSaveRule={saveRule} saving={saving} />
                {t.res.truncated && <p className="text-xs text-muted">Only the most recent 5,000 passes were checked for the time-of-day window.</p>}
              </>)}
            </section>
          ))}
          <div ref={end} />
          <form onSubmit={(e) => ask(text, e)} className="card p-3 flex gap-2 sticky bottom-4">
            <label htmlFor="ask-input" className="sr-only">Your question</label>
            <input id="ask-input" ref={input} className="input !py-2" value={text} onChange={(e) => setText(e.target.value)} maxLength={500} autoFocus
              placeholder="For example: when was KA 03 HF 7333 last seen?" />
            <button className="btn-primary shrink-0" disabled={busy || text.trim().length < 2}>{busy && <Spinner label="Asking" />}Ask</button>
          </form>
        </div>

        <Card title="Watch rules" subtitle="Each new pass is checked against these. A match raises an alert on the Watchlist page.">
          {rules === null ? <Spinner label="Loading rules" /> : rules.length === 0 ? (
            <Empty title="No watch rules yet">Ask something that starts with "Alert me when..." and save it.</Empty>
          ) : (
            <ul className="divide-y divide-line -mx-4">
              {rules.map((r) => (
                <li key={r.id} className="px-4 py-3 space-y-1.5">
                  <p className="text-sm">{r.text}</p>
                  <div className="flex flex-wrap gap-1">{r.understood.map((u: string, k: number) => <Chip key={k}>{u}</Chip>)}</div>
                  <div className="flex items-center justify-between text-xs text-muted">
                    <span>{r.hits} match{r.hits === 1 ? "" : "es"} · by {r.created_by}</span>
                    {can("operator") && <button className="btn-subtle !py-1 !px-2 text-xs" onClick={() => removeRule(r.id)}>Remove</button>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
