@echo off
setlocal
cd /d "%~dp0"
python -B "bundle_named.py" %*
pause
