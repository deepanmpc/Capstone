"""End-to-end pipeline: image recognition with full trace, and video/track processing with fusion.

Modes (ablation configurations of report Table 7.3):
  ocr_only  - A1/A2/A3 depending on Settings.enhance / Settings.grammar, never calls fallback
  hybrid    - A4 release configuration (router decides)
  vlm_only  - A5, every crop read by the fallback reader
"""
from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Iterable

import cv2
import numpy as np

from . import grammar
from .config import PIPELINE_VERSION, Settings
from .detect import Detection, get_detector
from .fallback import FallbackReader, FallbackResult, FallbackUnavailable
from .fusion import FusionInput, fuse
from .ocr import OcrResult, get_engine
from .prep import PreparedPlate, prepare
from .router import Route, route
from .tracker import ByteTrackLite, direction

STATUSES = ("accepted_fast", "fallback_resolved", "review_pending", "operator_corrected")


@dataclass
class Reading:
    det: Detection
    prep: PreparedPlate
    ocr: OcrResult
    parse: grammar.PlateParse
    route: Route
    fallback: FallbackResult | None = None
    fallback_parse: grammar.PlateParse | None = None
    fallback_error: str | None = None
    text: str = ""
    display: str = ""
    conf: float = 0.0
    valid: bool = False
    source: str = "ocr"
    status: str = "review_pending"
    timings: dict = field(default_factory=dict)

    def summary(self) -> dict:
        return {
            "text": self.text, "display": self.display, "conf": round(self.conf, 4), "valid": self.valid,
            "source": self.source, "status": self.status, "route": self.route.label, "route_reason": self.route.reason,
            "ocr": {"raw": self.ocr.raw, "text": self.ocr.text, "conf": round(self.ocr.conf, 4),
                    "char_conf": [round(c, 3) for c in self.ocr.char_conf], "engine": self.ocr.engine},
            "grammar": self.parse.as_dict(),
            "fallback": None if not self.fallback else {
                "text": self.fallback.text, "conf": round(self.fallback.conf, 4), "provider": self.fallback.provider,
                "model": self.fallback.model, "latency_ms": round(self.fallback.latency_ms, 1),
                "conf_source": self.fallback.conf_source, "raw": self.fallback.raw,
                "valid": bool(self.fallback_parse and self.fallback_parse.valid),
                "detail": self.fallback.detail},
            "fallback_error": self.fallback_error,
            "detection": {"box": list(self.det.box), "score": self.det.score, "source": self.det.source},
            "prep": {"two_row": self.prep.two_row, "corners_found": self.prep.corners_found, "steps": self.prep.steps},
            "timings": {k: round(v, 1) for k, v in self.timings.items() if isinstance(v, (int, float))},
            "dual_read": self.timings.get("dual_read"),
        }


class Pipeline:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        grammar.set_strict(settings.strict_hsrp)
        self.fallback = FallbackReader(settings.fallback)

    # --------------------------------------------------------------- versions / lineage
    def versions(self) -> dict:
        eng, det = get_engine(), get_detector()
        return {"pipeline": PIPELINE_VERSION, "detector": det.version, "ocr": eng.version,
                "fallback": self.fallback.label}

    def reconfigure(self, settings: Settings) -> None:
        self.settings = settings
        grammar.set_strict(settings.strict_hsrp)
        self.fallback.configure(settings.fallback)

    # --------------------------------------------------------------- primary read of one crop
    def _primary(self, frame: np.ndarray, det: Detection) -> tuple[PreparedPlate, OcrResult, grammar.PlateParse, dict]:
        s, eng = self.settings, get_engine()
        tm = {}
        t = time.perf_counter()
        prep = prepare(frame, det.box if det.source != "whole-image" else None, s.thresholds.crop_margin, s.enhance)
        tm["prep_ms"] = (time.perf_counter() - t) * 1000
        t = time.perf_counter()
        if prep.two_row and prep.rows:
            ocr = eng.read_rows(prep.rows)
        else:
            ocr = eng.read(prep.enhanced)
        p = grammar.correct(ocr.text) if s.grammar else grammar.parse(ocr.text)
        if not p.valid:
            alt = eng.read_plate(prep.enhanced)
            pa = grammar.correct(alt.text) if s.grammar else grammar.parse(alt.text)
            if pa.valid or alt.conf > ocr.conf:
                ocr, p = alt, pa
        elif s.dual_read_check and not prep.two_row and ocr.conf >= s.thresholds.tau:
            # Self-consistency: a segmented (detect+recognise) read must give the same mark.  Catches
            # confident dropped characters, e.g. CTC collapsing "JJ" -> "J", which still parse as valid.
            alt = eng.read_plate(prep.enhanced)
            pa = grammar.correct(alt.text) if s.grammar else grammar.parse(alt.text)
            if pa.valid and pa.text != p.text:   # an invalid second read is noise, not evidence
                tm["dual_read"] = pa.text   # type: ignore[assignment]
        tm["ocr_ms"] = (time.perf_counter() - t) * 1000
        return prep, ocr, p, tm

    def read_detection(self, frame: np.ndarray, det: Detection, mode: str = "hybrid",
                       consensus: str | None = None, n_prior: int = 0,
                       primary: tuple | None = None) -> Reading:
        s = self.settings
        prep, ocr, p, tm = primary or self._primary(frame, det)
        t = time.perf_counter()
        if mode == "vlm_only":
            rt = Route(True, "forced")
        elif mode == "ocr_only":
            rt = Route(False, "accept")
        else:
            rt = route(p.valid, ocr.conf, p.text, consensus, n_prior, s, len(p.fixes))
            if not rt.fallback and "dual_read" in tm:
                rt = Route(True, "disagree")
        tm["route_ms"] = (time.perf_counter() - t) * 1000
        r = Reading(det, prep, ocr, p, rt, text=p.text, display=p.display, conf=ocr.conf, valid=p.valid)
        if not rt.fallback:
            r.status = "accepted_fast" if (p.valid or not s.grammar) else "review_pending"
            if mode == "ocr_only":
                r.status = "accepted_fast" if (p.valid or not s.grammar) and ocr.conf >= s.thresholds.tau else "review_pending"
        else:
            t = time.perf_counter()
            try:
                fb = self.fallback.read(prep.rectified if s.enhance else prep.crop)
                r.fallback = fb
                fp = grammar.correct(fb.text) if s.grammar else grammar.parse(fb.text)
                r.fallback_parse = fp
                if fp.valid and fb.conf >= s.thresholds.tau_v:
                    r.text, r.display, r.valid = fp.text, fp.display, True
                    r.conf = max(fb.conf, ocr.conf) if fp.text == p.text else fb.conf
                    r.source = "vlm" if fb.provider == "openai_compatible" else "ensemble"
                    r.status = "fallback_resolved"
                else:
                    # keep the better candidate, but it needs a human
                    if fp.valid and (not p.valid or fb.conf > ocr.conf):
                        r.text, r.display, r.valid, r.conf = fp.text, fp.display, True, fb.conf
                        r.source = "vlm" if fb.provider == "openai_compatible" else "ensemble"
                    r.status = "review_pending"
            except FallbackUnavailable as e:
                r.fallback_error = str(e)
                r.status = "review_pending"   # REQ-F-10 graceful degradation
            tm["fallback_ms"] = (time.perf_counter() - t) * 1000
        r.timings = tm
        return r

    # --------------------------------------------------------------- single image
    def recognize_image(self, frame: np.ndarray, mode: str = "hybrid", max_candidates: int = 4) -> dict:
        t0 = time.perf_counter()
        det = get_detector()
        t = time.perf_counter()
        dets = det.detect(frame, max_candidates=max_candidates)
        detect_ms = (time.perf_counter() - t) * 1000
        if not dets:
            return {"found": False, "detect_ms": detect_ms, "total_ms": (time.perf_counter() - t0) * 1000,
                    "candidates": [], "best": None, "versions": self.versions()}
        # primary read for every candidate, choose best, then route only the winner
        cands = []
        for d in dets:
            prim = self._primary(frame, d)
            _, ocr, p, _ = prim
            score = (1.0 if p.valid else 0.0) + ocr.conf + 0.1 * d.score + min(len(p.text), 10) / 100
            cands.append((score, d, prim))
        cands.sort(key=lambda c: -c[0])
        best_reading = self.read_detection(frame, cands[0][1], mode, primary=cands[0][2])
        best_reading.timings["detect_ms"] = detect_ms
        best_reading.timings["total_ms"] = (time.perf_counter() - t0) * 1000
        return {
            "found": True,
            "reading": best_reading,
            "best": best_reading.summary(),
            "candidates": [{"box": list(d.box), "score": d.score, "source": d.source, "text": prim[2].text,
                            "valid": prim[2].valid, "conf": round(prim[1].conf, 3)} for _, d, prim in cands],
            "detect_ms": detect_ms,
            "total_ms": best_reading.timings["total_ms"],
            "versions": self.versions(),
        }

    # --------------------------------------------------------------- video
    def process_video(self, frames: Iterable[tuple[int, float, np.ndarray]], on_event: Callable[[dict], None],
                      on_progress: Callable[[dict], None] | None = None, mode: str = "hybrid",
                      line_frac: float = 0.55, max_reads_per_track: int = 8,
                      on_frame: Callable[[int, np.ndarray, list], None] | None = None,
                      should_stop: Callable[[], bool] | None = None, dedupe_s: float = 8.0) -> dict:
        """frames yields (frame_idx, timestamp_s, BGR).  Emits one event per vehicle pass."""
        tracker = ByteTrackLite()
        detector = get_detector()
        stats = Counter()
        line_y = None
        recent: dict[str, float] = {}   # plate -> last timestamp emitted (one event per pass)

        def finish(tr) -> None:
            ev = self._build_event(tr, line_y or 0)
            if not ev:
                stats["discarded_tracks"] += 1
                return
            last = recent.get(ev["plate"])
            if last is not None and ev["first_ts"] - last < dedupe_s:
                stats["merged_tracks"] += 1   # fragment of a pass already logged
                recent[ev["plate"]] = max(last, ev["last_ts"])
                return
            recent[ev["plate"]] = ev["last_ts"]
            stats["events"] += 1
            on_event(ev)

        for idx, ts, frame in frames:
            if should_stop and should_stop():
                break
            if line_y is None:
                line_y = frame.shape[0] * line_frac
            stats["frames"] += 1
            dets = detector.detect(frame, max_candidates=3, fast=True)
            matches, ended = tracker.update(dets, idx)
            for tr in ended:
                finish(tr)
            for tr, d in matches:
                rd = tr.data.setdefault("readings", [])
                if tr.data.get("fast_agree", 0) >= 4 or len(rd) >= max_reads_per_track:
                    continue  # enough evidence for this pass - save compute
                fast = [x for x in rd if x.valid]
                consensus = Counter(x.text for x in fast).most_common(1)[0][0] if fast else None
                r = self.read_detection(frame, d, mode, consensus, len(fast))
                if not r.text or (not r.valid and r.det.source.startswith("colour") and r.ocr.conf < 0.3):
                    continue
                r.timings["frame"] = idx
                r.timings["ts"] = ts
                rd.append(r)
                stats["readings"] += 1
                stats[f"route_{r.route.reason}"] += 1
                if r.route.reason == "accept" and r.text == consensus:
                    tr.data["fast_agree"] = tr.data.get("fast_agree", 0) + 1
                tr.data.setdefault("ts", []).append(ts)
            if on_frame:
                vis = []
                for tr, d in matches:
                    rd = tr.data.get("readings", [])
                    last = rd[-1] if rd else None
                    vis.append({"track": tr.id, "box": d.box, "text": last.display if last else "",
                                "route": last.route.reason if last else "", "status": last.status if last else ""})
                on_frame(idx, frame, vis)
            if on_progress and idx % 5 == 0:
                on_progress({"frame": idx, **stats})
        for tr in tracker.flush():
            finish(tr)
        return dict(stats)

    def _build_event(self, tr, line_y: float) -> dict | None:
        rds: list[Reading] = tr.data.get("readings", [])
        if not rds:
            return None
        s = self.settings
        fr = fuse([FusionInput(r.text, r.conf, r.valid, r.source) for r in rds])
        if fr is None:
            return None
        if not grammar.parse(fr.text).valid and (len(fr.text) < 6 or len(rds) < 2):
            return None   # partial / fragment track (e.g. one row of text, edge of frame) - not a vehicle pass
        p = grammar.parse(fr.text)
        mean_conf = float(np.mean([r.conf for r in rds if r.text == fr.text] or [0]))
        ok = (p.valid and fr.n_used >= s.thresholds.fusion_min_readings and fr.conf >= s.thresholds.fusion_min_conf
              and mean_conf >= s.thresholds.tau_v)
        used_fb = any(src in ("vlm", "ensemble") for src in fr.sources)
        status = ("fallback_resolved" if used_fb else "accepted_fast") if ok else "review_pending"
        best = max((r for r in rds if r.text == fr.text), key=lambda r: r.conf, default=rds[0])
        reasons = Counter(r.route.reason for r in rds if r.route.fallback)
        ts = tr.data.get("ts", [0])
        stage = ("prep_ms", "ocr_ms", "route_ms", "fallback_ms")
        lat = float(np.mean([sum(r.timings.get(k, 0) for k in stage) for r in rds]))
        return {
            "plate": fr.text, "display": p.display, "fmt": p.fmt, "state": p.state, "valid": p.valid,
            "conf": fr.conf, "mean_reading_conf": round(mean_conf, 4), "status": status,
            "source": "fused" if fr.n_used > 1 else best.source,
            "route_reason": best.route.reason if status != "review_pending" or best.route.fallback else
                            (reasons.most_common(1)[0][0] if reasons else ("low_conf" if fr.conf < s.thresholds.fusion_min_conf else "accept")),
            "latency_ms": lat,
            "direction": direction(tr, line_y), "first_ts": min(ts), "last_ts": max(ts),
            "track_id": tr.id, "fusion": {"n_used": fr.n_used, "n_total": fr.n_total,
                                          "position_shares": fr.position_shares, "alternatives": fr.alternatives,
                                          "sources": fr.sources, "escalations": dict(reasons)},
            "best_reading": best, "readings": rds,
            "corrections": [f.as_dict() for f in best.parse.fixes],
        }


def encode_jpeg(img: np.ndarray, quality: int = 88, max_w: int | None = None) -> bytes:
    if max_w and img.shape[1] > max_w:
        img = cv2.resize(img, (max_w, int(img.shape[0] * max_w / img.shape[1])), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return buf.tobytes()


def iter_video(path: str, target_fps: float = 8.0) -> Iterable[tuple[int, float, np.ndarray]]:
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    step = max(1, int(round(fps / target_fps)))
    i = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if i % step == 0:
            yield i, i / fps, frame
        i += 1
    cap.release()


def video_info(path: str) -> dict:
    cap = cv2.VideoCapture(path)
    info = {"fps": cap.get(cv2.CAP_PROP_FPS) or 0, "frames": int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0),
            "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0), "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)}
    cap.release()
    return info
