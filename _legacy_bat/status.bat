@echo off
chcp 65001 >nul
setlocal

REM Show brushing progress: course percentage, per-kind done counts, log tail.
REM Read-only: it never clicks anything, safe to run while brushing is going on.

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

"%PY%" scripts\status.py %*
echo.
pause
