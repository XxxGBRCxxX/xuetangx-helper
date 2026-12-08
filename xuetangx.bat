@echo off
chcp 65001 >nul
setlocal

REM ============================================================
REM  xuetangx-complete  -  one entry point
REM
REM  All UI text lives in scripts\menu.py (UTF-8), because cmd.exe
REM  reads .bat files in the OEM code page and mangles non-ASCII.
REM
REM  Usage:
REM    xuetangx.bat              menu
REM    xuetangx.bat status       course progress
REM    xuetangx.bat video        brush videos (concurrent tabs)
REM    xuetangx.bat article      brush articles
REM    xuetangx.bat discuss      brush discussions
REM    xuetangx.bat homework     do homework (answer sheet)
REM    xuetangx.bat exam         final exam
REM    xuetangx.bat all          videos -> articles -> discuss -> homework
REM ============================================================

cd /d "%~dp0"
set "PY=%~dp0.venv\Scripts\python.exe"
set "TEMP=%~dp0.tmp"
set "TMP=%~dp0.tmp"
set "TMPDIR=%~dp0.tmp"
set "PYTHONIOENCODING=utf-8"
if not exist "%TEMP%" mkdir "%TEMP%"

if not exist "%PY%" (
  echo [x] .venv missing.
  echo     python -m venv .venv
  echo     .venv\Scripts\python.exe -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
  pause
  exit /b 1
)

"%PY%" scripts\menu.py %*
echo.
pause
