@echo off
rem Weavewise Host uninstaller - removes shortcuts, registry entry and
rem program files. Your databases in the data\ folder are PRESERVED so a
rem reinstall keeps your catalogue, ledgers and accounts. Delete data\
rem manually if you want a completely clean removal.
setlocal
set "APPDIR=%~dp0"

taskkill /IM WeavewiseHost.exe /F >nul 2>&1

del "%USERPROFILE%\Desktop\Weavewise Host.lnk" >nul 2>&1
del "%USERPROFILE%\OneDrive\Desktop\Weavewise Host.lnk" >nul 2>&1
rmdir /s /q "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Weavewise Host" >nul 2>&1
reg delete "HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\WeavewiseHost" /f >nul 2>&1
netsh advfirewall firewall delete rule name="Weavewise Host (LAN)" >nul 2>&1
netsh advfirewall firewall delete rule name="Weavewise Host Server (LAN)" >nul 2>&1
taskkill /IM WeavewiseServer.exe /F >nul 2>&1

for /d %%D in ("%APPDIR%*") do if /I not "%%~nxD"=="data" rmdir /s /q "%%D"
for %%F in ("%APPDIR%*.*") do if /I not "%%~nxF"=="uninstall.bat" del /q "%%F"
endlocal
rem Delete this script itself after exit (a running .bat cannot remove itself
rem cleanly - deleting it inline makes cmd print "batch file cannot be found").
start "ww-uninstall-cleanup" /min powershell.exe -NoProfile -Command "Start-Sleep -Seconds 2; Remove-Item -LiteralPath '%~f0' -Force -ErrorAction SilentlyContinue"
