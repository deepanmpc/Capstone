import { useEffect, useRef, useState } from "react";
import { getTokens } from "./api";

type Handler = (msg: any) => void;

class Hub {
  ws: WebSocket | null = null;
  handlers = new Set<Handler>();
  statusHandlers = new Set<(s: Hub["status"]) => void>();
  status: "connecting" | "open" | "closed" = "closed";
  retry = 0;
  timer: number | undefined;
  ping: number | undefined;
  stopped = true;

  start() {
    this.stopped = false;
    if (this.ws && this.ws.readyState <= 1) return;
    const t = getTokens();
    if (!t) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    this.setStatus("connecting");
    const ws = new WebSocket(`${proto}://${location.host}/api/v1/stream?token=${encodeURIComponent(t.access_token)}`);
    this.ws = ws;
    ws.onopen = () => {
      this.retry = 0;
      this.setStatus("open");
      this.ping = window.setInterval(() => ws.readyState === 1 && ws.send("ping"), 20000);
    };
    ws.onmessage = (e) => {
      try { const m = JSON.parse(e.data); this.handlers.forEach((h) => h(m)); } catch { /* ignore */ }
    };
    ws.onclose = () => {
      window.clearInterval(this.ping);
      this.setStatus("closed");
      if (this.stopped) return;
      const delay = Math.min(10000, 500 * 2 ** this.retry++);
      this.timer = window.setTimeout(() => this.start(), delay);
    };
  }
  stop() {
    this.stopped = true;
    window.clearTimeout(this.timer);
    this.ws?.close();
  }
  setStatus(s: Hub["status"]) { this.status = s; this.statusHandlers.forEach((h) => h(s)); }
  on(h: Handler) { this.handlers.add(h); return () => { this.handlers.delete(h); }; }
}

export const hub = new Hub();

export function useWs(handler: Handler) {
  const ref = useRef(handler);
  ref.current = handler;
  useEffect(() => hub.on((m) => ref.current(m)), []);
}

export function useWsStatus() {
  const [s, setS] = useState(hub.status);
  useEffect(() => { hub.statusHandlers.add(setS); return () => { hub.statusHandlers.delete(setS); }; }, []);
  return s;
}
