"""
Dashboard — Web UI for the Google Maps scraper.
================================================
Run:  python dashboard.py
Open:  http://localhost:5000
"""

import json
import os
import threading
import time

from flask import Flask, jsonify, render_template, request, send_file

from config import (
    LOGS_DIR, OUTPUT_DIR, ensure_dirs, list_all_states, load_pincodes,
    setup_logger, state_checkpoint_path, state_excel_path, state_log_path,
)
from orchestrator import load_queue, save_queue, QUEUE_FILE

app = Flask(__name__)

# ── Global scraper state ──────────────────────────────────────────

_scraper_thread = None
_stop_event = threading.Event()
_run_status = {"running": False, "started_at": None, "error": None}
_status_lock = threading.Lock()


def _run_scraper_thread(states, workers, batch_size, test):
    """Background thread that runs the orchestrator."""
    from orchestrator import run_orchestrator

    with _status_lock:
        _run_status["running"] = True
        _run_status["started_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _run_status["error"] = None

    try:
        _stop_event.clear()
        run_orchestrator(
            states=states,
            workers=workers,
            batch_size=batch_size,
            test=test,
            stop_event=_stop_event,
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


@app.route("/api/status")
def api_status():
    """Full status: queue + per-state progress + run state."""
    q = load_queue()

    # Per-state details from checkpoints
    state_details = {}
    all_states = set(q.get("pending", []) + q.get("completed", []) + list(q.get("failed", {}).keys()))
    if q.get("in_progress"):
        all_states.add(q["in_progress"])

    for state in all_states:
        cp_path = state_checkpoint_path(state)
        detail = {"records": 0, "tasks_done": 0}
        if os.path.exists(cp_path):
            try:
                with open(cp_path) as f:
                    cp = json.load(f)
                detail["records"] = cp.get("total_records", len(cp.get("rows", [])))
                detail["tasks_done"] = len(cp.get("done_keys", []))
                detail["saved_at"] = cp.get("saved_at", "")
            except Exception:
                pass
        detail["has_excel"] = os.path.exists(state_excel_path(state))
        detail["has_log"] = os.path.exists(state_log_path(state))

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
            "updated_at": q.get("updated_at"),
        },
        "states": state_details,
        "runner": run,
    })


@app.route("/api/start", methods=["POST"])
def api_start():
    """Start the scraper."""
    global _scraper_thread

    with _status_lock:
        if _run_status["running"]:
            return jsonify({"error": "Scraper is already running"}), 409

    data = request.json or {}
    states = data.get("states", [])
    workers = int(data.get("workers", 3))
    batch_size = int(data.get("batch_size", 100))
    test = bool(data.get("test", False))
    resume = bool(data.get("resume", False))

    if not states and not resume:
        return jsonify({"error": "No states selected"}), 400

    if resume:
        # For resume, load existing queue
        from orchestrator import init_queue
        q = load_queue()
        if q.get("failed"):
            retry = list(q["failed"].keys())
            q["pending"] = retry + q.get("pending", [])
            q["failed"] = {}
        if q.get("in_progress"):
            q["pending"].insert(0, q["in_progress"])
            q["in_progress"] = None
        save_queue(q)
        states = q.get("pending", [])

    _scraper_thread = threading.Thread(
        target=_run_scraper_thread,
        args=(states, workers, batch_size, test),
        daemon=True,
    )
    _scraper_thread.start()

    return jsonify({"status": "started", "states": states})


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
    log_path = state_log_path(state)

    if not os.path.exists(log_path):
        return jsonify({"lines": [], "state": state})

    try:
        with open(log_path) as f:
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
        with open(log_path) as f:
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
    path = state_excel_path(state)
    if not os.path.exists(path):
        return jsonify({"error": f"No output file for {state}"}), 404
    return send_file(path, as_attachment=True,
                     download_name=f"{state}_Electric_Shops.xlsx")


# ── Main ──────────────────────────────────────────────────────────

if __name__ == "__main__":
    ensure_dirs(LOGS_DIR, OUTPUT_DIR)
    app.run(host="0.0.0.0", port=5050, debug=False)
