"""Events: search, detail, evidence crop (hash-verified), review queue, erasure (REQ-F-13..16, REQ-D-08)."""
from __future__ import annotations

import hashlib
import os
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_

from api import audit
from api.security import Principal, require
from api.state import RT, TRACE_DIR, event_to_dict
from lpr import grammar
from store.models import CROP_DIR, Alert, Event, Review, SessionLocal

router = APIRouter(tags=["events"])
STATUSES = {"accepted_fast", "fallback_resolved", "review_pending", "operator_corrected"}


def apply_filters(q, plate: str | None, start: datetime | None, end: datetime | None, camera: str | None,
                  status: str | None, source: str | None, direction: str | None = None, state: str | None = None):
    if plate:
        pn = grammar.normalise(plate)
        if pn:
            q = q.filter(Event.plate.contains(pn))
    if start:
        q = q.filter(Event.first_seen >= start)
    if end:
        q = q.filter(Event.first_seen <= end)
    if camera:
        q = q.filter(Event.camera_id == camera)
    if status:
        sts = [s for s in status.split(",") if s in STATUSES]
        if sts:
            q = q.filter(Event.status.in_(sts))
    if source:
        q = q.filter(Event.source == source)
    if direction:
        q = q.filter(Event.direction == direction)
    if state:
        q = q.filter(Event.state_code == state.upper())
    return q


@router.get("/events")
def search_events(plate: str | None = Query(None, max_length=20), start: datetime | None = Query(None, alias="from"),
                  end: datetime | None = Query(None, alias="to"), camera: str | None = None, status: str | None = None,
                  source: str | None = None, direction: str | None = None, state: str | None = None,
                  limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                  sort: str = Query("-first_seen", pattern="^-?(first_seen|confidence|plate)$"),
                  p: Principal = Depends(require("viewer"))):
    with SessionLocal() as db:
        q = apply_filters(db.query(Event), plate, start, end, camera, status, source, direction, state)
        total = q.count()
        col = getattr(Event, sort.lstrip("-"))
        q = q.order_by(col.desc() if sort.startswith("-") else col.asc())
        items = [event_to_dict(e) for e in q.offset(offset).limit(limit).all()]
        if plate:
            audit.write(db, p.username, "search", plate[:20], {"total": total})
        return {"total": total, "items": items, "limit": limit, "offset": offset}


@router.get("/events/{event_id}")
def get_event(event_id: str, p: Principal = Depends(require("viewer"))):
    with SessionLocal() as db:
        e = db.get(Event, event_id)
        if not e:
            raise HTTPException(404, "Event not found")
        d = event_to_dict(e, with_detail=True)
        # previous sightings of the same plate (context for the operator)
        prev = (db.query(Event).filter(Event.plate == e.plate, Event.id != e.id)
                .order_by(Event.first_seen.desc()).limit(10).all())
        d["history"] = [event_to_dict(x) for x in prev]
        d["history_count"] = db.query(func.count(Event.id)).filter(Event.plate == e.plate).scalar()
        return d


@router.get("/events/{event_id}/crop")
def get_crop(event_id: str, kind: str = Query("crop", pattern="^(crop|rectified|enhanced)$"),
             p: Principal = Depends(require("viewer"))):
    with SessionLocal() as db:
        e = db.get(Event, event_id)
        if not e:
            raise HTTPException(404, "Event not found")
        if e.crop_purged_at or not e.crop_path:
            raise HTTPException(410, f"Evidence purged on {e.crop_purged_at:%Y-%m-%d}" if e.crop_purged_at else "No evidence")
        if kind == "crop":
            path = os.path.join(CROP_DIR, e.crop_path)
            if not os.path.exists(path):
                raise HTTPException(410, "Evidence file missing")
            data = open(path, "rb").read()
            sha = hashlib.sha256(data).hexdigest()
            verified = sha == e.crop_sha256
            return Response(data, media_type="image/jpeg", headers={
                "X-Content-SHA256": sha, "X-Evidence-Verified": "true" if verified else "false",
                "Cache-Control": "private, max-age=300"})
        path = os.path.join(TRACE_DIR, f"{e.id}_{kind}.jpg")
        if not os.path.exists(path):
            raise HTTPException(404, "Trace image not available")
        return Response(open(path, "rb").read(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


class ReviewIn(BaseModel):
    action: str = Field(pattern="^(confirm|correct)$")
    plate: str | None = Field(None, max_length=20)
    reason: str = Field("", max_length=500)


@router.post("/events/{event_id}/review")
def review_event(event_id: str, body: ReviewIn, p: Principal = Depends(require("operator"))):
    with SessionLocal() as db:
        e = db.get(Event, event_id)
        if not e:
            raise HTTPException(404, "Event not found")
        if e.status == "operator_corrected":
            last = e.reviews[-1] if e.reviews else None
            raise HTTPException(409, f"Already reviewed by {last.username if last else 'another user'}")
        old = e.plate
        if body.action == "correct":
            if not body.plate:
                raise HTTPException(422, "plate is required for a correction")
            new = grammar.normalise(body.plate)
            parsed = grammar.parse(new)
            if not parsed.valid and not body.reason:
                raise HTTPException(422, f"'{new}' is not a valid Indian registration mark - give a reason to override")
        else:
            new = old
            parsed = grammar.parse(new)
        e.plate, e.plate_display, e.plate_format = new, parsed.display, parsed.fmt
        e.state_code, e.valid = parsed.state, parsed.valid
        e.status = "operator_corrected"
        if body.action == "correct" and new != old:
            e.source = "operator"
        e.reviews.append(Review(username=p.username, action=body.action, old_value=old, new_value=new, reason=body.reason))
        db.commit()
        audit.write(db, p.username, f"review_{body.action}", e.id, {"old": old, "new": new, "reason": body.reason})
        db.refresh(e)
        out = event_to_dict(e)
    RT.broadcast({"type": "review", "event": out})
    return out


def _erase(db, e: Event) -> None:
    """Delete one event, its readings, reviews and evidence files (crop only if no other event shares it)."""
    if e.crop_path:
        path = os.path.join(CROP_DIR, e.crop_path)
        others = db.query(Event).filter(Event.crop_path == e.crop_path, Event.id != e.id).count()
        if os.path.exists(path) and not others:
            os.remove(path)
    for k in ("rectified", "enhanced"):
        tp = os.path.join(TRACE_DIR, f"{e.id}_{k}.jpg")
        if os.path.exists(tp):
            os.remove(tp)
    db.query(Alert).filter(Alert.event_id == e.id).delete()
    db.delete(e)


@router.delete("/events/{event_id}", status_code=204)
def erase_event(event_id: str, reason: str = Query(..., min_length=3, max_length=300),
                p: Principal = Depends(require("admin"))):
    """REQ-D-08 erasure: removes event + crop; audit keeps no plate text."""
    with SessionLocal() as db:
        e = db.get(Event, event_id)
        if not e:
            raise HTTPException(404, "Event not found")
        _erase(db, e)
        db.commit()
        audit.write(db, p.username, "erase_event", event_id, {"reason": reason})
    RT.broadcast({"type": "deleted", "ids": [event_id]})
    return Response(status_code=204)


class BulkDeleteIn(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=3, max_length=300)


@router.post("/events/delete")
def erase_events(body: BulkDeleteIn, p: Principal = Depends(require("admin"))):
    """Delete several records at once (admin). Each deletion is audit-logged with the reason, without plate text."""
    deleted, missing = [], 0
    with SessionLocal() as db:
        for eid in dict.fromkeys(body.ids):
            e = db.get(Event, eid)
            if not e:
                missing += 1
                continue
            _erase(db, e)
            deleted.append(eid)
        db.commit()
        audit.write(db, p.username, "erase_events", f"{len(deleted)} events", {"reason": body.reason, "ids": deleted})
    if deleted:
        RT.broadcast({"type": "deleted", "ids": deleted})
    return {"deleted": len(deleted), "not_found": missing}


@router.get("/review-queue")
def review_queue(limit: int = Query(50, le=200), p: Principal = Depends(require("operator"))):
    with SessionLocal() as db:
        q = db.query(Event).filter(Event.status == "review_pending").order_by(Event.first_seen.asc())
        return {"total": q.count(), "items": [event_to_dict(e) for e in q.limit(limit).all()]}


@router.get("/plates/{plate}")
def plate_profile(plate: str, p: Principal = Depends(require("viewer"))):
    pn = grammar.normalise(plate)
    with SessionLocal() as db:
        q = db.query(Event).filter(Event.plate == pn).order_by(Event.first_seen.desc())
        items = [event_to_dict(e) for e in q.limit(200).all()]
        parsed = grammar.parse(pn)
        audit.write(db, p.username, "plate_profile", pn)
        return {"plate": pn, "parse": parsed.as_dict(), "count": q.count(), "events": items}
