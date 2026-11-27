"""Natural-language assistant (see lpr/assistant.py for the design rule: the model translates, the database answers)."""
from __future__ import annotations

import os
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import func

from api import audit
from api.routes.events import apply_filters
from api.security import Principal, require
from api.state import RT, event_to_dict
from lpr import assistant as A
from lpr import grammar
from store.models import CROP_DIR, Alert, Camera, Event, SessionLocal, WatchRule, now

router = APIRouter(prefix="/assistant", tags=["assistant"])
SCAN_CAP = 5000   # rows scanned when a time-of-day window has to be applied in Python


def _cameras(db) -> dict[str, str]:
    return {c.id: c.name for c in db.query(Camera).all() if c.kind != "upload"}


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _event_query(db, q: A.Query):
    state = None if q.state == "BH" else q.state
    qs = apply_filters(db.query(Event), q.plate, datetime.fromisoformat(q.start) if q.start else None,
                       datetime.fromisoformat(q.end) if q.end else None, q.camera, ",".join(q.status) or None, None,
                       q.direction, state)
    if q.state == "BH":
        qs = qs.filter(Event.plate_format == "bh")
    return qs


def _rows(db, q: A.Query, limit: int | None = None) -> tuple[list[Event], int, bool]:
    """Matching events, newest first. Returns (rows, total, truncated)."""
    qs = _event_query(db, q).order_by(Event.first_seen.desc())
    if q.hour_from is None and q.hour_to is None:
        total = qs.count()
        return qs.limit(limit or q.limit).all(), total, False
    scanned = qs.limit(SCAN_CAP).all()
    hits = [e for e in scanned if A.in_hour_window(_aware(e.first_seen), q)]
    return hits[: limit or q.limit], len(hits), len(scanned) == SCAN_CAP


def _when(e: Event) -> str:
    return _aware(e.first_seen).astimezone(A.IST).strftime("%d %b %Y, %H:%M")


def execute(db, q: A.Query) -> dict:
    """Run a validated query. The reply text is written only from the returned rows."""
    if q.intent == "alerts":
        aq = db.query(Alert)
        if q.list_type:
            aq = aq.filter(Alert.list_type == q.list_type)
        if q.plate:
            aq = aq.filter(Alert.plate.contains(q.plate))
        if q.start:
            aq = aq.filter(Alert.created_at >= datetime.fromisoformat(q.start))
        if q.end:
            aq = aq.filter(Alert.created_at <= datetime.fromisoformat(q.end))
        rows = aq.order_by(Alert.acknowledged_at.isnot(None), Alert.created_at.desc()).limit(q.limit).all()
        open_n = sum(1 for a in rows if a.acknowledged_at is None)
        items = [{"id": a.id, "event_id": a.event_id, "plate": a.plate, "plate_display": grammar.format_plate(a.plate),
                  "list_type": a.list_type, "note": a.note, "created_at": _aware(a.created_at).isoformat(),
                  "acknowledged": a.acknowledged_at is not None} for a in rows]
        answer = (f"{len(rows)} alert{'s' if len(rows) != 1 else ''} found, {open_n} not yet acknowledged." if rows
                  else "No alerts match.")
        return {"kind": "alerts", "answer": answer, "items": items}

    if q.intent == "repeat_visits":
        if not q.start:
            q.start = (datetime.now(A.IST) - timedelta(days=7)).isoformat()
        rows, _, truncated = _rows(db, q, limit=SCAN_CAP)
        counts = Counter(e.plate for e in rows)
        last = {}
        for e in rows:
            last.setdefault(e.plate, e)
        hits = [(p, n) for p, n in counts.most_common() if n >= (q.min_visits or 3)][: q.limit]
        items = [{"plate": p, "plate_display": grammar.format_plate(p), "visits": n, "last_seen": _aware(last[p].first_seen).isoformat(),
                  "last_event_id": last[p].id} for p, n in hits]
        answer = (f"{len(hits)} vehicle{'s' if len(hits) != 1 else ''} came {q.min_visits} or more times. "
                  f"The most frequent is {grammar.format_plate(hits[0][0])} with {hits[0][1]} visits." if hits
                  else f"No vehicle came {q.min_visits} or more times in that period.")
        return {"kind": "repeat_visits", "answer": answer, "items": items, "truncated": truncated}

    if q.intent == "last_seen":
        exact = grammar.parse(q.plate or "").valid
        qs = db.query(Event).filter(Event.plate == q.plate) if exact else _event_query(db, q)
        e = qs.order_by(Event.first_seen.desc()).first()
        n = qs.count()
        if not e:
            return {"kind": "last_seen", "answer": f"{grammar.format_plate(q.plate or '')} has not been seen.", "items": []}
        answer = (f"{e.plate_display} was last seen on {_when(e)} IST at {e.camera.name if e.camera else e.camera_id}"
                  f"{', ' + e.direction if e.direction != 'unknown' else ''}. Seen {n} time{'s' if n != 1 else ''} in total.")
        if not exact:
            answer += " (partial plate: this is the most recent match.)"
        return {"kind": "last_seen", "answer": answer, "items": [event_to_dict(e)], "total": n}

    rows, total, truncated = _rows(db, q)
    if q.intent == "count":
        allrows, _, _ = _rows(db, q, limit=SCAN_CAP)
        by_status = Counter(e.status for e in allrows)
        by_dir = Counter(e.direction for e in allrows)
        answer = f"{total} pass{'es' if total != 1 else ''} match."
        if total:
            answer += f" {by_dir.get('entry', 0)} entering, {by_dir.get('exit', 0)} leaving; {by_status.get('review_pending', 0)} still need review."
        return {"kind": "count", "answer": answer, "total": total, "by_status": dict(by_status), "by_direction": dict(by_dir),
                "items": [event_to_dict(e) for e in rows[:10]], "truncated": truncated}

    items = [event_to_dict(e) for e in rows]
    if not total:
        answer = "No passes match."
    else:
        e = rows[0]
        answer = (f"{total} pass{'es' if total != 1 else ''} match{'' if total != 1 else 'es'}. The most recent is {e.plate_display} on {_when(e)} IST"
                  f" at {e.camera.name if e.camera else e.camera_id}.")
        if total > len(items):
            answer += f" Showing the latest {len(items)}."
    return {"kind": "search", "answer": answer, "total": total, "items": items, "truncated": truncated}


def _parse(text: str, db) -> tuple[A.Query, str, str | None]:
    cams = _cameras(db)
    cfg = RT.settings.assistant
    note = None
    if cfg.provider == "openai_compatible":
        try:
            return A.validate(A.parse_with_model(text, cams, cfg), cams), "model", None
        except Exception as e:  # unreachable model, bad JSON: fall back, and say so
            note = f"The assistant model could not be used ({type(e).__name__}); the offline parser answered instead."
    return A.validate(A.parse_rules(text, cams), cams), "rules", note


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)


@router.post("/ask")
async def ask(body: AskIn, p: Principal = Depends(require("viewer"))):
    t = time.perf_counter()

    def work():
        with SessionLocal() as db:
            q, parser, note = _parse(body.question, db)
            if q.intent == "monitor":
                preview = A.Query(**{**q.__dict__, "intent": "count", "start": (datetime.now(A.IST) - timedelta(days=7)).isoformat(), "end": None})
                res = execute(db, preview)
                rule_q = {k: v for k, v in q.as_dict().items() if k not in ("intent", "start", "end", "limit")}
                out = {"kind": "monitor", "answer": (f"I can raise an alert for every new pass matching this. In the last 7 days it would have "
                                                     f"matched {res['total']} pass{'es' if res['total'] != 1 else ''}. Save it to start watching."),
                       "rule": {"text": body.question.strip(), "query": rule_q}, "items": res["items"], "total": res["total"]}
                if not rule_q:
                    out["answer"] = "That would match every vehicle. Add a plate, state, direction, camera or time to watch for."
                    out["rule"] = None
            else:
                out = execute(db, q)
            audit.write(db, p.username, "assistant_ask", body.question[:120], {"parser": parser, "intent": q.intent})
            return {**out, "question": body.question, "parser": parser, "note": note, "query": q.as_dict(),
                    "understood": q.describe(), "ms": round((time.perf_counter() - t) * 1000, 1)}
    return await run_in_threadpool(work)


# ------------------------------------------------------------------------------------------ watch rules
def rule_matches(query: dict, e: Event) -> bool:
    q = A.validate(query, {e.camera_id: e.camera_id})
    if q.plate and q.plate not in e.plate:
        return False
    if q.state == "BH" and e.plate_format != "bh":
        return False
    if q.state and q.state != "BH" and e.state_code != q.state:
        return False
    if q.direction and e.direction != q.direction:
        return False
    if q.status and e.status not in q.status:
        return False
    if query.get("camera") and e.camera_id != query.get("camera"):
        return False
    return A.in_hour_window(_aware(e.first_seen), q)


def check_rules(db, e: Event) -> list[dict]:
    """Called for every new event; returns alert payloads for matching watch rules."""
    out = []
    for r in db.query(WatchRule).filter(WatchRule.active.is_(True)).all():
        if r.query and rule_matches(r.query, e):
            a = Alert(event_id=e.id, watch_id=None, plate=e.plate, list_type="rule", note=r.text, camera_id=e.camera_id)
            r.hits += 1
            db.add(a)
            db.commit()
            out.append({"id": a.id, "event_id": e.id, "plate": e.plate, "plate_display": e.plate_display, "list_type": "rule",
                        "note": r.text, "camera_id": e.camera_id, "camera_name": e.camera.name if e.camera else e.camera_id,
                        "created_at": a.created_at.isoformat()})
    return out


class RuleIn(BaseModel):
    text: str = Field(min_length=3, max_length=300)
    query: dict


def _rule(r: WatchRule) -> dict:
    return {"id": r.id, "text": r.text, "query": r.query, "understood": A.validate(r.query, {}).describe()[1:] or ["every vehicle"],
            "hits": r.hits, "active": r.active, "created_by": r.created_by, "created_at": _aware(r.created_at).isoformat()}


@router.get("/rules")
def rules(p: Principal = Depends(require("viewer"))):
    with SessionLocal() as db:
        return [_rule(r) for r in db.query(WatchRule).filter(WatchRule.active.is_(True)).order_by(WatchRule.created_at.desc()).all()]


@router.post("/rules")
def add_rule(body: RuleIn, p: Principal = Depends(require("operator"))):
    with SessionLocal() as db:
        q = A.validate(body.query, _cameras(db))
        clean = {k: v for k, v in q.as_dict().items() if k not in ("intent", "start", "end", "limit")}
        if body.query.get("camera") and q.camera:
            clean["camera"] = q.camera
        if not clean:
            raise HTTPException(422, "A watch rule needs at least one condition (plate, state, direction, status, camera or time)")
        r = WatchRule(text=body.text.strip(), query=clean, created_by=p.username)
        db.add(r)
        db.commit()
        audit.write(db, p.username, "watch_rule_add", str(r.id), {"text": r.text[:120]})
        return _rule(r)


@router.delete("/rules/{rid}")
def delete_rule(rid: int, p: Principal = Depends(require("operator"))):
    with SessionLocal() as db:
        r = db.get(WatchRule, rid)
        if not r:
            raise HTTPException(404, "Rule not found")
        r.active = False
        db.commit()
        audit.write(db, p.username, "watch_rule_remove", str(rid))
        return {"ok": True}


# ------------------------------------------------------------------------------------------ visual questions
class ImageQ(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    event_id: str | None = None
    sample: str | None = None


@router.post("/ask-image")
async def ask_about_image(body: ImageQ, p: Principal = Depends(require("operator"))):
    cfg = RT.settings.assistant
    if cfg.provider != "openai_compatible":
        raise HTTPException(409, "No vision-language model is connected. Set one up in Settings, Assistant.")
    if body.event_id:
        with SessionLocal() as db:
            e = db.get(Event, body.event_id)
            if not e:
                raise HTTPException(404, "Event not found")
            if not e.crop_path or e.crop_purged_at:
                raise HTTPException(410, "The evidence crop for this event has been purged")
            data = open(os.path.join(CROP_DIR, e.crop_path), "rb").read()
            target = f"event {e.id}"
    elif body.sample:
        from api.routes.samples import PHOTO_DIR, _read_image, safe_path
        from lpr.pipeline import encode_jpeg
        data = encode_jpeg(_read_image(safe_path(PHOTO_DIR, body.sample)), 88, 1280)
        target = f"sample {os.path.basename(body.sample)}"
    else:
        raise HTTPException(422, "Give an event_id or a sample photo name")
    try:
        out = await run_in_threadpool(A.ask_image, body.question, data, cfg)
    except Exception as e:
        raise HTTPException(502, f"The vision-language model did not answer: {type(e).__name__}: {str(e)[:160]}")
    with SessionLocal() as db:
        audit.write(db, p.username, "assistant_ask_image", target, {"question": body.question[:120]})
    return {**out, "question": body.question}


@router.get("/status")
def status(p: Principal = Depends(require("viewer"))):
    cfg = RT.settings.assistant
    return {"provider": cfg.provider, "model": cfg.model if cfg.provider == "openai_compatible" else None,
            "base_url": cfg.base_url if cfg.provider == "openai_compatible" else None,
            "visual_questions": cfg.provider == "openai_compatible"}


@router.post("/test")
async def test_model(p: Principal = Depends(require("admin"))):
    """Round-trip the configured model with a fixed question, to check the connection from Settings."""
    cfg = RT.settings.assistant
    if cfg.provider != "openai_compatible":
        return {"ok": True, "parser": "rules", "detail": "Offline parser selected; no model to test."}
    t = time.perf_counter()
    try:
        raw = await run_in_threadpool(A.parse_with_model, "How many vehicles from Kerala entered today?", {}, cfg)
        q = A.validate(raw, {})
        return {"ok": True, "parser": "model", "understood": q.describe(), "latency_ms": round((time.perf_counter() - t) * 1000, 1)}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}", "latency_ms": round((time.perf_counter() - t) * 1000, 1)}
