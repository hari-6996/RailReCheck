@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
  if errorlevel 1 goto :failed
)
if not exist ".venv\railrecheck-ready" (
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto :failed
  echo ready>".venv\railrecheck-ready"
)
echo Open http://127.0.0.1:5050 in your browser once the server starts.
".venv\Scripts\python.exe" app.py
if errorlevel 1 goto :failed
exit /b 0
:failed
echo Setup or startup stopped. Check the message above.
pause
exit /b 1
