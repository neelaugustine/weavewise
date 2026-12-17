@echo off
title Weavewise - Textile Intelligence & ERP
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found on PATH.
  echo Install Python 3.10+ from https://www.python.org/downloads/ and tick "Add python.exe to PATH", then run this again.
  pause
  exit /b 1
)
echo Starting Weavewise desktop app...
python -m weavewise.desktop
if errorlevel 1 (
  echo.
  echo Weavewise stopped with an error. See message above.
  pause
)
