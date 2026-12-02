"""Application glue: consent -> recorder thread -> small Tk control window.

Run ``python -m mouse_recorder`` (or MouseRecorder.exe).  Options:
  --minimized          start minimised (used by the optional autostart shortcut)
  --headless SECONDS   record without a window for N seconds (needs prior consent)
  --selftest OUTFILE   run the offline self-test (no recording) and write the result
  --data-dir PATH      use another data folder (testing)
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import platform
import sys
import time
import traceback
from pathlib import Path

from . import APP_NAME, __version__, texts
from .schema import META_SCHEMA
from .storage import (Config, DailyJsonlWriter, append_json_line, default_base_dir, delete_all_data,
                      export_zip, utc_now_iso)

SETTINGS_RECHECK_S = 600


def log_error(base: Path, msg: str) -> None:
    try:
        base.mkdir(parents=True, exist_ok=True)
        with open(base / "recorder.log", "a", encoding="utf-8") as fh:
            fh.write(f"{utc_now_iso()} {msg}\n")
    except OSError:
        pass


class Recorder:
    """Everything except the GUI: config, writer, sampler, metadata."""

    def __init__(self, base: Path, api):
        from .sampler import Sampler, Session
        self.base = Path(base)
        self.api = api
        self.config = Config(self.base)
        self.writer = DailyJsonlWriter(self.base / "data")
        self.writer.load_existing_counts()
        self.session = Session()
        self.meta_path = self.base / "metadata.jsonl"
        self.timer_ok = False
        self._settings = None
        self._settings_checked = 0.0
        self.sampler = Sampler(api, self.writer, self.session, self.config.participant_id,
                               self.config.participant_code, on_meta=self.meta)

    def meta(self, extra: dict) -> None:
        rec = {"schema": META_SCHEMA, "session": self.session.id,
               "session_started_utc": self.session.started_utc, "utc": utc_now_iso(),
               "participant_id": self.config.participant_id,
               "participant_code": self.config.participant_code, "recorder_version": __version__}
        rec.update(extra)
        append_json_line(self.meta_path, rec)

    def start(self) -> None:
        self.timer_ok = self.api.begin_timer_resolution(1)
        self._settings = self.api.pointer_settings()
        self._settings_checked = time.time()
        mons = self.api.monitors()
        self.meta({"kind": "session_start", "nominal_hz": 50, "os": platform.system(),
                   "os_release": platform.release(), "os_version": platform.version(),
                   "python_version": platform.python_version(),
                   "frozen": bool(getattr(sys, "frozen", False)),
                   "dpi_awareness": self.api.awareness, "monitors": mons,
                   "virtual_logical_width": round(sum(m["logical_width"] for m in mons), 1) if mons else None,
                   "timer_resolution_ms": 1 if self.timer_ok else None,
                   "consent_utc": self.config.data.get("consent_utc"),
                   "input_device": self.config.data.get("input_device", "unknown"), **self._settings})
        self.sampler.start()

    def periodic(self) -> None:
        if time.time() - self._settings_checked > SETTINGS_RECHECK_S:
            self._settings_checked = time.time()
            now = self.api.pointer_settings()
            if now != self._settings:
                self._settings = now
                self.meta({"kind": "settings_change", "monitors": self.api.monitors(), **now})

    def stop(self) -> None:
        if getattr(self, "_stopped", False):
            return
        self._stopped = True
        self.sampler.stop()
        try:
            self.meta({"kind": "session_end", "poll_stats": self.sampler.poll_stats()})
        except OSError:
            pass
        if self.timer_ok:
            self.api.end_timer_resolution(1)

    def strokes_today(self) -> int:
        return self.writer.count_for_day(_dt.datetime.now().strftime("%Y-%m-%d"))

    def desktop(self) -> Path:
        p = self.api.special_folder(0x0010)
        return p if p else Path.home() / "Desktop"

    def export(self) -> Path:
        self.writer.flush()
        return export_zip(self.base, self.desktop(), self.config.participant_id,
                          self.config.participant_code)

    def delete_data(self) -> None:
        self.sampler.set_paused(True)
        self.writer.flush()
        delete_all_data(self.base)
        self.writer.counts_today.clear()
        self.writer.folder.mkdir(parents=True, exist_ok=True)


# ----------------------------------------------------------------------------- GUI
def run_gui(rec_factory, base: Path, api, minimized: bool) -> int:
    import tkinter as tk
    from tkinter import messagebox

    from . import autostart

    config = Config(base)
    root = tk.Tk()
    root.title("Mouse Recorder (research)")
    root.resizable(False, False)
    state: dict = {"rec": None}

    def consent_screen() -> None:
        frame = tk.Frame(root, padx=12, pady=12)
        frame.pack(fill="both", expand=True)
        box = tk.Text(frame, width=78, height=30, wrap="word", font=("Segoe UI", 10))
        box.tag_configure("he", justify="right")
        box.tag_configure("en", justify="left")
        box.insert("end", texts.CONSENT_HE.format(data_dir=base), "he")
        box.insert("end", "\n" + "-" * 60 + "\n\n")
        box.insert("end", texts.CONSENT_EN.format(data_dir=base), "en")
        box.configure(state="disabled")
        box.pack(fill="both", expand=True)
        tk.Label(frame, text=texts.CODE_LABEL).pack(anchor="e", pady=(8, 0))
        code = tk.Entry(frame, width=24, justify="center")
        code.insert(0, config.participant_code)
        code.pack(anchor="e")
        tk.Label(frame, text=texts.DEVICE_LABEL).pack(anchor="e", pady=(8, 0))
        device = tk.StringVar(value=config.data.get("input_device", "unknown"))
        drow = tk.Frame(frame)
        drow.pack(anchor="e")
        for value, label in texts.DEVICES:
            tk.Radiobutton(drow, text=label, value=value, variable=device).pack(side="right")
        agree = tk.BooleanVar(value=False)
        tk.Checkbutton(frame, text=f"{texts.AGREE_HE} / {texts.AGREE_EN}", variable=agree,
                       command=lambda: start_btn.configure(state="normal" if agree.get() else "disabled")
                       ).pack(anchor="e", pady=6)
        row = tk.Frame(frame)
        row.pack(fill="x")

        def accept():
            config.set(consent_utc=utc_now_iso(), participant_code=code.get().strip()[:40],
                       consent_version=__version__, input_device=device.get())
            frame.destroy()
            main_screen()

        start_btn = tk.Button(row, text=texts.START, state="disabled", command=accept)
        start_btn.pack(side="right")
        tk.Button(row, text=texts.DECLINE, command=root.destroy).pack(side="left")

    def main_screen() -> None:
        rec = state["rec"] = rec_factory()
        rec.start()
        frame = tk.Frame(root, padx=14, pady=12)
        frame.pack()
        status = tk.Label(frame, font=("Segoe UI", 12, "bold"))
        status.pack(pady=(0, 4))
        tk.Label(frame, text=f"מזהה משתתף / Participant ID: {rec.config.participant_id}"
                 + (f"   ({rec.config.participant_code})" if rec.config.participant_code else "")).pack()
        count = tk.Label(frame)
        count.pack(pady=4)

        def toggle():
            rec.sampler.set_paused(not rec.sampler.paused)
            refresh()

        pause_btn = tk.Button(frame, width=34, command=toggle)
        pause_btn.pack(pady=2)

        def do_export():
            try:
                path = rec.export()
                messagebox.showinfo(APP_NAME, texts.EXPORTED.format(path=path))
            except Exception as exc:   # show, log, keep running
                log_error(base, "export failed: " + repr(exc))
                messagebox.showerror(APP_NAME, repr(exc))

        tk.Button(frame, text=texts.EXPORT, width=34, command=do_export).pack(pady=2)
        tk.Button(frame, text=texts.OPEN_FOLDER, width=34,
                  command=lambda: os.startfile(str(base)) if hasattr(os, "startfile") else None).pack(pady=2)

        def do_delete():
            if messagebox.askyesno(APP_NAME, texts.CONFIRM_DELETE):
                rec.delete_data()
                messagebox.showinfo(APP_NAME, texts.DELETED)
                refresh()

        tk.Button(frame, text=texts.DELETE, width=34, command=do_delete).pack(pady=2)
        auto = tk.BooleanVar(value=autostart.is_enabled(api))

        def toggle_auto():
            try:
                autostart.enable(api) if auto.get() else autostart.disable(api)
            except Exception as exc:
                log_error(base, "autostart failed: " + repr(exc))
                auto.set(autostart.is_enabled(api))

        tk.Checkbutton(frame, text=texts.AUTOSTART, variable=auto, command=toggle_auto).pack(pady=4)
        tk.Button(frame, text=texts.QUIT, width=34, command=quit_app).pack(pady=(6, 2))
        tk.Label(frame, text=texts.CLOSE_HINT, fg="#555", wraplength=330, justify="center").pack(pady=(6, 0))

        def refresh():
            paused = rec.sampler.paused
            status.configure(text=texts.STATUS_PAUSED if paused else texts.STATUS_REC,
                             fg="#a60" if paused else "#080")
            pause_btn.configure(text=texts.RESUME if paused else texts.PAUSE)
            count.configure(text=texts.TODAY.format(n=rec.strokes_today()))

        def tick():
            try:
                refresh()
                rec.periodic()
            except Exception as exc:
                log_error(base, "tick: " + repr(exc))
            root.after(1000, tick)

        tick()
        if minimized:
            root.iconify()

    def quit_app():
        rec = state["rec"]
        if rec is not None:
            rec.stop()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", lambda: root.iconify() if state["rec"] else root.destroy())
    if config.consented:
        main_screen()
    else:
        consent_screen()
    try:
        root.mainloop()
    finally:
        if state["rec"] is not None and root is not None:
            try:
                state["rec"].stop()
            except Exception:
                pass
    return 0


# ----------------------------------------------------------------------------- self-test
def selftest(out: Path) -> int:
    """Offline check that the frozen build contains a working feature pipeline."""
    import math
    from .features import StrokeSegmenter
    from .schema import find_forbidden_keys, stroke_record, validate_stroke_record
    strokes = []
    seg = StrokeSegmenter(strokes.append)
    t = 0.0
    for _ in range(6):
        for _ in range(20):
            t += 0.02
            seg.add(t, 100.0, 100.0)
        for k in range(1, 31):
            t += 0.02
            u = k / 30
            s = 10 * u**3 - 15 * u**4 + 6 * u**5
            seg.add(t, 100.0 + 300 * s, 100.0 + 40 * math.sin(math.pi * u))
    seg.flush()
    problems = []
    for s in strokes:
        rec = stroke_record(s, session="00000000-0000-4000-8000-000000000000",
                            session_started_utc=utc_now_iso(), participant_id="P-00000000",
                            participant_code="", display_scale=1.0)
        problems += validate_stroke_record(rec) + find_forbidden_keys(rec)
    ok = len(strokes) == 6 and not problems
    result = {"ok": ok, "strokes": len(strokes), "problems": problems, "version": __version__,
              "platform": platform.platform()}
    if sys.platform == "win32":
        try:
            from .win32 import load_api
            api = load_api()
            result["dpi_awareness"] = api.set_dpi_awareness()
            result["pointer_settings"] = api.pointer_settings()
            result["monitors"] = len(api.monitors())
            result["cursor_ok"] = api.get_cursor_pos() is not None   # value itself not kept
        except Exception as exc:
            result["win32_error"] = repr(exc)
            ok = result["ok"] = False
    Path(out).write_text(json.dumps(result, indent=2), encoding="utf-8")
    return 0 if ok else 1


# ----------------------------------------------------------------------------- main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog=APP_NAME)
    ap.add_argument("--minimized", action="store_true")
    ap.add_argument("--headless", type=float, metavar="SECONDS")
    ap.add_argument("--selftest", metavar="OUTFILE")
    ap.add_argument("--data-dir")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest(Path(args.selftest))
    base = Path(args.data_dir) if args.data_dir else default_base_dir()
    from .win32 import load_api
    api = load_api()
    api.set_dpi_awareness()          # must happen before any window is created
    if not api.acquire_single_instance():
        try:
            import tkinter as tk
            from tkinter import messagebox
            r = tk.Tk(); r.withdraw(); messagebox.showinfo(APP_NAME, texts.ALREADY_RUNNING); r.destroy()
        except Exception:
            pass
        return 0
    try:
        if args.headless:
            if not Config(base).consented:
                print("consent has not been given yet: run the program with its window first")
                return 2
            rec = Recorder(base, api)
            rec.start()
            try:
                time.sleep(args.headless)
            finally:
                rec.stop()
            print(f"recorded {rec.sampler.strokes_this_run} strokes into {base / 'data'}")
            return 0
        return run_gui(lambda: Recorder(base, api), base, api, args.minimized)
    except Exception:
        log_error(base, traceback.format_exc())
        raise
