"""Sample library: real photos and videos placed in samples/ (see samples/README.md).

* samples/photos/*.jpg|png|webp  - test photos for the Recognition lab (single run or batch test)
* samples/videos/*.mp4|webm|...  - recorded gate clips; the "Entry gate (recorded clips)" camera plays them
* samples/manifest.csv           - optional: filename,plate,condition,source_url,author,licence
  When `plate` is filled in, results are compared against it (exact match + character accuracy).
"""
from __future__ import annotations

import csv
import os
import time
from datetime import timedelta

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from api import audit
from api.security import Principal, require
from api.state import RT, jsonable, new_job, persist_event, run_job
from lpr import grammar
from lpr.evaluate import char_accuracy
from lpr.pipeline import encode_jpeg, iter_video, video_info
from store.models import SessionLocal, now

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SAMPLES_DIR = os.environ.get("LPR_SAMPLES_DIR", os.path.join(ROOT, "samples"))
PHOTO_DIR = os.path.join(SAMPLES_DIR, "photos")
VIDEO_DIR = os.path.join(SAMPLES_DIR, "videos")
PHOTO_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
VIDEO_EXT = (".mp4", ".webm", ".mov", ".avi", ".mkv", ".ogv")

router = APIRouter(prefix="/samples", tags=["samples"])


def manifest() -> dict[str, dict]:
    """filename -> row from samples/manifest.csv (missing file = no ground truth, no attribution)."""
    path = os.path.join(SAMPLES_DIR, "manifest.csv")
    out: dict[str, dict] = {}
    if not os.path.exists(path):
        return out
    with open(path, newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            name = (row.get("filename") or "").strip()
            if name:
                row["plate"] = grammar.normalise(row.get("plate") or "")
                out[os.path.basename(name)] = row
    return out


def list_files(folder: str, exts: tuple[str, ...]) -> list[str]:
    if not os.path.isdir(folder):
        return []
    return sorted(f for f in os.listdir(folder) if f.lower().endswith(exts) and not f.startswith("."))


def safe_path(folder: str, name: str) -> str:
    """Resolve a library file name without allowing path traversal."""
    path = os.path.realpath(os.path.join(folder, os.path.basename(name)))
    if not path.startswith(os.path.realpath(folder) + os.sep) or not os.path.isfile(path):
        raise HTTPException(404, "File not found in the sample library")
    return path


def _meta(name: str, man: dict) -> dict:
    m = man.get(name, {})
    return {"name": name, "plate": m.get("plate") or None, "condition": (m.get("condition") or "").strip() or None,
            "source_url": (m.get("source_url") or "").strip() or None, "author": (m.get("author") or "").strip() or None,
            "licence": (m.get("licence") or m.get("license") or "").strip() or None}


@router.get("")
def library(p: Principal = Depends(require("viewer"))):
    man = manifest()
    photos = [_meta(n, man) | {"bytes": os.path.getsize(os.path.join(PHOTO_DIR, n))} for n in list_files(PHOTO_DIR, PHOTO_EXT)]
    videos = []
    for n in list_files(VIDEO_DIR, VIDEO_EXT):
        info = video_info(os.path.join(VIDEO_DIR, n))
        videos.append(_meta(n, man) | {"bytes": os.path.getsize(os.path.join(VIDEO_DIR, n)),
                                       "seconds": round(info["frames"] / info["fps"], 1) if info["fps"] else None,
                                       "width": info["width"], "height": info["height"]})
    return {"dir": SAMPLES_DIR, "photos": photos, "videos": videos,
            "labelled_photos": sum(1 for x in photos if x["plate"])}


def _read_image(path: str) -> np.ndarray:
    img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(415, "Could not decode image")
    h, w = img.shape[:2]
    if max(h, w) > 2200:
        f = 2200 / max(h, w)
        img = cv2.resize(img, (int(w * f), int(h * f)), interpolation=cv2.INTER_AREA)
    return img


class LabelIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    plate: str = Field("", max_length=20)
    condition: str = Field("", max_length=30)


@router.put("/label")
def set_label(body: LabelIn, p: Principal = Depends(require("operator"))):
    """Record the plate a person read on a library photo, so batch tests can be scored against it."""
    name = os.path.basename(body.name)
    if not any(os.path.isfile(os.path.join(d, name)) for d in (PHOTO_DIR, VIDEO_DIR)):
        raise HTTPException(404, "File not found in the sample library")
    plate = grammar.normalise(body.plate)
    rows = manifest()
    row = rows.get(name, {"filename": name, "source_url": "", "author": "", "licence": ""})
    row.update({"filename": name, "plate": plate, "condition": body.condition.strip()})
    rows[name] = row
    fields = ["filename", "plate", "condition", "source_url", "author", "licence"]
    path = os.path.join(SAMPLES_DIR, "manifest.csv")
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for n in sorted(rows):
            w.writerow({k: rows[n].get(k, "") or "" for k in fields})
    os.replace(tmp, path)
    with SessionLocal() as db:
        audit.write(db, p.username, "sample_label", name, {"has_plate": bool(plate)})
    return _meta(name, manifest()) | {"valid": grammar.parse(plate).valid if plate else None}


@router.get("/photos/{name}")
def photo(name: str, w: int = Query(0, ge=0, le=1600), p: Principal = Depends(require("viewer"))):
    path = safe_path(PHOTO_DIR, name)
    if not w:
        return Response(open(path, "rb").read(), media_type="image/jpeg" if path.lower().endswith((".jpg", ".jpeg")) else "image/png",
                        headers={"Cache-Control": "private, max-age=600"})
    return Response(encode_jpeg(_read_image(path), 82, w), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600"})


@router.get("/videos/{name}/poster")
def video_poster(name: str, p: Principal = Depends(require("viewer"))):
    path = safe_path(VIDEO_DIR, name)
    cap = cv2.VideoCapture(path)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, n // 3))
    ok, frame = cap.read()
    cap.release()
    if not ok:
        raise HTTPException(415, "Could not decode video")
    return Response(encode_jpeg(frame, 80, 480), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=600"})


@router.post("/photos/{name}/recognize")
async def recognize_photo(name: str, mode: str = Query("hybrid", pattern="^(hybrid|ocr_only|vlm_only)$"), store: bool = Query(True),
                          p: Principal = Depends(require("operator"))):
    from api.routes.ingest import _recognize
    path = safe_path(PHOTO_DIR, name)
    meta = _meta(os.path.basename(path), manifest())
    img = await run_in_threadpool(_read_image, path)
    out = await run_in_threadpool(_recognize, img, "upload", mode, store, p.username, meta["plate"])
    out["sample"] = meta
    with SessionLocal() as db:
        audit.write(db, p.username, "recognize_sample_photo", name, {"stored": bool(out.get("event"))})
    return out


@router.post("/photos/batch")
def batch_test(mode: str = Query("hybrid", pattern="^(hybrid|ocr_only|vlm_only)$"), p: Principal = Depends(require("operator"))):
    """Run every library photo through the pipeline (not stored as events) and compare with manifest plates."""
    names = list_files(PHOTO_DIR, PHOTO_EXT)
    if not names:
        raise HTTPException(404, "No photos in samples/photos")
    job = new_job("sample_batch", total=len(names), user=p.username, mode=mode)

    def work(j):
        man = manifest()
        rows = []
        for i, n in enumerate(names):
            meta = _meta(n, man)
            t = time.perf_counter()
            try:
                res = RT.pipeline.recognize_image(_read_image(os.path.join(PHOTO_DIR, n)), mode=mode)
                b = res.get("best") or {}
                text = b.get("text", "")
                row = {"name": n, "found": res["found"], "text": text, "display": b.get("display") or text,
                       "valid": b.get("valid", False), "conf": round(b.get("conf", 0.0), 4), "status": b.get("status", "review_pending"),
                       "route_reason": b.get("route_reason"), "source": b.get("source"),
                       "ms": round((time.perf_counter() - t) * 1000, 1), "truth": meta["plate"], "condition": meta["condition"]}
            except Exception as e:  # pragma: no cover - a corrupt file must not stop the batch
                row = {"name": n, "found": False, "error": str(e), "text": "", "truth": meta["plate"], "status": "error",
                       "ms": round((time.perf_counter() - t) * 1000, 1), "condition": meta["condition"]}
            if row["truth"]:
                row["correct"] = row["text"] == row["truth"]
                row["char_accuracy"] = round(char_accuracy(row["text"], row["truth"]), 4)
            rows.append(row)
            j["progress"] = round((i + 1) / len(names), 3)
            RT.broadcast({"type": "job", "job": {k: v for k, v in j.items() if k != "result"}})
        labelled = [r for r in rows if r.get("truth")]
        lat = sorted(r["ms"] for r in rows)
        j["result"] = jsonable({
            "rows": rows, "n": len(rows), "found": sum(r["found"] for r in rows),
            "auto_accepted": sum(r["status"] in ("accepted_fast", "fallback_resolved") for r in rows),
            "review": sum(r["status"] == "review_pending" for r in rows),
            "labelled": len(labelled),
            "exact_match": round(100 * sum(r["correct"] for r in labelled) / len(labelled), 1) if labelled else None,
            "char_accuracy": round(100 * sum(r["char_accuracy"] for r in labelled) / len(labelled), 1) if labelled else None,
            "silent_errors": sum(1 for r in labelled if not r["correct"] and r["status"] in ("accepted_fast", "fallback_resolved")),
            "latency_p50_ms": lat[len(lat) // 2] if lat else None,
            "latency_p95_ms": lat[max(0, int(len(lat) * 0.95) - 1)] if lat else None,
        })

    run_job(job, work)
    with SessionLocal() as db:
        audit.write(db, p.username, "sample_batch_test", "", {"photos": len(names), "mode": mode})
    return job


@router.get("/jobs/{job_id}")
def batch_result(job_id: str, p: Principal = Depends(require("viewer"))):
    j = RT.jobs.get(job_id)
    if not j:
        raise HTTPException(404, "Job not found")
    return j


@router.post("/videos/{name}/process")
def process_video(name: str, mode: str = Query("hybrid", pattern="^(hybrid|ocr_only|vlm_only)$"), target_fps: float = Query(6.0, gt=0, le=25),
                  p: Principal = Depends(require("operator"))):
    """Process a library clip as a video job (every sampled frame, not real time); passes are stored as events."""
    from api.routes.ingest import _broadcast_frame
    path = safe_path(VIDEO_DIR, name)
    info = video_info(path)
    if not info["frames"]:
        raise HTTPException(415, "Could not decode video")
    job = new_job("video", filename=name, camera_id="upload", info=info, user=p.username, mode=mode, library=True)

    def work(j):
        started = now()
        total = max(1, info["frames"])

        def on_event(ev):
            persist_event(ev, "upload", started + timedelta(seconds=ev["first_ts"]), started + timedelta(seconds=ev["last_ts"]),
                          job_id=j["id"], trace_extra={"track_id": ev["track_id"], "sample_video": name})
            j["events"] += 1

        def on_frame(idx, frame, vis):
            j["progress"] = round(idx / total, 3)
            if idx % 3 == 0:
                _broadcast_frame(j["id"], frame, vis, 0.55, kind="job")

        j["stats"] = RT.pipeline.process_video(iter_video(path, target_fps), on_event,
                                               lambda st: RT.broadcast({"type": "job", "job": j}), mode, 0.55,
                                               on_frame=on_frame, should_stop=lambda: j.get("cancel", False))

    run_job(job, work)
    with SessionLocal() as db:
        audit.write(db, p.username, "process_sample_video", name, {"job": job["id"]})
    return job
