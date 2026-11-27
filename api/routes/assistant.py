"""Natural-language assistant (see lpr/assistant.py for the design rule: the model translates, the database answers)."""
from __future__ import annotations

import os
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import func, or_

from api import audit
from api import filters as F
from api.security import Principal, require
from api.state import RT, event_to_dict
from lpr import assistant as A
from lpr import grammar
from store.models import CROP_DIR, Alert, Camera, Event, SessionLocal, WatchRule, engine, now

router = APIRouter(prefix="/assistant", tags=["assistant"])
STATS_CAP = 50000   # rows read for a breakdown; far above a single-lane gate's volume


def _cameras(db, include_upload: bool = True) -> dict[str, str]:
    return {c.id: c.name for c in db.query(Camera).all() if include_upload or c.kind != "upload"}


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def to_filters(q: A.Query) -> F.Filters:
    return F.Filters(plate=q.plate, start=datetime.fromisoformat(q.start) if q.start else None,
                     end=datetime.fromisoformat(q.end) if q.end else None, cameras=list(q.cameras), statuses=list(q.status),
                     sources=list(q.sources), directions=[q.direction] if q.direction else [], states=list(q.states),
                     reasons=list(q.reasons), formats=list(q.formats), conf_min=q.conf_min, conf_max=q.conf_max, valid=q.valid,
                     readings_min=q.readings_min, readings_max=q.readings_max, reviewed_by=q.reviewed_by,
                     hour_from=q.hour_from, hour_to=q.hour_to)


def _event_query(db, q: A.Query):
    return F.apply(db.query(Event), to_filters(q), engine.dialect.name)


def _when(e: Event) -> str:
    return _aware(e.first_seen).astimezone(A.IST).strftime("%d %b %Y, %H:%M")


def _plural(n: int, word: str, many: str | None = None) -> str:
    return f"{n} {word if n == 1 else (many or word + 's')}"


DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _group_key(e: Event, g: str, cams: dict[str, str]) -> tuple[str, str]:
    """(sort key, label) of one event for a breakdown column."""
    ist = _aware(e.first_seen).astimezone(A.IST)
    if g == "state":
        code = "BH" if e.plate_format == "bh" else (e.state_code or "?")
        return code, ("Bharat series (BH)" if code == "BH" else f"{grammar.STATES.get(code, 'Unknown')} ({code})" if code != "?" else "Unknown state")
    if g == "camera":
        return e.camera_id, cams.get(e.camera_id, e.camera_id)
    if g == "direction":
        return e.direction, e.direction.capitalize()
    if g == "status":
        return e.status, A.STATUS_NAMES.get(e.status, e.status).capitalize()
    if g == "source":
        return e.source, A.SOURCE_NAMES.get(e.source, e.source).capitalize()
    if g == "reason":
        return e.route_reason, A.REASON_NAMES.get(e.route_reason, e.route_reason).capitalize()
    if g == "format":
        return e.plate_format, {"bh": "Bharat series", "delhi": "Delhi", "standard": "Standard", "invalid": "Invalid"}.get(e.plate_format, e.plate_format)
    if g == "hour":
        return f"{ist.hour:02d}", f"{ist.hour:02d}:00 to {(ist.hour + 1) % 24:02d}:00"
    if g == "day":
        return ist.strftime("%Y-%m-%d"), ist.strftime("%a %d %b")
    if g == "weekday":
        return str(ist.weekday()), DAYS[ist.weekday()]
    return e.plate, e.plate_display


def stats(db, q: A.Query) -> dict:
    cams = _cameras(db)
    rows = _event_query(db, q).limit(STATS_CAP).all()
    g = q.group_by
    if not g:   # overall average confidence
        avg = sum(e.confidence for e in rows) / len(rows) if rows else 0
        return {"kind": "stats", "answer": (f"Average confidence is {avg:.0%} over {_plural(len(rows), 'pass', 'passes')}." if rows
                                            else "No passes match."), "groups": [], "total": len(rows)}
    buckets: dict[str, dict] = {}
    for e in rows:
        k, label = _group_key(e, g, cams)
        b = buckets.setdefault(k, {"key": k, "label": label, "count": 0, "conf_sum": 0.0, "review": 0, "plate": e.plate if g == "plate" else None})
        b["count"] += 1
        b["conf_sum"] += e.confidence
        b["review"] += e.status == "review_pending"
    groups = [{"key": b["key"], "label": b["label"], "count": b["count"], "avg_conf": round(b["conf_sum"] / b["count"], 4),
               "review": b["review"], "share": round(b["count"] / len(rows), 4), "plate": b["plate"]} for b in buckets.values()]
    by = "avg_conf" if q.metric == "avg_conf" else "count"
    ranked = sorted(groups, key=lambda x: (-x[by], x["key"]))
    chrono = g in ("hour", "day", "weekday")
    shown = sorted(groups, key=lambda x: x["key"]) if chrono else ranked[: q.limit if q.limit != 50 else 15]
    if not rows:
        return {"kind": "stats", "answer": "No passes match.", "groups": [], "group_by": g, "metric": q.metric, "total": 0}
    top = ranked[0]
    name = {"hour": "hour", "day": "day", "weekday": "day of the week", "plate": "vehicle", "status": "decision",
            "reason": "escalation reason"}.get(g, g)
    if by == "avg_conf":
        low = ranked[-1]
        answer = (f"Highest average confidence: {top['label']} at {top['avg_conf']:.0%}; lowest: {low['label']} at {low['avg_conf']:.0%}"
                  f" (over {_plural(len(rows), 'pass', 'passes')}).")
    else:
        answer = f"Most passes by {name}: {top['label']} with {top['count']} ({top['share']:.0%} of {len(rows)})."
        if len(ranked) > 1:
            answer += f" Next: {ranked[1]['label']} ({ranked[1]['count']})."
        if g == "hour":
            quiet = min(groups, key=lambda x: x["count"])
            answer = f"Busiest hour: {top['label']} IST with {top['count']} passes. Quietest with any traffic: {quiet['label']} ({quiet['count']})."
    return {"kind": "stats", "answer": answer, "groups": shown, "group_by": g, "metric": q.metric, "total": len(rows)}


def facts(db, q: A.Query) -> dict:
    """A compact, factual digest of the records matching q (default: the last 7 days)."""
    if not q.start and not q.end:
        q = A.Query(**{**q.__dict__, "start": (datetime.now(A.IST) - timedelta(days=7)).isoformat()})
    cams = _cameras(db)
    rows = _event_query(db, q).order_by(Event.first_seen.desc()).limit(STATS_CAP).all()
    n = len(rows)

    def top(g: str, k: int = 6) -> list[dict]:
        c: Counter = Counter()
        for e in rows:
            c[_group_key(e, g, cams)[1]] += 1
        return [{"value": v, "passes": m} for v, m in c.most_common(k)]
    hours = Counter(_aware(e.first_seen).astimezone(A.IST).hour for e in rows)
    plates = Counter(e.plate for e in rows)
    disp = {e.plate: e.plate_display for e in rows}
    alerts = db.query(Alert).filter(Alert.acknowledged_at.is_(None)).count()
    return {
        "window": {"from": q.start, "to": q.end or datetime.now(A.IST).isoformat()},
        "filters": q.describe(cams)[1:],
        "passes": n, "different_plates": len(plates),
        "average_confidence": round(sum(e.confidence for e in rows) / n, 3) if n else None,
        "needs_review": sum(e.status == "review_pending" for e in rows),
        "invalid_format": sum(not e.valid for e in rows),
        "open_alerts_all_time": alerts,
        "by_decision": top("status"), "by_direction": top("direction"), "by_state": top("state", 8), "by_camera": top("camera"),
        "by_source": top("source"), "by_escalation_reason": top("reason"),
        "busiest_hours_ist": [{"hour": f"{h:02d}:00", "passes": m} for h, m in hours.most_common(3)],
        "most_frequent_vehicles": [{"plate": disp[p], "passes": m} for p, m in plates.most_common(5) if m > 1],
        "lowest_confidence_passes": [{"plate": e.plate_display, "confidence": round(e.confidence, 3), "status": e.status}
                                     for e in sorted(rows, key=lambda e: e.confidence)[:3]],
        "latest_passes": [{"plate": e.plate_display, "time_ist": _when(e), "camera": cams.get(e.camera_id, e.camera_id),
                           "direction": e.direction, "decision": e.status, "source": e.source, "confidence": round(e.confidence, 3)}
                          for e in rows[:12]],
    }


def summary_text(f: dict) -> str:
    """Offline answer: the digest written out as plain sentences."""
    if not f["passes"]:
        return "No passes in that period."
    s = [f"{_plural(f['passes'], 'pass', 'passes')} from {f['different_plates']} different plates"
         f"{', average confidence ' + format(f['average_confidence'], '.0%') if f['average_confidence'] is not None else ''}."]
    s.append(f"{f['needs_review']} still need review; {f['invalid_format']} have an invalid format; "
             f"{f['open_alerts_all_time']} watchlist alerts are open.")
    if f["by_state"]:
        s.append("Most common states: " + ", ".join(f"{x['value']} ({x['passes']})" for x in f["by_state"][:3]) + ".")
    if f["busiest_hours_ist"]:
        s.append("Busiest hours (IST): " + ", ".join(f"{x['hour']} ({x['passes']})" for x in f["busiest_hours_ist"]) + ".")
    if f["most_frequent_vehicles"]:
        s.append("Most frequent vehicles: " + ", ".join(f"{x['plate']} ({x['passes']})" for x in f["most_frequent_vehicles"][:3]) + ".")
    return " ".join(s)


def execute(db, q: A.Query) -> dict:
    """Run a validated query. The reply text is written only from the returned rows."""
    if q.intent == "stats":
        return stats(db, q)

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
        answer = (f"{_plural(len(rows), 'alert')} found, {open_n} not yet acknowledged." if rows else "No alerts match.")
        return {"kind": "alerts", "answer": answer, "items": items}

    if q.intent == "repeat_visits":
        if not q.start:
            q.start = (datetime.now(A.IST) - timedelta(days=7)).isoformat()
        rows = _event_query(db, q).order_by(Event.first_seen.desc()).limit(STATS_CAP).all()
        counts = Counter(e.plate for e in rows)
        last = {}
        for e in rows:
            last.setdefault(e.plate, e)
        hits = [(p, n) for p, n in counts.most_common() if n >= (q.min_visits or 3)][: q.limit]
        items = [{"plate": p, "plate_display": grammar.format_plate(p), "visits": n, "last_seen": _aware(last[p].first_seen).isoformat(),
                  "last_event_id": last[p].id} for p, n in hits]
        answer = (f"{_plural(len(hits), 'vehicle')} came {q.min_visits} or more times. "
                  f"The most frequent is {grammar.format_plate(hits[0][0])} with {hits[0][1]} visits." if hits
                  else f"No vehicle came {q.min_visits} or more times in that period.")
        return {"kind": "repeat_visits", "answer": answer, "items": items}

    if q.intent == "last_seen":
        exact = grammar.parse(q.plate or "").valid
        qs = db.query(Event).filter(Event.plate == q.plate) if exact else _event_query(db, q)
        e = qs.order_by(Event.first_seen.desc()).first()
        n = qs.count()
        if not e:
            return {"kind": "last_seen", "answer": f"{grammar.format_plate(q.plate or '')} has not been seen.", "items": []}
        first = qs.order_by(Event.first_seen.asc()).first()
        cams = _cameras(db)
        answer = (f"{e.plate_display} was last seen on {_when(e)} IST at {cams.get(e.camera_id, e.camera_id)}"
                  f"{', ' + e.direction if e.direction != 'unknown' else ''}. Seen {_plural(n, 'time')} in total"
                  f"{', first on ' + _when(first) + ' IST' if n > 1 else ''}.")
        if not exact:
            answer += " (Partial plate: this is the most recent match.)"
        return {"kind": "last_seen", "answer": answer, "items": [event_to_dict(x) for x in qs.order_by(Event.first_seen.desc()).limit(10)], "total": n}

    qs = _event_query(db, q)
    total = qs.count()
    rows = qs.order_by(Event.first_seen.desc()).limit(q.limit).all()
    if q.intent == "count":
        sub = _event_query(db, q).limit(STATS_CAP).all()
        by_status = Counter(e.status for e in sub)
        by_dir = Counter(e.direction for e in sub)
        answer = f"{_plural(total, 'pass', 'passes')} match."
        if total:
            answer += f" {by_dir.get('entry', 0)} entering, {by_dir.get('exit', 0)} leaving; {by_status.get('review_pending', 0)} still need review."
        return {"kind": "count", "answer": answer, "total": total, "by_status": dict(by_status), "by_direction": dict(by_dir),
                "items": [event_to_dict(e) for e in rows[:10]]}

    items = [event_to_dict(e) for e in rows]
    if not total:
        answer = "No passes match."
    else:
        e = rows[0]
        cams = _cameras(db)
        answer = (f"{_plural(total, 'pass', 'passes')} match. The most recent is {e.plate_display} on {_when(e)} IST"
                  f" at {cams.get(e.camera_id, e.camera_id)}.")
        if total > len(items):
            answer += f" Showing the latest {len(items)}."
    return {"kind": "search", "answer": answer, "total": total, "items": items}


def _parse(text: str, db) -> tuple[A.Query, str, str | None]:
    cams = _cameras(db)
    cfg = RT.settings.assistant
    note = None
    rule_raw = A.parse_rules(text, cams)
    if cfg.provider == "openai_compatible":
        try:
            model_raw = A.parse_with_model(text, cams, cfg)
            return A.validate(A.ground(model_raw, rule_raw, text, cams), cams), "model", None
        except Exception as e:  # unreachable model, bad JSON: fall back, and say so
            note = f"The assistant model could not be used ({type(e).__name__}); the offline parser answered instead."
    return A.validate(rule_raw, cams), "rules", note


def _is_open_question(text: str) -> bool:
    t = text.strip().lower()
    return t.endswith("?") or bool(re.match(r"(what|which|why|how|is|are|was|were|did|do|does|can|could|who|tell me|explain)\b", t))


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
                open_question = (RT.settings.assistant.provider == "openai_compatible" and q.intent == "search"
                                 and to_filters(q).is_empty() and _is_open_question(body.question))
                if q.intent == "summary" or open_question:
                    q.intent = "summary"
                    f = facts(db, q)
                    answer, answered_by = summary_text(f), "facts"
                    if RT.settings.assistant.provider == "openai_compatible":
                        try:
                            answer, answered_by = A.answer_from_facts(body.question, f, RT.settings.assistant), "model"
                        except Exception as e:
                            note = (note + " " if note else "") + f"The model could not write the answer ({type(e).__name__}); here are the facts."
                    out = {"kind": "summary", "answer": answer, "answered_by": answered_by, "facts": f, "items": []}
                else:
                    out = execute(db, q)
            audit.write(db, p.username, "assistant_ask", body.question[:120], {"parser": parser, "intent": q.intent})
            return {**out, "question": body.question, "parser": parser, "note": note, "query": q.as_dict(),
                    "understood": q.describe(_cameras(db)), "ms": round((time.perf_counter() - t) * 1000, 1)}
    return await run_in_threadpool(work)


@router.post("/parse")
async def parse_to_filters(body: AskIn, p: Principal = Depends(require("viewer"))):
    """Turn a description into Search passes filters (same parser and grounding as Ask the records)."""
    def work():
        with SessionLocal() as db:
            q, parser, note = _parse(body.question, db)
            cams = _cameras(db)
        f = to_filters(q)
        params = {"plate": f.plate, "from": f.start.isoformat() if f.start else None, "to": f.end.isoformat() if f.end else None,
                  "camera": ",".join(f.cameras), "status": ",".join(f.statuses), "source": ",".join(f.sources),
                  "direction": ",".join(f.directions), "state": ",".join(f.states), "reason": ",".join(f.reasons),
                  "format": ",".join(f.formats), "conf_min": f.conf_min, "conf_max": f.conf_max,
                  "valid": None if f.valid is None else str(f.valid).lower(), "readings_min": f.readings_min,
                  "readings_max": f.readings_max, "reviewed_by": f.reviewed_by, "hour_from": f.hour_from, "hour_to": f.hour_to}
        return {"params": {k: v for k, v in params.items() if v not in (None, "")}, "understood": q.describe(cams)[1:],
                "intent": q.intent, "parser": parser, "note": note}
    return await run_in_threadpool(work)


# ------------------------------------------------------------------------------------------ watch rules
def rule_matches(db, query: dict, e: Event) -> bool:
    """A rule matches exactly what the same question returns as a search (shared SQL filter)."""
    q = A.validate(query, _cameras(db))
    if query.get("camera") and not q.cameras:      # rules saved by earlier versions
        q.cameras = [query["camera"]]
    return F.apply(db.query(Event).filter(Event.id == e.id), to_filters(q), engine.dialect.name).count() > 0


def check_rules(db, e: Event) -> list[dict]:
    """Called for every new event; returns alert payloads for matching watch rules."""
    out = []
    for r in db.query(WatchRule).filter(WatchRule.active.is_(True)).all():
        if r.query and rule_matches(db, r.query, e):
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
