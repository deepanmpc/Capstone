"""Reports: dashboard summary, repeated-visit report (REQ-F-18), CSV export (REQ-F-20)."""
from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func

from api import audit
from api.routes.events import apply_filters
from api.security import Principal, require
from api.state import RT, event_to_dict
from lpr import grammar
from store.models import Alert, Event, Reading, SessionLocal, now

router = APIRouter(tags=["reports"])
IST = timezone(timedelta(hours=5, minutes=30))


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


@router.get("/reports/summary")
def summary(days: int = Query(14, ge=1, le=180), camera: str | None = None, p: Principal = Depends(require("viewer"))):
    t = now()
    since = t - timedelta(days=days)
    with SessionLocal() as db:
        q = db.query(Event).filter(Event.first_seen >= since)
        if camera:
            q = q.filter(Event.camera_id == camera)
        evs = q.all()
        today_start = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        n = len(evs)
        status = Counter(e.status for e in evs)
        source = Counter(e.source for e in evs)
        reasons = Counter(e.route_reason for e in evs)
        states = Counter(e.state_code or ("BH" if e.plate_format == "bh" else "?") for e in evs)
        direction = Counter(e.direction for e in evs)
        daily = defaultdict(Counter)
        hourly = [[0] * 24 for _ in range(7)]
        for e in evs:
            fs = _aware(e.first_seen).astimezone(IST)
            daily[fs.date().isoformat()][e.status] += 1
            hourly[fs.weekday()][fs.hour] += 1
        series = []
        for i in range(days - 1, -1, -1):
            d = (datetime.now(IST) - timedelta(days=i)).date().isoformat()
            series.append({"date": d, **{s: daily[d].get(s, 0) for s in ("accepted_fast", "fallback_resolved", "review_pending", "operator_corrected")}})
        reading_rows = (db.query(Reading.route, func.count(Reading.id)).join(Event)
                        .filter(Event.first_seen >= since).group_by(Reading.route).all())
        n_read = sum(c for _, c in reading_rows) or 1
        fb_reads = sum(c for r, c in reading_rows if r == "fallback")
        top = Counter(e.plate for e in evs).most_common(8)
        unacked = db.query(Alert).filter(Alert.acknowledged_at.is_(None)).count()
        pending_total = db.query(Event).filter(Event.status == "review_pending").count()
        recent = [event_to_dict(e) for e in sorted(evs, key=lambda e: _aware(e.first_seen), reverse=True)[:12]]
        conf = [e.confidence for e in evs]
        reviewed = status.get("operator_corrected", 0)
        return {
            "window_days": days, "events": n,
            # demo seeding and simulator cameras both render synthetic plates: the UI labels them as such
            "synthetic_events": sum(1 for e in evs if e.job_id == "demo-seed" or (e.camera and e.camera.kind == "simulator")),
            "events_today": sum(1 for e in evs if _aware(e.first_seen) >= today_start),
            "unique_plates": len({e.plate for e in evs}),
            "review_pending": pending_total, "alerts_unacked": unacked,
            "fallback_rate": round(100 * fb_reads / n_read, 1), "auto_accept_rate": round(100 * (status.get("accepted_fast", 0) + status.get("fallback_resolved", 0)) / n, 1) if n else 0,
            "mean_confidence": round(sum(conf) / len(conf), 3) if conf else 0,
            "reviewed": reviewed,
            "status": dict(status), "source": dict(source), "route_reasons": dict(reasons), "direction": dict(direction),
            "states": [{"code": k, "name": grammar.STATES.get(k, "Bharat series" if k == "BH" else "Unknown"), "count": v}
                       for k, v in states.most_common(12)],
            "series": series, "hourly": hourly,
            "top_plates": [{"plate": k, "plate_display": grammar.format_plate(k), "count": v} for k, v in top],
            "recent": recent,
            "latency": {k: {"p50": round(sorted(v)[len(v) // 2], 1), "p95": round(sorted(v)[max(0, int(len(v) * 0.95) - 1)], 1)}
                        for k, v in RT.latency.items() if v},
        }


@router.get("/reports/repeat-visits")
def repeat_visits(min_visits: int | None = Query(None, ge=2, le=1000), days: int | None = Query(None, ge=1, le=365),
                  p: Principal = Depends(require("operator"))):
    mv = min_visits or RT.settings.repeat_visit_threshold
    dd = days or RT.settings.repeat_visit_window_days
    since = now() - timedelta(days=dd)
    with SessionLocal() as db:
        rows = (db.query(Event.plate, func.count(Event.id), func.min(Event.first_seen), func.max(Event.first_seen),
                         func.avg(Event.confidence))
                .filter(Event.first_seen >= since).group_by(Event.plate).having(func.count(Event.id) >= mv)
                .order_by(func.count(Event.id).desc()).limit(500).all())
        out = []
        for plate, c, first, last, avgc in rows:
            cams = Counter(x[0] for x in db.query(Event.camera_id).filter(Event.plate == plate, Event.first_seen >= since).all())
            out.append({"plate": plate, "plate_display": grammar.format_plate(plate), "visits": c,
                        "first_seen": _aware(first).isoformat(), "last_seen": _aware(last).isoformat(),
                        "avg_confidence": round(avgc or 0, 3), "cameras": dict(cams)})
        audit.write(db, p.username, "report_repeat_visits", "", {"min_visits": mv, "days": dd})
        return {"min_visits": mv, "days": dd, "items": out}


@router.get("/export.csv")
def export_csv(plate: str | None = None, start: datetime | None = Query(None, alias="from"),
               end: datetime | None = Query(None, alias="to"), camera: str | None = None, status: str | None = None,
               p: Principal = Depends(require("admin"))):
    with SessionLocal() as db:
        q = apply_filters(db.query(Event), plate, start, end, camera, status, None)
        n = q.count()
        if n > 50000:
            raise HTTPException(413, f"{n} rows exceeds the 50,000 export cap - narrow the filters")
        rows = q.order_by(Event.first_seen.desc()).all()
        audit.write(db, p.username, "export_csv", "", {"rows": n, "plate": plate, "status": status, "camera": camera})
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\r\n")
        w.writerow(["event_id", "plate", "plate_display", "format", "state", "status", "source", "route_reason",
                    "confidence", "camera_id", "direction", "first_seen", "last_seen", "n_readings", "crop_sha256",
                    "pipeline_version"])
        for e in rows:
            w.writerow([e.id, e.plate, e.plate_display, e.plate_format, e.state_code or "", e.status, e.source,
                        e.route_reason, f"{e.confidence:.4f}", e.camera_id, e.direction, _aware(e.first_seen).isoformat(),
                        _aware(e.last_seen).isoformat(), e.n_readings, e.crop_sha256 or "", e.pipeline_version])
    fname = f"lpr-events-{datetime.now(IST):%Y%m%d-%H%M}.csv"
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{fname}"'})
