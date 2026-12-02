"""Config, crash-safe daily JSONL writer, export and deletion (stdlib only)."""
from __future__ import annotations

import datetime as _dt
import json
import os
import secrets
import shutil
import threading
import time
import zipfile
from pathlib import Path

from . import APP_NAME, __version__

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def default_base_dir() -> Path:
    """%LOCALAPPDATA%\\MouseRecorder on Windows; ~/.local/share/MouseRecorder elsewhere."""
    override = os.environ.get("MOUSE_RECORDER_HOME")
    if override:
        return Path(override)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / APP_NAME
    return Path.home() / ".local" / "share" / APP_NAME


def new_participant_id() -> str:
    return "P-" + "".join(secrets.choice(CROCKFORD) for _ in range(8))


def utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Config:
    """Small JSON config: pseudonymous participant id, optional code, consent, settings."""

    def __init__(self, base: Path):
        self.base = Path(base)
        self.path = self.base / "config.json"
        self.data: dict = {}
        if self.path.exists():
            try:
                self.data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.data = {}
        if not self.data.get("participant_id"):
            self.data["participant_id"] = new_participant_id()
            self.data.setdefault("created_utc", utc_now_iso())
            self.save()

    @property
    def participant_id(self) -> str:
        return self.data["participant_id"]

    @property
    def participant_code(self) -> str:
        return self.data.get("participant_code", "")

    @property
    def consented(self) -> bool:
        return bool(self.data.get("consent_utc"))

    def set(self, **kw) -> None:
        self.data.update(kw)
        self.save()

    def save(self) -> None:
        self.base.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)


def repair_partial_tail(path: Path) -> int:
    """If a crash left a half-written last line, cut it off. Returns bytes removed."""
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        return 0
    if size == 0:
        return 0
    with open(path, "rb+") as fh:
        fh.seek(-1, os.SEEK_END)
        if fh.read(1) == b"\n":
            return 0
        block = 4096
        pos = size
        while pos > 0:
            start = max(0, pos - block)
            fh.seek(start)
            chunk = fh.read(pos - start)
            nl = chunk.rfind(b"\n")
            if nl >= 0:
                cut = start + nl + 1
                fh.truncate(cut)
                return size - cut
            pos = start
        fh.truncate(0)
        return size


class DailyJsonlWriter:
    """Buffers records and appends them to ``<data>/<local YYYY-MM-DD>.jsonl``.

    Each flush appends whole lines, then flush()+fsync(), so a crash can lose at most the
    unflushed buffer and never leaves a broken line for readers that check the trailing
    newline (partial tails are repaired at start-up anyway).
    """

    def __init__(self, folder: Path, flush_every_s: float = 5.0, flush_every_n: int = 50,
                 clock=time.time):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.flush_every_s = flush_every_s
        self.flush_every_n = flush_every_n
        self.clock = clock
        self._buf: list[tuple[str, str]] = []
        self._last_flush = clock()
        self._lock = threading.Lock()
        self.counts_today: dict[str, int] = {}
        for f in self.folder.glob("????-??-??.jsonl"):
            repair_partial_tail(f)

    def day_of(self, epoch: float) -> str:
        return _dt.datetime.fromtimestamp(epoch).strftime("%Y-%m-%d")

    def write(self, record: dict, epoch: float | None = None) -> None:
        day = self.day_of(self.clock() if epoch is None else epoch)
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        with self._lock:
            self._buf.append((day, line))
            self.counts_today[day] = self.counts_today.get(day, 0) + 1
            due = (len(self._buf) >= self.flush_every_n
                   or self.clock() - self._last_flush >= self.flush_every_s)
        if due:
            self.flush()

    def maybe_flush(self) -> None:
        if self._buf and self.clock() - self._last_flush >= self.flush_every_s:
            self.flush()

    def flush(self) -> None:
        with self._lock:
            buf, self._buf = self._buf, []
            self._last_flush = self.clock()
        by_day: dict[str, list[str]] = {}
        for day, line in buf:
            by_day.setdefault(day, []).append(line)
        for day, lines in by_day.items():
            path = self.folder / f"{day}.jsonl"
            with open(path, "a", encoding="utf-8", newline="\n") as fh:
                fh.write("".join(l + "\n" for l in lines))
                fh.flush()
                os.fsync(fh.fileno())

    def count_for_day(self, day: str) -> int:
        """Strokes already on disk for ``day`` plus buffered ones counted this run."""
        return self.counts_today.get(day, 0)

    def load_existing_counts(self) -> None:
        for f in self.folder.glob("????-??-??.jsonl"):
            with open(f, "rb") as fh:
                self.counts_today[f.stem] = sum(1 for line in fh if line.endswith(b"\n"))


def append_json_line(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


EXPORT_README = """Mouse movement research export / ייצוא נתוני תנועת עכבר למחקר
participant_id: {pid}
participant_code: {code}
recorder_version: {ver}
exported_utc: {utc}

data/YYYY-MM-DD.jsonl : one derived stroke per line (schema win-pointer-strokes-v1).
metadata.jsonl        : display scale / pointer settings per session (win-pointer-metadata-v1).
No absolute screen positions, keys, window titles or screen content are recorded.
"""


def export_zip(base: Path, desktop: Path, participant_id: str, participant_code: str) -> Path:
    """Zip data/ + metadata.jsonl + participant.json to <desktop>/mouse_data_<id>.zip."""
    base = Path(base)
    desktop.mkdir(parents=True, exist_ok=True)
    out = desktop / f"mouse_data_{participant_id}.zip"
    tmp = out.with_suffix(".zip.part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((base / "data").glob("????-??-??.jsonl")):
            z.write(f, f"data/{f.name}")
        meta = base / "metadata.jsonl"
        if meta.exists():
            z.write(meta, "metadata.jsonl")
        z.writestr("participant.json", json.dumps(
            {"participant_id": participant_id, "participant_code": participant_code,
             "recorder_version": __version__, "exported_utc": utc_now_iso()},
            ensure_ascii=False, indent=2))
        z.writestr("README.txt", EXPORT_README.format(
            pid=participant_id, code=participant_code, ver=__version__, utc=utc_now_iso()))
    os.replace(tmp, out)
    return out


def delete_all_data(base: Path) -> None:
    """Remove recorded data and metadata (config with the pseudonymous id is kept)."""
    base = Path(base)
    shutil.rmtree(base / "data", ignore_errors=True)
    try:
        (base / "metadata.jsonl").unlink()
    except FileNotFoundError:
        pass
