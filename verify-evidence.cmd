@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" -m ark.evidence
set "status=%errorlevel%"
if not "%status%"=="0" echo Check dependencies and extract the complete ZIP first. See docs/ark-results.md.
if /i not "%~1"=="--no-pause" pause
exit /b %status%
