@echo off
rem Coldbrew sending-dashboard E2E harness (specs/001-sending-e2e-harness). Usage: e2e\harness.cmd up|down|status|seed|reset|tick|test
rem Runs from this folder, so the apps' own .env / .env.local are never read (research R8).
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Creating the harness's Python environment in e2e\.venv ...
  py -3.14 -m venv .venv || (echo Python 3.14 wasn't found. Install it, then run this again. & exit /b 2)
  ".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip || exit /b 2
  ".venv\Scripts\python.exe" -m pip install --quiet -r requirements-e2e.txt || exit /b 2
)

".venv\Scripts\python.exe" -m harness %*
exit /b %ERRORLEVEL%
