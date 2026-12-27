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
"%PY%" -m unittest discover -v
if errorlevel 1 goto failed
set "DEST=runs\b-%RANDOM%-%RANDOM%"
"%PY%" -m vision demo --out "%DEST%"
if errorlevel 1 goto failed
echo Synthetic evidence saved in "%DEST%\evidence".
if /i not "%~1"=="--no-pause" pause
exit /b 0
:failed
echo Verification failed. See the error above.
if /i not "%~1"=="--no-pause" pause
exit /b 1
