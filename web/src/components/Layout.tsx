import clsx from "clsx";
import {
  ClipboardCheck, FileSearch, MessageSquareText, FlaskConical, LayoutList, LogOut, Menu, Moon, Radio, ScanLine, ScrollText, Settings,
  ShieldAlert, Sun, Table2, Volume2, VolumeX, X,
} from "lucide-react";
import { ReactNode, useEffect, useRef, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useApp } from "../App";
import { useWsStatus } from "../lib/ws";

type NavItem = { to: string; label: string; icon: typeof Radio; role: "viewer" | "operator" | "admin"; badge?: "review" | "alerts" };

// Icons are kept only where they help scanning the list: each one depicts what the page holds.
const NAV: { section: string; items: NavItem[] }[] = [
  { section: "At the gate", items: [
    { to: "/", label: "Overview", icon: LayoutList, role: "viewer" },
    { to: "/live", label: "Live camera", icon: Radio, role: "viewer" },
    { to: "/ask", label: "Ask the records", icon: MessageSquareText, role: "viewer" },
    { to: "/review", label: "Review queue", icon: ClipboardCheck, role: "operator", badge: "review" },
    { to: "/watchlist", label: "Watchlist and alerts", icon: ShieldAlert, role: "operator", badge: "alerts" },
  ] },
  { section: "Records", items: [
    { to: "/events", label: "Search passes", icon: FileSearch, role: "viewer" },
    { to: "/reports", label: "Repeat visits", icon: Table2, role: "operator" },
  ] },
  { section: "System", items: [
    { to: "/recognize", label: "Recognition lab", icon: ScanLine, role: "operator" },
    { to: "/evaluation", label: "Model evaluation", icon: FlaskConical, role: "viewer" },
    { to: "/settings", label: "Settings", icon: Settings, role: "admin" },
    { to: "/audit", label: "Audit log", icon: ScrollText, role: "admin" },
  ] },
];

function Wordmark() {
  return (
    <div className="flex items-center gap-2.5">
      {/* a miniature plate, the product's one motif */}
      <span className="plate" style={{ fontSize: 11 }} aria-hidden>
        <span className="ind" style={{ fontSize: 5, padding: "0 2px" }}>I<br />N<br />D</span>
        <span style={{ padding: "3px 5px" }}>LPR</span>
      </span>
      <div className="leading-tight">
        <div className="font-semibold">PlateSense</div>
        <div className="text-[11px] text-muted">Campus gate records</div>
      </div>
    </div>
  );
}

export default function Layout({ children }: { children: ReactNode }) {
  const { user, logout, counts, sound, setSound, can } = useApp();
  const ws = useWsStatus();
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const loc = useLocation();
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme || "light");

  useEffect(() => setOpen(false), [loc.pathname]);
  useEffect(() => {
    if (!open) return;
    const f = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); trigger.current?.focus(); } };
    window.addEventListener("keydown", f);
    return () => window.removeEventListener("keydown", f);
  }, [open]);

  const toggleTheme = () => {
    const t = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem("lpr.theme", t); } catch { /* storage blocked */ }
    setTheme(t);
  };

  const sidebar = (
    <nav className="flex flex-col h-full" aria-label="Main">
      <div className="px-4 h-14 flex items-center justify-between border-b border-line">
        <Wordmark />
        <button className="lg:hidden btn-subtle !px-1.5" onClick={() => { setOpen(false); trigger.current?.focus(); }} aria-label="Close menu"><X size={18} aria-hidden /></button>
      </div>
      <div className="flex-1 overflow-y-auto px-2 py-3">
        {NAV.map((g) => {
          const items = g.items.filter((n) => can(n.role));
          if (!items.length) return null;
          return (
            <div key={g.section} className="mb-4">
              <div className="px-2.5 pb-1 text-xs text-faint">{g.section}</div>
              {items.map((n) => {
                const badge = n.badge ? counts[n.badge] : 0;
                return (
                  <NavLink key={n.to} to={n.to} end={n.to === "/"} className={({ isActive }) => clsx(
                    "relative flex items-center gap-2.5 rounded px-2.5 py-1.5 text-sm",
                    isActive ? "bg-raised text-ink font-semibold" : "text-muted hover:text-ink hover:bg-raised/70")}>
                    {({ isActive }) => (<>
                      {isActive && <span className="absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-r bg-brand" aria-hidden />}
                      <n.icon size={16} aria-hidden className={isActive ? "text-brand" : ""} />
                      <span className="flex-1">{n.label}</span>
                      {badge > 0 && (
                        <span className={clsx("min-w-[20px] px-1 text-xs font-semibold tnum text-center rounded-[3px]",
                          n.badge === "alerts" ? "bg-bad text-surface" : "border border-warn text-warn bg-surface")}
                          aria-label={`${badge} ${n.badge === "alerts" ? "open alerts" : "waiting"}`}>{badge}</span>
                      )}
                    </>)}
                  </NavLink>
                );
              })}
            </div>
          );
        })}
      </div>
      <div className="px-3 py-3 border-t border-line flex items-center gap-2.5">
        <div className="h-8 w-8 rounded-full bg-raised border border-line grid place-items-center text-sm font-semibold uppercase" aria-hidden>{user.username[0]}</div>
        <div className="min-w-0 flex-1">
          <div className="text-sm font-medium truncate">{user.full_name || user.username}</div>
          <div className="text-xs text-muted capitalize">{user.role}</div>
        </div>
        <button className="btn-subtle !px-2" onClick={logout} aria-label="Sign out" title="Sign out"><LogOut size={16} aria-hidden /></button>
      </div>
    </nav>
  );

  return (
    <div className="h-full flex">
      <aside className="hidden lg:block w-[232px] shrink-0 border-r border-line bg-surface">{sidebar}</aside>
      {open && (
        <div className="lg:hidden fixed inset-0 z-40">
          <div className="absolute inset-0 bg-black/40" onClick={() => setOpen(false)} />
          <aside className="absolute left-0 top-0 h-full w-[260px] bg-surface border-r border-line shadow-xl" id="mobile-nav">{sidebar}</aside>
        </div>
      )}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="h-14 shrink-0 border-b border-line bg-bg sticky top-0 z-30 flex items-center gap-2 px-4 lg:px-8">
          <button ref={trigger} className="lg:hidden btn-subtle !px-2" onClick={() => setOpen(true)} aria-label="Open menu"
            aria-expanded={open} aria-controls="mobile-nav"><Menu size={18} aria-hidden /></button>
          <div className="lg:hidden"><Wordmark /></div>
          <div className="flex-1" />
          <span className={clsx("hidden sm:inline-flex items-center gap-1.5 text-xs", ws === "open" ? "text-muted" : "text-warn")}
            title="Connection used for live events and alerts">
            <span className={clsx("h-2 w-2 rounded-full", ws === "open" ? "bg-ok" : "bg-warn")} aria-hidden />
            {ws === "open" ? "Live updates on" : ws === "connecting" ? "Connecting" : "Live updates off, retrying"}
          </span>
          <button className="btn-subtle !px-2" onClick={() => setSound(!sound)} aria-pressed={sound}
            aria-label={sound ? "Turn alert sound off" : "Turn alert sound on"} title={sound ? "Alert sound on" : "Alert sound off"}>
            {sound ? <Volume2 size={17} aria-hidden /> : <VolumeX size={17} aria-hidden />}
          </button>
          <button className="btn-subtle !px-2" onClick={toggleTheme} aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            title={theme === "dark" ? "Light theme" : "Dark theme (night shift)"}>
            {theme === "dark" ? <Sun size={17} aria-hidden /> : <Moon size={17} aria-hidden />}
          </button>
        </header>
        <main className="flex-1 overflow-y-auto">
          <div className="max-w-[1400px] mx-auto px-4 lg:px-8 py-6">{children}</div>
        </main>
      </div>
    </div>
  );
}
