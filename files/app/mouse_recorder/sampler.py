"""50 Hz cursor poller: GetCursorPos -> DIP points (y up) -> StrokeSegmenter -> writer.

Absolute positions exist only as local variables here and inside the segmenter's
"previous poll" slot; they are never logged, written or exported.
"""
from __future__ import annotations

import statistics
import threading
import time
import uuid
from typing import Callable, Optional

from .features import NOMINAL_HZ, StrokeSegmenter
from .schema import stroke_record
from .storage import utc_now_iso

SCALE_CACHE_S = 5.0


class Session:
    def __init__(self):
        self.id = str(uuid.uuid4())
        self.started_utc = utc_now_iso()


class Sampler:
    """Owns the polling thread.  ``api`` is a :class:`win32.Win32Api` (or a mock)."""

    def __init__(self, api, writer, session: Session, participant_id: str, participant_code: str,
                 on_meta: Optional[Callable[[dict], None]] = None,
                 clock: Callable[[], float] = time.perf_counter,
                 sleep: Callable[[float], None] = time.sleep, wall: Callable[[], float] = time.time):
        self.api, self.writer, self.session = api, writer, session
        self.participant_id, self.participant_code = participant_id, participant_code
        self.on_meta = on_meta
        self.clock, self.sleep, self.wall = clock, sleep, wall
        self.t0 = clock()
        self.paused = False
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._scale_cache: dict = {}
        self._last_mon = None
        self._last_scale = 1.0
        self.strokes_this_run = 0
        self.polls = 0
        self.failed_polls = 0
        self.late_polls = 0
        self._dts: list[float] = []
        self._prev_poll_t: Optional[float] = None
        self.segmenter = StrokeSegmenter(self._emit)
        self._lock = threading.Lock()   # segmenter is touched by the poller and the GUI thread

    # -- lifecycle -------------------------------------------------------------------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="cursor-poller", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        with self._lock:
            self.segmenter.flush()
        self.writer.flush()

    def set_paused(self, paused: bool) -> None:
        with self._lock:
            self.paused = paused
            if paused:
                # close the in-progress stroke, forget the position; pause chain restarts on resume
                self.segmenter.discontinuity()
                self._prev_poll_t = None

    # -- polling -----------------------------------------------------------------------
    def _scale(self, hmon) -> float:
        now = self.clock()
        hit = self._scale_cache.get(hmon)
        if hit is None or now - hit[1] > SCALE_CACHE_S:
            hit = (self.api.scale_for_monitor(hmon) or 1.0, now)
            self._scale_cache[hmon] = hit
        return hit[0]

    def poll_once(self) -> None:
        """One poll; public so tests can drive it without a thread."""
        with self._lock:
            self._poll_locked()

    def _poll_locked(self) -> None:
        now = self.clock()
        if self.paused:
            return
        self.polls += 1
        if self._prev_poll_t is not None:
            dt = now - self._prev_poll_t
            if len(self._dts) < 20000:
                self._dts.append(dt)
            if dt > 1.5 / NOMINAL_HZ:
                self.late_polls += 1
        self._prev_poll_t = now
        pos = self.api.get_cursor_pos()
        if pos is None:
            self.failed_polls += 1
            self.segmenter.discontinuity()
            return
        px, py = pos
        hmon = self.api.monitor_from_point(px, py)
        scale = self._scale(hmon)
        if self._last_mon is not None and hmon != self._last_mon and abs(scale - self._last_scale) > 1e-6:
            # crossing onto a display with another scale factor: DIP coordinates jump
            self.segmenter.discontinuity()
            if self.on_meta:
                self.on_meta({"kind": "display_scale_change", "scale": scale})
        self._last_mon, self._last_scale = hmon, scale
        # physical px -> DIPs; flip y so +y is up like AppKit points
        self.segmenter.add(now - self.t0, px / scale, -py / scale)
        del px, py, pos

    def _run(self) -> None:
        period = 1.0 / NOMINAL_HZ
        nxt = self.clock()
        while not self._stop.is_set():
            if self.paused:
                self.sleep(0.1)
                nxt = self.clock()
                continue
            try:
                self.poll_once()
            except Exception:      # never die silently on a transient API error
                self.failed_polls += 1
                with self._lock:
                    self.segmenter.discontinuity()
            self.writer.maybe_flush()
            nxt += period
            delay = nxt - self.clock()
            if delay > 0:
                self.sleep(delay)
            elif delay < -0.2:      # fell far behind (sleep/hang): resynchronise
                nxt = self.clock()

    # -- output ------------------------------------------------------------------------
    def _emit(self, stroke: dict) -> None:
        rec = stroke_record(stroke, session=self.session.id,
                            session_started_utc=self.session.started_utc,
                            participant_id=self.participant_id,
                            participant_code=self.participant_code,
                            display_scale=self._last_scale)
        self.writer.write(rec, epoch=self.wall())
        self.strokes_this_run += 1

    def poll_stats(self) -> dict:
        dts = sorted(self._dts)
        res = {"polls": self.polls, "failed_polls": self.failed_polls, "late_polls": self.late_polls}
        if dts:
            res["median_dt_ms"] = round(statistics.median(dts) * 1000, 3)
            res["p99_dt_ms"] = round(dts[min(len(dts) - 1, int(0.99 * len(dts)))] * 1000, 3)
        return res
