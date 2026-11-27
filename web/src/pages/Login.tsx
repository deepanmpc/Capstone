import { Eye, EyeOff } from "lucide-react";
import { FormEvent, useState } from "react";
import { Plate, Spinner } from "../components/ui";
import { login, User } from "../lib/api";

const DEMO = [
  { u: "admin", p: "admin123", r: "Administrator" },
  { u: "operator", p: "operator123", r: "Gate operator" },
  { u: "viewer", p: "viewer123", r: "Auditor, read only" },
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
    <main className="min-h-full grid lg:grid-cols-[1fr_440px]">
      <section className="hidden lg:flex flex-col justify-between px-14 py-12 border-r border-line">
        <div>
          <p className="text-sm text-muted">Capstone project, KL University</p>
          <h1 className="mt-2 text-[34px] leading-tight font-semibold max-w-xl">Hybrid OCR-VLM licence plate recognition for the campus gate</h1>
        </div>

        <figure className="max-w-xl">
          <div className="flex flex-wrap items-center gap-4">
            <Plate display="TN 10 CD 4S67" size="lg" valid={false} />
            <span className="text-muted text-sm" aria-hidden>becomes</span>
            <Plate display="TN 10 CD 4567" size="lg" />
          </div>
          <figcaption className="mt-4 text-sm text-muted leading-relaxed">
            The fast OCR read an <span className="font-mono text-ink">S</span> where Indian plate rules require a digit.
            The system does not trust a confident read that breaks the format: it sends the plate to the stronger reader,
            checks the answer against the same rules, and stores the crop, the reason and both readings so the decision
            can be audited later.
          </figcaption>
        </figure>

        <p className="text-xs text-faint">Team 2300033016 · 2300033731 · 2300032458 · 2300032731 · Guide: Dr. Thummala Purnima</p>
      </section>

      <section className="flex items-center justify-center p-6 bg-surface lg:bg-bg">
        <form onSubmit={submit} className="w-full max-w-sm space-y-5" aria-labelledby="signin-title">
          <div>
            <p className="lg:hidden text-sm text-muted mb-1">PlateSense, campus gate records</p>
            <h2 id="signin-title" className="text-xl font-semibold">Sign in to the gate console</h2>
          </div>
          <div className="space-y-3">
            <label className="block"><span className="label">Username</span>
              <input className="input !py-2" autoComplete="username" autoFocus value={username} onChange={(e) => setU(e.target.value)} required /></label>
            <label className="block"><span className="label">Password</span>
              <div className="relative">
                <input className="input !py-2 pr-10" type={show ? "text" : "password"} autoComplete="current-password" value={password} onChange={(e) => setP(e.target.value)} required />
                <button type="button" className="absolute right-1.5 top-1/2 -translate-y-1/2 text-muted hover:text-ink p-1" onClick={() => setShow(!show)}
                  aria-label={show ? "Hide password" : "Show password"}>{show ? <EyeOff size={16} aria-hidden /> : <Eye size={16} aria-hidden />}</button>
              </div></label>
          </div>
          {err && <p className="border border-bad/50 text-bad text-sm px-3 py-2 rounded" role="alert">{err}</p>}
          <button className="btn-primary w-full !py-2" disabled={busy}>{busy && <Spinner label="Signing in" />}Sign in</button>

          <div className="border-t border-line pt-4">
            <p className="text-xs text-muted mb-2">Demo accounts. Change these passwords before a real pilot.</p>
            <ul className="divide-y divide-line border border-line rounded">
              {DEMO.map((d) => (
                <li key={d.u}>
                  <button type="button" onClick={() => { setU(d.u); setP(d.p); }} className="w-full flex items-center justify-between px-3 py-1.5 text-sm hover:bg-raised text-left">
                    <span className="font-mono">{d.u}</span><span className="text-xs text-muted">{d.r}, fill in</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        </form>
      </section>
    </main>
  );
}
