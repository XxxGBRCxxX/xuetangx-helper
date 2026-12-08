@echo off
chcp 65001 >nul
setlocal

REM Install / repair the python environment.
REM Run this once after unzipping, or whenever requirements.txt changes.

cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
set "TEMP=%~dp0.tmp"
set "TMP=%~dp0.tmp"
set "TMPDIR=%~dp0.tmp"
set "PYTHONIOENCODING=utf-8"
set "PYTHON_MIRROR=https://pypi.tuna.tsinghua.edu.cn/simple"
if not exist "%TEMP%" mkdir "%TEMP%"

where python >nul 2>&1
if errorlevel 1 (
  echo [x] Python not found.
  echo     Install Python 3.8+ from https://www.python.org/downloads/
  echo     and tick "Add python.exe to PATH" during setup.
  pause
  exit /b 1
)

echo [*] creating .venv ...
if not exist "%PY%" python -m venv .venv
if not exist "%PY%" (
  echo [x] failed to create .venv
  pause
  exit /b 1
)

echo [*] installing dependencies ...
"%PY%" -m pip install -r requirements.txt -i %PYTHON_MIRROR%
if errorlevel 1 (
  echo [x] pip install failed. Check the network and retry.
  echo     If you are outside mainland China, drop the -i option:
  echo       %PY% -m pip install -r requirements.txt
  pause
  exit /b 1
)

echo.
echo [ok] done. Now double-click the one-click launcher bat.
pause
