"""REQ-S-05: hash-chained audit log (each row stores sha256(prev_hash + canonical row))."""
from __future__ import annotations

import hashlib
import json
import threading

from sqlalchemy.orm import Session

from store.models import AuditLog, now

GENESIS = "0" * 64
_lock = threading.Lock()


def _digest(prev: str, ts: str, user: str, action: str, target: str, detail: dict) -> str:
    payload = json.dumps([prev, ts, user, action, target, detail], sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def write(db: Session, user: str, action: str, target: str = "", detail: dict | None = None) -> None:
    detail = detail or {}
    with _lock:
        last = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
        prev = last.hash if last else GENESIS
        ts = now()
        h = _digest(prev, ts.isoformat(), user, action, target, detail)
        db.add(AuditLog(ts=ts, username=user, action=action, target=target, detail=detail, prev_hash=prev, hash=h))
        db.commit()


def verify(db: Session) -> dict:
    prev = GENESIS
    n = 0
    for row in db.query(AuditLog).order_by(AuditLog.id).yield_per(500):
        ts = row.ts.isoformat() if row.ts.tzinfo else row.ts.replace(tzinfo=__import__("datetime").timezone.utc).isoformat()
        if row.prev_hash != prev or _digest(prev, ts, row.username, row.action, row.target, row.detail) != row.hash:
            return {"ok": False, "checked": n, "broken_at": row.id}
        prev = row.hash
        n += 1
    return {"ok": True, "checked": n, "head": prev}
