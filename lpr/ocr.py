"""C4 Primary OCR (REQ-F-05): pluggable readers returning text + string and per-character confidence.

Engines (auto-selected in this order unless LPR_OCR_ENGINE is set):
* ``paddle``   - native PaddleOCR (PP-OCRv4/v5 recogniser) if ``paddleocr`` is installed
* ``rapidocr`` - PaddleOCR PP-OCR models exported to ONNX (runs on CPU / Apple Silicon)
* ``tesseract``- classical baseline A0, if ``pytesseract`` and the binary exist
"""
from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass, field

import numpy as np

_ALNUM = re.compile(r"[^A-Z0-9]")


@dataclass
class OcrResult:
    text: str                       # A-Z0-9 only
    conf: float                     # string confidence 0..1
    char_conf: list[float] = field(default_factory=list)
    engine: str = ""
    latency_ms: float = 0.0
    raw: str = ""


def _clean(text: str, probs: list[float] | None = None) -> tuple[str, list[float]]:
    out, pc = [], []
    for i, ch in enumerate((text or "").upper()):
        if ch.isascii() and ch.isalnum():
            out.append(ch)
            pc.append(probs[i] if probs and i < len(probs) else -1.0)
    return "".join(out), pc


class OcrEngine:
    name = "base"
    version = "n/a"

    def read(self, img: np.ndarray) -> OcrResult:  # single text line
        raise NotImplementedError

    def read_rows(self, rows: list[np.ndarray]) -> OcrResult:
        t = time.perf_counter()
        parts = [self.read(r) for r in rows]
        text = "".join(p.text for p in parts)
        cc = [c for p in parts for c in p.char_conf]
        conf = float(np.prod([p.conf for p in parts])) if parts else 0.0
        return OcrResult(text, conf, cc, self.name, (time.perf_counter() - t) * 1000, " | ".join(p.raw for p in parts))

    def read_plate(self, img: np.ndarray) -> OcrResult:
        return self.read(img)


class RapidOcrEngine(OcrEngine):
    name = "rapidocr"

    def __init__(self) -> None:
        from rapidocr_onnxruntime import RapidOCR  # noqa: WPS433
        import rapidocr_onnxruntime as ro
        self._ocr = RapidOCR()
        self._lock = threading.Lock()
        models = os.listdir(os.path.join(os.path.dirname(ro.__file__), "models"))
        rec = [m for m in models if "rec" in m]
        try:
            from importlib.metadata import version as _v
            ver = _v("rapidocr_onnxruntime")
        except Exception:  # pragma: no cover
            ver = getattr(ro, "__version__", "")
        self.version = f"rapidocr-onnxruntime {ver} {rec[0] if rec else ''}".strip()
        self._capture: list = []
        # rapidocr_onnxruntime <=1.2 names it text_recognizer, >=1.3 (PP-OCRv4 builds) text_rec
        self._rec = getattr(self._ocr, "text_recognizer", None) or getattr(self._ocr, "text_rec")
        self._det = getattr(self._ocr, "text_detector", None) or getattr(self._ocr, "text_det", None)
        rec_engine = self._rec
        orig = rec_engine.postprocess_op

        capture = self._capture

        class _Capturing:
            def __init__(self, inner):
                self.inner = inner
                self.character = getattr(inner, "character", None)

            def __call__(self, preds, *a, **kw):
                capture.append(preds)
                return self.inner(preds, *a, **kw)

        rec_engine.postprocess_op = _Capturing(orig)
        self._chars = getattr(orig, "character", None)

    def _per_char(self, preds: np.ndarray) -> list[float]:
        """Greedy CTC decode probabilities for the (single) line in preds."""
        idx = preds.argmax(axis=2)[0]
        prob = preds.max(axis=2)[0]
        out, last = [], -1
        for i, p in zip(idx, prob):
            if i != 0 and i != last:
                out.append(float(p))
            last = i
        return out

    def read(self, img: np.ndarray) -> OcrResult:
        t = time.perf_counter()
        with self._lock:
            self._capture.clear()
            res, _ = self._rec([img])
            preds = self._capture[-1] if self._capture else None
        raw, score = (res[0][0], float(res[0][1])) if res else ("", 0.0)
        probs = None
        if preds is not None:
            try:
                probs = self._per_char(preds)
                if len(probs) != len(raw):
                    probs = None
            except Exception:  # pragma: no cover - engine internals differ by version
                probs = None
        text, cc = _clean(raw, probs)
        if cc and all(c >= 0 for c in cc):
            score = float(np.exp(np.mean(np.log(np.clip(cc, 1e-6, 1)))))   # geometric mean of char probs
        return OcrResult(text, max(0.0, min(1.0, score)), cc, self.name, (time.perf_counter() - t) * 1000, raw)

    def read_plate(self, img: np.ndarray) -> OcrResult:
        """Detect text lines inside the plate crop, drop the 'IND' strip, read and join lines."""
        t = time.perf_counter()
        with self._lock:
            res, _ = self._ocr(img)
        if not res:
            r = self.read(img)
            return r
        lines = []
        h = img.shape[0]
        for box, txt, sc in res:
            pts = np.array(box)
            bh = pts[:, 1].max() - pts[:, 1].min()
            cleaned, _ = _clean(txt)
            if not cleaned or bh < 0.22 * h:
                continue
            if cleaned in ("IND", "1ND", "INO", "IN"):
                continue
            lines.append((pts[:, 1].mean(), pts[:, 0].min(), cleaned, float(sc), txt))
        if not lines:
            return self.read(img)
        # group into rows by y-centre
        lines.sort()
        text = "".join(l[2] for l in sorted(lines, key=lambda l: (round(l[0] / (0.3 * h)), l[1])))
        conf = float(np.prod([l[3] for l in lines]))
        return OcrResult(text, conf, [], self.name + "+det", (time.perf_counter() - t) * 1000,
                         " | ".join(l[4] for l in lines))


class PaddleEngine(OcrEngine):
    name = "paddleocr"

    def __init__(self) -> None:
        from paddleocr import PaddleOCR  # type: ignore
        import paddleocr
        self._ocr = PaddleOCR(lang="en", use_angle_cls=False, show_log=False)
        self.version = f"paddleocr {paddleocr.__version__}"
        self._lock = threading.Lock()

    def read(self, img: np.ndarray) -> OcrResult:
        t = time.perf_counter()
        with self._lock:
            res = self._ocr.ocr(img, det=False, cls=False)
        raw, score = ("", 0.0)
        if res and res[0]:
            raw, score = res[0][0]
        text, cc = _clean(raw)
        return OcrResult(text, float(score), cc, self.name, (time.perf_counter() - t) * 1000, raw)


class TesseractEngine(OcrEngine):
    name = "tesseract"

    def __init__(self) -> None:
        import pytesseract  # type: ignore
        self._t = pytesseract
        self.version = f"tesseract {pytesseract.get_tesseract_version()}"

    def read(self, img: np.ndarray) -> OcrResult:
        t = time.perf_counter()
        cfg = "--psm 7 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        d = self._t.image_to_data(img, config=cfg, output_type=self._t.Output.DICT)
        words = [(w, float(c)) for w, c in zip(d["text"], d["conf"]) if w.strip() and float(c) >= 0]
        raw = "".join(w for w, _ in words)
        conf = float(np.mean([c for _, c in words]) / 100) if words else 0.0
        text, cc = _clean(raw)
        return OcrResult(text, conf, cc, self.name, (time.perf_counter() - t) * 1000, raw)


_engine: OcrEngine | None = None
_engine_lock = threading.Lock()


def available_engines() -> list[str]:
    out = []
    for mod, name in (("paddleocr", "paddle"), ("rapidocr_onnxruntime", "rapidocr"), ("pytesseract", "tesseract")):
        try:
            __import__(mod)
            out.append(name)
        except Exception:
            pass
    return out


def get_engine() -> OcrEngine:
    global _engine
    with _engine_lock:
        if _engine is None:
            pref = os.environ.get("LPR_OCR_ENGINE", "")
            order = [pref] if pref else ["paddle", "rapidocr", "tesseract"]
            errors = []
            for name in order:
                try:
                    _engine = {"paddle": PaddleEngine, "rapidocr": RapidOcrEngine, "tesseract": TesseractEngine}[name]()
                    break
                except Exception as e:  # pragma: no cover
                    errors.append(f"{name}: {e}")
            if _engine is None:
                raise RuntimeError("No OCR engine available. Install rapidocr_onnxruntime or paddleocr. " + "; ".join(errors))
        return _engine
