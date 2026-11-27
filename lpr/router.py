"""C6 Router (REQ-F-08, report Listing 5.3): fast path vs fallback, with a recorded reason.

A crop is accepted on the fast path only if *all three* independent checks pass:
  1. the (corrected) string is a valid Indian registration mark  -> else ``grammar``
  2. OCR confidence >= tau                                        -> else ``low_conf``
  3. it agrees with the track consensus (>= 2 prior readings)     -> else ``disagree``
A valid string that needed >= 2 look-alike substitutions is escalated as ``corrected``.
Grammar escalation is independent of confidence: OCR can be confidently wrong ("TN10CD4S67").
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import Settings


@dataclass
class Route:
    fallback: bool
    reason: str   # accept | grammar | low_conf | disagree

    @property
    def label(self) -> str:
        return "fast" if not self.fallback else "fallback"


ACCEPT = Route(False, "accept")


def route(valid: bool, conf: float, text: str, consensus: str | None, n_prior: int, s: Settings,
          n_fixes: int = 0) -> Route:
    if s.grammar and s.route_on_grammar and not valid:
        return Route(True, "grammar")
    if s.grammar and s.route_on_grammar and n_fixes >= 2:
        return Route(True, "corrected")   # >=2 substitutions: don't trust the corrector alone (Table 7.6)
    if conf < s.thresholds.tau:
        return Route(True, "low_conf")
    if s.route_on_disagreement and n_prior >= 2 and consensus and text != consensus:
        return Route(True, "disagree")
    return ACCEPT
