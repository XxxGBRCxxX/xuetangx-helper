@echo off
chcp 65001 >nul
setlocal

REM Homework auto-answer. Default backend = playwright (no extension needed).
REM Extra args are passed through, e.g.
REM   homework.bat --dry-run
REM   homework.bat --mode json --answers answers.json
REM   homework.bat --backend opencli --session hw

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

"%PY%" scripts\homework.py %*
echo.
echo [done] exit code %errorlevel%
pause
