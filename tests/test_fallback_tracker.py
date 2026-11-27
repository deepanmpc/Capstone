import math

import numpy as np
import pytest

from lpr import fallback as fb
from lpr.config import FallbackConfig
from lpr.detect import Detection, nms
from lpr.tracker import ByteTrackLite, direction


def test_sanitize_untrusted_model_output():
    assert fb.sanitize("KL 07 AB 1234") == "KL07AB1234"
    assert fb.sanitize("<script>alert(1)</script>") == ""                # 18 chars after stripping -> rejected
    assert fb.sanitize("The plate reads KL07AB1234 clearly") == ""   # longer than 14 chars -> rejected
    assert fb.sanitize("") == ""


def test_circuit_breaker_opens_and_degrades(monkeypatch):
    cfg = FallbackConfig(provider="openai_compatible", base_url="http://127.0.0.1:9/v1", timeout_s=0.2, retries=0,
                         breaker_failures=2, breaker_cooldown_s=60)
    reader = fb.FallbackReader(cfg)
    img = np.zeros((48, 192, 3), np.uint8)
    for _ in range(2):
        with pytest.raises(fb.FallbackUnavailable):
            reader.read(img)
    assert reader.breaker.state == "open"
    with pytest.raises(fb.FallbackUnavailable, match="circuit open"):
        reader.read(img)


def test_vlm_confidence_from_logprobs(monkeypatch):
    import httpx

    class Resp:
        status_code = 200
        def raise_for_status(self): pass
        def json(self):
            return {"choices": [{"message": {"content": "KL07AB1234"},
                                 "logprobs": {"content": [{"token": "KL", "logprob": math.log(0.9)},
                                                          {"token": "07", "logprob": math.log(0.9)},
                                                          {"token": "AB1234", "logprob": math.log(0.729)}]}}]}
    monkeypatch.setattr(httpx, "post", lambda *a, **k: Resp())
    reader = fb.FallbackReader(FallbackConfig(provider="openai_compatible"))
    r = reader.read(np.zeros((48, 192, 3), np.uint8))
    assert r.text == "KL07AB1234"
    assert r.conf == pytest.approx((0.9 * 0.9 * 0.729) ** (1 / 3), rel=1e-3)
    assert r.conf_source == "logprobs"


def test_disabled_fallback():
    with pytest.raises(fb.FallbackUnavailable):
        fb.FallbackReader(FallbackConfig(provider="none")).read(np.zeros((10, 10, 3), np.uint8))


def test_nms_merges_text_line_inside_plate_but_not_plate_inside_car():
    plate = Detection((100, 100, 300, 150), 0.9, "colour")
    line = Detection((120, 110, 290, 140), 0.6, "text-db")
    car = Detection((0, 0, 600, 400), 0.95, "colour")
    out = nms([plate, line, car])
    assert plate in out and car in out and line not in out


def test_tracker_follows_fast_moving_plate_and_direction():
    t = ByteTrackLite()
    ids = set()
    for i in range(8):
        y = 100 + 45 * i                     # moves more than its own height each frame
        m, _ = t.update([Detection((300, y, 460, y + 40), 0.9, "x")], i)
        ids.add(m[0][0].id)
    assert len(ids) == 1
    tr = t.flush()[0]
    assert direction(tr, 300) == "entry"
