"""C7 Fallback client (REQ-F-09/10, REQ-I-02, ADR-005/009).

Providers
---------
* ``openai_compatible`` - any OpenAI-compatible vision endpoint.  The report's deployment is
  vLLM serving ``baidu/Unlimited-OCR`` on the campus GPU node; on a laptop the same client works
  with Ollama / LM Studio (e.g. ``qwen2.5vl:3b``) at ``http://localhost:11434/v1``.
  Confidence c_vlm = geometric mean of the output-token probabilities (vLLM ``logprobs``).
* ``local_ensemble``    - no-GPU stand-in: re-reads the crop under several image transforms with
  the primary OCR and votes over grammar-valid readings.  Lets the hybrid pipeline run end-to-end
  on any machine; it is *not* the VLM and is labelled as such in every event.
* ``none``              - fallback disabled; hard crops go straight to the review queue.

All providers share a timeout / retry / circuit breaker (5 failures -> open 30 s).
Model output is treated as untrusted data (REQ-S-07): only A-Z0-9 survive, max 14 chars.
"""
from __future__ import annotations

import base64
import math
import threading
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import cv2
import numpy as np

from . import grammar
from .config import FallbackConfig


class FallbackUnavailable(Exception):
    pass


@dataclass
class FallbackResult:
    text: str
    conf: float
    provider: str
    model: str
    latency_ms: float
    raw: str = ""
    conf_source: str = "logprobs"
    detail: dict = field(default_factory=dict)


class CircuitBreaker:
    def __init__(self, failures: int = 5, cooldown_s: float = 30.0) -> None:
        self.max_failures, self.cooldown_s = failures, cooldown_s
        self.failures, self.opened_at = 0, 0.0
        self.lock = threading.Lock()
        self.total_calls = self.total_failures = 0

    @property
    def state(self) -> str:
        if self.failures >= self.max_failures:
            return "half_open" if time.time() - self.opened_at >= self.cooldown_s else "open"
        return "closed"

    def allow(self) -> bool:
        return self.state != "open"

    def success(self) -> None:
        with self.lock:
            self.failures = 0
            self.total_calls += 1

    def failure(self) -> None:
        with self.lock:
            self.failures += 1
            self.total_calls += 1
            self.total_failures += 1
            if self.failures >= self.max_failures:
                self.opened_at = time.time()

    def as_dict(self) -> dict:
        return {"state": self.state, "consecutive_failures": self.failures, "calls": self.total_calls,
                "failures": self.total_failures}


def sanitize(text: str) -> str:
    s = grammar.normalise(text.splitlines()[0] if text else "")
    return s if 0 < len(s) <= 14 else ""


class FallbackReader:
    def __init__(self, cfg: FallbackConfig) -> None:
        self.cfg = cfg
        self.breaker = CircuitBreaker(cfg.breaker_failures, cfg.breaker_cooldown_s)

    def configure(self, cfg: FallbackConfig) -> None:
        self.cfg = cfg
        self.breaker.max_failures, self.breaker.cooldown_s = cfg.breaker_failures, cfg.breaker_cooldown_s

    @property
    def label(self) -> str:
        return {"openai_compatible": f"VLM:{self.cfg.model}", "local_ensemble": "local multi-view re-reader",
                "none": "disabled"}.get(self.cfg.provider, self.cfg.provider)

    def read(self, img: np.ndarray) -> FallbackResult:
        if self.cfg.provider == "none":
            raise FallbackUnavailable("fallback disabled")
        if not self.breaker.allow():
            raise FallbackUnavailable("circuit open")
        last: Exception | None = None
        for _ in range(1 + max(0, self.cfg.retries)):
            try:
                r = (self._vlm(img) if self.cfg.provider == "openai_compatible" else self._ensemble(img))
                self.breaker.success()
                return r
            except FallbackUnavailable as e:
                last = e
            except Exception as e:  # network / parse errors count as failures
                last = e
        self.breaker.failure()
        raise FallbackUnavailable(str(last))

    # ------------------------------------------------------------------ VLM (vLLM / Ollama)
    def _vlm(self, img: np.ndarray) -> FallbackResult:
        import httpx
        t = time.perf_counter()
        ok, png = cv2.imencode(".png", img)
        b64 = base64.b64encode(png.tobytes()).decode()
        body = {
            "model": self.cfg.model,
            "temperature": 0,
            "max_tokens": 24,
            "logprobs": True,
            "messages": [{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                {"type": "text", "text": self.cfg.prompt},
            ]}],
        }
        headers = {"Authorization": f"Bearer {self.cfg.api_key}"} if self.cfg.api_key else {}
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"
        resp = httpx.post(url, json=body, headers=headers, timeout=self.cfg.timeout_s)
        if resp.status_code >= 500:
            raise FallbackUnavailable(f"HTTP {resp.status_code}")
        resp.raise_for_status()
        data = resp.json()
        choice = data["choices"][0]
        raw = choice["message"]["content"] or ""
        text = sanitize(raw)
        lp = ((choice.get("logprobs") or {}).get("content")) or []
        probs = [math.exp(x["logprob"]) for x in lp if any(c.isalnum() for c in x.get("token", ""))]
        if probs:
            conf = float(math.exp(sum(math.log(max(p, 1e-9)) for p in probs) / len(probs)))
            src = "logprobs"
        else:
            conf, src = (0.80 if text else 0.0), "prior(no logprobs)"
        return FallbackResult(text, conf, "openai_compatible", self.cfg.model, (time.perf_counter() - t) * 1000,
                              raw[:64], src)

    # ------------------------------------------------------------------ local ensemble
    def _ensemble(self, img: np.ndarray) -> FallbackResult:
        from .ocr import get_engine
        t = time.perf_counter()
        eng = get_engine()
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        variants: dict[str, np.ndarray] = {"orig": img}
        up = cv2.resize(img, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
        variants["upscale"] = up
        g = cv2.createCLAHE(3.0, (4, 8)).apply(gray)
        variants["clahe"] = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
        _, otsu = cv2.threshold(cv2.GaussianBlur(g, (3, 3), 0), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        variants["otsu"] = cv2.cvtColor(otsu, cv2.COLOR_GRAY2BGR)
        gamma = np.clip(255 * (gray / 255.0) ** 0.6, 0, 255).astype(np.uint8)
        variants["gamma"] = cv2.cvtColor(gamma, cv2.COLOR_GRAY2BGR)
        sharp = cv2.filter2D(img, -1, np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]]))
        variants["sharpen"] = sharp
        h, w = img.shape[:2]
        two_row = w / max(h, 1) < 2.3
        from .prep import split_rows
        plate_mode = {"orig", "clahe"}
        votes: dict[str, float] = defaultdict(float)
        counts: Counter = Counter()
        best_c: dict[str, float] = defaultdict(float)
        reads = []
        for name, v in variants.items():
            modes = ["line"] + (["plate"] if name in plate_mode else [])
            for mode in modes:
                if mode == "line" and two_row:
                    r = eng.read_rows(split_rows(v))
                else:
                    r = eng.read_plate(v) if mode == "plate" else eng.read(v)
                p = grammar.correct(r.text)
                reads.append({"variant": f"{name}/{mode}", "raw": r.text, "fixed": p.text, "valid": p.valid,
                              "conf": round(r.conf, 3)})
                if p.valid:
                    w_ = r.conf * (0.85 if p.fixes else 1.0)
                    votes[p.text] += w_
                    counts[p.text] += 1
                    best_c[p.text] = max(best_c[p.text], r.conf)
        if not votes:
            return FallbackResult("", 0.0, "local_ensemble", "multi-view", (time.perf_counter() - t) * 1000,
                                  "", "vote", {"reads": reads})
        best = max(votes, key=votes.get)
        share = votes[best] / sum(votes.values())
        conf = share * (0.5 + 0.5 * best_c[best])
        if counts[best] < 2:
            conf *= 0.8   # a single view is weak evidence
        conf = float(min(0.99, conf))
        return FallbackResult(best, conf, "local_ensemble", "multi-view", (time.perf_counter() - t) * 1000,
                              best, "vote-share", {"reads": reads, "support": counts[best], "n": len(reads)})
