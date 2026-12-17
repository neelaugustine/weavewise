@echo off
title Weavewise Web Server
cd /d "%~dp0"
echo Starting Weavewise at http://127.0.0.1:8765
start "" http://127.0.0.1:8765
python -m weavewise.server
pause
