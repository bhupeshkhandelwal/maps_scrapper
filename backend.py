"""
Maps Scraper backend — headless server started by the desktop shell (Electron).

    backend --port 5050 --parent-pid 1234

Serves the dashboard + API on 127.0.0.1 and runs the scraper in the background.
Stops gracefully (progress saved, Chrome closed) on POST /api/shutdown (needs the
X-Token header = MAPSSCRAPER_TOKEN env) or when the parent process disappears.
"""

import argparse
import os
import sys
import threading
import time

# Windowed builds have no console: stdout/stderr are None
for _n in ("stdout", "stderr"):
    if getattr(sys, _n) is None:
        setattr(sys, _n, open(os.devnull, "w"))

import psutil
from flask import jsonify, request

import dashboard
from config import LOGS_DIR, ensure_dirs, load_settings
from orchestrator import cleanup_chrome, load_queue

TOKEN = os.environ.get("MAPSSCRAPER_TOKEN", "")
_shutting_down = threading.Event()


class _NullLog:
    def debug(self, *a, **k):
        pass


def graceful_exit(*_):
    """Stop the run (checkpoint saved), kill leftover Chrome, exit the process."""
    if _shutting_down.is_set():
        return
    _shutting_down.set()

    def _go():
        try:
            dashboard.shutdown_scraper(timeout=120)
            cleanup_chrome(_NullLog())
        finally:
            os._exit(0)

    threading.Thread(target=_go, daemon=True).start()


@dashboard.app.route("/api/shutdown", methods=["POST"])
def api_shutdown():
    if not TOKEN or request.headers.get("X-Token") != TOKEN:
        return jsonify({"error": "forbidden"}), 403
    graceful_exit()
    return jsonify({"status": "shutting_down"}), 202


def _watch_parent(pid: int):
    """If the desktop shell dies without telling us, stop instead of scraping invisibly."""
    while True:
        time.sleep(3)
        if not psutil.pid_exists(pid):
            graceful_exit()
            return


def _maybe_auto_resume():
    if not load_settings()["auto_resume"]:
        return
    if dashboard.resumable():
        opts = load_queue().get("options") or {}
        dashboard.start_run(
            [], workers=opts.get("workers", 3), batch_size=opts.get("batch_size", 100),
            test=opts.get("test", False), resume=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5050)
    ap.add_argument("--parent-pid", type=int, default=0)
    args = ap.parse_args()

    ensure_dirs(LOGS_DIR)
    dashboard.PORT = args.port
    if args.parent_pid:
        threading.Thread(target=_watch_parent, args=(args.parent_pid,), daemon=True).start()
    _maybe_auto_resume()

    from waitress import serve
    print(f"READY port={args.port}", flush=True)
    serve(dashboard.app, host="127.0.0.1", port=args.port, threads=8, _quiet=True)


if __name__ == "__main__":
    main()
