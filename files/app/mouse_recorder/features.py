"""Platform-independent stroke segmentation and stroke features.

This module is the single source of truth for the stroke definitions used by the
Windows recorder (schema ``win-pointer-strokes-v1``).  The definitions were
reverse-engineered from the owner's Mac recorder output (``mac-pointer-strokes-v1``)
and from ``Visual Study/measure.py::sampled_strokes`` (the owner's own
"approximate the recorder" re-implementation).  See SCHEMA.md for the evidence
behind every constant and the remaining uncertainties.

Pure standard library (no numpy) so the frozen .exe stays small.

Privacy: absolute positions are only held inside ``StrokeSegmenter`` for the
stroke that is currently being built; ``stroke_features`` receives *relative*
step vectors only and the returned dict contains no positions.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, List, Optional

# ---- segmentation constants (see SCHEMA.md §3) --------------------------------
NOMINAL_HZ = 50                 # cursor poll rate
MOVE_MIN_PT = 0.2               # a poll step >= this (in points/DIPs) is a "moving sample"
JUMP_MAX_PT = 1500.0            # a poll step > this is a discontinuity (warp / display change)
PAUSE_SAMPLES = 12              # >= 12 consecutive still polls (~0.24 s) ends a stroke
CHUNK_SPAN = 75                 # close at the first moving poll >= first_moving_index + 75 (~1.52 s)
MIN_MOVING_SAMPLES = 4          # strokes with fewer moving samples are discarded
MIN_PATH_PT = 3.0               # strokes shorter than this path length are discarded
MAX_POLL_GAP_S = 1.0            # a poll gap longer than this (sleep, lock, hang) is a discontinuity

STROKE_FIELDS = (
    "chord_length_pt", "duration_s", "efficiency", "ended_offset_s", "heading_rad",
    "mean_absolute_turn_rad", "moving_samples", "path_length_pt", "peak_speed_phase",
    "previous_pause_s", "progress_at_half", "progress_at_quarter", "speed_change_p50_pt_s",
    "speed_p50_pt_s", "speed_p90_pt_s", "started_offset_s", "turn_p90_rad",
)
OPTIONAL_STROKE_FIELDS = ("previous_pause_s",)


def quantile(values, q: float) -> float:
    """Linear-interpolation quantile (same as numpy's default, 'linear' / type 7)."""
    xs = sorted(values)
    if not xs:
        raise ValueError("quantile of empty sequence")
    pos = (len(xs) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


@dataclass
class Step:
    """One moving poll step, *relative* only: the step vector and its timing."""
    t0: float      # time of the poll before this step (s, session offset)
    t1: float      # time of this poll (s, session offset)
    dx: float      # points, +x = right
    dy: float      # points, +y = UP (AppKit convention; Windows screen y is flipped by the caller)

    @property
    def dist(self) -> float:
        return math.hypot(self.dx, self.dy)


def stroke_features(anchor_t: float, steps: List[Step]) -> Optional[dict]:
    """Features of one stroke from its anchor time and moving steps.

    ``anchor_t`` is the time of the poll *preceding* the first moving step (so a stroke
    of k back-to-back moving polls lasts k poll intervals).  Returns ``None`` when the
    stroke fails the minimum-size rules.  ``previous_pause_s`` is added by the segmenter.
    """
    if len(steps) < MIN_MOVING_SAMPLES:
        return None
    dists = [s.dist for s in steps]
    path = sum(dists)
    if path < MIN_PATH_PT:
        return None
    end_t = steps[-1].t1
    duration = end_t - anchor_t
    if duration <= 0:
        return None
    sx = sum(s.dx for s in steps)
    sy = sum(s.dy for s in steps)
    chord = math.hypot(sx, sy)

    angles = [math.atan2(s.dy, s.dx) for s in steps]
    turns = [abs(math.atan2(math.sin(b - a), math.cos(b - a))) for a, b in zip(angles, angles[1:])]

    speeds = []
    for s, d in zip(steps, dists):
        dt = s.t1 - s.t0
        speeds.append(d / dt if dt > 0 else d * NOMINAL_HZ)
    changes = [abs(b - a) for a, b in zip(speeds, speeds[1:])]
    top = max(speeds)
    # first maximum; speeds equal up to float noise in dt count as ties (numpy argmax style)
    peak = next(k for k, v in enumerate(speeds) if v >= top * (1 - 1e-9))

    def progress(fraction: float) -> float:
        # cumulative distance at anchor + fraction*duration; each step's distance accrues
        # linearly over its own poll interval (t0, t1], flat in between.
        t = anchor_t + fraction * duration
        done = 0.0
        for s, d in zip(steps, dists):
            if t >= s.t1:
                done += d
            elif t > s.t0:
                done += d * (t - s.t0) / (s.t1 - s.t0)
                break
            else:
                break
        return done / path

    return {
        "chord_length_pt": chord,
        "duration_s": duration,
        "efficiency": min(1.0, chord / path),
        "ended_offset_s": end_t,
        "heading_rad": math.atan2(sy, sx),
        "mean_absolute_turn_rad": sum(turns) / len(turns),
        "moving_samples": len(steps),
        "path_length_pt": path,
        "peak_speed_phase": (steps[peak].t1 - anchor_t) / duration,
        "progress_at_half": progress(0.5),
        "progress_at_quarter": progress(0.25),
        "speed_change_p50_pt_s": quantile(changes, 0.5),
        "speed_p50_pt_s": quantile(speeds, 0.5),
        "speed_p90_pt_s": quantile(speeds, 0.9),
        "started_offset_s": anchor_t,
        "turn_p90_rad": quantile(turns, 0.9),
    }


@dataclass
class _Current:
    anchor_t: float
    first_index: int
    steps: List[Step] = field(default_factory=list)
    still: int = 0


class StrokeSegmenter:
    """Streaming segmenter: feed polls, receive finished strokes via ``on_stroke``.

    Positions passed to :meth:`add` must already be in DPI-independent points with
    +y pointing UP.  Only the previous poll position is retained; finished strokes are
    reduced to relative steps -> features immediately.
    """

    def __init__(self, on_stroke: Callable[[dict], None]):
        self.on_stroke = on_stroke
        self._prev = None            # (index, t, x, y) of the previous poll -- memory only
        self._cur: Optional[_Current] = None
        self._last_end: Optional[float] = None   # end time of the last *emitted* stroke
        self._index = 0

    # -- public -----------------------------------------------------------------
    def add(self, t: float, x: float, y: float) -> None:
        i = self._index
        self._index += 1
        prev = self._prev
        self._prev = (i, t, x, y)
        if prev is None:
            return
        _, pt, px, py = prev
        if t - pt > MAX_POLL_GAP_S:
            self.discontinuity()
            self._prev = (i, t, x, y)
            return
        dx, dy = x - px, y - py
        d = math.hypot(dx, dy)
        if d > JUMP_MAX_PT:
            self.discontinuity()
            self._prev = (i, t, x, y)
            return
        cur = self._cur
        if d >= MOVE_MIN_PT:
            if cur is None:
                cur = self._cur = _Current(anchor_t=pt, first_index=i)
            cur.steps.append(Step(pt, t, dx, dy))
            cur.still = 0
            if i >= cur.first_index + CHUNK_SPAN:
                # long movement: close at the first moving poll >= 75 polls after the
                # stroke's first moving poll (so a stroke spans 76 polls, or up to
                # 75 + 12 when that point falls inside a short still gap)
                self._finish()
        elif cur is not None:
            cur.still += 1
            if cur.still >= PAUSE_SAMPLES:
                self._finish()

    def discontinuity(self) -> None:
        """Pointer data is not continuous (gap, warp, display change, pause, lock)."""
        self._finish()
        self._prev = None
        self._last_end = None

    def flush(self) -> None:
        """End the current stroke (e.g. on quit) and forget the position."""
        self.discontinuity()

    # -- internal ---------------------------------------------------------------
    def _finish(self) -> None:
        cur, self._cur = self._cur, None
        if cur is None:
            return
        feats = stroke_features(cur.anchor_t, cur.steps)
        cur.steps.clear()
        if feats is None:
            return
        if self._last_end is not None:
            feats["previous_pause_s"] = feats["started_offset_s"] - self._last_end
        self._last_end = feats["ended_offset_s"]
        self.on_stroke(dict(sorted(feats.items())))
