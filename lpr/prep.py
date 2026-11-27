"""C3 Plate Preparation (REQ-F-04): crop with margin, perspective rectification and enhancement."""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

SINGLE_ROW = (192, 48)   # w, h
TWO_ROW = (160, 96)


@dataclass
class PreparedPlate:
    crop: np.ndarray                      # raw crop with margin (BGR)
    rectified: np.ndarray                 # perspective-corrected (BGR)
    enhanced: np.ndarray                  # final image fed to OCR (BGR)
    two_row: bool
    rows: list[np.ndarray] = field(default_factory=list)   # enhanced rows (two-row plates)
    corners_found: bool = False
    steps: list[str] = field(default_factory=list)


def crop_box(frame: np.ndarray, box: tuple[int, int, int, int], margin: float = 0.08) -> np.ndarray:
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = box
    mx, my = int((x2 - x1) * margin), int((y2 - y1) * margin)
    x1, y1 = max(0, x1 - mx), max(0, y1 - my)
    x2, y2 = min(w, x2 + mx), min(h, y2 + my)
    return frame[y1:y2, x1:x2].copy()


def _order_corners(pts: np.ndarray) -> np.ndarray:
    pts = pts.reshape(4, 2).astype("float32")
    s, d = pts.sum(1), np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], dtype="float32")


def find_corners(crop: np.ndarray) -> np.ndarray | None:
    """Locate the plate's four corners inside a crop (largest convex quadrilateral)."""
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    area_total = gray.shape[0] * gray.shape[1]
    gray = cv2.bilateralFilter(gray, 7, 50, 50)
    best, best_area = None, 0.0
    for edges in (cv2.Canny(gray, 40, 140),
                  cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]):
        edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
        contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in contours:
            area = cv2.contourArea(c)
            if area < 0.35 * area_total or area > 0.98 * area_total:
                continue
            peri = cv2.arcLength(c, True)
            approx = cv2.approxPolyDP(c, 0.03 * peri, True)
            if len(approx) == 4 and cv2.isContourConvex(approx) and area > best_area:
                best, best_area = approx, area
    return _order_corners(best) if best is not None else None


def is_two_row(img: np.ndarray) -> bool:
    h, w = img.shape[:2]
    return bool(w / max(h, 1) < 2.3)


def rectify(crop: np.ndarray, corners: np.ndarray | None, two_row: bool) -> np.ndarray:
    W, H = TWO_ROW if two_row else SINGLE_ROW
    W, H = W * 2, H * 2  # work at 2x the nominal size for better OCR
    if corners is None:
        return cv2.resize(crop, (W, H), interpolation=cv2.INTER_CUBIC)
    dst = np.array([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]], dtype="float32")
    M = cv2.getPerspectiveTransform(corners, dst)
    return cv2.warpPerspective(crop, M, (W, H), flags=cv2.INTER_CUBIC)


def enhance(img: np.ndarray) -> np.ndarray:
    """CLAHE on luminance + unsharp mask + edge-preserving denoise."""
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    l, a, b = cv2.split(lab)
    l = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(4, 8)).apply(l)
    out = cv2.cvtColor(cv2.merge((l, a, b)), cv2.COLOR_LAB2BGR)
    out = cv2.bilateralFilter(out, 5, 40, 40)
    blur = cv2.GaussianBlur(out, (0, 0), 2.0)
    out = cv2.addWeighted(out, 1.6, blur, -0.6, 0)
    return out


def split_rows(img: np.ndarray) -> list[np.ndarray]:
    """Split a two-row plate at the horizontal projection minimum in the middle third."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    proj = bw.sum(axis=1).astype(float)
    h = img.shape[0]
    lo, hi = int(h * 0.33), int(h * 0.67)
    cut = lo + int(np.argmin(proj[lo:hi])) if hi > lo else h // 2
    return [img[:cut], img[cut:]]


def prepare(frame: np.ndarray, box: tuple[int, int, int, int] | None, margin: float = 0.08,
            do_enhance: bool = True) -> PreparedPlate:
    crop = crop_box(frame, box, margin) if box is not None else frame.copy()
    steps = ["crop"]
    corners = find_corners(crop) if do_enhance else None
    region = crop
    if corners is not None:
        # aspect of the found quadrilateral decides single vs two-row
        wq = np.linalg.norm(corners[1] - corners[0])
        hq = np.linalg.norm(corners[3] - corners[0])
        two = bool(wq / max(hq, 1) < 2.3)
    else:
        two = is_two_row(region)
    rect = rectify(crop, corners, two)
    steps.append("rectify(4-point)" if corners is not None else "resize")
    enh = enhance(rect) if do_enhance else rect
    if do_enhance:
        steps.append("clahe+unsharp+bilateral")
    rows = split_rows(enh) if two else []
    if two:
        steps.append("two-row split")
    return PreparedPlate(crop, rect, enh, two, rows, corners is not None, steps)
