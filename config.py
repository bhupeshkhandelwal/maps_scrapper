"""
Shared configuration — paths, settings, logging, pincode loading.

Two kinds of paths:
  RESOURCE_DIR  read-only files shipped with the app (templates, pincodes.csv)
  DATA_DIR      writable per-user data (logs, queue, presets, settings, output)
When running from source DATA_DIR is the project folder (old behaviour);
when frozen (PyInstaller) it is a per-user app-data folder.
"""

import csv
import json
import logging
import os
import sys
from collections import defaultdict

APP_NAME = "MapsScraper"
FROZEN = bool(getattr(sys, "frozen", False))

_SRC_DIR = os.path.dirname(os.path.abspath(__file__))
RESOURCE_DIR = getattr(sys, "_MEIPASS", _SRC_DIR)


def _default_data_dir() -> str:
    override = os.environ.get("MAPSSCRAPER_DATA_DIR")
    if override:
        return override
    if not FROZEN:
        return _SRC_DIR
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
        return os.path.join(base, APP_NAME)
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~/Library/Application Support"), APP_NAME)
    return os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), APP_NAME)


DATA_DIR = _default_data_dir()
os.makedirs(DATA_DIR, exist_ok=True)

BASE_DIR = DATA_DIR  # backwards-compatible alias
LOGS_DIR = os.path.join(DATA_DIR, "logs")
PINCODES_CSV = os.path.join(RESOURCE_DIR, "pincodes.csv")
PRESETS_FILE = os.path.join(DATA_DIR, "query_presets.json")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
INSTANCE_FILE = os.path.join(DATA_DIR, "instance.json")
DEFAULT_OUTPUT_DIR = os.path.join(DATA_DIR, "output")

# Default queries (used if none specified)
DEFAULT_QUERIES = ["electric shop", "electrical store", "electronics shop"]

COLUMNS = [
    "Name", "Address", "Phone", "Website", "Google Maps Link",
    "Business Type", "Latitude", "Longitude", "Pincode",
    "State", "District", "Search Query", "Scraped At",
]

# ── Settings (user-editable from the dashboard) ──────────────────

DEFAULT_SETTINGS = {
    "output_dir": "",          # empty = DEFAULT_OUTPUT_DIR
    "headless": True,          # hide the Chrome windows
    "auto_resume": True,       # resume unfinished run when the app starts
    "launch_at_login": False,
}


def load_settings() -> dict:
    s = dict(DEFAULT_SETTINGS)
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as f:
                s.update({k: v for k, v in json.load(f).items() if k in DEFAULT_SETTINGS})
        except Exception:
            pass
    return s


def save_settings(settings: dict):
    clean = {k: settings.get(k, v) for k, v in DEFAULT_SETTINGS.items()}
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(clean, f, indent=2)
    replace_with_retry(tmp, SETTINGS_FILE)


def get_output_dir() -> str:
    return load_settings()["output_dir"].strip() or DEFAULT_OUTPUT_DIR


def validate_output_dir(path: str) -> str:
    """Create + write-test the folder. Returns '' if OK, else an error message."""
    path = (path or "").strip()
    if not path:
        return ""
    if not os.path.isabs(path):
        return "Use a full folder path"
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".write_test")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
    except Exception as e:
        return f"Folder not writable: {e}"
    return ""


# ── Query presets ─────────────────────────────────────────────────

def load_presets() -> dict:
    """Load saved query presets from JSON file."""
    if os.path.exists(PRESETS_FILE):
        try:
            with open(PRESETS_FILE, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "Electric & Electronics": ["electric shop", "electrical store", "electronics shop"],
        "Pharmacy": ["pharmacy", "medical store", "chemist shop"],
        "Hardware": ["hardware store", "hardware shop", "building materials"],
        "Grocery": ["grocery store", "kirana store", "supermarket"],
    }


def save_presets(presets: dict):
    """Save query presets to JSON file."""
    with open(PRESETS_FILE, "w", encoding="utf-8") as f:
        json.dump(presets, f, indent=2)


# ── Paths ─────────────────────────────────────────────────────────

def replace_with_retry(src: str, dst: str, tries: int = 25, delay: float = 0.2):
    """os.replace that survives Windows sharing violations (another thread/reader
    briefly holding the file open raises PermissionError)."""
    import time
    for i in range(tries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(delay)


def ensure_dirs(*paths):
    for p in paths:
        os.makedirs(p, exist_ok=True)


def state_output_dir(state: str, job_name: str = None) -> str:
    root = get_output_dir()
    d = os.path.join(root, job_name, state) if job_name else os.path.join(root, state)
    os.makedirs(d, exist_ok=True)
    return d


def state_checkpoint_path(state: str, job_name: str = None) -> str:
    return os.path.join(state_output_dir(state, job_name), f"{state}_checkpoint.json")


def state_excel_path(state: str, job_name: str = None) -> str:
    label = job_name or "Shops"
    return os.path.join(state_output_dir(state, job_name), f"{state}_{label}.xlsx")


def state_log_path(state: str, job_name: str = None) -> str:
    return os.path.join(state_output_dir(state, job_name), f"{state}.log")


def setup_logger(name: str, log_file: str = None, level=logging.INFO) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(level)

    # Close + clear old handlers to avoid stale file handles on re-runs
    for h in list(logger.handlers):
        try:
            h.close()
        except Exception:
            pass
    logger.handlers.clear()

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )

    if log_file:
        os.makedirs(os.path.dirname(log_file), exist_ok=True)
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)

    # No console in windowed builds (sys.stderr is None there)
    if sys.stderr is not None and sys.stderr.isatty():
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
        logger.addHandler(sh)

    return logger


# ── Pincodes ──────────────────────────────────────────────────────

def load_pincodes(csv_path: str = None, states: list = None) -> dict:
    """Load pincodes from CSV. Returns {state: [(district, [pincodes...]), ...]}"""
    csv_path = csv_path or PINCODES_CSV
    raw = defaultdict(lambda: defaultdict(set))

    with open(csv_path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            state = row["state"].strip()
            if states and state not in states:
                continue
            raw[state][row["district"].strip()].add(int(row["pincode"]))

    result = {}
    for state, districts in raw.items():
        result[state] = [(d, sorted(pins)) for d, pins in sorted(districts.items())]
    return result


def list_all_states(csv_path: str = None) -> list:
    """Return sorted list of all states in the pincode CSV."""
    csv_path = csv_path or PINCODES_CSV
    states = set()
    with open(csv_path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            states.add(row["state"].strip())
    return sorted(states)


def apply_selection(state_districts: list, selection: dict = None) -> list:
    """
    Narrow a state's [(district, [pins])] list.
    selection: {"districts": [names] | None, "pincodes": [ints] | None}
    - districts given  -> keep only those districts (all their pincodes)
    - pincodes given   -> keep only those pincodes; unknown ones go under "Custom"
    - both             -> union
    """
    if not selection:
        return state_districts
    want_d = {d.strip().upper() for d in (selection.get("districts") or [])}
    want_p = {int(p) for p in (selection.get("pincodes") or [])}
    if not want_d and not want_p:
        return state_districts

    out, known = [], set()
    for district, pins in state_districts:
        known.update(pins)
        if district.upper() in want_d:
            out.append((district, pins))
        else:
            keep = [p for p in pins if p in want_p]
            if keep:
                out.append((district, keep))
    unknown = sorted(want_p - known)
    if unknown:
        out.append(("Custom", unknown))
    return out
