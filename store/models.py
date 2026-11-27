"""C9 Event Store - schema plate_event v1.0 (report §4.5).  SQLite for the pilot, PostgreSQL-ready."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, create_engine,
                        event)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

DATA_DIR = os.environ.get("LPR_DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(__file__)), "data"))
os.makedirs(DATA_DIR, exist_ok=True)
DB_URL = os.environ.get("LPR_DB_URL", f"sqlite:///{os.path.join(DATA_DIR, 'lpr.db')}")
CROP_DIR = os.path.join(DATA_DIR, "crops")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
os.makedirs(CROP_DIR, exist_ok=True)
os.makedirs(UPLOAD_DIR, exist_ok=True)


def now() -> datetime:
    return datetime.now(timezone.utc)


def uid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    full_name: Mapped[str] = mapped_column(String(128), default="")
    password_hash: Mapped[str] = mapped_column(String(256))
    role: Mapped[str] = mapped_column(String(16))  # admin | operator | viewer
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Camera(Base):
    __tablename__ = "cameras"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    location: Mapped[str] = mapped_column(String(128), default="")
    source: Mapped[str] = mapped_column(String(512), default="")   # rtsp://... | file path | simulator
    kind: Mapped[str] = mapped_column(String(16), default="rtsp")   # rtsp | file | simulator | upload
    line_frac: Mapped[float] = mapped_column(Float, default=0.55)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Event(Base):
    __tablename__ = "events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    plate: Mapped[str] = mapped_column(String(16))            # normalised, e.g. KL07AB1234
    plate_display: Mapped[str] = mapped_column(String(24))
    plate_format: Mapped[str] = mapped_column(String(12))     # standard | delhi | bh | invalid
    state_code: Mapped[str | None] = mapped_column(String(4), nullable=True)
    valid: Mapped[bool] = mapped_column(Boolean, default=True)
    confidence: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(24))           # accepted_fast | fallback_resolved | review_pending | operator_corrected
    source: Mapped[str] = mapped_column(String(16))           # ocr | vlm | ensemble | fused | operator
    route_reason: Mapped[str] = mapped_column(String(16), default="accept")
    camera_id: Mapped[str] = mapped_column(String(32), ForeignKey("cameras.id"))
    direction: Mapped[str] = mapped_column(String(8), default="unknown")
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    crop_path: Mapped[str | None] = mapped_column(String(256), nullable=True)
    crop_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    crop_purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    n_readings: Mapped[int] = mapped_column(Integer, default=1)
    corrections: Mapped[list] = mapped_column(JSON, default=list)
    fusion: Mapped[dict] = mapped_column(JSON, default=dict)
    trace: Mapped[dict] = mapped_column(JSON, default=dict)
    pipeline_version: Mapped[str] = mapped_column(String(16))
    model_versions: Mapped[dict] = mapped_column(JSON, default=dict)
    thresholds: Mapped[dict] = mapped_column(JSON, default=dict)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0)
    job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

    readings: Mapped[list["Reading"]] = relationship(back_populates="event", cascade="all, delete-orphan")
    reviews: Mapped[list["Review"]] = relationship(back_populates="event", cascade="all, delete-orphan")
    camera: Mapped[Camera] = relationship()

    __table_args__ = (
        Index("ix_events_plate_seen", "plate", "first_seen"),
        Index("ix_events_camera_seen", "camera_id", "first_seen"),
        Index("ix_events_status", "status"),
    )


class Reading(Base):
    __tablename__ = "readings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), ForeignKey("events.id", ondelete="CASCADE"))
    frame_idx: Mapped[int] = mapped_column(Integer, default=0)
    ocr_raw: Mapped[str] = mapped_column(String(64), default="")
    ocr_text: Mapped[str] = mapped_column(String(32), default="")
    ocr_conf: Mapped[float] = mapped_column(Float, default=0.0)
    corrected: Mapped[str] = mapped_column(String(32), default="")
    valid: Mapped[bool] = mapped_column(Boolean, default=False)
    route: Mapped[str] = mapped_column(String(12), default="fast")
    route_reason: Mapped[str] = mapped_column(String(16), default="accept")
    fallback_text: Mapped[str | None] = mapped_column(String(32), nullable=True)
    fallback_conf: Mapped[float | None] = mapped_column(Float, nullable=True)
    final_text: Mapped[str] = mapped_column(String(32), default="")
    final_conf: Mapped[float] = mapped_column(Float, default=0.0)
    source: Mapped[str] = mapped_column(String(16), default="ocr")
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0)
    event: Mapped[Event] = relationship(back_populates="readings")


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), ForeignKey("events.id", ondelete="CASCADE"))
    username: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(16))     # confirm | correct | reject
    old_value: Mapped[str] = mapped_column(String(32))
    new_value: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    event: Mapped[Event] = relationship(back_populates="reviews")


class WatchEntry(Base):
    __tablename__ = "watchlist"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plate: Mapped[str] = mapped_column(String(16), index=True)
    list_type: Mapped[str] = mapped_column(String(8))    # deny | watch | allow
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), ForeignKey("events.id", ondelete="CASCADE"))
    watch_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    plate: Mapped[str] = mapped_column(String(16))
    list_type: Mapped[str] = mapped_column(String(8))
    note: Mapped[str] = mapped_column(Text, default="")
    camera_id: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    acknowledged_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WatchRule(Base):
    """A standing natural-language monitoring request, e.g. "alert me when a Delhi vehicle enters after 10 pm"."""
    __tablename__ = "watch_rules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    query: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    hits: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    username: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(48))
    target: Mapped[str] = mapped_column(String(128), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class EvalRun(Base):
    __tablename__ = "eval_runs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    dataset: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(16), default="running")
    result: Mapped[dict] = mapped_column(JSON, default=dict)


engine = create_engine(DB_URL, connect_args={"check_same_thread": False} if DB_URL.startswith("sqlite") else {})


if DB_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_conn, _):  # pragma: no cover
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)
