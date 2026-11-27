import clsx from "clsx";
import {
  Activity, Bell, BellOff, ClipboardCheck, FlaskConical, Gauge, LogOut, Menu, Moon, Radio, ScanLine, ScrollText,
  Search, Settings, ShieldAlert, Sun, TrendingUp, X,
} from "lucide-react";
import { ReactNode, useEffect, useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { useApp } from "../App";
import { useWsStatus } from "../lib/ws";

const NAV = [
  { section: "Monitor" },
  { to: "/", label: "Overview", icon: Gauge, role: "viewer" },
  { to: "/live", label: "Live gate", icon: Radio, role: "viewer" },
  { to: "/events", label: "Search events", icon: Search, role: "viewer" },
  { section: "Operate" },
  { to: "/recognize", label: "Recognition lab", icon: ScanLine, role: "operator" },
  { to: "/review", label: "Review queue", icon: ClipboardCheck, role: "operator", badge: "review" },
  { to: "/watchlist", label: "Watchlist & alerts", icon: ShieldAlert, role: "operator", badge: "alerts" },
  { to: "/reports", label: "Reports", icon: TrendingUp, role: "operator" },
  { section: "Engineering" },
  { to: "/evaluation", label: "Model evaluation", icon: FlaskConical, role: "viewer" },
  { to: "/settings", label: "Settings", icon: Settings, role: "admin" },
  { to: "/audit", label: "Audit log", icon: ScrollText, role: "admin" },
] as const;

function Logo() {
  return (
    <div className="flex items-center gap-2.5">
      <div className="relative h-9 w-9 rounded-xl bg-gradient-to-br from-brand to-amber-600 grid place-items-center shadow-glow">
        <ScanLine size={18} className="text-brand-ink" strokeWidth={2.5} />
      </div>
      <div className="leading-tight">
        <div className="font-semibold tracking-tight">PlateSense</div>
        <div className="text-[10.5px] text-muted font-medium">Hybrid OCR · VLM · LPR</div>
      </div>
    </div>
  );
}

export default function Layout({ children }: { children: ReactNode }) {
  const { user, logout, counts, sound, setSound, can } = useApp();
  const ws = useWsStatus();
  const [open, setOpen] = useState(false);
  const loc = useLocation();
  const nav = useNavigate();
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme || "dark");
  useEffect(() => setOpen(false), [loc.pathname]);
  const toggleTheme = () => {
    const t = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem("lpr.theme", t); } catch { /* */ }
    setTheme(t);
  };

  const sidebar = (
    <nav className="flex flex-col h-full" aria-label="Main">
      <div className="px-5 h-16 flex items-center justify-between border-b border-line"><Logo />
        <button className="lg:hidden btn-subtle !p-1.5" onClick={() => setOpen(false)} aria-label="Close menu"><X size={18} /></button></div>
      <div className="flex-1 overflow-y-auto px-3 py-4 space-y-0.5">
        {NAV.map((n, i) => "section" in n ? (
          <div key={i} className="px-3 pt-4 pb-1.5 text-[10.5px] font-semibold uppercase tracking-[0.12em] text-faint first:pt-0">{n.section}</div>
        ) : can(n.role as any) && (
          <NavLink key={n.to} to={n.to} end={n.to === "/"} className={({ isActive }) => clsx(
            "group flex items-center gap-3 rounded-xl px-3 py-2 text-sm font-medium transition",
            isActive ? "bg-brand/12 text-ink border border-brand/25" : "text-muted hover:text-ink hover:bg-raised border border-transparent")}>
            {({ isActive }) => (<>
              <n.icon size={17} className={isActive ? "text-brand" : ""} />
              <span className="flex-1">{n.label}</span>
              {"badge" in n && counts[n.badge as "review" | "alerts"] > 0 && (
                <span className={clsx("min-w-[20px] h-5 px-1.5 rounded-full text-[11px] font-semibold grid place-items-center",
                  n.badge === "alerts" ? "bg-bad text-white" : "bg-warn/20 text-warn")}>{counts[n.badge as "review" | "alerts"]}</span>
              )}
            </>)}
          </NavLink>
        ))}
      </div>
      <div className="p-3 border-t border-line">
        <div className="flex items-center gap-3 rounded-xl px-2 py-2">
          <div className="h-9 w-9 rounded-full bg-raised border border-line grid place-items-center text-sm font-semibold uppercase">{user.username[0]}</div>
          <div className="min-w-0 flex-1">
            <div className="text-sm font-medium truncate">{user.full_name || user.username}</div>
            <div className="text-[11px] text-muted capitalize">{user.role}</div>
          </div>
          <button className="btn-subtle !p-2" onClick={logout} title="Sign out" aria-label="Sign out"><LogOut size={16} /></button>
        </div>
      </div>
    </nav>
  );

  return (
    <div className="h-full flex">
      <aside className="hidden lg:block w-[248px] shrink-0 border-r border-line bg-surface/60">{sidebar}</aside>
      {open && (
        <div className="lg:hidden fixed inset-0 z-40">
          <div className="absolute inset-0 bg-black/50" onClick={() => setOpen(false)} />
          <aside className="absolute left-0 top-0 h-full w-[264px] bg-surface border-r border-line animate-slide-in">{sidebar}</aside>
        </div>
      )}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="h-16 shrink-0 border-b border-line bg-bg/80 backdrop-blur sticky top-0 z-30 flex items-center gap-3 px-4 lg:px-8">
          <button className="lg:hidden btn-subtle !p-2" onClick={() => setOpen(true)} aria-label="Open menu"><Menu size={18} /></button>
          <div className="lg:hidden"><Logo /></div>
          <div className="flex-1" />
          <span className={clsx("hidden sm:inline-flex chip", ws === "open" ? "text-ok border-ok/30 bg-ok/10" : ws === "connecting" ? "text-warn border-warn/30 bg-warn/10" : "text-bad border-bad/30 bg-bad/10")}
            title="Real-time event stream">
            <Activity size={12} className={ws === "open" ? "animate-pulse2" : ""} />{ws === "open" ? "Live" : ws === "connecting" ? "Connecting" : "Disconnected – retrying"}
          </span>
          <button className="btn-subtle !p-2" onClick={() => setSound(!sound)} title={sound ? "Alert sound on" : "Alert sound off"} aria-label="Toggle alert sound">
            {sound ? <Bell size={17} /> : <BellOff size={17} />}
          </button>
          <button className="btn-subtle !p-2" onClick={toggleTheme} title="Toggle theme" aria-label="Toggle theme">
            {theme === "dark" ? <Sun size={17} /> : <Moon size={17} />}
          </button>
          {counts.alerts > 0 && can("operator") && (
            <button className="btn !py-1.5 bg-bad text-white hover:brightness-110" onClick={() => nav("/watchlist")}>
              <ShieldAlert size={15} />{counts.alerts} alert{counts.alerts > 1 ? "s" : ""}
            </button>
          )}
        </header>
        <main className="flex-1 overflow-y-auto">
          <div className="max-w-[1480px] mx-auto px-4 lg:px-8 py-6 lg:py-8">{children}</div>
        </main>
      </div>
    </div>
  );
}
