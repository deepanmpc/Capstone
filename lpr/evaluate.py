"""Evaluation harness - reproduces report Table 7.3 (ablation), 7.4 (by condition), 7.5 (route reasons)
and Figure 7.4 (tau sweep) on a labelled set.

Labelled sets: synthetic (generated on the fly) or a ZIP with ``labels.csv`` (filename,plate[,condition]).
Each sample is detected once; the chosen crop is then read by:
  A1 raw OCR (no enhancement, no grammar) | A2 +rectify/enhance | A3 +grammar correction
  A4 hybrid release (A3 + router + fallback) | A5 fallback reader on every crop.
The fallback is run once per crop, and A4 is obtained by applying the routing policy, so a
tau sweep costs nothing extra and matches what the live router would do on single images.
"""
from __future__ import annotations

import copy
import csv
import io
import random
import time
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Callable

import cv2
import numpy as np

from . import grammar
from .config import Settings
from .detect import get_detector
from .fallback import FallbackUnavailable
from .pipeline import Pipeline
from .synth import CONDITIONS, make_sample

CONFIG_LABELS = {
    "A1": "OCR-only (crop + primary OCR, raw)",
    "A2": "A1 + rectification & enhancement",
    "A3": "A2 + Indian grammar validation & correction",
    "A4": "Hybrid release (A3 + router + fallback)",
    "A5": "Fallback reader on every crop",
}


@dataclass
class EvalSample:
    image: np.ndarray
    plate: str
    condition: str = "unknown"
    name: str = ""


def synthetic_set(n_per_condition: int = 20, seed: int = 42, conditions: list[str] | None = None) -> list[EvalSample]:
    rng = random.Random(seed)
    out = []
    for c in conditions or CONDITIONS:
        for i in range(n_per_condition):
            s = make_sample(c, rng=rng)
            out.append(EvalSample(s.image, s.plate, c, f"{c}_{i:03d}"))
    return out


def zip_set(data: bytes) -> list[EvalSample]:
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = {n.split("/")[-1]: n for n in zf.namelist()}
    label_name = next((n for n in zf.namelist() if n.lower().endswith("labels.csv")), None)
    if not label_name:
        raise ValueError("ZIP must contain labels.csv with columns filename,plate[,condition]")
    rows = list(csv.reader(io.StringIO(zf.read(label_name).decode("utf-8-sig"))))
    if rows and rows[0] and rows[0][0].lower() in ("filename", "file", "image"):
        rows = rows[1:]
    out = []
    for r in rows:
        if len(r) < 2 or r[0] not in names:
            continue
        img = cv2.imdecode(np.frombuffer(zf.read(names[r[0]]), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            continue
        out.append(EvalSample(img, grammar.normalise(r[1]), (r[2] if len(r) > 2 and r[2] else "unknown"), r[0]))
    return out


def char_accuracy(pred: str, gt: str) -> float:
    if not gt:
        return 0.0
    m, n = len(pred), len(gt)
    dp = list(range(n + 1))
    for i in range(1, m + 1):
        prev, dp[0] = dp[0], i
        for j in range(1, n + 1):
            cur = dp[j]
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + (pred[i - 1] != gt[j - 1]))
            prev = cur
    return max(0.0, 1 - dp[n] / n)


def _decide_hybrid(prim: dict, fb: dict | None, tau: float, tau_v: float) -> tuple[str, str, bool, float]:
    """Returns (text, status, routed, latency_ms) for the A4 policy at threshold tau."""
    lat = prim["ms"]
    if prim["valid"] and prim["conf"] >= tau and prim.get("fixes", 0) < 2 and not prim.get("disagree"):
        return prim["text"], "accepted_fast", False, lat
    if fb is None or fb.get("error"):
        return prim["text"], "review_pending", True, lat
    lat += fb["ms"]
    if fb["valid"] and fb["conf"] >= tau_v:
        return fb["text"], "fallback_resolved", True, lat
    text = fb["text"] if fb["valid"] and (not prim["valid"] or fb["conf"] > prim["conf"]) else prim["text"]
    return text, "review_pending", True, lat


def run(samples: list[EvalSample], settings: Settings, progress: Callable[[int, int], None] | None = None,
        configs: tuple[str, ...] = ("A1", "A2", "A3", "A4", "A5"), taus: tuple[float, ...] = (0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95)) -> dict:
    base = copy.deepcopy(settings)
    variants = {
        "A1": dict(enhance=False, grammar=False),
        "A2": dict(enhance=True, grammar=False),
        "A3": dict(enhance=True, grammar=True),
    }
    pipes = {}
    for k, v in variants.items():
        s = copy.deepcopy(base)
        s.enhance, s.grammar = v["enhance"], v["grammar"]
        pipes[k] = Pipeline(s)
    fb_pipe = pipes["A3"]
    need_fb = any(c in configs for c in ("A4", "A5"))
    det = get_detector()
    rows = []
    t_start = time.time()
    for i, smp in enumerate(samples):
        t = time.perf_counter()
        dets = det.detect(smp.image, max_candidates=4)
        det_ms = (time.perf_counter() - t) * 1000
        row = {"name": smp.name, "gt": smp.plate, "condition": smp.condition, "detected": bool(dets), "det_ms": det_ms}
        if dets:
            # candidate selection with the A3 configuration (same crop for every config)
            best, best_score, best_prim = None, -1.0, None
            for d in dets:
                t = time.perf_counter()
                prim = pipes["A3"]._primary(smp.image, d)
                ms = (time.perf_counter() - t) * 1000
                sc = (1.0 if prim[2].valid else 0.0) + prim[1].conf + 0.1 * d.score
                if sc > best_score:
                    best, best_score, best_prim, best_ms = d, sc, prim, ms
            for k in ("A1", "A2", "A3"):
                if k == "A3":
                    prep, ocr, p, tm = best_prim
                    ms = best_ms
                else:
                    t = time.perf_counter()
                    prep, ocr, p, tm = pipes[k]._primary(smp.image, best)
                    ms = (time.perf_counter() - t) * 1000
                row[k] = {"text": p.text, "conf": ocr.conf, "valid": p.valid, "ms": ms + det_ms,
                          "fixes": len(p.fixes), "disagree": "dual_read" in tm}
            if need_fb:
                prep = best_prim[0]
                t = time.perf_counter()
                try:
                    fr = fb_pipe.fallback.read(prep.rectified)
                    fp = grammar.correct(fr.text)
                    row["FB"] = {"text": fp.text, "conf": fr.conf, "valid": fp.valid, "ms": (time.perf_counter() - t) * 1000}
                except FallbackUnavailable as e:
                    row["FB"] = {"error": str(e), "text": "", "conf": 0.0, "valid": False, "ms": 0.0}
        rows.append(row)
        if progress:
            progress(i + 1, len(samples))

    tau, tau_v = base.thresholds.tau, base.thresholds.tau_v

    def outcome(row: dict, cfg: str, tau_: float = tau) -> dict:
        if not row["detected"]:
            return {"text": "", "status": "review_pending", "routed": False, "ms": row["det_ms"]}
        if cfg in ("A1", "A2", "A3"):
            r = row[cfg]
            ok = r["conf"] >= tau_ and (r["valid"] or cfg != "A3")
            return {"text": r["text"], "status": "accepted_fast" if ok else "review_pending", "routed": False, "ms": r["ms"]}
        if cfg == "A5":
            fb = row.get("FB") or {}
            st = "fallback_resolved" if fb.get("valid") and fb.get("conf", 0) >= tau_v else "review_pending"
            return {"text": fb.get("text", ""), "status": st, "routed": True, "ms": row["det_ms"] + fb.get("ms", 0)}
        text, st, routed, ms = _decide_hybrid(row["A3"], row.get("FB"), tau_, tau_v)
        return {"text": text, "status": st, "routed": routed, "ms": ms}

    def summarize(cfg: str, tau_: float = tau) -> dict:
        outs = [(row, outcome(row, cfg, tau_)) for row in rows]
        n = len(outs) or 1
        em = sum(o["text"] == r["gt"] for r, o in outs) / n
        ca = sum(char_accuracy(o["text"], r["gt"]) for r, o in outs) / n
        lat = [o["ms"] for _, o in outs]
        silent = sum(o["status"] != "review_pending" and o["text"] != r["gt"] for r, o in outs) / n
        review = sum(o["status"] == "review_pending" for _, o in outs) / n
        routed = sum(o["routed"] for _, o in outs) / n
        by_cond = defaultdict(list)
        for r, o in outs:
            by_cond[r["condition"]].append(o["text"] == r["gt"])
        return {"config": cfg, "label": CONFIG_LABELS[cfg], "n": len(outs), "exact_match": round(em * 100, 2),
                "char_accuracy": round(ca * 100, 2), "fallback_rate": round(routed * 100, 2) if cfg in ("A4", "A5") else 0.0,
                "review_rate": round(review * 100, 2), "silent_error_rate": round(silent * 100, 2),
                "latency_mean_ms": round(float(np.mean(lat)), 1) if lat else 0,
                "latency_p95_ms": round(float(np.percentile(lat, 95)), 1) if lat else 0,
                "by_condition": {c: {"n": len(v), "em": round(100 * sum(v) / len(v), 2)} for c, v in by_cond.items()}}

    results = [summarize(c) for c in configs]
    sweep = []
    if "A4" in configs:
        for tv in taus:
            sm = summarize("A4", tv)
            sweep.append({"tau": tv, "exact_match": sm["exact_match"], "fallback_rate": sm["fallback_rate"],
                          "silent_error_rate": sm["silent_error_rate"]})
    reasons = Counter()
    resolved = Counter()
    for row in rows:
        if not row["detected"]:
            continue
        a3 = row["A3"]
        reason = ("grammar" if not a3["valid"] else "corrected" if a3.get("fixes", 0) >= 2 else
                  "low_conf" if a3["conf"] < tau else "disagree" if a3.get("disagree") else None)
        if reason:
            reasons[reason] += 1
            fb = row.get("FB") or {}
            if fb.get("text") == row["gt"]:
                resolved[reason] += 1
    errors = []
    if "A4" in configs:
        for row in rows:
            o = outcome(row, "A4")
            if o["text"] != row["gt"]:
                errors.append({"name": row["name"], "condition": row["condition"], "gt": row["gt"], "pred": o["text"],
                               "status": o["status"], "ocr": row.get("A3", {}).get("text"), "fallback": (row.get("FB") or {}).get("text")})
    return {
        "n": len(rows), "detected": sum(r["detected"] for r in rows), "elapsed_s": round(time.time() - t_start, 1),
        "tau": tau, "tau_v": tau_v, "fallback_provider": base.fallback.provider,
        "results": results, "tau_sweep": sweep,
        "route_reasons": [{"reason": k, "count": v, "resolved_pct": round(100 * resolved[k] / v, 1)} for k, v in reasons.items()],
        "errors": errors[:100],
    }
