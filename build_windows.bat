@echo off
REM Builds dist\MapsScraper\MapsScraper.exe (run on Windows)
python -m venv .venv || exit /b 1
.venv\Scripts\pip install -r requirements-build.txt || exit /b 1
.venv\Scripts\pyinstaller MapsScraper.spec --noconfirm || exit /b 1
echo Done: dist\MapsScraper\MapsScraper.exe
