@echo off
cd /d "%~dp0"
(
  python git_startup.py --gui
  python launcher.py
  if errorlevel 1 pause
  exit /b
)
