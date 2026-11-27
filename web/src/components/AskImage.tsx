import { FormEvent, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useApp } from "../App";
import { api } from "../lib/api";
import { ms } from "../lib/format";
import { Spinner } from "./ui";

const SUGGESTIONS = ["Is any character hidden or damaged?", "Is this a commercial (yellow) plate?", "What type of vehicle is this?"];

let statusCache: Promise<any> | null = null;
export function assistantStatus(): Promise<any> {
  statusCache ??= api("/assistant/status").catch(() => ({ visual_questions: false }));
  return statusCache;
}
export function resetAssistantStatus() { statusCache = null; }

/** Ask the vision-language model a question about one evidence crop or sample photo. */
export default function AskImage({ eventId, sample }: { eventId?: string; sample?: string }) {
  const { can } = useApp();
  const nav = useNavigate();
  const [status, setStatus] = useState<any>(null);
  const [question, setQuestion] = useState("");
  const [log, setLog] = useState<{ q: string; a?: string; err?: string; meta?: string }[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { assistantStatus().then(setStatus); }, []);

  const ask = async (text: string, e?: FormEvent) => {
    e?.preventDefault();
    const q = text.trim();
    if (!q || busy) return;
    setBusy(true);
    setQuestion("");
    setLog((l) => [...l, { q }]);
    try {
      const r = await api("/assistant/ask-image", { method: "POST", json: { question: q, event_id: eventId, sample } });
      setLog((l) => l.map((x, i) => (i === l.length - 1 ? { ...x, a: r.answer, meta: `${r.model} · ${ms(r.latency_ms)}` } : x)));
    } catch (err: any) {
      setLog((l) => l.map((x, i) => (i === l.length - 1 ? { ...x, err: err.message } : x)));
    } finally { setBusy(false); }
  };

  if (!status) return null;
  if (!status.visual_questions) {
    return (
      <p className="text-sm text-muted">
        Questions about the image need a vision-language model, and none is connected yet.{" "}
        {can("admin") ? <button className="underline hover:text-ink" onClick={() => nav("/settings?tab=assistant")}>Connect one in Settings</button> : "An administrator can connect one in Settings."}
      </p>
    );
  }
  if (!can("operator")) return <p className="text-sm text-muted">Operators and administrators can ask questions about the image.</p>;
  return (
    <div className="space-y-3">
      {log.map((x, i) => (
        <div key={i} className="text-sm space-y-1">
          <p className="font-medium">{x.q}</p>
          {x.a !== undefined ? <p className="whitespace-pre-wrap">{x.a || "The model gave an empty answer."}</p>
            : x.err ? <p className="text-bad">{x.err}</p> : <p className="text-muted flex items-center gap-2"><Spinner label="Waiting for the model" />Looking at the image</p>}
          {x.meta && <p className="text-xs text-muted">{x.meta}. The model can be wrong: check the image yourself before acting on it.</p>}
        </div>
      ))}
      <form onSubmit={(e) => ask(question, e)} className="flex gap-2">
        <label className="sr-only" htmlFor={`ask-img-${eventId ?? sample}`}>Question about this image</label>
        <input id={`ask-img-${eventId ?? sample}`} className="input" value={question} onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about this image" maxLength={500} />
        <button className="btn-ghost shrink-0" disabled={busy || !question.trim()}>Ask</button>
      </form>
      {log.length === 0 && (
        <div className="flex flex-wrap gap-1.5">
          {SUGGESTIONS.map((s) => <button key={s} type="button" className="btn-subtle !py-1 text-xs border !border-line" onClick={() => ask(s)}>{s}</button>)}
        </div>
      )}
    </div>
  );
}
