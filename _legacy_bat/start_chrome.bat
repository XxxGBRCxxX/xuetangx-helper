@echo off
chcp 65001 >nul
setlocal

REM Start Chrome with CDP and load the OpenCLI Browser Bridge extension.
REM All text here stays ASCII on purpose: cmd.exe reads .bat in the OEM code page,
REM so UTF-8 Chinese in a batch file breaks into stray commands.
REM
REM Why --enable-unsafe-extension-debugging: Chrome 137+ removed --load-extension,
REM and the registry external-extension path no longer accepts non-store extensions.
REM Only that flag allows CDP Extensions.loadUnpacked (scripts\load_extension.py).

set "PORT=9223"
set "PROFILE=%USERPROFILE%\.xuetangx-brush-profile"
set "ROOT=%~dp0"
set "PY=%ROOT%.venv\Scripts\python.exe"
set "TEMP=%ROOT%.tmp"
set "TMP=%ROOT%.tmp"
set "TMPDIR=%ROOT%.tmp"
if not exist "%TEMP%" mkdir "%TEMP%"
set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%LocalAppData%\Google\Chrome\Application\chrome.exe"

if not exist "%CHROME%" (
  echo [x] Chrome not found. Install Google Chrome first.
  pause
  exit /b 1
)
if not exist "%PROFILE%" mkdir "%PROFILE%"

"%PY%" -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:%PORT%/json/version',timeout=2)" >nul 2>&1
if errorlevel 1 (
  echo Starting Chrome on port %PORT% ...
  start "" "%CHROME%" --remote-debugging-port=%PORT% --user-data-dir="%PROFILE%" --no-first-run --no-default-browser-check --enable-unsafe-extension-debugging https://www.xuetangx.com
) else (
  echo Chrome already running on port %PORT%, reusing it.
)

if exist "%PY%" (
  "%PY%" "%ROOT%scripts\load_extension.py" --port %PORT% --wait
) else (
  echo [!] .venv missing, extension not loaded. Run: pip install -r requirements.txt
)

echo.
echo This is a dedicated Chrome profile - log in to xuetangx inside this window.
echo   1^) log in
echo   2^) open your course page
echo   3^) run brush.bat / homework.bat from another window
echo.
endlocal
