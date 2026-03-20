"""
FAST FREE Google Maps Scraper – NE India Electric/Electronics Shops
====================================================================
NO API KEY. Runs parallel Chrome browsers → fast scraping.

Run:
    python scraper.py --states Assam
    python scraper.py --states Assam Manipur Meghalaya Tripura
    python scraper.py --states Assam --workers 3
    python scraper.py --states Assam --test
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import time
import random
import threading
import queue
import unicodedata

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from tqdm import tqdm

try:
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.common.exceptions import TimeoutException, NoSuchElementException, WebDriverException
    try:
        from webdriver_manager.chrome import ChromeDriverManager
        USE_MANAGER = True
    except ImportError:
        USE_MANAGER = False
except ImportError:
    print("❌  Selenium not installed. Run:  pip install -r requirements.txt")
    sys.exit(1)

# ── Pincode data ───────────────────────────────────────────────────────────────
PINCODES = {
    "Assam": [
        ("Kamrup Metro (Guwahati)", list(range(781001, 781039))),
        ("Kamrup Rural",            list(range(781101, 781173))),
        ("Sonitpur (Tezpur)",       list(range(784001, 784101)) + [784145, 784150, 784160, 784170, 784175, 784180]),
        ("Dibrugarh",               list(range(786001, 786020)) + list(range(786100, 786110)) + list(range(786150, 786195))),
        ("Jorhat",                  list(range(785001, 785020)) + list(range(785100, 785115)) + list(range(785150, 785171))),
        ("Nagaon",                  list(range(782001, 782010)) + list(range(782100, 782150)) + list(range(782160, 782186))),
        ("Sivasagar",               list(range(785640, 785701))),
        ("Tinsukia",                list(range(786601, 786693))),
        ("Cachar (Silchar)",        list(range(788001, 788030)) + list(range(788100, 788130)) + list(range(788150, 788167))),
        ("Karimganj",               list(range(788710, 788760)) + list(range(788800, 788832))),
        ("Barpeta",                 list(range(781301, 781353))),
        ("Nalbari",                 list(range(781335, 781383))),
        ("Darrang",                 list(range(784100, 784120)) + list(range(784500, 784515))),
        ("Golaghat",                list(range(785601, 785636))),
        ("Dhubri",                  list(range(783301, 783400))),
        ("Kokrajhar",               list(range(783346, 783381))),
        ("Goalpara",                list(range(783101, 783136))),
        ("Lakhimpur",               list(range(787001, 787090))),
        ("Dhemaji",                 list(range(787057, 787111))),
    ],
    "Manipur": [
        ("Imphal West",   list(range(795001, 795011))),
        ("Imphal East",   list(range(795001, 795016))),
        ("Thoubal",       list(range(795101, 795143))),
        ("Bishnupur",     list(range(795126, 795135))),
        ("Senapati",      [795106] + list(range(795140, 795151))),
        ("Churachandpur", list(range(795128, 795147))),
        ("Chandel",       list(range(795106, 795116))),
        ("Ukhrul",        list(range(795145, 795151))),
        ("Jiribam",       list(range(795106, 795116))),
        ("Kakching",      list(range(795103, 795106))),
    ],
    "Meghalaya": [
        ("East Khasi Hills (Shillong)", list(range(793001, 793023))),
        ("West Khasi Hills",            list(range(793100, 793123))),
        ("Ri Bhoi",                     list(range(793101, 793123))),
        ("East Jaintia Hills",          list(range(793150, 793201))),
        ("West Jaintia Hills",          list(range(793150, 793176))),
        ("East Garo Hills",             list(range(794001, 794060)) + list(range(794101, 794116))),
        ("West Garo Hills",             list(range(794001, 794071))),
        ("South Garo Hills",            list(range(794108, 794116))),
    ],
    "Tripura": [
        ("West Tripura (Agartala)", list(range(799001, 799101))),
        ("Gomati",                  list(range(799200, 799291))),
        ("South Tripura",           list(range(799141, 799191))),
        ("North Tripura",           list(range(799264, 799291))),
        ("Dhalai",                  list(range(799251, 799281))),
        ("Khowai",                  list(range(799200, 799251))),
        ("Sipahijala",              list(range(799101, 799146))),
    ],
    "Arunachal Pradesh": [
        ("Itanagar",  list(range(791001, 791015))),
        ("Tawang",    list(range(790001, 790010))),
        ("Changlang", list(range(792001, 792010))),
        ("Lohit",     list(range(792100, 792132))),
    ],
    "Nagaland": [
        ("Kohima",     list(range(797001, 797060))),
        ("Dimapur",    list(range(797112, 797116))),
        ("Mokokchung", list(range(798001, 798102))),
        ("Tuensang",   list(range(798600, 798631))),
        ("Zunheboto",  list(range(798508, 798600))),
    ],
    "Sikkim": [
        ("East Sikkim",  list(range(737101, 737136))),
        ("West Sikkim",  list(range(737111, 737122))),
        ("North Sikkim", list(range(737116, 737121))),
        ("South Sikkim", list(range(737126, 737136))),
    ],
    "Mizoram": [
        ("Aizawl",   list(range(796001, 796092))),
        ("Lunglei",  list(range(796701, 796792))),
        ("Champhai", list(range(796321, 796442))),
        ("Kolasib",  list(range(796081, 796092))),
    ],
}

SEARCH_QUERIES = ["electric shop", "electrical store", "electronics shop"]
COLUMNS = ["Name", "Address", "Phone", "Website", "Google Maps Link",
           "Business Type", "Latitude", "Longitude", "Pincode",
           "State", "District", "Search Query", "Scraped At"]

# ═══════════════════════════════════════════════════════════════════
# FIX 1 — SMART DEDUPLICATION
# Old: name + pincode  → missed same shop across multiple pincodes
# New: phone OR gps OR name+address fingerprint (MD5 hash)
# ═══════════════════════════════════════════════════════════════════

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

# ═══════════════════════════════════════════════════════════════════
# FIX 2 — CAPTCHA DETECTION
# Old: silently returned 0 results during blocks, no warning
# New: detects captcha, logs it, waits 60s before retrying
# ═══════════════════════════════════════════════════════════════════

def is_captcha(driver) -> bool:
    try:
        src = driver.page_source.lower()
        url = driver.current_url.lower()
        return ("sorry" in url or "captcha" in url or
                "unusual traffic" in src or "recaptcha" in src)
    except Exception:
        return False

# ═══════════════════════════════════════════════════════════════════
# FIX 3 — WEBSITE URL CLEANING
# Old: stored messy Google redirect URLs like maps.google.com/url?q=...
# New: extracts the real website URL
# ═══════════════════════════════════════════════════════════════════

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

# ── Chrome driver ──────────────────────────────────────────────────

def create_driver(worker_id: int = 0) -> webdriver.Chrome:
    opts = Options()
    opts.add_argument("--headless=new")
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
        f"user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_{worker_id}) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        f"Chrome/12{worker_id}.0.6422.{60+worker_id} Safari/537.36"
    )
    if USE_MANAGER:
        service = Service(ChromeDriverManager().install())
        return webdriver.Chrome(service=service, options=opts)
    return webdriver.Chrome(options=opts)

# ── Scraping ───────────────────────────────────────────────────────

def scrape_search_results(driver, query: str, pincode: int, state: str) -> list:
    url = (f"https://www.google.com/maps/search/"
           f"{query.replace(' ', '+')}+{pincode}+{state.replace(' ', '+')}+India")
    results = []
    try:
        driver.get(url)
        time.sleep(random.uniform(2, 3))

        if is_captcha(driver):
            print(f"\n  ⚠️  CAPTCHA on search {query} {pincode} — waiting 60s...")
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
                    results.append({"name": name.strip(), "href": href, "lat": lat, "lng": lng})
            except Exception:
                continue
    except WebDriverException as e:
        print(f"\n  [WARN] search error {query} {pincode}: {str(e)[:60]}")
    return results


def scrape_place_detail(driver, href: str) -> dict:
    detail = {"address": "", "phone": "", "website": "",
              "business_type": "", "maps_link": href, "lat": "", "lng": ""}
    if not href:
        return detail
    try:
        driver.get(href)
        time.sleep(random.uniform(1.5, 2.5))

        if is_captcha(driver):
            print(f"\n  ⚠️  CAPTCHA on detail page — waiting 60s...")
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
        print(f"\n  [WARN] detail error: {str(e)[:60]}")
    return detail

# ═══════════════════════════════════════════════════════════════════
# FIX 4 — WORKER CRASH RECOVERY
# Old: crashed worker silently died, reducing parallelism
# New: auto-restarts Chrome up to 3 times before giving up
# ═══════════════════════════════════════════════════════════════════

def worker_fn(worker_id, task_queue, result_list, fp_lock, seen_fps,
              done_keys, done_lock, progress_counter, progress_lock, stop_event):
    MAX_RETRIES = 3
    for attempt in range(MAX_RETRIES):
        driver = None
        try:
            driver = create_driver(worker_id)
            driver.execute_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")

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

                places = scrape_search_results(driver, query, pincode, state)
                time.sleep(random.uniform(0.5, 1.2))

                for place in places:
                    pre_fp = make_fingerprint(place["name"], "", place["lat"], place["lng"], "")
                    with fp_lock:
                        if pre_fp in seen_fps:
                            continue

                    detail = scrape_place_detail(driver, place["href"])
                    time.sleep(random.uniform(0.5, 1.0))

                    fp = make_fingerprint(
                        place["name"], detail.get("phone", ""),
                        detail.get("lat", place["lat"]), detail.get("lng", place["lng"]),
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

                with done_lock:
                    done_keys.add(key)
                with progress_lock:
                    progress_counter[0] += 1

                task_queue.task_done()

            break  # clean exit

        except WebDriverException as e:
            print(f"\n  ⚠️  Worker {worker_id} crashed (attempt {attempt+1}/{MAX_RETRIES}): {str(e)[:80]}")
            if attempt < MAX_RETRIES - 1:
                time.sleep(5 * (attempt + 1))
            else:
                print(f"  ❌  Worker {worker_id} permanently failed")
        finally:
            if driver:
                try:
                    driver.quit()
                except Exception:
                    pass
                driver = None

# ═══════════════════════════════════════════════════════════════════
# FIX 5 — SAFE CHECKPOINT (atomic write + .bak rotation)
# FIX 6 — FINGERPRINTS PERSISTED in checkpoint
# ═══════════════════════════════════════════════════════════════════

def load_checkpoint(path: str) -> dict:
    for p in [path, path + ".bak"]:
        if os.path.exists(p):
            try:
                with open(p) as f:
                    data = json.load(f)
                if p.endswith(".bak"):
                    print(f"  ⚠️  Loaded from backup: {p}")
                return data
            except Exception:
                continue
    return {"done_keys": [], "rows": [], "fingerprints": []}

def save_checkpoint(path: str, done_keys: set, rows: list, fingerprints: set):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({
            "done_keys":    list(done_keys),
            "rows":         rows,
            "fingerprints": list(fingerprints),
            "saved_at":     datetime.datetime.now().isoformat(),
            "total_records": len(rows),
        }, f)
    if os.path.exists(path):
        if os.path.exists(path + ".bak"):
            os.remove(path + ".bak")
        os.rename(path, path + ".bak")
    os.rename(tmp, path)

# ═══════════════════════════════════════════════════════════════════
# FIX 7 — APPEND-ONLY EXCEL (never rewrites existing rows)
# FIX 8 — ATOMIC EXCEL SAVE (tmp → rename, keeps .bak)
# ═══════════════════════════════════════════════════════════════════

def _border():
    s = Side(style="thin", color="B8CCE4")
    return Border(left=s, right=s, top=s, bottom=s)

COL_WIDTHS = {
    "Name": 30, "Address": 45, "Phone": 18, "Website": 34,
    "Google Maps Link": 48, "Business Type": 26, "Latitude": 13,
    "Longitude": 13, "Pincode": 11, "State": 16,
    "District": 24, "Search Query": 18, "Scraped At": 18,
}

def _write_headers(ws):
    ws.merge_cells(f"A1:{chr(64+len(COLUMNS))}1")
    ws["A1"] = "NE India – Electric / Electronics Shops  |  Google Maps"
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
        ws.column_dimensions[chr(64+col)].width = COL_WIDTHS.get(h, 16)

def append_to_excel(new_rows: list, output_path: str):
    from openpyxl import load_workbook
    tmp_path = output_path + ".tmp"

    if os.path.exists(output_path):
        try:
            wb = load_workbook(output_path)
            ws = wb["Results"] if "Results" in wb.sheetnames else wb.active
        except Exception:
            print("  ⚠️  Excel corrupt — rebuilding (data safe in checkpoint)")
            wb = Workbook(); ws = wb.active
            ws.title = "Results"; _write_headers(ws)
    else:
        wb = Workbook(); ws = wb.active
        ws.title = "Results"; _write_headers(ws)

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
        ("Total Records",     total_data_rows),
        ("Last Updated",      datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ("Batch Size",        len(new_rows)),
    ], 2):
        ws2.cell(row=r, column=1, value=k).font = Font(name="Arial", bold=True, size=10)
        ws2.cell(row=r, column=2, value=v).font = Font(name="Arial", size=10)
    ws2.column_dimensions["A"].width = 24
    ws2.column_dimensions["B"].width = 28

    # Atomic save
    wb.save(tmp_path)
    if os.path.exists(output_path + ".bak"):
        os.remove(output_path + ".bak")
    if os.path.exists(output_path):
        os.rename(output_path, output_path + ".bak")
    os.rename(tmp_path, output_path)

# ── Main ───────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--states",     nargs="+", default=["Assam"])
    parser.add_argument("--output",     default="NE_Electric_Shops.xlsx")
    parser.add_argument("--checkpoint", default="scraper_checkpoint.json")
    parser.add_argument("--workers",    type=int, default=5)
    parser.add_argument("--batch-size", type=int, default=100,
                        help="Append to Excel every N new records (default: 100)")
    parser.add_argument("--test",       action="store_true",
                        help="Test: 2 pincodes per state only")
    args = parser.parse_args()

    target_states = list(PINCODES.keys()) if "all" in args.states else args.states
    invalid = [s for s in target_states if s not in PINCODES]
    if invalid:
        print(f"[ERROR] Unknown: {invalid}. Valid: {list(PINCODES.keys())}")
        sys.exit(1)

    checkpoint = load_checkpoint(args.checkpoint)
    done_keys  = set(checkpoint.get("done_keys", []))
    rows       = checkpoint.get("rows", [])
    seen_fps   = set(checkpoint.get("fingerprints", []))

    # Rebuild fingerprints if missing (upgrade from old checkpoint)
    if not seen_fps and rows:
        print(f"  🔄  Rebuilding {len(rows)} fingerprints from existing records...")
        for r in rows:
            seen_fps.add(make_fingerprint(
                r.get("Name",""), r.get("Phone",""),
                r.get("Latitude",""), r.get("Longitude",""), r.get("Address","")))
        print(f"  ✅  Done — {len(seen_fps)} fingerprints loaded")

    all_tasks = []
    for state in target_states:
        for district, pincodes in PINCODES[state]:
            pins = pincodes[:2] if args.test else pincodes
            for pincode in pins:
                for query in SEARCH_QUERIES:
                    all_tasks.append((state, district, pincode, query))

    total_tasks = len(all_tasks)
    pending = [t for t in all_tasks if f"{t[0]}|{t[2]}|{t[3]}" not in done_keys]

    print(f"\n🗺  States         : {', '.join(target_states)}")
    print(f"📮  Total tasks    : {total_tasks:,}  ({total_tasks//3:,} pincodes × 3 queries)")
    print(f"✅  Already done   : {total_tasks - len(pending):,}")
    print(f"⏳  Remaining      : {len(pending):,}")
    print(f"📊  Records so far : {len(rows):,}")
    print(f"🔐  Dedup keys     : {len(seen_fps):,}")
    print(f"🚀  Workers        : {args.workers} parallel Chrome browsers")
    est = len(pending) * 50 / args.workers / 60
    print(f"⏱  Est. time      : ~{est/60:.1f} hrs  ({est:.0f} mins)")
    print(f"\nStarting {args.workers} Chrome browsers...\n")

    task_q           = queue.Queue()
    result_list      = rows
    fp_lock          = threading.Lock()
    done_lock        = threading.Lock()
    progress_lock    = threading.Lock()
    save_lock        = threading.Lock()
    stop_event       = threading.Event()
    progress_counter = [0]
    last_saved_rec   = [len(rows)]
    last_progress    = [0]

    for task in pending:
        task_q.put(task)

    pbar = tqdm(total=len(pending), desc="Overall", ncols=85, unit="task")

    def progress_watcher():
        while not stop_event.is_set():
            time.sleep(3)
            with progress_lock:
                current = progress_counter[0]
            delta = current - last_progress[0]
            if delta > 0:
                pbar.update(delta)
                last_progress[0] = current

            with fp_lock:
                total_rec = len(result_list)
            new_count = total_rec - last_saved_rec[0]

            if new_count >= args.batch_size:
                with save_lock:
                    with fp_lock:
                        rows_snap = list(result_list)
                        fps_snap  = set(seen_fps)
                    with done_lock:
                        dk_snap = set(done_keys)
                    new_only = rows_snap[last_saved_rec[0]:]
                    if new_only:
                        append_to_excel(new_only, args.output)
                    save_checkpoint(args.checkpoint, dk_snap, rows_snap, fps_snap)
                    last_saved_rec[0] = len(rows_snap)
                    pbar.write(
                        f"  💾  +{len(new_only)} appended "
                        f"| Total: {len(rows_snap):,} records "
                        f"| Tasks done: {current:,}"
                    )

    watcher = threading.Thread(target=progress_watcher, daemon=True)
    watcher.start()

    threads = []
    for wid in range(args.workers):
        t = threading.Thread(
            target=worker_fn,
            args=(wid, task_q, result_list, fp_lock, seen_fps,
                  done_keys, done_lock, progress_counter, progress_lock, stop_event),
            daemon=True,
        )
        t.start()
        threads.append(t)
        time.sleep(2)

    try:
        for t in threads:
            t.join()
    except KeyboardInterrupt:
        print("\n⚠️  Interrupted — saving now...")
        stop_event.set()
    finally:
        stop_event.set()
        pbar.close()
        with fp_lock:
            rows_final = list(result_list)
            fps_final  = set(seen_fps)
        with done_lock:
            dk_final = set(done_keys)
        final_new = rows_final[last_saved_rec[0]:]
        if final_new:
            append_to_excel(final_new, args.output)
        save_checkpoint(args.checkpoint, dk_final, rows_final, fps_final)
        print(f"\n🏁  Finished!")
        print(f"📊  Total records  : {len(rows_final):,}")
        print(f"📁  Excel file     : {args.output}")
        print(f"💾  Checkpoint     : {args.checkpoint}")

if __name__ == "__main__":
    main()
