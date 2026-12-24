@echo off
setlocal
set "PYTHONUTF8=1"
set "PYTHONPATH=%~dp0"
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Set up the environment with Start EcoAgent.cmd first. 1>&2
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -P -m ecoagent %*
exit /b %errorlevel%
