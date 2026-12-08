@echo off
chcp 65001 >nul
setlocal

REM Run the brush script against the Chrome started by start_chrome.bat.
REM Extra args are passed through, e.g.  brush.bat --dry-run
REM ASCII only: cmd reads .bat in the OEM code page.

cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
set "TEMP=%~dp0.tmp"
set "TMP=%~dp0.tmp"
set "TMPDIR=%~dp0.tmp"
if not exist "%TEMP%" mkdir "%TEMP%"

if not exist "%PY%" (
  echo [x] .venv missing. Run: python -m venv .venv ^&^& .venv\Scripts\python.exe -m pip install -r requirements.txt
  pause
  exit /b 1
)

"%PY%" scripts\brush_all.py --cdp-port 9223 %*
echo.
echo [done] exit code %errorlevel%
pause
