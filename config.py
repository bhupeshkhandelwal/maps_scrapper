"""
Shared configuration — paths, logging, pincode loading.
"""

import csv
import logging
import os
import sys
from collections import defaultdict

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(BASE_DIR, "output")
LOGS_DIR = os.path.join(BASE_DIR, "logs")
PINCODES_CSV = os.path.join(BASE_DIR, "pincodes.csv")

SEARCH_QUERIES = ["electric shop", "electrical store", "electronics shop"]

COLUMNS = [
    "Name", "Address", "Phone", "Website", "Google Maps Link",
    "Business Type", "Latitude", "Longitude", "Pincode",
    "State", "District", "Search Query", "Scraped At",
]


def ensure_dirs(*paths):
    for p in paths:
        os.makedirs(p, exist_ok=True)


def state_output_dir(state: str) -> str:
    d = os.path.join(OUTPUT_DIR, state)
    os.makedirs(d, exist_ok=True)
    return d


def state_checkpoint_path(state: str) -> str:
    return os.path.join(state_output_dir(state), f"{state}_checkpoint.json")


def state_excel_path(state: str) -> str:
    return os.path.join(state_output_dir(state), f"{state}_Electric_Shops.xlsx")


def state_log_path(state: str) -> str:
    return os.path.join(state_output_dir(state), f"{state}.log")


def setup_logger(name: str, log_file: str = None, level=logging.INFO) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(level)

    # Clear old handlers to avoid stale file handles on re-runs
    logger.handlers.clear()

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )

    if log_file:
        os.makedirs(os.path.dirname(log_file), exist_ok=True)
        fh = logging.FileHandler(log_file)
        fh.setFormatter(fmt)
        logger.addHandler(fh)

    if sys.stderr.isatty():
        sh = logging.StreamHandler()
        sh.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
        logger.addHandler(sh)

    return logger


def load_pincodes(csv_path: str = None, states: list = None) -> dict:
    """Load pincodes from CSV. Returns {state: [(district, [pincodes...]), ...]}"""
    csv_path = csv_path or PINCODES_CSV
    raw = defaultdict(lambda: defaultdict(set))

    with open(csv_path) as f:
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
    with open(csv_path) as f:
        for row in csv.DictReader(f):
            states.add(row["state"].strip())
    return sorted(states)
