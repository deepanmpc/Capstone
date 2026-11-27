"""One filter builder for every column of a pass record.

Used by Search passes (GET /events), the CSV export and the assistant, so a question in plain language and the
filter bar on Search passes always mean exactly the same thing.
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import datetime

from sqlalchemy import Integer, and_, cast, extract, func, or_

from lpr import grammar
from store.models import Event, Review

STATUSES = ("accepted_fast", "fallback_resolved", "review_pending", "operator_corrected")
SOURCES = ("ocr", "vlm", "ensemble", "fused", "operator")
REASONS = ("accept", "low_conf", "grammar", "disagree", "corrected")
FORMATS = ("standard", "delhi", "bh", "invalid")
DIRECTIONS = ("entry", "exit", "unknown")


@dataclass
class Filters:
    plate: str | None = None                 # full or partial, normalised
    start: datetime | None = None
    end: datetime | None = None
    cameras: list[str] = field(default_factory=list)
    statuses: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    directions: list[str] = field(default_factory=list)
    states: list[str] = field(default_factory=list)      # state codes; "BH" = Bharat series
    reasons: list[str] = field(default_factory=list)     # route reason of the winning reading
    formats: list[str] = field(default_factory=list)
    conf_min: float | None = None                         # 0..1
    conf_max: float | None = None
    valid: bool | None = None                             # valid Indian format or not
    readings_min: int | None = None                       # frames fused into the pass
    readings_max: int | None = None
    reviewed_by: str | None = None
    hour_from: int | None = None                          # IST time-of-day window, may wrap midnight
    hour_to: int | None = None

    def is_empty(self) -> bool:
        return all(getattr(self, f.name) in (None, [], "") for f in fields(self))


def _csv(v: str | None, allowed: tuple[str, ...] | None = None) -> list[str]:
    out = [x.strip() for x in (v or "").split(",") if x.strip()]
    return [x for x in out if x in allowed] if allowed else out


def from_params(plate=None, start=None, end=None, camera=None, status=None, source=None, direction=None, state=None,
                reason=None, fmt=None, conf_min=None, conf_max=None, valid=None, readings_min=None, readings_max=None,
                reviewed_by=None, hour_from=None, hour_to=None) -> Filters:
    """Query-string form: comma-separated lists, e.g. state=TN,MP&status=review_pending."""
    return Filters(plate=grammar.normalise(plate or "") or None, start=start, end=end, cameras=_csv(camera),
                   statuses=_csv(status, STATUSES), sources=_csv(source, SOURCES), directions=_csv(direction, DIRECTIONS),
                   states=[s.upper() for s in _csv(state)], reasons=_csv(reason, REASONS), formats=_csv(fmt, FORMATS),
                   conf_min=conf_min, conf_max=conf_max, valid=valid, readings_min=readings_min, readings_max=readings_max,
                   reviewed_by=(reviewed_by or "").strip() or None, hour_from=hour_from, hour_to=hour_to)


def _ist_hour(dialect: str):
    if dialect == "sqlite":   # timestamps are stored as UTC text; IST is UTC + 5:30
        return cast(func.strftime("%H", Event.first_seen, "+330 minutes"), Integer)
    return cast(extract("hour", func.timezone("Asia/Kolkata", Event.first_seen)), Integer)


def apply(q, f: Filters, dialect: str = "sqlite"):
    if f.plate:
        q = q.filter(Event.plate.contains(f.plate))
    if f.start:
        q = q.filter(Event.first_seen >= f.start)
    if f.end:
        q = q.filter(Event.first_seen < f.end)
    if f.cameras:
        q = q.filter(Event.camera_id.in_(f.cameras))
    if f.statuses:
        q = q.filter(Event.status.in_(f.statuses))
    if f.sources:
        q = q.filter(Event.source.in_(f.sources))
    if f.directions:
        q = q.filter(Event.direction.in_(f.directions))
    if f.states:
        codes = [c for c in f.states if c != "BH"]
        conds = [Event.state_code.in_(codes)] if codes else []
        if "BH" in f.states:
            conds.append(Event.plate_format == "bh")
        q = q.filter(or_(*conds))
    if f.reasons:
        q = q.filter(Event.route_reason.in_(f.reasons))
    if f.formats:
        q = q.filter(Event.plate_format.in_(f.formats))
    if f.conf_min is not None:
        q = q.filter(Event.confidence >= f.conf_min)
    if f.conf_max is not None:
        q = q.filter(Event.confidence < f.conf_max)
    if f.valid is not None:
        q = q.filter(Event.valid.is_(f.valid))
    if f.readings_min is not None:
        q = q.filter(Event.n_readings >= f.readings_min)
    if f.readings_max is not None:
        q = q.filter(Event.n_readings <= f.readings_max)
    if f.reviewed_by:
        q = q.filter(Event.reviews.any(Review.username == f.reviewed_by))
    if f.hour_from is not None or f.hour_to is not None:
        a = f.hour_from if f.hour_from is not None else 0
        b = f.hour_to if f.hour_to is not None else 24
        h = _ist_hour(dialect)
        q = q.filter(and_(h >= a, h < b) if a <= b else or_(h >= a, h < b))
    return q
