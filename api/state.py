"""Shared runtime: settings, pipeline singleton, WebSocket hub, metrics, event persistence, background jobs."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import threading
import time
import traceback
import uuid
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone

import cv2
import numpy as np

from lpr.config import PIPELINE_VERSION, Settings
from lpr.pipeline import Pipeline, Reading, encode_jpeg
from store.models import (CROP_DIR, DATA_DIR, Alert, Camera, Event, Reading as ReadingRow, SessionLocal, Setting,
                          WatchEntry, now)

TRACE_DIR = os.path.join(DATA_DIR, "trace")
os.makedirs(TRACE_DIR, exist_ok=True)


# ------------------------------------------------------------------------------------------ settings
def load_settings() -> Settings:
    with SessionLocal() as db:
        row = db.get(Setting, "pipeline")
        return Settings.from_dict(row.value) if row else Settings()


def save_settings(s: Settings) -> None:
    with SessionLocal() as db:
        row = db.get(Setting, "pipeline")
        val = s.as_dict(redact=False)
        if row:
            row.value, row.updated_at = val, now()
        else:
            db.add(Setting(key="pipeline", value=val))
        db.commit()


def apply_env_overrides(s: Settings) -> None:
    """Environment variables set at launch (e.g. by run.sh) win over settings saved in the database."""
    env = os.environ
    if env.get("LPR_ASSISTANT_PROVIDER"):
        s.assistant.provider = env["LPR_ASSISTANT_PROVIDER"]
        s.assistant.base_url = env.get("LPR_ASSISTANT_URL", s.assistant.base_url)
        s.assistant.model = env.get("LPR_ASSISTANT_MODEL", s.assistant.model)
        s.assistant.api_key = env.get("LPR_ASSISTANT_KEY", s.assistant.api_key)
    if env.get("LPR_FALLBACK_PROVIDER"):
        s.fallback.provider = env["LPR_FALLBACK_PROVIDER"]
        s.fallback.base_url = env.get("LPR_VLM_URL", s.fallback.base_url)
        s.fallback.model = env.get("LPR_VLM_MODEL", s.fallback.model)
        s.fallback.api_key = env.get("LPR_VLM_KEY", s.fallback.api_key)


class Runtime:
    def __init__(self) -> None:
        self.settings = Settings()
        self.pipeline: Pipeline | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.clients: set = set()
        self.jobs: dict[str, dict] = {}
        self.sim: dict = {"running": False}
        self.metrics = Counter()
        self.latency = defaultdict(lambda: deque(maxlen=2000))
        self.started = time.time()
        self.lock = threading.Lock()

    def init(self) -> None:
        self.settings = load_settings()
        apply_env_overrides(self.settings)
        self.pipeline = Pipeline(self.settings)

    def update_settings(self, s: Settings) -> None:
        self.settings = s
        save_settings(s)
        if self.pipeline:
            self.pipeline.reconfigure(s)

    # -------------------------------------------------------------------------------------- websocket hub
    def broadcast(self, msg: dict) -> None:
        if not self.loop or not self.clients:
            return
        data = json.dumps(msg, default=str)

        async def _send() -> None:
            dead = []
            for ws in list(self.clients):
                try:
                    await ws.send_text(data)
                except Exception:
                    dead.append(ws)
            for ws in dead:
                self.clients.discard(ws)
        try:
            asyncio.run_coroutine_threadsafe(_send(), self.loop)
        except RuntimeError:
            pass

    # -------------------------------------------------------------------------------------- metrics
    def observe(self, name: str, ms: float) -> None:
        self.latency[name].append(ms)

    def prometheus(self) -> str:
        lines = []
        for k, v in sorted(self.metrics.items()):
            name, _, label = k.partition("|")
            lbl = "{" + label + "}" if label else ""
            lines.append(f"lpr_{name}_total{lbl} {v}")
        for k, vals in self.latency.items():
            if vals:
                arr = np.array(vals)
                for q in (0.5, 0.95, 0.99):
                    lines.append(f'lpr_{k}_ms{{quantile="{q}"}} {np.quantile(arr, q):.1f}')
                lines.append(f"lpr_{k}_ms_count {len(arr)}")
        if self.pipeline:
            b = self.pipeline.fallback.breaker
            lines.append(f'lpr_fallback_breaker_open {1 if b.state == "open" else 0}')
        lines.append(f"lpr_uptime_seconds {time.time() - self.started:.0f}")
        return "\n".join(lines) + "\n"


RT = Runtime()


# ------------------------------------------------------------------------------------------ persistence
def jsonable(o):
    """Convert numpy scalars / tuples inside nested structures to plain JSON types."""
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    return o


def _b64(img: np.ndarray, w: int | None = None) -> str:
    return base64.b64encode(encode_jpeg(img, 85, w)).decode()


def write_crop(img: np.ndarray) -> tuple[str, str]:
    data = encode_jpeg(img, 92)
    sha = hashlib.sha256(data).hexdigest()
    d = os.path.join(CROP_DIR, sha[:2])
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{sha}.jpg")
    if not os.path.exists(path):
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)   # atomic rename (report §4.5 consistency)
    return os.path.relpath(path, CROP_DIR), sha


def write_trace_images(event_id: str, r: Reading) -> dict:
    out = {}
    for name, img in (("rectified", r.prep.rectified), ("enhanced", r.prep.enhanced)):
        p = os.path.join(TRACE_DIR, f"{event_id}_{name}.jpg")
        with open(p, "wb") as f:
            f.write(encode_jpeg(img, 90))
        out[name] = True
    return out


def event_to_dict(e: Event, with_detail: bool = False) -> dict:
    d = {
        "id": e.id, "plate": e.plate, "plate_display": e.plate_display, "plate_format": e.plate_format,
        "state_code": e.state_code, "valid": e.valid, "confidence": round(e.confidence, 4), "status": e.status,
        "source": e.source, "route_reason": e.route_reason, "camera_id": e.camera_id,
        "camera_name": e.camera.name if e.camera else e.camera_id, "direction": e.direction,
        "first_seen": e.first_seen.replace(tzinfo=timezone.utc).isoformat() if e.first_seen.tzinfo is None else e.first_seen.isoformat(),
        "last_seen": (e.last_seen.replace(tzinfo=timezone.utc) if e.last_seen.tzinfo is None else e.last_seen).isoformat(),
        "n_readings": e.n_readings, "has_crop": bool(e.crop_path) and e.crop_purged_at is None,
        "crop_sha256": e.crop_sha256, "latency_ms": round(e.latency_ms or 0, 1), "corrections": e.corrections or [],
        "job_id": e.job_id,
    }
    if with_detail:
        d.update({
            "fusion": e.fusion, "trace": e.trace, "pipeline_version": e.pipeline_version,
            "model_versions": e.model_versions, "thresholds": e.thresholds,
            "crop_purged_at": e.crop_purged_at.isoformat() if e.crop_purged_at else None,
            "readings": [{
                "frame_idx": r.frame_idx, "ocr_raw": r.ocr_raw, "ocr_text": r.ocr_text, "ocr_conf": r.ocr_conf,
                "corrected": r.corrected, "valid": r.valid, "route": r.route, "route_reason": r.route_reason,
                "fallback_text": r.fallback_text, "fallback_conf": r.fallback_conf, "final_text": r.final_text,
                "final_conf": r.final_conf, "source": r.source, "latency_ms": r.latency_ms} for r in e.readings],
            "reviews": [{"username": rv.username, "action": rv.action, "old_value": rv.old_value,
                         "new_value": rv.new_value, "reason": rv.reason, "created_at": rv.created_at.isoformat()}
                        for rv in e.reviews],
            "has_trace_images": os.path.exists(os.path.join(TRACE_DIR, f"{e.id}_rectified.jpg")),
        })
    return d


def persist_event(ev: dict, camera_id: str, first_seen: datetime | None = None, last_seen: datetime | None = None,
                  job_id: str | None = None, latency_ms: float = 0.0, trace_extra: dict | None = None) -> dict:
    """Store one vehicle-pass event (from Pipeline._build_event or a single-image result)."""
    best: Reading = ev["best_reading"]
    readings: list[Reading] = ev["readings"]
    s = RT.settings
    first_seen = first_seen or now()
    last_seen = last_seen or first_seen
    crop_rel, sha = write_crop(best.prep.crop)
    with SessionLocal() as db:
        e = Event(
            plate=ev["plate"], plate_display=ev["display"], plate_format=ev["fmt"], state_code=ev.get("state"),
            valid=ev["valid"], confidence=float(ev["conf"]), status=ev["status"], source=ev["source"],
            route_reason=ev["route_reason"], camera_id=camera_id, direction=ev.get("direction", "unknown"),
            first_seen=first_seen, last_seen=last_seen, crop_path=crop_rel, crop_sha256=sha,
            n_readings=len(readings), corrections=jsonable(ev.get("corrections", [])), fusion=jsonable(ev.get("fusion", {})),
            trace=jsonable({"best": best.summary(), **(trace_extra or {})}), pipeline_version=PIPELINE_VERSION,
            model_versions=RT.pipeline.versions() if RT.pipeline else {},
            thresholds={**s.as_dict()["thresholds"], "fallback_provider": s.fallback.provider,
                        "strict_hsrp": s.strict_hsrp},
            latency_ms=latency_ms or ev.get("latency_ms") or best.timings.get("total_ms", 0.0), job_id=job_id,
        )
        for i, r in enumerate(readings):
            e.readings.append(ReadingRow(
                frame_idx=int(r.timings.get("frame", i)), ocr_raw=(r.ocr.raw or "")[:64], ocr_text=r.ocr.text[:32],
                ocr_conf=float(r.ocr.conf), corrected=r.parse.text[:32], valid=r.parse.valid, route=r.route.label,
                route_reason=r.route.reason, fallback_text=r.fallback.text if r.fallback else None,
                fallback_conf=float(r.fallback.conf) if r.fallback else None, final_text=r.text[:32],
                final_conf=float(r.conf), source=r.source,
                latency_ms=float(sum(v for k, v in r.timings.items() if k.endswith("_ms") and k != "total_ms"))))
        db.add(e)
        db.commit()
        write_trace_images(e.id, best)
        RT.metrics[f"events|status=\"{e.status}\""] += 1
        for r in readings:
            RT.metrics[f"readings|route=\"{r.route.reason}\""] += 1
            if r.route.fallback:
                RT.metrics["fallback_calls"] += 1
            RT.observe("fast_path", sum(v for k, v in r.timings.items() if k in ("prep_ms", "ocr_ms", "route_ms")))
            if "fallback_ms" in r.timings:
                RT.observe("fallback", r.timings["fallback_ms"])
        db.refresh(e)
        out = event_to_dict(e)
        out["thumb"] = _b64(best.prep.rectified, 240)
        # watchlist (REQ-F-17)
        hits = db.query(WatchEntry).filter(WatchEntry.active.is_(True), WatchEntry.plate == e.plate).all()
        alerts = []
        for w in hits:
            if w.list_type == "allow":
                continue
            a = Alert(event_id=e.id, watch_id=w.id, plate=e.plate, list_type=w.list_type, note=w.note, camera_id=camera_id)
            db.add(a)
            db.commit()
            alerts.append({"id": a.id, "event_id": e.id, "plate": e.plate, "plate_display": e.plate_display,
                           "list_type": w.list_type, "note": w.note, "camera_id": camera_id,
                           "camera_name": out["camera_name"], "created_at": a.created_at.isoformat()})
        out["watch"] = [w.list_type for w in hits]
        from api.routes.assistant import check_rules   # natural-language watch rules
        alerts += check_rules(db, e)
        if any(a["list_type"] == "rule" for a in alerts):
            out["watch"] = out["watch"] + ["rule"]
    RT.broadcast({"type": "event", "event": out})
    for a in alerts:
        RT.metrics["alerts"] += 1
        RT.broadcast({"type": "alert", "alert": a})
    return out


def single_image_event(result: dict) -> dict:
    from lpr import grammar
    r: Reading = result["reading"]
    p = grammar.parse(r.text)
    src_parse = r.fallback_parse if (r.source != "ocr" and r.fallback_parse) else r.parse
    return {
        "plate": r.text, "display": p.display, "fmt": p.fmt, "state": p.state, "valid": p.valid,
        "conf": r.conf, "status": r.status, "source": r.source, "route_reason": r.route.reason,
        "direction": "unknown", "best_reading": r, "readings": [r],
        "corrections": [f.as_dict() for f in src_parse.fixes], "fusion": {"n_used": 1, "n_total": 1},
    }


def draw_overlay(frame: np.ndarray, boxes: list[tuple], line_frac: float | None = None) -> np.ndarray:
    img = frame.copy()
    if line_frac:
        y = int(img.shape[0] * line_frac)
        cv2.line(img, (0, y), (img.shape[1], y), (0, 200, 255), 2)
    for box, label, color in boxes:
        x1, y1, x2, y2 = [int(v) for v in box]
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 3)
        if label:
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.7, 2)
            cv2.rectangle(img, (x1, y1 - th - 10), (x1 + tw + 8, y1), color, -1)
            cv2.putText(img, label, (x1 + 4, y1 - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (15, 15, 15), 2)
    return img


def new_job(kind: str, **meta) -> dict:
    jid = str(uuid.uuid4())
    job = {"id": jid, "kind": kind, "status": "queued", "progress": 0.0, "created_at": now().isoformat(),
           "events": 0, "message": "", **meta}
    RT.jobs[jid] = job
    return job


def run_job(job: dict, fn) -> None:
    def _target() -> None:
        job["status"] = "running"
        RT.broadcast({"type": "job", "job": job})
        try:
            fn(job)
            if job["status"] == "running":
                job["status"] = "done"
                job["progress"] = 1.0
        except Exception as e:  # pragma: no cover
            job["status"] = "failed"
            job["message"] = f"{e}"
            traceback.print_exc()
        job["finished_at"] = now().isoformat()
        RT.broadcast({"type": "job", "job": job})
    threading.Thread(target=_target, daemon=True).start()


def ensure_camera(cid: str, name: str, kind: str, location: str = "", source: str = "") -> None:
    with SessionLocal() as db:
        if not db.get(Camera, cid):
            db.add(Camera(id=cid, name=name, kind=kind, location=location, source=source))
            db.commit()


def ts_to_dt(base: datetime, seconds: float) -> datetime:
    return base + timedelta(seconds=seconds)
