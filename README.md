# Google Maps Scraper – India Electric/Electronics Shops
## No API Key Required

Scrapes Google Maps for electric and electronics shops across all Indian states using Chrome browser automation.

---

## Desktop app (Mac + Windows)

The app runs in the background with a **system-tray / menu-bar icon**. Open the
dashboard from the tray, pick states / districts / pincodes / queries, press Start,
then close the browser tab — scraping continues. It only stops when you choose
**Quit** from the tray icon (progress is saved; the next launch can continue).

- Requires **Google Chrome** installed on the laptop (the chromedriver is fetched automatically).
- Tray menu: Open Dashboard · status · Launch at login · Quit.
- Dashboard **Settings**: output folder, hide Chrome windows (headless), auto-continue on start, launch at login.
- Data lives in `~/Library/Application Support/MapsScraper` (Mac) or `%APPDATA%\MapsScraper` (Windows); Excel output goes to the folder chosen in Settings.
- If the laptop sleeps, scraping may pause; if a state shows *failed* after waking, press **Resume**.
- Unsigned build: on Mac use right-click → Open (or System Settings → Privacy & Security → Open Anyway); on Windows choose “More info → Run anyway”. Drag the app into Applications before first launch.
- Mac builds match the build machine's CPU (Apple Silicon vs Intel); build on each type or use a universal2 Python.

Run from source: `pip install -r requirements.txt && python app.py`

Build installers (PyInstaller cannot cross-compile — build on each OS):
`./build_mac.sh` → `dist/MapsScraper.dmg` · `build_windows.bat` → `dist\MapsScraper\MapsScraper.exe`

---

## Requirements (CLI use)

| Requirement | How to get it |
|-------------|--------------|
| Python 3.10+ | https://www.python.org/downloads/ |
| Google Chrome | Already installed on most PCs |
| Python packages | `pip install -r requirements.txt` |

---

## Setup

```bash
pip install -r requirements.txt
```

---

## Usage

### Single state
```bash
python scraper.py --state MAHARASHTRA
python scraper.py --state MAHARASHTRA --workers 3
python scraper.py --state MAHARASHTRA --test   # 2 pincodes per district
```

### List available states
```bash
python scraper.py --state list
```

### All states (orchestrator)
```bash
python orchestrator.py --all
python orchestrator.py --all --workers 3
python orchestrator.py --all --test
```

### Specific states
```bash
python orchestrator.py --states MAHARASHTRA KARNATAKA "TAMIL NADU"
```

### Background / server mode
```bash
# Using nohup
nohup python orchestrator.py --all --workers 3 > /dev/null 2>&1 &

# Using screen (recommended)
screen -dmS scraper python orchestrator.py --all --workers 3
screen -r scraper   # reattach to see output
```

### Check progress
```bash
python orchestrator.py --status
tail -f logs/orchestrator.log
tail -f output/MAHARASHTRA/MAHARASHTRA.log
```

### Resume after interruption
```bash
python orchestrator.py --resume                  # retries failed + remaining
python scraper.py --state MAHARASHTRA             # single state auto-resumes
```

---

## Project Structure

```
mapsdata/
  app.py              # Tray app entry (dashboard server + background scraper)
  dashboard.py        # Flask dashboard / API
  autostart.py        # Launch-at-login (LaunchAgent / Registry)
  MapsScraper.spec    # PyInstaller build
  scraper.py          # Core scraping module
  orchestrator.py     # State queue manager (runs states one-by-one)
  config.py           # Shared config, logging, pincode loader
  pincodes.csv        # All-India pincode data (~20k entries)
  requirements.txt    # Python dependencies
  output/             # Per-state output (gitignored)
    {STATE}/
      {STATE}_Electric_Shops.xlsx
      {STATE}_checkpoint.json
      {STATE}.log
  logs/               # Orchestrator logs (gitignored)
    orchestrator.log
    state_queue.json
```

---

## Output Columns

| Column | Description |
|--------|-------------|
| Name | Shop/business name |
| Address | Full address from Google Maps |
| Phone | Phone number |
| Website | Business website (if listed) |
| Google Maps Link | Direct link to the Maps listing |
| Business Type | Category (e.g. "Electronics Store") |
| Latitude | GPS latitude |
| Longitude | GPS longitude |
| Pincode | Pincode that was searched |
| State | State name |
| District | District name |
| Search Query | Which query found this result |

---

## CLI Options

### scraper.py (single state)

| Flag | Default | Description |
|------|---------|-------------|
| `--state` | required | State name or `list` |
| `--workers` | 5 | Parallel Chrome browsers |
| `--batch-size` | 100 | Save every N new records |
| `--test` | off | 2 pincodes per district only |

### orchestrator.py (multi-state)

| Flag | Default | Description |
|------|---------|-------------|
| `--all` | | Run all 36 states/UTs |
| `--states` | | Space-separated state names |
| `--resume` | | Resume queue, retry failed states |
| `--status` | | Print queue status |
| `--workers` | 3 | Chrome browsers per state |
| `--batch-size` | 100 | Save every N new records |
| `--test` | off | 2 pincodes per district only |

---

## Features

- **All-India coverage**: ~20,000 pincodes across 36 states/UTs
- **Per-state isolation**: Separate output, checkpoint, and log per state
- **Auto-resume**: Skips already-completed pincodes on restart
- **Smart deduplication**: Phone, GPS, or name+address fingerprinting
- **CAPTCHA detection**: Detects blocks and waits before retrying
- **Worker crash recovery**: Auto-restarts Chrome up to 3 times
- **Periodic Chrome restart**: Prevents memory leaks on long runs
- **Atomic saves**: `.bak` rotation prevents data loss
- **Background-ready**: Logs to files, no interactive UI needed

---

## Troubleshooting

### "ChromeDriver not found"
- Make sure Chrome browser is installed
- `webdriver-manager` handles ChromeDriver automatically

### Script runs but finds 0 results
- Google may show a CAPTCHA — check the state log file
- Increase workers delay or reduce workers

### Getting blocked / CAPTCHA
- Reduce workers: `--workers 2`
- Take a break and resume later with `--resume`

### "ModuleNotFoundError"
```bash
pip install selenium webdriver-manager openpyxl pandas tqdm
```
