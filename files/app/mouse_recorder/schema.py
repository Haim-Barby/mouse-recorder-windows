"""Record layout of ``win-pointer-strokes-v1`` and validation helpers (stdlib only)."""
from __future__ import annotations

import math
import re
import uuid

from . import __version__
from .features import NOMINAL_HZ, OPTIONAL_STROKE_FIELDS, STROKE_FIELDS

SCHEMA = "win-pointer-strokes-v1"
META_SCHEMA = "win-pointer-metadata-v1"
SOURCE = "win32_cursor_poll"
MAC_SCHEMA = "mac-pointer-strokes-v1"

TOP_FIELDS = ("nominal_hz", "schema", "session", "session_started_utc", "source", "stroke")
EXTRA_TOP_FIELDS = ("participant_id", "participant_code", "display_scale", "recorder_version")

# Anything that looks like an absolute position, a key, a window or screen content.
FORBIDDEN_KEY = re.compile(
    r"(^|_)(x|y)$|^(x|y)_|pos(ition)?|coord|point(s)?$|cursor_xy|^key|keystroke|char|text$|"
    r"window_title|title|process|app_name|screenshot|pixel_data|clipboard|username|hostname|"
    r"computer_name", re.I)
ALLOWED_KEYS = set(TOP_FIELDS) | set(EXTRA_TOP_FIELDS) | set(STROKE_FIELDS)

PARTICIPANT_ID = re.compile(r"^P-[0-9A-HJKMNP-TV-Z]{8}$")   # Crockford base32, no I L O U


def stroke_record(stroke: dict, *, session: str, session_started_utc: str, participant_id: str,
                  participant_code: str, display_scale: float) -> dict:
    return {
        "nominal_hz": NOMINAL_HZ,
        "schema": SCHEMA,
        "session": session,
        "session_started_utc": session_started_utc,
        "source": SOURCE,
        "stroke": stroke,
        "participant_id": participant_id,
        "participant_code": participant_code,
        "display_scale": round(float(display_scale), 4),
        "recorder_version": __version__,
    }


def validate_stroke_record(rec: dict) -> list[str]:
    """Return a list of problems (empty = valid)."""
    problems = []
    if rec.get("schema") != SCHEMA:
        problems.append("schema")
    if rec.get("source") != SOURCE:
        problems.append("source")
    if rec.get("nominal_hz") != NOMINAL_HZ:
        problems.append("nominal_hz")
    for k in TOP_FIELDS + EXTRA_TOP_FIELDS:
        if k not in rec:
            problems.append(f"missing:{k}")
    for k in rec:
        if k not in ALLOWED_KEYS:
            problems.append(f"unexpected:{k}")
    try:
        uuid.UUID(str(rec.get("session")))
    except ValueError:
        problems.append("session")
    if not PARTICIPANT_ID.match(str(rec.get("participant_id", ""))):
        problems.append("participant_id")
    s = rec.get("stroke")
    if not isinstance(s, dict):
        return problems + ["stroke"]
    required = [f for f in STROKE_FIELDS if f not in OPTIONAL_STROKE_FIELDS]
    for f in required:
        if f not in s:
            problems.append(f"stroke.missing:{f}")
    for f, v in s.items():
        if f not in STROKE_FIELDS:
            problems.append(f"stroke.unexpected:{f}")
        elif type(v) not in (int, float) or not math.isfinite(v):
            problems.append(f"stroke.value:{f}")
    if not problems:
        if not (0 <= s["efficiency"] <= 1 and 0 <= s["progress_at_quarter"] <= 1
                and 0 <= s["progress_at_half"] <= 1 and 0 < s["peak_speed_phase"] <= 1 + 1e-9):
            problems.append("stroke.range")
        if s["ended_offset_s"] <= s["started_offset_s"] or s["moving_samples"] < 4:
            problems.append("stroke.interval")
    return problems


def find_forbidden_keys(obj, path="") -> list[str]:
    """Recursively list keys that look like positions / keys / window info."""
    bad = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k not in ALLOWED_KEYS and k not in META_ALLOWED and FORBIDDEN_KEY.search(k):
                bad.append(path + k)
            bad += find_forbidden_keys(v, path + k + ".")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            bad += find_forbidden_keys(v, f"{path}[{i}].")
    return bad


# metadata keys (the only non-stroke record); listed so the privacy scan can whitelist them
META_ALLOWED = {
    "schema", "kind", "session", "session_started_utc", "participant_id", "participant_code",
    "recorder_version", "python_version", "os", "os_release", "os_version", "dpi_awareness",
    "monitors", "index", "primary", "scale", "dpi", "logical_width", "logical_height",
    "physical_width", "physical_height", "virtual_logical_width", "virtual_logical_height",
    "mouse_speed", "enhance_pointer_precision", "mouse_thresholds", "swap_buttons",
    "wheel_scroll_lines", "double_click_ms", "frozen", "nominal_hz", "reason", "utc",
    "poll_stats", "polls", "late_polls", "median_dt_ms", "p99_dt_ms", "failed_polls",
    "consent_utc", "timer_resolution_ms", "input_device",
}
