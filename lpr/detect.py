"""C2 Detector: license-plate localisation (REQ-F-03).

* ``yolo``      - Ultralytics YOLOv8n fine-tuned on plates, when ``ultralytics`` is installed
                  and ``LPR_PLATE_WEIGHTS`` points at the weights (the report's detector).
* ``classical`` - zero-training fallback that proposes regions from (1) bright, low-saturation /
                  yellow / green plate-coloured rectangles and (2) the PP-OCR DB text detector,
                  then lets OCR + grammar pick the best candidate.  Works out of the box for demos.
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass

import cv2
import numpy as np


@dataclass
class Detection:
    box: tuple[int, int, int, int]
    score: float
    source: str


def _iou(a, b) -> float:
    ix1, iy1, ix2, iy2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    ua = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / ua if ua > 0 else 0.0


def _containment(a, b) -> float:
    """Fraction of the smaller box covered by the intersection."""
    ix1, iy1, ix2, iy2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return inter / small if small > 0 else 0.0


def nms(dets: list[Detection], thr: float = 0.4, contain_thr: float = 0.7) -> list[Detection]:
    """IoU NMS + containment suppression (a text-line box inside a plate box is the same plate)."""
    out: list[Detection] = []
    for d in sorted(dets, key=lambda d: -d.score):
        def same_plate(o: Detection) -> bool:
            if _iou(d.box, o.box) >= thr:
                return True
            area = lambda b: max(1, (b[2] - b[0]) * (b[3] - b[1]))
            ratio = max(area(d.box), area(o.box)) / min(area(d.box), area(o.box))
            return _containment(d.box, o.box) >= contain_thr and ratio <= 3.0   # text line inside its plate, not plate inside a car
        if not any(same_plate(o) for o in out):
            out.append(d)
    return out


class PlateDetector:
    name = "base"
    version = "n/a"

    def detect(self, frame: np.ndarray, max_candidates: int = 4) -> list[Detection]:
        raise NotImplementedError


class YoloDetector(PlateDetector):
    name = "yolov8"

    def __init__(self, weights: str) -> None:
        from ultralytics import YOLO  # type: ignore
        self.model = YOLO(weights)
        self.version = f"yolov8:{os.path.basename(weights)}"

    def detect(self, frame, max_candidates=4, conf=0.25, fast=False):
        res = self.model.predict(frame, imgsz=640, conf=conf, verbose=False)[0]
        dets = [Detection(tuple(int(v) for v in b.xyxy[0].tolist()), float(b.conf[0]), "yolo") for b in res.boxes]
        return nms(dets)[:max_candidates]


class ClassicalDetector(PlateDetector):
    name = "classical+db"
    version = "classical-1.0 + pp-ocr-db"

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._db = None
        try:
            from .ocr import get_engine, RapidOcrEngine
            eng = get_engine()
            if isinstance(eng, RapidOcrEngine):
                self._db = eng._ocr.text_detector
        except Exception:
            self._db = None

    # -- proposer 1: plate-coloured rectangles ------------------------------------------------
    def _colour_regions(self, frame: np.ndarray) -> list[Detection]:
        H, W = frame.shape[:2]
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        v_mean = float(gray.mean())
        thr = max(110, min(200, v_mean + 55))
        white = cv2.inRange(hsv, (0, 0, int(thr)), (180, 70, 255))
        yellow = cv2.inRange(hsv, (15, 90, 120), (38, 255, 255))
        green = cv2.inRange(hsv, (45, 90, 60), (85, 255, 200))
        dets = []
        for mask, tag in ((white, "white"), (yellow, "yellow"), (green, "green")):
            m = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 5)))
            cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in cnts:
                x, y, w, h = cv2.boundingRect(c)
                if w < 40 or h < 12 or w > 0.8 * W or h > 0.5 * H:
                    continue
                ar = w / h
                if not (1.2 <= ar <= 6.5):
                    continue
                fill = cv2.contourArea(c) / (w * h)
                if fill < 0.55:
                    continue
                roi = gray[y:y + h, x:x + w]
                edges = cv2.Canny(roi, 60, 160).mean() / 255
                if edges < 0.04:
                    continue  # blank region, no characters
                ar_score = 1 - min(abs(ar - 4.5), abs(ar - 1.7)) / 4
                score = 0.4 * fill + 0.3 * min(1, edges * 5) + 0.3 * max(0, ar_score)
                dets.append(Detection((x, y, x + w, y + h), round(score, 3), f"colour:{tag}"))
        return dets

    # -- proposer 2: DB text-line detector, lines merged into plate-like groups --------------
    def _text_regions(self, frame: np.ndarray) -> list[Detection]:
        if self._db is None:
            return []
        with self._lock:
            boxes, _ = self._db(frame)
        if boxes is None or len(boxes) == 0:
            return []
        rects = []
        for b in boxes:
            pts = np.array(b)
            x1, y1, x2, y2 = pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()
            if (x2 - x1) < 20 or (y2 - y1) < 8:
                continue
            rects.append([int(x1), int(y1), int(x2), int(y2)])
        # merge vertically stacked lines of similar width (two-row plates)
        merged, used = [], set()
        for i, a in enumerate(rects):
            if i in used:
                continue
            grp = list(a)
            for j, b in enumerate(rects):
                if j <= i or j in used:
                    continue
                h = max(grp[3] - grp[1], b[3] - b[1])
                xo = min(grp[2], b[2]) - max(grp[0], b[0])
                if xo > 0.3 * min(grp[2] - grp[0], b[2] - b[0]) and -0.4 * h <= b[1] - grp[3] < 0.9 * h:
                    grp = [min(grp[0], b[0]), min(grp[1], b[1]), max(grp[2], b[2]), max(grp[3], b[3])]
                    used.add(j)
            merged.append(grp)
        dets = []
        for x1, y1, x2, y2 in merged:
            w, h = x2 - x1, y2 - y1
            pad_x, pad_y = int(w * 0.10) + 4, int(h * 0.35) + 4
            box = (max(0, x1 - pad_x), max(0, y1 - pad_y), min(frame.shape[1], x2 + pad_x), min(frame.shape[0], y2 + pad_y))
            ar = (box[2] - box[0]) / max(box[3] - box[1], 1)
            if not (1.1 <= ar <= 10) or w < 30:
                continue
            dets.append(Detection(box, 0.6 if 1.4 <= ar <= 7 else 0.45, "text-db"))
        return dets

    def detect(self, frame, max_candidates=4, conf=0.0, fast=False):
        H, W = frame.shape[:2]
        # A tight plate crop is passed straight through.
        if W / max(H, 1) >= 1.6 and H <= 260 and W <= 900:
            return [Detection((0, 0, W, H), 0.99, "whole-image")]
        if W / max(H, 1) < 2.3 and W <= 420 and H <= 300:
            return [Detection((0, 0, W, H), 0.95, "whole-image")]
        dets = self._colour_regions(frame)
        if not fast or not any(d.score >= 0.55 for d in dets):
            dets += self._text_regions(frame)   # the DB text detector is the expensive proposer
        # colour and text proposals that overlap reinforce each other
        for d in dets:
            if any(o is not d and o.source.split(":")[0] != d.source.split(":")[0] and _iou(d.box, o.box) > 0.3 for o in dets):
                d.score = min(0.99, d.score + 0.25)
        return [d for d in nms(dets) if d.score >= conf][:max_candidates]


_det: PlateDetector | None = None
_det_lock = threading.Lock()


def get_detector() -> PlateDetector:
    global _det
    with _det_lock:
        if _det is None:
            w = os.environ.get("LPR_PLATE_WEIGHTS")
            if w and os.path.exists(w):
                try:
                    _det = YoloDetector(w)
                except Exception:
                    _det = None
            if _det is None:
                _det = ClassicalDetector()
        return _det
