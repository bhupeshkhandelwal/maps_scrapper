"""
Maps Scraper — desktop app (system-tray) entry point.

Runs the dashboard server + scraper in the background. Closing the browser tab
does NOT stop anything; use  Tray icon -> Quit  to stop (progress is saved).

    python app.py              # open dashboard + tray icon
    python app.py --background # tray icon only (used for launch-at-login)
"""

import json
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

# Windowed builds have no console: stdout/stderr are None
for _n in ("stdout", "stderr"):
    if getattr(sys, _n) is None:
        setattr(sys, _n, open(os.devnull, "w"))

import pystray
from PIL import Image, ImageDraw

import autostart
import dashboard
from config import (
    APP_NAME, INSTANCE_FILE, LOGS_DIR, ensure_dirs, load_settings, save_settings,
)
from orchestrator import load_queue, cleanup_chrome

BASE_PORT = 5050
_quitting = False


# ── Single instance ───────────────────────────────────────────────

def _ping(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=2) as r:
            return json.load(r).get("app") == dashboard.APP_ID
    except Exception:
        return False


def _running_instance_port():
    try:
        with open(INSTANCE_FILE, encoding="utf-8") as f:
            port = int(json.load(f)["port"])
        return port if _ping(port) else None
    except Exception:
        return None


def _free_port(start: int) -> int:
    for port in range(start, start + 20):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("No free port between %d and %d" % (start, start + 19))


# ── Server ────────────────────────────────────────────────────────

def _serve(port: int):
    from waitress import serve
    serve(dashboard.app, host="127.0.0.1", port=port, threads=8, _quiet=True)


def _wait_ready(port: int, timeout: float = 15) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if _ping(port):
            return True
        time.sleep(0.2)
    return False


# ── Tray ──────────────────────────────────────────────────────────

def _make_icon(active: bool) -> Image.Image:
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    color = (52, 211, 153, 255) if active else (79, 143, 247, 255)
    d.ellipse((12, 6, 52, 46), fill=color)                 # map pin head
    d.polygon([(18, 38), (46, 38), (32, 60)], fill=color)  # pin point
    d.ellipse((24, 18, 40, 34), fill=(15, 17, 23, 255))    # hole
    return img


def _status_text(_item=None) -> str:
    if _quitting:
        return "Stopping…"
    if dashboard.is_running():
        cur = load_queue().get("in_progress")
        return f"Running: {cur}" if cur else "Running"
    return "Idle"


def _open_dashboard(*_):
    webbrowser.open(f"http://127.0.0.1:{dashboard.PORT}")


def _toggle_login(icon, item):
    new = not autostart.is_enabled()
    try:
        autostart.set_enabled(new)
        s = load_settings()
        s["launch_at_login"] = new
        save_settings(s)
    except Exception as e:
        icon.notify(f"Could not change launch at login: {e}", APP_NAME)


def _quit(icon):
    global _quitting
    _quitting = True
    icon.title = f"{APP_NAME} — stopping…"
    icon.update_menu()
    dashboard.shutdown_scraper(timeout=120)  # saves checkpoints, workers quit Chrome
    cleanup_chrome(_NullLog())
    try:
        os.remove(INSTANCE_FILE)
    except OSError:
        pass
    icon.stop()


class _NullLog:
    def debug(self, *a, **k):
        pass


def _on_quit(icon, item):
    threading.Thread(target=_quit, args=(icon,), daemon=True).start()


def _watch(icon):
    """Keep tray icon/menu in sync; notify when a run finishes."""
    was_running = False
    while not _quitting:
        running = dashboard.is_running()
        if running != was_running:
            icon.icon = _make_icon(running)
            if was_running and not running:
                err = dashboard._run_status.get("error")
                try:
                    icon.notify(f"Scrape failed: {err}" if err else
                                "Scrape finished or stopped. Open the dashboard for results.",
                                APP_NAME)
                except Exception:
                    pass
            was_running = running
        icon.title = f"{APP_NAME} — {_status_text()}"
        try:
            icon.update_menu()
        except Exception:
            pass
        time.sleep(3)


def _keep_awake_mac():
    """Stop macOS App Nap from throttling the scraper while the app is hidden."""
    if sys.platform != "darwin":
        return
    try:
        from Foundation import NSProcessInfo
        return NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
            0x00FFFFFF, "Scraping in background")  # user-initiated, system may still sleep
    except Exception:
        return None


def _maybe_auto_resume():
    if not load_settings()["auto_resume"]:
        return
    if dashboard.resumable():
        opts = load_queue().get("options") or {}
        dashboard.start_run(
            [], workers=opts.get("workers", 3), batch_size=opts.get("batch_size", 100),
            test=opts.get("test", False), resume=True)


def main():
    ensure_dirs(LOGS_DIR)
    background = "--background" in sys.argv

    port = _running_instance_port()
    if port:  # already running: just show it
        if not background:
            webbrowser.open(f"http://127.0.0.1:{port}")
        return

    port = _free_port(BASE_PORT)
    dashboard.PORT = port
    with open(INSTANCE_FILE, "w", encoding="utf-8") as f:
        json.dump({"port": port, "pid": os.getpid()}, f)

    threading.Thread(target=_serve, args=(port,), daemon=True).start()
    if not _wait_ready(port):
        raise RuntimeError("Dashboard server failed to start")

    _nap = _keep_awake_mac()  # noqa: F841 (keep reference alive)
    _maybe_auto_resume()

    menu = pystray.Menu(
        pystray.MenuItem(_status_text, None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Open Dashboard", _open_dashboard, default=True),
        pystray.MenuItem("Launch at login", _toggle_login,
                         checked=lambda item: autostart.is_enabled()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit (stops scraping)", _on_quit),
    )
    icon = pystray.Icon(APP_NAME, _make_icon(False), APP_NAME, menu)

    def setup(ic):
        ic.visible = True
        threading.Thread(target=_watch, args=(ic,), daemon=True).start()
        if not background:
            _open_dashboard()

    icon.run(setup)  # blocks on the main thread (required on macOS)


if __name__ == "__main__":
    main()
