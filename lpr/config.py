"""Runtime thresholds and engine settings (report §5.6: versioned config, snapshotted per event)."""
from __future__ import annotations

from dataclasses import dataclass, field, asdict, fields
import os

PIPELINE_VERSION = "1.0.0"


@dataclass
class FallbackConfig:
    # none | local_ensemble | openai_compatible
    provider: str = "local_ensemble"
    base_url: str = os.environ.get("LPR_VLM_URL", "http://localhost:8000/v1")
    model: str = os.environ.get("LPR_VLM_MODEL", "baidu/Unlimited-OCR")
    api_key: str = os.environ.get("LPR_VLM_KEY", "")
    timeout_s: float = 4.0
    retries: int = 1
    breaker_failures: int = 5
    breaker_cooldown_s: float = 30.0
    prompt: str = ("Read the vehicle registration number on this Indian license plate. "
                   "Reply with only the registration characters (A-Z, 0-9), no spaces or other text.")


@dataclass
class Thresholds:
    tau: float = 0.85            # primary OCR acceptance (τ)
    tau_v: float = 0.80          # fallback acceptance (τ_v)
    fusion_min_conf: float = 0.90
    fusion_min_readings: int = 2
    detector_conf: float = 0.25
    crop_margin: float = 0.08


@dataclass
class Settings:
    thresholds: Thresholds = field(default_factory=Thresholds)
    fallback: FallbackConfig = field(default_factory=FallbackConfig)
    enhance: bool = True          # A2: rectification + enhancement
    grammar: bool = True          # A3: grammar validation + correction
    strict_hsrp: bool = True      # 2-digit RTO + 4-digit number (HSRP); False accepts legacy 1-4 digit numbers
    route_on_grammar: bool = True
    route_on_disagreement: bool = True
    dual_read_check: bool = True  # fast-path self-consistency: second, segmented OCR read must agree
    retention_crop_days: int = 30
    retention_event_days: int = 180
    repeat_visit_threshold: int = 3
    repeat_visit_window_days: int = 7

    def as_dict(self, redact: bool = True) -> dict:
        d = asdict(self)
        if redact and d["fallback"].get("api_key"):
            d["fallback"]["api_key"] = "********"
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Settings":
        s = cls()
        s.update(d)
        return s

    def update(self, d: dict) -> None:
        for f in fields(self):
            if f.name not in d:
                continue
            v = d[f.name]
            if f.name == "thresholds":
                for k, val in v.items():
                    if hasattr(self.thresholds, k):
                        setattr(self.thresholds, k, type(getattr(self.thresholds, k))(val))
            elif f.name == "fallback":
                for k, val in v.items():
                    if k == "api_key" and val == "********":
                        continue
                    if hasattr(self.fallback, k):
                        setattr(self.fallback, k, type(getattr(self.fallback, k))(val))
            else:
                setattr(self, f.name, type(getattr(self, f.name))(v))
