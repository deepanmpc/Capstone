import clsx from "clsx";
import {
  ClipboardCheck, FileSearch, FlaskConical, LayoutList, LogOut, Menu, MessageSquareText, Moon, Radio, ScanLine,
  ScrollText, Search, Settings, ShieldAlert, Sun, Table2, Volume2, VolumeX, X,
} from "lucide-react";
import { FormEvent, ReactNode, useEffect, useRef, useState } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { useApp } from "../App";
import { useWsStatus } from "../lib/ws";

type NavItem = { to: string; label: string; icon: typeof Radio; role: "viewer" | "operator" | "admin"; badge?: "review" | "alerts" };

// Icons are kept only where they help scanning the list: each one depicts what the page holds.
const NAV: { section: string; items: NavItem[] }[] = [
  { section: "Monitor", items: [
    { to: "/", label: "Overview", icon: LayoutList, role: "viewer" },
    { to: "/live", label: "Live camera", icon: Radio, role: "viewer" },
    { to: "/review", label: "Review queue", icon: ClipboardCheck, role: "operator", badge: "review" },
    { to: "/watchlist", label: "Watchlist and alerts", icon: ShieldAlert, role: "operator", badge: "alerts" },
  ] },
  { section: "Records", items: [
    { to: "/events", label: "Search passes", icon: FileSearch, role: "viewer" },
    { to: "/ask", label: "Ask the records", icon: MessageSquareText, role: "viewer" },
    { to: "/reports", label: "Repeat visits", icon: Table2, role: "operator" },
  ] },
  { section: "Administer", items: [
    { to: "/recognize", label: "Recognition lab", icon: ScanLine, role: "operator" },
    { to: "/evaluation", label: "Model evaluation", icon: FlaskConical, role: "viewer" },
    { to: "/settings", label: "Settings", icon: Settings, role: "admin" },
    { to: "/audit", label: "Audit log", icon: ScrollText, role: "admin" },
  ] },
];

const PLATE_LIKE = /^[A-Z]{2}\s?\d{1,2}(\s?[A-Z]{0,3})?(\s?\d{0,4})?$|^\d{2}\s?BH(\s?\d{0,4})?(\s?[A-Z]{0,2})?$/;

function Wordmark({ dark = true }: { dark?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <span className="plate" style={{ fontSize: 11 }} aria-hidden>
        <span className="ind" style={{ fontSize: 5, padding: "0 2px" }}>I<br />N<br />D</span>
        <span style={{ padding: "3px 5px" }}>LPR</span>
      </span>
      <div className="leading-tight">
        <div className={clsx("font-bold", dark ? "text-white" : "text-ink")}>PlateSense</div>
        <div className={clsx("text-[11px]", dark ? "text-nav-faint" : "text-muted")}>Campus gate records</div>
      </div>
    </div>
  );
}

export default function Layout({ children }: { children: ReactNode }) {
  const { user, logout, counts, sound, setSound, can } = useApp();
  const ws = useWsStatus();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const trigger = useRef<HTMLButtonElement>(null);
  const loc = useLocation();
  const nav = useNavigate();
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

  // One box for both: a plate opens Search passes, anything else is a question for Ask the records.
  const search = (e: FormEvent) => {
    e.preventDefault();
    const q = query.trim();
    if (!q) return;
    if (PLATE_LIKE.test(q.toUpperCase())) nav(`/events?plate=${encodeURIComponent(q.toUpperCase().replace(/\s/g, ""))}`);
    else nav(`/ask?q=${encodeURIComponent(q)}`);
    setQuery("");
  };

  const sidebar = (
    <nav className="flex flex-col h-full bg-nav text-nav-ink" aria-label="Main">
      <div className="px-5 h-16 flex items-center justify-between">
        <Wordmark />
        <button className="lg:hidden p-1.5 rounded text-nav-ink hover:bg-white/10" onClick={() => { setOpen(false); trigger.current?.focus(); }} aria-label="Close menu"><X size={18} aria-hidden /></button>
      </div>
      <div className="flex-1 overflow-y-auto px-3 py-2">
        {NAV.map((g) => {
          const items = g.items.filter((n) => can(n.role));
          if (!items.length) return null;
          return (
            <div key={g.section} className="mb-5">
              {/* small capitals on the dark rail mark sections the way printed registers do */}
              <div className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-[0.06em] text-nav-faint">{g.section}</div>
              {items.map((n) => {
                const badge = n.badge ? counts[n.badge] : 0;
                return (
                  <NavLink key={n.to} to={n.to} end={n.to === "/"} className={({ isActive }) => clsx(
                    "relative flex items-center gap-3 rounded px-3 py-2 text-sm mb-0.5 transition-colors",
                    isActive ? "bg-white/[0.08] text-white font-semibold" : "text-nav-ink hover:text-white hover:bg-white/[0.05]")}>
                    {({ isActive }) => (<>
                      {isActive && <span className="absolute left-0 top-2 bottom-2 w-[3px] rounded-r bg-accent" aria-hidden />}
                      <n.icon size={17} aria-hidden className={isActive ? "text-white" : "text-nav-faint"} />
                      <span className="flex-1">{n.label}</span>
                      {badge > 0 && (
                        <span className={clsx("min-w-[22px] px-1.5 text-xs font-bold tnum text-center rounded-full",
                          n.badge === "alerts" ? "bg-[#dc2626] text-white" : "bg-accent text-[#1f1300]")}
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
      <div className="px-5 py-4 border-t border-white/10 text-[11px] text-nav-faint leading-relaxed">
        Hybrid OCR-VLM licence plate recognition<br />KL University capstone
      </div>
    </nav>
  );

  const initials = (user.full_name || user.username).split(" ").map((w) => w[0]).slice(0, 2).join("").toUpperCase();

  return (
    <div className="h-full flex">
      <aside className="hidden lg:block w-[248px] shrink-0">{sidebar}</aside>
      {open && (
        <div className="lg:hidden fixed inset-0 z-40">
          <div className="absolute inset-0 bg-black/50" onClick={() => setOpen(false)} />
          <aside className="absolute left-0 top-0 h-full w-[264px] shadow-xl" id="mobile-nav">{sidebar}</aside>
        </div>
      )}
      <div className="flex-1 min-w-0 flex flex-col">
        <header className="h-16 shrink-0 border-b border-line bg-surface sticky top-0 z-30 flex items-center gap-3 px-4 lg:px-8">
          <button ref={trigger} className="lg:hidden btn-subtle !px-2" onClick={() => setOpen(true)} aria-label="Open menu"
            aria-expanded={open} aria-controls="mobile-nav"><Menu size={18} aria-hidden /></button>
          <form onSubmit={search} className="flex-1 min-w-0 max-w-xl relative" role="search">
            <label htmlFor="global-search" className="sr-only">Search a plate or ask about the records</label>
            <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-faint" aria-hidden />
            <input id="global-search" className="input !pl-9 !py-2 !bg-raised !border-transparent focus:!bg-surface" value={query}
              onChange={(e) => setQuery(e.target.value)} placeholder="Search a plate, or ask a question" autoComplete="off" />
          </form>
          <div className="hidden md:block flex-1" />
          <span className={clsx("hidden md:inline-flex chip", ws === "open" ? "text-ok bg-t-ok border-ok/25" : "text-warn bg-t-warn border-warn/30")}
            title="Connection used for live events and alerts">
            <span className={clsx("h-1.5 w-1.5 rounded-full", ws === "open" ? "bg-ok" : "bg-warn")} aria-hidden />
            {ws === "open" ? "Live" : ws === "connecting" ? "Connecting" : "Offline, retrying"}
          </span>
          <button className="btn-subtle !px-2" onClick={() => setSound(!sound)} aria-pressed={sound}
            aria-label={sound ? "Turn alert sound off" : "Turn alert sound on"} title={sound ? "Alert sound on" : "Alert sound off"}>
            {sound ? <Volume2 size={18} aria-hidden /> : <VolumeX size={18} aria-hidden />}
          </button>
          <button className="btn-subtle !px-2" onClick={toggleTheme} aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            title={theme === "dark" ? "Light theme" : "Dark theme (night shift)"}>
            {theme === "dark" ? <Sun size={18} aria-hidden /> : <Moon size={18} aria-hidden />}
          </button>
          <div className="hidden sm:flex items-center gap-2.5 pl-3 ml-1 border-l border-line">
            <div className="h-9 w-9 rounded-full bg-brand text-brand-ink grid place-items-center text-sm font-bold" aria-hidden>{initials}</div>
            <div className="leading-tight hidden md:block">
              <div className="text-sm font-semibold max-w-[160px] truncate">{user.full_name || user.username}</div>
              <div className="text-xs text-muted capitalize">{user.role}</div>
            </div>
          </div>
          <button className="btn-subtle !px-2" onClick={logout} aria-label="Sign out" title="Sign out"><LogOut size={18} aria-hidden /></button>
        </header>
        <main className="flex-1 overflow-y-auto">
          <div className="max-w-[1440px] mx-auto px-4 lg:px-8 py-7">{children}</div>
        </main>
      </div>
    </div>
  );
}
