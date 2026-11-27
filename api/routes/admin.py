"""Watchlist + alerts, cameras, users, settings, audit log, retention (UC-05..07, UC-13/14, REQ-F-17)."""
from __future__ import annotations

import os
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from api import audit
from api.security import Principal, hash_password, require
from api.state import RT, TRACE_DIR
from lpr import grammar
from lpr.config import Settings
from lpr.detect import get_detector
from lpr.ocr import available_engines, get_engine
from store.models import CROP_DIR, Alert, AuditLog, Camera, Event, SessionLocal, User, WatchEntry, now

router = APIRouter(tags=["admin"])


# ------------------------------------------------------------------------------------------ watchlist
class WatchIn(BaseModel):
    plate: str = Field(min_length=4, max_length=20)
    list_type: str = Field(pattern="^(deny|watch|allow)$")
    note: str = Field("", max_length=300)


def _w(w: WatchEntry) -> dict:
    return {"id": w.id, "plate": w.plate, "plate_display": grammar.format_plate(w.plate), "list_type": w.list_type,
            "note": w.note, "created_by": w.created_by, "active": w.active, "created_at": w.created_at.isoformat()}


@router.get("/watchlist")
def get_watchlist(p: Principal = Depends(require("operator"))):
    with SessionLocal() as db:
        items = db.query(WatchEntry).filter(WatchEntry.active.is_(True)).order_by(WatchEntry.created_at.desc()).all()
        out = []
        for w in items:
            d = _w(w)
            last = db.query(Event).filter(Event.plate == w.plate).order_by(Event.first_seen.desc()).first()
            d["last_seen"] = last.first_seen.isoformat() if last else None
            d["sightings"] = db.query(Event).filter(Event.plate == w.plate).count()
            out.append(d)
        return out


@router.post("/watchlist")
def add_watch(body: WatchIn, p: Principal = Depends(require("admin"))):
    plate = grammar.normalise(body.plate)
    with SessionLocal() as db:
        if db.query(WatchEntry).filter_by(plate=plate, active=True).first():
            raise HTTPException(409, "Plate already on the watchlist")
        w = WatchEntry(plate=plate, list_type=body.list_type, note=body.note, created_by=p.username)
        db.add(w)
        db.commit()
        audit.write(db, p.username, "watchlist_add", plate, {"list": body.list_type})
        return _w(w)


@router.delete("/watchlist/{wid}")
def remove_watch(wid: int, p: Principal = Depends(require("admin"))):
    with SessionLocal() as db:
        w = db.get(WatchEntry, wid)
        if not w:
            raise HTTPException(404, "Not found")
        w.active = False
        db.commit()
        audit.write(db, p.username, "watchlist_remove", w.plate)
        return {"ok": True}


@router.get("/alerts")
def list_alerts(unacked: bool = False, limit: int = Query(100, le=500), p: Principal = Depends(require("viewer"))):
    with SessionLocal() as db:
        q = db.query(Alert)
        if unacked:
            q = q.filter(Alert.acknowledged_at.is_(None))
        rows = q.order_by(Alert.created_at.desc()).limit(limit).all()
        cams = {c.id: c.name for c in db.query(Camera).all()}
        return [{"id": a.id, "event_id": a.event_id, "plate": a.plate, "plate_display": grammar.format_plate(a.plate),
                 "list_type": a.list_type, "note": a.note, "camera_id": a.camera_id, "camera_name": cams.get(a.camera_id, a.camera_id),
                 "created_at": a.created_at.isoformat(), "acknowledged_by": a.acknowledged_by,
                 "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None} for a in rows]


@router.post("/alerts/{aid}/ack")
def ack_alert(aid: int, p: Principal = Depends(require("operator"))):
    with SessionLocal() as db:
        a = db.get(Alert, aid)
        if not a:
            raise HTTPException(404, "Not found")
        a.acknowledged_by, a.acknowledged_at = p.username, now()
        db.commit()
        audit.write(db, p.username, "alert_ack", str(aid), {"plate": a.plate})
    RT.broadcast({"type": "alert_ack", "id": aid})
    return {"ok": True}


# ------------------------------------------------------------------------------------------ cameras
class CameraIn(BaseModel):
    id: str = Field(pattern="^[a-z0-9-]{2,32}$")
    name: str = Field(min_length=2, max_length=128)
    location: str = Field("", max_length=128)
    kind: str = Field("rtsp", pattern="^(rtsp|file|folder|simulator|upload)$")
    source: str = Field("", max_length=512)
    line_frac: float = Field(0.55, ge=0.05, le=0.95)
    enabled: bool = True


def _cam(c: Camera) -> dict:
    from api.routes.ingest import STREAMS
    src = c.source
    if "@" in src:   # never echo RTSP credentials back (REQ-S-03)
        scheme, rest = src.split("://", 1) if "://" in src else ("", src)
        src = f"{scheme}://***@{rest.split('@', 1)[1]}"
    st = STREAMS.get(c.id, {})
    clips = None
    if c.kind in ("folder", "file"):
        from api.routes.ingest import _resolve_source
        from api.routes.samples import VIDEO_EXT
        path = _resolve_source(c.source)
        clips = (len([f for f in os.listdir(path) if f.lower().endswith(VIDEO_EXT)]) if os.path.isdir(path)
                 else int(os.path.isfile(path)))
    return {"clips": clips, "clip": st.get("clip"), "synthetic": c.kind == "simulator","id": c.id, "name": c.name, "location": c.location, "kind": c.kind, "source": src, "line_frac": c.line_frac,
            "enabled": c.enabled, "running": bool(st.get("running")), "fps": st.get("fps", 0), "stream_error": st.get("error"),
            "events_session": st.get("events", 0)}


@router.get("/cameras")
def list_cameras(p: Principal = Depends(require("viewer"))):
    with SessionLocal() as db:
        out = []
        for c in db.query(Camera).order_by(Camera.created_at).all():
            d = _cam(c)
            d["events_total"] = db.query(Event).filter(Event.camera_id == c.id).count()
            out.append(d)
        return out


@router.post("/cameras")
def upsert_camera(body: CameraIn, p: Principal = Depends(require("admin"))):
    with SessionLocal() as db:
        c = db.get(Camera, body.id)
        if c:
            for k, v in body.model_dump().items():
                if k == "source" and "***" in v:
                    continue
                setattr(c, k, v)
        else:
            c = Camera(**body.model_dump())
            db.add(c)
        db.commit()
        audit.write(db, p.username, "camera_upsert", body.id, {"kind": body.kind})
        return _cam(c)


@router.delete("/cameras/{cid}")
def delete_camera(cid: str, p: Principal = Depends(require("admin"))):
    with SessionLocal() as db:
        c = db.get(Camera, cid)
        if not c:
            raise HTTPException(404, "Not found")
        if db.query(Event).filter(Event.camera_id == cid).count():
            c.enabled = False
        else:
            db.delete(c)
        db.commit()
        audit.write(db, p.username, "camera_delete", cid)
        return {"ok": True}


# ------------------------------------------------------------------------------------------ users
class UserIn(BaseModel):
    username: str = Field(pattern="^[a-z0-9._-]{3,32}$")
    full_name: str = Field("", max_length=128)
    role: str = Field(pattern="^(admin|operator|viewer)$")
    password: str | None = Field(None, min_length=8, max_length=128)
    active: bool = True


@router.get("/users")
def list_users(p: Principal = Depends(require("admin"))):
    with SessionLocal() as db:
        return [{"username": u.username, "full_name": u.full_name, "role": u.role, "active": u.active,
                 "created_at": u.created_at.isoformat()} for u in db.query(User).order_by(User.id).all()]


@router.post("/users")
def upsert_user(body: UserIn, p: Principal = Depends(require("admin"))):
    with SessionLocal() as db:
        u = db.query(User).filter_by(username=body.username).first()
        if not u:
            if not body.password:
                raise HTTPException(422, "Password required for a new user")
            u = User(username=body.username, password_hash=hash_password(body.password), role=body.role)
            db.add(u)
        if u.username == p.username and (body.role != "admin" or not body.active):
            raise HTTPException(409, "You cannot demote or disable yourself")
        u.full_name, u.role, u.active = body.full_name, body.role, body.active
        if body.password:
            u.password_hash = hash_password(body.password)
        db.commit()
        audit.write(db, p.username, "user_upsert", body.username, {"role": body.role, "active": body.active})
        return {"ok": True}


# ------------------------------------------------------------------------------------------ settings & health
@router.get("/settings")
def get_settings(p: Principal = Depends(require("viewer"))):
    return RT.settings.as_dict()


@router.put("/settings")
def put_settings(body: dict, p: Principal = Depends(require("admin"))):
    s = Settings.from_dict(RT.settings.as_dict(redact=False))
    try:
        s.update(body)
    except (TypeError, ValueError) as e:
        raise HTTPException(422, f"Invalid setting: {e}")
    t = s.thresholds
    if not (0 < t.tau <= 1 and 0 < t.tau_v <= 1 and 0 < t.fusion_min_conf <= 1):
        raise HTTPException(422, "Thresholds must be in (0, 1]")
    if s.fallback.provider not in ("none", "local_ensemble", "openai_compatible"):
        raise HTTPException(422, "Unknown fallback provider")
    RT.update_settings(s)
    with SessionLocal() as db:
        audit.write(db, p.username, "settings_update", "", {k: v for k, v in body.items() if k != "fallback"}
                    | ({"fallback_provider": s.fallback.provider} if "fallback" in body else {}))
    RT.broadcast({"type": "settings"})
    return s.as_dict()


@router.post("/settings/fallback/test")
async def test_fallback(p: Principal = Depends(require("admin"))):
    from lpr import synth
    import random
    sample = synth.render_plate("KL07AB1234")

    def _run():
        import time
        t = time.perf_counter()
        try:
            r = RT.pipeline.fallback.read(sample)
            return {"ok": True, "text": r.text, "conf": round(r.conf, 3), "provider": r.provider, "model": r.model,
                    "conf_source": r.conf_source, "latency_ms": round(r.latency_ms, 1), "expected": "KL07AB1234"}
        except Exception as e:
            return {"ok": False, "error": str(e), "latency_ms": round((time.perf_counter() - t) * 1000, 1)}
    return await run_in_threadpool(_run)


@router.get("/system")
def system_info(p: Principal = Depends(require("viewer"))):
    from api.routes.ingest import STREAMS
    eng, det = get_engine(), get_detector()
    with SessionLocal() as db:
        n_events = db.query(Event).count()
    return {
        "versions": RT.pipeline.versions(), "ocr_engines_available": available_engines(), "ocr_engine": eng.name,
        "detector": det.name, "fallback": {"provider": RT.settings.fallback.provider, "label": RT.pipeline.fallback.label,
                                           "breaker": RT.pipeline.fallback.breaker.as_dict()},
        "streams": sum(1 for s in STREAMS.values() if s.get("running")), "events": n_events,
        "ws_clients": len(RT.clients), "uptime_s": round(__import__("time").time() - RT.started),
        "latency": {k: {"p50": round(float(sorted(v)[len(v) // 2]), 1), "p95": round(float(sorted(v)[int(len(v) * 0.95) - 1 if len(v) > 1 else 0]), 1), "n": len(v)}
                    for k, v in RT.latency.items() if v},
    }


# ------------------------------------------------------------------------------------------ audit & retention
@router.get("/audit")
def audit_log(limit: int = Query(200, le=1000), offset: int = 0, action: str | None = None,
              p: Principal = Depends(require("admin"))):
    with SessionLocal() as db:
        q = db.query(AuditLog)
        if action:
            q = q.filter(AuditLog.action == action)
        total = q.count()
        rows = q.order_by(AuditLog.id.desc()).offset(offset).limit(limit).all()
        return {"total": total, "items": [{"id": r.id, "ts": r.ts.isoformat(), "username": r.username, "action": r.action,
                                           "target": r.target, "detail": r.detail, "hash": r.hash[:16]} for r in rows]}


@router.get("/audit/verify")
def audit_verify(p: Principal = Depends(require("admin"))):
    with SessionLocal() as db:
        return audit.verify(db)


def run_retention(user: str = "scheduler") -> dict:
    """UC-14: purge crops after N days and events after M days."""
    s = RT.settings
    t = now()
    crops = events = 0
    with SessionLocal() as db:
        old_crops = db.query(Event).filter(Event.crop_purged_at.is_(None),
                                           Event.first_seen < t - timedelta(days=s.retention_crop_days)).all()
        for e in old_crops:
            if e.crop_path:
                path = os.path.join(CROP_DIR, e.crop_path)
                if os.path.exists(path) and not db.query(Event).filter(Event.crop_path == e.crop_path,
                                                                        Event.id != e.id, Event.crop_purged_at.is_(None)).count():
                    os.remove(path)
            for k in ("rectified", "enhanced"):
                tp = os.path.join(TRACE_DIR, f"{e.id}_{k}.jpg")
                if os.path.exists(tp):
                    os.remove(tp)
            e.crop_purged_at = t
            crops += 1
        old = db.query(Event).filter(Event.first_seen < t - timedelta(days=s.retention_event_days)).all()
        for e in old:
            db.delete(e)
            events += 1
        db.commit()
        audit.write(db, user, "retention_purge", "", {"crops": crops, "events": events})
    return {"crops_purged": crops, "events_purged": events}


@router.post("/admin/retention/run")
def retention_now(p: Principal = Depends(require("admin"))):
    return run_retention(p.username)
