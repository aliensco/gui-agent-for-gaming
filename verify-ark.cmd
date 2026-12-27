@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  python -m venv .venv
  if errorlevel 1 goto failed
)
"%PY%" -c "import numpy,cv2,pydantic,PIL,yaml; assert cv2.__version__=='4.12.0' and pydantic.__version__.startswith('2.')" >nul 2>&1
if errorlevel 1 (
  "%PY%" -m pip install -r requirements.txt
  if errorlevel 1 goto failed
)
"%PY%" -m unittest discover -s tests -p "test_ark*.py" -q
if errorlevel 1 goto failed
"%PY%" -m ark doctor
if errorlevel 1 goto failed
echo Read-only checks completed. No game input or paid API calls.
if /i not "%~1"=="--no-pause" pause
exit /b 0
:failed
echo Please check Python, dependencies and the running LDPlayer window.
if /i not "%~1"=="--no-pause" pause
exit /b 1
