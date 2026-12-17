@echo off
title Build Weavewise GUI Installers (Host native app + Client)
cd /d "%~dp0"
rem Usage:  Build-Weavewise-Installer.bat [host^|client] [--skip-native]   (default: both)
rem Host builds the native WebView2 shell with the .NET SDK when available
rem (falls back to the Tkinter desktop shell with --skip-native or no SDK).
python -m pip install --upgrade pyinstaller pystray pillow
if errorlevel 1 goto :fail
python installer\build_installer.py %*
if errorlevel 1 goto :fail
echo.
echo Built GUI wizard installers:
echo   installer\Output\Weavewise-Host-Setup.exe    (install on the Host / server PC)
echo   installer\Output\Weavewise-Client-Setup.exe  (install on each client PC)
echo.
echo Host: native Windows app (WebView2 window + bundled server), LAN access,
echo       firewall prompt during setup. Client: launcher with in-app updates
echo       downloaded from the Host.
goto :done
:fail
echo.
echo Installer build FAILED - see messages above.
:done
pause
