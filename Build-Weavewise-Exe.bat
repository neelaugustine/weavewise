@echo off
title Build Weavewise.exe
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller
python -m PyInstaller --noconfirm weavewise.spec
echo.
echo Built: dist\Weavewise.exe
echo Note: the GUI shell opens the local web interface. Data files (data\*.db)
echo are created next to the working folder; keep the web\ folder available
echo if you move the exe, or rebuild after changes.
pause
