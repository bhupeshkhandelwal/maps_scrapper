# PyInstaller spec — run on the target OS (Mac build on Mac, Windows build on Windows):
#     pyinstaller MapsScraper.spec --noconfirm
import sys
from PyInstaller.utils.hooks import collect_all

# selenium lazy-loads submodules and ships selenium-manager binaries
sel_datas, sel_bins, sel_hidden = collect_all("selenium")

hidden = ["waitress", "pystray._" + ("darwin" if sys.platform == "darwin" else "win32")]
if sys.platform == "darwin":
    hidden += ["Foundation", "AppKit", "objc"]

a = Analysis(
    ["app.py"],
    binaries=sel_bins,
    datas=[("templates", "templates"), ("pincodes.csv", ".")] + sel_datas,
    hiddenimports=hidden + sel_hidden,
    excludes=["tkinter", "pandas", "tqdm"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="MapsScraper",
    console=False,            # no console window on Windows
)
coll = COLLECT(exe, a.binaries, a.datas, name="MapsScraper")

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="MapsScraper.app",
        bundle_identifier="com.mapsscraper.app",
        info_plist={
            "LSUIElement": True,          # tray only, no Dock icon
            "NSAppSleepDisabled": True,   # don't let App Nap throttle scraping
            "CFBundleShortVersionString": "1.0.0",
        },
    )
