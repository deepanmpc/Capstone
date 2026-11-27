import { ArrowRight, Eye, EyeOff, Lock, ScanLine, ShieldCheck, Sparkles, Timer } from "lucide-react";
import { FormEvent, useState } from "react";
import { Plate, Spinner } from "../components/ui";
import { login, User } from "../lib/api";

const DEMO = [
  { u: "admin", p: "admin123", r: "Administrator" },
  { u: "operator", p: "operator123", r: "Gate operator" },
  { u: "viewer", p: "viewer123", r: "Auditor (read-only)" },
];

export default function Login({ onLogin }: { onLogin: (u: User) => void }) {
  const [username, setU] = useState("");
  const [password, setP] = useState("");
  const [show, setShow] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e?: FormEvent) => {
    e?.preventDefault();
    setBusy(true); setErr("");
    try { onLogin(await login(username.trim().toLowerCase(), password)); }
    catch (x: any) { setErr(x.message); }
    finally { setBusy(false); }
  };

  return (
    <div className="min-h-full grid lg:grid-cols-[1.1fr_1fr]">
      <div className="relative hidden lg:flex flex-col justify-between p-12 overflow-hidden border-r border-line bg-surface">
        <div className="absolute inset-0 opacity-[0.07]" style={{ backgroundImage: "linear-gradient(rgb(var(--ink)) 1px, transparent 1px), linear-gradient(90deg, rgb(var(--ink)) 1px, transparent 1px)", backgroundSize: "44px 44px" }} />
        <div className="absolute -top-40 -left-40 h-[520px] w-[520px] rounded-full bg-brand/20 blur-[120px]" />
        <div className="relative flex items-center gap-3">
          <div className="h-11 w-11 rounded-xl bg-gradient-to-br from-brand to-amber-600 grid place-items-center shadow-glow"><ScanLine className="text-brand-ink" strokeWidth={2.5} /></div>
          <div><div className="text-lg font-semibold">PlateSense</div><div className="text-xs text-muted">Hybrid OCR-VLM License Plate Recognition</div></div>
        </div>
        <div className="relative space-y-8">
          <div className="space-y-4">
            <h1 className="text-[40px] leading-[1.08] font-semibold tracking-tight max-w-lg">A validated, auditable record of every vehicle at the gate.</h1>
            <p className="text-muted max-w-md">Fast OCR for clear plates. A vision-language fallback for the hard ones. Indian plate grammar, multi-frame fusion and hash-verified evidence for every decision.</p>
          </div>
          <div className="flex flex-col gap-3 items-start">
            <div className="flex items-center gap-3"><Plate display="TN 10 CD 4S67" size="lg" valid={false} /><ArrowRight className="text-muted" /><Plate display="TN 10 CD 4567" size="lg" /></div>
            <p className="text-xs text-muted">Format violation detected → escalated → corrected and verified.</p>
          </div>
          <div className="grid grid-cols-3 gap-4 max-w-lg">
            {[{ i: Timer, t: "Fast path", d: "Clear frames accepted in milliseconds" }, { i: Sparkles, t: "VLM fallback", d: "Only for low-confidence or invalid reads" }, { i: ShieldCheck, t: "Auditable", d: "Crop, hash, route & reviewer logged" }].map((f) => (
              <div key={f.t} className="rounded-xl border border-line bg-bg/50 p-3"><f.i size={18} className="text-brand mb-2" /><div className="text-sm font-medium">{f.t}</div><div className="text-xs text-muted mt-0.5">{f.d}</div></div>
            ))}
          </div>
        </div>
        <p className="relative text-xs text-faint">Capstone project · KL University · AI Systems for Visual Intelligence</p>
      </div>

      <div className="flex items-center justify-center p-6">
        <form onSubmit={submit} className="w-full max-w-sm space-y-6">
          <div className="lg:hidden flex items-center gap-3 mb-2">
            <div className="h-10 w-10 rounded-xl bg-gradient-to-br from-brand to-amber-600 grid place-items-center"><ScanLine className="text-brand-ink" /></div>
            <div className="font-semibold">PlateSense</div>
          </div>
          <div>
            <h2 className="text-2xl font-semibold tracking-tight">Sign in</h2>
            <p className="text-sm text-muted mt-1">Use your gate-console account.</p>
          </div>
          <div className="space-y-4">
            <label className="block"><span className="label">Username</span>
              <input className="input !py-2.5" autoComplete="username" autoFocus value={username} onChange={(e) => setU(e.target.value)} required /></label>
            <label className="block"><span className="label">Password</span>
              <div className="relative">
                <input className="input !py-2.5 pr-10" type={show ? "text" : "password"} autoComplete="current-password" value={password} onChange={(e) => setP(e.target.value)} required />
                <button type="button" className="absolute right-2 top-1/2 -translate-y-1/2 text-muted hover:text-ink p-1" onClick={() => setShow(!show)} aria-label={show ? "Hide password" : "Show password"}>{show ? <EyeOff size={16} /> : <Eye size={16} />}</button>
              </div></label>
          </div>
          {err && <div className="rounded-xl border border-bad/30 bg-bad/10 text-bad text-sm px-3 py-2" role="alert">{err}</div>}
          <button className="btn-primary w-full !py-2.5" disabled={busy}>{busy ? <Spinner /> : <Lock size={16} />}Sign in</button>
          <div className="rounded-xl border border-dashed border-line p-3">
            <p className="text-xs font-medium text-muted mb-2">Demo accounts (change before a pilot)</p>
            <div className="grid gap-1.5">
              {DEMO.map((d) => (
                <button type="button" key={d.u} onClick={() => { setU(d.u); setP(d.p); }} className="flex items-center justify-between rounded-lg px-2.5 py-1.5 text-sm hover:bg-raised text-left">
                  <span className="font-mono">{d.u}</span><span className="text-xs text-muted">{d.r}</span>
                </button>
              ))}
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
