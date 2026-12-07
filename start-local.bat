@echo off
setlocal
set "PYTHONHOME="
set "PYTHONPATH="
pushd "%~dp0"
if errorlevel 1 (
  echo Cannot open the project directory.
  pause
  exit /b 1
)
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Existing .venv Python was not found. No dependencies were installed.
  popd
  pause
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -B -X utf8 -c "import sys" >nul 2>&1
if errorlevel 1 (
  echo The .venv Python runtime is unavailable. Check .venv\pyvenv.cfg and .venv\base-python.
  popd
  pause
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -B -X utf8 "%~dp0local_preview.py" %*
set "preview_result=%errorlevel%"
popd
exit /b %preview_result%
