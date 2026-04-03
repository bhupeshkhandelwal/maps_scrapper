"""
Orchestrator — runs the scraper state-by-state with queue management.
=====================================================================
Designed for background/server execution.

Usage:
    python orchestrator.py --all                         # All states
    python orchestrator.py --states MAHARASHTRA KARNATAKA
    python orchestrator.py --resume                      # Resume from queue
    python orchestrator.py --status                      # Show queue status
    python orchestrator.py --all --workers 3 --test      # Test mode

Background:
    nohup python orchestrator.py --all --workers 3 > /dev/null 2>&1 &
    screen -dmS scraper python orchestrator.py --all --workers 3
"""

import argparse
import datetime
import gc
import json
import os
import subprocess
import sys
import time

from config import (
    LOGS_DIR, ensure_dirs, load_pincodes, list_all_states,
    setup_logger, state_checkpoint_path, state_excel_path, state_log_path,
)
from scraper import run_state

QUEUE_FILE = os.path.join(LOGS_DIR, "state_queue.json")


def load_queue() -> dict:
    if os.path.exists(QUEUE_FILE):
        try:
            with open(QUEUE_FILE) as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "pending": [],
        "in_progress": None,
        "completed": [],
        "failed": {},
        "updated_at": None,
    }


def save_queue(q: dict):
    ensure_dirs(LOGS_DIR)
    q["updated_at"] = datetime.datetime.now().isoformat()
    tmp = QUEUE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(q, f, indent=2)
    if os.path.exists(QUEUE_FILE):
        os.replace(QUEUE_FILE, QUEUE_FILE + ".bak")
    os.rename(tmp, QUEUE_FILE)


def init_queue(states: list) -> dict:
    """Create a fresh queue with the given states."""
    existing = load_queue()
    already_done = set(existing.get("completed", []))

    q = {
        "pending": [s for s in states if s not in already_done],
        "in_progress": None,
        "completed": list(already_done),
        "failed": existing.get("failed", {}),
        "updated_at": None,
    }
    save_queue(q)
    return q


def cleanup_chrome(logger):
    """Kill orphaned chromedriver/chrome processes."""
    try:
        subprocess.run(["pkill", "-f", "chromedriver"],
                       capture_output=True, timeout=10)
        time.sleep(2)
    except Exception as e:
        logger.debug(f"Chrome cleanup: {e}")


def print_status():
    """Print current queue status."""
    q = load_queue()
    print(f"\n{'=' * 50}")
    print(f"  Scraper Queue Status")
    print(f"  Updated: {q.get('updated_at', 'never')}")
    print(f"{'=' * 50}")
    print(f"  In Progress : {q.get('in_progress', 'none')}")
    print(f"  Pending     : {len(q.get('pending', []))}")
    print(f"  Completed   : {len(q.get('completed', []))}")
    print(f"  Failed      : {len(q.get('failed', {}))}")

    if q.get("completed"):
        print(f"\n  Completed states:")
        for s in q["completed"]:
            print(f"    + {s}")

    if q.get("pending"):
        print(f"\n  Pending states:")
        for s in q["pending"]:
            print(f"    - {s}")

    if q.get("failed"):
        print(f"\n  Failed states:")
        for s, reason in q["failed"].items():
            print(f"    ! {s}: {reason}")

    print()


def run_orchestrator(states: list, workers: int = 3, batch_size: int = 100,
                     test: bool = False, resume: bool = False,
                     stop_event=None):
    """
    Run scraper state-by-state.
    stop_event: optional threading.Event — set it to gracefully stop between states.
    """
    ensure_dirs(LOGS_DIR)
    log = setup_logger("orchestrator", os.path.join(LOGS_DIR, "orchestrator.log"))

    if resume:
        q = load_queue()
        # Move failed states back to pending for retry
        if q.get("failed"):
            retry = list(q["failed"].keys())
            log.info(f"Retrying failed states: {retry}")
            q["pending"] = retry + q.get("pending", [])
            q["failed"] = {}
        # If was in_progress, put it back at front
        if q.get("in_progress"):
            q["pending"].insert(0, q["in_progress"])
            q["in_progress"] = None
        save_queue(q)
    else:
        q = init_queue(states)

    total = len(q["pending"]) + len(q.get("completed", []))
    log.info(f"Orchestrator started — {len(q['pending'])} states pending, "
             f"{len(q.get('completed', []))} already done, {total} total")

    all_pincodes = load_pincodes()

    while q["pending"]:
        if stop_event and stop_event.is_set():
            log.info("Stop requested — saving queue and exiting")
            save_queue(q)
            return

        state = q["pending"].pop(0)
        q["in_progress"] = state
        save_queue(q)

        if state not in all_pincodes:
            log.error(f"State '{state}' not found in pincodes.csv — skipping")
            q["failed"][state] = "not found in pincodes.csv"
            q["in_progress"] = None
            save_queue(q)
            continue

        state_log = setup_logger(
            f"scraper.{state}",
            state_log_path(state),
        )

        log.info(f"{'=' * 40}")
        log.info(f"Starting state: {state} "
                 f"({len(q['completed']) + 1}/{total})")
        log.info(f"{'=' * 40}")

        try:
            record_count = run_state(
                state=state,
                pincodes_for_state=all_pincodes[state],
                checkpoint_path=state_checkpoint_path(state),
                excel_path=state_excel_path(state),
                workers=workers,
                batch_size=batch_size,
                test=test,
                logger=state_log,
            )
            q["completed"].append(state)
            q["in_progress"] = None
            log.info(f"State {state} completed — {record_count:,} records")

        except KeyboardInterrupt:
            log.warning("Keyboard interrupt — saving queue and exiting")
            q["pending"].insert(0, state)
            q["in_progress"] = None
            save_queue(q)
            return

        except Exception as e:
            log.error(f"State {state} failed: {e}", exc_info=True)
            q["failed"][state] = str(e)[:200]
            q["in_progress"] = None

        save_queue(q)

        # Cleanup between states
        cleanup_chrome(log)
        gc.collect()

        if q["pending"]:
            cooldown = 30
            log.info(f"Cool-down {cooldown}s before next state")
            time.sleep(cooldown)

    log.info(f"All states processed!")
    log.info(f"Completed: {len(q['completed'])}")
    if q["failed"]:
        log.warning(f"Failed: {list(q['failed'].keys())}")
    log.info("Orchestrator finished")


def main():
    parser = argparse.ArgumentParser(
        description="Orchestrator — run scraper state-by-state")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true",
                       help="Run all states from pincodes.csv")
    group.add_argument("--states", nargs="+",
                       help="Specific states to scrape")
    group.add_argument("--resume", action="store_true",
                       help="Resume from existing queue (retry failed)")
    group.add_argument("--reset", action="store_true",
                       help="Clear queue and re-run all states fresh")
    group.add_argument("--status", action="store_true",
                       help="Show current queue status")

    parser.add_argument("--workers", type=int, default=3,
                        help="Chrome browsers per state (default: 3)")
    parser.add_argument("--batch-size", type=int, default=100,
                        help="Save every N new records (default: 100)")
    parser.add_argument("--test", action="store_true",
                        help="Test: 2 pincodes per district")
    args = parser.parse_args()

    if args.status:
        print_status()
        return

    if args.reset:
        # Only wipes the queue tracking file (pending/completed/failed status).
        # Does NOT delete any scraped data, checkpoints, or Excel files.
        # When states re-run, they resume from their per-state checkpoint.
        if os.path.exists(QUEUE_FILE):
            os.remove(QUEUE_FILE)
        if os.path.exists(QUEUE_FILE + ".bak"):
            os.remove(QUEUE_FILE + ".bak")
        print("Queue reset (scraped data & checkpoints are untouched).")
        print("Run with --all to start fresh.")
        return

    if args.resume:
        run_orchestrator([], workers=args.workers,
                         batch_size=args.batch_size, test=args.test,
                         resume=True)
    elif args.all:
        all_states = list_all_states()
        run_orchestrator(all_states, workers=args.workers,
                         batch_size=args.batch_size, test=args.test)
    else:
        run_orchestrator(args.states, workers=args.workers,
                         batch_size=args.batch_size, test=args.test)


if __name__ == "__main__":
    main()
