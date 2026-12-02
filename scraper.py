"""
Google Maps Scraper – India Electric/Electronics Shops
======================================================
Core scraping module. Exposes run_state() for the orchestrator.
Can also be run standalone for a single state.

Standalone:
    python scraper.py --state ASSAM --workers 3
    python scraper.py --state ASSAM --test
"""

import datetime
import hashlib
import json
import logging
import os
import re
import sys
import time
import random
import threading
import queue
import unicodedata

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.common.exceptions import (
        TimeoutException, NoSuchElementException, WebDriverException,
    )
    try:
        from webdriver_manager.chrome import ChromeDriverManager
        USE_MANAGER = True
    except ImportError:
        USE_MANAGER = False
except ImportError as _e:
    raise ImportError("Selenium not installed. Run:  pip install -r requirements.txt") from _e

from config import COLUMNS, DEFAULT_QUERIES, replace_with_retry

# ── Deduplication ─────────────────────────────────────────────────

def normalize(text: str) -> str:
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r'[^a-z0-9]', '', text.lower().strip())


def make_fingerprint(name: str, phone: str, lat: str, lng: str, address: str) -> str:
    norm_phone = re.sub(r'\D', '', phone or '')
    try:
        norm_lat = str(round(float(lat), 4)) if lat else ""
        norm_lng = str(round(float(lng), 4)) if lng else ""
    except ValueError:
        norm_lat = norm_lng = ""

    if norm_phone and len(norm_phone) >= 8:
        key = f"phone:{norm_phone}"
    elif norm_lat and norm_lng:
        key = f"gps:{norm_lat},{norm_lng}"
    else:
        key = f"name:{normalize(name)}:{normalize(address)[:40]}"

    return hashlib.md5(key.encode()).hexdigest()


# ── CAPTCHA detection ─────────────────────────────────────────────

CAPTCHA_DELAYS = [60, 120, 300, 600]


def is_captcha(driver) -> bool:
    try:
        src = driver.page_source.lower()
        url = driver.current_url.lower()
        return ("sorry" in url or "captcha" in url or
                "unusual traffic" in src or "recaptcha" in src)
    except Exception:
        return False


# ── URL helpers ───────────────────────────────────────────────────

def clean_website(url: str) -> str:
    if not url:
        return ""
    if "google.com/url" in url:
        m = re.search(r'[?&]q=([^&]+)', url)
        return m.group(1) if m else url
    return url


def extract_coords(url: str):
    m = re.search(r'@(-?\d+\.\d+),(-?\d+\.\d+)', url)
    if m:
        return m.group(1), m.group(2)
    m2 = re.search(r'!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)', url)
    if m2:
        return m2.group(1), m2.group(2)
    return "", ""


# ── Chrome driver ─────────────────────────────────────────────────

# Cache chromedriver path so workers don't race on download/unzip
_driver_path = None
_driver_lock = threading.Lock()
_use_manager_fallback = False  # set once Selenium Manager fails


def _get_driver_path():
    global _driver_path
    if _driver_path and os.path.exists(_driver_path):
        return _driver_path
    with _driver_lock:
        if _driver_path and os.path.exists(_driver_path):
            return _driver_path
        _driver_path = ChromeDriverManager().install()
        return _driver_path


def _os_token() -> str:
    if sys.platform == "win32":
        return "Windows NT 10.0; Win64; x64"
    if sys.platform == "darwin":
        return "Macintosh; Intel Mac OS X 10_15_7"
    return "X11; Linux x86_64"


def _service(path: str = None):
    kwargs = {}
    if path:
        kwargs["executable_path"] = path
    if sys.platform == "win32":
        # No flashing console window per chromedriver in windowed builds
        kwargs["creation_flags"] = 0x08000000  # CREATE_NO_WINDOW
    return Service(**kwargs)


def create_driver(worker_id: int = 0, headless: bool = True) -> webdriver.Chrome:
    global _use_manager_fallback
    opts = Options()
    if headless:
        opts.add_argument("--headless=new")
    if sys.platform.startswith("linux"):
        opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)
    opts.add_argument("--window-size=1280,900")
    opts.add_argument("--lang=en-US")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--disable-extensions")
    opts.add_argument("--blink-settings=imagesEnabled=false")
    opts.add_argument(
        f"user-agent=Mozilla/5.0 ({_os_token()}) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/12{worker_id}.0.6422.{60 + worker_id} Safari/537.36"
    )
    if not _use_manager_fallback:
        # Selenium Manager (built in) finds/downloads a matching chromedriver
        try:
            return webdriver.Chrome(service=_service(), options=opts)
        except WebDriverException:
            if not USE_MANAGER:
                raise
            _use_manager_fallback = True
    return webdriver.Chrome(service=_service(_get_driver_path()), options=opts)


# ── Scraping ──────────────────────────────────────────────────────

def scrape_search_results(driver, query: str, pincode: int, state: str,
                          logger: logging.Logger = None) -> list:
    url = (f"https://www.google.com/maps/search/"
           f"{query.replace(' ', '+')}+{pincode}+{state.replace(' ', '+')}+India")
    log = logger or logging.getLogger(__name__)
    results = []
    try:
        driver.get(url)
        time.sleep(random.uniform(2, 3))

        if is_captcha(driver):
            log.warning(f"CAPTCHA on search {query} {pincode} — waiting 60s")
            time.sleep(60)
            return []

        try:
            feed = WebDriverWait(driver, 8).until(
                EC.presence_of_element_located((By.XPATH, '//div[@role="feed"]')))
            for _ in range(4):
                driver.execute_script(
                    "arguments[0].scrollTop = arguments[0].scrollHeight", feed)
                time.sleep(1)
        except TimeoutException:
            pass

        for card in driver.find_elements(By.XPATH, '//a[@class="hfpxzc"]')[:20]:
            try:
                href = card.get_attribute("href") or ""
                name = card.get_attribute("aria-label") or ""
                if not name:
                    try:
                        name = card.find_element(
                            By.XPATH, './/div[contains(@class,"fontHeadlineSmall")]').text
                    except Exception:
                        pass
                lat, lng = extract_coords(href)
                if name.strip() and len(name.strip()) > 2:
                    results.append({"name": name.strip(), "href": href,
                                    "lat": lat, "lng": lng})
            except Exception:
                continue
    except WebDriverException as e:
        log.warning(f"Search error {query} {pincode}: {str(e)[:60]}")
    return results


def scrape_place_detail(driver, href: str,
                        logger: logging.Logger = None) -> dict:
    log = logger or logging.getLogger(__name__)
    detail = {"address": "", "phone": "", "website": "",
              "business_type": "", "maps_link": href, "lat": "", "lng": ""}
    if not href:
        return detail
    try:
        driver.get(href)
        time.sleep(random.uniform(1.5, 2.5))

        if is_captcha(driver):
            log.warning("CAPTCHA on detail page — waiting 60s")
            time.sleep(60)
            return detail

        try:
            b = driver.find_element(By.XPATH, '//button[@data-item-id="address"]')
            detail["address"] = b.get_attribute("aria-label").replace("Address: ", "").strip()
        except NoSuchElementException:
            pass

        try:
            b = driver.find_element(By.XPATH, '//button[starts-with(@data-item-id,"phone:tel:")]')
            detail["phone"] = b.get_attribute("aria-label").replace("Phone: ", "").strip()
        except NoSuchElementException:
            pass

        try:
            b = driver.find_element(By.XPATH, '//a[@data-item-id="authority"]')
            detail["website"] = clean_website(b.get_attribute("href") or "")
        except NoSuchElementException:
            pass

        try:
            cat = driver.find_element(By.XPATH, '//button[contains(@class,"DkEaL")]')
            detail["business_type"] = cat.text.strip()
        except NoSuchElementException:
            try:
                cat = driver.find_element(By.XPATH, '//span[contains(@class,"YkuOqf")]')
                detail["business_type"] = cat.text.strip()
            except NoSuchElementException:
                pass

        detail["maps_link"] = driver.current_url
        lat, lng = extract_coords(driver.current_url)
        if lat:
            detail["lat"], detail["lng"] = lat, lng

    except WebDriverException as e:
        log.warning(f"Detail error: {str(e)[:60]}")
    return detail


# ── Worker with periodic Chrome restart ───────────────────────────

RESTART_EVERY = 500  # restart Chrome every N tasks to prevent memory leaks


def worker_fn(worker_id, task_queue, result_list, fp_lock, seen_fps,
              done_keys, done_lock, progress_counter, progress_lock,
              stop_event, logger, headless=True):
    log = logger or logging.getLogger(__name__)
    MAX_RETRIES = 3

    for attempt in range(MAX_RETRIES):
        driver = None
        try:
            driver = create_driver(worker_id, headless)
            driver.execute_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

            task_count = 0
            while not stop_event.is_set():
                try:
                    task = task_queue.get(timeout=10)
                except queue.Empty:
                    break

                state, district, pincode, query = task
                key = f"{state}|{pincode}|{query}"

                with done_lock:
                    if key in done_keys:
                        task_queue.task_done()
                        with progress_lock:
                            progress_counter[0] += 1
                        continue

                places = scrape_search_results(driver, query, pincode, state, log)
                time.sleep(random.uniform(0.5, 1.2))

                aborted = False
                for place in places:
                    if stop_event.is_set():
                        aborted = True
                        break
                    pre_fp = make_fingerprint(
                        place["name"], "", place["lat"], place["lng"], "")
                    with fp_lock:
                        if pre_fp in seen_fps:
                            continue

                    detail = scrape_place_detail(driver, place["href"], log)
                    time.sleep(random.uniform(0.5, 1.0))

                    fp = make_fingerprint(
                        place["name"], detail.get("phone", ""),
                        detail.get("lat", place["lat"]),
                        detail.get("lng", place["lng"]),
                        detail.get("address", ""))

                    with fp_lock:
                        if fp in seen_fps:
                            continue
                        seen_fps.add(fp)
                        seen_fps.add(pre_fp)

                    if not place["name"].strip() or len(place["name"].strip()) < 3:
                        continue

                    row = {
                        "Name":             place["name"].strip(),
                        "Address":          detail.get("address", ""),
                        "Phone":            detail.get("phone", ""),
                        "Website":          detail.get("website", ""),
                        "Google Maps Link": detail.get("maps_link", place["href"]),
                        "Business Type":    detail.get("business_type", ""),
                        "Latitude":         detail.get("lat", place.get("lat", "")),
                        "Longitude":        detail.get("lng", place.get("lng", "")),
                        "Pincode":          str(pincode),
                        "State":            state,
                        "District":         district,
                        "Search Query":     query,
                        "Scraped At":       datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                    }
                    with fp_lock:
                        result_list.append(row)

                if aborted:
                    break  # stopped mid-task: leave it un-done so it re-runs
                with done_lock:
                    done_keys.add(key)
                with progress_lock:
                    progress_counter[0] += 1

                task_queue.task_done()

                # Periodic Chrome restart to prevent memory leaks
                task_count += 1
                if task_count % RESTART_EVERY == 0:
                    log.info(f"Worker {worker_id}: restarting Chrome after {task_count} tasks")
                    driver.quit()
                    time.sleep(2)
                    driver = create_driver(worker_id, headless)
                    driver.execute_script(
                        "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

            break  # clean exit

        except WebDriverException as e:
            log.warning(
                f"Worker {worker_id} crashed (attempt {attempt + 1}/{MAX_RETRIES}): "
                f"{str(e)[:80]}")
            if attempt < MAX_RETRIES - 1:
                time.sleep(5 * (attempt + 1))
            else:
                log.error(f"Worker {worker_id} permanently failed")
        finally:
            if driver:
                try:
                    driver.quit()
                except Exception:
                    pass
                driver = None


# ── Checkpoint ────────────────────────────────────────────────────

def load_checkpoint(path: str, logger: logging.Logger = None) -> dict:
    log = logger or logging.getLogger(__name__)
    for p in [path, path + ".bak"]:
        if os.path.exists(p):
            try:
                with open(p) as f:
                    data = json.load(f)
                if p.endswith(".bak"):
                    log.warning(f"Loaded from backup: {p}")
                return data
            except Exception:
                continue
    return {"done_keys": [], "rows": [], "fingerprints": []}


def save_checkpoint(path: str, done_keys: set, rows: list, fingerprints: set):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({
            "done_keys":     list(done_keys),
            "rows":          rows,
            "fingerprints":  list(fingerprints),
            "saved_at":      datetime.datetime.now().isoformat(),
            "total_records": len(rows),
        }, f)
    if os.path.exists(path):
        replace_with_retry(path, path + ".bak")
    replace_with_retry(tmp, path)
    # tiny sidecar so the dashboard doesn't have to parse the whole checkpoint
    try:
        with open(path + ".progress", "w", encoding="utf-8") as f:
            json.dump({"records": len(rows), "tasks_done": len(done_keys),
                       "saved_at": datetime.datetime.now().isoformat()}, f)
    except OSError:
        pass


# ── Excel ─────────────────────────────────────────────────────────

def _border():
    s = Side(style="thin", color="B8CCE4")
    return Border(left=s, right=s, top=s, bottom=s)


COL_WIDTHS = {
    "Name": 30, "Address": 45, "Phone": 18, "Website": 34,
    "Google Maps Link": 48, "Business Type": 26, "Latitude": 13,
    "Longitude": 13, "Pincode": 11, "State": 16,
    "District": 24, "Search Query": 18, "Scraped At": 18,
}


def _write_headers(ws, state: str = "India", label: str = None):
    ws.merge_cells(f"A1:{chr(64 + len(COLUMNS))}1")
    ws["A1"] = f"{state} – {label or 'Google Maps Results'}  |  Google Maps"
    ws["A1"].font = Font(name="Arial", bold=True, size=13, color="FFFFFF")
    ws["A1"].fill = PatternFill("solid", start_color="1F4E79")
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30
    for col, h in enumerate(COLUMNS, 1):
        c = ws.cell(row=2, column=col, value=h)
        c.font = Font(name="Arial", bold=True, size=10, color="FFFFFF")
        c.fill = PatternFill("solid", start_color="2E75B6")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _border()
    ws.row_dimensions[2].height = 22
    ws.freeze_panes = "A3"
    for col, h in enumerate(COLUMNS, 1):
        ws.column_dimensions[chr(64 + col)].width = COL_WIDTHS.get(h, 16)


def _excel_data_rows(path: str, default: int) -> int:
    """Rows already in the Excel file (so rows missed while it was locked get re-appended).
    Returns `default` if it can't be read."""
    if not os.path.exists(path):
        return 0
    try:
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True)
        ws = wb["Results"] if "Results" in wb.sheetnames else wb.active
        n = max((ws.max_row or 0) - 2, 0)
        wb.close()
        return n
    except Exception:
        return default


def append_to_excel(new_rows: list, output_path: str, state: str = "India",
                    logger: logging.Logger = None, label: str = None) -> bool:
    """Append rows to the Excel file. Returns False if it could not be saved
    (e.g. file open in Excel on Windows) — caller keeps the rows and retries."""
    from openpyxl import load_workbook
    log = logger or logging.getLogger(__name__)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    tmp_path = output_path + ".tmp"

    if os.path.exists(output_path):
        try:
            wb = load_workbook(output_path)
            ws = wb["Results"] if "Results" in wb.sheetnames else wb.active
        except Exception:
            log.warning("Excel corrupt — rebuilding (data safe in checkpoint)")
            wb = Workbook(); ws = wb.active
            ws.title = "Results"; _write_headers(ws, state, label)
    else:
        wb = Workbook(); ws = wb.active
        ws.title = "Results"; _write_headers(ws, state, label)

    next_row = max(ws.max_row + 1, 3)
    for offset, row in enumerate(new_rows):
        r = next_row + offset
        bg = "EBF3FB" if r % 2 == 0 else "FFFFFF"
        for col, h in enumerate(COLUMNS, 1):
            c = ws.cell(row=r, column=col, value=row.get(h, ""))
            c.font = Font(name="Arial", size=9)
            c.fill = PatternFill("solid", start_color=bg)
            c.alignment = Alignment(vertical="center", wrap_text=False)
            c.border = _border()

    total_data_rows = next_row - 3 + len(new_rows)
    if "Summary" in wb.sheetnames:
        del wb["Summary"]
    ws2 = wb.create_sheet("Summary")
    for col, h in enumerate(["Metric", "Value"], 1):
        c = ws2.cell(row=1, column=col, value=h)
        c.font = Font(name="Arial", bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", start_color="1F4E79")
    for r, (k, v) in enumerate([
        ("Total Records",  total_data_rows),
        ("Last Updated",   datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ("Batch Size",     len(new_rows)),
    ], 2):
        ws2.cell(row=r, column=1, value=k).font = Font(name="Arial", bold=True, size=10)
        ws2.cell(row=r, column=2, value=v).font = Font(name="Arial", size=10)
    ws2.column_dimensions["A"].width = 24
    ws2.column_dimensions["B"].width = 28

    try:
        wb.save(tmp_path)
        if os.path.exists(output_path):
            replace_with_retry(output_path, output_path + ".bak", tries=5)
        replace_with_retry(tmp_path, output_path, tries=5)
        return True
    except OSError as e:
        # Windows: file locked because it is open in Excel. Data is safe in the checkpoint.
        log.warning(f"Could not write Excel ({e}). Close the file; will retry next save.")
        try:
            if os.path.exists(output_path + ".bak") and not os.path.exists(output_path):
                os.rename(output_path + ".bak", output_path)
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        return False


# ═══════════════════════════════════════════════════════════════════
# run_state() — scrape a single state end-to-end
# ═══════════════════════════════════════════════════════════════════

def run_state(state: str, pincodes_for_state: list,
              checkpoint_path: str, excel_path: str,
              workers: int = 5, batch_size: int = 100,
              test: bool = False, queries: list = None,
              logger: logging.Logger = None, headless: bool = True,
              stop_event_ext=None, label: str = None):
    """
    Scrape one state.

    Args:
        state: State name (e.g. "MAHARASHTRA")
        pincodes_for_state: [(district, [pincodes...]), ...]
        checkpoint_path: Path to state checkpoint JSON
        excel_path: Path to state Excel output
        workers: Number of parallel Chrome browsers
        batch_size: Save to Excel every N new records
        test: If True, only scrape 2 pincodes per district
        queries: List of search queries (e.g. ["pharmacy", "medical store"])
        logger: Logger instance
        headless: hide Chrome windows
        stop_event_ext: threading.Event — when set, workers stop and progress is saved
        label: text for the Excel title (job name)
    """
    log = logger or logging.getLogger(__name__)
    search_queries = queries or DEFAULT_QUERIES

    checkpoint = load_checkpoint(checkpoint_path, log)
    done_keys = set(checkpoint.get("done_keys", []))
    rows = checkpoint.get("rows", [])
    seen_fps = set(checkpoint.get("fingerprints", []))

    # Rebuild fingerprints if missing (upgrade from old checkpoint)
    if not seen_fps and rows:
        log.info(f"Rebuilding {len(rows)} fingerprints from existing records")
        for r in rows:
            seen_fps.add(make_fingerprint(
                r.get("Name", ""), r.get("Phone", ""),
                r.get("Latitude", ""), r.get("Longitude", ""),
                r.get("Address", "")))
        log.info(f"Done — {len(seen_fps)} fingerprints loaded")

    all_tasks = []
    seen_tasks = set()
    for district, pincodes in pincodes_for_state:
        pins = pincodes[:2] if test else pincodes
        for pincode in pins:
            for q in search_queries:
                if (pincode, q) in seen_tasks:   # same pincode listed under 2 districts
                    continue
                seen_tasks.add((pincode, q))
                all_tasks.append((state, district, pincode, q))

    num_queries = len(search_queries)
    total_tasks = len(all_tasks)
    pending = [t for t in all_tasks if f"{t[0]}|{t[2]}|{t[3]}" not in done_keys]

    log.info(f"State: {state}")
    log.info(f"Queries: {search_queries}")
    log.info(f"Total tasks: {total_tasks:,} ({total_tasks // num_queries:,} pincodes x {num_queries} queries)")
    log.info(f"Already done: {total_tasks - len(pending):,}")
    log.info(f"Remaining: {len(pending):,}")
    log.info(f"Records so far: {len(rows):,}")
    log.info(f"Workers: {workers}")

    if not pending:
        tail = rows[min(len(rows), _excel_data_rows(excel_path, len(rows))):]
        if tail:
            append_to_excel(tail, excel_path, state, log, label)
        log.info(f"State {state} already complete — skipping")
        return len(rows)

    task_q = queue.Queue()
    result_list = rows
    fp_lock = threading.Lock()
    done_lock = threading.Lock()
    progress_lock = threading.Lock()
    save_lock = threading.Lock()
    stop_event = threading.Event()
    ext_stop = stop_event_ext or threading.Event()
    progress_counter = [0]
    last_saved_rec = [min(len(rows), _excel_data_rows(excel_path, len(rows)))]
    last_progress_log = [time.time()]

    for task in pending:
        task_q.put(task)

    def progress_watcher():
        ticks = 0
        while not stop_event.is_set():
            time.sleep(1)
            if ext_stop.is_set():
                stop_event.set()
                break
            ticks += 1
            if ticks % 5:
                continue
            with progress_lock:
                current = progress_counter[0]

            # Log progress every 2 minutes
            now = time.time()
            if now - last_progress_log[0] >= 120:
                pct = current / len(pending) * 100 if pending else 100
                with fp_lock:
                    rec_count = len(result_list)
                log.info(
                    f"Progress: {current}/{len(pending)} tasks "
                    f"({pct:.1f}%), {rec_count:,} records")
                last_progress_log[0] = now

            with fp_lock:
                total_rec = len(result_list)
            new_count = total_rec - last_saved_rec[0]

            if new_count >= batch_size:
                try:
                    with save_lock:
                        with fp_lock:
                            rows_snap = list(result_list)
                            fps_snap = set(seen_fps)
                        with done_lock:
                            dk_snap = set(done_keys)
                        new_only = rows_snap[last_saved_rec[0]:]
                        excel_ok = (not new_only) or append_to_excel(
                            new_only, excel_path, state, log, label)
                        save_checkpoint(checkpoint_path, dk_snap, rows_snap, fps_snap)
                        if excel_ok:
                            last_saved_rec[0] = len(rows_snap)
                        log.info(
                            f"Saved: +{len(new_only)} appended | "
                            f"Total: {len(rows_snap):,} records | "
                            f"Tasks done: {current:,}")
                except Exception as e:
                    log.error(f"Periodic save failed (will retry): {e}")

    watcher = threading.Thread(target=progress_watcher, daemon=True)
    watcher.start()

    # Verify Chrome works before launching all workers
    log.info("Verifying Chrome/chromedriver setup...")
    try:
        test_driver = create_driver(0, headless)
        test_driver.get("https://www.google.com/maps")
        time.sleep(2)
        test_driver.quit()
        log.info("Chrome verification passed")
    except Exception as e:
        log.error(f"Chrome verification FAILED: {e}")
        raise RuntimeError(
            f"Chrome/chromedriver not working: {str(e)[:200]}. "
            "Install Chrome and ensure chromedriver is compatible."
        )

    log.info(f"Starting {workers} Chrome browsers for {state}")

    threads = []
    for wid in range(workers):
        t = threading.Thread(
            target=worker_fn,
            args=(wid, task_q, result_list, fp_lock, seen_fps,
                  done_keys, done_lock, progress_counter, progress_lock,
                  stop_event, log, headless),
            daemon=True,
        )
        t.start()
        threads.append(t)
        time.sleep(2)

    try:
        for t in threads:
            t.join()
    except KeyboardInterrupt:
        log.warning("Interrupted — saving now")
        stop_event.set()
    finally:
        stop_event.set()
        time.sleep(1)  # let watcher flush

        with fp_lock:
            rows_final = list(result_list)
            fps_final = set(seen_fps)
        with done_lock:
            dk_final = set(done_keys)

        final_new = rows_final[last_saved_rec[0]:]
        if final_new and not append_to_excel(final_new, excel_path, state, log, label):
            log.error("Excel not updated (file locked?). Records are safe in the checkpoint.")
        save_checkpoint(checkpoint_path, dk_final, rows_final, fps_final)

        log.info(f"State {state} done — {len(rows_final):,} total records")

    # If we had tasks but completed 0, workers likely all crashed
    with progress_lock:
        tasks_completed = progress_counter[0]
    if tasks_completed == 0 and len(pending) > 0 and not ext_stop.is_set():
        log.error(f"State {state}: 0 tasks completed out of {len(pending)} — all workers likely crashed")
        raise RuntimeError(
            f"All workers crashed for {state}: 0/{len(pending)} tasks completed, 0 records scraped"
        )

    return len(rows_final)


# ── Standalone CLI ────────────────────────────────────────────────

def main():
    import argparse
    from config import load_pincodes, state_checkpoint_path, state_excel_path
    from config import state_log_path, setup_logger, list_all_states

    parser = argparse.ArgumentParser(
        description="Google Maps scraper — configurable search queries")
    parser.add_argument("--state", required=True,
                        help="State name (e.g. ASSAM) or 'list' to show all")
    parser.add_argument("--queries", nargs="+", default=None,
                        help="Search queries (e.g. --queries pharmacy 'medical store')")
    parser.add_argument("--job-name", default=None,
                        help="Job name for output folder (e.g. Pharmacy)")
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--test", action="store_true",
                        help="Test: 2 pincodes per district only")
    args = parser.parse_args()

    if args.state.lower() == "list":
        print("Available states:")
        for s in list_all_states():
            print(f"  {s}")
        return

    all_pincodes = load_pincodes(states=[args.state])
    if args.state not in all_pincodes:
        print(f"Unknown state: {args.state}")
        print(f"Use --state list to see all available states")
        sys.exit(1)

    log = setup_logger(
        f"scraper.{args.state}",
        state_log_path(args.state, args.job_name),
    )

    run_state(
        state=args.state,
        pincodes_for_state=all_pincodes[args.state],
        checkpoint_path=state_checkpoint_path(args.state, args.job_name),
        excel_path=state_excel_path(args.state, args.job_name),
        workers=args.workers,
        batch_size=args.batch_size,
        test=args.test,
        queries=args.queries,
        logger=log,
    )


if __name__ == "__main__":
    main()
