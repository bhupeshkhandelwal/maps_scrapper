"""
Dashboard — Web UI for the Google Maps scraper.
================================================
Run:  python dashboard.py
Open:  http://localhost:5050
"""

import json
import os
import subprocess
import sys
import threading
import time

from flask import Flask, jsonify, render_template, request, send_file

import autostart
from config import (
    LOGS_DIR, RESOURCE_DIR, ensure_dirs, list_all_states, load_pincodes,
    state_checkpoint_path, state_excel_path, state_log_path,
    load_presets, save_presets, load_settings, save_settings,
    get_output_dir, validate_output_dir,
)
from orchestrator import load_queue, save_queue, QUEUE_FILE

app = Flask(__name__, template_folder=os.path.join(RESOURCE_DIR, "templates"))

APP_ID = "mapsscraper"
PORT = 5050  # overwritten by app.py if the port is busy
_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


@app.before_request
def _local_only():
    """Block DNS-rebinding and cross-site requests to this local control panel."""
    raw = request.host or ""
    host = raw.split("]")[0] + "]" if raw.startswith("[") else raw.split(":")[0]
    if host not in _ALLOWED_HOSTS:
        return jsonify({"error": "forbidden host"}), 403
    origin = request.headers.get("Origin")
    if origin and request.method != "GET":
        o = origin.split("://", 1)[-1]
        if o != request.host:
            return jsonify({"error": "forbidden origin"}), 403


@app.route("/api/ping")
def api_ping():
    return jsonify({"app": APP_ID})

# ── Global scraper state ──────────────────────────────────────────

_scraper_thread = None
_stop_event = threading.Event()
_run_status = {"running": False, "started_at": None, "error": None,
               "job_name": None, "queries": None}
_status_lock = threading.Lock()


def is_running() -> bool:
    with _status_lock:
        return bool(_run_status["running"])


def shutdown_scraper(timeout: float = 90) -> bool:
    """Ask the run to stop (progress is checkpointed) and wait. True if it stopped."""
    _stop_event.set()
    t = _scraper_thread
    if t is not None and t.is_alive():
        t.join(timeout)
        return not t.is_alive()
    return True


def start_run(states, workers=3, batch_size=100, test=False, queries=None,
              job_name=None, selection=None, resume=False):
    """Start the orchestrator in a background thread. Returns (ok, error)."""
    global _scraper_thread
    with _status_lock:
        if _run_status["running"]:
            return False, "Scraper is already running"
        _run_status["running"] = True  # reserve before the thread starts
    _stop_event.clear()
    _scraper_thread = threading.Thread(
        target=_run_scraper_thread,
        args=(states, workers, batch_size, test, queries, job_name, selection, resume),
        daemon=True,
    )
    _scraper_thread.start()
    return True, None


def resumable() -> bool:
    q = load_queue()
    return bool(q.get("pending") or q.get("in_progress") or q.get("failed"))


def _run_scraper_thread(states, workers, batch_size, test, queries, job_name,
                        selection=None, resume=False):
    """Background thread that runs the orchestrator."""
    from orchestrator import run_orchestrator

    with _status_lock:
        _run_status["running"] = True
        _run_status["started_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _run_status["error"] = None
        _run_status["job_name"] = job_name
        _run_status["queries"] = queries

    try:
        run_orchestrator(
            states=states,
            workers=workers,
            batch_size=batch_size,
            test=test,
            stop_event=_stop_event,
            queries=queries,
            job_name=job_name,
            selection=selection,
            resume=resume,
        )
    except Exception as e:
        with _status_lock:
            _run_status["error"] = str(e)
    finally:
        with _status_lock:
            _run_status["running"] = False


# ── Routes ────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("dashboard.html")


@app.route("/api/states")
def api_states():
    """List all available states with pincode counts."""
    all_pincodes = load_pincodes()
    states = []
    for s in sorted(all_pincodes.keys()):
        total_pins = sum(len(pins) for _, pins in all_pincodes[s])
        districts = len(all_pincodes[s])
        states.append({
            "name": s,
            "districts": districts,
            "pincodes": total_pins,
        })
    return jsonify(states)


_geo_cache = None


@app.route("/api/geo")
def api_geo():
    """Whole built-in hierarchy: states -> districts -> pincodes (for the picker)."""
    global _geo_cache
    if _geo_cache is None:
        data = load_pincodes()
        _geo_cache = [
            {"name": s, "districts": [{"name": d, "pins": pins} for d, pins in data[s]]}
            for s in sorted(data)
        ]
    return jsonify(_geo_cache)


@app.route("/api/districts/<state>")
def api_districts(state):
    """Districts and pincodes of one state (for narrowing the scope)."""
    data = load_pincodes(states=[state]).get(state)
    if data is None:
        return jsonify({"error": "unknown state"}), 404
    return jsonify([{"district": d, "pincodes": pins} for d, pins in data])


@app.route("/api/settings")
def api_get_settings():
    s = load_settings()
    s["output_dir_effective"] = get_output_dir()
    s["launch_at_login"] = autostart.is_enabled()
    return jsonify(s)


@app.route("/api/settings", methods=["POST"])
def api_set_settings():
    data = request.json or {}
    s = load_settings()
    if "output_dir" in data:
        if is_running():
            return jsonify({"error": "Stop the scraper before changing the output folder"}), 409
        err = validate_output_dir(str(data["output_dir"]))
        if err:
            return jsonify({"error": err}), 400
        s["output_dir"] = str(data["output_dir"]).strip()
    for key in ("headless", "auto_resume"):
        if key in data:
            s[key] = bool(data[key])
    if "launch_at_login" in data:
        try:
            autostart.set_enabled(bool(data["launch_at_login"]))
            s["launch_at_login"] = bool(data["launch_at_login"])
        except Exception as e:
            return jsonify({"error": f"Could not change launch at login: {e}"}), 500
    save_settings(s)
    return api_get_settings()


@app.route("/api/open-output", methods=["POST"])
def api_open_output():
    path = get_output_dir()
    os.makedirs(path, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(path)  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])
    return jsonify({"status": "opened", "path": path})


@app.route("/api/presets")
def api_presets():
    """Get all saved query presets."""
    return jsonify(load_presets())


@app.route("/api/presets", methods=["POST"])
def api_save_preset():
    """Save or update a query preset."""
    data = request.json or {}
    name = data.get("name", "").strip()
    queries = data.get("queries", [])

    if not name or not queries:
        return jsonify({"error": "Name and queries required"}), 400

    presets = load_presets()
    presets[name] = queries
    save_presets(presets)
    return jsonify({"status": "saved", "name": name})


@app.route("/api/presets/<name>", methods=["DELETE"])
def api_delete_preset(name):
    """Delete a query preset."""
    presets = load_presets()
    if name in presets:
        del presets[name]
        save_presets(presets)
    return jsonify({"status": "deleted"})


_progress_cache = {}


def _read_progress(cp_path: str):
    """records / tasks_done / saved_at for a state, without re-parsing big checkpoints."""
    side = cp_path + ".progress"
    try:
        if os.path.exists(side):
            with open(side, encoding="utf-8") as f:
                p = json.load(f)
            return {"records": p.get("records", 0), "tasks_done": p.get("tasks_done", 0),
                    "saved_at": p.get("saved_at", "")}
        if not os.path.exists(cp_path):
            return None
        key = (os.path.getmtime(cp_path), os.path.getsize(cp_path))
        hit = _progress_cache.get(cp_path)
        if hit and hit[0] == key:
            return hit[1]
        with open(cp_path, encoding="utf-8") as f:   # old checkpoint without sidecar
            cp = json.load(f)
        info = {"records": cp.get("total_records", len(cp.get("rows", []))),
                "tasks_done": len(cp.get("done_keys", [])),
                "saved_at": cp.get("saved_at", "")}
        _progress_cache[cp_path] = (key, info)
        return info
    except Exception:
        return None


@app.route("/api/status")
def api_status():
    """Full status: queue + per-state progress + run state."""
    q = load_queue()
    job_name = q.get("job_name")

    # Per-state details from checkpoints
    state_details = {}
    all_states = set(q.get("pending", []) + q.get("completed", []) + list(q.get("failed", {}).keys()))
    if q.get("in_progress"):
        all_states.add(q["in_progress"])

    for state in all_states:
        cp_path = state_checkpoint_path(state, job_name)
        detail = {"records": 0, "tasks_done": 0}
        info = _read_progress(cp_path)
        if info:
            detail.update(info)
        detail["has_excel"] = os.path.exists(state_excel_path(state, job_name))
        detail["has_log"] = os.path.exists(state_log_path(state, job_name))

        # Determine status
        if state == q.get("in_progress"):
            detail["status"] = "in_progress"
        elif state in q.get("completed", []):
            detail["status"] = "completed"
        elif state in q.get("failed", {}):
            detail["status"] = "failed"
            detail["error"] = q["failed"][state]
        else:
            detail["status"] = "pending"

        state_details[state] = detail

    with _status_lock:
        run = dict(_run_status)

    return jsonify({
        "queue": {
            "pending": q.get("pending", []),
            "in_progress": q.get("in_progress"),
            "completed": q.get("completed", []),
            "failed": q.get("failed", {}),
            "job_name": q.get("job_name"),
            "queries": q.get("queries"),
            "updated_at": q.get("updated_at"),
        },
        "states": state_details,
        "runner": run,
    })


@app.route("/api/start", methods=["POST"])
def api_start():
    """Start the scraper."""
    data = request.json or {}
    states = data.get("states", [])
    try:
        workers = max(1, min(10, int(data.get("workers", 3))))
        batch_size = max(10, min(500, int(data.get("batch_size", 100))))
    except (TypeError, ValueError):
        return jsonify({"error": "workers / batch_size must be numbers"}), 400
    test = bool(data.get("test", False))
    resume = bool(data.get("resume", False))
    queries = data.get("queries") or None  # list of search terms
    job_name = (data.get("job_name") or "").strip() or None
    selection = data.get("selection") or None  # {state: {districts, pincodes}}

    if job_name and any(c in job_name for c in '\\/:*?"<>|'):
        return jsonify({"error": "Job name cannot contain \\ / : * ? \" < > |"}), 400
    if selection:
        for st, sel in selection.items():
            try:
                sel["pincodes"] = [int(p) for p in (sel.get("pincodes") or [])]
            except (TypeError, ValueError, AttributeError):
                return jsonify({"error": f"Invalid pincode in {st}"}), 400

    if not states and not resume:
        return jsonify({"error": "No states selected"}), 400

    if resume:
        q = load_queue()
        if not resumable():
            return jsonify({"error": "Nothing to resume"}), 400
        states = q.get("pending", [])

    ok, err = start_run(states, workers, batch_size, test, queries,
                        job_name, selection, resume)
    if not ok:
        return jsonify({"error": err}), 409
    return jsonify({"status": "started", "states": states,
                    "job_name": job_name, "queries": queries})


@app.route("/api/stop", methods=["POST"])
def api_stop():
    """Stop the scraper gracefully (finishes current state)."""
    with _status_lock:
        if not _run_status["running"]:
            return jsonify({"error": "Scraper is not running"}), 409

    _stop_event.set()
    return jsonify({"status": "stop_requested"})


@app.route("/api/reset", methods=["POST"])
def api_reset():
    """Reset the queue so all states can be re-run."""
    with _status_lock:
        if _run_status["running"]:
            return jsonify({"error": "Stop the scraper first"}), 409

    if os.path.exists(QUEUE_FILE):
        os.remove(QUEUE_FILE)
    if os.path.exists(QUEUE_FILE + ".bak"):
        os.remove(QUEUE_FILE + ".bak")
    return jsonify({"status": "queue_reset"})


@app.route("/api/logs/<state>")
def api_logs(state):
    """Get last N lines of a state's log."""
    lines = int(request.args.get("lines", 100))
    q = load_queue()
    job_name = q.get("job_name")
    log_path = state_log_path(state, job_name)

    if not os.path.exists(log_path):
        return jsonify({"lines": [], "state": state})

    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            all_lines = f.readlines()
        return jsonify({
            "lines": [l.rstrip() for l in all_lines[-lines:]],
            "state": state,
            "total_lines": len(all_lines),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/logs/orchestrator")
def api_orchestrator_logs():
    """Get last N lines of orchestrator log."""
    lines = int(request.args.get("lines", 100))
    log_path = os.path.join(LOGS_DIR, "orchestrator.log")

    if not os.path.exists(log_path):
        return jsonify({"lines": []})

    try:
        with open(log_path, encoding="utf-8", errors="replace") as f:
            all_lines = f.readlines()
        return jsonify({
            "lines": [l.rstrip() for l in all_lines[-lines:]],
            "total_lines": len(all_lines),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/download/<state>")
def api_download(state):
    """Download a state's Excel file."""
    q = load_queue()
    job_name = q.get("job_name")
    path = state_excel_path(state, job_name)
    if not os.path.exists(path):
        return jsonify({"error": f"No output file for {state}"}), 404
    label = job_name or "Shops"
    return send_file(path, as_attachment=True,
                     download_name=f"{state}_{label}.xlsx")


# ── Main (standalone, no tray) ───────────────────────────────────

if __name__ == "__main__":
    ensure_dirs(LOGS_DIR)
    app.run(host="127.0.0.1", port=PORT, debug=False)
