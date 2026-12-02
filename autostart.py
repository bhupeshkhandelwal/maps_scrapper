"""Launch-at-login helpers for macOS (LaunchAgent) and Windows (HKCU Run key)."""

import os
import sys

from config import APP_NAME, FROZEN

_LABEL = "com.mapsscraper.desktop"
_PLIST = os.path.expanduser(f"~/Library/LaunchAgents/{_LABEL}.plist")
_WIN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _command() -> list:
    """Command line that starts the app."""
    launcher = os.environ.get("MAPSSCRAPER_LAUNCHER")  # set by the desktop shell
    if launcher:
        return [launcher, "--background"]
    if FROZEN:
        return [sys.executable, "--background"]
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.py")
    exe = sys.executable
    if sys.platform == "win32":  # pythonw = no console window
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        exe = w if os.path.exists(w) else exe
    return [exe, script, "--background"]


def is_enabled() -> bool:
    if sys.platform == "darwin":
        return os.path.exists(_PLIST)
    if sys.platform == "win32":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _WIN_KEY) as k:
                winreg.QueryValueEx(k, APP_NAME)
            return True
        except OSError:
            return False
    return False


def set_enabled(enabled: bool) -> None:
    if sys.platform == "darwin":
        if not enabled:
            if os.path.exists(_PLIST):
                os.remove(_PLIST)
            return
        from xml.sax.saxutils import escape
        args = "".join(f"\n    <string>{escape(a)}</string>" for a in _command())
        os.makedirs(os.path.dirname(_PLIST), exist_ok=True)
        with open(_PLIST, "w", encoding="utf-8") as f:
            f.write(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{_LABEL}</string>
  <key>ProgramArguments</key>
  <array>{args}
  </array>
  <key>RunAtLoad</key><true/>
</dict>
</plist>
""")
    elif sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _WIN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                cmd = " ".join(f'"{a}"' for a in _command())
                winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(k, APP_NAME)
                except FileNotFoundError:
                    pass
