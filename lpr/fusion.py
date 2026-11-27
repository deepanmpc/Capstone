"""C8 Multi-frame fusion (REQ-F-11, report §4.3.2, ADR-007).

For the readings of one track that have the modal length, the fused character at position p is
argmax_ch S(p, ch) = sum_i w_i * [s_i(p) == ch] with w_i the reading confidence.  Fused confidence is
the mean over positions of the winning share of weight.  A track with fewer than ``min_readings``
readings or fused confidence below ``min_conf`` is stored as ``review_pending``.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field


@dataclass
class FusionInput:
    text: str
    conf: float
    valid: bool = True
    source: str = "ocr"     # ocr | vlm | ensemble


@dataclass
class FusionResult:
    text: str
    conf: float
    n_used: int
    n_total: int
    position_shares: list[float] = field(default_factory=list)
    alternatives: list[tuple[str, int]] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)


def fuse(readings: list[FusionInput], prefer_valid: bool = True) -> FusionResult | None:
    rs = [r for r in readings if r.text]
    if not rs:
        return None
    if prefer_valid and any(r.valid for r in rs):
        rs = [r for r in rs if r.valid]
    modal_len = Counter(len(r.text) for r in rs).most_common(1)[0][0]
    use = [r for r in rs if len(r.text) == modal_len]
    chars, shares = [], []
    for p in range(modal_len):
        score: dict[str, float] = defaultdict(float)
        for r in use:
            score[r.text[p]] += max(r.conf, 1e-3)
        ch = max(score, key=score.get)
        chars.append(ch)
        shares.append(score[ch] / sum(score.values()))
    text = "".join(chars)
    conf = sum(shares) / len(shares)
    if len(use) == 1:
        conf = use[0].conf
    alts = Counter(r.text for r in rs).most_common(5)
    sources = sorted({r.source for r in use if r.text == text} or {r.source for r in use})
    return FusionResult(text, round(conf, 4), len(use), len(readings), [round(s, 3) for s in shares], alts, sources)
