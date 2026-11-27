import { createContext, lazy, ReactNode, Suspense, useCallback, useContext, useEffect, useRef, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import EventDrawer from "./components/EventDrawer";
import { Plate, Spinner, ToastProvider, useToast } from "./components/ui";
import { api, getTokens, onAuthLost, setTokens, User } from "./lib/api";
import { hub, useWs } from "./lib/ws";
import Login from "./pages/Login";

const Overview = lazy(() => import("./pages/Overview"));
const Live = lazy(() => import("./pages/Live"));
const Recognize = lazy(() => import("./pages/Recognize"));
const Ask = lazy(() => import("./pages/Ask"));
const Events = lazy(() => import("./pages/Events"));
const Review = lazy(() => import("./pages/Review"));
const Watchlist = lazy(() => import("./pages/Watchlist"));
const Reports = lazy(() => import("./pages/Reports"));
const Evaluation = lazy(() => import("./pages/Evaluation"));
const Settings = lazy(() => import("./pages/Settings"));
const Audit = lazy(() => import("./pages/Audit"));

interface AppCtx {
  user: User;
  logout: () => void;
  openEvent: (id: string) => void;
  counts: { review: number; alerts: number };
  refreshCounts: () => void;
  sound: boolean;
  setSound: (v: boolean) => void;
  can: (role: "viewer" | "operator" | "admin") => boolean;
}
const Ctx = createContext<AppCtx>(null as any);
export const useApp = () => useContext(Ctx);
const RANK = { viewer: 1, operator: 2, admin: 3 };

function beep() {
  try {
    const ac = new AudioContext();
    [0, 0.18].forEach((t) => {
      const o = ac.createOscillator(), g = ac.createGain();
      o.frequency.value = 880; o.type = "square"; g.gain.value = 0.06;
      o.connect(g); g.connect(ac.destination); o.start(ac.currentTime + t); o.stop(ac.currentTime + t + 0.12);
    });
  } catch { /* no audio */ }
}

function Shell({ user, onLogout }: { user: User; onLogout: () => void }) {
  const toast = useToast();
  const [eventId, setEventId] = useState<string | null>(null);
  const [counts, setCounts] = useState({ review: 0, alerts: 0 });
  const [sound, setSoundState] = useState(() => { try { return localStorage.getItem("lpr.sound") === "1"; } catch { return false; } });
  const soundRef = useRef(sound);
  soundRef.current = sound;
  const setSound = (v: boolean) => { setSoundState(v); try { localStorage.setItem("lpr.sound", v ? "1" : "0"); } catch { /* */ } };
  const can = useCallback((r: keyof typeof RANK) => RANK[user.role] >= RANK[r], [user.role]);

  const refreshCounts = useCallback(() => {
    api("/reports/summary?days=1").then((s) => setCounts({ review: s.review_pending, alerts: s.alerts_unacked })).catch(() => {});
  }, []);

  useEffect(() => { hub.start(); refreshCounts(); return () => hub.stop(); }, [refreshCounts]);

  useWs((m) => {
    if (m.type === "alert") {
      const a = m.alert;
      toast({
        tone: "bad", title: `${a.list_type === "deny" ? "Deny-list vehicle" : a.list_type === "rule" ? "Watch rule matched" : "Watch-list vehicle"} at ${a.camera_name}`,
        body: <div className="flex flex-col gap-2 mt-1"><Plate display={a.plate_display} size="md" /><span>{a.note || "No note"}</span>
          <button className="btn-ghost !py-1 self-start" onClick={() => setEventId(a.event_id)}>Open evidence</button></div>,
      });
      if (soundRef.current) beep();
      setCounts((c) => ({ ...c, alerts: c.alerts + 1 }));
    } else if (m.type === "event" && m.event.status === "review_pending") {
      setCounts((c) => ({ ...c, review: c.review + 1 }));
    } else if (m.type === "review" || m.type === "alert_ack") {
      refreshCounts();
    }
  });

  const ctx: AppCtx = { user, logout: onLogout, openEvent: setEventId, counts, refreshCounts, sound, setSound, can };
  const guard = (role: keyof typeof RANK, el: ReactNode) => (can(role) ? el : <Navigate to="/" replace />);
  return (
    <Ctx.Provider value={ctx}>
      <Layout>
        <Suspense fallback={<div className="grid place-items-center h-64"><Spinner size={22} /></div>}>
          <Routes>
            <Route path="/" element={<Overview />} />
            <Route path="/live" element={<Live />} />
            <Route path="/recognize" element={guard("operator", <Recognize />)} />
            <Route path="/ask" element={<Ask />} />
            <Route path="/events" element={<Events />} />
            <Route path="/review" element={guard("operator", <Review />)} />
            <Route path="/watchlist" element={guard("operator", <Watchlist />)} />
            <Route path="/reports" element={guard("operator", <Reports />)} />
            <Route path="/evaluation" element={<Evaluation />} />
            <Route path="/settings" element={guard("admin", <Settings />)} />
            <Route path="/audit" element={guard("admin", <Audit />)} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </Layout>
      <EventDrawer id={eventId} onClose={() => setEventId(null)} />
    </Ctx.Provider>
  );
}

export default function App() {
  const [user, setUser] = useState<User | null>(() => getTokens()?.user ?? null);
  const [checking, setChecking] = useState(!!getTokens());

  useEffect(() => {
    onAuthLost.cb = () => setUser(null);
    if (getTokens()) {
      api<User>("/auth/me").then(setUser).catch(() => setUser(null)).finally(() => setChecking(false));
    }
  }, []);

  const logout = () => { setTokens(null); hub.stop(); setUser(null); };

  return (
    <ToastProvider>
      <BrowserRouter>
        {checking ? <div className="h-full grid place-items-center"><Spinner size={24} /></div>
          : user ? <Shell user={user} onLogout={logout} /> : <Login onLogin={setUser} />}
      </BrowserRouter>
    </ToastProvider>
  );
}
