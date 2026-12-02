"""Optional 'start with Windows' via a shortcut in the user's Startup folder (off by default)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

LINK_NAME = "MouseRecorder (research).lnk"
CMD_NAME = "MouseRecorder (research).cmd"
CREATE_NO_WINDOW = 0x08000000


def startup_folder(api=None) -> Path:
    if api is not None:
        p = api.special_folder(0x0007)   # CSIDL_STARTUP
        if p:
            return p
    return Path(os.environ.get("APPDATA", str(Path.home()))) / "Microsoft/Windows/Start Menu/Programs/Startup"


def launch_target() -> tuple[str, str, str]:
    """(target, arguments, working dir) that starts the recorder minimised."""
    if getattr(sys, "frozen", False):
        exe = sys.executable
        return exe, "--minimized", str(Path(exe).parent)
    pyw = Path(sys.executable).with_name("pythonw.exe")
    interp = str(pyw if pyw.exists() else sys.executable)
    root = Path(__file__).resolve().parent.parent
    return interp, f'"{root / "MouseRecorder.pyw"}" --minimized', str(root)


def is_enabled(api=None) -> bool:
    folder = startup_folder(api)
    return (folder / LINK_NAME).exists() or (folder / CMD_NAME).exists()


def _ps_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def enable(api=None) -> Path:
    folder = startup_folder(api)
    folder.mkdir(parents=True, exist_ok=True)
    target, args, cwd = launch_target()
    link = folder / LINK_NAME
    script = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut({_ps_quote(str(link))});"
              f"$s.TargetPath={_ps_quote(target)};$s.Arguments={_ps_quote(args)};"
              f"$s.WorkingDirectory={_ps_quote(cwd)};$s.WindowStyle=7;$s.Save()")
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                       check=True, timeout=20, creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
                       capture_output=True)
        if link.exists():
            return link
    except (OSError, subprocess.SubprocessError):
        pass
    cmd = folder / CMD_NAME          # fallback: tiny launcher script
    cmd.write_text(f'@echo off\r\ncd /d "{cwd}"\r\nstart "" "{target}" {args}\r\n', encoding="utf-8")
    return cmd


def disable(api=None) -> None:
    folder = startup_folder(api)
    for name in (LINK_NAME, CMD_NAME):
        try:
            (folder / name).unlink()
        except FileNotFoundError:
            pass
