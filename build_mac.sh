#!/usr/bin/env bash
# Builds dist/MapsScraper.app (run on a Mac)
set -e
python3 -m venv .venv
.venv/bin/pip install -r requirements-build.txt
.venv/bin/pyinstaller MapsScraper.spec --noconfirm
echo "Done: dist/MapsScraper.app"

# Disk image with an Applications shortcut: users drag the app in BEFORE first launch
# (running it from Downloads breaks "Launch at login").
rm -rf dist/dmg && mkdir -p dist/dmg
cp -R dist/MapsScraper.app dist/dmg/
ln -s /Applications dist/dmg/Applications
hdiutil create -volname MapsScraper -srcfolder dist/dmg -ov -format UDZO dist/MapsScraper.dmg
echo "Done: dist/MapsScraper.dmg  (arch: $(lipo -archs dist/MapsScraper.app/Contents/MacOS/MapsScraper))"
