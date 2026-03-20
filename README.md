# FREE Google Maps Scraper – NE India Electric/Electronics Shops
## No API Key Required

Scrapes Google Maps directly using Chrome browser automation.

---

## What You Need (Free)

| Requirement | How to get it |
|-------------|--------------|
| Python 3.8+ | https://www.python.org/downloads/ |
| Google Chrome | Already installed on most PCs |
| Python packages | `pip install -r requirements.txt` |

---

## Step 1 — Install Python Packages

Open Command Prompt / Terminal and run:

```bash
pip install -r requirements.txt
```

This installs:
- `selenium` — controls Chrome browser
- `webdriver-manager` — auto-downloads ChromeDriver (matches your Chrome version)
- `openpyxl` — writes Excel files
- `pandas` — data handling
- `tqdm` — progress bar

---

## Step 2 — Run the Scraper

### All 4 priority states (Assam, Manipur, Meghalaya, Tripura):
```bash
python scraper.py --states Assam Manipur Meghalaya Tripura
```

### Single state (good for testing first):
```bash
python scraper.py --states Assam
```

### Quick test (3 pincodes per state, ~5 minutes):
```bash
python scraper.py --states Assam --test
```

### Watch Chrome work (visible browser window):
```bash
python scraper.py --states Assam --visible
```

### All 8 NE states:
```bash
python scraper.py --states all
```

---

## Output Files

| File | Description |
|------|-------------|
| `NE_Electric_Shops.xlsx` | Final Excel with all data |
| `scraper_checkpoint.json` | Auto-save progress file |

---

## Auto-Resume After Interruption

If the script stops (you close it, PC restarts, etc.):

```bash
# Just run the same command again — it skips already-done pincodes
python scraper.py --states Assam Manipur Meghalaya Tripura
```

Progress is saved every 50 pincodes automatically.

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

## Advanced Options

| Flag | Default | Description |
|------|---------|-------------|
| `--states` | Assam | Space-separated state names, or `all` |
| `--output` | NE_Electric_Shops.xlsx | Output file name |
| `--checkpoint` | scraper_checkpoint.json | Progress file |
| `--delay` | 2.0 | Seconds between requests (increase if blocked) |
| `--batch-size` | 50 | Save progress every N pincodes |
| `--visible` | off | Show Chrome window |
| `--test` | off | Quick test with 3 pincodes per state |

---

## Time Estimates

| States | Pincodes | Estimated Time |
|--------|----------|----------------|
| Assam only | ~400 unique | 3–5 hours |
| All 4 states | ~800 unique | 6–10 hours |
| All 8 states | ~1,200 unique | 12–18 hours |

> 💡 **Tip:** Run overnight. Use `--batch-size 50` so progress is saved frequently.
> If interrupted, just rerun — it resumes automatically.

---

## Troubleshooting

### "ChromeDriver not found"
- Make sure Chrome browser is installed
- `webdriver-manager` handles ChromeDriver automatically
- If it fails, download manually: https://chromedriver.chromium.org/downloads

### Script runs but finds 0 results
- Google may show a CAPTCHA — run with `--visible` to check
- Increase `--delay` to `4.0` or `5.0`
- Try running at a different time

### Getting blocked / CAPTCHA
- Increase delay: `--delay 5.0`
- Use `--visible` mode — it looks less like a bot
- Take a break for 30–60 minutes and retry

### "ModuleNotFoundError"
```bash
pip install selenium webdriver-manager openpyxl pandas tqdm
```

---

## Important Notes

- This scraper respects Google's natural rate limits using delays between requests
- Results per pincode vary — urban areas (Guwahati, Shillong) will have many results; remote rural pincodes may return 0
- Duplicate businesses across pincodes are automatically removed
- The script uses human-like delays and browser behavior to avoid blocks
