# PyInstaller spec for the headless backend (onedir). Run on the target OS:
#     pyinstaller MapsScraper.spec --noconfirm      ->  dist/backend/
from PyInstaller.utils.hooks import collect_all

# selenium lazy-loads submodules and ships selenium-manager binaries
sel_datas, sel_bins, sel_hidden = collect_all("selenium")

a = Analysis(
    ["backend.py"],
    binaries=sel_bins,
    datas=[("templates", "templates"), ("pincodes.csv", ".")] + sel_datas,
    hiddenimports=["waitress"] + sel_hidden,
    excludes=["tkinter", "pandas", "tqdm", "pystray", "PIL"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="backend",
          console=False)  # no console window on Windows
coll = COLLECT(exe, a.binaries, a.datas, name="backend")
