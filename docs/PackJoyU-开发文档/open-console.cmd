@echo off
setlocal
cd /d "%~dp0"
where node >nul 2>nul
if errorlevel 1 (
  echo [unattended-run] Node.js not found in PATH. Please install Node.js first.
  pause
  exit /b 1
)
node "_run\run.js" bridge.py . open --trust-here
if errorlevel 1 pause
