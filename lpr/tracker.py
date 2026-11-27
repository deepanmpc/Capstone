"""C2 Tracker (REQ-F-02, REQ-F-12): ByteTrack-style two-stage IoU association + line-crossing direction.

High-score detections are matched first, then low-score detections are used to keep existing
tracks alive (the key ByteTrack idea), without a re-ID network.  If the official ``supervision``
ByteTrack is installed it can be swapped in; this implementation keeps the edge install light.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .detect import Detection, _iou


@dataclass
class Track:
    id: int
    box: tuple[int, int, int, int]
    first_frame: int
    last_frame: int
    hits: int = 1
    centers: list[tuple[float, float]] = field(default_factory=list)
    data: dict = field(default_factory=dict)
    vel: tuple[float, float] = (0.0, 0.0)

    def predicted(self, frame_idx: int) -> tuple[int, int, int, int]:
        """Constant-velocity prediction (per processed frame) - plates move ~their own height between samples."""
        steps = max(1, frame_idx - self.last_frame)
        dx, dy = self.vel[0] * steps, self.vel[1] * steps
        x1, y1, x2, y2 = self.box
        return int(x1 + dx), int(y1 + dy), int(x2 + dx), int(y2 + dy)

    @property
    def center(self) -> tuple[float, float]:
        x1, y1, x2, y2 = self.box
        return (x1 + x2) / 2, (y1 + y2) / 2


class ByteTrackLite:
    def __init__(self, high: float = 0.5, low: float = 0.2, iou_thr: float = 0.15, max_lost: int = 6,
                 dist_gate: float = 1.3) -> None:
        self.high, self.low, self.iou_thr, self.max_lost, self.dist_gate = high, low, iou_thr, max_lost, dist_gate
        self.frame_idx = 0
        self.tracks: dict[int, Track] = {}
        self._next = 1

    def _affinity(self, t: Track, d: Detection) -> float:
        """IoU against the motion-predicted box; falls back to a size-consistent centre-distance score."""
        pb = t.predicted(self.frame_idx)
        iou = _iou(pb, d.box)
        if iou >= self.iou_thr:
            return 1.0 + iou
        tw, th = pb[2] - pb[0], pb[3] - pb[1]
        dw, dh = d.box[2] - d.box[0], d.box[3] - d.box[1]
        if not (0.5 <= dw / max(tw, 1) <= 2.0 and 0.4 <= dh / max(th, 1) <= 2.5):
            return 0.0
        cx, cy = (pb[0] + pb[2]) / 2, (pb[1] + pb[3]) / 2
        dcx, dcy = (d.box[0] + d.box[2]) / 2, (d.box[1] + d.box[3]) / 2
        dist = ((cx - dcx) ** 2 + (cy - dcy) ** 2) ** 0.5 / max(tw, 1)
        return max(0.0, 1.0 - dist / self.dist_gate)

    def _match(self, tracks: list[Track], dets: list[Detection]) -> tuple[list[tuple[Track, Detection]], list[Track], list[Detection]]:
        pairs = sorted(((self._affinity(t, d), ti, di) for ti, t in enumerate(tracks) for di, d in enumerate(dets)), reverse=True)
        mt, md, matches = set(), set(), []
        for aff, ti, di in pairs:
            if aff <= 0.05 or ti in mt or di in md:
                continue
            mt.add(ti); md.add(di)
            matches.append((tracks[ti], dets[di]))
        return matches, [t for i, t in enumerate(tracks) if i not in mt], [d for i, d in enumerate(dets) if i not in md]

    def update(self, dets: list[Detection], frame_idx: int) -> tuple[list[tuple[Track, Detection]], list[Track]]:
        """Returns (active matches for this frame, tracks that just ended)."""
        self.frame_idx = frame_idx
        high = [d for d in dets if d.score >= self.high]
        low = [d for d in dets if self.low <= d.score < self.high]
        live = list(self.tracks.values())
        m1, rest_tracks, rest_high = self._match(live, high)
        m2, _, _ = self._match(rest_tracks, low)
        matches = m1 + m2
        for t, d in matches:
            steps = max(1, frame_idx - t.last_frame)
            oc = t.center
            t.box, t.last_frame, t.hits = d.box, frame_idx, t.hits + 1
            nc = t.center
            v = ((nc[0] - oc[0]) / steps, (nc[1] - oc[1]) / steps)
            t.vel = v if t.hits <= 2 else (0.5 * t.vel[0] + 0.5 * v[0], 0.5 * t.vel[1] + 0.5 * v[1])
            t.centers.append(nc)
        for d in rest_high:
            t = Track(self._next, d.box, frame_idx, frame_idx)
            t.centers.append(t.center)
            self.tracks[t.id] = t
            self._next += 1
            matches.append((t, d))
        ended = [t for t in self.tracks.values() if frame_idx - t.last_frame > self.max_lost]
        for t in ended:
            del self.tracks[t.id]
        return matches, ended

    def flush(self) -> list[Track]:
        ended = list(self.tracks.values())
        self.tracks.clear()
        return ended


def direction(track: Track, line_y: float) -> str:
    """entry if the track crossed the virtual line moving down (towards camera), exit if up."""
    if len(track.centers) < 2:
        return "unknown"
    y0, y1 = track.centers[0][1], track.centers[-1][1]
    if y0 < line_y <= y1 or (y1 - y0) > 0:
        return "entry"
    if y1 < line_y <= y0 or (y1 - y0) < 0:
        return "exit"
    return "unknown"
