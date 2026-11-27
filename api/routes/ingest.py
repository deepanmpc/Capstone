"""Ingestion: single-image recognition with full trace, video jobs, live streams (RTSP/file/simulator), demo seed."""
from __future__ import annotations

import base64
import os
import random
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from api import audit
from api.security import Principal, require
from api.state import (RT, _b64, jsonable, draw_overlay, ensure_camera, new_job, persist_event, run_job, single_image_event)
from lpr import synth
from lpr.pipeline import iter_video, video_info
from store.models import UPLOAD_DIR, Camera, Event, SessionLocal, WatchEntry, now

router = APIRouter(tags=["ingest"])
MAX_IMAGE = 15 * 1024 * 1024
MAX_VIDEO = 500 * 1024 * 1024
STATUS_COLORS = {"accepted_fast": (80, 200, 120), "fallback_resolved": (255, 170, 60), "review_pending": (60, 180, 255)}


def _decode(data: bytes) -> np.ndarray:
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(415, "Unsupported or corrupt image")
    h, w = img.shape[:2]
    if max(h, w) > 2200:
        f = 2200 / max(h, w)
        img = cv2.resize(img, (int(w * f), int(h * f)), interpolation=cv2.INTER_AREA)
    return img


def _recognize(img: np.ndarray, camera_id: str, mode: str, store: bool, user: str, ground_truth: str | None = None) -> dict:
    res = RT.pipeline.recognize_image(img, mode=mode)
    out = {"found": res["found"], "total_ms": round(res["total_ms"], 1), "detect_ms": round(res["detect_ms"], 1),
           "candidates": res["candidates"], "versions": res["versions"], "ground_truth": ground_truth, "event": None}
    boxes = []
    if res["found"]:
        r = res["reading"]
        out["best"] = res["best"]
        for c in res["candidates"][1:]:
            boxes.append((c["box"], "", (150, 150, 150)))
        boxes.append((r.det.box, r.display or r.text or "?", STATUS_COLORS.get(r.status, (255, 255, 255))))
        out["images"] = {
            "crop": _b64(r.prep.crop), "rectified": _b64(r.prep.rectified), "enhanced": _b64(r.prep.enhanced),
            "rows": [_b64(x) for x in r.prep.rows],
        }
        if store and r.text:
            out["event"] = persist_event(single_image_event(res), camera_id, latency_ms=res["total_ms"],
                                         trace_extra={"candidates": res["candidates"], "ground_truth": ground_truth})
    out.setdefault("images", {})["frame"] = _b64(draw_overlay(img, boxes), 1100)
    RT.observe("image_total", res["total_ms"])
    return jsonable(out)


@router.post("/recognize")
async def recognize(file: UploadFile = File(...), camera_id: str = Form("upload"),
                    mode: str = Form("hybrid", pattern="^(hybrid|ocr_only|vlm_only)$"), store: bool = Form(True),
                    p: Principal = Depends(require("operator"))):
    data = await file.read()
    if len(data) > MAX_IMAGE:
        raise HTTPException(413, "Image larger than 15 MB")
    img = _decode(data)
    out = await run_in_threadpool(_recognize, img, camera_id, mode, store, p.username)
    with SessionLocal() as db:
        audit.write(db, p.username, "recognize_image", file.filename or "", {"stored": bool(out.get("event"))})
    return out


@router.post("/recognize/sample")
async def recognize_sample(condition: str = Query("day"), mode: str = Query("hybrid", pattern="^(hybrid|ocr_only|vlm_only)$"),
                           store: bool = Query(False), seed: int | None = None, p: Principal = Depends(require("operator"))):
    if condition not in synth.CONDITIONS:
        raise HTTPException(422, f"condition must be one of {synth.CONDITIONS}")
    s = synth.make_sample(condition, rng=random.Random(seed))
    out = await run_in_threadpool(_recognize, s.image, "upload", mode, store, p.username, s.plate)
    out["condition"] = condition
    return out


# ------------------------------------------------------------------------------------------ video jobs
@router.post("/jobs/video")
async def upload_video(file: UploadFile = File(...), camera_id: str = Form("upload"),
                       mode: str = Form("hybrid", pattern="^(hybrid|ocr_only|vlm_only)$"),
                       target_fps: float = Form(6.0), p: Principal = Depends(require("operator"))):
    ext = os.path.splitext(file.filename or "")[1].lower() or ".mp4"
    if ext not in (".mp4", ".avi", ".mov", ".mkv", ".webm"):
        raise HTTPException(415, "Use MP4/AVI/MOV/MKV/WEBM")
    path = os.path.join(UPLOAD_DIR, f"{uuid.uuid4()}{ext}")
    size = 0
    with open(path, "wb") as f:
        while chunk := await file.read(1 << 20):
            size += len(chunk)
            if size > MAX_VIDEO:
                f.close(); os.remove(path)
                raise HTTPException(413, "Video larger than 500 MB")
            f.write(chunk)
    info = video_info(path)
    if not info["frames"]:
        os.remove(path)
        raise HTTPException(415, "Could not decode video")
    job = new_job("video", filename=file.filename, camera_id=camera_id, info=info, user=p.username, mode=mode)
    run_job(job, lambda j: _process_file(j, path, camera_id, mode, target_fps))
    with SessionLocal() as db:
        audit.write(db, p.username, "upload_video", file.filename or "", {"job": job["id"]})
    return job


def _process_file(job: dict, path: str, camera_id: str, mode: str, fps: float) -> None:
    started = now()
    total = max(1, job["info"]["frames"])
    cam_line = _camera_line(camera_id)

    def on_event(ev):
        persist_event(ev, camera_id, started + timedelta(seconds=ev["first_ts"]), started + timedelta(seconds=ev["last_ts"]),
                      job_id=job["id"], trace_extra={"track_id": ev["track_id"]})
        job["events"] += 1

    def on_frame(idx, frame, vis):
        job["progress"] = round(idx / total, 3)
        if idx % 3 == 0:
            _broadcast_frame(job["id"], frame, vis, cam_line, kind="job")

    def on_progress(st):
        job["stats"] = st
        RT.broadcast({"type": "job", "job": job})

    stats = RT.pipeline.process_video(iter_video(path, fps), on_event, on_progress, mode, cam_line, on_frame=on_frame,
                                      should_stop=lambda: job.get("cancel", False))
    job["stats"] = stats
    if job.get("cancel"):
        job["status"] = "cancelled"
    try:
        os.remove(path)   # REQ-D-06: keep only plate crops, not full video
    except OSError:
        pass


@router.get("/jobs")
def list_jobs(p: Principal = Depends(require("viewer"))):
    return sorted(RT.jobs.values(), key=lambda j: j["created_at"], reverse=True)[:50]


@router.get("/jobs/{job_id}")
def get_job(job_id: str, p: Principal = Depends(require("viewer"))):
    if job_id not in RT.jobs:
        raise HTTPException(404, "Job not found")
    return RT.jobs[job_id]


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, p: Principal = Depends(require("operator"))):
    if job_id not in RT.jobs:
        raise HTTPException(404, "Job not found")
    RT.jobs[job_id]["cancel"] = True
    return RT.jobs[job_id]


# ------------------------------------------------------------------------------------------ live streams
STREAMS: dict[str, dict] = {}


def _camera_line(camera_id: str) -> float:
    with SessionLocal() as db:
        c = db.get(Camera, camera_id)
        return c.line_frac if c else 0.55


def _broadcast_frame(source_id: str, frame: np.ndarray, vis: list, line_frac: float, kind: str = "camera") -> None:
    if not RT.clients:
        return
    boxes = [(v["box"], f"#{v['track']} {v['text']}".strip(), STATUS_COLORS.get(v["status"], (220, 220, 220))) for v in vis]
    img = draw_overlay(frame, boxes, line_frac)
    RT.broadcast({"type": "frame", "kind": kind, "source": source_id, "jpeg": _b64(img, 720), "ts": time.time()})


def _sim_frames(stop: threading.Event, rng: random.Random):
    """Endless synthetic gate traffic: passes separated by empty frames; repeat visitors and watchlist hits."""
    pool = [synth.random_plate(rng) for _ in range(25)]
    t0, idx = time.time(), 0
    weights = {"day": 0.45, "night": 0.2, "blur": 0.1, "oblique": 0.12, "two_row": 0.08, "dirty": 0.05}
    while not stop.is_set():
        with SessionLocal() as db:
            watch = [w.plate for w in db.query(WatchEntry).filter(WatchEntry.active.is_(True)).all()]
        roll = rng.random()
        plate = (rng.choice(watch) if watch and roll < 0.08 else rng.choice(pool) if roll < 0.45 else synth.random_plate(rng))
        cond = rng.choices(list(weights), list(weights.values()))[0]
        frames, _ = synth.make_pass(cond, n_frames=9, plate=plate, rng=rng)
        empty = synth._background(rng, 960, 540)
        for f in frames + [empty] * 8:
            if stop.is_set():
                return
            t = time.time()
            yield idx, t - t0, f
            idx += 1
            dt = time.time() - t
            if dt < 0.12:
                time.sleep(0.12 - dt)


def _capture_frames(source: str, stop: threading.Event, st: dict, target_fps: float = 8.0):
    """RTSP / file reader with exponential back-off reconnect (REQ-Q-07: reconnect <= 10 s)."""
    backoff, idx, t0 = 0.5, 0, time.time()
    while not stop.is_set():
        cap = cv2.VideoCapture(source)
        if not cap.isOpened():
            st["error"] = f"cannot open source, retrying in {backoff:.0f}s"
            time.sleep(backoff)
            backoff = min(10.0, backoff * 2)
            continue
        st["error"] = None
        backoff = 0.5
        fps = cap.get(cv2.CAP_PROP_FPS) or 25
        step = max(1, int(round(fps / target_fps)))
        n = 0
        while not stop.is_set():
            ok, frame = cap.read()
            if not ok:
                break
            n += 1
            if n % step:
                continue
            yield idx, time.time() - t0, frame
            idx += 1
        cap.release()
        if os.path.isfile(source):
            time.sleep(1.0)  # loop recorded file


def _clip_frames(source: str, stop: threading.Event, st: dict, target_fps: float = 8.0):
    """Recorded clips played like a live camera.

    `source` is one video file or a folder of clips (played in order, looping). Frames are taken at
    wall-clock pace: when processing falls behind, the frames in between are dropped, exactly as a
    live camera adapter drops frames under back-pressure (report C1). Clips therefore play at real
    speed instead of slowing down to the speed of the CPU.
    """
    from api.routes.samples import VIDEO_EXT
    idx, t0 = 0, time.time()
    while not stop.is_set():
        if os.path.isdir(source):
            clips = sorted(os.path.join(source, f) for f in os.listdir(source) if f.lower().endswith(VIDEO_EXT))
        else:
            clips = [source] if os.path.isfile(source) else []
        if not clips:
            st["error"] = "No video clips found. Put MP4/WebM files in samples/videos (see samples/README.md)."
            time.sleep(3.0)
            continue
        st["error"] = None
        for clip in clips:
            if stop.is_set():
                return
            cap = cv2.VideoCapture(clip)
            if not cap.isOpened():
                st["error"] = f"cannot open {os.path.basename(clip)}"
                continue
            st["clip"] = os.path.basename(clip)
            fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
            start, pos, last_emit = time.time(), 0, -1.0
            while not stop.is_set():
                want = int((time.time() - start) * fps)      # frame that a live camera would be showing now
                while pos < want:                             # drop frames we are too slow for
                    if not cap.grab():
                        break
                    pos += 1
                ok, frame = cap.read()
                if not ok:
                    break
                pos += 1
                ts = pos / fps
                if ts - last_emit < 1.0 / target_fps:
                    time.sleep(max(0.0, (last_emit + 1.0 / target_fps) - (time.time() - start)))
                    continue
                last_emit = ts
                yield idx, time.time() - t0, frame
                idx += 1
            cap.release()
            # a short gap between clips so one vehicle's track ends before the next clip starts
            for _ in range(8):
                if stop.is_set():
                    return
                time.sleep(0.05)


def start_stream(camera_id: str, user: str) -> dict:
    with SessionLocal() as db:
        cam = db.get(Camera, camera_id)
        if not cam:
            raise HTTPException(404, "Camera not found")
        kind, source, line = cam.kind, cam.source, cam.line_frac
    if camera_id in STREAMS and STREAMS[camera_id]["running"]:
        return _stream_public(camera_id)
    stop = threading.Event()
    st = {"camera_id": camera_id, "running": True, "started_at": now().isoformat(), "frames": 0, "events": 0,
          "error": None, "stop": stop, "kind": kind, "fps": 0.0}
    STREAMS[camera_id] = st
    started_wall = now()
    t_start = time.time()

    def on_event(ev):
        persist_event(ev, camera_id, started_wall + timedelta(seconds=ev["first_ts"]),
                      started_wall + timedelta(seconds=ev["last_ts"]), trace_extra={"track_id": ev["track_id"]})
        st["events"] += 1

    def on_frame(idx, frame, vis):
        st["frames"] += 1
        st["fps"] = round(st["frames"] / max(1e-3, time.time() - t_start), 2)
        _broadcast_frame(camera_id, frame, vis, line)

    def target():
        try:
            if kind == "simulator":
                gen = _sim_frames(stop, random.Random())
            elif kind in ("folder", "file"):
                gen = _clip_frames(_resolve_source(source), stop, st)
            else:
                gen = _capture_frames(source, stop, st)
            RT.pipeline.process_video(gen, on_event, None, "hybrid", line, on_frame=on_frame, should_stop=stop.is_set)
        except Exception as e:  # pragma: no cover
            st["error"] = str(e)
        st["running"] = False
        RT.broadcast({"type": "stream", "stream": _stream_public(camera_id)})

    threading.Thread(target=target, daemon=True).start()
    RT.broadcast({"type": "stream", "stream": _stream_public(camera_id)})
    return _stream_public(camera_id)


def _resolve_source(source: str) -> str:
    """Relative paths in camera sources are resolved against the project root (e.g. samples/videos)."""
    from api.routes.samples import ROOT, SAMPLES_DIR
    if os.path.isabs(source):
        return source
    norm = source.replace("\\", "/").strip("/")
    if norm == "samples" or norm.startswith("samples/"):      # honour LPR_SAMPLES_DIR
        return os.path.join(SAMPLES_DIR, norm[len("samples"):].lstrip("/"))
    return os.path.join(ROOT, source)


def _stream_public(cid: str) -> dict:
    st = STREAMS.get(cid)
    if not st:
        return {"camera_id": cid, "running": False}
    return {k: v for k, v in st.items() if k != "stop"}


@router.post("/cameras/{camera_id}/start")
def camera_start(camera_id: str, p: Principal = Depends(require("operator"))):
    out = start_stream(camera_id, p.username)
    with SessionLocal() as db:
        audit.write(db, p.username, "stream_start", camera_id)
    return out


@router.post("/cameras/{camera_id}/stop")
def camera_stop(camera_id: str, p: Principal = Depends(require("operator"))):
    st = STREAMS.get(camera_id)
    if st:
        st["stop"].set()
        st["running"] = False
    with SessionLocal() as db:
        audit.write(db, p.username, "stream_stop", camera_id)
    return _stream_public(camera_id)


@router.get("/streams")
def streams(p: Principal = Depends(require("viewer"))):
    return [_stream_public(c) for c in STREAMS]


# ------------------------------------------------------------------------------------------ demo data
class SeedIn(BaseModel):
    n: int = 120
    days: int = 14


@router.post("/admin/seed-demo")
def seed_demo(body: SeedIn, p: Principal = Depends(require("admin"))):
    n = max(10, min(body.n, 600))
    job = new_job("seed", n=n, user=p.username)
    ensure_camera("gate-2", "Demo exit: synthetic plates", "simulator", "Generated scenes, not a real camera", "simulator")

    def work(j):
        rng = random.Random()
        pool = [synth.random_plate(rng) for _ in range(max(8, n // 5))]
        weights = {"day": 0.5, "night": 0.2, "blur": 0.08, "oblique": 0.12, "two_row": 0.06, "dirty": 0.04}
        base = datetime.now(timezone.utc)
        for i in range(n):
            if j.get("cancel"):
                j["status"] = "cancelled"
                return
            cond = rng.choices(list(weights), list(weights.values()))[0]
            plate = rng.choice(pool) if rng.random() < 0.55 else synth.random_plate(rng)
            s = synth.make_sample(cond, plate=plate, rng=rng)
            res = RT.pipeline.recognize_image(s.image)
            if res["found"] and res["reading"].text:
                day = rng.randint(0, body.days - 1)
                hour = rng.choices(range(24), [1, 1, 1, 1, 1, 2, 4, 8, 12, 10, 6, 5, 6, 6, 5, 5, 7, 11, 12, 8, 5, 3, 2, 1])[0]
                ts = (base - timedelta(days=day)).replace(hour=hour, minute=rng.randint(0, 59), second=rng.randint(0, 59))
                if cond == "night":
                    ts = ts.replace(hour=rng.choice([19, 20, 21, 22, 23, 0, 1, 5]))
                ts = min(ts, base)
                ev = single_image_event(res)
                ev["direction"] = rng.choice(["entry", "exit"])
                cam = "gate-1" if ev["direction"] == "entry" else "gate-2"
                persist_event(ev, cam, ts, ts + timedelta(seconds=rng.randint(2, 6)), job_id="demo-seed",
                              trace_extra={"ground_truth": s.plate, "condition": cond, "synthetic": True})
                j["events"] += 1
            j["progress"] = round((i + 1) / n, 3)
            if i % 5 == 0:
                RT.broadcast({"type": "job", "job": j})

    run_job(job, work)
    with SessionLocal() as db:
        audit.write(db, p.username, "seed_demo", "", {"n": n})
    return job


@router.delete("/admin/demo-data")
def purge_demo(p: Principal = Depends(require("admin"))):
    with SessionLocal() as db:
        ids = [e.id for e in db.query(Event).filter(Event.job_id == "demo-seed").all()]
        for e in db.query(Event).filter(Event.id.in_(ids)).all():
            db.delete(e)
        db.commit()
        audit.write(db, p.username, "purge_demo", "", {"n": len(ids)})
    return {"deleted": len(ids)}
