@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

REM ============================================================
REM  One-click launcher
REM    0) create .venv and pip install if missing (first run only)
REM    1) start Chrome with the current account's profile (CDP 9223)
REM    2) start the WebUI panel (http://127.0.0.1:8788)
REM    3) open the panel in your default browser
REM
REM  Chrome is started here by cmd's own `start`, not by python:
REM  in some sandboxes a python-spawned Chrome dies immediately.
REM
REM  Safe to run twice - everything already running is reused.
REM  All Chinese text lives in scripts\boot.py / webui.py / accounts.py.
REM ============================================================

cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
set "TEMP=%~dp0.tmp"
set "TMP=%~dp0.tmp"
set "TMPDIR=%~dp0.tmp"
set "PYTHONIOENCODING=utf-8"
set "PORT=9223"
set "PYTHON_MIRROR=https://pypi.tuna.tsinghua.edu.cn/simple"
if not exist "%TEMP%" mkdir "%TEMP%"

REM ---- 0) first run: build the venv --------------------------------
if not exist "%PY%" (
  echo [*] First run: creating .venv and installing dependencies ...
  where python >nul 2>&1
  if errorlevel 1 (
    echo [x] Python not found. Install Python 3.8+ from python.org
    echo     and tick "Add python.exe to PATH" during setup.
    pause
    exit /b 1
  )
  python -m venv .venv
  if errorlevel 1 (
    echo [x] Failed to create .venv
    pause
    exit /b 1
  )
    "%PY%" -m pip install -r requirements.txt -i %PYTHON_MIRROR%
  if errorlevel 1 (
    echo [x] pip install failed. Check your network, then run install.bat
    pause
    exit /b 1
  )
  echo [ok] dependencies installed
)

REM ---- 1) Chrome ----------------------------------------------------
"%PY%" -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:%PORT%/json/version',timeout=2)" >nul 2>&1
if errorlevel 1 (
  for /f "delims=" %%p in ('"%PY%" scripts\accounts.py profile') do set "PROFILE=%%p"
  set "COURSE="
  for /f "delims=" %%u in ('"%PY%" -c "import sys;sys.path.insert(0,'scripts');import config;print(config.load()['course_url'])"') do set "COURSE=%%u"

  set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
  if not exist "!CHROME!" set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
  if not exist "!CHROME!" set "CHROME=%LocalAppData%\Google\Chrome\Application\chrome.exe"
  if not exist "!CHROME!" (
    echo [x] Chrome not found. Install Google Chrome first.
    pause
    exit /b 1
  )

  echo Starting Chrome ...
  echo   profile: !PROFILE!
  start "" "!CHROME!" --remote-debugging-port=%PORT% --user-data-dir="!PROFILE!" --no-first-run --no-default-browser-check --enable-unsafe-extension-debugging --mute-audio "!COURSE!"

  set /a TRIES=0
  :waitcdp
  "%PY%" -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:%PORT%/json/version',timeout=2)" >nul 2>&1
  if not errorlevel 1 goto cdpok
  set /a TRIES+=1
  if !TRIES! GEQ 30 goto cdptimeout
  timeout /t 1 /nobreak >nul
  goto waitcdp
  :cdptimeout
  echo [x] Chrome started but CDP port %PORT% never answered.
  pause
  exit /b 1
  :cdpok
  echo [ok] Chrome ready on port %PORT%
  "%PY%" scripts\load_extension.py --port %PORT% >nul 2>&1
) else (
  echo [ok] Chrome already running on port %PORT%
)

REM ---- 2) WebUI ----------------------------------------------------
"%PY%" scripts\boot.py --no-chrome
echo.
pause
