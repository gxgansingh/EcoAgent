@echo off
setlocal
cd /d "%~dp0"
where node.exe >nul 2>&1
if errorlevel 1 (
  echo Install Node.js 24 or newer, then run this launcher again.
  pause
  exit /b 1
)
if not defined PORT set "PORT=4321"
curl.exe -fsS "http://127.0.0.1:%PORT%/api/state" --max-time 2 2>nul | findstr /c:"Qwen3" >nul
if not errorlevel 1 (
  start "" "http://127.0.0.1:%PORT%"
  exit /b 0
)
if not exist "node_modules\node-llama-cpp\package.json" (
  call npm.cmd ci --ignore-scripts --no-fund --no-audit
  if errorlevel 1 goto problem
)
call npm.cmd run models
if errorlevel 1 goto problem
echo Open http://127.0.0.1:%PORT% in your browser. Keep this window open.
start "" /b node scripts/open-local.js
call npm.cmd start
if not errorlevel 1 exit /b 0
:problem
echo EcoAgent could not start. Check the messages above and the README.
pause
exit /b 1
