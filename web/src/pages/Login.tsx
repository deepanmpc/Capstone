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
    <main className="min-h-full grid lg:grid-cols-[minmax(0,1fr)_480px]">
      <section className="hidden lg:flex flex-col justify-between px-14 py-12 bg-nav text-nav-ink">
        <div>
          <div className="flex items-center gap-3">
            <span className="plate" style={{ fontSize: 13 }} aria-hidden><span className="ind" style={{ fontSize: 6, padding: "0 3px" }}>I<br />N<br />D</span><span style={{ padding: "4px 7px" }}>LPR</span></span>
            <span className="text-white font-bold text-lg">PlateSense</span>
          </div>
          <p className="mt-14 text-sm font-semibold uppercase tracking-[0.06em] text-accent">Capstone project, KL University</p>
          <h1 className="mt-3 text-[38px] leading-[1.15] font-bold text-white max-w-xl">Hybrid OCR-VLM licence plate recognition for the campus gate</h1>
        </div>

        <figure className="max-w-xl">
          <div className="flex flex-wrap items-center gap-4">
            <Plate display="TN 10 CD 4S67" size="lg" valid={false} />
            <span className="text-nav-faint text-sm" aria-hidden>becomes</span>
            <Plate display="TN 10 CD 4567" size="lg" />
          </div>
          <figcaption className="mt-4 text-sm text-nav-ink leading-relaxed">
            The fast OCR read an <span className="font-mono text-white">S</span> where Indian plate rules require a digit.
            The system does not trust a confident read that breaks the format: it sends the plate to the stronger reader,
            checks the answer against the same rules, and stores the crop, the reason and both readings so the decision
            can be audited later.
          </figcaption>
        </figure>

        <p className="text-xs text-nav-faint">Team 2300033016 · 2300033731 · 2300032458 · 2300032731 · Guide: Dr. Thummala Purnima</p>
      </section>

      <section className="flex items-center justify-center p-6 bg-bg">
        <form onSubmit={submit} className="card w-full max-w-sm space-y-5 p-7" aria-labelledby="signin-title">
          <div>
            <p className="lg:hidden text-sm text-muted mb-1">PlateSense, campus gate records</p>
            <h2 id="signin-title" className="text-2xl font-bold">Sign in</h2>
            <p className="text-sm text-muted mt-1">Gate console for security staff and administrators</p>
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
