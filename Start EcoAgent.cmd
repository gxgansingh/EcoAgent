@echo off
setlocal
cd /d "%~dp0"
if not defined PORT set "PORT=4321"
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" goto check
if exist ".runtime\python\cpython-3.13.18-windows-x86_64-none\python.exe" (
  ".runtime\python\cpython-3.13.18-windows-x86_64-none\python.exe" -m venv .venv
) else (
  py -3.13 -m venv .venv
)
if errorlevel 1 (
  echo Install 64-bit Python 3.13, then open this launcher again.
  goto problem
)
:check
"%PY%" -c "import fastapi, uvicorn, faiss, sklearn, httpx, pynvml" >nul 2>&1
if errorlevel 1 (
  "%PY%" -m pip install --only-binary=:all: -r requirements.txt
  if errorlevel 1 goto problem
)
"%PY%" -m ecoagent setup
if errorlevel 1 goto problem
"%PY%" -m ecoagent serve --open
if not errorlevel 1 exit /b 0
:problem
echo EcoAgent could not start. See the messages above and README.md.
pause
exit /b 1
