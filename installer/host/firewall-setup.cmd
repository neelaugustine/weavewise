@echo off
rem Re-run anytime to (re-)allow LAN firewall access for Weavewise Host.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0firewall.ps1" -AppExe "%~dp0WeavewiseHost.exe" -ServerExe "%~dp0server\WeavewiseServer.exe"
echo.
echo Weavewise Host LAN firewall rule updated.
pause
